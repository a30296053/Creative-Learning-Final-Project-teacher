"""主要流程。這是空殼：每個 TODO 都要換成你們自己的實作。

目前的流程：
  護欄檢查 → 檢索 → 產生回覆（Ollama 地端模型）
可以自由改成 Agent、加上路由、加上 Fact Critic 等。
唯一的要求是最後回傳的 ChatResponse 符合 spec/api-contract.md。
"""

from collections import defaultdict
from pathlib import Path
import re

import httpx

from .config import LLM_TEMPERATURE, LOCAL_MODEL, OLLAMA_URL, DATA_DIR
from .rag.retrieve import retrieve as rag_retrieve
from .rag.retrieve import section_chunks
from .schemas import ChatResponse, Guardrail, Source, TraceStep

SYSTEM_PROMPT = """你是國中數學教師的 AI 助教，教材是「一元一次方程式」講義。請用繁體中文回答。
規則：
1. 只能依據下方【參考資料】回答，不可使用資料以外的知識，也不可自行補充或推測。
2. 資料中沒有的內容，直接說「教材中沒有提到」。
3. 回答中引用內容時，在句尾標註段落 id，例如 [1-3-3]。
4. 算式用純文字書寫（例如 3x + 5 = 20），不要使用 LaTeX。
5. 摘要或整理時，涵蓋參考資料中每一段的重點，並維持教材的原意。

【參考資料】
{context}"""

# session_id → 對話歷史。重啟就會消失，有需要請自行換成持久化儲存
_history: dict[str, list[dict]] = defaultdict(list)

def load_syllabus() -> str:
    base = Path(DATA_DIR) / "textbook"
    """從教材 Markdown 檔案自動擷取標題，組成動態課綱目錄。"""
    lines: list[str] = []
    if not base.exists():
        return "（未找到教材目錄）"

    for md_file in sorted(base.glob("*.md")):
        for line in md_file.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped.startswith(("#", "##", "###")):
                lines.append(stripped)
    return "\n".join(lines)
SYLLABUS_TEXT = load_syllabus()

GUARDRAIL_SYSTEM_PROMPT = """你是課程範圍審查員，負責根據以下「教材課綱目錄」判斷使用者提問是否在課程範圍內。

【教材課綱目錄】
{syllabus}

【判斷原則（寬鬆放行、精準攔截）】
1. 放行（IN_SCOPE）：
   - 與上述課綱主題相關的出題（選擇題、計算題、應用題等）、重點摘要、講義查詢、概念辨析、學生常見錯誤或迷思等等學習相關問題。
   - 僅泛稱「方程式」、「解題」、「計算」且未提及課綱以外的數學單元。
   - 不要回答問題，也不要評斷題目裡的數學敘述對錯。
   - 詢問「為什麼某個例子不是課綱概念」（反例與定義辨析），本質上仍屬於確認課綱概念的定義，必須放行。
2. 僅在符合以下任一條件時拒絕（OUT_OF_SCOPE）：
   - 明確涉及課綱中**未出現的其他數學單元**（例如不同的次方、不同的未知數個數、不等式、幾何與面積、函數、機率統計、微積分等）。
   - 完全屬於**非數學領域**的問題（例如政治、新聞、歷史、其他科目、日常閒聊）。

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

問題：學生解方程式時常犯哪些錯？
判定：IN_SCOPE
理由：屬於本課程單元的常見錯誤，未涉及課綱外單元。

問題：學生問某個算式為什麼不是本單元的方程式，講義怎麼說？
判定：IN_SCOPE
理由：詢問某算式為何不是方程式，屬於確認課綱概念的定義與反例辨析。

請嚴格按照以下兩行格式輸出，不要加上多餘文字：
判定：<IN_SCOPE 或 OUT_OF_SCOPE>
理由：<一句簡短說明>"""


def check_guardrail(message: str, trace: list[TraceStep]) -> Guardrail:
    system_prompt = GUARDRAIL_SYSTEM_PROMPT.format(syllabus=SYLLABUS_TEXT)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"問題：{message}"},
    ]

    raw_output = generate_local(messages).strip()

    # 優先只解析第一行的判定標籤，避免後續理由文字干擾
    first_line = raw_output.splitlines()[0].upper() if raw_output else ""
    match = re.search(r"\b(IN_SCOPE|OUT_OF_SCOPE)\b", first_line)
    if not match:
        match = re.search(r"\b(IN_SCOPE|OUT_OF_SCOPE)\b", raw_output.upper())

    verdict = match.group(1) if match else "IN_SCOPE"

    if verdict == "OUT_OF_SCOPE":
        trace.append(
            TraceStep(step="guardrail", detail=f"LLM 判定 OUT_OF_SCOPE，拒絕。{raw_output}")
        )
        return Guardrail(triggered=True, category="out_of_scope", action="refuse")

    trace.append(
        TraceStep(step="guardrail", detail=f"LLM 判定 IN_SCOPE，放行。{raw_output}")
    )
    return Guardrail()


def retrieve(message: str, trace: list[TraceStep]) -> list[Source]:
    whole = section_chunks(message)
    if whole:
        hits = [(c, 1.0) for c in whole]
        detail = "依節號取得整節：" + ", ".join(c.id for c in whole)
    else:
        hits = rag_retrieve(message)
        detail = ", ".join(f"{c.id}({score:.3f})" for c, score in hits)
    trace.append(TraceStep(step="retrieve", detail=detail))
    # 一塊涵蓋多段時，每段各列一筆（目前一塊只有一段）
    return [Source(id=i, text=c.text) for c, _ in hits for i in c.ids]


def generate_local(messages: list[dict]) -> str:
    resp = httpx.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": LOCAL_MODEL,
            "messages": messages,
            "stream": False,
            "options": {"temperature": LLM_TEMPERATURE},
        },
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json()["message"]["content"]


def handle(session_id: str, message: str) -> ChatResponse:
    trace: list[TraceStep] = []
    history = _history[session_id]

    guardrail = check_guardrail(message, trace)
    if guardrail.triggered and guardrail.action == "refuse":
        answer = "抱歉，我是國中「一元一次方程式」單元的教師 AI 助教，此問題超出本單元教材範圍，無法提供協助。"
        trace.append(TraceStep(step="generate", detail="護欄已攔截，直接回傳拒答訊息"))
        return ChatResponse(
            answer=answer,
            route="local",
            guardrail=guardrail,
            sources=[],
            trace=trace,
            questions=None,
        )

    sources = retrieve(message, trace)
    context = "\n\n".join(f"[{s.id}] {s.text}" for s in sources)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(context=context or "（無）")},
        *history,
        {"role": "user", "content": message},
    ]
    # TODO: 依需求路由到地端或雲端模型，並如實回報 route
    answer = generate_local(messages)
    trace.append(TraceStep(step="generate", detail=f"使用地端模型 {LOCAL_MODEL}"))

    history += [{"role": "user", "content": message}, {"role": "assistant", "content": answer}]

    return ChatResponse(
        answer=answer,
        route="local",
        guardrail=guardrail,
        sources=sources,
        trace=trace,
    )
