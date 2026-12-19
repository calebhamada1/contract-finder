"""Compliance matrix: items come from the documents, quotes are checked, nothing saved on refusals,
your progress survives a rebuild, and the Excel export opens. The Claude client is faked."""

import io
import json
import zipfile
from types import SimpleNamespace

import pytest

import attachments
import compliance
from db import get_conn
from tests.test_attachments import files, posting  # noqa: F401  (fixtures)


class FakeClaude:
    """Returns the queued answers in order (the last one repeats)."""

    def __init__(self, *payloads, stop_reason="end_turn"):
        self.calls = []
        self.payloads = list(payloads)
        self.stop_reason = stop_reason
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=self.messages)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        p = self.payloads[min(len(self.calls), len(self.payloads)) - 1]
        return SimpleNamespace(stop_reason=self.stop_reason,
                               content=[SimpleNamespace(type="text", text=json.dumps(p))],
                               usage=SimpleNamespace(input_tokens=20000, output_tokens=2000))


def item(kind, req, quote, source="Statement of Work.pdf", **kw):
    return {"kind": kind, "requirement": req, "quote": quote, "source": source, "ref": kw.get("ref", ""),
            "volume": kw.get("volume", ""), "page_limit": kw.get("page_limit", ""), "due": kw.get("due", "")}


MATRIX = {"items": [
    item("requirement", "Hold AS9100 certification.", "Contractor shall hold AS9100 certification.", ref="C.1"),
    item("instruction", "Keep the technical proposal to 10 pages.", "Technical proposal limited to 10 pages.",
         volume="Technical", page_limit="10 pages", ref="L.2"),
    item("deadline", "Attend the site visit.", "Site visit on January 8 2027 at 10 AM.", due="January 8 2027 10 AM"),
    item("form", "Include form SF-1449.", "Include form SF-1449.", source="Instructions.docx (part 1 of 1)"),
    item("evaluation", "Past performance is judged.", "Offers are judged on past performance first.",
         volume="Past Performance"),                                                     # not in the text
    item("requirement", "Hold AS9100 certification.", "Contractor shall hold AS9100 certification."),  # duplicate
], "evaluation_basis": "Best value", "submission": "Email the buyer."}


@pytest.fixture
def read_posting(posting, files):  # noqa: F811
    attachments.fetch(posting)
    return posting


def test_parts_keep_small_documents_together_and_cut_big_ones():
    chunks, cov = compliance.parts({"A": "a" * 100, "B": "b" * 100}, part_chars=1000)
    assert len(chunks) == 1 and 'name="A"' in chunks[0] and 'name="B"' in chunks[0]
    chunks, cov = compliance.parts({"Big": "x" * 2500}, part_chars=1000, max_parts=2)
    assert len(chunks) == 2 and "part 1 of 3" in chunks[0] and cov["skipped_parts"] == 1
    assert cov["read_chars"] < cov["total_chars"]


def test_build_checks_quotes_merges_and_saves(read_posting):
    client = FakeClaude(MATRIX)
    m = compliance.build(read_posting, client=client)
    call = client.calls[0]
    assert "fallbacks" not in call and "betas" not in call                 # Haiku: no fallback
    assert call["output_config"]["effort"] == "low"
    assert call["output_config"]["format"]["schema"] == compliance.SCHEMA
    assert '<document name="Statement of Work.pdf"' in call["messages"][0]["content"]
    items = m["items"]
    assert len(items) == 5                                                  # duplicate dropped
    assert [i["kind"] for i in items] == ["instruction", "evaluation", "requirement", "form", "deadline"]
    by_req = {i["requirement"]: i for i in items}
    assert by_req["Hold AS9100 certification."]["verified"] is True
    assert by_req["Past performance is judged."]["verified"] is False
    assert by_req["Include form SF-1449."]["source"] == "Instructions.docx"   # part label removed
    assert m["evaluation_basis"] == "Best value" and m["files_used"] == 2
    assert compliance.is_current(read_posting["notice_id"])
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM ai_results WHERE kind='compliance'").fetchone()
    assert row["prompt_version"] == "compliance-v1+files2" and row["cost_usd"] > 0


def test_refusal_and_cut_off_save_nothing(read_posting):
    for stop in ("refusal", "max_tokens"):
        with pytest.raises(compliance.ComplianceError):
            compliance.build(read_posting, client=FakeClaude(MATRIX, stop_reason=stop))
    assert compliance.latest(read_posting["notice_id"]) is None


def test_garbled_answer_saves_nothing(read_posting):
    with pytest.raises(compliance.ComplianceError):
        compliance.build(read_posting, client=FakeClaude({"nope": 1}))
    assert compliance.latest(read_posting["notice_id"]) is None


def test_spend_cap_stops_before_calling(read_posting, monkeypatch):
    monkeypatch.setenv("AI_SPEND_CAP_USD", "0")
    client = FakeClaude(MATRIX)
    with pytest.raises(compliance.ComplianceError, match="spend cap"):
        compliance.build(read_posting, client=client)
    assert client.calls == []


def test_nothing_to_read(loaded_db):
    with get_conn() as conn:
        opp = conn.execute("SELECT * FROM opportunities WHERE description IS NULL LIMIT 1").fetchone()
    with pytest.raises(compliance.ComplianceError, match="nothing to read"):
        compliance.build(opp, client=FakeClaude(MATRIX))


def test_long_solicitation_is_read_in_parts(read_posting, monkeypatch):
    monkeypatch.setattr(compliance, "PART_CHARS", 60)
    client = FakeClaude(MATRIX, {"items": [item("deadline", "Questions due.", "Submit offers by email to the buyer.",
                                                  source="Instructions.docx")],
                                 "evaluation_basis": "", "submission": ""})
    m = compliance.build(read_posting, client=client)
    assert 2 <= len(client.calls) <= compliance.MAX_PARTS
    assert "part 1 of" in client.calls[0]["messages"][0]["content"]
    assert "Questions due." in [i["requirement"] for i in m["items"]]


def test_progress_survives_rebuild(read_posting, it_profile):
    from company import load_profile
    cid = load_profile()["id"]
    nid = read_posting["notice_id"]
    m = compliance.build(read_posting, client=FakeClaude(MATRIX))
    first = m["items"][0]["key"]
    compliance.set_status(cid, nid, first, status="Done", owner="Pat")
    compliance.set_status(cid, nid, m["items"][1]["key"], status="N/A")
    compliance.set_status(cid, nid, first, notes="Draft in shared drive")     # keeps status and owner
    saved = compliance.statuses(cid, nid)
    assert saved[first] == {"status": "Done", "owner": "Pat", "notes": "Draft in shared drive"}
    p = compliance.progress(m["items"], saved)
    assert p == {"total": 4, "done": 1, "drafting": 0, "share": 0.25}
    with get_conn() as conn:   # rebuild (e.g. after more attachments): same quotes keep the same keys
        conn.execute("DELETE FROM ai_results")
    m2 = compliance.build(read_posting, client=FakeClaude(MATRIX))
    assert compliance.statuses(cid, nid)[m2["items"][0]["key"]]["status"] == "Done"


def test_outline_groups_by_volume(read_posting):
    m = compliance.build(read_posting, client=FakeClaude(MATRIX))
    vols = compliance.outline(m["items"])
    assert [v["volume"] for v in vols] == ["Past Performance", "Technical"]
    assert vols[1]["page_limit"] == "10 pages" and len(vols[1]["instructions"]) == 1


def test_excel_and_csv_export(read_posting):
    from forecasts import _xlsx_rows
    m = compliance.build(read_posting, client=FakeClaude(MATRIX))
    data = compliance.workbook(read_posting, m, {m["items"][0]["key"]: {"status": "Done", "owner": "", "notes": ""}})
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert {"xl/workbook.xml", "xl/styles.xml", "xl/worksheets/sheet3.xml"} <= set(z.namelist())
    rows = _xlsx_rows(data)
    assert rows[0] == compliance.EXPORT_COLUMNS
    assert rows[1][1] == "Proposal instructions" and rows[1][10] == "Done"
    assert any(r[7] == "Not found - check" for r in rows[1:])
    csv = compliance.csv_text(m, {})
    assert csv.splitlines()[0].startswith("#,Type,Section")


def test_daily_job_builds_for_pipeline_only(read_posting, it_profile):
    from company import load_profile
    from pipeline import set_status
    cid = load_profile()["id"]
    client = FakeClaude(MATRIX)
    assert compliance.run_for_pipeline(cid, client=client)["built"] == 0      # not tracked yet
    set_status(cid, read_posting["notice_id"], "Interested")
    with get_conn() as conn:   # make sure the fixture posting counts as open
        conn.execute("UPDATE opportunities SET deadline_utc='2999-01-01 00:00:00' WHERE notice_id=?",
                     (read_posting["notice_id"],))
    out = compliance.run_for_pipeline(cid, client=client)
    assert out["built"] == 1 and len(client.calls) == 1
    assert compliance.run_for_pipeline(cid, client=client) == {"built": 0, "current": 1, "errors": []}


def test_compliance_tab_builds_edits_and_exports(read_posting, it_profile, monkeypatch):
    from tests.test_pages import assert_ok, run_page
    client = FakeClaude(MATRIX)
    monkeypatch.setattr("ai_briefs._client", lambda: client)
    nid = read_posting["notice_id"]
    at = run_page("views/detail.py", {"id": nid})
    assert_ok(at)
    next(b for b in at.button if b.label == "Build the compliance matrix").click().run()
    assert_ok(at)
    assert len(client.calls) == 1
    assert any("Compliance matrix" in m.value for m in at.markdown)
    assert any("0 of" in p.proto.text for p in at.get("progress"))
    assert any(d.proto.label == "Excel" for d in at.get("download_button"))
    assert compliance.latest(nid)["items"]
