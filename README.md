# 教師 AI 助教（1151 創意學習 期末專題）

依國中「一元一次方程式」教材回答老師的問題：摘要與教材問答、出選擇題（每題經 Fact Critic 查核並標明教材段落），超出教材範圍的要求一律拒絕。

規格以[助教 repo](https://github.com/NCU-AIKslab/ncu-1151-creative-learning-final) 與 [`spec/`](spec/) 為準；設計理由與評測數字見[期末報告](docs/final-report.md)。

## 使用的模型

驗收機需先安裝下列兩個模型，都在 3B 以下，也都不是中國開發的模型：

| 用途 | 模型 | 大小 |
| --- | --- | --- |
| 生成（護欄、問答、摘要、出題） | `llama3.2:3b`（Meta） | 約 2 GB |
| 嵌入（RAG 檢索） | `snowflake-arctic-embed2`（Snowflake） | 約 1.2 GB |

```bash
ollama pull llama3.2:3b
```

```bash
ollama pull snowflake-arctic-embed2
```

Ollama 裝在主機上，不放進 Docker。

## 啟動

```bash
docker compose up --build
```

| 服務 | 網址 |
| --- | --- |
| 介面（Streamlit） | http://localhost:8501 |
| API | http://localhost:8000（文件：http://localhost:8000/docs） |

不需要 `.env`。port 只綁在 `127.0.0.1`；在遠端伺服器上開發時用 `ssh -L 8501:localhost:8501` 轉發。

**Linux 主機**：Ollama 預設只接受本機連線，容器連不進去。需以 `OLLAMA_HOST=0.0.0.0` 啟動 Ollama（systemd 安裝者用 `systemctl edit ollama` 加入 `Environment="OLLAMA_HOST=0.0.0.0"`），並用防火牆限制對外存取。

### 不用 Docker（開發時）

需要 [uv](https://docs.astral.sh/uv/)。

```bash
uv sync
```

```bash
uv run uvicorn api.app.main:app --reload
```

另開一個終端機：

```bash
uv run streamlit run ui/app.py
```

## 切換設定

所有設定與預設值在 [`api/app/config.py`](api/app/config.py)，都可用環境變數覆蓋。用 Docker 時寫進 `.env`（範本見 [`.env.example`](.env.example)）。

**檢索版本 A／B**（預設 `B`）：`A` 為純向量檢索；`B` 為加上節標題的向量檢索加 BM25，以 RRF 合併。

```bash
RAG_VERSION=A uv run uvicorn api.app.main:app
```

**換模型**（需先 `ollama pull`）：

```bash
LOCAL_MODEL=qwen2.5:3b EMBED_MODEL=bge-m3 uv run uvicorn api.app.main:app
```

**測試模型組合**：`scripts/compare_models.py` 用指定的模型跑完三個測試集，輸出通過數、護欄漏放／誤拒、題目來源、回應時間與固定問題的回答原文。只需要 Ollama，不用先啟動 API，一組約幾分鐘。沒設的環境變數使用預設模型。

先下載要測的模型：

```bash
ollama pull gemma3:1b
```

只換生成模型，結果存成 Markdown 檔：

```bash
LOCAL_MODEL=gemma3:1b uv run python scripts/compare_models.py > gemma.md
```

生成與嵌入模型一起換：

```bash
LOCAL_MODEL=granite3.3:2b EMBED_MODEL=granite-embedding:278m uv run python scripts/compare_models.py > granite.md
```

後者同樣要先 `ollama pull` 兩個模型。護欄的 prompt 是針對 `llama3.2:3b` 調整的，比較結果時要把這點考慮進去。

**雲端 API**（選用，預設不使用）：在 `.env` 設定 `CLOUD_API_KEY`，並設 `QUIZ_BACKEND=api` 或 `CRITIC_BACKEND=api`。`route` 欄位依實際路徑回報。

## 專案結構

```text
api/app/
├── main.py            # /health、/chat
├── schemas.py         # 回傳格式（欄位名稱依 spec/api-contract.md，不可修改）
├── config.py          # 所有設定
├── pipeline.py        # 流程調度：護欄 → 意圖 → 出題或問答
├── intent.py          # 是否出題、題數、追問改寫
├── qa.py              # 問答與摘要
├── llm.py             # 所有模型呼叫（生成、嵌入）
├── guardrail/         # 超綱護欄，任一道超綱就拒絕
│   ├── syllabus.py    #   ① 課綱目錄 + LLM 判定
│   ├── topics.py      #   ② LLM 單元分類
│   └── formulas.py    #   ③ 算式特徵規則
├── quiz/              # 出題
│   ├── generator.py   #   模型出題 → 查核 → 範本補位
│   ├── llm_question.py#   請模型出一題
│   ├── templates.py   #   20 個教材範本題
│   ├── critic.py      #   Fact Critic
│   ├── mathcheck.py   #   解方程式、驗算答案
│   └── formatting.py  #   題目排版
└── rag/               # 切塊 chunking、索引 index、檢索 retrieve

ui/app.py              # Streamlit 介面（只呼叫 /chat 並顯示）
scripts/               # 測試與檢查工具
tests/                 # 測試題（teacher：公開題；my_tests、holdout：自訂）
data/                  # 助教提供的資料（容器內為唯讀的 /data）
spec/                  # 助教規格
docs/                  # 期中報告、期末報告
```

## 測試

需要 API 已啟動：

```bash
python scripts/run_tests.py tests/teacher.jsonl
```

```bash
python scripts/run_tests.py tests/my_tests.jsonl
```

```bash
python scripts/run_tests.py tests/holdout.jsonl
```

不需要啟動 API：

| 指令 | 用途 | 需要 Ollama |
| --- | --- | --- |
| `uv run python scripts/test_quiz.py` | 出題範本、程式驗算、意圖規則 | 否 |
| `uv run python scripts/test_section_ref.py` | 「N-N 節」整節取用規則 | 否 |
| `uv run python scripts/show_chunks.py -v` | 印出教材切塊結果 | 否 |
| `uv run python scripts/eval_retrieval.py --version B` | 檢索命中率 | 是 |
| `uv run python scripts/compare_models.py` | 測一組模型：通過數、護欄漏放／誤拒、題目來源、回答原文（約幾分鐘） | 是 |

## 已知限制

- 模型出的題只有「能由程式驗算」的才採用，約九成題目由教材範本題補位，題型多樣性有限。
- 護欄靠模型加規則，沒有保證；教材沒有的內容（如小數係數）會被拒絕。換模型後需要重測。
- 「整理 1-4 的重點」這類沒有「節」字的說法不會取整節，退回一般檢索。
- 對話歷史只存在記憶體，重啟即消失。
- 雲端 API 路徑沒有用真實 key 測過。

## 開發注意

- 後端程式都放在 `api/app/`（Dockerfile 只複製這個資料夾）。
- 新增套件用 `uv add --group api <套件>`（介面用 `--group ui`），`pyproject.toml` 與 `uv.lock` 一起 commit。
- `.env` 與 API key 不可 commit。
