"""Money given beyond a month's interest pays later months, or is refused."""

from datetime import date

import pytest

from ledger.interest import COLUMNS, Charge, spread_extra
from ledger.models import EntryError
from ledger.money import Currency

AUG, SEP, OCT, NOV = (date(2026, m, 1) for m in (8, 9, 10, 11))


def c(when, amount, person="Ravi", paid=0, row=None, currency=Currency.INR):
    return Charge(date=when, person=person, amount_minor=amount, paid_minor=paid,
                  row=row, currency=currency)


def test_the_extra_pays_later_months_oldest_first():
    aug = c(AUG, 5_000_00, row=2)
    charges = [aug, c(SEP, 5_000_00, paid=4_000_00, row=3), c(OCT, 5_000_00, row=4),
               c(NOV, 5_000_00, row=5)]
    moves = spread_extra(charges, aug, 3_000_00)
    assert [(b.month_label, a.paid_minor) for b, a in moves] == [
        ("Sep 2026", 5_000_00), ("Oct 2026", 2_000_00)]
    assert "₹2,000.00 from the Aug 2026 payment" in moves[1][1].comments


def test_no_later_due_is_an_error_and_nothing_moves():
    aug = c(AUG, 5_000_00, row=2)
    with pytest.raises(EntryError, match="No interest is due after Aug 2026"):
        spread_extra([aug, c(SEP, 5_000_00, person="Kavita", row=3),
                      c(SEP, 5_000_00, row=4, currency=Currency.USD)], aug, 1_00)
    with pytest.raises(EntryError, match="Only ₹1,000.00 is due"):
        spread_extra([aug, c(SEP, 1_000_00, row=3)], aug, 2_000_00)


def test_comments_survive_a_round_trip_and_sit_last():
    assert COLUMNS[-1] == "comments"
    row = dict(zip(COLUMNS, c(AUG, 5_000_00).to_row()[:-1] + ["paid by UPI"]))
    assert Charge.from_row(row).comments == "paid by UPI"
    old = dict(zip(COLUMNS[:-1], c(AUG, 5_000_00).to_row()[:-1]))
    assert Charge.from_row(old).comments == ""


def test_each_charge_falls_under_one_status_filter():
    from ledger.interest import STATUS_FILTERS, status_of
    assert STATUS_FILTERS == ("All", "Still due", "Partly due", "Cleared")
    assert status_of(c(AUG, 5_000_00)) == "Still due"
    assert status_of(c(AUG, 5_000_00, paid=1_00)) == "Partly due"
    assert status_of(c(AUG, 5_000_00, paid=5_000_00)) == "Cleared"
