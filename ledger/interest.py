"""Interest charged on money already lent.

Its own tab, and **never added into the lending ledger**. The two answer
different questions: the ledger says how much of your money is out there, and
this says what it earned while it was. Adding them would inflate "who owes me
what" with a figure that was never handed to anybody, and once merged the two
cannot be told apart again.

A charge is recorded per person per month. The rate suggests the figure — on
what that person still owes, using the same compounding as
`ledger/invest.py` — and then you can change it before saving, because the
rate is usually an understanding rather than a contract.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import date, timedelta

from ledger.models import EntryError, parse_date
from ledger.money import Currency, format_money, parse_currency, to_minor

#: The tab this lives in. Alongside the ledger's, never inside it.
WORKSHEET = "interest"

#: New columns go on the END, never in the middle. A tab that already exists
#: keeps its old header until it is widened, and every row in it is positional
#: — inserting a column mid-list would shift every value in every existing row
#: one place to the right and silently rewrite people's history.
COLUMNS = [
    "date", "person", "amount", "currency", "rate_percent", "note", "source",
    "kind", "attachment", "moved_to", "paid", "comments",
]

REQUIRED = ("date", "person", "amount")


class Kind(str, enum.Enum):
    """Whether this month's interest is still owed or has been handed over."""

    due = "due"        # they owe it
    given = "given"    # they have paid it

    @property
    def label(self) -> str:
        return {"due": "Still due", "given": "Given to me"}[self.value]


def parse_kind(value) -> Kind:
    """Read the word, whatever form it arrives in.

    Rows written before this column existed have nothing here, and the honest
    reading of an interest row with no status is that it is still owed.
    """
    text = str(value or "").strip().lower()
    if not text:
        return Kind.due
    if text in ("due", "owed", "pending", "unpaid", "outstanding"):
        return Kind.due
    if text in ("given", "paid", "received", "settled", "cleared", "got"):
        return Kind.given
    raise EntryError(f"kind must be 'due' or 'given', got {value!r}")

#: What a month's interest is charged on: the outstanding balance at the time.
DEFAULT_RATE = 2.0


@dataclass(frozen=True)
class Charge:
    """One month's interest against one person."""

    date: date
    person: str
    amount_minor: int
    currency: Currency = Currency.INR
    kind: Kind = Kind.due
    rate_percent: float = 0.0
    note: str = ""
    #: A photo or receipt, kept in the attachments tab like everything else.
    attachment: str = ""
    #: Who this interest was handed on to, when it was. Non-empty means a
    #: ledger entry exists for it, so it is no longer money owed to you as
    #: interest — it is a loan to them, and counting it twice would be wrong.
    moved_to: str = ""
    source: str = ""
    row: int | None = field(default=None, compare=False)
    #: How much of `amount_minor` has been handed over so far. A part-payment
    #: — ₹3,000 of ₹5,000 — leaves the rest still due, and `kind` is derived
    #: from this rather than trusted alongside it, so the two cannot disagree.
    #: None (a row written before the column existed) reads as the old meaning:
    #: all of it if the row said "given" or had been handed on, else nothing.
    paid_minor: int | None = None
    #: Free text about what was handed over: how, when, by whom.
    comments: str = ""

    def __post_init__(self) -> None:
        if not self.person.strip():
            raise EntryError("person is required")
        if self.amount_minor <= 0:
            raise EntryError("interest must be more than zero")
        paid = self.paid_minor
        if paid is None:
            paid = self.amount_minor if (self.kind is Kind.given or self.moved_to) else 0
        if paid < 0:
            raise EntryError("given so far cannot be negative")
        if paid > self.amount_minor:
            raise EntryError("given so far is more than the interest itself")
        object.__setattr__(self, "paid_minor", paid)
        object.__setattr__(
            self, "kind", Kind.given if paid >= self.amount_minor else Kind.due
        )

    @property
    def remaining_minor(self) -> int:
        """What is still owed on this month's interest."""
        return self.amount_minor - self.paid_minor

    @property
    def partly_paid(self) -> bool:
        return 0 < self.paid_minor < self.amount_minor

    @property
    def status(self) -> str:
        """What the row says on screen — a part-payment names what is left."""
        to = f" to {self.moved_to}" if self.moved_to else ""
        if self.partly_paid:
            return (f"Given {format_money(self.paid_minor, self.currency)}{to}, "
                    f"{format_money(self.remaining_minor, self.currency)} still due")
        if self.kind is Kind.given and to:
            return f"Given{to}"
        return self.kind.label

    @property
    def month(self) -> str:
        return f"{self.date:%Y-%m}"

    @property
    def month_label(self) -> str:
        return f"{self.date:%b %Y}"

    def money(self) -> str:
        return format_money(self.amount_minor, self.currency)

    @classmethod
    def from_row(cls, row: dict, row_number: int | None = None) -> Charge:
        missing = [c for c in REQUIRED if not str(row.get(c, "")).strip()]
        if missing:
            raise EntryError(f"missing: {', '.join(missing)}")
        try:
            amount = to_minor(row["amount"])
        except ValueError as exc:
            raise EntryError(str(exc)) from exc
        raw_paid = row.get("paid")  # a numeric 0 is a saved 0, not a missing cell
        paid_text = "" if raw_paid in ("", None) else str(raw_paid).strip()
        try:
            paid = to_minor(paid_text) if paid_text else None
        except ValueError as exc:
            raise EntryError(f"paid: {exc}") from exc
        try:
            rate = float(str(row.get("rate_percent") or 0) or 0)
        except ValueError:
            rate = 0.0
        return cls(
            date=parse_date(row["date"]),
            person=str(row["person"]).strip(),
            amount_minor=amount,
            currency=parse_currency(row.get("currency")),
            kind=parse_kind(row.get("kind")),
            rate_percent=rate,
            note=str(row.get("note") or "").strip(),
            attachment=str(row.get("attachment") or "").strip(),
            moved_to=str(row.get("moved_to") or "").strip(),
            source=str(row.get("source") or "").strip().lower(),
            row=row_number,
            paid_minor=paid,
            comments=str(row.get("comments") or "").strip(),
        )

    def to_row(self) -> list[str]:
        # divmod, not / 100 — a float must not reach the sheet.
        whole, frac = divmod(self.amount_minor, 100)
        paid_whole, paid_frac = divmod(self.paid_minor, 100)
        return [
            self.date.isoformat(),
            self.person,
            f"{whole}.{frac:02d}",
            self.currency.value,
            f"{self.rate_percent:g}",
            self.note,
            self.source,
            self.kind.value,
            self.attachment,
            self.moved_to,
            f"{paid_whole}.{paid_frac:02d}",
            self.comments,
        ]


def month_start(when: date) -> date:
    return when.replace(day=1)


def suggest(entries: list, person: str, *, rate_percent: float,
            currency: Currency = Currency.INR, on: date | None = None) -> int:
    """A month's interest on what `person` still owes, in minor units.

    The balance is what the ledger says is outstanding for them in this
    currency; the charge is one month of `rate_percent`. Computed here rather
    than typed from memory, but only ever *offered* — the page lets it be
    overridden before it is saved.
    """
    from ledger.compute import by_person

    mine = [
        e for e in entries
        if e.currency is currency and e.person == person
        and e.date <= (on or date.today())
    ]
    if not mine:
        return 0
    summary = next((s for s in by_person(mine, currency) if s.person == person), None)
    if summary is None or summary.net_minor <= 0:
        return 0
    # Round half-up on the paise, so a suggestion never quietly loses one.
    return int(summary.net_minor * rate_percent / 100 + 0.5)


def already_charged(charges: list[Charge], person: str, when: date,
                    currency: Currency = Currency.INR) -> Charge | None:
    """This person's charge for that month, if one is already recorded.

    Interest is monthly, so a second row for the same month is nearly always a
    double click rather than an intention.
    """
    wanted = f"{when:%Y-%m}"
    return next(
        (c for c in charges
         if c.person == person and c.month == wanted and c.currency is currency),
        None,
    )


def months_back(count: int = 18, *, today: date | None = None) -> list[date]:
    """The last `count` month-starts, newest first — what the month picker offers."""
    cursor = month_start(today or date.today())
    out = [cursor]
    for _ in range(count - 1):
        cursor = month_start(cursor - timedelta(days=1))
        out.append(cursor)
    return out


def for_month(charges: list[Charge], when: date,
              currency: Currency = Currency.INR) -> dict[str, Charge]:
    """person -> their charge for that month, for the people who have one."""
    wanted = f"{when:%Y-%m}"
    return {
        c.person: c for c in charges
        if c.month == wanted and c.currency is currency
    }


def clone_month(charges: list[Charge], source: date, target: date,
                currency: Currency = Currency.INR, *,
                kind: Kind = Kind.due) -> tuple[list[Charge], list[str]]:
    """The charges that would carry one month's interest into another.

    Interest is usually the same arrangement month after month — the same
    people, the same figures, the same reasons — so the alternative is retyping
    every name every month, which is both dull and the sort of thing a person
    eventually does wrong.

    Returns `(to_write, already_there)`. Writing is the caller's decision, the
    same shape as `settle.balancing_entries`, so the page can show what is
    about to happen before anything is saved.

    Three fields are deliberately **not** carried across:

    - `moved_to`, because a copy has not been handed to anybody. Carrying it
      would take the new charge out of the interest total *and* claim a ledger
      entry that does not exist — the money would be counted nowhere.
    - `attachment`, because August's receipt does not evidence September.
    - `kind`, which starts as "still due": a month that has only just begun has
      not been paid yet, whatever last month ended up as. `parse_kind` reads a
      blank status the same way, for the same reason.

    Anybody who already has a charge in the target month is skipped and named,
    never overwritten. `set_for_month` is an upsert, so cloning on top of a
    figure somebody had already corrected would silently undo that correction.
    """
    if month_start(source) == month_start(target):
        return [], []

    taken = set(for_month(charges, target, currency))
    to_write, already_there = [], []
    for charge in sorted(for_month(charges, source, currency).values(),
                         key=lambda c: c.person):
        if charge.person in taken:
            already_there.append(charge.person)
            continue
        to_write.append(Charge(
            date=month_start(target),
            person=charge.person,
            amount_minor=charge.amount_minor,
            currency=charge.currency,
            kind=kind,
            rate_percent=charge.rate_percent,
            note=charge.note,
            source=charge.source or "manual",
        ))
    return to_write, already_there


def set_for_month(person: str, when: date, amount_minor: int, *,
                  currency: Currency = Currency.INR, rate_percent: float = 0.0,
                  note: str = "", source: str = "manual",
                  kind: Kind = Kind.due, attachment: str = "",
                  moved_to: str = "", paid_minor: int | None = None,
                  secrets: dict | None = None) -> str:
    """Set one person's interest for one month. Returns what it did.

    One figure per person per month, so this is an upsert rather than an
    append: typing over August's number has to *change* August, not add a
    second August row that silently doubles the month.

    An amount of zero removes the charge instead of storing a zero — a row
    saying "no interest" and no row at all mean the same thing, and only one of
    them can drift out of step with the other.
    """
    from ledger import store

    secrets = store._secrets() if secrets is None else secrets
    charges, problems = load(secrets)
    if any(p.startswith("Could not reach") for p in problems):
        raise RuntimeError("Could not read the interest tab, so nothing was saved. Try again.")
    existing = for_month(charges, when, currency).get(person)
    if existing is not None:  # the form does not carry these; a replace must not blank them
        moved_to = moved_to or existing.moved_to
        attachment = attachment or existing.attachment
        rate_percent = rate_percent or existing.rate_percent

    if amount_minor <= 0:
        if existing is None:
            return "unchanged"
        remove(existing, secrets)
        return "removed"

    wanted = Charge(
        date=month_start(when), person=person, amount_minor=amount_minor,
        currency=currency, kind=kind, rate_percent=rate_percent, note=note,
        attachment=attachment, moved_to=moved_to, source=source,
        paid_minor=paid_minor,
    )
    if existing is None:
        add(wanted, secrets)
        return "added"
    if (existing.amount_minor == amount_minor and existing.note == wanted.note
            and existing.paid_minor == wanted.paid_minor
            and existing.attachment == attachment
            and existing.moved_to == moved_to):
        return "unchanged"
    replace_row(existing, wanted, secrets)
    return "updated"


def ledger_entry(charge: Charge, person: str, *, ledger: str,
                 note: str = "") -> "object":
    """The ledger row for interest that somebody else actually took.

    **The one and only way anything on the Interest page reaches the lending
    ledger, and it happens because a person picked it, never by default.**
    Interest normally stays out of the ledger entirely: the ledger says how
    much of your money is out there, and interest says what it earned. But
    when the interest money is handed on to somebody rather than kept, it has
    stopped being interest and become a loan to them, and the ledger is where
    loans live.

    Returns the Entry. Writing it is the caller's decision.
    """
    from ledger.models import BY_HAND, Direction, Entry

    if not person.strip():
        raise EntryError("who took it?")
    return Entry(
        date=charge.date,
        person=person.strip(),
        ledger=ledger.strip() or "Interest",
        direction=Direction.given,
        # What was actually handed on — part of the month when only part was
        # paid. Nothing marked given yet means the whole charge went across.
        amount_minor=charge.paid_minor or charge.amount_minor,
        currency=charge.currency,
        note=trail_note(charge, person, note),
        source=BY_HAND,
    )


def trail_note(charge: Charge, person: str, note: str = "") -> str:
    """Why this row is in the ledger, in words that survive being read cold.

    The provenance is written first and **always**, with whatever reason was
    typed added after it. It used to be the other way round — a typed purpose
    replaced the trail entirely — and the rows that produced said only "given
    to vihar but used to pay proxy service": no mention of Narayana, of
    interest, or of which month. Six months on that is a mystery, and the
    interest tab is the only place holding the other half of the story.
    """
    trail = (
        f"{charge.person} interest for {charge.month_label}, "
        f"taken by {person.strip()}"
    )
    reason = str(note or "").strip()
    return f"{trail} — {reason}" if reason else trail


def find_ledger_entry(entries: list, charge: Charge, person: str,
                      ledger: str | None):
    """The ledger row already standing for this charge, if there is one.

    Without this, saving the same interest twice appended a second identical
    ledger entry while the interest row itself was merely updated — one charge,
    two loans, and the person shown owing fifteen thousand more than they do.
    It happened on the real sheet.

    Matched on the trail this bridge writes into the note, because that is the
    only mark that says "this row came from that charge". Matching on shape
    alone — person, ledger, currency, date, direction — matched *any* loan
    handed over on the first of that month, and the next save overwrote it with
    the interest figure. A real entry disappeared that way: the row still read
    "given", but for the interest amount, and the money actually lent was gone.

    `ledger=None` means "on any ledger": the row is found by its trail, and a
    different ledger is then a correction to it rather than a reason to miss it.

    The reason typed after the trail is ignored: a person is free to reword it
    between saves, and `trail_note` always writes the trail first.
    """
    from ledger.models import Direction

    trail = trail_note(charge, person)
    return next(
        (
            e for e in entries
            if e.note.startswith(trail)
            and e.person == person.strip()
            and (ledger is None or e.ledger == (ledger.strip() or "Interest"))
            and e.currency is charge.currency
            and e.direction is Direction.given
        ),
        None,
    )


def sync_ledger_entry(entries: list, charge: Charge, person: str, ledger: str,
                      note: str = "", was_moved_to: str = "") -> str:
    """Write, or correct, the single ledger row for interest handed on.

    Both places that cross from interest to the ledger come through here, so
    the "is one already standing?" question is asked once and answered the same
    way. Returns what it did.

    The standing row is found by its trail on any ledger, and under the
    previous taker (`was_moved_to`) when the taker has changed; a differing
    person, ledger or amount corrects it rather than adding a second loan.
    If `was_moved_to` says a row should exist and none is found, this refuses
    instead of appending: a missing row is a question for the owner, and a
    second loan is the answer that cannot be undone quietly.
    """
    from ledger import store

    fresh = ledger_entry(charge, person, ledger=ledger, note=note)
    standing = find_ledger_entry(entries, charge, person, None)
    if standing is None and was_moved_to and was_moved_to.strip() != person.strip():
        standing = find_ledger_entry(entries, charge, was_moved_to, None)
    if standing is None:
        if was_moved_to:
            raise RuntimeError(
                f"This charge was handed on to {was_moved_to}, but its ledger "
                "row was not found, so nothing was written. Check the ledger "
                "before saving again."
            )
        store.append(fresh)
        return "added"
    if (standing.amount_minor, standing.person, standing.ledger) != \
            (fresh.amount_minor, fresh.person, fresh.ledger):
        store.update(standing, fresh)
        return "updated"
    return "unchanged"


def recorded_total(charges: list[Charge], currency: Currency) -> int:
    """Interest still counted as interest — what has moved to the ledger is not.

    Once a charge has been handed on to somebody it is a loan to them and the
    ledger is counting it. Leaving it in this total as well would count the
    same money twice.
    """
    return sum(
        c.amount_minor - (c.paid_minor if c.moved_to else 0)
        for c in charges if c.currency is currency
    )


def moved_total(charges: list[Charge], currency: Currency) -> int:
    """How much interest has been handed on and now lives in the ledger."""
    return sum(
        c.paid_minor for c in charges
        if c.currency is currency and c.moved_to
    )


def split_by_kind(charges: list[Charge], currency: Currency) -> dict[Kind, int]:
    """How much is still due and how much has been handed over.

    A part-payment is split across both: ₹3,000 given and ₹2,000 still due,
    not ₹5,000 in either. What was handed on to somebody else is counted in
    the ledger, not here — but what is still owed on that month still is.
    """
    out = {kind: 0 for kind in Kind}
    for charge in charges:
        if charge.currency is not currency:
            continue
        out[Kind.due] += charge.remaining_minor
        if not charge.moved_to:
            out[Kind.given] += charge.paid_minor
    return out


def totals(charges: list[Charge], currency: Currency) -> int:
    """All interest in one currency. Currencies are never added together."""
    return sum(c.amount_minor for c in charges if c.currency is currency)


def by_person(charges: list[Charge], currency: Currency) -> list[dict]:
    """Interest per person, most first."""
    totals_by: dict[str, int] = {}
    left: dict[str, int] = {}
    paid: dict[str, int] = {}
    months: dict[str, int] = {}
    last: dict[str, date] = {}
    for charge in charges:
        if charge.currency is not currency:
            continue
        totals_by[charge.person] = totals_by.get(charge.person, 0) + charge.amount_minor
        left[charge.person] = left.get(charge.person, 0) + charge.remaining_minor
        paid[charge.person] = paid.get(charge.person, 0) + charge.paid_minor
        months[charge.person] = months.get(charge.person, 0) + 1
        if charge.person not in last or charge.date > last[charge.person]:
            last[charge.person] = charge.date
    rows = [
        {"person": person, "total_minor": total, "months": months[person],
         "remaining_minor": left[person], "given_minor": paid[person],
         "last": last[person], "currency": currency}
        for person, total in totals_by.items()
    ]
    rows.sort(key=lambda r: -r["total_minor"])
    return rows


def still_due(charges: list[Charge], currency: Currency) -> list[dict]:
    """Who still has interest to hand over, most first — the reminder list.

    One row per person, with the charges behind it oldest first, so a reminder
    can name each month rather than one lump.
    """
    owing: dict[str, list[Charge]] = {}
    for charge in sorted(charges, key=lambda c: c.date):
        if charge.currency is currency and charge.remaining_minor > 0:
            owing.setdefault(charge.person, []).append(charge)
    rows = [
        {"person": person, "charges": owed,
         "remaining_minor": sum(c.remaining_minor for c in owed)}
        for person, owed in owing.items()
    ]
    rows.sort(key=lambda r: (-r["remaining_minor"], r["person"]))
    return rows


#: The Interest list's status filter, in the order it is offered.
STATUS_FILTERS = ("All", "Still due", "Partly due", "Cleared")


def status_of(charge: Charge) -> str:
    """Which status filter a charge falls under: nothing given, some, or all."""
    if charge.remaining_minor == 0:
        return "Cleared"
    return "Partly due" if charge.partly_paid else "Still due"


def spread_extra(charges: list[Charge], charge: Charge, extra_minor: int) -> list[tuple[Charge, Charge]]:
    """Put money given beyond one month's interest onto later months still due.

    Same person and currency, oldest month first, as (before, after) pairs to
    write. Refuses rather than inventing a credit: when the later months owe
    less than the extra, nothing is spread and the error says how much is left.
    """
    from dataclasses import replace

    who = charge.person.casefold()
    later = sorted(
        (c for c in charges
         if c.person.casefold() == who and c.currency is charge.currency
         and c.date > charge.date and c.remaining_minor > 0 and c.row != charge.row),
        key=lambda c: c.date,
    )
    room = sum(c.remaining_minor for c in later)
    if extra_minor > room:
        extra = format_money(extra_minor, charge.currency)
        if not room:
            raise EntryError(f"No interest is due after {charge.month_label} for the "
                             f"extra {extra}.")
        raise EntryError(f"Only {format_money(room, charge.currency)} is due after "
                         f"{charge.month_label}, less than the extra {extra}.")
    moves, left = [], extra_minor
    for c in later:
        if not left:
            break
        take = min(left, c.remaining_minor)
        trail = f"{format_money(take, c.currency)} from the {charge.month_label} payment"
        moves.append((c, replace(c, paid_minor=c.paid_minor + take, source="manual",
                                 comments="; ".join(x for x in (c.comments, trail) if x))))
        left -= take
    return moves


def reminder(row: dict) -> str:
    """A message to send, in words — the person reads it, not the app."""
    lines = []
    for c in row["charges"]:
        line = f"- {c.month_label}: {format_money(c.remaining_minor, c.currency)}"
        if c.partly_paid:
            line += (f" (given so far {format_money(c.paid_minor, c.currency)}"
                     f" of {c.money()})")
        lines.append(line)
    total = format_money(row["remaining_minor"], row["charges"][0].currency)
    return (
        f"Hi {row['person']}, a gentle reminder: {total} of interest is still "
        "due:\n" + "\n".join(lines) + "\nPlease send it when you can. Thank you!"
    )


def by_month(charges: list[Charge], currency: Currency) -> list[dict]:
    """Interest per month, oldest first — the shape a chart wants."""
    buckets: dict[str, int] = {}
    for charge in charges:
        if charge.currency is currency:
            buckets[charge.month] = buckets.get(charge.month, 0) + charge.amount_minor
    return [{"month": m, "total_minor": t} for m, t in sorted(buckets.items())]


def years(charges: list[Charge]) -> list[int]:
    return sorted({c.date.year for c in charges}, reverse=True)


# ---------------------------------------------------------------- persistence
# Its own tab, the same read-then-confirm guards as the ledger: rows shift, and
# a stale row number would rewrite somebody else's charge.

def load(secrets: dict | None = None) -> tuple[list[Charge], list[str]]:
    from ledger import store

    secrets = store._secrets() if secrets is None else secrets
    if not store.is_configured(secrets):
        return [], []
    try:
        sheet = store._open_worksheet(secrets, WORKSHEET)
        # Named explicitly: a tab widened by a previous write has trailing
        # blank headings, and gspread counts two blanks as duplicate headers
        # and refuses to read the tab at all.
        records = sheet.get_all_records(expected_headers=COLUMNS)
    except Exception:  # noqa: BLE001 — fall back before giving up on the tab
        try:
            records = _records_by_position(sheet)
        except Exception as exc:  # noqa: BLE001 — an unreachable tab is not a crash
            return [], [f"Could not reach the interest tab. {store._why(exc)}"]

    rows: list[Charge] = []
    problems: list[str] = []
    for offset, raw in enumerate(records):
        number = offset + 2
        cleaned = {str(k).strip().lower(): v for k, v in raw.items()}
        if not any(str(v).strip() for v in cleaned.values()):
            continue
        try:
            rows.append(Charge.from_row(cleaned, row_number=number))
        except EntryError as exc:
            problems.append(f"row {number}: {exc}")
    rows.sort(key=lambda c: (c.date, c.person))
    return rows, problems


def _records_by_position(sheet) -> list[dict]:
    """Read the tab by column position when its header cannot be trusted.

    The header is only a label; the values are positional. If the headings are
    stale or duplicated, reading by position still gets the data out, which
    beats showing somebody an empty interest page.
    """
    values = sheet.get_all_values()
    return [
        dict(zip(COLUMNS, list(row) + [""] * (len(COLUMNS) - len(row))))
        for row in values[1:]
    ]


def _sheet(secrets: dict):
    """The interest tab, with its header brought up to date if need be.

    A tab created before a column existed keeps the header it was made with,
    and `get_all_records` then reads the new values under blank headings — or
    refuses outright, because a row of two blank headings counts as duplicates.
    Widening the header here is what makes adding a column safe. It is only
    ever an append, so no existing cell moves.
    """
    from ledger import store

    if not store.is_configured(secrets):
        raise RuntimeError("Demo mode: there is no sheet to write to.")
    sheet = store._open_worksheet(secrets, WORKSHEET)
    # `ensure_header` writes the header on a blank tab and hands back what it
    # found on an existing one — or None when it already knew and looked at
    # nothing, which is every call after the first in this process. The
    # widening below is a migration for a tab written by an older version, so
    # it only has anything to do when there was a header there to read.
    first = store.ensure_header(sheet, COLUMNS)
    if first:
        named = [str(v).strip() for v in first if str(v).strip()]
        if named != COLUMNS:
            last = store._column_letter(len(COLUMNS))
            store.write_cells(sheet, [COLUMNS], f"A1:{last}1")
    return sheet


def add(charge: Charge, secrets: dict | None = None) -> None:
    from ledger import store

    secrets = store._secrets() if secrets is None else secrets
    store.append_rows(_sheet(secrets), [charge.to_row()])
    _announce("Interest charge", "added", after=charge, secrets=secrets)


def _announce(kind: str, action: str, *, before=None, after=None,
              secrets: dict | None = None) -> None:
    """Same best-effort notice the ledger sends, with this tab's columns.

    Note that `set_for_month` on the hand-it-on path writes twice — once for the
    figure, once to record who took it — so two notices arrive for that one
    action. Both are true: they are two writes to the sheet, and the second
    reads "moved_to: — → Vihar", which is the fact worth knowing.
    """
    try:
        from ledger import notify

        notify.changed(kind, action, before=before, after=after,
                       columns=COLUMNS, secrets=secrets)
    except Exception:  # noqa: BLE001 — never let a notice undo a save
        pass


def _matches(cells: list[str], charge: Charge) -> bool:
    """Amount compared as a number: Sheets hands back "42" for "42.00"."""
    if len(cells) < 3:
        return False
    try:
        return (
            parse_date(cells[0]) == charge.date
            and str(cells[1]).strip() == charge.person
            and to_minor(cells[2]) == charge.amount_minor
        )
    except (EntryError, ValueError):
        return False


def remove(charge: Charge, secrets: dict | None = None) -> None:
    from ledger import store

    secrets = store._secrets() if secrets is None else secrets
    if charge.row is None:
        raise RuntimeError("This charge has no sheet row, so it cannot be deleted.")
    sheet = _sheet(secrets)
    if not _matches(sheet.row_values(charge.row), charge):
        raise RuntimeError(
            f"Row {charge.row} no longer matches: the sheet changed since it "
            "was loaded. Reload and try again."
        )
    from ledger import archive

    archive.record(archive.INTEREST, charge, secrets)   # before, for the same reason
    store.delete_row(sheet, charge.row)
    _announce("Interest charge", "deleted", before=charge, secrets=secrets)


def replace_row(original: Charge, edited: Charge, secrets: dict | None = None) -> None:
    from ledger import store

    secrets = store._secrets() if secrets is None else secrets
    if original.row is None:
        raise RuntimeError("This charge has no sheet row, so it cannot be edited.")
    sheet = _sheet(secrets)
    if not _matches(sheet.row_values(original.row), original):
        raise RuntimeError(
            f"Row {original.row} no longer matches: the sheet changed since it "
            "was loaded. Reload and try again."
        )
    row = edited.to_row()
    last = store._column_letter(len(row))
    store.write_cells(sheet, [row], f"A{original.row}:{last}{original.row}",
                      "USER_ENTERED")
    _announce("Interest charge", "edited", before=original, after=edited, secrets=secrets)


def demo() -> None:
    """Self-check: the suggestion maths, and the round trip through a row."""
    from ledger.models import Direction, Entry

    entries = [
        Entry(date=date(2026, 1, 1), person="Chaitu", ledger="Loan",
              direction=Direction.given, amount_minor=50_000_00,
              currency=Currency.INR, note=""),
        Entry(date=date(2026, 2, 1), person="Chaitu", ledger="Loan",
              direction=Direction.received, amount_minor=10_000_00,
              currency=Currency.INR, note=""),
    ]

    # 2% of the ₹40,000 still outstanding, not of the ₹50,000 first handed over.
    assert suggest(entries, "Chaitu", rate_percent=2.0, on=date(2026, 3, 1)) == 800_00
    assert suggest(entries, "Nobody", rate_percent=2.0) == 0

    # A settled person is charged nothing rather than a negative.
    settled = entries + [
        Entry(date=date(2026, 3, 1), person="Chaitu", ledger="Loan",
              direction=Direction.received, amount_minor=40_000_00,
              currency=Currency.INR, note=""),
    ]
    assert suggest(settled, "Chaitu", rate_percent=2.0, on=date(2026, 4, 1)) == 0

    # A row survives the trip to the sheet and back unchanged.
    charge = Charge(date=date(2026, 3, 31), person="Chaitu", amount_minor=800_00,
                    rate_percent=2.0, note="March")
    rebuilt = Charge.from_row(dict(zip(COLUMNS, charge.to_row())))
    assert rebuilt.amount_minor == charge.amount_minor
    assert rebuilt.person == charge.person and rebuilt.date == charge.date
    assert rebuilt.rate_percent == 2.0

    # The amount never goes through a float on the way out.
    assert Charge(date=date(2026, 3, 1), person="X",
                  amount_minor=1_234_56).to_row()[2] == "1234.56"

    # One charge per person per month.
    charges = [charge]
    assert already_charged(charges, "Chaitu", date(2026, 3, 5)) is charge
    assert already_charged(charges, "Chaitu", date(2026, 4, 5)) is None
    assert already_charged(charges, "Sirisha", date(2026, 3, 5)) is None

    # Currencies are counted apart, never together.
    mixed = charges + [Charge(date=date(2026, 3, 31), person="Sam",
                              amount_minor=50_00, currency=Currency.USD)]
    assert totals(mixed, Currency.INR) == 800_00
    assert totals(mixed, Currency.USD) == 50_00

    try:
        Charge(date=date(2026, 1, 1), person="X", amount_minor=0)
    except EntryError:
        pass
    else:  # pragma: no cover
        raise AssertionError("a zero charge must be refused")

    # ------------------------------------------------ carrying a month forward
    aug, sep = date(2026, 8, 1), date(2026, 9, 1)
    book = [
        Charge(date=aug, person="Chaitu", amount_minor=15_000_00, note="monthly",
               kind=Kind.given, moved_to="Vihar", attachment="sheet:abc"),
        Charge(date=aug, person="Sirisha", amount_minor=5_000_00, rate_percent=2.0),
        Charge(date=aug, person="Vihar", amount_minor=7_000_00),
        Charge(date=sep, person="Vihar", amount_minor=9_999_00),   # already set
    ]
    todo, already = clone_month(book, aug, sep, Currency.INR)

    assert [c.person for c in todo] == ["Chaitu", "Sirisha"], [c.person for c in todo]
    assert already == ["Vihar"], "somebody with September already must be left alone"
    assert all(c.date == sep for c in todo)
    assert [c.amount_minor for c in todo] == [15_000_00, 5_000_00], "figures carry"
    assert todo[0].note == "monthly", "the reason carries"
    assert todo[1].rate_percent == 2.0, "the rate carries"

    # The three that must not carry, each for its own reason.
    assert all(c.moved_to == "" for c in todo), "a copy has been handed to nobody"
    assert all(c.attachment == "" for c in todo), "August's receipt is not September's"
    assert all(c.kind is Kind.due for c in todo), "a month just begun is not paid"

    # Cloning a month onto itself is a no-op, not a duplicate of everything.
    assert clone_month(book, aug, aug, Currency.INR) == ([], [])

    # Currencies never mix, here as everywhere.
    dollars = [Charge(date=aug, person="Sam", amount_minor=4_000, currency=Currency.USD)]
    assert clone_month(dollars, aug, sep, Currency.INR) == ([], [])
    assert len(clone_month(dollars, aug, sep, Currency.USD)[0]) == 1

    # Cloning twice adds nothing the second time — everyone is already there.
    assert clone_month(book + todo, aug, sep, Currency.INR)[0] == []

    # ------------------------------------------------ part-payments
    vinay = Charge(date=aug, person="Vinay", amount_minor=5_000_00, paid_minor=3_000_00)
    assert vinay.kind is Kind.due and vinay.remaining_minor == 2_000_00
    assert "₹2,000" in vinay.status.replace(".00", ""), vinay.status
    assert split_by_kind([vinay], Currency.INR) == {Kind.due: 2_000_00, Kind.given: 3_000_00}
    back = Charge.from_row(dict(zip(COLUMNS, vinay.to_row())))
    assert back.paid_minor == 3_000_00 and back.remaining_minor == 2_000_00
    assert Charge(date=aug, person="V", amount_minor=100, paid_minor=100).kind is Kind.given

    # Half handed on to Vihar: that half is a loan in the ledger, the rest is
    # still interest Chaitu owes — nothing counted twice, nothing dropped.
    half = Charge(date=aug, person="Chaitu", amount_minor=2_000_00,
                  paid_minor=1_000_00, moved_to="Vihar")
    assert ledger_entry(half, "Vihar", ledger="VIHAR").amount_minor == 1_000_00
    assert moved_total([half], Currency.INR) == 1_000_00
    assert recorded_total([half], Currency.INR) == 1_000_00
    assert split_by_kind([half], Currency.INR) == {Kind.due: 1_000_00, Kind.given: 0}

    # A row handed on before `paid` existed — even one left saying "due",
    # which the edit dialog used to allow — reads as given in full, matching
    # the ledger entry that was written for all of it.
    old = dict(zip(COLUMNS, half.to_row()))
    old.update(kind="due", paid="")
    legacy = Charge.from_row(old)
    assert legacy.kind is Kind.given and legacy.paid_minor == 2_000_00

    try:
        Charge(date=aug, person="X", amount_minor=100, paid_minor=200)
    except EntryError:
        pass
    else:  # pragma: no cover
        raise AssertionError("paying more than the charge must be refused")

    # The reminder list: only what is left, most first, every month named.
    owe = still_due([vinay, half, Charge(date=sep, person="Vinay",
                                         amount_minor=5_000_00)], Currency.INR)
    assert [(r["person"], r["remaining_minor"]) for r in owe] == [
        ("Vinay", 7_000_00), ("Chaitu", 1_000_00)]
    text = reminder(owe[0])
    assert "₹7,000.00" in text and "Aug 2026" in text and "Sep 2026" in text
    assert "given so far ₹3,000.00 of ₹5,000.00" in text, text
    assert still_due([Charge(date=aug, person="X", amount_minor=100,
                             kind=Kind.given)], Currency.INR) == []

    print("ledger.interest: all checks passed")


if __name__ == "__main__":
    demo()
