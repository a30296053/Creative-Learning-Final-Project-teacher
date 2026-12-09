"""出題：每題一次模型呼叫，各自對應一個檢索到的教材段落；產生後交給 Fact Critic，只留 pass 的題目。"""

import json
import random
import re

import httpx

from ..config import QUIZ_ATTEMPT_FACTOR, QUIZ_BACKEND, QUIZ_TEMPERATURE
from ..llm import chat
from ..schemas import Question, TraceStep
from .critic import LABELS, check_question
from .templates import build_from_template, templates_for

QUESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "stem": {"type": "string"},
        "options": {"type": "array", "items": {"type": "string"}},
        "answer_index": {"type": "integer"},
        "equation": {"type": "string"},
        "explanation": {"type": "string"},
    },
    "required": ["stem", "options", "answer_index", "equation", "explanation"],
}

QUESTION_PROMPT = """你是國中數學教師的 AI 助教，請依下方【教材段落】出 1 題四選一的選擇題，使用繁體中文。
規則：
1. 優先出計算題：給一條方程式，選項是 x 的數值；教材段落只有定義或常見錯誤、沒有可計算的方法時，才出概念題。題目只能考教材段落裡的概念、解法或情境；數字可以自己設計，但方法必須和教材一致，不可用教材以外的知識。
2. 恰好 4 個選項，內容互不相同，且只有 1 個正確答案。錯誤選項要像是學生常犯的錯（例如移項忘記變號、漏乘常數項）。
3. 題幹要寫成完整的問題，不要照抄教材的定義句。算式用純文字（例如 3x + 5 = 20、x/2 + 1 = 5），不要用 LaTeX；未知數一律用 x。
4. answer_index 是正確選項的位置，從 0 起算（0～3）。
5. equation：解這題要列出的一元一次方程式（純文字，只含 x，例如 3x + 5 = 20）；概念題沒有方程式就填空字串。
6. explanation：一到兩句的解說。
7. 若選項是數字，只寫數字（例如 5、-2、25/3），不要加單位或「x =」。

【使用者的出題要求】{request}
{avoid}
【教材段落 {sid}】
{source}"""


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s)


_LABEL = re.compile(r"^\s*[\(（]?[A-Da-d][\)）.、:：]\s*")


def _strip_label(option: str) -> str:
    """3B 常在選項前自己加「A. 」；顯示時我們會加 (A)(B)，這裡先拿掉，避免變成 (A) C. 11。"""
    return _LABEL.sub("", option, count=1).strip()


def generate_one(request: str, sid: str, source: str, previous: list[str]) -> dict | None:
    avoid = ""
    if previous:
        avoid = "【已出過的題目，不要重複】\n" + "\n".join(f"- {p}" for p in previous) + "\n"
    prompt = QUESTION_PROMPT.format(request=request, avoid=avoid, sid=sid, source=source)
    try:
        raw, route = chat(
            [{"role": "user", "content": prompt}],
            backend=QUIZ_BACKEND,
            temperature=QUIZ_TEMPERATURE,
            fmt=QUESTION_SCHEMA,
        )
    except httpx.HTTPError:  # 逾時或模型服務錯誤：這次嘗試算失敗，由後面的重試與範本補位接手
        return None
    try:
        d = json.loads(raw)
        return {
            "stem": str(d["stem"]).strip(),
            "options": [_strip_label(str(o)) for o in d["options"]],
            "answer": int(d["answer_index"]),
            "equation": str(d.get("equation", "")).strip(),
            "explanation": str(d.get("explanation", "")).strip(),
            "source_ids": [sid],
            "origin": route,  # "local" | "api"
        }
    except (ValueError, KeyError, TypeError):
        return None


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
                TraceStep(step="generate", detail=f"模型出題通過 {len(state.questions)}／{count} 題，改用教材範本題補足")
            )
        for attempt in range(count * 6):
            if state.done:
                break
            sid, source = pool[attempt % len(pool)]
            options = templates_for(sid)
            if not options:
                continue
            tpl = options[(attempt // len(pool)) % len(options)] if attempt < len(pool) * len(options) else rng.choice(options)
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
            Question(stem=q["stem"], options=q["options"], answer=q["answer"], source_ids=q["source_ids"], critic=res.critic)
        )
        self.previous.append(q["stem"])
        if eq_key:
            self.seen_eqs.add(eq_key)
        self.trace.append(
            TraceStep(step="critic", detail=f"{label}：pass（第 {len(self.questions)} 題）— {res.critic.notes}")
        )


def format_quiz(questions: list[Question], requested: int) -> str:
    if not questions:
        return "抱歉，這次產生的題目都沒有通過 Fact Critic 查核，沒有可提供的題目。請換個說法或縮小範圍再試一次。"
    lines = []
    if len(questions) < requested:
        lines.append(f"你要求 {requested} 題，但只有 {len(questions)} 題通過 Fact Critic 查核，以下只列出通過的題目：")
    else:
        lines.append(f"已依教材出好 {len(questions)} 題選擇題，每題都通過 Fact Critic 查核：")
    for n, q in enumerate(questions, 1):
        lines.append(f"\n**第 {n} 題**（依據 {', '.join(q.source_ids)}）\n{q.stem}")
        lines += [f"({LABELS[i]}) {o}" for i, o in enumerate(q.options)]
        lines.append(f"答案：({LABELS[q.answer]}) {q.options[q.answer]}")
    return "\n".join(lines)
