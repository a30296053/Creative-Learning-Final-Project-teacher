"""問答與摘要：只依據檢索到的教材段落回答。"""

from .llm import chat_local
from .schemas import Source

SYSTEM_PROMPT = """你是國中數學教師的 AI 助教，教材是「一元一次方程式」講義。請用繁體中文回答。
規則：
1. 只能依據下方【參考資料】回答，不可使用資料以外的知識，也不可自行補充或推測。
2. 資料中沒有的內容，直接說「教材中沒有提到」。
3. 回答中引用內容時，在句尾標註段落 id，例如 [1-3-3]。
4. 算式用純文字書寫（例如 3x + 5 = 20），不要使用 LaTeX。
5. 摘要或整理時，涵蓋參考資料中每一段的重點，並維持教材的原意。

【參考資料】
{context}"""


def answer_question(history: list[dict], message: str, sources: list[Source]) -> str:
    context = "\n\n".join(f"[{s.id}] {s.text}" for s in sources)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(context=context or "（無）")},
        *history,
        {"role": "user", "content": message},
    ]
    return chat_local(messages)
