"""意圖判斷與追問改寫。規則簡單、可預測，不再多花一次模型呼叫。"""

import re

from ..config import QUIZ_DEFAULT_COUNT, QUIZ_MAX_COUNT

# 「出 3 題」「出幾題」「出一份 5 題的小考」「命題」「小考」；單獨的「選擇題」「例題」不算，避免把問答誤判成出題
_QUIZ = re.compile(r"(?:出|命|要|來|給我|準備|設計|擬|編|產生|生成).{0,8}題|命題|小考|考題|試題|考卷|測驗題")
# 「3 題…」前面沒有動詞也算要題目；「第 3 題怎麼解」是在問某一題，不算
_BARE_COUNT = re.compile(r"(?<!第)(?<!第\s)(?<![\d一二三四五六七八九十])(\d+|[一二兩三四五六七八九十])\s*題")
_COUNT = re.compile(r"(\d+|[零一二兩三四五六七八九十]+)\s*題")
_CN = {"零": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
# 開頭是這些字、或整句很短，視為接續上一輪的追問
_FOLLOWUP = re.compile(r"^(那|再|還有|另外|然後|繼續|接著|剛剛|上面|同樣)")


def is_quiz_request(message: str) -> bool:
    return bool(_QUIZ.search(message)) or bool(_BARE_COUNT.search(message))


def _cn_to_int(s: str) -> int | None:
    if s.isdigit():
        return int(s)
    if s == "十":
        return 10
    if "十" in s:
        tens, _, ones = s.partition("十")
        if (tens and tens not in _CN) or (ones and ones not in _CN):
            return None
        return (_CN[tens] if tens else 1) * 10 + (_CN[ones] if ones else 0)
    return _CN.get(s)


def parse_count(message: str) -> int:
    """從「3 題」「五題」取題數；沒說（如「出幾題」）用預設值，並限制在 1～QUIZ_MAX_COUNT。"""
    for m in _COUNT.finditer(message):
        n = _cn_to_int(m.group(1))
        if n:
            return max(1, min(n, QUIZ_MAX_COUNT))
    return QUIZ_DEFAULT_COUNT


def is_followup(message: str) -> bool:
    return bool(_FOLLOWUP.match(message.strip())) or len(message.strip()) <= 8


def effective_query(history: list[dict], message: str) -> str:
    """追問（如「那驗算呢？」）單獨拿去檢索會找不到，補上上一則使用者訊息。"""
    if not is_followup(message):
        return message
    prev = [m["content"] for m in history if m["role"] == "user"]
    return f"{prev[-1]} {message}" if prev else message
