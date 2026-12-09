"""出題與 Fact Critic 的離線自我檢查（不需要 Ollama、不需啟動 api）。

檢查：
1. mathcheck 解方程式、解析選項、修正標錯的答案。
2. 每個教材範本各抽樣 1000 次：選項互不相同、答案由獨立的程式驗算確認，並通過 Fact Critic。
3. 題數與追問的解析規則（intent）。

用法：uv run python scripts/test_quiz.py
"""

import random
import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api.app.teacher.critic import check_question
from api.app.teacher.intent import effective_query, is_quiz_request, parse_count
from api.app.teacher.mathcheck import parse_option, solve_linear, verify_answer
from api.app.teacher.templates import TEMPLATES, build_from_template

failures: list[str] = []


def check(name: str, cond: bool) -> None:
    if not cond:
        failures.append(name)
        print(f"FAIL  {name}")


# 1. mathcheck
check("3x + 5 = 20 → 5", solve_linear("3x + 5 = 20") == 5)
check("括號 3(x+2)-2(x-1)=15 → 7", solve_linear("3(x+2)-2(x-1)=15") == 7)
check("分數 x/2 + x/3 = 10 → 12", solve_linear("x/2 + x/3 = 10") == 12)
check("恆等式沒有唯一解", solve_linear("2x + 1 = 2x + 1") is None)
check("二次式不處理", solve_linear("x² = 4") is None)
check("選項 25/3", parse_option("25/3") == Fraction(25, 3))
check("選項 x = -2", parse_option("x = -2") == -2)
check("非數字選項", parse_option("設、列、解") is None)
status, _, ans, _ = verify_answer("解方程式 3x + 5 = 20，x = ？", ["3", "5", "15", "25/3"], 0)
check("標錯答案會被改正", status == "fixed" and ans == 1)
status, *_ = verify_answer("解方程式 3x + 5 = 20，驗算時代入左式的值", ["1", "2", "3", "4"], 0)
check("問的不是 x 就不驗算", status == "na")

# 2. 範本
rng = random.Random(0)
valid_ids = {i for t in TEMPLATES for i in t.ids}
for t in TEMPLATES:
    for _ in range(1000):
        q = build_from_template(t, t.ids[0], rng)
        res = check_question(q, "", valid_ids)
        if res.critic.verdict != "pass":
            check(f"範本 {t.name}：{res.critic.notes}", False)
            break
print(f"範本 {len(TEMPLATES)} 個 × 1000 次抽樣完成")

# 3. intent
for msg, quiz, n in [
    ("幫我出 5 題一元一次方程式的選擇題", True, 5),
    ("出五題", True, 5),
    ("出幾題買筆的題目", True, 3),
    ("出一份 5 題的小考", True, 5),
    ("出 3 題像 3(x+2)-2(x-1)=15 這種題目", True, 3),
    ("我要 2 題價格問題", True, 2),
    ("出十二題", True, 10),
    ("哪個例題適合示範等量公理？", False, 3),
    ("第 3 題怎麼解", False, 3),
    ("整理 1-3 節重點", False, 3),
]:
    check(f"intent：{msg}", is_quiz_request(msg) == quiz and (not quiz or parse_count(msg) == n))
hist = [{"role": "user", "content": "出 2 題移項"}, {"role": "assistant", "content": "..."}]
check("追問補上上一句", effective_query(hist, "那驗算呢？") == "出 2 題移項 那驗算呢？")
check("完整問題不補", effective_query(hist, "請說明等量公理的內容") == "請說明等量公理的內容")

print("全部通過" if not failures else f"失敗 {len(failures)} 項")
sys.exit(1 if failures else 0)
