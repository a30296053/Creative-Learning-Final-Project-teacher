"""Fact Critic：逐題查核，只有 pass 的題目才會輸出。

依序檢查，任何一關不過就是 fail：
1. 結構：四個不同的非空選項、答案 index 在範圍內、source_ids 都是教材存在的段落 id。
2. 程式驗算（mathcheck.py）：用 Python 解方程式確認標準答案；標錯或選項沒有正解時，由程式修正。
   題幹裡的方程式驗算通過就放行；範本題的答案本來就由程式計算，有方程式時再驗一次。
3. LLM 獨立作答：只用於「雲端模型出的、無法靠題幹驗算」的題目，不給標準答案讓查核模型自己選，
   不一致或不屬於教材範圍就退件。地端模型出的這類題目直接不採用。
"""

import json
from dataclasses import dataclass

import httpx

from ..config import CRITIC_BACKEND
from ..llm import chat
from ..schemas import Critic
from .mathcheck import verify_answer

CRITIC_SCHEMA = {
    "type": "object",
    "properties": {
        "chosen": {"type": "string", "enum": ["A", "B", "C", "D"]},
        "supported": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["chosen", "supported", "reason"],
}

# 獨立作答：不給標準答案，讓查核員只憑教材自己選一次；和標準答案不同就退件。
# 對 3B 模型來說，「作答」比「判斷別人的答案對不對」穩定。
CRITIC_PROMPT = """你是嚴格的數學題目查核員。請只依下面的【教材原文】，自己解下面這道選擇題。
1. chosen：你認為正確的選項（A、B、C 或 D）。
2. supported：這題考的概念、解法或情境，是否屬於教材原文的範圍。數字、人物、題型換了沒關係；只有明顯用到教材沒有的方法或單元才算 false，沒有把握時填 true。
3. reason：用繁體中文，不超過 40 字，說明你怎麼選。
輸出 JSON：{{"chosen": "A", "supported": true, "reason": "..."}}

【教材原文】
{source}

【題目】
{stem}
{options}"""

LABELS = "ABCD"


@dataclass
class CriticResult:
    critic: Critic
    answer: int  # 可能被程式驗算改正
    route: str  # 查核實際使用的路徑


def structural_check(q: dict, valid_ids: set[str]) -> str | None:
    """回傳錯誤原因；通過回傳 None。"""
    opts = q.get("options") or []
    if not str(q.get("stem", "")).strip():
        return "題幹是空的"
    if len(opts) != 4 or any(not str(o).strip() for o in opts):
        return "選項不是 4 個非空選項"
    if len({str(o).strip().replace(" ", "") for o in opts}) != 4:
        return "選項有重複"
    if not isinstance(q.get("answer"), int) or not 0 <= q["answer"] < 4:
        return "答案 index 超出範圍"
    ids = q.get("source_ids") or []
    if not ids or any(i not in valid_ids for i in ids):
        return f"source_ids 不是教材中存在的段落 id：{ids}"
    return None


def check_question(q: dict, source_text: str, valid_ids: set[str], allow_llm_only: bool = False) -> CriticResult:
    """allow_llm_only：是否接受「無法程式驗算、只靠 LLM 獨立作答」的題目。

    3B 地端模型自己出的應用題、概念題實測常算錯或題意矛盾，LLM 獨立作答也會跟著附和，所以預設不採用；
    只有雲端模型出的題目才開放這條路。範本題的答案由程式依教材計算，不需要 LLM。
    """
    answer = q["answer"]
    if err := structural_check(q, valid_ids):
        return CriticResult(Critic(verdict="fail", notes=f"結構檢查未過：{err}"), answer, "local")

    if q.get("origin") == "template":
        ids = ", ".join(q["source_ids"])
        if q.get("equation"):  # 範本自己列的方程式，再用獨立的程式驗算一次，防範本寫錯
            status, note, _, _ = verify_answer(q["stem"], q["options"], answer, q["equation"])
            if status != "ok":
                return CriticResult(Critic(verdict="fail", notes=f"範本題自檢未過：{note}"), answer, "local")
            return CriticResult(Critic(verdict="pass", notes=f"教材範本題（{ids}）；{note}"), answer, "local")
        return CriticResult(
            Critic(verdict="pass", notes=f"教材範本題（{ids}）；答案由範本依教材規則計算"), answer, "local"
        )

    status, math_note, answer, options = verify_answer(q["stem"], q["options"], answer, q.get("equation", ""))
    q["answer"], q["options"] = answer, options
    ids = ", ".join(q["source_ids"])
    if status in ("ok", "fixed") and "題幹方程式" in math_note:
        # 題幹的方程式由程式解出，答案不依賴模型；不再讓 3B 模型對「是否屬於教材」投否決票（實測誤殺率太高）
        return CriticResult(Critic(verdict="pass", notes=f"{math_note}；題目依 {ids} 的解法出題"), answer, "local")
    if not allow_llm_only:
        why = "應用題：題幹沒有方程式，方程式是否符合題意無法程式驗證" if "題幹沒有" in math_note else math_note
        return CriticResult(
            Critic(verdict="fail", notes=f"無法程式驗算（{why}），地端模型自己出的題不採用"), answer, "local"
        )
    if err := structural_check(q, valid_ids):  # 修正選項後再確認一次
        return CriticResult(Critic(verdict="fail", notes=f"修正後結構檢查未過：{err}"), answer, "local")

    prompt = CRITIC_PROMPT.format(
        source=source_text,
        stem=q["stem"],
        options="\n".join(f"({LABELS[i]}) {o}" for i, o in enumerate(q["options"])),
    )
    try:
        raw, route = chat(
            [{"role": "user", "content": prompt}],
            backend=CRITIC_BACKEND,
            temperature=0.0,
            seed=42,
            fmt=CRITIC_SCHEMA,
        )
        verdict = json.loads(raw)
        chosen = LABELS.index(str(verdict.get("chosen", "")).strip().upper()[:1])
        supported = bool(verdict.get("supported"))
        reason = str(verdict.get("reason", "")).strip()
    except (ValueError, KeyError, httpx.HTTPError):
        return CriticResult(Critic(verdict="fail", notes="LLM 查核失敗或回傳格式錯誤，保守視為未通過"), answer, "local")

    if not supported:
        return CriticResult(Critic(verdict="fail", notes=f"教材中找不到依據：{reason}"), answer, route)
    if chosen != answer:
        return CriticResult(
            Critic(
                verdict="fail", notes=f"獨立作答選 ({LABELS[chosen]})，與標準答案 ({LABELS[answer]}) 不一致：{reason}"
            ),
            answer,
            route,
        )
    basis = math_note if status in ("ok", "fixed") else "無可程式驗算的方程式"
    return CriticResult(
        Critic(verdict="pass", notes=f"{basis}；LLM 依 {ids} 獨立作答，與標準答案一致：{reason}"), answer, route
    )
