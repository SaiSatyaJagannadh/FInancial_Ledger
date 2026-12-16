"""The weekly interest email: what it will say, and a button to send it now.

The email itself is sent by GitHub Actions (`ledger/weekly.py`), because
Streamlit Cloud cannot run anything on a schedule. This page starts that same
job, so a test send and a Monday send are the same thing.
"""

from __future__ import annotations

from datetime import date

import streamlit as st

from ledger import interest, store, weekly
from ledger.ui import ruled_table, styles

styles()

st.title("Weekly email")
st.caption("Every other Monday at 10:00 AM India time, GitHub emails the interest still "
           "due to you and the extra addresses. Send one now, or see what it will say.")

secrets = store._secrets()
config = weekly.github(secrets)
if config is None:
    st.info("To send from here, add a `[github]` section with a `token` to the app's "
            "secrets. The scheduled email runs either way.")
else:
    if st.button("Send now", type="primary"):
        why = weekly.trigger(config)
        if why:
            st.error(why)
        else:
            st.success("Started. It arrives in about a minute.")
    runs = weekly.recent_runs(config)
    if runs:
        st.subheader("Recent runs")
        ruled_table([{"Started": r["started"], "How": r["how"], "Result": r["result"]}
                     for r in runs])

st.subheader("What it will say")
if not store.is_configured(secrets):
    st.info("Demo mode: there is no sheet, so there is nothing to send.")
else:
    charges, problems = interest.load(secrets)
    st.code(weekly.body(charges, date.today()), language=None)
    if problems:
        st.caption(f"{len(problems)} row(s) of the interest tab could not be read.")
