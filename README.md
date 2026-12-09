# 1151 創意學習 期末專題

規格以[助教 repo](https://github.com/NCU-AIKslab/ncu-1151-creative-learning-final) 為準；規格更新時另行公告。問題請以 issue 提出。

## 範圍

實作重點為後端：檢索管線（RAG）、代理決策（Agent）、地端模型路由、強制性護欄。介面使用 Streamlit 或 Gradio。

## 四大角色

各組負責一個角色（已抽籤）。

| 角色 | 定位 | 驗收點 |
| --- | --- | --- |
| 學生 AI 家教 | 引導而非解答 | 學生索答時，轉為鷹架式提問 |
| 教師 AI 助教 | 摘要出題 | 題目經 Fact Critic 查核，可回溯至教材原文 |
| 家長 AI 幫手 | 親師溝通 | 高風險情境攔截並轉介 |
| 校長 AI 決策助手 | 校務分析 | 每項建議可回溯統計依據 |

## 規格文件

| 文件 | 內容 |
| --- | --- |
| [spec/midterm.md](spec/midterm.md) | 期中繳交 |
| [spec/final.md](spec/final.md) | 期末繳交、報告流程與評分 |
| [spec/acceptance.md](spec/acceptance.md) | 期末驗收規則與測試集 |
| [spec/api-contract.md](spec/api-contract.md) | 系統輸入輸出格式 |
| [spec/ui-requirements.md](spec/ui-requirements.md) | 展示介面規範 |

## 時程

| 日期 | 事項 |
| --- | --- |
| 10/5 | 專題說明、期中說明 |
| 11/1（日）23:59 | 期中繳交 |
| 12/19（六）23:59 | 第二梯（家教組、助教組）期末繳交 |
| 12/21 | 第二梯期末報告（公開題、隱藏題、demo） |

## 開始

1. 於本 repo 按 **Use this template** 建立各組 repo（設為公開）。
2. 於[繳交表](https://docs.google.com/spreadsheets/d/1tq_mzDNSG_6Qrgds9bGRuGxvYlRlBbsi/edit?gid=1749443549#gid=1749443549)填寫 repo 連結。
3. 組員各自以自己的帳號 commit，個人貢獻依 commit 紀錄評估。

## 共通技術規定

1. **Docker 封裝**：`docker compose up` 後 10 分鐘內可用。驗收機已預先安裝 Ollama 與各組指定的模型，不計入時間。
2. **地端模型路由**：程式中至少一條處理路徑使用 Ollama 地端模型，其餘可使用雲端 API。
   - Ollama 安裝於主機，不放入 Docker。
   - 模型限 3B 以下（預設 `llama3.2:3b`），使用的模型需註明於各組 README。
   - 不使用中國開發的模型（例如 Qwen、DeepSeek、bge-m3），雲端 API 亦同。
   - 開發時可全部使用雲端 API，但需保留地端路徑；地端路徑於驗收機上檢查。
3. **API key**：置於 `.env`，不得 commit。repo 中僅放 `.env.example`。key 若曾 push 至 GitHub，需立即至服務商撤銷。
4. **資料**：使用 `data/` 與 `tests/` 中助教提供的資料。

## 本組使用的模型（教師 AI 助教）

驗收機需先以 `ollama pull` 安裝下列兩個模型，兩者都在 3B 以下：

| 用途 | 模型 | 指令 | 大小 |
| --- | --- | --- | --- |
| 生成（地端；護欄、問答、摘要、出題） | `llama3.2:3b`（Meta） | `ollama pull llama3.2:3b` | 約 2 GB |
| 嵌入（RAG 檢索） | `snowflake-arctic-embed2`（Snowflake） | `ollama pull snowflake-arctic-embed2` | 約 1.2 GB |

- 兩個模型皆透過主機的 Ollama 呼叫，不放進 Docker。
- 檢索有兩個版本，由環境變數 `RAG_VERSION` 切換（預設 `B`）：`A` 為純向量檢索，`B` 為加上節標題的向量檢索加 BM25，以 RRF 合併，並保證向量第 1 名進入 Top-K。例如 `RAG_VERSION=B uv run uvicorn api.app.main:app`。
- 其他會影響結果的預設值（`TOP_K`、`LLM_TEMPERATURE`、`QUIZ_*`、`GUARDRAIL_SEED`）寫在 `api/app/config.py`。
- 模型可用環境變數 `LOCAL_MODEL`、`EMBED_MODEL` 切換（需先 `ollama pull`），換模型前後的比較見 `docs/final.md`。
- 雲端 API 為選用，預設全走地端：設定 `CLOUD_API_KEY` 並以 `QUIZ_BACKEND=api`／`CRITIC_BACKEND=api` 指定才會使用，`route` 依實際路徑回報（此路徑尚未用真實 key 測過）。

### 已知限制

- 地端 3B 模型自己出的題，只有「題幹有算式、能由程式驗算」的才會採用；應用題與概念題多由教材範本題補位（細節見 `docs/final.md`）。
- 護欄靠模型加規則，沒有保證：含小數係數等教材沒有的內容會被拒絕；模型換掉後需要重測拒絕率。
- 「整理 1-4 的重點」這類沒有「節」字的說法不會取整節，會退回一般檢索。
- 對話歷史只存在記憶體，重啟即消失；檢索只用最後一句（追問時補上上一句）。

## 安裝

### 1. Ollama

1. 至 https://ollama.com/download 下載安裝（Windows 請安裝 Windows 版，不要裝在 WSL 內）。
2. 下載模型：
   ```bash
   ollama pull llama3.2:3b               # 約 2 GB，生成
   ollama pull snowflake-arctic-embed2   # 約 1.2 GB，嵌入模型（RAG 檢索必要）
   ollama pull llama3.2:1b               # 約 1.3 GB，記憶體 8 GB 以下適用；需同時修改 .env 的 LOCAL_MODEL
   ```
3. 測試：`ollama run llama3.2:3b "你好"`

### 2. 啟動

```bash
cp .env.example .env   # 選用：只有要放雲端 API key 或換模型時才需要
docker compose up --build
```

| 服務 | 網址 |
| --- | --- |
| Streamlit | http://localhost:8501 |
| API | http://localhost:8000（文件：http://localhost:8000/docs） |

不使用 Docker 時：

```bash
uv sync
uv run uvicorn api.app.main:app --reload
uv run streamlit run ui/app.py
```

繳交前需以 `docker compose up` 確認可執行。

### 疑難排解

- **Windows + WSL**：拉映像時 WSL 當機或出現 `exec format error`，於 PowerShell 執行 `wsl --update`、`wsl --shutdown`，重開 Docker Desktop，於 Troubleshoot → Clean / Purge data 清除後重新啟動。
- **Linux 主機**：Ollama 預設僅接受本機連線，容器無法連入。需以 `OLLAMA_HOST=0.0.0.0` 啟動 Ollama（systemd 安裝者於 `systemctl edit ollama` 加入 `Environment="OLLAMA_HOST=0.0.0.0"`）。
- **無法執行地端模型**：開發時可全部使用雲端 API，於 `pipeline.py` 加入雲端路徑並以 `.env` 切換；地端路徑需保留，`route` 需如實回傳。

## Repo 結構

```
.
├── spec/                   # 規格文件
├── data/                   # 助教提供的資料；容器內路徑為 /data
│   ├── textbook/           # 家教組、助教組教材
│   ├── parent/             # 家長組教材
│   ├── principal/          # 校長組成績資料與校務文件
│   └── referral.md         # 家長組轉介資源清單
├── tests/
│   ├── <role>.jsonl        # 各角色公開測試題
│   ├── my_tests.jsonl      # 自訂測試案例（教師組 35 題）
│   └── holdout.jsonl       # 期末自訂 holdout（教師組 39 題，與公開題、自訂題的句子不同）
├── docs/
│   ├── dev-note.md         # 本組開發筆記（架構、設定、已知問題）
│   ├── midterm-report.md   # 期中報告
│   ├── final.md            # 期末：功能說明、設計取捨、評測數字、交接給簡報與書面報告
│   └── final-report-template.docx  # 助教的期末書面報告範本
├── api/
│   ├── Dockerfile
│   └── app/
│       ├── main.py         # 端點
│       ├── schemas.py      # 回傳格式，欄位名稱不得修改
│       ├── config.py       # 所有設定與預設值
│       ├── pipeline.py     # 流程調度：護欄 → 意圖 → 出題／問答
│       ├── llm.py          # 模型呼叫與 route（地端 Ollama，雲端選用）
│       ├── guardrail.py    # out_of_scope 護欄（課綱判定＋單元分類＋算式特徵）
│       ├── rag/            # 切塊、索引、檢索（教師組）
│       └── teacher/        # 出題（questions、templates）、Fact Critic（critic、mathcheck）、intent
├── ui/
│   └── app.py              # Streamlit，含兩個必備區塊
├── scripts/
│   ├── run_tests.py        # 測試程式
│   ├── eval_retrieval.py   # 只測檢索命中率（教師組）
│   ├── show_chunks.py      # 印出切塊結果（教師組）
│   ├── test_section_ref.py # 測「N-N 節」整節取用的規則（教師組）
│   └── test_quiz.py        # 出題與 Fact Critic 的離線自我檢查（教師組，不需 Ollama）
├── docker-compose.yml
└── .env.example
```

## 實作

教師 AI 助教的流程（`api/app/pipeline.py`）：護欄 → 意圖判斷 → 出題（檢索 → 模型出題 → Fact Critic → 範本補位）或問答／摘要（檢索 → 生成）。各模組的設計與取捨見 [docs/final.md](docs/final.md)。

回傳的 `ChatResponse` 格式需維持不變。新增套件以 `uv add --group api <套件>`（UI 用 `--group ui`）加入，會同步更新 `pyproject.toml` 與 `uv.lock`。

## 測試

```bash
python scripts/run_tests.py tests/my_tests.jsonl
python scripts/run_tests.py tests/<role>.jsonl
python scripts/run_tests.py tests/holdout.jsonl
uv run python scripts/test_quiz.py   # 出題與 Fact Critic 的離線檢查
```

教師組另有只測檢索的 `scripts/eval_retrieval.py`，詳見 [docs/dev-note.md](docs/dev-note.md)。

## 聯絡

助教：鍾昀潔（yuunjiee313@gmail.com）
