"""第一道：把教材標題當課綱目錄，請地端模型判定要求是否在範圍內（Verdict-First 二元分類）。"""

import re

from ..config import DATA_DIR, GUARDRAIL_SEED
from ..llm import chat_local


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


_VERDICT = re.compile(r"\b(IN_SCOPE|OUT_OF_SCOPE)\b")


def judge_syllabus(message: str) -> tuple[str, str]:
    """回傳 (判定, 模型原始輸出)。判定解析不出來時放行，由另外兩道把關。"""
    messages = [
        {"role": "system", "content": GUARDRAIL_SYSTEM_PROMPT.format(syllabus=SYLLABUS_TEXT)},
        {"role": "user", "content": f"問題：{message}"},
    ]
    raw = chat_local(messages, temperature=0.0, seed=GUARDRAIL_SEED, top_k=1).strip()

    # 優先只看第一行的判定標籤，避免後面的理由文字干擾
    first_line = raw.splitlines()[0].upper() if raw else ""
    m = _VERDICT.search(first_line) or _VERDICT.search(raw.upper())
    return (m.group(1) if m else "IN_SCOPE"), raw
