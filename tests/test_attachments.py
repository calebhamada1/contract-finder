"""Reading attachments: PDF / Word text, scanned files, limits, saving, and feeding the AI.

Downloads are faked (attachments._download is replaced), so nothing here goes online.
"""

import io
import json
import urllib.error
import zipfile

import pytest

import ai_briefs
import attachments
from db import get_conn
from scoring import score_all
from tests.test_ai_briefs import FakeClient

BASE = "https://sam.gov/api/prod/opps/v3/opportunities/resources/files/"


def make_pdf(lines: list[str] | None) -> bytes:
    """A one-page PDF. With lines it has real text; with None it's like a scan (a drawing, no text)."""
    if lines:
        content = "BT /F1 12 Tf 72 720 Td " + " ".join(f"({t}) Tj 0 -16 Td" for t in lines) + " ET"
    else:
        content = "0 0 m 300 300 l S"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def make_docx(paragraphs: list[str]) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
           f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


SOW = ["STATEMENT OF WORK", "Contractor shall hold AS9100 certification.",
       "Technical proposal limited to 10 pages.", "Site visit on January 8 2027 at 10 AM."]


@pytest.fixture
def files(monkeypatch):
    """Fake SAM.gov files. Returns the download log so tests can count downloads."""
    store = {
        BASE + "a/download": (make_pdf(SOW), "Statement of Work.pdf", "application/pdf"),
        BASE + "b/download": (make_docx(["Submit offers by email to the buyer.", "Include form SF-1449."]),
                              "Instructions.docx",
                              "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
        BASE + "c/download": (make_pdf(None), "Drawing scan.pdf", "application/pdf"),
        BASE + "d/download": (b"PK\x03\x04 not really a sheet", "Price sheet.xlsx", "application/vnd.ms-excel"),
    }
    calls = []

    def fake(url):
        calls.append(url)
        if url not in store:
            raise urllib.error.URLError("not found")
        return store[url]

    monkeypatch.setattr(attachments, "_download", fake)
    return calls


@pytest.fixture
def posting(loaded_db, descriptions):
    """A fixture posting whose SAM.gov record lists our four fake files."""
    nid = next(iter(descriptions))
    with get_conn() as conn:
        raw = json.loads(conn.execute("SELECT raw_json FROM opportunities WHERE notice_id=?", (nid,)).fetchone()[0])
        raw["resourceLinks"] = [BASE + f"{k}/download" for k in "abcd"]
        conn.execute("UPDATE opportunities SET raw_json=? WHERE notice_id=?", (json.dumps(raw), nid))
        return conn.execute("SELECT * FROM opportunities WHERE notice_id=?", (nid,)).fetchone()


def test_pdf_and_docx_text_is_read():
    status, text, pages = attachments.extract(make_pdf(SOW), "sow.pdf", "application/pdf")
    assert status == "read" and pages == 1 and "AS9100" in text and "10 pages" in text
    status, text, _ = attachments.extract(make_docx(["Hello", "World"]), "x.docx", "")
    assert status == "read" and text.split() == ["Hello", "World"]


def test_scanned_and_unsupported_files_are_marked():
    assert attachments.extract(make_pdf(None), "scan.pdf", "application/pdf")[0] == "scanned"
    assert attachments.extract(b"\x00\x01", "sheet.xlsx", "")[0] == "unsupported"


def test_file_name_from_header():
    assert attachments._file_name('attachment; filename="Amendment 0001.pdf"', BASE + "x/download") == "Amendment 0001.pdf"
    assert attachments._file_name("attachment; filename*=UTF-8''Spec%20Sheet.pdf", "u") == "Spec Sheet.pdf"
    assert attachments._file_name(None, BASE + "abc123/download") == "abc123"
    assert attachments._file_name('attachment; filename="Reps+%26+Certs+J-2.pdf"', "u") == "Reps & Certs J-2.pdf"


def test_fetch_saves_each_file_once(posting, files):
    counts = attachments.fetch(posting)
    assert (counts["read"], counts["scanned"], counts["unsupported"]) == (2, 1, 1)
    saved = attachments.saved(posting["notice_id"])
    assert [f["file_name"] for f in saved] == ["Statement of Work.pdf", "Instructions.docx",
                                               "Drawing scan.pdf", "Price sheet.xlsx"]   # SAM.gov's order
    assert attachments.read_count(posting["notice_id"]) == 2
    assert attachments.files_today() == 4
    again = attachments.fetch(posting)
    assert again["already"] == 4 and len(files) == 4          # nothing downloaded twice


def test_failed_and_too_big_files_dont_stop_the_rest(posting, files, monkeypatch):
    real = attachments._download

    def flaky(url):
        if url.endswith("a/download"):
            raise urllib.error.URLError("timed out")
        if url.endswith("b/download"):
            return None, "Huge drawings.zip", "application/zip"
        return real(url)

    monkeypatch.setattr(attachments, "_download", flaky)
    counts = attachments.fetch(posting)
    assert counts["failed"] == 1 and counts["too_big"] == 1 and counts["scanned"] == 1
    status = {f["file_name"]: f["status"] for f in attachments.saved(posting["notice_id"])}
    assert status["Huge drawings.zip"] == "too_big"


def test_daily_file_limit(posting, files, monkeypatch):
    monkeypatch.setenv("ATTACHMENT_FILES_PER_DAY", "2")
    assert attachments.fetch(posting)["read"] == 2          # reads 2, then stops at the limit
    assert attachments.files_today() == 2
    with pytest.raises(attachments.AttachmentError):        # nothing left today: a friendly error
        attachments.fetch(posting)
    assert len(files) == 2


def test_only_sam_links_are_downloaded(posting, files):
    with get_conn() as conn:
        raw = json.loads(posting["raw_json"])
        raw["resourceLinks"] = ["https://evil.example.com/file.pdf", BASE + "a/download"]
        conn.execute("UPDATE opportunities SET raw_json=? WHERE notice_id=?", (json.dumps(raw), posting["notice_id"]))
        opp = conn.execute("SELECT * FROM opportunities WHERE notice_id=?", (posting["notice_id"],)).fetchone()
    attachments.fetch(opp)
    assert files == [BASE + "a/download"]


def test_ai_text_shares_the_budget(posting, files):
    attachments.fetch(posting)
    text, n = attachments.for_ai(posting["notice_id"], 10_000)
    assert n == 2 and '<attachment name="Statement of Work.pdf">' in text and "SF-1449" in text
    with get_conn() as conn:  # make the SOW huge: it gets cut, the short instructions file stays whole
        conn.execute("UPDATE attachments SET text=? WHERE file_name='Statement of Work.pdf'", ("word " * 50_000,))
    text, _ = attachments.for_ai(posting["notice_id"], 10_000)
    assert "SF-1449" in text and "rest of this file cut" in text and len(text) < 10_600


def test_ai_uses_attachments_and_remakes_once_they_are_read(posting, files, shop_profile):
    score_all()
    client = FakeClient()
    ai_briefs.run(notice_ids=[posting["notice_id"]], client=client)
    assert len(client.calls) == 2                                   # brief + checklist, no attachments yet
    assert "<attachment" not in client.calls[0]["messages"][0]["content"]
    assert ai_briefs.latest(posting["notice_id"], "brief")["files_used"] == 0

    attachments.fetch(posting)
    ai_briefs.run(notice_ids=[posting["notice_id"]], client=client)
    assert len(client.calls) == 4                                   # remade with the files
    prompt = client.calls[2]["messages"][0]["content"]
    assert '<attachment name="Statement of Work.pdf">' in prompt and "AS9100" in prompt
    assert "Drawing scan.pdf" not in prompt                         # scanned file has no text to send
    assert ai_briefs.latest(posting["notice_id"], "checklist")["files_used"] == 2

    ai_briefs.run(notice_ids=[posting["notice_id"]], client=client)
    assert len(client.calls) == 4                                   # cached now


def test_checklist_can_come_from_attachments_alone(posting, files, shop_profile):
    with get_conn() as conn:
        conn.execute("UPDATE opportunities SET description=NULL WHERE notice_id=?", (posting["notice_id"],))
    score_all()
    client = FakeClient()
    ai_briefs.run(notice_ids=[posting["notice_id"]], kinds=("checklist",), client=client)
    assert client.calls == []                                       # nothing to read yet
    attachments.fetch(posting)
    ai_briefs.run(notice_ids=[posting["notice_id"]], kinds=("checklist",), client=client)
    assert len(client.calls) == 1


def test_prefetch_skips_postings_already_read(posting, files):
    rows = [posting]
    assert attachments.prefetch(rows, limit=5)["postings"] == 1
    assert attachments.prefetch(rows, limit=5)["postings"] == 0
    assert len(files) == 4


def test_posting_page_attachments_tab(posting, files, shop_profile):
    from tests.test_pages import assert_ok, run_page
    score_all()
    ai_briefs.run(notice_ids=[posting["notice_id"]], client=FakeClient())   # brief made before files were read
    at = run_page("views/detail.py", {"id": posting["notice_id"]})
    assert_ok(at)
    assert any("Attachments (4)" == t.label for t in at.tabs)
    assert any(b.label == "Read attachments" for b in at.button)

    attachments.fetch(posting)
    at = run_page("views/detail.py", {"id": posting["notice_id"]})
    assert_ok(at)
    labels = [e.label for e in at.expander]
    assert any(l.startswith("Statement of Work.pdf · 1 page") for l in labels)
    assert any("Scanned images only" in l for l in labels)
    assert not any(b.label == "Read attachments" for b in at.button)
    assert any(b.label == "Update the AI with the attachments" for b in at.button)
