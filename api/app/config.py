"""所有可調整的設定集中在這裡，其他檔案一律 `from .config import ...`。

預設值 = 不做任何設定、直接 `uv run` 就能運作的值。
- Docker 專用的值（OLLAMA_URL、DATA_DIR）由 docker-compose.yml 的 environment 覆蓋。
- 祕密與個人偏好（CLOUD_API_KEY、想換的 LOCAL_MODEL）放 .env，見 .env.example。
會影響結果的設定（之後的 TOP_K、RAG_VERSION 等）請把預設值寫在這裡，讓 git 記錄下來。
"""

import os
from pathlib import Path

# 地端模型（Ollama）。容器內的 localhost 是容器自己，所以 Docker 裡要改成 host.docker.internal
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
LOCAL_MODEL = os.environ.get("LOCAL_MODEL", "llama3.2:3b")  # 課程規定不使用中國開發的模型
# 低溫度讓回答緊貼參考資料，也讓同一題的結果比較穩定
LLM_TEMPERATURE = float(os.environ.get("LLM_TEMPERATURE", "0.2"))

# 教材資料夾。預設是 repo 根目錄的 data/；Docker 裡 compose 會掛載到 /data
DATA_DIR = Path(
    os.environ.get("DATA_DIR") or Path(__file__).resolve().parents[2] / "data"
)

# 雲端 LLM 的 key（尚未使用）。只能放 .env，不可寫進程式碼
CLOUD_API_KEY = os.environ.get("CLOUD_API_KEY", "")

# RAG。這兩個會影響報告數字，預設值要 commit，不要只放在自己的 .env
EMBED_MODEL = os.environ.get("EMBED_MODEL", "snowflake-arctic-embed2")  # 走 Ollama，需先 ollama pull
TOP_K = int(os.environ.get("TOP_K", "3"))
# "A" = 純向量檢索（基本版）；"B" = 向量 + BM25，以 RRF 合併（改良版）
RAG_VERSION = os.environ.get("RAG_VERSION", "B")

# ---- 期末功能：護欄、出題、Fact Critic ----
# 護欄是單純的二元分類，用固定 seed、top_k=1、temperature=0 讓同一題每次結果一致
GUARDRAIL_SEED = int(os.environ.get("GUARDRAIL_SEED", "42"))
# 出題：每題各呼叫一次模型，溫度較高才會出不同的題；Critic 一律用 temperature=0
QUIZ_TEMPERATURE = float(os.environ.get("QUIZ_TEMPERATURE", "0.7"))
QUIZ_TOP_K = int(os.environ.get("QUIZ_TOP_K", "4"))  # 出題時取較多段落，題目才能分散在不同段落
QUIZ_DEFAULT_COUNT = 3  # 使用者沒說幾題（例如「出幾題」）時的題數
QUIZ_MAX_COUNT = 10
QUIZ_ATTEMPT_FACTOR = 3  # 模型出題最多嘗試 題數 × 3 次，湊不滿再用範本題補位；仍湊不滿就只回傳通過查核的題目

# 雲端 API（選用）。預設全部走地端；CRITIC_BACKEND=api 且有 CLOUD_API_KEY 時，Fact Critic 改用雲端模型，
# 雲端失敗會退回地端，route 依實際使用的路徑回報。
CLOUD_MODEL = os.environ.get("CLOUD_MODEL", "claude-haiku-5-5")
CRITIC_BACKEND = os.environ.get("CRITIC_BACKEND", "local")  # local | api
QUIZ_BACKEND = os.environ.get("QUIZ_BACKEND", "local")  # local | api：出題用的模型
