"""Email the interest still due, once a week, to you and one other address.

Streamlit Cloud only runs while somebody has the app open, so it cannot send
anything on a schedule. `.github/workflows/weekly-interest.yml` runs this from
GitHub Actions instead:

    python -m ledger.weekly --send [--fortnightly]

It reads two environment variables, both GitHub secrets:

- `LEDGER_SECRETS_TOML`: the app's whole secrets file, pasted as it is. It needs
  `[gcp_service_account]`, `[sheet]` and a `[notify]` with `to` and `password`.
- `WEEKLY_EXTRA_TO`: the second address. Optional.

The figures are the Interest page's own (`interest.still_due`), so the email
and the screen cannot disagree. The log says only "sent" or why not: the repo
is public, and a name or an amount in a job log would be public too.

`python -m ledger.weekly` with no flag runs the self-check instead.
"""

from __future__ import annotations

import os
import sys
import tomllib
from datetime import date, datetime, timedelta, timezone

from ledger import interest, notify, store
from ledger.money import Currency, format_money


def body(charges: list, today: date) -> str:
    """What the email says: per currency, who owes how much, month by month."""
    lines = [f"Interest still due as of {today:%A %d %b %Y}.", ""]
    for currency in Currency:
        owing = interest.still_due(charges, currency)
        if not owing:
            lines += [f"{currency.label}: nothing due.", ""]
            continue
        total = sum(r["remaining_minor"] for r in owing)
        lines.append(f"{currency.label}: {format_money(total, currency)} in total")
        for row in owing:
            months = ", ".join(
                f"{c.month_label} {format_money(c.remaining_minor, currency)}"
                for c in row["charges"]
            )
            lines.append(f"- {row['person']}: "
                         f"{format_money(row['remaining_minor'], currency)} ({months})")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def send(environ=os.environ, today: date | None = None) -> str:
    """Send this week's email. Returns "" when sent, else why not."""
    try:
        secrets = tomllib.loads(environ.get("LEDGER_SECRETS_TOML", ""))
    except tomllib.TOMLDecodeError:
        return "LEDGER_SECRETS_TOML is not valid TOML."
    config = notify.settings(secrets)
    if config is None:
        return "LEDGER_SECRETS_TOML has no [notify] with both `to` and `password`."
    if not store.is_configured(secrets):
        return "LEDGER_SECRETS_TOML has no [gcp_service_account] and [sheet]."
    try:
        charges, problems = interest.load(secrets)
    except Exception as exc:  # noqa: BLE001 — say why, never a traceback with data
        return f"Could not read the interest tab: {type(exc).__name__}."
    if not charges and problems:
        # An unreadable tab must not arrive as "nothing due".
        return "Could not read the interest tab."

    extra = environ.get("WEEKLY_EXTRA_TO", "").strip()
    config = dict(config, to=", ".join(a for a in (config["to"], extra) if a))
    today = today or date.today()
    text = body(charges, today)
    if problems:
        text += f"\n{len(problems)} row(s) of the interest tab could not be read.\n"
    notify._send(f"[Personal Ledger] Interest still due, {today:%d %b %Y}", text, config)
    return notify.last_error()


#: A Monday the email went out. GitHub cron cannot say "every other week", so
#: it runs every Monday and `due_week` skips the weeks in between.
ANCHOR = date(2026, 12, 14)
IST = timezone(timedelta(hours=5, minutes=30))


def due_week(day: date) -> bool:
    """True in a week the scheduled email goes out: every second week from ANCHOR."""
    return ((day - ANCHOR).days // 7) % 2 == 0


#: The workflow the Weekly email page starts. A fork sets `[github] repo`.
REPO = "SaiSatyaJagannadh/FInancial_Ledger"
WORKFLOW = "weekly-interest.yml"


def github(secrets: dict | None) -> dict | None:
    """The app's `[github]` section, or None when there is no token.

    The token needs only "Actions: read and write" on this one repository. With
    it, the Weekly email page can start the job; without it the job still runs
    every other Monday.
    """
    section = (secrets or {}).get("github") or {}
    try:
        section = dict(section)
    except Exception:  # noqa: BLE001 — a malformed section is just "off"
        return None
    token = str(section.get("token") or "").strip()
    if not token:
        return None
    return {"token": token, "repo": str(section.get("repo") or REPO).strip()}


def _api(config: dict, method: str, path: str, **kwargs):
    import requests

    return requests.request(
        method,
        f"https://api.github.com/repos/{config['repo']}/actions/workflows/{WORKFLOW}{path}",
        headers={"Authorization": f"Bearer {config['token']}",
                 "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"},
        timeout=15, **kwargs,
    )


def trigger(config: dict) -> str:
    """Start the weekly job now. Returns "" when GitHub accepted it, else why not."""
    try:
        reply = _api(config, "POST", "/dispatches", json={"ref": "main"})
    except Exception as exc:  # noqa: BLE001 — a page shows the reason, never a traceback
        return f"Could not reach GitHub ({type(exc).__name__})."
    if reply.status_code == 204:
        return ""
    if reply.status_code in (401, 403, 404):
        return (f"GitHub refused ({reply.status_code}). Check the token can run "
                f"Actions on {config['repo']}.")
    return f"GitHub answered {reply.status_code}."


def recent_runs(config: dict, count: int = 5) -> list[dict]:
    """The last few runs, newest first, or [] when GitHub cannot be asked."""
    try:
        reply = _api(config, "GET", f"/runs?per_page={count}")
        reply.raise_for_status()
        runs = reply.json().get("workflow_runs", [])
    except Exception:  # noqa: BLE001
        return []
    return [_row(r) for r in runs]


def _row(r: dict) -> dict:
    try:
        started = datetime.fromisoformat((r.get("created_at") or "").replace("Z", "+00:00"))
        started = started.astimezone(IST)
        when = started.strftime("%Y-%m-%d %H:%M IST")
    except ValueError:
        started, when = None, ""
    scheduled = r.get("event") == "schedule"
    result = {"success": "Sent", "failure": "Not sent"}.get(
        r.get("conclusion") or "", (r.get("status") or "").replace("_", " "))
    if scheduled and result == "Sent" and started and not due_week(started.date()):
        result = "Skipped (off week)"
    return {"started": when, "how": "Every other Monday" if scheduled else "Sent by hand",
            "result": result}


def demo() -> None:
    aug, sep = date(2026, 8, 1), date(2026, 9, 1)
    charges = [
        interest.Charge(date=aug, person="Ravi", amount_minor=5_000_00),
        interest.Charge(date=sep, person="Ravi", amount_minor=5_000_00, paid_minor=3_000_00),
        interest.Charge(date=sep, person="Kavita", amount_minor=1_000_00,
                        kind=interest.Kind.given),
        interest.Charge(date=sep, person="Sam", amount_minor=50_00, currency=Currency.USD),
    ]
    text = body(charges, date(2026, 11, 23))
    assert "Indian Rupees: ₹7,000.00 in total" in text, text
    assert "- Ravi: ₹7,000.00 (Aug 2026 ₹5,000.00, Sep 2026 ₹2,000.00)" in text, text
    assert "Kavita" not in text, "paid in full is not due"
    assert "US Dollars: $50.00 in total" in text, text
    assert "nothing due" in body([], date(2026, 11, 23))

    # Nothing is sent, and nothing is read, without the secrets.
    assert "no [notify]" in send({"LEDGER_SECRETS_TOML": "[sheet]\nurl='x'"})
    assert "not valid TOML" in send({"LEDGER_SECRETS_TOML": "[notify"})
    assert github({}) is None and github({"github": {"token": " "}}) is None
    assert github({"github": {"token": "t"}}) == {"token": "t", "repo": REPO}
    assert due_week(ANCHOR) and not due_week(date(2026, 12, 21))
    assert due_week(date(2026, 12, 28)) and due_week(date(2026, 12, 29))  # a late run
    assert not due_week(date(2026, 12, 7))
    late = _row({"created_at": "2026-12-21T14:01:40Z", "event": "schedule",
                 "conclusion": "success"})
    assert late == {"started": "2026-12-21 19:31 IST", "how": "Every other Monday",
                    "result": "Skipped (off week)"}, late
    print("weekly: ok")


if __name__ == "__main__":
    if "--send" in sys.argv:
        if "--fortnightly" in sys.argv and not due_week(datetime.now(IST).date()):
            print("off week: not sent")
            raise SystemExit(0)
        why = send()
        print("sent" if not why else f"not sent: {why}")
        raise SystemExit(1 if why else 0)
    demo()
