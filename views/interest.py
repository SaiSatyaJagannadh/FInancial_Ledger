"""Record the interest somebody owes — or has handed over — this month.

One form: who, which month, how much, whether it is still due or already
given, and what it is for. The same shape as Add entry, because that page
already solved every part of this.

**Interest stays out of the lending ledger by default.** The ledger says how
much of your money is out there; this says what it earned while it was. The
single exception is deliberate and opt-in: when the interest money is handed
on to somebody else rather than kept, it has stopped being interest and become
a loan to them, and the ledger is where loans live. That only ever happens
because the radio was set to it — never on its own.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import quote

import streamlit as st

from ledger import attach, interest, people as grouping
from ledger.compute import by_person
from ledger.money import Currency, compact, format_money, to_minor
from ledger.ui import (
    fk,
    open_edit,
    attachment_button, attachment_field, attachment_is_stored, clear_cache,
    demo_banner, head_row, load_ledger, ruled_table, safe_href, esc, esc_line,
    md_plain, styles,
)

styles()

result = load_ledger()
demo_banner(result)

st.title("Interest")
st.caption(
    "What each person owes in interest, or has already handed over. "
    "**Kept out of the ledger unless you say otherwise.**"
)

charges, charge_problems = interest.load()
members, member_problems = grouping.load()
parents = grouping.mapping(members)
for problem in charge_problems + member_problems:
    st.warning(problem)

if not result.entries:
    st.info("Nothing lent yet, so there is nothing to charge interest on.")
    st.stop()

ROUND = st.session_state.setdefault("interest_round", 0)


def field(name: str) -> str:
    return f"{name}_{ROUND}"


if st.session_state.pop("interest_saved", None):
    st.success(st.session_state.pop("interest_saved_text", "Interest recorded."))

currency = Currency(
    st.radio(
        "Currency",
        [c.value for c in Currency],
        format_func=lambda v: f"{Currency(v).symbol}  {Currency(v).label}",
        horizontal=True, key=field("currency"),
    )
)

mine = [e for e in result.entries if e.currency is currency]
if not mine:
    st.info(f"No {currency.label} entries yet.")
    st.stop()

everyone = sorted({e.person for e in mine})
owed = {s.person: s.net_minor for s in by_person(mine, currency)}
TO_LEDGER = "Someone else took it, add to the ledger"
PARTLY = "partly"
STATUS_LABELS = {
    interest.Kind.due.value: "Still due", PARTLY: "Partly given",
    interest.Kind.given.value: "Given to me", TO_LEDGER: TO_LEDGER,
}


def ledger_options(person: str) -> list[str]:
    return sorted({e.ledger for e in mine if e.person == person}) or ["Interest"]


# ---------------------------------------------------------------- the figures
# What is owed comes first; the page used to open on an empty form, with every
# figure below it and the charges themselves a long scroll further down.
here = [c for c in charges if c.currency is currency]
if here:
    split = interest.split_by_kind(here, currency)
    net = interest.recorded_total(here, currency)
    moved = interest.moved_total(here, currency)

    with st.container(key="khata-figures"):
        one, two, three, four = st.columns([1.6, 1.2, 1.2, 1.2])
    short = compact(net, currency)
    one.metric(
        "Interest recorded",
        f"{currency.symbol}{short}" if short else format_money(net, currency),
        help="What is still interest. Anything handed on to somebody else is "
             "counted in the ledger instead, not twice.",
    )
    two.metric("Still due", format_money(split[interest.Kind.due], currency))
    three.metric("Given to me", format_money(split[interest.Kind.given], currency))
    four.metric(
        "Moved to ledger", format_money(moved, currency),
        delta="counted there, not here", delta_color="off", delta_arrow="off",
    )
    st.caption(
        f"Exactly: {format_money(net, currency)} of interest"
        + (f", plus {format_money(moved, currency)} now sitting in the ledger"
           if moved else "")
        + "."
    )

# ------------------------------------------------------------------ the form
# Open only while there is nothing else to look at. The same shape as Add entry:
# the fields, and beside them what Save will write.
with st.expander("Add interest", expanded=not here, icon=":material/add:"):
    form, side = st.columns([3, 2], gap="large")

    with form:
        who_col, month_col = st.columns(2)
        with who_col:
            person = st.selectbox("Person *", everyone, key=field("person"))
        with month_col:
            month = st.selectbox(
                "Month *", interest.months_back(24),
                format_func=lambda d: f"{d:%B %Y}", key=field("month"),
            )

        status = st.radio(
            "What happened *",
            [interest.Kind.due.value, PARTLY, interest.Kind.given.value, TO_LEDGER],
            format_func=STATUS_LABELS.get,
            horizontal=True, key=field("kind"),
            help=(
                "Still due: they owe it. Partly given: some of it has been paid and "
                "the rest is still owed. Given to me: they have paid it all. The last "
                "also writes a ledger entry, for when the money went to somebody else."
            ),
        )
        to_ledger = status == TO_LEDGER
        partly = status == PARTLY
        kind = interest.Kind.due if partly else (
            interest.Kind.given if to_ledger else interest.Kind(status)
        )

        taker, taker_ledger = "", ""
        if to_ledger:
            take_col, book_col = st.columns(2)
            taker = take_col.selectbox(
                "Who took it *", everyone, key=field("taker"),
                help="A ledger entry is written against them for this amount.",
            )
            taker_ledger = book_col.selectbox(
                "Onto which ledger *", ledger_options(taker), key=field("taker_ledger")
            )

        amount_col, purpose_col = st.columns([1, 2])
        with amount_col:
            amount_text = st.text_input(
                f"Amount ({currency.symbol}) *", placeholder="35000", key=field("amount")
            )
        with purpose_col:
            purpose = st.text_input(
                "Purpose", placeholder="what this interest is for", key=field("purpose")
            )
        paid_text = ""
        if partly:
            paid_text = st.text_input(
                f"Given so far ({currency.symbol}) *", placeholder="3000",
                key=field("paid"),
                help="What they have handed over. The rest is shown as still due.",
            )

        photo = st.file_uploader(
            "Photo or receipt (optional)",
            type=["pdf", "png", "jpg", "jpeg", "webp"], key=field("photo"),
            help=f"Kept inside the spreadsheet, up to {attach.MAX_BYTES // 1024} KB.",
        )

    with side, st.container(key="khata-slip"):
        balance = owed.get(person, 0)
        if balance > 0:
            short = compact(balance, currency)
            st.caption(
                f"**{person}** still owes {format_money(balance, currency)}"
                + (f" ({short})" if short else "")
                + " on the ledger, shown for reference."
            )
        elif balance < 0:
            st.caption(f"You owe **{md_plain(person)}** {format_money(abs(balance), currency)}.")
        else:
            st.caption(f"**{md_plain(person)}** is settled on the ledger.")

        try:
            minor = to_minor(amount_text) if amount_text.strip() else 0
        except ValueError as exc:
            minor = 0
            st.error(str(exc))
        try:
            paid_minor = to_minor(paid_text) if paid_text.strip() else 0
        except ValueError as exc:
            paid_minor = 0
            st.error(str(exc))
        bad_paid = partly and minor > 0 and not 0 < paid_minor < minor
        if bad_paid and paid_text.strip():
            st.error("Given so far must be more than nothing and less than the amount. "
                     "Otherwise it is still due, or given in full.")

        already = interest.for_month(charges, month, currency).get(person)
        if already:
            st.warning(
                f"**{person}** already has {already.money()} recorded for "
                f"{already.month_label}. Saving will replace it."
            )

        absent = []
        if not amount_text.strip():
            absent.append("Amount")
        if partly and not paid_text.strip():
            absent.append("Given so far")
        if to_ledger and not taker:
            absent.append("Who took it")
        if absent:
            st.warning("Still needed: **" + "**, **".join(absent) + "**")
        elif minor > 0:
            line = (
                f"**{format_money(minor, currency)}** interest from **{person}** "
                f"for *{month:%B %Y}*: "
                + (f"{format_money(paid_minor, currency)} given, "
                   f"**{format_money(minor - paid_minor, currency)} still due**"
                   if partly and not bad_paid else kind.label.lower())
            )
            if to_ledger:
                line += (
                    f".  \nA ledger entry will also be written: **{taker}** given "
                    f"{format_money(minor, currency)} on *{taker_ledger}*."
                )
            st.info(line)

        if st.button("Save interest", type="primary", width="stretch",
                     disabled=minor <= 0 or bad_paid or (to_ledger and not taker)):
            try:
                link = ""
                if photo is not None:
                    with st.spinner(f"Storing {photo.name}…"):
                        link = attach.put(
                            photo.name, photo.getvalue(),
                            photo.type or "application/octet-stream",
                        )
                what = interest.set_for_month(
                    person, month, minor, currency=currency, note=purpose.strip(),
                    kind=kind, attachment=link, source="manual",
                    paid_minor=paid_minor if partly else None,
                )
                wrote = ""
                if to_ledger:
                    # The only path from this page to the ledger, and it is here
                    # because the radio was set to it. Saving the same charge twice
                    # must neither append a second loan nor overwrite an unrelated
                    # one. sync_ledger_entry is where both are decided.
                    saved = interest.for_month(interest.load()[0], month, currency)[person]
                    did = interest.sync_ledger_entry(
                        result.entries, saved, taker, taker_ledger, note=purpose,
                        was_moved_to=already.moved_to if already else "",
                    )
                    wrote = {
                        "added": f" A ledger entry was written for {taker}.",
                        "updated": f" {taker}'s ledger entry was updated to match.",
                        "unchanged": f" {taker} already has this in the ledger, left alone.",
                    }[did]
                    interest.set_for_month(
                        person, month, minor, currency=currency, note=purpose.strip(),
                        kind=kind, attachment=link, moved_to=taker, source="manual",
                    )
                    clear_cache()
            except RuntimeError as exc:
                st.warning(str(exc))
            except Exception as exc:  # noqa: BLE001 — surface what the sheet said
                st.error(f"Could not save: {type(exc).__name__}: {exc}")
            else:
                st.session_state["interest_round"] = ROUND + 1
                st.session_state["interest_saved"] = True
                st.session_state["interest_saved_text"] = (
                    f"{'Replaced' if what == 'updated' else 'Recorded'} "
                    f"{format_money(minor, currency)} for {person}, {month:%B %Y}."
                    + (f" {format_money(minor - paid_minor, currency)} still due."
                       if partly else "")
                    + wrote
                )
                st.rerun()

# ------------------------------------------------------------ carry a month on
# Interest is the same arrangement most months — the same people, the same
# figures — so the honest alternative to this is retyping every name every
# month, which is dull and eventually gets a digit wrong.
_months = interest.months_back(24)
_have = sorted({c.month for c in charges if c.currency is currency}, reverse=True)

if _have:
    with st.expander("Copy a whole month forward", expanded=False, icon=":material/content_copy:"):
        st.caption(
            "Takes everybody who had interest in one month and writes the same "
            "figures into another. Anyone who already has a charge in the target "
            "month is left exactly as they are."
        )

        from_col, to_col = st.columns(2)
        _labels = {f"{d:%Y-%m}": f"{d:%B %Y}" for d in _months}
        source = from_col.selectbox(
            "Copy from", _have, format_func=lambda m: _labels.get(m, m),
            key=field("clone_from"),
        )
        _targets = [d for d in _months if f"{d:%Y-%m}" != source]
        target = to_col.selectbox(
            "Copy into", _targets, format_func=lambda d: f"{d:%B %Y}",
            key=field("clone_to"),
        )

        _source_date = next(
            (d for d in _months if f"{d:%Y-%m}" == source),
            interest.month_start(date.today()),
        )
        todo, already = interest.clone_month(
            charges, _source_date, target, currency
        )

        if not todo and not already:
            st.info(f"Nothing recorded for {_labels.get(source, source)}.")
        elif not todo:
            st.success(
                f"Everyone from {_labels.get(source, source)} already has a "
                f"{target:%B %Y} charge. Nothing to copy."
            )
        else:
            st.markdown(f"**Who to copy into {target:%B %Y}:**")
            # Select-all is the default because copying the whole month is the
            # common case. Its value is folded into each checkbox's key, so
            # flipping it makes the row checkboxes new widgets and they take the
            # new default — the same reason add_entry carries a round number in
            # its keys, and for the same Streamlit reason: an existing widget
            # keeps whatever the browser is showing.
            all_on = st.checkbox(
                f"Select all {len(todo)}", value=True, key=field("clone_all")
            )
            picked = [
                c for c in todo
                if st.checkbox(
                    f"{c.person}: {format_money(c.amount_minor, currency)}"
                    + (f", {c.note}" if c.note else ""),
                    value=all_on,
                    key=f"{field('clone_pick')}_{int(all_on)}_{c.person}",
                )
            ]
            total = sum(c.amount_minor for c in picked)
            if already:
                st.caption(
                    "Left alone, because they already have a charge that month: "
                    + ", ".join(already) + "."
                )
            st.caption(
                "Copies start as **still due** and carry no receipt, and none is "
                "marked as handed to anybody. Those are facts about the month "
                "they came from, not about this one."
            )

            if not picked:
                st.warning("Nothing ticked. Choose at least one person to copy.")
            else:
                st.info(
                    f"**{len(picked)}** of {len(todo)}, "
                    f"**{format_money(total, currency)}** into *{target:%B %Y}*"
                )

            if st.button(f"Create {len(picked)} charge"
                         f"{'s' if len(picked) != 1 else ''} for {target:%B %Y}",
                         type="primary", key=field("clone_go"),
                         disabled=not picked):
                made, failed = 0, []
                for c in picked:
                    try:
                        interest.set_for_month(
                            c.person, target, c.amount_minor, currency=currency,
                            rate_percent=c.rate_percent, note=c.note,
                            kind=c.kind, source="manual",
                        )
                    except Exception as exc:  # noqa: BLE001 — one bad row is not all of them
                        failed.append(f"{c.person}: {exc}")
                    else:
                        made += 1
                for problem in failed:
                    st.error(problem)
                if made:
                    st.session_state["interest_round"] = ROUND + 1
                    st.session_state["interest_saved"] = True
                    st.session_state["interest_saved_text"] = (
                        f"Copied {made} charge{'s' if made != 1 else ''} into "
                        f"{target:%B %Y}."
                    )
                    st.rerun()

# ------------------------------------------------------------------ the list
if not here:
    st.caption("Nothing recorded yet in this currency.")
    st.stop()

ANYONE = "Everyone"
ANY_MONTH = "All months"
filter_who, filter_month, filter_status = st.columns(3)
with filter_who:
    # Grouped people are offered by their group, as everywhere else.
    charged = sorted({c.person for c in here})
    families = grouping.groups(charged, parents)
    heads = sorted(families)

    def _label(head: str) -> str:
        others = [n for n in families[head] if n != head]
        return f"{head}  (+{len(others)})" if others else head

    picked = st.selectbox("Person", [ANYONE, *heads], format_func=
                          lambda v: v if v == ANYONE else _label(v))
with filter_month:
    seen = sorted({c.month for c in here}, reverse=True)
    labels = {c.month: c.month_label for c in here}
    chosen_month = st.selectbox(
        "Month", [ANY_MONTH, *seen],
        format_func=lambda v: v if v == ANY_MONTH else labels[v],
    )

shown = here
if picked != ANYONE:
    shown = [c for c in shown if c.person in families[picked]]
if chosen_month != ANY_MONTH:
    shown = [c for c in shown if c.month == chosen_month]
with filter_status:
    counts = {s: sum(interest.status_of(c) == s for c in shown) for s in interest.STATUS_FILTERS}
    counts["All"] = len(shown)
    chosen_status = st.selectbox("Status", interest.STATUS_FILTERS,
                                 format_func=lambda s: f"{s} ({counts[s]})")
if chosen_status != "All":
    shown = [c for c in shown if interest.status_of(c) == chosen_status]
shown = sorted(shown, key=lambda c: (c.date, c.person), reverse=True)

if not shown:
    st.info("Nothing matches those filters.")
    st.stop()

st.subheader(f"{len(shown)} charge{'s' if len(shown) != 1 else ''}")
_given = sum(c.paid_minor for c in shown)
_due = sum(c.remaining_minor for c in shown)
st.markdown(
    f"Showing {format_money(sum(c.amount_minor for c in shown), currency)} "
    f"of interest, {format_money(_given, currency)} given, "
    f"**{format_money(_due, currency)} balance due**"
)


@st.dialog("Edit interest", width="medium")
def _edit(charge) -> None:
    """Change any field of a recorded charge, then write it back to its row."""
    from dataclasses import replace

    st.caption(f"{md_plain(charge.person)}, {charge.month_label}")

    amount = st.text_input(
        f"Amount ({charge.currency.symbol})",
        value=f"{charge.amount_minor / 100:.2f}",
        key=fk("i_amount"),
    )
    choices = [interest.Kind.due.value, PARTLY, interest.Kind.given.value]
    now = PARTLY if charge.partly_paid else charge.kind.value
    happened = st.radio(
        "What happened", choices, index=choices.index(now),
        format_func=STATUS_LABELS.get, horizontal=True, key=fk("i_happened"),
    )
    paid_now_text = ""
    clear_mark = False
    if happened == PARTLY:
        paid_now_text = st.text_input(
            f"Given so far ({charge.currency.symbol})",
            value=f"{charge.paid_minor / 100:.2f}" if charge.partly_paid else "",
            help="What has been handed over. The rest stays as still due. More "
                 "than this month's interest goes onto later months still due.",
            key=fk("i_paid"),
        )
    note = st.text_input("Purpose", value=charge.note, key=fk("i_note"))
    comments = st.text_input(
        "Comments", value=charge.comments, key=fk("i_comments"),
        help="Anything about what was given: how, when, by whom.",
    )
    link, upload = attachment_field(charge, key=fk("i"))

    # Already handed on? Then this comes up ticked and pointed at the same
    # person, because the row in the ledger is matched by a trail carrying
    # their name: re-saving against whoever happens to sort first would build a
    # different trail, miss the standing row, and append a second loan under
    # somebody who never took the money.
    #
    # Only offered once something has been given: money still owed cannot
    # have been taken by anybody. Offering it on "Still due" is how a charge
    # ended up handed on to Vihar in the ledger while its own row still read
    # "Still due" — the ledger moved and the interest row never did.
    moved_already = charge.moved_to in everyone
    also = happened != interest.Kind.due.value and st.checkbox(
        "Someone else took what was given, add it to the main ledger",
        value=moved_already,
        help="Writes a ledger entry for what was given, or corrects the one "
             "already there. Nothing is written unless this is ticked.",
        key=fk("i_also"),
    )
    if moved_already and not also:
        # This page never removes a ledger row, so the mark stays with it —
        # clearing it would count the same money here and there at once.
        if interest.find_ledger_entry(result.entries, charge, charge.moved_to, None) is None:
            st.warning(f"{md_plain(charge.moved_to)}'s ledger entry for this is gone.")
            clear_mark = st.checkbox("Count it as interest again (clear the hand-on mark)", key=fk("i_clear"))
        else:
            st.warning(f"{md_plain(charge.moved_to)} already has this in the ledger. That entry "
                       "stays. Remove it on the ledger if it was a mistake.")
    taker_now, book_now = "", ""
    if also:
        take, book = st.columns(2)
        taker_now = take.selectbox(
            "Who took it", everyone,
            index=everyone.index(charge.moved_to) if moved_already else 0,
            key=fk("i_taker"),
        )
        books = ledger_options(taker_now)
        held = interest.find_ledger_entry(result.entries, charge, taker_now, None)
        book_now = book.selectbox(
            "Onto which ledger", books,
            index=books.index(held.ledger) if held and held.ledger in books else 0,
            key=fk("i_book"),
        )

    edited, problems, spread = None, [], []
    try:
        minor_now = to_minor(amount)
        paid_now = {
            interest.Kind.due.value: 0,
            interest.Kind.given.value: minor_now,
        }.get(happened)
        if paid_now is None:
            paid_now = to_minor(paid_now_text) if paid_now_text.strip() else 0
        if minor_now <= 0:
            problems.append("Interest must be more than zero.")
        elif happened == PARTLY and paid_now <= 0:
            problems.append("Given so far must be more than nothing.")
        else:
            extra = max(0, paid_now - minor_now)
            spread = interest.spread_extra(charges, charge, extra) if extra else []
            edited = replace(
                charge, amount_minor=minor_now, paid_minor=min(paid_now, minor_now),
                note=note.strip(), comments=comments.strip(),
                attachment=link.strip(), source="manual",
            )
            if spread:
                st.caption(f"The extra **{format_money(extra, charge.currency)}** goes "
                           "onto " + ", ".join(
                               f"{b.month_label} ({format_money(a.paid_minor - b.paid_minor, b.currency)})"
                               for b, a in spread) + ".")
            if edited.partly_paid:
                st.caption(f"**{format_money(edited.remaining_minor, charge.currency)}"
                           "** still due after this.")
    except Exception as exc:  # noqa: BLE001
        problems.append(str(exc))
    for problem in problems:
        st.error(problem)

    save, cancel = st.columns(2)
    if save.button("Save changes", type="primary", width="stretch",
                   disabled=edited is None or (also and not taker_now)):
        stored = f"istored_{charge.row}"
        try:
            if upload is not None:
                # Stored first: a row pointing at a file that never arrived is
                # worse than failing before anything is written. Kept in session
                # so a failure further down and a second click do not write a
                # second ~70-cell copy and orphan the first.
                if not st.session_state.get(stored):
                    with st.spinner(f"Storing {upload.name}…"):
                        st.session_state[stored] = attach.put(
                            upload.name, upload.getvalue(),
                            upload.type or "application/octet-stream",
                        )
                edited = replace(edited, attachment=st.session_state[stored])
            if also:
                # `moved_to` is what keeps this out of the interest total now
                # that the ledger is counting it. Without it the same money is
                # in both figures — which is the whole reason the column exists.
                edited = replace(edited, moved_to=taker_now)
            elif clear_mark:
                edited = replace(edited, moved_to="")
            interest.replace_row(charge, edited)
            for before, after in spread:
                # Each re-reads its own row first, like every edit.
                interest.replace_row(before, after)
            did = ""
            if also:
                # Same guard as the add form: ticking this twice must not put
                # a second loan in the ledger, nor land on a stranger's row.
                did = interest.sync_ledger_entry(
                    result.entries, edited, taker_now, book_now, note=note,
                    was_moved_to=charge.moved_to,
                )
                clear_cache()
        except Exception as exc:  # noqa: BLE001 — show what the sheet said
            st.error(f"Could not save: {exc}")
        else:
            st.session_state.pop(stored, None)
            st.session_state["interest_edited"] = (
                f"{edited.person}, {edited.month_label}"
                + {
                    "": "",
                    "added": f", and a ledger entry for {taker_now}",
                    "updated": f", and {taker_now}'s ledger entry was corrected to match",
                    "unchanged": f", and {taker_now} already had this in the ledger",
                }[did]
            )
            st.rerun()
    if cancel.button("Cancel", width="stretch"):
        st.rerun()


if st.session_state.pop("interest_edited", None) is not None:
    st.success("Updated.")

_CHARGE_COLS = [2.6, 1.5, 0.9, 2.3, 0.85, 0.95]
head_row(["Amount", "Person", "Month", "Detail", "", ""], _CHARGE_COLS, "charge")

with st.container(key="khata-rows-charge"):
    for charge in shown:
        amount, who, when, detail, edit, remove = st.columns(
            _CHARGE_COLS, vertical_alignment="center"
        )
        group = grouping.group_of(charge.person, parents)
        amount.markdown(
            f'<div class="khata-cell khata-amount '
            f'{"khata-back" if charge.kind is interest.Kind.given else "khata-out"}">'
            f'{charge.money()}</div>'
            f'<div class="khata-meta">{esc(charge.status)}</div>',
            unsafe_allow_html=True,
        )
        who.markdown(
            f'<div class="khata-cell khata-who">{esc(charge.person)}</div>'
            + (f'<div class="khata-meta">{esc(group)}</div>' if group != charge.person else ""),
            unsafe_allow_html=True,
        )
        when.markdown(
            f'<div class="khata-cell">{charge.month_label}</div>', unsafe_allow_html=True
        )
        with detail:
            st.markdown(
                f'<div class="khata-cell khata-meta">{esc_line(charge.note)}'
                + (f' <span class="khata-src">In the ledger under {esc(charge.moved_to)}</span>'
                   if charge.moved_to else "")
                + "</div>",
                unsafe_allow_html=True,
            )
            if charge.attachment and attachment_is_stored(charge.attachment):
                attachment_button(charge.attachment, key=f"iatt_{charge.row}")
            elif charge.attachment:
                href = safe_href(charge.attachment)
                st.markdown(
                    f'<div class="khata-meta"><a href="{esc(href)}" target="_blank" '
                    'rel="noopener noreferrer">Attachment</a></div>' if href
                    else '<div class="khata-meta">Attachment</div>',
                    unsafe_allow_html=True,
                )
        with edit:
            if st.button("Edit", key=f"iedit_{charge.row}", type="tertiary", width="stretch"):
                open_edit(_edit, charge)
        with remove:
            armed = f"iarm_{charge.row}"
            if not st.session_state.get(armed):
                if st.button("Delete", key=f"idel_{charge.row}", type="tertiary", width="stretch"):
                    st.session_state[armed] = True
                    st.rerun()
            else:
                # Stacked, not split: the same narrow column as the ledger's.
                if st.button("Delete it", key=f"iyes_{charge.row}", type="primary",
                             width="stretch"):
                    try:
                        interest.remove(charge)
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"Could not delete: {exc}")
                    st.session_state[armed] = False
                    st.rerun()
                if st.button("Cancel", key=f"ino_{charge.row}", type="tertiary", width="stretch"):
                    st.session_state[armed] = False
                    st.rerun()

# ------------------------------------------------------------- still to collect
# Whoever has not handed over all of it for the months shown, with a message
# ready to copy into WhatsApp or SMS — the app reminds you; you send it.
_owing = interest.still_due(shown, currency)
st.subheader("Still to collect")
if not _owing:
    st.success("Everyone has given all of it for what is shown.")
with st.container(key="khata-list-collect"):
    for _row in _owing:
        with st.expander(
            f"{md_plain(_row['person'])}: {format_money(_row['remaining_minor'], currency)} "
            f"still due ({', '.join(c.month_label for c in _row['charges'])})"
        ):
            _text = interest.reminder(_row)
            # No phone numbers are kept, so these open the app with the message
            # already written and you pick who it goes to: one tap, not retyping.
            _wa, _sms = st.columns(2)
            _wa.link_button("Send on WhatsApp", "https://wa.me/?text=" + quote(_text),
                            width="stretch")
            _sms.link_button("Send as SMS", "sms:?&body=" + quote(_text),
                             width="stretch")
            st.caption("Or copy it with the icon at the top right of the box.")
            st.code(_text, language=None, wrap_lines=True)

# ------------------------------------------------------------- by month
st.subheader("Total by month")


def _given_and_due(given: int, due: int) -> dict:
    """Charged, given and still due side by side. A total alone read as if a
    month already paid (Narayana's July, handed to Vihar) were still owed."""
    return {
        "Given": (format_money(given, currency), "back") if given else "",
        "Still due": (format_money(due, currency), "out") if due else ("All given", "back"),
    }


_month_rows = []
for bucket in reversed(interest.by_month(shown, currency)):
    of_month = sorted((c for c in shown if c.month == bucket["month"]),
                      key=lambda c: (-c.remaining_minor, c.person))
    _month_rows.append({
        "Month": of_month[0].month_label,
        "Charged": format_money(bucket["total_minor"], currency),
        **_given_and_due(sum(c.paid_minor for c in of_month),
                         sum(c.remaining_minor for c in of_month)),
        "Who": "; ".join(f"{c.person}: {c.money()}, {c.status}" for c in of_month),
    })
ruled_table(_month_rows, numeric=("Charged", "Given", "Still due"), lead="Still due")

# ------------------------------------------------------------- by person
st.subheader("Total by person")

rows = interest.by_person(shown, currency)
_person_rows = []
for row in rows:
    head = grouping.group_of(row["person"], parents)
    _person_rows.append({
        "Person": row["person"],
        "Charged": format_money(row["total_minor"], currency),
        **_given_and_due(row["given_minor"], row["remaining_minor"]),
        "Months": row["months"],
        "Under": head if head != row["person"] else "",
    })
ruled_table(_person_rows, numeric=("Charged", "Given", "Still due", "Months"), lead="Still due")

if any(grouping.group_of(r["person"], parents) != r["person"] for r in rows):
    st.markdown("**By group**")
    per_group: dict[str, int] = {}
    for row in rows:
        head = grouping.group_of(row["person"], parents)
        per_group[head] = per_group.get(head, 0) + row["total_minor"]
    ruled_table(
        [
            {"Group": head, "Charged": format_money(amount, currency)}
            for head, amount in sorted(per_group.items(), key=lambda kv: -kv[1])
        ],
        numeric=("Charged",),
        lead="Charged",
    )
