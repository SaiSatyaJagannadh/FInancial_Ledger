"""Find an entry and change it, or remove it.

Separate from Add entry on purpose. Adding is a quick, repetitive act — type,
save, type the next. Correcting is a slower one that starts with finding the
right row. Putting a long list under the form made the common case scroll past
something it never needed.
"""

from __future__ import annotations

import streamlit as st

from ledger.models import Direction

from ledger import people as grouping
from ledger.money import Currency, compact, format_money
from ledger.ui import demo_banner, entry_table, load_ledger, md_plain, styles

ANYONE = "Everyone"
ANY_YEAR = "All years"
ANY_LEDGER = "All ledgers"

styles()

result = load_ledger()
demo_banner(result)

st.title("Edit entries")
st.caption("Find the row, then change or remove it. Deleting asks twice, because the sheet row goes for good.")

if not result.entries:
    st.info("Nothing recorded yet. Add an entry first.")
    st.stop()

# Grouping sits above the entry list on purpose: it is a setting you come
# here to change, and it was unreachable below two hundred rows.
with st.expander("Group people together", expanded=False, icon=":material/group:"):
    # A grouping is a fact about a person, not about a row, so it is set here
    # once rather than on each of their entries. Everything that rolls up follows.
    st.caption(
        "When several people borrow under one arrangement, like Chaitu and Sirisha "
        "under Vihar, put them under that person here. Their entries stay their "
        "own; only the totals roll up."
    )

    everyone = sorted({e.person for e in result.entries})
    members, member_problems = grouping.load()
    for problem in member_problems:
        st.warning(problem)
    parents = grouping.mapping(members)

    NOBODY = "On their own"

    who_col, under_col, set_col = st.columns([2, 2, 1], vertical_alignment="bottom")
    target = who_col.selectbox("Person", everyone, key="group_person")
    options = [NOBODY, *[p for p in everyone if p != target]]
    current = parents.get(target, "")
    under = under_col.selectbox(
        "Comes under", options,
        index=options.index(current) if current in options else 0,
        key="group_parent",
    )
    with set_col:
        if st.button("Save group", width="stretch"):
            try:
                grouping.set_parent(target, "" if under == NOBODY else under)
            except Exception as exc:  # noqa: BLE001 — say what went wrong
                st.error(str(exc))
            else:
                st.success(
                    f"{target} is now on their own." if under == NOBODY
                    else f"{target} now comes under {under}."
                )
                st.rerun()

    grouped = {
        head: names
        for head, names in grouping.groups(everyone, parents).items()
        if len(names) > 1
    }
    if grouped:
        for head, names in grouped.items():
            others = [n for n in names if n != head]
            st.markdown(f"- **{md_plain(head)}**, with {md_plain(', '.join(others))}")
    else:
        st.caption("Nobody is grouped yet.")

currency = Currency(
    st.radio(
        "Currency",
        [c.value for c in Currency],
        format_func=lambda v: f"{Currency(v).symbol}  {Currency(v).label}",
        horizontal=True,
    )
)

mine = [e for e in result.entries if e.currency is currency]
if not mine:
    st.info(f"No {currency.label} entries yet.")
    st.stop()

people = sorted({e.person for e in mine})
years = sorted({e.date.year for e in mine}, reverse=True)

person_col, ledger_col, year_col, way_col, search_col = st.columns([1.2, 1.2, 1, 1.2, 2])
with person_col:
    who = st.selectbox("Person", [ANYONE, *people])
with ledger_col:
    for_person = [e for e in mine if who in (ANYONE, e.person)]
    books = sorted({e.ledger for e in for_person})
    which = st.selectbox("Ledger", [ANY_LEDGER, *books])
with year_col:
    year = st.selectbox("Year", [ANY_YEAR, *years])
with way_col:
    way = st.selectbox("Direction", ["Both ways", "I gave them", "They gave me back"])

with search_col:
    search = st.text_input(
        "Search", placeholder="A note, a person, a ledger, an amount",
        help="Matches the note, the person, the ledger and the amount as typed.",
    )

shown = mine
if who != ANYONE:
    shown = [e for e in shown if e.person == who]
if which != ANY_LEDGER:
    shown = [e for e in shown if e.ledger == which]
if year != ANY_YEAR:
    shown = [e for e in shown if e.date.year == int(year)]
if way != "Both ways":
    wanted = Direction.given if way == "I gave them" else Direction.received
    shown = [e for e in shown if e.direction is wanted]
if search.strip():
    needle = search.strip().lower()
    shown = [
        e for e in shown
        if needle in e.note.lower()
        or needle in e.person.lower()
        or needle in e.ledger.lower()
        or needle in f"{e.amount_minor / 100:.2f}"
    ]

if not shown:
    st.info("Nothing matches those filters. Widen them and the entries come back.")
    st.stop()

total = sum(e.signed_minor for e in shown)
with st.container(key="khata-figures"):
    net_col, count_col, oldest_col = st.columns([1.8, 1, 1])
short = compact(abs(total), currency)
net_col.metric(
    "Net of these",
    f"{currency.symbol}{short}" if short else format_money(abs(total), currency),
    delta="owed to you" if total >= 0 else "you owe",
    delta_color="off",
    delta_arrow="off",
)
count_col.metric("Showing", f"{len(shown)} of {len(mine)}")
oldest_col.metric("Oldest", f"{min(e.date for e in shown):%b %Y}")

entry_table(
    sorted(shown, key=lambda e: (e.date, e.row or 0), reverse=True),
    scope="edit",
)
