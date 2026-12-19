"""CSV exports of matches and the pipeline, for spreadsheets."""

import csv
import io

from db import get_conn, init_db
from queries import BIDDABLE_SQL, LATEST_SQL, OPEN_SQL


def _csv(rows: list, columns: list[str]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(columns)
    for r in rows:
        w.writerow([r[c] for c in columns])
    return buf.getvalue()


def matches_csv(company_id: int, min_score: int = 50) -> str:
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            f"""SELECT m.fit_score, o.title, o.agency, o.notice_type, o.naics_code, o.psc_code, o.set_aside,
                       o.pop_state, o.posted_date, o.response_deadline, o.sam_link
                FROM matches m JOIN opportunities o ON o.notice_id = m.opportunity_id
                WHERE m.company_id = ? AND m.fit_score >= ? AND {LATEST_SQL} AND {OPEN_SQL} AND {BIDDABLE_SQL}
                ORDER BY m.fit_score DESC""", (company_id, min_score)).fetchall()
    return _csv(rows, ["fit_score", "title", "agency", "notice_type", "naics_code", "psc_code", "set_aside",
                       "pop_state", "posted_date", "response_deadline", "sam_link"])


def pipeline_csv(company_id: int) -> str:
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT p.status, p.owner, p.due_date, p.notes, m.fit_score, o.title, o.agency,
                      o.response_deadline, o.sam_link
               FROM pipeline p JOIN opportunities o ON o.notice_id = p.opportunity_id
               LEFT JOIN matches m ON m.opportunity_id = p.opportunity_id AND m.company_id = p.company_id
               WHERE p.company_id = ? ORDER BY p.status, o.response_deadline""", (company_id,)).fetchall()
    return _csv(rows, ["status", "owner", "due_date", "notes", "fit_score", "title", "agency",
                       "response_deadline", "sam_link"])


# ---- Calendar (.ics) ---------------------------------------------------------------
# One event per response deadline, so deadlines show up in Outlook, Google or Apple Calendar.

def _ics_text(value: str) -> str:
    """Escape text the way the calendar format (RFC 5545) wants it."""
    return (value or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Calendar lines may be at most 75 characters; longer ones continue on the next line after a space."""
    out = []
    while len(line) > 74:
        out.append(line[:74])
        line = " " + line[74:]
    out.append(line)
    return "\r\n".join(out)


def ics(rows: list, now: str | None = None) -> str:
    """A calendar file with a 1-hour event at each posting's response deadline, plus a reminder a day before."""
    from datetime import datetime, timezone
    stamp = now or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Contract Finder//Deadlines//EN", "CALSCALE:GREGORIAN"]
    for r in rows:
        dl = r["deadline_utc"]
        if not dl:
            continue
        start = dl.replace("-", "").replace(":", "").replace(" ", "T") + "Z"
        hour = int(start[9:11])
        end = start[:9] + f"{min(hour + 1, 23):02d}" + start[11:]
        title = r["title"] or "Contract posting"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{r['notice_id']}@contract-finder",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{start}",
            f"DTEND:{end}",
            _fold(f"SUMMARY:{_ics_text('Due: ' + title)}"),
            _fold(f"DESCRIPTION:{_ics_text('Response deadline for ' + title + '. ' + (r['sam_link'] or ''))}"),
            _fold(f"URL:{r['sam_link'] or ''}"),
            "BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:Contract deadline tomorrow", "TRIGGER:-P1D", "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def posting_ics(notice_id: str) -> str:
    init_db()
    with get_conn() as conn:
        rows = conn.execute("SELECT notice_id, title, deadline_utc, sam_link FROM opportunities WHERE notice_id=?",
                            (notice_id,)).fetchall()
    return ics(rows)


def pipeline_ics(company_id: int) -> str:
    """Deadlines of everything you're still pursuing (Interested, Pending, Bidding)."""
    init_db()
    with get_conn() as conn:
        rows = conn.execute(
            f"""SELECT o.notice_id, o.title, o.deadline_utc, o.sam_link FROM pipeline p
                JOIN opportunities o ON o.notice_id = p.opportunity_id
                WHERE p.company_id = ? AND p.status IN ('Interested', 'Pending', 'Bidding') AND {OPEN_SQL}
                ORDER BY o.deadline_utc""", (company_id,)).fetchall()
    return ics(rows)


# ---- Excel (.xlsx) -------------------------------------------------------------------
# An .xlsx file is a zip of small XML files. Writing the few we need with the standard library keeps
# the app free of a spreadsheet dependency. Text is stored inline; the header row is bold, frozen and
# filterable, and long text wraps.

def _col(n: int) -> str:
    """0 -> 'A', 25 -> 'Z', 26 -> 'AA'."""
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref: str, value, style: int) -> str:
    from xml.sax.saxutils import escape
    if isinstance(value, bool) or value is None:
        value = "" if value is None else ("Yes" if value else "No")
    if isinstance(value, (int, float)):
        return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
    text = escape(str(value)).replace("\r", "")
    text = "".join(ch for ch in text if ch in "\t\n" or ord(ch) >= 32)   # XML can't hold control characters
    return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{text[:32000]}</t></is></c>'


def _sheet(header: list, rows: list) -> str:
    widths = []
    for i in range(len(header)):
        longest = max([len(str(header[i]))] + [len(str(r[i])) for r in rows if i < len(r)] or [8])
        widths.append(max(8, min(60, longest + 2)))
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths))
    out = [f'<row r="1">' + "".join(_cell(f"{_col(i)}1", h, 1) for i, h in enumerate(header)) + "</row>"]
    for n, r in enumerate(rows, 2):
        out.append(f'<row r="{n}">' + "".join(_cell(f"{_col(i)}{n}", v, 2) for i, v in enumerate(r)) + "</row>")
    last = f"{_col(len(header) - 1)}{len(rows) + 1}"
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
            'state="frozen"/></sheetView></sheetViews>'
            f'<cols>{cols}</cols><sheetData>{"".join(out)}</sheetData>'
            f'<autoFilter ref="A1:{last}"/></worksheet>')


def xlsx(sheets: list[tuple[str, list, list]]) -> bytes:
    """An Excel workbook from [(sheet name, header row, rows)]. Returns the file's bytes."""
    import zipfile
    from xml.sax.saxutils import escape
    ns = "http://schemas.openxmlformats.org"
    names = [escape(n[:31]) for n, _, _ in sheets]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   f'<Types xmlns="{ns}/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.'
                             'openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(1, len(sheets) + 1)) + "</Types>")
        z.writestr("_rels/.rels",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{ns}/package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{ns}/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   "</Relationships>")
        z.writestr("xl/workbook.xml",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{ns}/spreadsheetml/2006/main" '
                   f'xmlns:r="{ns}/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(names, 1))
                   + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{ns}/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i}" Type="{ns}/officeDocument/2006/relationships/worksheet" '
                             f'Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
                   + f'<Relationship Id="rId{len(sheets) + 1}" Type="{ns}/officeDocument/2006/relationships/styles" '
                     'Target="styles.xml"/></Relationships>')
        # Styles: 0 default, 1 bold header with a light fill, 2 wrapped text aligned to the top.
        z.writestr("xl/styles.xml",
                   f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="{ns}/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
                   '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
                   '<fill><patternFill patternType="solid"><fgColor rgb="FFE8EEF7"/></patternFill></fill></fills>'
                   '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="3"><xf/>'
                   '<xf fontId="1" fillId="2" applyFont="1" applyFill="1"/>'
                   '<xf applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf></cellXfs>'
                   "</styleSheet>")
        for i, (_, header, rows) in enumerate(sheets, 1):
            z.writestr(f"xl/worksheets/sheet{i}.xml", _sheet(header, rows))
    return buf.getvalue()
