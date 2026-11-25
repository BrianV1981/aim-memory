import hashlib
import json
import math
import os
import sys
import time
from typing import Optional

import requests

# --- PROVIDER LOGIC ---
PROVIDER_TYPE = "local"
PROVIDER_MODEL = "nomic-embed-text"
PROVIDER_ENDPOINT = "http://127.0.0.1:11434/api/embeddings"


def _default_cache_file() -> str:
    return os.path.join(
        os.path.expanduser("~"), ".cache", "aim_memory", "massive_turn_cache.json"
    )


def summarize_massive_turn(
    text: str,
    model_name: str = "qwen3.5:4b",
    cache_file: Optional[str] = None,
) -> str:
    """Summarize oversized turn blocks via local Ollama with an on-disk MD5 cache."""
    cache_path = cache_file or _default_cache_file()
    text_hash = hashlib.md5(text.encode("utf-8")).hexdigest()

    cache = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            pass

    if text_hash in cache:
        return cache[text_hash]

    print(f"  [RAG 4.0] Extracting Semantic Anchor for massive chunk ({len(text)} chars)...")
    prompt = (
        "Summarize the core technical actions, decisions, and facts in the following "
        "massive text block. This summary will be used for semantic vector search, so "
        "ensure key nouns and entities are preserved. Do not include conversational filler."
        f"\n\nTEXT:\n{text}"
    )
    payload = {
        "model": model_name,
        "prompt": prompt,
        "stream": False,
        "options": {"num_ctx": 32000},
    }

    for attempt in range(3):
        try:
            res = requests.post(
                "http://127.0.0.1:11434/api/generate", json=payload, timeout=300
            )
            if res.status_code == 429:
                print(f"  [API RATE LIMIT HIT] Sleeping for 60 seconds (Attempt {attempt + 1}/3)...")
                time.sleep(60)
                continue
            res.raise_for_status()
            summary = res.json().get("response", "").strip()

            cache[text_hash] = summary
            os.makedirs(os.path.dirname(cache_path), exist_ok=True)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(cache, f)
            time.sleep(3)
            return summary
        except Exception as e:
            print(f"  [ERROR] Summarization failed: {e}")
            time.sleep(5)

    return text[:300] + " ... [MASSIVE TEXT OMITTED] ... " + text[-300:]


def get_embedding(
    text: str,
    task_type: str = "RETRIEVAL_DOCUMENT",
    max_retries: int = 5,
    timeout: int = 15,
):
    """Unified entry point for embeddings (local Ollama, google, openai-compat)."""
    if not text:
        return None

    # 1. GOOGLE PROVIDER (lazy optional imports)
    if PROVIDER_TYPE == "google":
        try:
            import keyring
            from google import genai
        except ImportError as exc:
            sys.stderr.write(
                f"Optional cloud dependencies missing (pip install 'aim-memory[cloud]'): {exc}\n"
            )
            return None
        api_key = keyring.get_password("aim-system", "google-api-key")
        if not api_key:
            sys.stderr.write("Error: Google API Key not found in keyring.\n")
            return None
        try:
            client = genai.Client(api_key=api_key)
            result = client.models.embed_content(
                model=PROVIDER_MODEL,
                contents=text,
                config={"task_type": task_type},
            )
            return result.embeddings[0].values
        except Exception as e:
            sys.stderr.write(f"Google Embedding Error: {e}\n")
            return None

    # 2. OLLAMA PROVIDER (Native)
    if PROVIDER_TYPE == "local":
        base_delay = 1
        for attempt in range(max_retries):
            try:
                payload = {"model": PROVIDER_MODEL, "prompt": text}
                response = requests.post(PROVIDER_ENDPOINT, json=payload, timeout=timeout)
                response.raise_for_status()
                return response.json().get("embedding")
            except requests.exceptions.ConnectionError as e:
                sys.stderr.write(f"Ollama Embedding Error (connection refused/offline): {e}\n")
                return None
            except Exception as e:
                if attempt == max_retries - 1:
                    sys.stderr.write(
                        f"Ollama Embedding Error after {max_retries} attempts: {e}\n"
                    )
                    return None
                time.sleep(base_delay * (2 ** attempt))

    # 3. OPENAI-COMPATIBLE PROVIDER (lazy optional keyring)
    if PROVIDER_TYPE == "openai-compat":
        api_key = os.environ.get("AIM_MEMORY_EMBEDDING_API_KEY", "")
        if not api_key:
            try:
                import keyring

                api_key = keyring.get_password("aim-system", "embedding-api-key") or ""
            except ImportError:
                api_key = ""
        try:
            url = (
                PROVIDER_ENDPOINT
                if "/embeddings" in PROVIDER_ENDPOINT
                else f"{PROVIDER_ENDPOINT.rstrip('/')}/v1/embeddings"
            )
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
            payload = {"model": PROVIDER_MODEL, "input": text}
            response = requests.post(url, json=payload, headers=headers, timeout=timeout)
            response.raise_for_status()
            return response.json()["data"][0]["embedding"]
        except Exception as e:
            sys.stderr.write(f"OpenAI-Compat Embedding Error: {e}\n")
            return None

    return None


def cosine_similarity(v1, v2) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot_product = sum(a * b for a, b in zip(v1, v2))
    magnitude1 = math.sqrt(sum(a * a for a in v1))
    magnitude2 = math.sqrt(sum(b * b for b in v2))
    if magnitude1 == 0 or magnitude2 == 0:
        return 0.0
    return dot_product / (magnitude1 * magnitude2)


def chunk_text(
    text: str,
    max_chars: int = 2000,
    overlap: int = 200,
    turn_based: bool = True,
    window_size: int = 6,
    window_overlap: int = 1,
):
    """Split long text into overlapping turn-based or fixed-size chunks."""
    if not text:
        return []

    if turn_based and "\n\n" in text:
        blocks = [b.strip() for b in text.split("\n\n") if b.strip()]
        chunks = []
        i = 0
        while i < len(blocks):
            window_blocks = blocks[i : i + window_size]
            chunk_content = "\n\n".join(window_blocks)
            if chunk_content:
                chunks.append(chunk_content)
            i += window_size - window_overlap
            if i >= len(blocks):
                break
        return chunks

    if len(text) <= max_chars:
        return [text]

    chunks = []
    start = 0
    while start < len(text):
        end = start + max_chars
        chunks.append(text[start:end])
        start += max_chars - overlap
    return chunks
