"""AI summaries of SAM.gov postings, written by Claude.

Each summary is saved on the posting (ai_summary + key_facts), so it's only
paid for once. Needs Claude API access: ANTHROPIC_API_KEY in .env, or a
signed-in `ant auth login` profile on this computer.
"""

import json
from contextlib import contextmanager

import anthropic

from company import load_profile
from config import load_env
from db import get_conn
from sam_pull import NO_DESCRIPTION, fetch_description
from scoring import score_all
from ui import clean_description

MODEL = "claude-opus-5-5"
EFFORT = "medium"  # summaries don't need deep reasoning; raise to "high" if quality falls short

VERDICTS = ["Worth a close look", "Maybe", "Probably skip"]

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "2-4 plain-English sentences: who is buying what, and why it matters.",
        },
        "key_facts": {
            "type": "array",
            "description": "Short label/value facts a bidder needs, only those the posting states.",
            "items": {
                "type": "object",
                "properties": {"label": {"type": "string"}, "value": {"type": "string"}},
                "required": ["label", "value"],
                "additionalProperties": False,
            },
        },
        "watch_outs": {
            "type": "array",
            "description": "Things that could make this hard or impossible to win.",
            "items": {"type": "string"},
        },
        "fit_for_company": {
            "type": "string",
            "description": "1-2 sentences on how well this fits the company profile, and why.",
        },
        "verdict": {"type": "string", "enum": VERDICTS},
    },
    "required": ["summary", "key_facts", "watch_outs", "fit_for_company", "verdict"],
    "additionalProperties": False,
}

SYSTEM = """You help a small company that sells to the US federal government decide which \
SAM.gov contract postings are worth their time. Read the posting and write for a busy \
business owner, not a contracting officer: plain words, no acronyms without a short \
explanation, no filler.

Key facts to look for (include only what the posting actually says; never guess): what is \
being bought, quantity or scope, period of performance, estimated value, contract type, \
place of performance, how and where to submit, response deadline with time zone, deadline \
for questions, required registrations, certifications or security clearances, how offers \
are judged (lowest price vs. best value), and any incumbent or existing contract number.

Watch-outs are concrete risks: sole-source or brand-name requirements, security \
clearances, very short timelines, site visits, bonding, past-performance demands, or a \
mismatch with the company. Leave the list empty if there are none.

The verdict weighs fit with the company against the effort and odds of winning."""


class SummaryError(Exception):
    """A summary couldn't be made (message is safe to show the user)."""


@contextmanager
def api_errors():
    """Turn Claude API errors into a SummaryError with a message that's safe to show."""
    try:
        yield
    except anthropic.AuthenticationError as e:
        raise SummaryError("Claude API sign-in failed. Add ANTHROPIC_API_KEY to the .env file "
                           "or run `ant auth login`.") from e
    except anthropic.PermissionDeniedError as e:
        raise SummaryError(f"The Claude API key isn't allowed to do this: {e.message}") from e
    except anthropic.RateLimitError as e:
        raise SummaryError("Claude API rate limit reached. Try again in a minute.") from e
    except anthropic.BadRequestError as e:
        if "credit balance" in str(e.message).lower():
            raise SummaryError("Your Claude API account is out of credits. Add some under "
                               "Billing in the Claude Console.") from e
        raise SummaryError(f"Claude API rejected the request: {e.message}") from e
    except anthropic.APIStatusError as e:
        raise SummaryError(f"Claude API error ({e.status_code}). Try again later.") from e
    except anthropic.APIConnectionError as e:
        raise SummaryError("Couldn't reach the Claude API. Check your internet connection.") from e
    except anthropic.AnthropicError as e:
        raise SummaryError(f"Claude API problem: {e}") from e
    except TypeError as e:
        if "authentication" not in str(e).lower():
            raise
        # The SDK raises this when it finds no API key and no `ant auth login` profile.
        raise SummaryError("No Claude API credentials found. Add ANTHROPIC_API_KEY to the .env "
                           "file or run `ant auth login`.") from e


def _client() -> anthropic.Anthropic:
    load_env()  # picks up ANTHROPIC_API_KEY from .env if it's there
    return anthropic.Anthropic()


def _posting_text(opp, description: str) -> str:
    facts = {
        "Title": opp["title"],
        "Agency": (opp["agency"] or "").replace(".", " > "),
        "Notice type": opp["notice_type"],
        "Solicitation number": opp["solicitation_number"],
        "NAICS": opp["naics_code"],
        "Set-aside": opp["set_aside"] or "None listed",
        "Place of performance": ", ".join(p for p in (opp["pop_city"], opp["pop_state"]) if p) or "Not listed",
        "Posted": opp["posted_date"],
        "Response deadline": opp["response_deadline"] or "Not listed",
    }
    lines = "\n".join(f"{k}: {v}" for k, v in facts.items() if v)
    return f"<posting>\n{lines}\n\nDescription:\n{description}\n</posting>"


def _profile_text(profile) -> str:
    if not profile:
        return "<company>No company profile yet.</company>"
    return (
        "<company>\n"
        f"Name: {profile['name']}\n"
        f"What they do: {profile['description'] or 'Not given'}\n"
        f"NAICS codes: {', '.join(profile['naics_codes']) or 'None'}\n"
        f"Capabilities: {', '.join(profile['keywords']) or 'None'}\n"
        f"Certifications: {', '.join(profile['set_asides']) or 'None'}\n"
        f"States they work in: {', '.join(profile['states']) or 'Anywhere in the US'}\n"
        "</company>"
    )


def summarize(notice_id: str) -> dict:
    """Write (or rewrite) the AI summary for one posting and save it. Returns the summary dict.

    Fetches the full description from SAM.gov first if it isn't saved yet (about a minute).
    Raises SummaryError or sam_pull.SamError with a user-friendly message.
    """
    with get_conn() as conn:
        opp = conn.execute("SELECT * FROM opportunities WHERE notice_id=?", (notice_id,)).fetchone()
    if not opp:
        raise SummaryError("That posting isn't in the database.")

    description = opp["description"]
    if not description:
        description = fetch_description(notice_id)
        score_all()  # new text can reveal keywords or sole-source wording
    if description == NO_DESCRIPTION:
        description = "(SAM.gov has no description for this posting; use the facts above.)"
    else:
        description = clean_description(description)

    prompt = (
        f"{_profile_text(load_profile())}\n\n{_posting_text(opp, description)}\n\n"
        "Summarize this posting for the company above."
    )

    with api_errors():
        response = _client().beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
            # If Claude's safety checks decline a request, retry it on Anthropic's
            # recommended fallback model instead of failing.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

    if response.stop_reason == "refusal":
        raise SummaryError("Claude declined to summarize this posting.")
    if response.stop_reason == "max_tokens":
        raise SummaryError("The summary was cut off. Try again.")

    text = next((b.text for b in response.content if b.type == "text"), "")
    try:
        result = json.loads(text)
    except json.JSONDecodeError as e:
        raise SummaryError("Claude's answer wasn't in the expected format. Try again.") from e

    result["model"] = response.model
    with get_conn() as conn:
        conn.execute(
            "UPDATE opportunities SET ai_summary=?, key_facts=? WHERE notice_id=?",
            (result["summary"], json.dumps(result), notice_id),
        )
    return result


def saved_summary(opp) -> dict | None:
    """The stored summary for a posting row, or None."""
    if not opp["key_facts"]:
        return None
    try:
        return json.loads(opp["key_facts"])
    except json.JSONDecodeError:
        return None


def top_unsummarized(limit: int, min_score: int) -> list:
    """Best-scoring current matches that don't have a summary yet."""
    profile = load_profile()
    if not profile:
        return []
    with get_conn() as conn:
        return conn.execute(
            """SELECT o.notice_id, o.title, m.fit_score FROM matches m
               JOIN opportunities o ON o.notice_id = m.opportunity_id
               WHERE m.company_id = ? AND m.fit_score >= ? AND o.ai_summary IS NULL
               ORDER BY m.fit_score DESC LIMIT ?""",
            (profile["id"], min_score, limit),
        ).fetchall()


def main() -> None:
    import argparse
    import sys

    from sam_pull import SamError

    ap = argparse.ArgumentParser(description="Write AI summaries for your best matches.")
    ap.add_argument("--top", type=int, default=5, help="how many matches to summarize (default 5)")
    ap.add_argument("--min-score", type=int, default=50, help="only matches scoring this or higher (default 50)")
    args = ap.parse_args()

    todo = top_unsummarized(args.top, args.min_score)
    if not todo:
        print("Nothing to summarize: no unsummarized matches at that score (or no company profile).")
        return
    print(f"Summarizing {len(todo)} posting(s). Postings without saved text take about a minute "
          "each, because SAM.gov is slow to send descriptions.")
    done = 0
    for row in todo:
        print(f"  [{row['fit_score']}] {row['title'][:70]} ...", end=" ", flush=True)
        try:
            result = summarize(row["notice_id"])
            done += 1
            print(result["verdict"])
        except SummaryError as e:
            print(f"skipped: {e}")
        except SamError as e:
            print(f"\nStopped: {e}")
            sys.exit(1)
    print(f"Done. {done} summary(ies) written.")


if __name__ == "__main__":
    main()
