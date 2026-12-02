"""Shared Streamlit pieces. Presentation only — no arithmetic lives here."""

from __future__ import annotations

import html
import re
from pathlib import Path

import streamlit as st

from ledger import store
from ledger.money import format_money

#: Only these can appear in an href. A person can type anything into the
#: attachment box, and "javascript:" there would run on click.
SAFE_SCHEMES = ("http://", "https://")


def esc(value) -> str:
    """Escape a value for use inside HTML.

    Every field below is written into markup with unsafe_allow_html, and a
    note, a person's name or a category is free text that reaches here from a
    form, a spreadsheet cell, or a model reading an uploaded document. None of
    those are trustworthy enough to render raw.
    """
    return html.escape(str(value or ""), quote=True)


def esc_line(value) -> str:
    """`esc` for a note shown in one line of markup: newlines collapsed first."""
    return esc(" ".join(str(value or "").split()))


def md_plain(value) -> str:
    """Free text for a plain-Markdown sink (a label, caption or chat reply).

    Escapes only what makes an image or a link, `[`, `]` and `<`, so a name or
    punctuation reads as typed while `![x](http://tracker)` stays text.
    """
    return re.sub(r"([\[\]<])", r"\\\1", str(value or ""))


def safe_href(url: str) -> str:
    """The URL if it is safe to link to, otherwise empty.

    Anything that is not plain http(s) is dropped rather than escaped: there is
    no legitimate reason for a statement link to be a javascript: or data: URI.
    """
    cleaned = str(url or "").strip()
    if re.search(r"""[\s"'<>`\\\x00-\x1f\x7f]""", cleaned):
        return ""                     # would break out of an href="..." attribute
    return cleaned if cleaned.lower().startswith(SAFE_SCHEMES) else ""

CACHE_SECONDS = 60


@st.cache_data(ttl=CACHE_SECONDS, show_spinner="Loading your ledger…")
def _cached_load() -> store.LoadResult:
    return store.load()


def load_ledger() -> store.LoadResult:
    result = _cached_load()
    if result.unreachable:
        # Never keep a failure for the full minute. Google's 503s clear in
        # seconds, and a cached one would make every page for the next minute
        # repeat an error that had already stopped being true.
        _cached_load.clear()
    return result


def clear_cache() -> None:
    _cached_load.clear()


# Any write to the workbook clears this too, so the row somebody just saved is
# on the screen they land on instead of up to a minute later. Registered rather
# than imported: `store` must not depend on the views layer.
if clear_cache not in store.ON_WRITE:
    store.ON_WRITE.append(clear_cache)


#: Names people actually paste. Streamlit secrets are hand-edited TOML, so the
#: key arrives however the person typed it.
_KEY_NAMES = ("NVIDIA_API_KEY", "nvidia_api_key", "NVIDIA_KEY", "nvapi_key")


def api_key() -> str:
    """The NVIDIA key, from Streamlit secrets or the environment.

    Looks inside every section, not just the top level. A TOML section header
    swallows every key beneath it, so a key pasted at the bottom of the box
    silently becomes `sheet.NVIDIA_API_KEY` and a top-level lookup misses it.
    That is a footgun in the file format, not a mistake worth making anyone
    debug, so we just find it wherever it landed.

    Falls back to the environment so the assistant can be exercised locally
    without a secrets.toml, which is how it gets tested.
    """
    import os

    def search(mapping) -> str:
        for name in _KEY_NAMES:
            try:
                value = mapping.get(name)
            except Exception:
                value = None
            if value:
                return str(value)
        # One level down: [sheet], [drive], [gcp_service_account], …
        try:
            children = list(mapping.values())
        except Exception:
            children = []
        for child in children:
            if hasattr(child, "get"):
                found = search(child)
                if found:
                    return found
        return ""

    try:
        from_secrets = search(st.secrets)
    except Exception:
        from_secrets = ""

    for name in _KEY_NAMES:
        from_secrets = from_secrets or os.environ.get(name, "")

    return str(from_secrets).strip()


def demo_banner(result: store.LoadResult) -> None:
    """Say plainly which data is on screen. Silence here would be misleading.

    Stops the page when the sheet is unreachable. Every view calls this
    immediately after loading, so one guard here spares eight pages from each
    having to work out what to render with no data.
    """
    if result.unreachable:
        st.error(f"**Google Sheets did not answer.** {result.detail}")
        again, _ = st.columns([1, 3])
        if again.button("Try again", type="primary", width="stretch"):
            clear_cache()
            st.rerun()
        st.caption(
            "Your entries are untouched in the sheet. Nothing is shown here "
            "because sample figures under your own name would be worse than a "
            "blank page."
        )
        st.stop()

    if not result.demo:
        if result.problems:
            with st.expander(f"{len(result.problems)} row(s) could not be read", icon=":material/warning:"):
                for problem in result.problems:
                    st.write(f"- {problem}")
        _notify_health()
        return

    st.warning(
        "**Demo mode:** showing sample data. Add your credentials to "
        "`.streamlit/secrets.toml` to connect your real Google Sheet.",
        icon=":material/warning:",
    )


def _notify_health() -> None:
    """Say so when change emails have stopped going out.

    Silence from a notifier is indistinguishable from "nothing has changed",
    which is the reading that makes it dangerous — the whole reason to have it
    is to be told. A failed send never interrupts a save, so this line is the
    only place the failure can surface.
    """
    from ledger import notify

    problem = notify.last_error()
    if problem:
        st.caption(
            f"Change emails are not going out: {esc(problem)}. "
            "Your entries are saved; only the notification failed."
        )


def page_config(title: str) -> None:
    st.set_page_config(page_title=title, page_icon="₹", layout="wide")


#: A khata is ruled in two inks, and which ink a figure is written in *is* its
#: direction. The inks are defined in `styles/tokens.css` and the widgets take
#: theirs from `.streamlit/config.toml`; `tests/test_theme.py` holds the two
#: together. Read once at import, because this runs on every rerun of every page,
#: and with the comments and imports taken out, because they are for whoever edits
#: these files and every byte goes down the websocket again on each rerun.
_CSS = "<style>" + re.sub(
    r"/\*.*?\*/|@import[^;]+;", "",
    "\n".join(
        (Path(__file__).parent / "styles" / name).read_text(encoding="utf-8")
        for name in ("tokens.css", "base.css", "ledger.css")
    ),
    flags=re.DOTALL,
) + "</style>"


def styles() -> None:
    """Inject the shared look. `st.html` holding only a style tag takes no room
    on the page, where `st.markdown` would leave a gap above the title."""
    st.html(_CSS)


def home_button(target: str = "views/dashboard.py") -> None:
    """A way back to the Ledger from anywhere, top right, on every page.

    It reloads the figures without reloading the *page*: `clear_cache()` drops
    the cached sheet read and `switch_page` reruns the app. That distinction is
    the point — a browser refresh throws away the Streamlit session, and going
    back for fresh numbers should never be the same gesture as signing out.
    """
    with st.container(key="khata-home"):
        if st.button("Home", key="khata_home_button", icon=":material/home:", type="tertiary",
                     help="Back to the Ledger with fresh figures. Does not sign you out."):
            clear_cache()
            st.switch_page(target)


#: A short mark, not a sentence: the line is already dense.
_SOURCE_MARK = {"chat": "via chat", "image": "from image"}

#: The same words the Direction radio uses, so a warning about it reads as the
#: control it is about rather than as the enum behind it.
_DIRECTION_WORDS = {"given": "I gave them", "received": "They gave me back"}


def attachment_field(entry, key: str = "edit"):
    """The attachment row of an edit form: what is there, and how to change it.

    An upload, not a box to paste a reference into. `sheet:ab12…` is this app's
    own bookkeeping, and asking someone to retype it was the only way to attach
    a file to an entry that already existed — so photos went on at Add time or
    never. A pasted http(s) link still works, because a statement kept in Drive
    is a real thing people have.

    Returns (attachment to save, uploaded file or None). The upload is *not*
    stored here: this runs on every keystroke in the dialog, and putting the
    file in the sheet on each of them would write it a dozen times.
    """
    from ledger import attach

    current = str(entry.attachment or "")
    kept = current

    if current and attachment_is_stored(current):
        # Named, not previewed. `attachment_button` reruns the app to fetch the
        # file, and a rerun inside a dialog dismisses it — taking every field
        # the person had just typed with it. The row in the list below previews
        # it perfectly well, and that is one click away.
        st.caption("A file is attached, kept inside the sheet. Open it from the list.")
        if st.checkbox("Remove this attachment", key=f"{key}drop_{entry.row}"):
            kept = ""
    else:
        kept = st.text_input(
            "Attachment link", value=current,
            help="A link you keep elsewhere. Or upload a file below.",
        )

    upload = st.file_uploader(
        "Attach a statement, receipt or photo",
        type=["pdf", "png", "jpg", "jpeg", "webp"],
        key=f"{key}up_{entry.row}",
        help=(
            f"Kept inside the spreadsheet, up to {attach.MAX_BYTES // 1024} KB. "
            "Replaces whatever is attached now."
        ),
    )
    return kept, upload


def open_edit(dialog, *args) -> None:
    """Open an edit dialog whose inputs start from the record, not from old typing.

    Closing a dialog with its X does not rerun the app, so its inputs keep what
    was typed. The next record opened then showed that typing wherever the two
    records agreed (an empty note, the same date), and Save wrote it into the
    wrong row. A new round per opening makes every input new.
    """
    st.session_state["_edit_round"] = st.session_state.get("_edit_round", 0) + 1
    dialog(*args)


def fk(name: str) -> str:
    """An edit-dialog input's key for this opening (see `open_edit`)."""
    return f"{name}~{st.session_state.get('_edit_round', 0)}"


@st.dialog("Edit entry", width="medium")
def _edit_dialog(entry, people: list[str], ledgers: list[str]) -> None:
    """Change any field of an existing entry, then write it back to its row."""
    from dataclasses import replace

    from ledger import store
    from ledger.models import BY_HAND, Direction, EntryError, SOURCE_LABELS
    from ledger.money import Currency, to_minor

    origin = SOURCE_LABELS.get(entry.source, entry.source)
    if origin:
        st.caption(f"Originally {origin}. Editing marks it as typed in.")

    who, which = st.columns(2)
    # Dropdowns of the names already in use, so a person is picked rather than
    # retyped (a stray space or capital starts a second ledger for them). A new
    # name can still be typed in.
    # The callers pass no lists, so the names come from the ledger already
    # loaded (cached, so no extra trip to Google).
    every = load_ledger().entries
    names = sorted({*people, *(e.person for e in every), entry.person}, key=str.casefold)
    books = sorted({*ledgers, *(e.ledger for e in every if e.person == entry.person),
                    entry.ledger}, key=str.casefold)
    person = who.selectbox("Person", names, index=names.index(entry.person),
                           accept_new_options=True, key=fk("e_person")) or ""
    ledger_name = which.selectbox("Ledger", books, index=books.index(entry.ledger),
                                  accept_new_options=True, key=fk("e_ledger")) or ""

    when_col, dir_col, amount_col = st.columns([1.2, 1.3, 1.2])
    when = when_col.date_input("Date", value=entry.date, format="DD/MM/YYYY", key=fk("e_date"))
    direction = dir_col.radio(
        "Direction", list(Direction),
        index=list(Direction).index(entry.direction),
        format_func=lambda d: "I gave them" if d is Direction.given else "They gave me back",
        key=fk("e_direction"),
    )
    amount = amount_col.text_input(
        f"Amount ({entry.currency.symbol})", value=f"{entry.amount_minor / 100:.2f}", key=fk("e_amount")
    )

    currency = st.radio(
        "Currency", list(Currency), index=list(Currency).index(entry.currency),
        format_func=lambda c: f"{c.symbol}  {c.label}", horizontal=True,
        key=fk("e_currency"),
    )
    note = st.text_input("Note", value=entry.note, key=fk("e_note"))
    attachment, upload = attachment_field(entry, key=fk("edit"))

    problems: list[str] = []
    edited = None
    try:
        minor = to_minor(amount)
        if minor <= 0:
            problems.append("Amount must be more than zero. Direction says which way it goes.")
        else:
            edited = replace(
                entry, date=when, person=person.strip(), ledger=ledger_name.strip(),
                direction=direction, amount_minor=minor, currency=currency,
                note=note.strip(), attachment=attachment.strip(), source=BY_HAND,
            )
    except (ValueError, EntryError) as exc:
        problems.append(str(exc))

    for problem in problems:
        st.error(problem)

    # A picked file is a change even when every typed field is identical, so it
    # counts here — otherwise Save stayed greyed out and the upload went nowhere.
    unchanged = edited is not None and edited.to_row() == entry.to_row() and upload is None
    if unchanged:
        st.caption("Nothing changed yet.")

    # Flipping Direction here is almost never a correction. "They gave it back"
    # is a second thing that happened, and saving it over the row rewrites
    # history so that the money was never lent at all: the ledger stops showing
    # ₹2,00,000 went out and ₹2,00,000 came back, and shows only the return.
    # So when the direction is the one thing that changed, the second button is
    # the one that reads as what you meant, and it is the one on the left.
    flipped = edited is not None and edited.direction is not entry.direction
    if flipped:
        st.warning(
            f"You have changed this from *{_DIRECTION_WORDS[entry.direction]}* to "
            f"*{_DIRECTION_WORDS[edited.direction]}*.\n\n"
            "**Add as a new entry** keeps this row and records the other half "
            "beside it, which is what a repayment is. **Save changes** replaces "
            "this row, so the original is gone for good."
        )

    stored = f"stored_{entry.row}"

    def write(append_instead: bool) -> None:
        nonlocal edited
        try:
            if upload is not None:
                # Store the file first: a row pointing at a file that never
                # arrived is worse than failing before anything is written.
                # Remembered across presses, because `store.update` refusing a
                # shifted row is a thing that happens — and pressing Save again
                # would otherwise write a second full copy of the file and leave
                # the first with nothing referencing it.
                from ledger import attach

                if not st.session_state.get(stored):
                    with st.spinner(f"Storing {upload.name}…"):
                        st.session_state[stored] = attach.put(
                            upload.name, upload.getvalue(),
                            upload.type or "application/octet-stream",
                        )
                edited = replace(edited, attachment=st.session_state[stored])
            if append_instead:
                store.append(replace(edited, row=None))
            else:
                store.update(entry, edited)
        except Exception as exc:  # noqa: BLE001 — show whatever the sheet said
            st.error(f"Could not save: {exc}")
        else:
            clear_cache()
            st.session_state.pop(stored, None)
            st.session_state["just_edited"] = (
                f"{edited.person}, {edited.date:%d %b %Y}"
                + (", added beside the original" if append_instead else "")
            )
            st.rerun()

    # Save stays in the slot it has occupied since there were two buttons.
    # Which one leads is said in colour, never by moving them under the cursor:
    # the new button appends without undo, and a habit-click on a row somebody
    # only opened to read would have doubled their balance.
    save, add, cancel = st.columns([1.2, 1.4, 1])
    if save.button("Save changes", type="secondary" if flipped else "primary",
                   width="stretch", disabled=edited is None or unchanged,
                   help="Replaces this row. The original is not recoverable."):
        write(append_instead=False)
    if add.button(
        "Add as a new entry", type="primary" if flipped else "secondary",
        width="stretch", disabled=edited is None or unchanged,
        help="Writes a second row and leaves this one exactly as it is.",
    ):
        write(append_instead=True)
    if cancel.button("Cancel", width="stretch"):
        st.rerun()


def edit_control(entry, scope: str, people: list[str], ledgers: list[str]) -> None:
    if entry.row is None:
        return
    if st.button("Edit", key=f"edit_{scope}_{entry.row}", type="tertiary",
                 help="Change this entry", width="stretch"):
        open_edit(_edit_dialog, entry, people, ledgers)


def delete_control(entry, scope: str) -> bool:
    """Two-click delete. First click arms it, second does it.

    A one-click delete beside a list of real debts is an accident waiting to
    happen, and the sheet has no undo of its own.

    Returns True when a row was actually removed.
    """
    from ledger import store

    if entry.row is None:
        return False
    armed = f"arm_{scope}_{entry.row}"
    # Armed for this record, not for a row number: rows shift under another
    # session's delete, and the same number would then name a stranger.
    who = tuple(entry.to_row())

    if st.session_state.get(armed) != who:
        if st.button("Delete", key=f"del_{scope}_{entry.row}", type="tertiary",
                     help="Remove this entry from the sheet", width="stretch"):
            st.session_state[armed] = who
            st.rerun()
        return False

    # Stacked, not side by side. This whole control lives in the last column of
    # a six-column grid, and splitting it again left two buttons about four
    # characters wide: "Yes" and "No" came out as "Y." and "N", which is not a
    # thing to ask somebody to click when the row goes for good.
    if st.button("Delete it", key=f"yes_{scope}_{entry.row}", type="primary",
                 width="stretch", help="Remove this row from the sheet"):
        try:
            store.delete(entry)
        except Exception as exc:  # noqa: BLE001 — show whatever the sheet said
            st.error(f"Could not delete: {exc}")
            st.session_state[armed] = False
        else:
            clear_cache()
            st.session_state[armed] = False
            forget_picks()
            st.toast("Entry deleted")
            st.rerun()
    if st.button("Cancel", key=f"no_{scope}_{entry.row}", type="tertiary", width="stretch"):
        st.session_state[armed] = False
        st.rerun()
    return False


#: One grid, one set of widths, so every row lines up down the page. The first
#: column is the tick box; everything after it is what it selects.
_LEDGER_COLS = [0.45, 1.5, 2.3, 1.8, 3.0, 1.35, 1.45]
_LEDGER_HEADS = ["", "Date", "Amount", "Ledger", "Note", "", ""]

#: Prefix for every "this row is selected" key. Shared so that forgetting them
#: is one loop rather than something each caller has to remember.
_PICK = "pick_"


def forget_picks() -> None:
    """Untick everything, everywhere.

    Called after *any* deletion, not just a bulk one. A tick is remembered by
    row number, and deleting a row moves every row below it up one — so a tick
    left behind no longer marks the entry somebody put it on, it marks whichever
    entry has since slid into that row. On the next click that is what would go.
    """
    for key in [k for k in st.session_state if str(k).startswith(_PICK)]:
        st.session_state.pop(key, None)


def _pick_box(cell, entry, scope: str) -> bool:
    """One row's tick box. Returns whether it is ticked, right now.

    The answer comes from the widget itself rather than from session state read
    ahead of the loop. A tick is only in state *after* the box has been drawn in
    that run, and Streamlit resets the state of any widget a run did not reach —
    so arming the confirmation with `st.rerun()` before the boxes were drawn
    silently unticked every one of them, and the confirmation appeared over an
    empty selection. Drawn first, read second.
    """
    if entry.row is None:
        return False
    return cell.checkbox(
        f"Select {entry.person} {entry.date:%d %b %Y}",
        key=f"{_PICK}{scope}_{entry.row}",
        label_visibility="collapsed",
        help="Tick to delete several at once",
    )


def _bulk_delete_bar(chosen: list, scope: str) -> None:
    """Delete everything ticked, in one confirmed step.

    Two clicks, the same as deleting one row, and the confirmation lists every
    entry by name and figure. A count on its own ("Delete 3 entries?") is not
    something anybody can check, and this is the one control here that can lose
    three records to a single mis-click.
    """
    from ledger import store
    from ledger.money import format_money

    armed = f"bulk_{scope}"
    left, right = st.columns([3, 1.5], vertical_alignment="center")
    left.caption(f"**{len(chosen)} selected** on this list.")

    if not st.session_state.get(armed):
        if right.button(f"Delete {len(chosen)} selected", key=f"bdel_{scope}",
                        width="stretch",
                        help="Remove every ticked row from the sheet"):
            st.session_state[armed] = True
            st.rerun()
        if right.button("Clear selection", key=f"bclr_{scope}", width="stretch"):
            forget_picks()
            st.rerun()
        return

    st.warning(
        f"Delete these **{len(chosen)}** entries from the sheet?\n\n"
        + "\n".join(
            f"- {e.date:%d %b %Y}: **{format_money(e.amount_minor, e.currency)}** "
            f"{'gave' if e.signed_minor > 0 else 'got back'}, {e.person}, {e.ledger}"
            for e in chosen
        )
        + "\n\nEach one is archived to the **Deleted** tab first, so a restore "
        "is possible, but the rows themselves go."
    )
    go, stop = st.columns(2)
    if go.button(f"Delete {len(chosen)} entries", key=f"bgo_{scope}",
                 type="primary", width="stretch"):
        problems = store.delete_many(chosen)
        clear_cache()
        st.session_state[armed] = False
        forget_picks()
        gone = len(chosen) - len(problems)
        if problems:
            # Kept for the run after the rerun: some rows did go, so the page
            # has to reload, and an error written here would vanish with it.
            st.session_state["bulk_problem"] = (
                f"Deleted {gone} of {len(chosen)}. These stayed: "
                + "; ".join(f"{e.person} {e.date:%d %b %Y}: {why}"
                            for e, why in problems)
            )
        else:
            st.toast(f"{gone} entries deleted")
        st.rerun()
    if stop.button("Cancel", key=f"bno_{scope}", width="stretch"):
        st.session_state[armed] = False
        st.rerun()


def attachment_is_stored(reference: str) -> bool:
    from ledger import attach

    return attach.is_stored(reference)


def attachment_button(reference: str, key: str) -> None:
    """Show a stored attachment: preview it if it is an image, and download it.

    Fetched only when asked for. Reassembling every attachment on every page
    load would make a long list crawl, so the first click gets the file and the
    second saves it.
    """
    from ledger import attach

    want = f"want_{key}"
    if not st.session_state.get(want):
        if st.button("📎 View / download", key=key,
                     help="Fetch this attachment from the sheet"):
            st.session_state[want] = True
            st.rerun()
        return

    stored = attach.get(reference)
    if stored is None:
        st.caption("Attachment missing")
        return

    if stored.mimetype.startswith("image/"):
        st.image(stored.data, caption=md_plain(stored.name), width="stretch")
    else:
        st.caption(f"{md_plain(stored.name)}, {len(stored.data) // 1024} KB")

    save, hide = st.columns(2)
    save.download_button(
        "Save", data=stored.data, file_name=stored.name, icon=":material/download:",
        mime=stored.mimetype, key=f"dl_{key}", width="stretch",
    )
    if hide.button("Close", key=f"hide_{key}", width="stretch"):
        st.session_state[want] = False
        st.rerun()


def head_row(labels: list[str], widths: list[float], scope: str) -> None:
    with st.container(key=f"khata-headrow-{scope}"):
        cells = st.columns(widths, vertical_alignment="bottom")
        for cell, text in zip(cells, labels):
            if text:
                cell.markdown(f'<div class="khata-head">{text}</div>', unsafe_allow_html=True)


def table_html(rows: list[dict], *, numeric: tuple[str, ...] = (), lead: str = "") -> str:
    """Rows as a ruled table. Every cell and heading is escaped here.

    A value may be a `(text, tone)` pair, where tone is "out" or "back" and sets
    the ink. The column's name goes on each cell as well, because on a phone the
    heading row is hidden and each row restacks as labelled blocks. `lead` names
    the column that is the answer: on a phone it stands beside the row's name
    instead of fourth in the stack.
    """
    if not rows:
        return ""
    names = list(rows[0])

    def classes(name: str, tone: str = "") -> str:
        found = " ".join(
            c for c in (
                "khata-num" if name in numeric else "",
                "khata-lead" if name == lead else "",
                f"khata-{tone}" if tone else "",
            ) if c
        )
        return f' class="{found}"' if found else ""

    head = "".join(f'<th scope="col"{classes(n)}>{esc(n)}</th>' for n in names)
    body = []
    for row in rows:
        cells = []
        for place, name in enumerate(names):
            value = row.get(name, "")
            text, tone = value if isinstance(value, tuple) else (value, "")
            if place == 0:
                cells.append(f'<th scope="row">{esc(text)}</th>')
            else:
                cells.append(f'<td data-label="{esc(name)}"{classes(name, tone)}>{esc(text)}</td>')
        body.append(f"<tr>{''.join(cells)}</tr>")
    return (
        f'<table class="khata-table"><thead><tr>{head}</tr></thead>'
        f"<tbody>{''.join(body)}</tbody></table>"
    )


def ruled_table(rows: list[dict], *, numeric: tuple[str, ...] = (), lead: str = "") -> None:
    """A table on the page's own rules, in place of a canvas `st.dataframe`.

    A dataframe is drawn on a canvas: it cannot take the page's type or colours,
    and on a phone it scrolls sideways with the figures out of sight. The cost is
    its click-to-sort and CSV button; these tables are short and in a deliberate
    order, and the Download page is where the data leaves.
    """
    st.html(table_html(rows, numeric=numeric, lead=lead))


def entry_table(entries: list, scope: str, *, empty: str = "Nothing here yet.") -> None:
    """Entries as an aligned grid: date, amount, ledger, note, edit, delete.

    A grid rather than a free-flowing line, because reading down a column of
    dates and a column of amounts is the whole point of a ledger — and the
    previous flex layout put every row's amount in a different place.
    """
    just = st.session_state.pop("just_edited", None)
    if just:
        st.success(f"Updated {just}.")

    trouble = st.session_state.pop("bulk_problem", None)
    if trouble:
        st.error(trouble)

    if not entries:
        st.caption(empty)
        return

    # Held open above the list and filled at the end, once the tick boxes have
    # been drawn and can say what is actually selected. The bar reads better
    # above forty rows than below them, and this is the only way to have both.
    bar = st.container()

    head_row(_LEDGER_HEADS, _LEDGER_COLS, scope)

    chosen = []
    with st.container(key=f"khata-rows-entry-{scope}"):
        for entry in entries:
            pick, when, amount, book, note, edit, remove = st.columns(
                _LEDGER_COLS, vertical_alignment="center"
            )
            if _pick_box(pick, entry, scope):
                chosen.append(entry)
            outgoing = entry.signed_minor > 0
            when.markdown(
                f'<div class="khata-cell">{entry.date:%d %b %Y}</div>', unsafe_allow_html=True
            )
            amount.markdown(
                f'<div class="khata-cell khata-amount {"khata-out" if outgoing else "khata-back"}">'
                f'{format_money(entry.amount_minor, entry.currency)}'
                f'<span class="khata-dir"> {"gave" if outgoing else "got back"}</span></div>',
                unsafe_allow_html=True,
            )
            book.markdown(
                f'<div class="khata-cell">{esc(entry.ledger)}</div>', unsafe_allow_html=True
            )
            mark = _SOURCE_MARK.get(entry.source, "")
            link = ""
            if entry.attachment and not attachment_is_stored(entry.attachment):
                href = safe_href(entry.attachment)
                link = (
                    f' <a href="{esc(href)}" target="_blank" rel="noopener noreferrer">'
                    "Attachment link</a>"
                ) if href else ' <span class="khata-src">Link removed</span>'
            with note:
                st.markdown(
                    f'<div class="khata-cell khata-meta">{esc_line(entry.note)}'
                    + (f' <span class="khata-src">{mark}</span>' if mark else "")
                    + link + "</div>",
                    unsafe_allow_html=True,
                )
                if entry.attachment and attachment_is_stored(entry.attachment):
                    attachment_button(entry.attachment, key=f"att_{scope}_{entry.row}")
            with edit:
                edit_control(entry, scope, [], [])
            with remove:
                delete_control(entry, scope)

    if chosen:
        with bar:
            _bulk_delete_bar(chosen, scope)


_SPEND_COLS = [2.3, 1.5, 1.7, 2.8, 1.35, 1.45]
_SPEND_HEADS = ["When", "", "Category", "Detail", "", ""]


@st.dialog("Edit transaction", width="medium")
def _edit_transaction(t) -> None:
    from dataclasses import replace

    from ledger import spend
    from ledger.models import BY_HAND, EntryError
    from ledger.money import Currency, to_minor

    kind_col, cat_col = st.columns(2)
    kind = kind_col.radio(
        "Kind", list(spend.Kind), index=list(spend.Kind).index(t.kind),
        format_func=lambda k: k.label, horizontal=True, key=fk("t_kind"),
    )
    category = cat_col.text_input("Category *", value=t.category, key=fk("t_category"))

    from_col, to_col = st.columns(2)
    start = from_col.date_input("From *", value=t.date, format="DD/MM/YYYY", key=fk("t_from"))
    ongoing = to_col.checkbox("Runs over a period", value=t.ongoing, key=fk("t_ongoing"))
    end = to_col.date_input(
        "Until", value=t.end_date or t.date, format="DD/MM/YYYY", key=fk("t_until")
    ) if ongoing else None

    amount_col, currency_col = st.columns(2)
    amount = amount_col.text_input(
        f"Amount ({t.currency.symbol}) *", value=f"{t.amount_minor / 100:.2f}", key=fk("t_amount"))
    currency = currency_col.radio(
        "Currency", list(Currency), index=list(Currency).index(t.currency),
        format_func=lambda c: f"{c.symbol}  {c.label}", horizontal=True,
        key=fk("t_currency"),
    )
    description = st.text_input("Description", value=t.description, key=fk("t_description"))
    note = st.text_input("Note", value=t.note, key=fk("t_note"))

    edited = None
    try:
        edited = replace(
            t, kind=kind, category=category.strip(), date=start, end_date=end,
            amount_minor=to_minor(amount), currency=currency,
            description=description.strip(), note=note.strip(), source=BY_HAND,
        )
    except (ValueError, EntryError) as exc:
        st.error(str(exc))

    save, cancel = st.columns(2)
    if save.button("Save changes", type="primary", width="stretch", disabled=edited is None):
        try:
            spend.replace_row(t, edited)
        except Exception as exc:  # noqa: BLE001 — surface what the sheet said
            st.error(f"Could not save: {exc}")
        else:
            st.session_state["just_edited"] = f"{edited.category}, {edited.date:%d %b %Y}"
            st.rerun()
    if cancel.button("Cancel", width="stretch"):
        st.rerun()


def transaction_table(rows: list, scope: str, *, empty: str = "Nothing here yet.") -> None:
    """General transactions as an aligned grid, with the period spelled out."""
    from ledger import spend
    from ledger.money import format_money as _fmt

    just = st.session_state.pop("just_edited", None)
    if just:
        st.success(f"Updated {just}.")
    if not rows:
        st.caption(empty)
        return

    head_row(_SPEND_HEADS, _SPEND_COLS, scope)

    with st.container(key=f"khata-rows-spend-{scope}"):
        for t in rows:
            when, amount, category, detail, edit, remove = st.columns(
                _SPEND_COLS, vertical_alignment="center"
            )
            out = t.kind is spend.Kind.spent
            when.markdown(
                f'<div class="khata-cell">{t.period}'
                + ('<span class="khata-src"> ongoing</span>' if t.ongoing else "")
                + "</div>",
                unsafe_allow_html=True,
            )
            amount.markdown(
                f'<div class="khata-cell khata-amount {"khata-out" if out else "khata-back"}">'
                f'{_fmt(t.amount_minor, t.currency)}</div>',
                unsafe_allow_html=True,
            )
            category.markdown(
                f'<div class="khata-cell">{esc(t.category)}</div>', unsafe_allow_html=True
            )
            bits = ". ".join(esc_line(x) for x in (t.description, t.note) if x)
            mark = _SOURCE_MARK.get(t.source, "")
            detail.markdown(
                f'<div class="khata-cell khata-meta">{bits}'
                + (f' <span class="khata-src">{mark}</span>' if mark else "")
                + "</div>",
                unsafe_allow_html=True,
            )
            with edit:
                if t.row is not None and st.button("Edit", key=f"tedit_{scope}_{t.row}",
                                                   type="tertiary", width="stretch"):
                    open_edit(_edit_transaction, t)
            with remove:
                _remove_transaction(t, scope)


def _remove_transaction(t, scope: str) -> None:
    """Two clicks, same as the ledger. The sheet has no undo."""
    from ledger import spend

    if t.row is None:
        return
    armed = f"tarm_{scope}_{t.row}"
    if not st.session_state.get(armed):
        if st.button("Delete", key=f"tdel_{scope}_{t.row}", type="tertiary", width="stretch"):
            st.session_state[armed] = True
            st.rerun()
        return
    # Stacked for the same reason the ledger's is — this sits in the last,
    # narrowest column of the grid.
    if st.button("Delete it", key=f"tyes_{scope}_{t.row}", type="primary",
                 width="stretch"):
        try:
            spend.remove(t)
        except Exception as exc:  # noqa: BLE001
            st.error(f"Could not delete: {exc}")
            st.session_state[armed] = False
        else:
            st.session_state[armed] = False
            st.toast("Transaction deleted")
            st.rerun()
    if st.button("Cancel", key=f"tno_{scope}_{t.row}", type="tertiary", width="stretch"):
        st.session_state[armed] = False
        st.rerun()
