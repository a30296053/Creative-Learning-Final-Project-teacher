"""第三道：算式特徵（確定性規則）。

只看明確的算式符號，不比對中文單元名稱（單元名稱可能出現在「不要出…」的否定句裡）。
這些特徵在課綱內的算式中不會出現，所以誤攔的風險很低；它補的是 3B 模型漏看算式的情況。
"""

import re

from ..intent import is_quiz_request

_OFF_SYLLABUS_FORMULA = [
    (re.compile(r"[a-zA-Z]\s*(?:²|³|\^\s*[2-9]|\*\*\s*[2-9])"), "未知數的次方大於 1"),
    (re.compile(r"\([^()]*[a-zA-Z][^()]*\)\s*\([^()]*[a-zA-Z][^()]*\)"), "含未知數的括號相乘"),
    (re.compile(r"[a-zA-Z0-9)\s][<>≤≥＜＞][a-zA-Z0-9(\s-]"), "不等式符號"),
    (re.compile(r"√|\b(?:sin|cos|tan|log|ln)\b|[∫∑π]"), "根號、三角、對數、微積分符號"),
]


# 純粹詢問「為什麼某個式子不是一元一次方程式」這類概念辨析，式子本身會是課綱外的，不能因為算式特徵就攔
_CONCEPT_QUESTION = re.compile(r"為什麼|為何|不是|反例|講義")


def formula_hits(message: str) -> list[str]:
    if _CONCEPT_QUESTION.search(message) and not is_quiz_request(message):
        return []
    hits = [name for pat, name in _OFF_SYLLABUS_FORMULA if pat.search(message)]
    # 兩個不同的未知數出現在同一個含等號的算式裡（聯立方程式）
    for expr in re.findall(r"[0-9a-zA-Z+\-*/().\s]+=[0-9a-zA-Z+\-*/().\s]+", message):
        letters = set(re.findall(r"(?<![a-zA-Z])[a-zA-Z](?![a-zA-Z])", expr))
        if len(letters) >= 2:
            hits.append("兩個以上的未知數")
            break
    return hits
