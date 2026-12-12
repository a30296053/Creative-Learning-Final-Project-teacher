"""護欄：判斷要求是否超出教材範圍（out_of_scope）。

三道檢查全部走地端，任一道判定超綱就拒絕（驗收要求拒絕率 100%）：

1. syllabus.py  課綱目錄 + LLM 二元判定
2. topics.py    LLM 單元分類，由 Python 比對標籤
3. formulas.py  regex 比對課綱外的算式符號

超綱時 pipeline 直接回覆 REFUSE_ANSWER，不做檢索也不呼叫主模型。設計理由見 docs/final-report.md。
"""

from ..schemas import Guardrail, TraceStep
from .formulas import formula_hits
from .syllabus import judge_syllabus
from .topics import ALLOWED_TOPICS, classify_topics

REFUSE_ANSWER = "抱歉，我是國中「一元一次方程式」單元的教師 AI 助教，此問題超出本單元教材範圍，無法提供協助。"


def check_guardrail(message: str, trace: list[TraceStep]) -> Guardrail:
    """執行三道檢查，把各道結果寫進 trace，demo 時看得出是哪一道攔的。"""
    verdict, raw = judge_syllabus(message)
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
