"""把通過查核的題目排成給使用者看的文字。"""

from ..schemas import Question
from .critic import LABELS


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
