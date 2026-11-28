"""The History page: every change is logged, and undo puts it back or refuses."""

import json
from dataclasses import replace
from datetime import date

import pytest

from ledger import archive, history, store
from ledger.models import COLUMNS, Direction, Entry
from ledger.money import Currency

GAVE = Entry(date=date(2026, 11, 2), person="RAVI", ledger="RAVI", direction=Direction.given,
             amount_minor=5_000_00, currency=Currency.INR, note="", source="manual")


@pytest.fixture
def sheet(monkeypatch):
    """One ledger kind, held in memory, and the history tab's writes captured."""
    rows, calls = [], []
    kinds = {"Ledger entry": dict(
        cls=Entry, columns=COLUMNS, load=lambda s: list(rows),
        add=lambda r, s: calls.append(("add", r)),
        remove=lambda r, s: calls.append(("remove", r)),
        replace=lambda a, b, s: calls.append(("replace", a, b)))}
    monkeypatch.setattr(history, "_kinds", lambda: kinds)
    monkeypatch.setattr(history, "_sheet", lambda s: None)
    monkeypatch.setattr(store, "write_cells", lambda *a, **k: calls.append(("mark", a[2])))
    return rows, calls


def item(action, before=None, after=None):
    return {"kind": "Ledger entry", "action": action, "row": 7, "undone": "",
            "before": json.dumps(before.to_row()) if before else "",
            "after": json.dumps(after.to_row()) if after else ""}


def test_a_change_is_logged_when_on(monkeypatch):
    written = []
    monkeypatch.setattr(history, "ENABLED", True)
    monkeypatch.setattr(store, "is_configured", lambda s: True)
    monkeypatch.setattr(history, "_write", lambda s, row: written.append(row))

    class Now:
        def __init__(self, target, args, daemon):
            self.go = lambda: target(*args)

        def start(self):
            self.go()

    monkeypatch.setattr(history.threading, "Thread", Now)
    history.log("Ledger entry", "added", after=GAVE, secrets={"x": 1})
    history.log("Account", "added", after=GAVE, secrets={"x": 1})   # not a money tab
    assert len(written) == 1 and written[0][1:3] == ["Ledger entry", "added"]
    assert json.loads(written[0][6]) == GAVE.to_row()


def test_undoing_an_addition_removes_that_row(sheet):
    rows, calls = sheet
    rows.append(replace(GAVE, row=12))
    history.undo(item("added", after=GAVE), {})
    assert calls[0][0] == "remove" and calls[0][1].row == 12
    assert calls[-1] == ("mark", "H7:H7")


def test_undoing_an_edit_writes_the_before_back_to_the_same_row(sheet):
    rows, calls = sheet
    more = replace(GAVE, amount_minor=6_000_00)
    rows.append(replace(more, row=12))
    history.undo(item("edited", before=GAVE, after=more), {})
    _, now, back = calls[0]
    assert now.amount_minor == 6_000_00 and back.amount_minor == 5_000_00 and back.row == 12


def test_a_record_changed_since_is_refused_and_nothing_written(sheet):
    rows, calls = sheet
    rows.append(replace(GAVE, amount_minor=7_000_00, row=12))
    with pytest.raises(RuntimeError, match="changed again since"):
        history.undo(item("added", after=GAVE), {})
    assert calls == []


def test_undoing_a_deletion_restores_from_the_archive_once(sheet, monkeypatch):
    rows, calls = sheet
    held = archive.Deletion(deleted_at=None, kind=archive.ENTRY, by="", summary="",
                            source_row=3, data=[str(c) for c in GAVE.to_row()], row=4)
    restored = []
    monkeypatch.setattr(archive, "load", lambda s: ([held], []))
    monkeypatch.setattr(archive, "restore", lambda d, s: restored.append(d))
    history.undo(item("deleted", before=GAVE), {})
    assert restored == [held]
    monkeypatch.setattr(archive, "load", lambda s: ([], []))
    with pytest.raises(RuntimeError, match="restored already"):
        history.undo(item("deleted", before=GAVE), {})


def test_the_self_check_passes():
    history.demo()
