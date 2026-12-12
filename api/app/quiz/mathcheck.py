"""以程式驗算選擇題：解出一元一次方程式的解，確認標準答案真的是那個選項。

這是 Fact Critic 裡最硬的一關：LLM 容易算錯，Python 不會。只處理「只含 x 的一元一次方程式」，
其餘（概念題、找不到方程式）回傳 na，交給 LLM 查核。
"""

import ast
import re
from fractions import Fraction

_TRANS = str.maketrans("０１２３４５６７８９＋－−×÷（）＝．／", "0123456789+--*/()=./", "")
_EQ = re.compile(r"[0-9xX+\-*/().\s]+=[0-9xX+\-*/().\s]+")


def _normalize(s: str) -> str:
    return s.translate(_TRANS).replace("X", "x")


def _evaluate(expr: str, x: Fraction) -> Fraction:
    """安全地計算只含數字、x、+ - * / 括號的算式。"""
    expr = re.sub(r"\s+", "", expr)
    expr = re.sub(r"(?<=[\d)x])(?=[x(])", "*", expr)  # 3x → 3*x、3( → 3*(、)( → )*(、x( → x*(
    expr = re.sub(r"(?<=\))(?=\d)", "*", expr)  # )3 → )*3

    def ev(node: ast.AST) -> Fraction:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return Fraction(str(node.value))
        if isinstance(node, ast.Name) and node.id == "x":
            return x
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            return a / b
        raise ValueError("不支援的運算")

    return ev(ast.parse(expr, mode="eval"))


def solve_linear(equation: str) -> Fraction | None:
    """解 `左 = 右`；非一元一次、無解或無限多解、語法錯誤都回傳 None。"""
    eq = _normalize(equation)
    if eq.count("=") != 1 or "x" not in eq:
        return None
    left, right = eq.split("=")
    if not left.strip() or not right.strip():
        return None
    try:
        f0 = _evaluate(left, Fraction(0)) - _evaluate(right, Fraction(0))
        f1 = _evaluate(left, Fraction(1)) - _evaluate(right, Fraction(1))
        f2 = _evaluate(left, Fraction(2)) - _evaluate(right, Fraction(2))
    except (ValueError, SyntaxError, ZeroDivisionError, RecursionError):
        return None
    slope = f1 - f0
    if slope == 0 or f2 - f1 != slope:  # 斜率為 0（無解／恆等），或不是一次式
        return None
    return -f0 / slope


def find_equations(text: str) -> list[str]:
    """從題幹挑出像方程式的片段（含 x、等號兩邊都有內容）。"""
    out = []
    for m in _EQ.finditer(_normalize(text)):
        s = m.group(0).strip()
        left, _, right = s.partition("=")
        if "x" in s and left.strip() and right.strip() and re.search(r"[\dx]", right):
            out.append(s)
    return out


_NUM = re.compile(r"^\s*(?:x\s*=\s*)?([+-]?\d+(?:\.\d+)?(?:\s*/\s*\d+)?)\s*(?:[^\d\s/=].{0,4})?$")


def parse_option(option: str) -> Fraction | None:
    """把「5」「-2」「25/3」「x = 4」「2.5」轉成 Fraction；不是純數字的選項回傳 None。"""
    m = _NUM.match(_normalize(option))
    if not m:
        return None
    try:
        return Fraction(re.sub(r"\s+", "", m.group(1)))
    except (ValueError, ZeroDivisionError):
        return None


def _fmt(v: Fraction) -> str:
    return str(v.numerator) if v.denominator == 1 else f"{v.numerator}/{v.denominator}"


def _repair_options(options: list[str], solution: Fraction) -> tuple[list[str], int]:
    """3B 模型常把數字算錯：保留它寫的合理錯誤選項，正確選項由程式算出，不足的用常見錯誤補。"""
    prefix = "x = " if sum(o.strip().lower().startswith("x") for o in options) >= 2 else ""
    wrong: list[Fraction] = []
    for o in options:
        v = parse_option(o)
        if v is not None and v != solution and v not in wrong:
            wrong.append(v)
    # 學生常見的錯：變號、少一或多一、漏除、多乘
    for v in (
        -solution,
        solution + 1,
        solution - 1,
        solution * 2,
        solution / 2,
        solution + 2,
        solution - 2,
        solution + 3,
    ):
        if len(wrong) >= 3:
            break
        if v != solution and v not in wrong:
            wrong.append(v)
    texts = [prefix + _fmt(v) for v in wrong[:3]]
    texts.insert(len(texts) // 2, prefix + _fmt(solution))
    return texts, texts.index(prefix + _fmt(solution))


_ASKS_OTHER = re.compile(r"代入|左式|右式|驗算|等於多少|則|的值是多少|計算")


def asks_for_solution(stem: str) -> bool:
    """題幹是在問 x 的解嗎？問的是別的量（代入後的值、x + 1 …）時，選項數字不等於 x，不能用解來比對。"""
    return not _ASKS_OTHER.search(stem) and bool(re.search(r"解|x\s*[=＝]\s*[?？]|x 的值|求 x|x 是", stem))


def verify_answer(stem: str, options: list[str], answer: int, equation: str = "") -> tuple[str, str, int, list[str]]:
    """回傳 (status, 說明, 答案 index, 選項)。

    方程式優先取題幹裡學生看得到的那條；題幹沒有（應用題）才用出題者提供的 equation。
    status：
    - "ok"：解與標準答案選項一致
    - "fixed"：標準答案標錯或選項沒有正解，已由程式算出正解並修正選項／index
    - "na"：不是可驗算的題目（概念題、選項不是數字、找不到方程式）
    另回傳 "stem" 或 "field" 標在說明開頭，讓 critic 知道方程式是否出現在題幹。
    """
    values = [parse_option(o) for o in options]
    if len(options) != 4 or any(v is None for v in values):
        return "na", "選項不是純數字，無法程式驗算", answer, options
    from_stem = find_equations(stem) if asks_for_solution(stem) else []
    candidates = [("stem", e) for e in from_stem] + ([("field", equation)] if equation.strip() else [])
    found = next(((src, e, s) for src, e in candidates if (s := solve_linear(e)) is not None), None)
    if found is None:
        return "na", "找不到可解的一元一次方程式", answer, options
    src, eq, solution = found
    tag = "題幹方程式" if src == "stem" else "出題者方程式（題幹沒有）"
    matches = [i for i, v in enumerate(values) if v == solution]
    if len(matches) == 1 and matches[0] == answer:
        return "ok", f"程式驗算（{tag} {eq.strip()}）：x = {_fmt(solution)}，與標準答案一致", answer, options
    if len(matches) == 1:  # 選項裡有正解，只是 index 標錯
        return (
            "fixed",
            f"程式驗算（{tag} {eq.strip()}）：x = {_fmt(solution)}，標準答案 index 已改正",
            matches[0],
            options,
        )
    new_options, new_answer = _repair_options(options, solution)
    return (
        "fixed",
        f"程式驗算（{tag} {eq.strip()}）：x = {_fmt(solution)}，已修正選項與標準答案",
        new_answer,
        new_options,
    )
