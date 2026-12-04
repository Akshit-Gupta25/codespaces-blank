from __future__ import annotations
import hashlib, re, sqlite3, uuid
from pathlib import Path
from typing import Any
from app.config import settings

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "knowledge.sqlite3"
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".csv", ".xlsx", ".xlsm", ".pptx", ".json", ".html", ".htm", ".xml", ".rtf", ".odt", ".ods", ".eml", ".png", ".jpg", ".jpeg", ".webp"}


def _connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, filename TEXT NOT NULL, extension TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, char_count INTEGER NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS chunks (id INTEGER PRIMARY KEY AUTOINCREMENT, document_id TEXT NOT NULL, chunk_index INTEGER NOT NULL, content TEXT NOT NULL, FOREIGN KEY(document_id) REFERENCES documents(id))")
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(content, document_id UNINDEXED, chunk_id UNINDEXED)")
    conn.commit()
    return conn


def extract_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in {".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm", ".rtf", ".eml"}:
        raw = path.read_text(encoding="utf-8", errors="replace")
        if ext == ".eml":
            from email import policy
            from email.parser import BytesParser
            with path.open("rb") as handle: msg = BytesParser(policy=policy.default).parse(handle)
            body = msg.get_body(preferencelist=("plain",))
            return f"Subject: {msg.get('subject', '')}\nFrom: {msg.get('from', '')}\n" + (body.get_content() if body else "")
        if ext in {".html", ".htm", ".xml"}:
            from bs4 import BeautifulSoup
            return BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
        return raw
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if ext == ".docx":
        from docx import Document
        doc = Document(str(path))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text for cell in row.cells))
        return "\n".join(parts)
    if ext in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        parts = []
        for ws in wb.worksheets:
            parts.append(f"Sheet: {ws.title}")
            for row in ws.iter_rows(values_only=True):
                vals = [str(v) for v in row if v is not None]
                if vals: parts.append(" | ".join(vals))
        wb.close()
        return "\n".join(parts)
    if ext in {".odt", ".ods"}:
        try:
            from odf.opendocument import load
            from odf import text as odf_text, table as odf_table
            doc = load(str(path))
            if ext == ".odt":
                return " ".join(str(node.firstChild.data) for node in doc.getElementsByType(odf_text.P) if node.firstChild)
            return " ".join(str(node.firstChild.data) for node in doc.getElementsByType(odf_table.TableCell) if node.firstChild)
        except ImportError as exc:
            raise ValueError("Install odfpy to read OpenDocument files.") from exc
    if ext in {".png", ".jpg", ".jpeg", ".webp"}:
        try:
            from PIL import Image
            import pytesseract
            return pytesseract.image_to_string(Image.open(path))
        except ImportError as exc:
            raise ValueError("Image OCR is optional. Install Pillow and pytesseract, plus the Tesseract OCR application, to index image files.") from exc
        except Exception as exc:
            raise ValueError("Image OCR failed. Check that Tesseract OCR is installed and available on PATH.") from exc
    if ext == ".pptx":
        from pptx import Presentation
        prs = Presentation(str(path))
        parts = []
        for i, slide in enumerate(prs.slides, 1):
            parts.append(f"Slide {i}")
            for shape in slide.shapes:
                if getattr(shape, "has_text_frame", False) and shape.text.strip(): parts.append(shape.text)
                if getattr(shape, "has_table", False):
                    for row in shape.table.rows: parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    raise ValueError(f"Unsupported file type: {ext}")


def _chunks(text: str, size: int = 1100, overlap: int = 160) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text: return []
    out, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            boundary = text.rfind(" ", start, end)
            if boundary > start + size // 2: end = boundary
        piece = text[start:end].strip()
        if piece: out.append(piece)
        if end >= len(text): break
        start = max(end - overlap, start + 1)
    return out


def ingest_file(filename: str, content: bytes) -> dict[str, Any]:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported file type '{ext or 'no extension'}'. Supported: {', '.join(sorted(ALLOWED_EXTENSIONS))}")
    if not content: raise ValueError("The uploaded file is empty.")
    if len(content) > settings.max_upload_mb * 1024 * 1024:
        raise ValueError(f"File exceeds the {settings.max_upload_mb} MB upload limit.")
    digest = hashlib.sha256(content).hexdigest()
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)[:120] or "upload"
    temp_path = UPLOAD_DIR / f"{uuid.uuid4().hex}_{safe_name}"
    temp_path.write_bytes(content)
    try:
        extracted = extract_text(temp_path)
        chunks = _chunks(extracted)
        if not chunks:
            raise ValueError("No readable text was extracted. Scanned PDFs/images may require OCR before they can be searched.")
        doc_id = uuid.uuid4().hex
        with _connect() as conn:
            conn.execute("INSERT INTO documents(id, filename, extension, sha256, char_count) VALUES(?,?,?,?,?)", (doc_id, safe_name, ext, digest, len(extracted)))
            for idx, chunk in enumerate(chunks):
                cur = conn.execute("INSERT INTO chunks(document_id, chunk_index, content) VALUES(?,?,?)", (doc_id, idx, chunk))
                conn.execute("INSERT INTO chunks_fts(content, document_id, chunk_id) VALUES(?,?,?)", (chunk, doc_id, str(cur.lastrowid)))
        return {"document_id": doc_id, "filename": safe_name, "characters_extracted": len(extracted), "chunks_indexed": len(chunks), "status": "indexed"}
    finally:
        try: temp_path.unlink(missing_ok=True)
        except OSError: pass


def list_documents() -> list[dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute("SELECT id, filename, extension, created_at, char_count FROM documents ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]


def retrieve(query: str, document_ids: list[str] | None = None, limit: int = 6) -> list[dict[str, str]]:
    tokens = re.findall(r"[A-Za-z0-9_]{2,}", query.lower())
    if not tokens: return []
    # FTS5 uses sparse lexical retrieval. This is a local, auditable RAG baseline, not embedding-based semantic search.
    fts_query = " OR ".join('"' + t.replace('"', '') + '"' for t in tokens[:20])
    with _connect() as conn:
        sql = "SELECT c.content, d.filename, c.document_id FROM chunks_fts f JOIN chunks c ON c.id=CAST(f.chunk_id AS INTEGER) JOIN documents d ON d.id=c.document_id WHERE chunks_fts MATCH ?"
        params: list[Any] = [fts_query]
        if document_ids:
            placeholders = ",".join("?" for _ in document_ids)
            sql += f" AND c.document_id IN ({placeholders})"
            params.extend(document_ids)
        sql += " ORDER BY bm25(chunks_fts) LIMIT ?"
        params.append(limit)
        try: rows = conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError: return []
        return [{"content": r["content"], "filename": r["filename"], "document_id": r["document_id"]} for r in rows]
