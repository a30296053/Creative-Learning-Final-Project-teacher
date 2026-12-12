"""出題流程：模型出題 → Fact Critic → 範本補位。題目一律要過 Fact Critic，只回傳 pass 的。"""

import random
import re

from ..config import QUIZ_ATTEMPT_FACTOR
from ..schemas import Question, TraceStep
from .critic import check_question
from .llm_question import generate_one
from .templates import build_from_template, templates_for


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


def shuffle_options(q: dict, rng: random.Random) -> None:
    """3B 模型的正解幾乎都放在同一個位置；驗證過答案之後再隨機打亂，並同步改 answer index。"""
    correct = q["options"][q["answer"]]
    rng.shuffle(q["options"])
    q["answer"] = q["options"].index(correct)


def generate_quiz(
    request: str,
    count: int,
    chunks: list,  # list[Chunk]，檢索到的教材段落
    trace: list[TraceStep],
) -> tuple[list[Question], set[str]]:
    """回傳 (通過查核的題目, 實際用到的 route 集合)。

    兩階段，題目一律要過 Fact Critic：
    1. 模型出題（照使用者的要求），只收「程式能驗算」的題目（雲端模型出的題另有 LLM 查核）。
    2. 湊不滿題數時，用教材範本題補位（範本對應檢索到的段落，答案由程式計算）。
    """
    valid_ids = {i for c in chunks for i in c.ids}
    pool = [(i, c.text) for c in chunks for i in c.ids]
    rng = random.Random()
    state = _Quiz(count, valid_ids, rng, trace)

    if pool:
        for attempt in range(count * QUIZ_ATTEMPT_FACTOR):
            if state.done:
                break
            sid, source = pool[attempt % len(pool)]
            label = f"模型出題 {attempt + 1}（{sid}）"
            q = generate_one(request, sid, source, state.previous)
            if q is None:
                trace.append(TraceStep(step="generate", detail=f"{label}：模型逾時或輸出不是合法 JSON，重試"))
                continue
            state.try_add(q, source, label, allow_llm_only=q["origin"] == "api")

        # 階段 2：範本補位。每個檢索到的段落輪流出，沒有對應範本的段落跳過
        if not state.done:
            trace.append(
                TraceStep(
                    step="generate", detail=f"模型出題通過 {len(state.questions)}／{count} 題，改用教材範本題補足"
                )
            )
        for attempt in range(count * 6):
            if state.done:
                break
            sid, source = pool[attempt % len(pool)]
            options = templates_for(sid)
            if not options:
                continue
            tpl = (
                options[(attempt // len(pool)) % len(options)]
                if attempt < len(pool) * len(options)
                else rng.choice(options)
            )
            q = build_from_template(tpl, sid, rng)
            state.try_add(q, source, f"範本 {tpl.name}（{sid}）", allow_llm_only=False)
    return state.questions, state.routes


class _Quiz:
    """累積通過查核的題目，並負責去重（題幹、方程式）。"""

    def __init__(self, count, valid_ids, rng, trace):
        self.count, self.valid_ids, self.rng, self.trace = count, valid_ids, rng, trace
        self.questions: list[Question] = []
        self.previous: list[str] = []
        self.seen_eqs: set[str] = set()
        self.routes: set[str] = set()

    @property
    def done(self) -> bool:
        return len(self.questions) >= self.count

    def try_add(self, q: dict, source: str, label: str, allow_llm_only: bool) -> None:
        eq_key = _norm(q.get("equation", ""))
        if any(_norm(q["stem"]) == _norm(p) for p in self.previous) or (eq_key and eq_key in self.seen_eqs):
            self.trace.append(TraceStep(step="generate", detail=f"{label}：與已出過的題目重複，略過"))
            return
        res = check_question(q, source, self.valid_ids, allow_llm_only)
        self.routes.add(res.route)
        if res.critic.verdict != "pass":
            self.trace.append(TraceStep(step="critic", detail=f"{label}：fail，丟棄 — {res.critic.notes}"))
            return
        q["answer"] = res.answer
        if q.get("origin") != "template":  # 範本題的選項建立時已打亂
            shuffle_options(q, self.rng)
        self.questions.append(
            Question(
                stem=q["stem"], options=q["options"], answer=q["answer"], source_ids=q["source_ids"], critic=res.critic
            )
        )
        self.previous.append(q["stem"])
        if eq_key:
            self.seen_eqs.add(eq_key)
        self.trace.append(
            TraceStep(step="critic", detail=f"{label}：pass（第 {len(self.questions)} 題）— {res.critic.notes}")
        )
