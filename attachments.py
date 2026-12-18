"""Attachments: download a posting's files from SAM.gov, pull out the text, and save it.

Most of what a bidder must do lives in the attached files (statement of work, specs, forms), not in
the short description. We read PDFs, Word (.docx) files and plain text, and save the text so the AI
checklist and bid / no-bid can use it. Each file is downloaded once.

These downloads do NOT use the SAM.gov API key: the links on a posting send you to the file on
Amazon storage. So they don't count toward SAM_DAILY_CALL_LIMIT. They have their own daily limit
(ATTACHMENT_FILES_PER_DAY) so we stay polite.
"""

import io
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from db import get_conn, init_db

log = logging.getLogger("contract_finder")

ALLOWED_PREFIX = "https://sam.gov/api/prod/opps/"  # only ever download SAM.gov attachment links
MAX_BYTES = 25 * 1024 * 1024    # skip files over 25 MB
MAX_PAGES = 300                 # read at most this many PDF pages
MAX_FILES_PER_POSTING = 15
MAX_TEXT_CHARS = 400_000        # text saved per file (the AI gets a smaller slice, see ai_briefs)
DEFAULT_POSTINGS_PER_RUN = 5    # the daily job reads attachments for this many top matches
DEFAULT_FILES_PER_DAY = 150

# What happened to each file, in plain words for the posting page.
STATUS_TEXT = {
    "read": "Read",
    "scanned": "Scanned images only, no text to read",
    "too_big": "Over 25 MB, skipped",
    "unsupported": "This file type isn't read yet",
    "failed": "Couldn't download or open",
}


class AttachmentError(Exception):
    """A friendly message the posting page can show."""


# ---------- settings ----------

def _int_setting(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


def postings_per_run() -> int:
    return _int_setting("ATTACHMENTS_PER_RUN", DEFAULT_POSTINGS_PER_RUN)


def files_per_day() -> int:
    return _int_setting("ATTACHMENT_FILES_PER_DAY", DEFAULT_FILES_PER_DAY)


def files_today() -> int:
    init_db()
    with get_conn() as conn:
        return conn.execute(
            """SELECT COUNT(*) FROM api_calls WHERE service='sam_files'
               AND date(at, 'localtime') = date('now', 'localtime')""").fetchone()[0]


# ---------- downloading ----------

def links(opp) -> list[str]:
    """The attachment links SAM.gov lists for a posting (from the saved search result)."""
    try:
        raw = json.loads(opp["raw_json"] or "{}")
    except (json.JSONDecodeError, TypeError, KeyError, IndexError):
        return []
    return [u for u in (raw.get("resourceLinks") or []) if isinstance(u, str)][:MAX_FILES_PER_POSTING]


def _file_name(disposition: str | None, url: str) -> str:
    """Pull the file name out of the Content-Disposition header, else use the end of the link."""
    d = disposition or ""
    m = re.search(r"filename\*=UTF-8''([^;]+)", d, re.I)
    if m:
        return urllib.parse.unquote(m.group(1)).strip()
    m = re.search(r'filename="?([^";]+)"?', d, re.I)
    if m:
        # SAM.gov sends names like "Amendment+0001+W912.pdf" or "Reps+%26+Certs.pdf": decode them.
        return urllib.parse.unquote_plus(m.group(1)).strip()
    return url.rstrip("/").split("/")[-2] if url.endswith("/download") else url.rsplit("/", 1)[-1]


def _download(url: str) -> tuple[bytes | None, str, str]:
    """Returns (bytes or None if too big, file name, content type). Tests replace this function."""
    req = urllib.request.Request(url, headers={"User-Agent": "contract-finder"})
    with urllib.request.urlopen(req, timeout=90) as resp:  # follows SAM.gov's redirect to the file
        name = _file_name(resp.headers.get("Content-Disposition"), url)
        ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        size = resp.headers.get("Content-Length")
        if size and size.isdigit() and int(size) > MAX_BYTES:
            return None, name, ctype
        data = resp.read(MAX_BYTES + 1)
    return (None if len(data) > MAX_BYTES else data), name, ctype


# ---------- reading text ----------

def _kind(name: str, ctype: str, data: bytes) -> str:
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if ext == "pdf" or ctype == "application/pdf" or data[:5] == b"%PDF-":
        return "pdf"
    if ext == "docx" or ctype.endswith("wordprocessingml.document"):
        return "docx"
    if ext in ("txt", "csv", "htm", "html", "xml") or ctype.startswith("text/"):
        return "text"
    return "other"


def pdf_text(data: bytes) -> tuple[str, int]:
    """(text, page count) of a PDF. Scanned PDFs give little or no text."""
    from pypdf import PdfReader  # imported here so the rest of the app works even if pypdf is missing
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        reader.decrypt("")  # many government PDFs are "encrypted" with an empty password
    pages = len(reader.pages)
    parts = []
    for i, page in enumerate(reader.pages):
        if i >= MAX_PAGES:
            parts.append(f"[... stopped after {MAX_PAGES} pages ...]")
            break
        try:
            parts.append(page.extract_text() or "")
        except Exception:  # one bad page shouldn't lose the whole file
            parts.append("")
    return "\n\n".join(parts), pages


def docx_text(data: bytes) -> str:
    """Text of a Word .docx file. A .docx is a zip of XML files; the words are in word/document.xml."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab/>", "\t", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    import html
    return html.unescape(text)


def tidy(text: str) -> str:
    text = text.replace("\x00", "").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()[:MAX_TEXT_CHARS]


def extract(data: bytes, name: str, ctype: str) -> tuple[str, str, int | None]:
    """(status, text, pages) for one downloaded file."""
    kind = _kind(name, ctype, data)
    if kind == "pdf":
        text, pages = pdf_text(data)
        text = tidy(text)
        # Fewer than ~40 letters a page means the pages are pictures (scanned), not text.
        if len(re.sub(r"\W", "", text)) < 40 * max(1, min(pages, 5)):
            return "scanned", text, pages
        return "read", text, pages
    if kind == "docx":
        return "read", tidy(docx_text(data)), None
    if kind == "text":
        raw = data.decode("utf-8", "replace")
        if name.lower().endswith((".htm", ".html")) or "<html" in raw[:500].lower():
            raw = re.sub(r"<[^>]+>", " ", raw)
        return "read", tidy(raw), None
    return "unsupported", "", None


# ---------- saving and reading back ----------

def _save(notice_id: str, url: str, name: str, ctype: str, size: int | None, status: str,
          text: str = "", pages: int | None = None, error: str = "") -> None:
    with get_conn() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO attachments
               (url, notice_id, file_name, content_type, size_bytes, pages, text, status, error)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (url, notice_id, name, ctype, size, pages, text, status, error[:300]))


def saved(notice_id: str) -> list[dict]:
    """Files already read for this posting, in the order SAM.gov lists them."""
    init_db()
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM attachments WHERE notice_id=?", (notice_id,)).fetchall()
        opp = conn.execute("SELECT raw_json FROM opportunities WHERE notice_id=?", (notice_id,)).fetchone()
    order = {u: i for i, u in enumerate(links(opp))} if opp else {}
    return sorted((dict(r) for r in rows), key=lambda r: order.get(r["url"], 999))


def read_count(notice_id: str) -> int:
    """How many of this posting's files have text the AI can use."""
    return sum(1 for f in saved(notice_id) if f["status"] == "read" and f["text"])


def fetch(opp, force: bool = False) -> dict:
    """Download and read every attachment of one posting. Returns counts by status.

    Skips files already saved (unless force). Raises AttachmentError if today's file limit is used up
    before anything could be read.
    """
    init_db()
    notice_id = opp["notice_id"]
    done = {f["url"] for f in saved(notice_id)} if not force else set()
    counts = {"read": 0, "scanned": 0, "too_big": 0, "unsupported": 0, "failed": 0, "already": 0}
    for url in links(opp):
        if url in done:
            counts["already"] += 1
            continue
        if not url.startswith(ALLOWED_PREFIX):
            log.warning("Skipped an attachment link that isn't on SAM.gov: %s", url[:80])
            continue
        if files_today() >= files_per_day():
            if not any(counts[k] for k in ("read", "scanned", "too_big", "unsupported", "failed")):
                raise AttachmentError(f"Today's attachment download limit ({files_per_day()} files) is used up. "
                                      "It resets at midnight; you can raise ATTACHMENT_FILES_PER_DAY in .env.")
            break
        with get_conn() as conn:
            conn.execute("INSERT INTO api_calls (service, kind) VALUES ('sam_files', 'attachment')")
        name, ctype, size = "", "", None
        try:
            data, name, ctype = _download(url)
            if data is None:
                _save(notice_id, url, name, ctype, None, "too_big")
                counts["too_big"] += 1
                continue
            size = len(data)
            status, text, pages = extract(data, name, ctype)
            _save(notice_id, url, name, ctype, size, status, text, pages)
            counts[status] += 1
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            log.warning("Couldn't download attachment %s for %s: %s", url[-60:], notice_id, e)
            _save(notice_id, url, name or "Attachment", ctype, size, "failed", error=str(e))
            counts["failed"] += 1
        except Exception as e:  # a broken or odd file: note it and move on to the next one
            log.warning("Couldn't read attachment %s for %s: %s", name or url[-60:], notice_id, e)
            _save(notice_id, url, name or "Attachment", ctype, size, "failed", error=f"Couldn't read the file: {e}")
            counts["failed"] += 1
    return counts


def for_ai(notice_id: str, budget_chars: int) -> tuple[str, int]:
    """Attachment text for an AI prompt, at most budget_chars long. Returns (text block, files used).

    Each file gets an even share of the budget, so one huge spec sheet can't crowd out a short but
    important instructions file.
    """
    files = [f for f in saved(notice_id) if f["status"] == "read" and f["text"]]
    if not files or budget_chars <= 0:
        return "", 0
    share = budget_chars // len(files)
    # Short files don't need their whole share; give what's left over to the longer ones.
    spare = sum(max(0, share - len(f["text"])) for f in files)
    long_ones = [f for f in files if len(f["text"]) > share]
    extra = spare // len(long_ones) if long_ones else 0
    blocks = []
    for f in files:
        limit = share + extra if len(f["text"]) > share else share
        body = f["text"][:limit]
        if len(f["text"]) > limit:
            body += "\n[... rest of this file cut to keep costs down ...]"
        blocks.append(f'<attachment name="{f["file_name"]}">\n{body}\n</attachment>')
    return "\n\n".join(blocks), len(files)


def prefetch(rows, limit: int | None = None) -> dict:
    """Read attachments for the first `limit` postings in rows that have any (for the daily job)."""
    limit = postings_per_run() if limit is None else limit
    totals = {"postings": 0, "read": 0, "scanned": 0, "failed": 0, "other": 0}
    for opp in rows:
        if totals["postings"] >= limit:
            break
        urls = links(opp)
        if not urls:
            continue
        have = {f["url"] for f in saved(opp["notice_id"])}
        if all(u in have for u in urls):
            continue  # already read; move on to the next posting instead of using up the limit
        try:
            c = fetch(opp)
        except AttachmentError as e:
            log.info("%s", e)
            break
        totals["postings"] += 1
        totals["read"] += c["read"]
        totals["scanned"] += c["scanned"]
        totals["failed"] += c["failed"]
        totals["other"] += c["too_big"] + c["unsupported"]
    return totals
