"""所有可調整的設定集中在這裡，其他檔案一律 `from .config import ...`。

預設值 = 不做任何設定、直接 `uv run` 就能運作的值。
- Docker 專用的值（OLLAMA_URL、DATA_DIR）由 docker-compose.yml 的 environment 覆蓋。
- 祕密與個人偏好（CLOUD_API_KEY、想換的模型）放 .env，見 .env.example。
- 會影響評測結果的設定，預設值寫在這裡並 commit，別人才能重現。
"""

import os
from pathlib import Path

# ---- 路徑 ----
# 教材資料夾。預設是 repo 根目錄的 data/；Docker 裡 compose 會掛載到 /data
DATA_DIR = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parents[2] / "data")

# ---- 模型（地端 Ollama）----
# 容器內的 localhost 是容器自己，所以 Docker 裡要改成 host.docker.internal
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
# 課程規定不使用中國開發的模型。換模型做比較時只需改這兩個環境變數（需先 ollama pull）
LOCAL_MODEL = os.environ.get("LOCAL_MODEL", "llama3.2:3b")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "snowflake-arctic-embed2")
# 低溫度讓回答緊貼參考資料，也讓同一題的結果比較穩定
LLM_TEMPERATURE = float(os.environ.get("LLM_TEMPERATURE", "0.2"))

# ---- 檢索 ----
TOP_K = int(os.environ.get("TOP_K", "3"))
# "A" = 純向量檢索（基本版）；"B" = 向量 + BM25，以 RRF 合併（改良版）
RAG_VERSION = os.environ.get("RAG_VERSION", "B")

# ---- 護欄 ----
# 護欄是分類工作，固定 seed、top_k=1、temperature=0 讓同一題每次結果一致
GUARDRAIL_SEED = int(os.environ.get("GUARDRAIL_SEED", "42"))

# ---- 出題 ----
# 每題各呼叫一次模型，溫度較高才會出不同的題；Fact Critic 一律用 temperature=0
QUIZ_TEMPERATURE = float(os.environ.get("QUIZ_TEMPERATURE", "0.7"))
QUIZ_TOP_K = int(os.environ.get("QUIZ_TOP_K", "4"))  # 出題時取較多段落，題目才能分散
QUIZ_DEFAULT_COUNT = 3  # 使用者沒說幾題（例如「出幾題」）時的題數
QUIZ_MAX_COUNT = 10
QUIZ_ATTEMPT_FACTOR = 3  # 模型出題最多嘗試 題數 × 3 次，湊不滿再用範本題補位

# ---- 雲端 API（選用，預設不使用）----
# 指定 QUIZ_BACKEND=api 或 CRITIC_BACKEND=api 且有 CLOUD_API_KEY 才會呼叫；失敗退回地端，route 如實回報
CLOUD_API_KEY = os.environ.get("CLOUD_API_KEY", "")  # 只能放 .env，不可寫進程式碼
CLOUD_MODEL = os.environ.get("CLOUD_MODEL", "claude-haiku-5-5")
QUIZ_BACKEND = os.environ.get("QUIZ_BACKEND", "local")  # local | api：出題用的模型
CRITIC_BACKEND = os.environ.get("CRITIC_BACKEND", "local")  # local | api：LLM 獨立作答用的模型
