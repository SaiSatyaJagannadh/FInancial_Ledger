"""Every change to the ledger, interest, spending and debt clearances, with undo.

`notify.changed` is the one place every write already announces itself, so it
calls `log` before deciding whether to email. Each change becomes a row in the
`history` tab: when (India time), what kind, what happened, who, a one-line
summary, and the record before and after as JSON. `views/history.py` lists them
by day and month.

**Undo is a new write, never a rewind.** It finds the record as the change left
it, by its cells, and puts it back the way it was through the same functions a
person uses: an addition is deleted (and so archived), an edit is edited back,
and a deletion is restored from the archive, so the Deleted page cannot restore
it a second time. When the record has changed since, undo refuses rather than
guessing. The undo is itself logged, so it can be undone in turn.

The log is written on a background thread, like the change emails: a save must
not wait for it, and a failure to log must never fail a save.
"""

from __future__ import annotations

import json
import threading
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

TAB = "history"
COLUMNS = ["when", "kind", "action", "by", "summary", "before", "after", "undone"]
KINDS = ("Ledger entry", "Interest charge", "Spending", "Debt clearance")
INDIA = ZoneInfo("Asia/Kolkata")

#: Off in the test suite (tests/conftest.py), where a background write to a
#: fake sheet would race the test's own counts.
ENABLED = True


def _kinds() -> dict:
    from ledger import clearance, interest, spend, store
    from ledger.models import COLUMNS as ENTRY_COLUMNS
    from ledger.models import Entry

    return {
        "Ledger entry": dict(cls=Entry, columns=ENTRY_COLUMNS,
                             load=lambda s: store.load(s).entries, add=store.append,
                             remove=store.delete, replace=store.update),
        "Interest charge": dict(cls=interest.Charge, columns=interest.COLUMNS,
                                load=lambda s: interest.load(s)[0], add=interest.add,
                                remove=interest.remove, replace=interest.replace_row),
        "Spending": dict(cls=spend.Transaction, columns=spend.COLUMNS,
                         load=lambda s: spend.load(s)[0], add=spend.add,
                         remove=spend.remove, replace=spend.replace_row),
        "Debt clearance": dict(cls=clearance.Clearance, columns=clearance.COLUMNS,
                               load=lambda s: clearance.load(s)[0], add=clearance.add,
                               remove=clearance.remove, replace=clearance.replace_row),
    }


def summary(action: str, before, after, columns: list[str]) -> str:
    """One line a person can read: who, how much, when, and what changed."""
    from ledger import notify
    from ledger.money import format_money

    record = after if after is not None else before
    who = (getattr(record, "person", "") or getattr(record, "under", "")
           or getattr(record, "category", ""))
    parts = [who]
    if hasattr(record, "amount_minor"):
        parts.append(format_money(record.amount_minor, record.currency))
    if getattr(record, "date", None):
        parts.append(f"{record.date:%d %b %Y}")
    text = ", ".join(p for p in parts if p)
    if action == "edited" and before is not None and after is not None:
        changes = notify.describe(before, after, columns)
        if changes:
            text += ". Changed " + "; ".join(changes)
    return text


def log(kind: str, action: str, before=None, after=None,
        secrets: dict | None = None) -> None:
    """Record one change. Never raises, never makes the save wait."""
    if not ENABLED or kind not in KINDS:
        return
    try:
        from ledger import accounts, store

        secrets = store._secrets() if secrets is None else secrets
        if not store.is_configured(secrets):
            return
        row = [
            datetime.now(INDIA).isoformat(timespec="seconds"), kind, action,
            accounts.attribution(),     # read here: the thread has no session
            summary(action, before, after, _kinds()[kind]["columns"]),
            json.dumps(before.to_row()) if before is not None else "",
            json.dumps(after.to_row()) if after is not None else "",
            "",
        ]
    except Exception:  # noqa: BLE001 — logging must never fail a save
        return
    threading.Thread(target=_write, args=(secrets, row), daemon=True).start()


def _sheet(secrets: dict):
    from ledger import store

    sheet = store._open_worksheet(secrets, TAB)
    store.ensure_header(sheet, COLUMNS)
    return sheet


def _write(secrets: dict, row: list) -> None:
    try:
        from ledger import store

        # RAW: the JSON must reach the sheet as text, not be read as a number.
        store.append_rows(_sheet(secrets), [row], "RAW")
    except Exception:  # noqa: BLE001
        pass


def load(secrets: dict | None = None) -> list[dict]:
    """Every logged change, newest first, each with its sheet `row`."""
    from ledger import store

    secrets = store._secrets() if secrets is None else secrets
    if not store.is_configured(secrets):
        return []
    items = []
    for number, raw in enumerate(store.records(_sheet(secrets), COLUMNS), start=2):
        item = {c: str(raw.get(c, "") or "") for c in COLUMNS}
        if item["when"] and item["kind"] in KINDS:
            items.append(dict(item, row=number))
    items.sort(key=lambda i: i["when"], reverse=True)
    return items


def undo(item: dict, secrets: dict | None = None) -> str:
    """Reverse one logged change. Returns what was done; raises with why not."""
    from ledger import archive, store

    secrets = store._secrets() if secrets is None else secrets
    if item.get("undone"):
        raise RuntimeError("This change was already undone.")
    info = _kinds()[item["kind"]]
    action = item["action"]

    def parse(cells: str):
        return info["cls"].from_row(dict(zip(info["columns"], json.loads(cells))))

    def as_saved():
        target = json.loads(item["after"])
        found = next((r for r in info["load"](secrets) if r.to_row() == target), None)
        if found is None:
            raise RuntimeError("That record is not in the sheet as this change left it, "
                               "so it was changed again since. Undo the later change "
                               "first, or fix it by hand.")
        return found

    if action in ("added", "restored"):
        info["remove"](as_saved(), secrets)
        done = "Removed it again. It is on the Deleted page if you need it back."
    elif action == "edited":
        now = as_saved()
        info["replace"](now, replace(parse(item["before"]), row=now.row), secrets)
        done = "Put it back the way it was before the edit."
    elif action == "deleted":
        archived = {"Ledger entry": archive.ENTRY, "Interest charge": archive.INTEREST,
                    "Debt clearance": archive.CLEARANCE}.get(item["kind"])
        if archived is None:            # spending is not archived, so nothing doubles
            info["add"](parse(item["before"]), secrets)
        else:
            data = [str(c) for c in json.loads(item["before"])]
            match = next((d for d in archive.load(secrets)[0]
                          if d.kind == archived and d.data == data), None)
            if match is None:
                raise RuntimeError("It is no longer on the Deleted page, so it was "
                                   "restored already.")
            archive.restore(match, secrets)
        done = "Restored it."
    else:
        raise RuntimeError(f"A change that was {action} cannot be undone from here.")

    store.write_cells(_sheet(secrets),
                      [[datetime.now(INDIA).isoformat(timespec="seconds")]],
                      f"H{item['row']}:H{item['row']}", "RAW")
    return done


def demo() -> None:
    from datetime import date

    from ledger.models import COLUMNS as ENTRY_COLUMNS
    from ledger.models import Direction, Entry
    from ledger.money import Currency

    gave = Entry(date=date(2026, 11, 2), person="RAVI", ledger="RAVI",
                 direction=Direction.given, amount_minor=5_000_00,
                 currency=Currency.INR, note="", source="manual")
    assert summary("added", None, gave, ENTRY_COLUMNS) == "RAVI, ₹5,000.00, 02 Nov 2026"
    more = replace(gave, amount_minor=6_000_00)
    line = summary("edited", gave, more, ENTRY_COLUMNS)
    assert line.startswith("RAVI, ₹6,000.00") and "Changed amount" in line, line
    try:
        undo({"undone": "2026-11-28T10:00:00", "kind": "Ledger entry"}, {})
    except RuntimeError as exc:
        assert "already undone" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("undoing twice must be refused")
    print("history: ok")


if __name__ == "__main__":
    demo()
