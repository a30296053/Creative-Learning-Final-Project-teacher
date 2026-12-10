"""請模型依一個教材段落出一題。這裡只負責產生草稿，能不能用由 Fact Critic（critic.py）決定。"""

import json
import re

import httpx

from ..config import QUIZ_BACKEND, QUIZ_TEMPERATURE
from ..llm import chat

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
