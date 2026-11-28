"""Every change, day by day and month by month, with a way to undo each one.

The log is `ledger/history.py`. Undo asks once more before it writes, because it
is a change to the sheet like any other.
"""

from __future__ import annotations

from datetime import datetime

import streamlit as st

from ledger import history, store
from ledger.ui import clear_cache, md_plain, styles

ALL = "All"

styles()

st.title("History")
st.caption("Every change to the ledger, interest, spending and debt clearances, "
           "newest first. Undo puts a change back and is itself recorded here.")

just = st.session_state.pop("history_done", None)
if just:
    st.success(just)

if not store.is_configured(store._secrets()):
    st.info("Demo mode keeps no history, because there is no sheet to change.")
    st.stop()

try:
    items = history.load()
except Exception as exc:  # noqa: BLE001 — say what the sheet said
    st.error(f"Could not read the history: {exc}")
    st.stop()

if not items:
    st.caption("Nothing yet. Changes appear here from the next save on.")
    st.stop()

months = sorted({i["when"][:7] for i in items}, reverse=True)
month_col, day_col, kind_col = st.columns(3)
month = month_col.selectbox(
    "Month", [ALL, *months],
    format_func=lambda m: m if m == ALL else f"{datetime.strptime(m, '%Y-%m'):%b %Y}")
in_month = [i for i in items if month == ALL or i["when"].startswith(month)]
days = sorted({i["when"][:10] for i in in_month}, reverse=True)
day = day_col.selectbox(
    "Day", [ALL, *days],
    format_func=lambda d: d if d == ALL else f"{datetime.strptime(d, '%Y-%m-%d'):%a %d %b}")
kind = kind_col.selectbox("Kind", [ALL, *history.KINDS])

shown = [i for i in in_month
         if (day == ALL or i["when"].startswith(day)) and (kind == ALL or i["kind"] == kind)]
st.caption(f"{len(shown)} change(s)")

pending = st.session_state.get("history_undo")
for on_day in sorted({i["when"][:10] for i in shown}, reverse=True):
    st.subheader(f"{datetime.strptime(on_day, '%Y-%m-%d'):%A %d %b %Y}")
    for item in (i for i in shown if i["when"].startswith(on_day)):
        at, what, button = st.columns([1, 6, 1.4], vertical_alignment="center")
        at.markdown(item["when"][11:16])
        by = f" by {item['by']}" if item["by"] else ""
        what.markdown(f"**{md_plain(item['kind'])} {md_plain(item['action'])}**{md_plain(by)}  \n"
                      f"{md_plain(item['summary'])}")
        if item["undone"]:
            button.caption(f"Undone {item['undone'][:10]}")
        elif button.button("Undo", key=f"undo_{item['row']}", type="tertiary",
                           width="stretch"):
            st.session_state["history_undo"] = item["row"]
            st.rerun()
        if pending == item["row"]:
            st.warning("Undo this change? It writes to the sheet now.")
            yes, no = st.columns(2)
            if yes.button("Yes, undo it", key=f"undo_yes_{item['row']}", type="primary"):
                st.session_state.pop("history_undo", None)
                try:
                    st.session_state["history_done"] = history.undo(item)
                except Exception as exc:  # noqa: BLE001 — show why, change nothing
                    st.error(f"Could not undo: {exc}")
                else:
                    clear_cache()
                    st.rerun()
            if no.button("Cancel", key=f"undo_no_{item['row']}"):
                st.session_state.pop("history_undo", None)
                st.rerun()
