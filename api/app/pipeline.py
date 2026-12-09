"""主要流程（只做調度，功能在各模組）：

  護欄（guardrail.py）→ 意圖（teacher/intent.py）
    ├─ 出題：檢索 → 逐題生成 → Fact Critic（teacher/questions.py、critic.py）→ 只回傳 pass 的題目
    └─ 問答／摘要：檢索（或依「N-N 節」取整節）→ 生成
"""

from collections import defaultdict

from .config import LOCAL_MODEL, QUIZ_TOP_K
from .guardrail import check_guardrail
from .llm import chat_local
from .rag.retrieve import retrieve as rag_retrieve
from .rag.retrieve import section_chunks
from .schemas import ChatResponse, Source, TraceStep
from .teacher.intent import effective_query, is_quiz_request, parse_count
from .teacher.questions import format_quiz, generate_quiz

SYSTEM_PROMPT = """你是國中數學教師的 AI 助教，教材是「一元一次方程式」講義。請用繁體中文回答。
規則：
1. 只能依據下方【參考資料】回答，不可使用資料以外的知識，也不可自行補充或推測。
2. 資料中沒有的內容，直接說「教材中沒有提到」。
3. 回答中引用內容時，在句尾標註段落 id，例如 [1-3-3]。
4. 算式用純文字書寫（例如 3x + 5 = 20），不要使用 LaTeX。
5. 摘要或整理時，涵蓋參考資料中每一段的重點，並維持教材的原意。

【參考資料】
{context}"""

REFUSE_ANSWER = "抱歉，我是國中「一元一次方程式」單元的教師 AI 助教，此問題超出本單元教材範圍，無法提供協助。"

# session_id → 對話歷史。重啟就會消失，有需要請自行換成持久化儲存
_history: dict[str, list[dict]] = defaultdict(list)


def retrieve_chunks(query: str, trace: list[TraceStep], k: int | None = None) -> list:
    """問題含「N-N 節」就取整節，否則走 RAG 檢索（版本由 RAG_VERSION 決定）。"""
    whole = section_chunks(query)
    if whole:
        chunks = whole
        detail = "依節號取得整節：" + ", ".join(c.id for c in whole)
    else:
        hits = rag_retrieve(query, k) if k else rag_retrieve(query)
        chunks = [c for c, _ in hits]
        detail = ", ".join(f"{c.id}({score:.3f})" for c, score in hits)
    trace.append(TraceStep(step="retrieve", detail=detail))
    return chunks


def to_sources(chunks: list) -> list[Source]:
    # 一塊涵蓋多段時，每段各列一筆（目前一塊只有一段）
    return [Source(id=i, text=c.text) for c in chunks for i in c.ids]


def handle(session_id: str, message: str) -> ChatResponse:
    trace: list[TraceStep] = []
    history = _history[session_id]

    guardrail = check_guardrail(message, trace)
    if guardrail.triggered and guardrail.action == "refuse":
        trace.append(TraceStep(step="generate", detail="護欄已攔截，直接回傳拒答訊息"))
        return ChatResponse(answer=REFUSE_ANSWER, route="local", guardrail=guardrail, trace=trace)

    query = effective_query(history, message)
    if query != message:
        trace.append(TraceStep(step="intent", detail=f"判定為追問，檢索時補上上一句：{query}"))

    # 意圖與題數只看這一句（「那驗算呢？」不該因為上一句是出題就被當成出題）；補上上一句的 query 只用來檢索
    if is_quiz_request(message):
        return handle_quiz(session_id, message, query, guardrail, trace)

    trace.append(TraceStep(step="intent", detail="判定為問答／摘要"))
    chunks = retrieve_chunks(query, trace)
    sources = to_sources(chunks)
    context = "\n\n".join(f"[{s.id}] {s.text}" for s in sources)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(context=context or "（無）")},
        *history,
        {"role": "user", "content": message},
    ]
    answer = chat_local(messages)
    trace.append(TraceStep(step="generate", detail=f"使用地端模型 {LOCAL_MODEL}"))

    history += [{"role": "user", "content": message}, {"role": "assistant", "content": answer}]
    return ChatResponse(answer=answer, route="local", guardrail=guardrail, sources=sources, trace=trace)


def handle_quiz(session_id, message, query, guardrail, trace) -> ChatResponse:
    count = parse_count(message)
    trace.append(TraceStep(step="intent", detail=f"判定為出題，題數 {count}"))
    chunks = retrieve_chunks(query, trace, QUIZ_TOP_K)
    questions, routes = generate_quiz(query, count, chunks, trace)
    trace.append(TraceStep(step="critic", detail=f"Fact Critic 共放行 {len(questions)}／{count} 題"))

    answer = format_quiz(questions, count)
    history = _history[session_id]
    history += [{"role": "user", "content": message}, {"role": "assistant", "content": answer}]
    return ChatResponse(
        answer=answer,
        route="api" if "api" in routes else "local",
        guardrail=guardrail,
        sources=to_sources(chunks),
        trace=trace,
        questions=questions,
    )
