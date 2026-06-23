"""
book_index.py — Truy hồi công thức từ "database" sách nấu ăn (RAG).
──────────────────────────────────────────────────────────────────────
Database là file data/book_index.json do build_index.py sinh ra: mỗi món
ăn trong sách "Nấu hơn 200 món ăn truyền thống Việt Nam" kèm vector embedding.

Hàm search() nhận danh sách nguyên liệu → embed truy vấn → tính cosine
similarity với toàn bộ món trong sách → trả về top-k món liên quan nhất.
"""
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import google.generativeai as genai

from config import GEMINI_API_KEY

INDEX_PATH  = Path(__file__).parent / "data" / "book_index.json"
EMBED_MODEL = "models/gemini-embedding-001"
EMBED_DIM   = 768

genai.configure(api_key=GEMINI_API_KEY)


@lru_cache(maxsize=1)
def _load():
    """Nạp database 1 lần, trả về (recipes, ma trận embedding chuẩn hoá, tên nguồn)."""
    if not INDEX_PATH.exists():
        raise FileNotFoundError(
            f"Chưa có database {INDEX_PATH}. Hãy chạy: python build_index.py"
        )
    data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    recipes = data["recipes"]
    mat = np.array([r["embedding"] for r in recipes], dtype=np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True) + 1e-9
    return recipes, mat, data.get("source", "")


def source_name() -> str:
    return _load()[2]


def search(ingredients: list[str], k: int = 4) -> list[dict]:
    """Trả về top-k món ăn trong sách liên quan nhất tới danh sách nguyên liệu."""
    recipes, mat, _ = _load()
    query = "Món ăn dùng nguyên liệu: " + ", ".join(ingredients)
    q = genai.embed_content(
        model=EMBED_MODEL, content=query,
        task_type="retrieval_query", output_dimensionality=EMBED_DIM,
    )["embedding"]
    qv = np.array(q, dtype=np.float32)
    qv /= np.linalg.norm(qv) + 1e-9

    scores = mat @ qv
    top = np.argsort(-scores)[:k]
    return [
        {"title": recipes[i]["title"], "text": recipes[i]["text"], "score": float(scores[i])}
        for i in top
    ]
