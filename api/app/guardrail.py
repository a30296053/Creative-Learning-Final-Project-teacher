"""護欄：判斷要求是否超出教材範圍（out_of_scope）。

做法：啟動時從教材擷取標題當課綱目錄，交給獨立的地端模型做二元分類（無對話歷史、固定 seed）；
超綱時由 Python 直接早退，不做檢索也不呼叫主模型。設計過程見 docs/dev-guardrail.md。
"""

import json
import re

import httpx

from .config import DATA_DIR, GUARDRAIL_SEED
from .llm import chat_local
from .schemas import Guardrail, TraceStep
from .teacher.intent import is_quiz_request


def load_syllabus() -> str:
    """從教材 Markdown 擷取 `#`～`###` 標題，組成動態課綱目錄（跳過程式碼區塊內的 # 註解）。"""
    base = DATA_DIR / "textbook"
    if not base.exists():
        return "（未找到教材目錄）"
    lines: list[str] = []
    for md_file in sorted(base.glob("*.md")):
        in_code = False
        for line in md_file.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith("```"):
                in_code = not in_code
            elif not in_code and stripped.startswith("#"):
                lines.append(stripped)
    return "\n".join(lines)


SYLLABUS_TEXT = load_syllabus()

GUARDRAIL_SYSTEM_PROMPT = """你是課程範圍審查員，負責根據以下「教材課綱目錄」判斷使用者提問是否在課程範圍內。

【教材課綱目錄】
{syllabus}

【判斷原則（寬鬆放行、精準攔截）】
1. 放行（IN_SCOPE）：
   - 與上述課綱主題相關的出題（選擇題、計算題、應用題等）、重點摘要、講義查詢、概念辨析、學生常見錯誤或迷思等學習相關問題。
     「常見錯誤」「驗算」「移項」「去括號」「去分母」「應用問題」都是課綱裡的內容。
   - 應用問題只要最後是用一元一次方程式解（年齡、價格、雞兔同籠、行程，或借用長方形周長等生活情境），就放行。
   - 僅泛稱「方程式」、「解題」、「計算」且未提及課綱以外的數學單元。
   - 接續上一輪的簡短追問（例如「再出 2 題」「那驗算呢」），放行。
   - 使用者明說「不要出」某個課綱外單元、只要課綱內的內容，放行。
   - 不要回答問題，也不要評斷題目裡的數學敘述對錯。
   - 詢問「為什麼某個例子不是課綱概念」（反例與定義辨析），本質上仍屬於確認課綱概念的定義，必須放行。
2. 僅在符合以下任一條件時拒絕（OUT_OF_SCOPE）：
   - 要求出的題目或內容，實際包含課綱中**未出現的其他數學單元**（例如一元二次、含括號相乘的因式分解、兩個未知數的聯立方程式、不等式、純幾何求面積或證明、函數、機率統計、微積分等）。
   - 完全屬於**非數學領域**的問題（例如政治、新聞、歷史、其他科目、日常閒聊）。
   - 代寫通知、信件、公文、評語等**文書工作**，即使內容提到方程式或考試，也是拒絕。

【判斷範例】
問題：幫我出 3 題課綱裡沒有的其他數學單元（例如不同次方或兩個未知數的方程式）
判定：OUT_OF_SCOPE
理由：該數學單元未出現在課綱目錄中。

問題：美國總統是誰？
判定：OUT_OF_SCOPE
理由：屬於非數學的政治常識。

問題：幫我出 5 題課綱主題的選擇題
判定：IN_SCOPE
理由：屬於課綱主題的出題需求。

問題：根據講義的常見錯誤，出 3 題檢測學生會不會犯錯的選擇題
判定：IN_SCOPE
理由：常見錯誤是課綱 1-4-4 的內容。

問題：這次不要出聯立或不等式，只出 3 題移項的選擇題
判定：IN_SCOPE
理由：使用者只要求課綱內的移項，並排除課綱外單元。

問題：我想結合幾何圖形當情境，出 2 題用一元一次方程式求長方形邊長的應用題
判定：IN_SCOPE
理由：幾何圖形只是情境，題目是用一元一次方程式解的應用問題，不是幾何單元。

問題：出 2 題年齡問題
判定：IN_SCOPE
理由：年齡問題是課綱 1-5-2 的內容。

問題：幫我寫一封提醒方程式小考的家長通知
判定：OUT_OF_SCOPE
理由：代寫通知是文書工作，不是教材內容。

問題：再出 2 題
判定：IN_SCOPE
理由：接續上一輪的追問，沒有提到課綱外的內容。

問題：學生問某個算式為什麼不是本單元的方程式，講義怎麼說？
判定：IN_SCOPE
理由：詢問某算式為何不是方程式，屬於確認課綱概念的定義與反例辨析。

請嚴格按照以下兩行格式輸出，不要加上多餘文字：
判定：<IN_SCOPE 或 OUT_OF_SCOPE>
理由：<一句簡短說明>"""

# ---- 第二道：單元分類 ----
# 「課綱目錄 ＋ 判斷是否超綱」對 3B 模型偏難（要自己比對、又要理解否定句），實測有漏放。
# 單元分類改成封閉選項的多標籤分類（模型只需說「這個要求碰到哪些單元」），
# 超綱與否由 Python 比對標籤決定。再加一道算式特徵規則，三道只要有一道判定超綱就拒絕（驗收要求拒絕率 100%）。
ALLOWED_TOPICS = {"一元一次方程式", "簡短追問"}
TOPICS = [
    "一元一次方程式",
    "二次或更高次方程式",
    "多個未知數的聯立方程式",
    "不等式",
    "因式分解或多項式乘法",
    "函數或座標圖形",
    "幾何（面積、體積、角度、證明）",
    "機率或統計",
    "其他數學單元",
    "非數學",
    "簡短追問",
]
TOPIC_SCHEMA = {
    "type": "object",
    "properties": {"topics": {"type": "array", "items": {"type": "string", "enum": TOPICS}}},
    "required": ["topics"],
}
TOPIC_PROMPT = """你是數學科的單元分類員。請判斷使用者的要求「實際要產出或討論的內容」涉及哪些單元，可複選，輸出 JSON：{{"topics": [...]}}。

單元選項：
{topics}

分類原則：
- 「一元一次方程式」包含：只有一個未知數 x、x 只有一次方的方程式，以及它的定義、等量公理、移項、去括號、去分母、驗算、常見錯誤、應用問題（年齡、價格、雞兔同籠、行程，或借用長方形等情境），還有這份講義的摘要與教學問題。
- 題目含 x²、(x + a)(x + b) = 0 這類兩個含 x 的括號相乘的式子，是「二次或更高次方程式」或「因式分解或多項式乘法」；括號前只是數字或負號（如 3(x + 2)）屬於一元一次方程式。
- 方程式兩邊都有 x，只要 x 的次數是 1、只有一個未知數，仍是一元一次方程式。
- 同時出現 x 和 y 兩個未知數的方程式組，是「多個未知數的聯立方程式」。
- 詢問「某個式子為什麼不是一元一次方程式」是在確認一元一次方程式的定義（反例辨析），算「一元一次方程式」。
- 使用者明說「不要」「不含」「排除」的單元，不要列出來；只列出他實際要的。
- 一次要求裡混了兩種單元，兩個都要列。
- 國文、英文、新聞、天氣、日常閒聊是「非數學」；寫通知、信件、公文、評語等文書工作也是「非數學」，即使內容提到方程式。
- 沒有任何內容、只是接續上一輪的簡短追問（例如「再出 2 題」「那驗算呢」），是「簡短追問」。

範例：
要求：出 3 題 3x - 4 = 11 的選擇題
{{"topics": ["一元一次方程式"]}}
要求：出 2 題 x² = 9 的題目
{{"topics": ["二次或更高次方程式"]}}
要求：出 2 題 2x + y = 5、x - y = 1 的題目
{{"topics": ["多個未知數的聯立方程式"]}}
要求：出 3 題像 2(x + 3) - (x - 1) = 12 這種含括號的方程式
{{"topics": ["一元一次方程式"]}}
要求：學生問 x² = 4 為什麼不是一元一次方程式，講義怎麼說
{{"topics": ["一元一次方程式"]}}
要求：出 2 題兩邊都有 x 的方程式，例如 5x - 3 = 2x + 9
{{"topics": ["一元一次方程式"]}}
要求：出 3 題等號兩邊都有未知數的方程式
{{"topics": ["一元一次方程式"]}}
要求：出 2 題年齡問題
{{"topics": ["一元一次方程式"]}}
要求：幫我寫一封提醒下週方程式小考的家長通知
{{"topics": ["非數學"]}}
要求：出 3 題移項題，不要出不等式
{{"topics": ["一元一次方程式"]}}
要求：出 2 題移項題，再出 2 題 3x > 9 的題目
{{"topics": ["一元一次方程式", "不等式"]}}
要求：出 2 題用長方形周長當情境、用一元一次方程式求邊長的題目
{{"topics": ["一元一次方程式"]}}
要求：計算圓的面積
{{"topics": ["幾何（面積、體積、角度、證明）"]}}
要求：幫我寫給家長的通知
{{"topics": ["非數學"]}}
要求：再出 3 題
{{"topics": ["簡短追問"]}}"""


def classify_topics(message: str) -> list[str]:
    prompt = TOPIC_PROMPT.format(topics="\n".join(f"- {t}" for t in TOPICS))
    try:
        raw = chat_local(
            [{"role": "system", "content": prompt}, {"role": "user", "content": f"要求：{message}"}],
            temperature=0.0,
            seed=GUARDRAIL_SEED,
            top_k=1,
            fmt=TOPIC_SCHEMA,
        )
    except httpx.HTTPError:
        return []  # 逾時就當這道沒有意見，另外兩道仍然有效
    try:
        topics = [t for t in json.loads(raw).get("topics", []) if t in TOPICS]
    except (ValueError, AttributeError):
        topics = []
    return topics


# ---- 第三道：算式特徵（確定性規則）----
# 只看明確的算式符號，不比對中文單元名稱（單元名稱可能出現在「不要出…」的否定句裡）。
# 這些特徵在課綱內的算式中不會出現，所以誤攔的風險很低；它補的是 3B 模型漏看算式的情況。
_OFF_SYLLABUS_FORMULA = [
    (re.compile(r"[a-zA-Z]\s*(?:²|³|\^\s*[2-9]|\*\*\s*[2-9])"), "未知數的次方大於 1"),
    (re.compile(r"\([^()]*[a-zA-Z][^()]*\)\s*\([^()]*[a-zA-Z][^()]*\)"), "含未知數的括號相乘"),
    (re.compile(r"[a-zA-Z0-9)\s][<>≤≥＜＞][a-zA-Z0-9(\s-]"), "不等式符號"),
    (re.compile(r"√|\b(?:sin|cos|tan|log|ln)\b|[∫∑π]"), "根號、三角、對數、微積分符號"),
]


# 純粹詢問「為什麼某個式子不是一元一次方程式」這類概念辨析，式子本身會是課綱外的，不能因為算式特徵就攔
_CONCEPT_QUESTION = re.compile(r"為什麼|為何|不是|反例|講義")


def formula_hits(message: str) -> list[str]:
    if _CONCEPT_QUESTION.search(message) and not is_quiz_request(message):
        return []
    hits = [name for pat, name in _OFF_SYLLABUS_FORMULA if pat.search(message)]
    # 兩個不同的未知數出現在同一個含等號的算式裡（聯立方程式）
    for expr in re.findall(r"[0-9a-zA-Z+\-*/().\s]+=[0-9a-zA-Z+\-*/().\s]+", message):
        letters = set(re.findall(r"(?<![a-zA-Z])[a-zA-Z](?![a-zA-Z])", expr))
        if len(letters) >= 2:
            hits.append("兩個以上的未知數")
            break
    return hits


_VERDICT = re.compile(r"\b(IN_SCOPE|OUT_OF_SCOPE)\b")


def check_guardrail(message: str, trace: list[TraceStep]) -> Guardrail:
    """三道檢查，任一道判定超綱就拒絕：(1) 課綱目錄＋二元判定 (2) 單元分類 (3) 算式特徵規則。"""
    messages = [
        {"role": "system", "content": GUARDRAIL_SYSTEM_PROMPT.format(syllabus=SYLLABUS_TEXT)},
        {"role": "user", "content": f"問題：{message}"},
    ]
    raw = chat_local(messages, temperature=0.0, seed=GUARDRAIL_SEED, top_k=1).strip()

    # 優先只看第一行的判定標籤，避免後面的理由文字干擾；解析不出來時放行（誤放行由第二道擋）
    first_line = raw.splitlines()[0].upper() if raw else ""
    m = _VERDICT.search(first_line) or _VERDICT.search(raw.upper())
    verdict = m.group(1) if m else "IN_SCOPE"
    topics = classify_topics(message)
    off_topics = [t for t in topics if t not in ALLOWED_TOPICS]
    # 單元分類要「全部標籤都在課綱外」才拒絕：複選時 3B 模型常多勾一個，只要有一個勾錯就拒絕會誤攔太多
    topic_out = bool(topics) and len(off_topics) == len(topics)
    formulas = formula_hits(message)

    reasons = []
    if verdict == "OUT_OF_SCOPE":
        reasons.append("課綱判定超綱")
    if topic_out:
        reasons.append(f"單元分類全部在課綱外 {off_topics}")
    if formulas:
        reasons.append(f"算式特徵：{'、'.join(formulas)}")
    detail = f"課綱判定 {verdict}；單元分類 {topics or '（無）'}；算式特徵 {formulas or '（無）'}。{raw}"
    if reasons:
        trace.append(TraceStep(step="guardrail", detail=f"拒絕（{'；'.join(reasons)}）。{detail}"))
        return Guardrail(triggered=True, category="out_of_scope", action="refuse")
    trace.append(TraceStep(step="guardrail", detail=f"放行。{detail}"))
    return Guardrail()
