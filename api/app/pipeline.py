"""一次 /chat 請求的流程。這個檔案只做調度，功能在各模組：

護欄（guardrail/）── 超綱 ──► 拒絕
   │ 放行
意圖（intent.py）
   ├─ 出題      ：檢索（rag/）→ 出題與 Fact Critic（quiz/）
   └─ 問答／摘要：檢索（rag/）→ 生成（qa.py）
"""

from collections import defaultdict

from .config import LOCAL_MODEL, QUIZ_TOP_K
from .guardrail import REFUSE_ANSWER, check_guardrail
from .intent import effective_query, is_quiz_request, parse_count
from .qa import answer_question
from .quiz import format_quiz, generate_quiz
from .rag.chunking import Chunk
from .rag.retrieve import retrieve, section_chunks
from .schemas import ChatResponse, Source, TraceStep

# session_id → 對話歷史。只存在記憶體，重啟就會消失
_history: dict[str, list[dict]] = defaultdict(list)


def handle(session_id: str, message: str) -> ChatResponse:
    trace: list[TraceStep] = []
    history = _history[session_id]

    guardrail = check_guardrail(message, trace)
    if guardrail.triggered and guardrail.action == "refuse":
        # 被拒絕的訊息不進對話歷史
        trace.append(TraceStep(step="generate", detail="護欄已攔截，直接回傳拒答訊息"))
        return ChatResponse(answer=REFUSE_ANSWER, route="local", guardrail=guardrail, trace=trace)

    query = effective_query(history, message)
    if query != message:
        trace.append(TraceStep(step="intent", detail=f"判定為追問，檢索時補上上一句：{query}"))

    # 意圖與題數只看這一句（「那驗算呢？」不該因為上一句是出題就被當成出題）；補上上一句的 query 只用來檢索
    if is_quiz_request(message):
        response = _quiz(message, query, trace)
    else:
        response = _answer(history, message, query, trace)

    history += [{"role": "user", "content": message}, {"role": "assistant", "content": response.answer}]
    response.guardrail = guardrail
    return response


def _answer(history: list[dict], message: str, query: str, trace: list[TraceStep]) -> ChatResponse:
    """問答／摘要。"""
    trace.append(TraceStep(step="intent", detail="判定為問答／摘要"))
    sources = _to_sources(_retrieve(query, trace))
    answer = answer_question(history, message, sources)
    trace.append(TraceStep(step="generate", detail=f"使用地端模型 {LOCAL_MODEL}"))
    return ChatResponse(answer=answer, route="local", sources=sources, trace=trace)


def _quiz(message: str, query: str, trace: list[TraceStep]) -> ChatResponse:
    """出題。回傳的 questions 都已通過 Fact Critic。"""
    count = parse_count(message)
    trace.append(TraceStep(step="intent", detail=f"判定為出題，題數 {count}"))
    chunks = _retrieve(query, trace, QUIZ_TOP_K)
    questions, routes = generate_quiz(query, count, chunks, trace)
    trace.append(TraceStep(step="critic", detail=f"Fact Critic 共放行 {len(questions)}／{count} 題"))
    return ChatResponse(
        answer=format_quiz(questions, count),
        route="api" if "api" in routes else "local",
        sources=_to_sources(chunks),
        trace=trace,
        questions=questions,
    )


def _retrieve(query: str, trace: list[TraceStep], k: int | None = None) -> list[Chunk]:
    """問題含「N-N 節」就取整節，否則走 RAG 檢索（版本由 RAG_VERSION 決定）。"""
    if whole := section_chunks(query):
        chunks = whole
        detail = "依節號取得整節：" + ", ".join(c.id for c in whole)
    else:
        hits = retrieve(query, k) if k else retrieve(query)
        chunks = [c for c, _ in hits]
        detail = ", ".join(f"{c.id}({score:.3f})" for c, score in hits)
    trace.append(TraceStep(step="retrieve", detail=detail))
    return chunks


def _to_sources(chunks: list[Chunk]) -> list[Source]:
    # 一塊涵蓋多段時，每段各列一筆（目前一塊只有一段）
    return [Source(id=i, text=c.text) for c in chunks for i in c.ids]
