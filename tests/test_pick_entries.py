"""The Ledger page's entry list: filtered by direction, month and document, then sorted."""

from datetime import date

from ledger.compute import ENTRY_SORTS, pick_entries
from ledger.models import Direction, Entry
from ledger.money import Currency


def e(day, amount, way=Direction.given, attachment="", row=None):
    return Entry(date=day, person="RAVI", ledger="RAVI", direction=way, amount_minor=amount,
                 currency=Currency.INR, note="", source="manual", attachment=attachment, row=row)


ROWS = [e(date(2026, 10, 3), 500, row=2), e(date(2026, 11, 1), 900, Direction.received, row=3),
        e(date(2026, 11, 9), 100, attachment="att:abc", row=4), e(date(2026, 11, 9), 700, row=5)]


def test_filters_narrow_and_combine():
    assert [x.row for x in pick_entries(ROWS, direction=Direction.received)] == [3]
    assert [x.row for x in pick_entries(ROWS, month="2026-10")] == [2]
    assert [x.row for x in pick_entries(ROWS, attached=True)] == [4]
    assert [x.row for x in pick_entries(ROWS, attached=False, month="2026-11",
                                        direction=Direction.given)] == [5]


def test_every_sort_is_offered_and_ties_keep_sheet_order():
    assert ENTRY_SORTS == ("Newest first", "Oldest first", "Largest amount", "Smallest amount")
    assert [x.row for x in pick_entries(ROWS)] == [5, 4, 3, 2]
    assert [x.row for x in pick_entries(ROWS, order="Oldest first")] == [2, 3, 4, 5]
    assert [x.row for x in pick_entries(ROWS, order="Largest amount")] == [3, 5, 2, 4]
    assert [x.row for x in pick_entries(ROWS, order="Smallest amount")] == [4, 2, 5, 3]
