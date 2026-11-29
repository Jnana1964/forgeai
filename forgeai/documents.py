"""Load a folder of documents and cut it into citeable chunks.

Supported: .pdf (per page), .docx, .txt, .md, .csv. Anything else is listed as skipped so the
report can say so instead of silently ignoring it. A PDF page with no extractable text (scanned)
is flagged too: the factory must not pretend it read it.
"""
from __future__ import annotations

import csv
import io
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path

SUPPORTED = {".pdf", ".docx", ".txt", ".md", ".csv"}


@dataclass
class Document:
    doc_id: str  # file name, used as the citation source
    path: str
    kind: str
    pages: list[tuple[int, str]] = field(default_factory=list)  # (page number, text)
    csv_header: list[str] = field(default_factory=list)
    csv_rows: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(t for _, t in self.pages)


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    page: int
    text: str


def _load_pdf(path: Path) -> list[tuple[int, str]]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]


def _load_docx(path: Path) -> list[tuple[int, str]]:
    import docx

    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return [(1, "\n\n".join(parts))]


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def load_folder(folder: str | Path) -> tuple[list[Document], list[str]]:
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Document folder not found: {folder}")
    docs, skipped = [], []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        if path.name.startswith(".") or path.name.startswith("~$"):
            continue
        ext = path.suffix.lower()
        rel = str(path.relative_to(folder)).replace("\\", "/")
        if ext not in SUPPORTED:
            skipped.append(f"{rel}: unsupported type {ext or '(none)'}")
            continue
        doc = Document(doc_id=rel, path=str(path), kind=ext.lstrip("."))
        try:
            if ext == ".pdf":
                doc.pages = _load_pdf(path)
                empty = [n for n, t in doc.pages if len(t.strip()) < 20]
                if empty:
                    doc.warnings.append(f"pages without extractable text (scanned?): {empty}")
            elif ext == ".docx":
                doc.pages = _load_docx(path)
            elif ext == ".csv":
                text = _read_text(path)
                reader = csv.DictReader(io.StringIO(text))
                doc.csv_header = [h.strip() for h in (reader.fieldnames or [])]
                doc.csv_rows = [{(k or "").strip(): (v or "").strip() for k, v in row.items()} for row in reader]
                doc.pages = [(1, text)]
            else:
                doc.pages = [(1, _read_text(path))]
        except Exception as e:  # a broken file must not kill the run
            skipped.append(f"{rel}: failed to read ({type(e).__name__}: {e})")
            continue
        if not doc.text.strip():
            skipped.append(f"{rel}: no extractable text")
            continue
        docs.append(doc)
    return docs, skipped


# chunking -------------------------------------------------------------------------

def _units(text: str, max_len: int) -> list[str]:
    """Paragraphs, falling back to sentences when a paragraph is too long."""
    text = text.replace("\r", "")
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    units = []
    for p in paras:
        p = re.sub(r"[ \t]*\n[ \t]*", " ", p)
        p = re.sub(r"\s+", " ", p)
        if len(p) <= max_len:
            units.append(p)
            continue
        sents = re.split(r"(?<=[.!?;:])\s+", p)
        for s in sents:
            while len(s) > max_len:  # pathological line with no punctuation
                units.append(s[:max_len])
                s = s[max_len:]
            if s:
                units.append(s)
    return units


def _csv_chunks(doc: Document, rows_per_chunk: int) -> list[Chunk]:
    chunks = []
    for start in range(0, len(doc.csv_rows), rows_per_chunk):
        rows = doc.csv_rows[start : start + rows_per_chunk]
        lines = [f"Rows {start + 1} to {start + len(rows)} of {doc.doc_id} (columns: {', '.join(doc.csv_header)})"]
        for r in rows:
            lines.append("; ".join(f"{k}: {v}" for k, v in r.items() if v != ""))
        chunks.append(Chunk(f"{doc.doc_id}#r{start + 1}", doc.doc_id, 1, "\n".join(lines)))
    return chunks


def chunk_documents(docs: list[Document], chunk_size: int = 800, chunk_overlap: int = 120, csv_rows_per_chunk: int = 5) -> list[Chunk]:
    chunks: list[Chunk] = []
    for doc in docs:
        if doc.kind == "csv":
            chunks.extend(_csv_chunks(doc, csv_rows_per_chunk))
            continue
        for page_no, page_text in doc.pages:
            units = _units(page_text, chunk_size)
            buf: list[str] = []
            n = 0

            def flush():
                nonlocal buf
                if buf:
                    chunks.append(Chunk(f"{doc.doc_id}#p{page_no}c{len([c for c in chunks if c.doc_id == doc.doc_id and c.page == page_no]) + 1}", doc.doc_id, page_no, " ".join(buf)))

            for u in units:
                if buf and sum(len(x) + 1 for x in buf) + len(u) > chunk_size:
                    flush()
                    carry, size = [], 0
                    for prev in reversed(buf):  # overlap: carry trailing units up to chunk_overlap chars
                        if size + len(prev) > chunk_overlap:
                            break
                        carry.insert(0, prev)
                        size += len(prev)
                    buf = carry
                buf.append(u)
                n += 1
            flush()
    return chunks


# inventory for prompts -----------------------------------------------------------

def _headings(text: str, limit: int = 12) -> list[str]:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if 3 <= len(s) <= 70 and not s.endswith((".", ",", ";")) and (re.match(r"^(\d+(\.\d+)*\.?|section|part|chapter)\s", s, re.I) or s.istitle() or s.isupper()):
            if s not in out:
                out.append(s)
        if len(out) >= limit:
            break
    return out


def inventory(docs: list[Document], skipped: list[str]) -> dict:
    items = []
    for d in docs:
        item = {"file": d.doc_id, "type": d.kind, "pages": len(d.pages), "characters": len(d.text)}
        if d.kind == "csv":
            item["columns"] = d.csv_header
            item["row_count"] = len(d.csv_rows)
            item["sample_rows"] = d.csv_rows[:3]
        else:
            item["headings"] = _headings(d.text)
            item["opening"] = re.sub(r"\s+", " ", d.text[:350]).strip()
        if d.warnings:
            item["warnings"] = d.warnings
        items.append(item)
    return {"documents": items, "skipped": skipped, "total_documents": len(docs)}


def suggest_retrieval(docs: list[Document]) -> dict:
    """Deterministic starting point. The optimizer tunes these from eval evidence; a model never guesses them."""
    paras = []
    for d in docs:
        if d.kind == "csv":
            continue
        paras += [len(p) for p in re.split(r"\n\s*\n", d.text) if p.strip()]
    med = statistics.median(paras) if paras else 600
    chunk_size = 600 if med < 300 else 800  # long "paragraphs" usually mean PDF text without blank lines
    total = sum(len(d.text) for d in docs)
    top_k = 4 if total < 60000 else 5
    return {"chunk_size": chunk_size, "chunk_overlap": 120, "top_k": top_k, "csv_rows_per_chunk": 3, "query_expansion": False}
