"""
build_index.py — Xây dựng cơ sở dữ liệu công thức (RAG) từ sách nấu ăn PDF.
──────────────────────────────────────────────────────────────────────────
Nguồn dữ liệu: sách "Nấu hơn 200 món ăn truyền thống Việt Nam" (PDF).

Quy trình (chạy MỘT LẦN, offline):
  1. Trích text từng trang PDF bằng PyMuPDF.
     → Sách dùng font cũ (VnNCentury, họ TCVN3) nên text bị lỗi mã.
  2. Giải mã CỤC BỘ về tiếng Việt Unicode chuẩn bằng tcvn_decode
     (bảng mã đã học sẵn — không cần gọi API, không lỗi bản quyền).
  3. Tách thành từng món ăn dựa trên dòng tiêu đề VIẾT HOA.
  4. Sinh embedding cho mỗi món bằng gemini-embedding-001.
  5. Lưu data/book_index.json (text + vector) — đây là "database" runtime.

Chạy:  python build_index.py
"""
import json
import time
import unicodedata
from pathlib import Path

import fitz  # PyMuPDF
import google.generativeai as genai

from config import GEMINI_API_KEY
from tcvn_decode import decode

# ── Cấu hình ──────────────────────────────────────────────────────────
BOOK_PDF    = Path(__file__).parent.parent / "book" / "Nau hon 200 mon an truyen thong viet nam.pdf"
SOURCE_NAME = "Nấu hơn 200 món ăn truyền thống Việt Nam"
DATA_DIR    = Path(__file__).parent / "data"
INDEX_PATH  = DATA_DIR / "book_index.json"

EMBED_MODEL = "models/gemini-embedding-001"
EMBED_DIM   = 768
EMBED_CHARS = 2000   # cắt bớt nội dung khi embed

# Dòng chạy đầu/cuối trang — không phải tên món
_RUNNING = {"NHIEU TAC GIA", "MON AN VIET NAM TRUYEN THONG", "MUC LUC"}

# Tiêu đề mục con bên trong một công thức (giữ trong nội dung, KHÔNG mở món mới)
_SECTION = {
    "VAT LIEU", "NGUYEN LIEU", "THUC HANH", "THUC HIEN", "CHE BIEN",
    "CACH LAM", "CACH CHE BIEN", "CACH NAU", "CACH CHON", "THUONG THUC",
    "LUU Y", "GHI CHU", "MACH NHO", "MACH BAN", "YEU CAU", "TRINH BAY",
    "NUOC CHAM", "CHE NUOC CHAM",
    "VAT LIEU THUC HANH", "THUC HANH VAT LIEU",
}

genai.configure(api_key=GEMINI_API_KEY)


def _strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def _is_noise(line: str) -> bool:
    """Dòng chạy đầu trang hoặc dòng chỉ chứa số trang."""
    s = line.strip()
    if not s or s.isdigit():
        return True
    return _strip_accents(s).upper().strip() in _RUNNING


def _is_section(line: str) -> bool:
    """Tiêu đề mục con (VẬT LIỆU, THỰC HÀNH...) hoặc dòng đánh số bước."""
    s = line.strip()
    if s and s[0].isdigit():
        return True
    norm = " ".join(_strip_accents(s).upper().replace("—", " ").replace("–", " ").replace("-", " ").split())
    return norm in _SECTION


def _is_title(line: str) -> bool:
    """Dòng tên món: viết hoa toàn bộ, đủ dài, không phải mục con / số trang."""
    s = line.strip()
    if s.endswith(":") or _is_noise(s) or _is_section(s):
        return False
    letters = [c for c in s if c.isalpha()]
    if len(letters) < 3 or len(s) > 50:
        return False
    return not any(c.islower() for c in letters)


# ── Bước 1+2+3: trích, giải mã, tách món ──────────────────────────────
def load_recipes() -> list[dict]:
    doc = fitz.open(BOOK_PDF)
    lines: list[str] = []
    for i in range(len(doc)):
        lines.extend(decode(doc[i].get_text()).splitlines())

    recipes, title, body = [], None, []

    def flush():
        if title and body:
            text = "\n".join(body).strip()
            if len(text) > 40:
                recipes.append({"title": title.strip(), "text": text})

    for line in lines:
        if _is_title(line):
            flush()
            title, body = line, []
        elif title and not _is_noise(line):
            if line.strip():
                body.append(line.strip())
    flush()

    # gộp các đoạn trùng tên (món bị tách ngang trang)
    merged: dict[str, dict] = {}
    order: list[str] = []
    for r in recipes:
        key = _strip_accents(r["title"]).upper()
        if key in merged:
            merged[key]["text"] += "\n" + r["text"]
        else:
            merged[key] = r
            order.append(key)
    return [merged[k] for k in order]


# ── Bước 4+5: embedding & lưu database ────────────────────────────────
REQUEST_DELAY = 0.7   # giãn cách giữa các lần gọi (tránh vượt giới hạn RPM)


def embed(text: str, task: str, retries: int = 5) -> list[float]:
    """Gọi API embedding, tự thử lại với backoff khi gặp giới hạn (429)."""
    delay = 5.0
    for attempt in range(retries):
        try:
            r = genai.embed_content(
                model=EMBED_MODEL, content=text, task_type=task,
                output_dimensionality=EMBED_DIM,
            )
            return r["embedding"]
        except Exception as e:
            if "429" in str(e) and attempt < retries - 1:
                print(f"    … chạm giới hạn, chờ {delay:.0f}s rồi thử lại")
                time.sleep(delay)
                delay *= 2
            else:
                raise


def _save(out):
    DATA_DIR.mkdir(exist_ok=True)
    INDEX_PATH.write_text(
        json.dumps(
            {"source": SOURCE_NAME, "embed_model": EMBED_MODEL, "dim": EMBED_DIM, "recipes": out},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def build():
    recipes = load_recipes()
    print(f"[parse] Tách được {len(recipes)} món ăn từ sách")

    # Resume: giữ lại các món đã embedding ở lần chạy trước
    done = {}
    if INDEX_PATH.exists():
        for r in json.loads(INDEX_PATH.read_text(encoding="utf-8")).get("recipes", []):
            done[r["title"]] = r
        if done:
            print(f"[resume] Đã có sẵn {len(done)} món, chỉ embedding phần còn thiếu")

    out = []
    for i, r in enumerate(recipes):
        if r["title"] in done:
            out.append({**done[r["title"]], "id": i})
            continue
        content = f"{r['title']}\n{r['text']}"[:EMBED_CHARS]
        try:
            vec = embed(content, "retrieval_document")
        except Exception as e:
            print(f"  ! bỏ qua '{r['title']}': {str(e)[:80]}")
            _save(out)  # lưu tạm để không mất tiến độ
            continue
        out.append({"id": i, "title": r["title"], "text": r["text"], "embedding": vec})
        time.sleep(REQUEST_DELAY)
        if (i + 1) % 25 == 0:
            print(f"  embed {i + 1}/{len(recipes)}")
            _save(out)

    _save(out)
    print(f"[done] Đã lưu {len(out)} món → {INDEX_PATH}")


if __name__ == "__main__":
    build()
