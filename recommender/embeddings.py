import os
from collections.abc import Callable
from functools import lru_cache

from fastembed import TextEmbedding

MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
Embed = Callable[[str], list[float]]


def load_embedder() -> Embed:
    model = TextEmbedding(
        model_name=MODEL_NAME,
        cache_dir=os.getenv("MODEL_CACHE_DIR", ".model-cache"),
        providers=["CPUExecutionProvider"],
        threads=2,
    )

    # The feed reuses descriptions. Caching also helps when metadata alone changes.
    @lru_cache(maxsize=4096)
    def embed(text: str) -> list[float]:
        return next(model.embed([text])).tolist()

    return embed
