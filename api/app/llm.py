"""所有模型呼叫（生成、嵌入）與路由都在這裡。

`chat()` 回傳 (文字, route)；route 是「實際產生這段文字的路徑」，pipeline 以此如實回報。
預設全走地端 Ollama；雲端只在明確指定 backend="api" 且有 CLOUD_API_KEY 時使用，失敗會退回地端。
"""

import httpx
import numpy as np

from .config import CLOUD_API_KEY, CLOUD_MODEL, EMBED_MODEL, LLM_TEMPERATURE, LOCAL_MODEL, OLLAMA_URL


def embed(texts: list[str]) -> np.ndarray:
    """地端嵌入。回傳每列已正規化的向量，內積即餘弦相似度。"""
    resp = httpx.post(
        f"{OLLAMA_URL}/api/embed",
        json={"model": EMBED_MODEL, "input": texts},
        timeout=120,
    )
    resp.raise_for_status()
    vectors = np.array(resp.json()["embeddings"], dtype=np.float32)
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def chat_local(
    messages: list[dict],
    *,
    temperature: float | None = None,
    seed: int | None = None,
    top_k: int | None = None,
    fmt: dict | str | None = None,
) -> str:
    options: dict = {"temperature": LLM_TEMPERATURE if temperature is None else temperature}
    if seed is not None:
        options["seed"] = seed
    if top_k is not None:
        options["top_k"] = top_k
    if fmt is not None:
        # 結構化輸出偶爾會一直寫下去（實測 llama3.2 出題時發生過，等到 120 秒逾時）；JSON 輸出不需要太長
        options["num_predict"] = 512
    body: dict = {"model": LOCAL_MODEL, "messages": messages, "stream": False, "options": options}
    if fmt is not None:
        body["format"] = fmt  # "json" 或 JSON schema
    resp = httpx.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=60 if fmt is not None else 120)
    resp.raise_for_status()
    return resp.json()["message"]["content"]


def chat_cloud(messages: list[dict], *, temperature: float = 0.0) -> str:
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    rest = [m for m in messages if m["role"] != "system"]
    resp = httpx.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": CLOUD_API_KEY, "anthropic-version": "2023-06-01"},
        json={
            "model": CLOUD_MODEL,
            "max_tokens": 1024,
            "temperature": temperature,
            "system": system,
            "messages": rest,
        },
        timeout=60,
    )
    resp.raise_for_status()
    return "".join(b.get("text", "") for b in resp.json()["content"])


def chat(messages: list[dict], *, backend: str = "local", **kw) -> tuple[str, str]:
    """backend="api" 且有 key 時先試雲端，失敗退回地端。回傳 (文字, "local" | "api")。"""
    if backend == "api" and CLOUD_API_KEY:
        try:
            return chat_cloud(messages, temperature=kw.get("temperature") or 0.0), "api"
        except (httpx.HTTPError, KeyError):
            pass
    return chat_local(messages, **kw), "local"
