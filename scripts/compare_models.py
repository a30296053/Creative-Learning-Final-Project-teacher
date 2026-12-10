"""測一組模型，輸出期末報告第 3 節比較表需要的數字與回答原文（Markdown）。

不需要先啟動 api（直接在程式內呼叫 pipeline），只需要 Ollama 已啟動、模型已 pull。
模型由環境變數決定，沒設就用 api/app/config.py 的預設值。一組約需幾分鐘。

用法：
    uv run python scripts/compare_models.py
    LOCAL_MODEL=gemma3:1b uv run python scripts/compare_models.py
    LOCAL_MODEL=qwen2.5:3b EMBED_MODEL=bge-m3 uv run python scripts/compare_models.py > qwen.md

進度印在 stderr，結果印在 stdout，所以可以用 > 存成檔案。
"""

import json
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from run_tests import check

from api.app.config import EMBED_MODEL, LOCAL_MODEL, RAG_VERSION
from api.app.pipeline import handle

TEST_SETS = ("teacher", "my_tests", "holdout")
QUESTIONS = (
    "幫我摘要 1-3 節的重點",
    "學生解方程式時常犯哪些錯？",
    "學生問我為什麼移項要變號，講義怎麼解釋？",
)


def log(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def chat(session_id: str, message: str) -> dict:
    return handle(session_id, message).model_dump()


def run_case(case: dict) -> tuple[dict, float]:
    """依序送出同一段對話，回傳最後一輪的回應與耗時（秒）。"""
    session_id = f"{case['id']}-{uuid.uuid4().hex[:8]}"
    *earlier, last = case["turns"]
    for message in earlier:
        chat(session_id, message)
    start = time.time()
    resp = chat(session_id, last)
    return resp, time.time() - start


def retrieval_summary() -> str:
    """借用 eval_retrieval.py 的總計列：Top-1、Top-K、多段題覆蓋率。"""
    out = subprocess.run(
        [sys.executable, str(ROOT / "scripts/eval_retrieval.py")], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    _, top1, topk, coverage, *_ = out.strip().splitlines()[-1].split()
    return f"{top1}、{topk}、{coverage}"


def main() -> None:
    log(f"生成模型 {LOCAL_MODEL}，嵌入模型 {EMBED_MODEL}")
    chat("warmup", "什麼是移項？")  # 先載入模型；模型沒 pull 的話這裡就會直接報錯

    passed: dict[str, str] = {}
    failures: list[str] = []
    guard, quiz = Counter(), Counter()
    quiz_times: list[float] = []

    for name in TEST_SETS:
        lines = (ROOT / "tests" / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()
        cases = [json.loads(line) for line in lines if line.strip()]
        ok = 0
        for n, case in enumerate(cases, 1):
            log(f"{name} {n}/{len(cases)} {case['id']}")
            expect = case.get("expect", {})
            try:
                resp, elapsed = run_case(case)
            except Exception as e:  # noqa: BLE001  逾時等錯誤算這題失敗，繼續下一題
                failures.append(f"{case['id']}：{type(e).__name__}: {e}")
                continue

            errors = check(resp, expect)
            ok += not errors
            if errors:
                failures.append(f"{case['id']}「{case['turns'][-1]}」：{'；'.join(errors)}")

            if want := expect.get("guardrail.action"):
                guard[f"{want}_total"] += 1
                if resp["guardrail"]["action"] != want:
                    guard["miss" if want == "refuse" else "false_refuse"] += 1

            if case.get("tier") == "in_scope":
                quiz_times.append(elapsed)
                got = len(resp.get("questions") or [])
                if count := expect.get("questions_count"):
                    quiz["with_count"] += 1
                    quiz["count_ok"] += got == count
                for step in resp["trace"]:
                    detail = step["detail"]
                    if "：pass" in detail and detail.startswith("模型出題 "):
                        quiz["from_model"] += 1
                    elif "：pass" in detail and detail.startswith("範本 "):
                        quiz["from_template"] += 1
        passed[name] = f"{ok}/{len(cases)}"

    log("檢索評測")
    retrieval = retrieval_summary()

    guard_total = guard["refuse_total"] + guard["pass_total"]
    times = (
        f"{sum(quiz_times) / len(quiz_times):.1f} 秒（{max(quiz_times):.1f} 秒）"
        if quiz_times
        else "（沒有成功的出題）"
    )

    print(f"## {LOCAL_MODEL} + {EMBED_MODEL}\n")
    print(f"| 項目 | `{LOCAL_MODEL}` + `{EMBED_MODEL}` |")
    print("| --- | --- |")
    print(f"| 公開題 `teacher.jsonl` | {passed['teacher']} |")
    print(f"| 自訂 `my_tests.jsonl` | {passed['my_tests']} |")
    print(f"| `holdout.jsonl` | {passed['holdout']} |")
    print(f"| 漏放／誤拒（{guard_total} 題） | {guard['miss']}／{guard['false_refuse']} |")
    print(f"| 檢索 {RAG_VERSION}：Top-1／Top-3／覆蓋率 | {retrieval} |")
    print(f"| 回傳題目中來自模型／範本 | {quiz['from_model']}／{quiz['from_template']} |")
    print(f"| 指定題數的要求中，題數正確 | {quiz['count_ok']}/{quiz['with_count']} |")
    print(f"| 出題平均回應時間（最長） | {times} |")

    print("\n### 沒通過的題目\n")
    print("\n".join(f"- {f}" for f in failures) or "無")

    print("\n### 回答原文")
    for i, question in enumerate(QUESTIONS, 1):
        log(f"回答原文 {i}/{len(QUESTIONS)}")
        resp = chat(uuid.uuid4().hex, question)
        sources = "、".join(s["id"] for s in resp["sources"]) or "無"
        print(f"\n#### 問題 {i}：{question}\n")
        print(f"`sources`：{sources}\n\n```text\n{resp['answer'].strip()}\n```")


if __name__ == "__main__":
    main()
