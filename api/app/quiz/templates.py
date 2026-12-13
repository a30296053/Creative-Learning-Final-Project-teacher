"""教材範本題：每個範本對應教材的一個（或幾個）段落，數字隨機、答案由程式算出，所以保證正確。

為什麼需要它：3B 地端模型出的計算題可以靠 mathcheck 驗算後採用，但應用題、概念題它常自己算錯或題意矛盾，
Fact Critic 擋掉大半後湊不滿題數。範本題是「LLM 出題通過查核的題數不夠」時的補位；
它仍然走同一個 Fact Critic（結構檢查＋程式驗算），trace 也會標明來源是範本。
"""

import random
from collections.abc import Callable
from dataclasses import dataclass
from math import lcm

Builder = Callable[[random.Random], dict]


@dataclass(frozen=True)
class Template:
    name: str
    ids: tuple[str, ...]  # 對應的教材段落 id
    build: Builder


def _lin(a: int, b: int) -> str:
    """ax + b 的文字：lin(3, -5) → '3x - 5'，lin(1, 7) → 'x + 7'。"""
    head = "x" if a == 1 else f"{a}x"
    if b == 0:
        return head
    return f"{head} {'+' if b > 0 else '-'} {abs(b)}"


def _numeric_options(correct: int, rng: random.Random, wrong: tuple[int, ...] = ()) -> tuple[list[str], int]:
    """數字選項：常見錯誤的值優先當錯誤選項，不足的用 ±1、±2、變號補，最後打亂。"""
    pool = [w for w in dict.fromkeys(wrong) if w != correct]
    for v in (-correct, correct + 1, correct - 1, correct + 2, correct - 2, correct * 2, correct + 3):
        if len(pool) >= 3:
            break
        if v != correct and v not in pool:
            pool.append(v)
    opts = pool[:3] + [correct]
    rng.shuffle(opts)
    return [str(o) for o in opts], opts.index(correct)


def _choices(correct: str, wrong: list[str], rng: random.Random) -> tuple[list[str], int]:
    opts = list(dict.fromkeys(wrong))[:3] + [correct]
    rng.shuffle(opts)
    return opts, opts.index(correct)


def _pack(stem, options, answer, equation, explanation) -> dict:
    return {"stem": stem, "options": options, "answer": answer, "equation": equation, "explanation": explanation}


# ---------------- 1-1 代數式與方程式 ----------------
def t_expression(rng):
    k, b = rng.randint(2, 9), rng.randint(2, 9)
    sign, word = rng.choice([("+", "加"), ("-", "減")])
    correct = f"{k}x {sign} {b}"
    wrong = [f"{b}x {sign} {k}", f"{k}(x {sign} {b})", f"x {sign} {k * b}"]
    opts, ans = _choices(correct, wrong, rng)
    return _pack(
        f"某數的 {k} 倍再{word} {b}，用 x 代表這個數，可以寫成下列哪一個式子？",
        opts,
        ans,
        "",
        f"{k} 倍是 {k}x，再{word} {b} 得 {correct}",
    )


def t_is_equation(rng):
    a, b, c = rng.randint(2, 9), rng.randint(2, 9), rng.randint(10, 30)
    correct = f"{_lin(a, b)} = {c}"
    wrong = [_lin(a, b), f"{a} + {b} = {a + b}", f"{_lin(a, -b)}"]
    opts, ans = _choices(correct, wrong, rng)
    return _pack("下列哪一個是方程式？", opts, ans, "", "方程式要有等號，而且含有未知數")


def t_is_linear(rng):
    a, b, c = rng.randint(2, 9), rng.randint(2, 9), rng.randint(5, 30)
    correct = f"{_lin(a, -b)} = {c}"
    wrong = [f"x + y = {c}", f"x² + {b} = {c}", f"{_lin(a, b)}"]
    opts, ans = _choices(correct, wrong, rng)
    return _pack("下列哪一個是一元一次方程式？", opts, ans, "", "一元一次方程式只有一個未知數，且未知數的次數是 1")


def t_solution_check(rng):
    s = rng.randint(2, 12)
    a, b = rng.randint(2, 6), rng.randint(1, 9)
    c = a * s + b
    eq = f"{_lin(a, b)} = {c}"
    opts, ans = _numeric_options(s, rng, (s + 1, s - 1, (c + b) // a if (c + b) % a == 0 else s + 2))
    return _pack(f"下列哪一個 x 的值是方程式 {eq} 的解？", opts, ans, eq, f"把 x = {s} 代入，左式 = {c} = 右式")


# ---------------- 1-2 等量公理 ----------------
def t_add_sub(rng):
    s, a = rng.randint(1, 15), rng.randint(2, 9)
    if rng.random() < 0.5:
        eq, wrong = f"x + {a} = {s + a}", (s + 2 * a, a + s)
    else:
        eq, wrong = f"x - {a} = {s - a}", (s - 2 * a, -a - s)
    opts, ans = _numeric_options(s, rng, wrong)
    return _pack(f"用等量公理解方程式 {eq}，x = ？", opts, ans, eq, "等號兩邊同時加（減）同一個數")


def t_mul_div(rng):
    s, a = rng.randint(2, 12), rng.randint(2, 9)
    if rng.random() < 0.5:
        eq, wrong = f"{a}x = {a * s}", (a * a * s, s + a)
    else:
        r = s  # x/a = r → x = a × r
        s = a * r
        eq, wrong = f"x/{a} = {r}", (r, r // a if r % a == 0 else r + a, r + a)
    opts, ans = _numeric_options(s, rng, wrong)
    return _pack(f"解方程式 {eq}，x = ？", opts, ans, eq, "等號兩邊同時乘（除以）同一個不為 0 的數")


def t_axiom_concept(rng):
    n, m, k = rng.randint(2, 9), rng.randint(2, 9), rng.randint(2, 9)
    correct = "兩邊同時除以 0"
    wrong = [f"兩邊同時加 {n}", f"兩邊同時乘以 {m}", f"兩邊同時減 {k}"]
    opts, ans = _choices(correct, wrong, rng)
    return _pack("對等式 a = b 的兩邊做下列哪一個操作，不能保證等式仍然成立？", opts, ans, "", "除數不可以是 0")


# ---------------- 1-3 移項法則 ----------------
def t_move_add_sub(rng):
    s, a = rng.randint(2, 12), rng.randint(2, 9)
    stem = f"方程式 x + {a} = {s + a}，把 +{a} 移到等號右邊，應寫成哪一個？"
    correct = f"x = {s + a} - {a}"
    wrong = [f"x = {s + a} + {a}", f"x = {a} - {s + a}", f"x = -{s + a} - {a}"]
    opts, ans = _choices(correct, wrong, rng)
    return _pack(stem, opts, ans, "", "移項時原本是「加」的項，移到另一邊變成「減」")


def t_move_mul_div(rng):
    s, a = rng.randint(2, 12), rng.randint(2, 9)
    stem = f"方程式 {a}x = {a * s}，把係數 {a} 移到等號右邊，應寫成哪一個？"
    correct = f"x = {a * s} ÷ {a}"
    wrong = [f"x = {a * s} × {a}", f"x = {a} ÷ {a * s}", f"x = {a * s} - {a}"]
    opts, ans = _choices(correct, wrong, rng)
    return _pack(stem, opts, ans, "", "移項時原本是「乘」的係數，移到另一邊變成「除」")


def t_two_step(rng):
    s, a = rng.randint(2, 10), rng.randint(2, 7)
    b = rng.choice([x for x in range(-9, 10) if x not in (0,)])
    c = a * s + b
    eq = f"{_lin(a, b)} = {c}"
    wrong = ((c + b) // a if (c + b) % a == 0 else s + 1, c - b, s - 1)
    opts, ans = _numeric_options(s, rng, wrong)
    return _pack(f"解方程式 {eq}，x = ？", opts, ans, eq, f"先移項得 {a}x = {c - b}，再除以 {a}")


def t_both_sides(rng):
    s = rng.randint(2, 9)
    c = rng.randint(1, 4)
    a = c + rng.randint(2, 5)
    b = rng.randint(-8, 8)
    d = (a - c) * s + b
    eq = f"{_lin(a, b)} = {_lin(c, d)}"
    opts, ans = _numeric_options(s, rng, (s + 1, -s, s - 1))
    return _pack(f"解方程式 {eq}，x = ？", opts, ans, eq, "把含 x 的項移到一邊、常數移到另一邊，合併後再除")


def t_verify(rng):
    s = rng.randint(2, 9)
    a, b = rng.randint(2, 6), rng.randint(1, 9)
    # 驗算：把解代入，左式的值
    value = a * s + b
    eq = f"{_lin(a, b)} = {value}"
    opts, ans = _numeric_options(value, rng, (a * s - b, a + s + b))
    return _pack(
        f"解方程式 {eq} 得 x = {s}，驗算時把 x = {s} 代入，左式的值是多少？",
        opts,
        ans,
        "",
        "驗算是把解代回原方程式，檢查左右兩邊是否相等",
    )


# ---------------- 1-4 含括號與分數 ----------------
def t_paren(rng):
    s, a = rng.randint(2, 9), rng.randint(2, 5)
    b = rng.randint(1, 6)
    if rng.random() < 0.5:
        eq, c = f"{a}(x - {b}) = {a * (s - b)}", a * (s - b)
        wrong = (s - b, s + b, (c - a * b) // a if (c - a * b) % a == 0 else s + 1)
    else:
        r = rng.randint(1, 3)
        p, q, t = r + 1, rng.randint(1, 4), rng.randint(1, 4)
        c = p * (s + q) - r * (s - t)  # p(x+q) - r(x-t) = c，x 的係數 p - r = 1
        eq = f"{p}(x + {q}) - {r}(x - {t}) = {c}"
        wrong = (c - p * q + r * t, s + 1, s - 1)
    opts, ans = _numeric_options(s, rng, wrong)
    return _pack(f"解方程式 {eq}，x = ？", opts, ans, eq, "先用分配律展開括號，再移項合併")


def t_fraction_sum(rng):
    a, b = rng.choice([(2, 3), (2, 4), (3, 6), (2, 5), (3, 4), (4, 6)])
    k = rng.randint(1, 4)
    s = lcm(a, b) * k
    c = s // a + s // b
    eq = f"x/{a} + x/{b} = {c}"
    opts, ans = _numeric_options(s, rng, (c * (a + b), c * a * b // (a + b) if (c * a * b) % (a + b) == 0 else s + 1))
    return _pack(f"解方程式 {eq}，x = ？", opts, ans, eq, f"兩邊同乘 {lcm(a, b)} 去分母")


def t_fraction_both(rng):
    a, b = rng.sample([2, 3, 4, 5], 2)
    m = rng.randint(1, 4)
    s = rng.randint(2, 9)
    p, q = a * m - s, b * m - s
    eq = f"(x {'+' if p >= 0 else '-'} {abs(p)})/{a} = (x {'+' if q >= 0 else '-'} {abs(q)})/{b}"
    opts, ans = _numeric_options(s, rng, (s + 1, -s, s - 1))
    return _pack(f"解方程式 {eq}，x = ？", opts, ans, eq, f"兩邊同乘 {a * b} 去分母後展開、移項")


def t_common_error(rng):
    kind = rng.choice("ABC")
    if kind == "A":
        a, b, c = rng.randint(2, 5), rng.randint(1, 6), rng.randint(3, 9)
        stem = f"解 x/{a} + {b} = {c} 時，兩邊同乘 {a}，下列哪一個寫法是正確的？"
        correct = f"x + {a * b} = {a * c}"
        wrong = [f"x + {b} = {a * c}", f"x + {a * b} = {c}", f"x + {b} = {c}"]
        why = "去分母時每一項（包含常數項）都要乘"
    elif kind == "B":
        a, b = rng.randint(2, 9), rng.randint(2, 12)
        stem = f"解 x - {a} = {b} 時，把 -{a} 移到等號右邊，下列哪一個寫法是正確的？"
        correct = f"x = {b} + {a}"
        wrong = [f"x = {b} - {a}", f"x = {a} - {b}", f"x = -{b} - {a}"]
        why = "移項要變號：減變加"
    else:
        a = rng.randint(2, 9)
        stem = f"把 -(x - {a}) 的括號展開，下列哪一個結果是正確的？"
        correct = f"-x + {a}"
        wrong = [f"-x - {a}", f"x - {a}", f"x + {a}"]
        why = "括號前是負號，括號內每一項都要變號"
    opts, ans = _choices(correct, wrong, rng)
    return _pack(stem, opts, ans, "", why)


# ---------------- 1-5 應用問題 ----------------
def t_steps(rng):
    if rng.random() < 0.5:
        stem = "解應用問題的五個步驟，依序是下列哪一個？"
        correct = "設、列、解、驗、答"
        wrong = ["列、設、解、驗、答", "設、解、列、答、驗", "設、列、驗、解、答"]
    else:
        stem = "解應用問題時，「檢查解是否合理（例如年齡不能是負數或小數）」是哪一個步驟？"
        correct = "驗"
        wrong = ["設", "列", "答"]
    opts, ans = _choices(correct, wrong, rng)
    return _pack(stem, opts, ans, "", "設、列、解、驗、答")


def t_age(rng):
    t, b, k = rng.randint(2, 12), rng.randint(6, 16), rng.randint(2, 4)
    a = k * (b + t) - t
    while a > 70 or a <= b:
        t, b, k = rng.randint(2, 12), rng.randint(6, 16), rng.randint(2, 4)
        a = k * (b + t) - t
    eq = f"{a} + x = {k}({b} + x)"
    opts, ans = _numeric_options(t, rng, (a - b, a - k * b, t + 1))
    return _pack(
        f"父親今年 {a} 歲，兒子今年 {b} 歲。幾年後父親的年齡會是兒子的 {k} 倍？",
        opts,
        ans,
        eq,
        "設 x 年後，列式後解出 x",
    )


def t_price(rng):
    p, d, m = rng.randint(5, 25), rng.randint(5, 30), rng.randint(2, 4)
    total = m * p + (p + d)
    eq = f"{m}x + (x + {d}) = {total}"
    opts, ans = _numeric_options(p, rng, (p + d, (total - d) // m if (total - d) % m == 0 else p + 1, p - 1))
    return _pack(
        f"買 {m} 枝筆和 1 本筆記本共 {total} 元，筆記本比一枝筆貴 {d} 元。一枝筆多少元？",
        opts,
        ans,
        eq,
        "設一枝筆 x 元，筆記本 (x + d) 元",
    )


def t_chicken_rabbit(rng):
    r, c = rng.randint(3, 12), rng.randint(3, 12)
    h, f = r + c, 4 * r + 2 * c
    eq = f"4x + 2({h} - x) = {f}"
    opts, ans = _numeric_options(r, rng, (c, r + 1, r - 1))
    return _pack(
        f"籠子裡有雞和兔子共 {h} 隻，腳共有 {f} 隻。兔子有幾隻？", opts, ans, eq, "設兔子 x 隻，雞有 (總數 - x) 隻"
    )


def t_travel(rng):
    a, b = rng.choice([(60, 180), (50, 150), (40, 120), (60, 120), (80, 240)])
    diff = rng.choice([5, 10, 15])
    d = diff * a * b // (b - a)
    eq = f"x/{a} - x/{b} = {diff}"
    opts, ans = _numeric_options(d, rng, (d // 2, d * 2, a * diff))
    return _pack(
        f"小明從家裡到學校，走路每分鐘 {a} 公尺，騎腳踏車每分鐘 {b} 公尺。騎腳踏車比走路少花 {diff} 分鐘。家裡到學校的距離是多少公尺？",
        opts,
        ans,
        eq,
        "設距離 x 公尺，走路時間 x/速度 減去騎車時間等於時間差",
    )


TEMPLATES: list[Template] = [
    Template("expression", ("1-1-1",), t_expression),
    Template("is_equation", ("1-1-2",), t_is_equation),
    Template("is_linear", ("1-1-3",), t_is_linear),
    Template("solution_check", ("1-1-4",), t_solution_check),
    Template("add_sub", ("1-2-1", "1-2-3"), t_add_sub),
    Template("mul_div", ("1-2-2", "1-2-3"), t_mul_div),
    Template("axiom_concept", ("1-2-2",), t_axiom_concept),
    Template("move_add_sub", ("1-3-1",), t_move_add_sub),
    Template("move_mul_div", ("1-3-2",), t_move_mul_div),
    Template("two_step", ("1-3-3",), t_two_step),
    Template("both_sides", ("1-3-4",), t_both_sides),
    Template("verify", ("1-3-5",), t_verify),
    Template("paren", ("1-4-1",), t_paren),
    Template("fraction_sum", ("1-4-2",), t_fraction_sum),
    Template("fraction_both", ("1-4-3",), t_fraction_both),
    Template("common_error", ("1-4-4",), t_common_error),
    Template("steps", ("1-5-1",), t_steps),
    Template("age", ("1-5-2",), t_age),
    Template("price", ("1-5-3",), t_price),
    Template("chicken_rabbit", ("1-5-4",), t_chicken_rabbit),
    Template("travel", ("1-5-5",), t_travel),
]


def templates_for(sid: str) -> list[Template]:
    """某段落 id 可用的範本；每個範本的第一個 id 是它最對應的段落。"""
    return [t for t in TEMPLATES if sid in t.ids]


def build_from_template(t: Template, sid: str, rng: random.Random) -> dict:
    for _ in range(30):  # 隨機參數偶爾會讓兩個選項撞在一起（例如 k = b），重抽
        q = t.build(rng)
        if len({o.replace(" ", "") for o in q["options"]}) == 4:
            break
    q["source_ids"] = [sid]
    q["origin"] = "template"
    q["template"] = t.name
    return q
