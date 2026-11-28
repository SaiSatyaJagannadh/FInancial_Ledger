"""Personal Ledger — who owes me what, in each currency separately.

This file is only the router. Streamlit names the entry page after its
filename, which is why the sidebar used to read "app"; declaring the pages
explicitly lets each one carry the name a person would actually use.
"""

from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="Personal Ledger", page_icon="₹", layout="wide")

# Sign-in goes here, before any page is constructed, because this is the only
# way into the app — every view is reached through this router. A page that
# gated itself would be one `st.Page` line away from being forgotten. Does
# nothing at all when [auth] is absent, which is demo mode and the page tests.
from ledger import auth  # noqa: E402 — must follow set_page_config

auth.gate()
auth.sidebar_identity()

# Drawn by the router so it is on every page and cannot be forgotten by one —
# and after the gate, so it never appears over the sign-in screen.
from ledger.ui import home_button  # noqa: E402 — must follow set_page_config

home_button()

# Grouped by what is summed with what. "Kept apart" is the point of those four:
# none of them is ever added into the ledger's figures.
st.navigation({
    "Ledger": [
        st.Page("views/dashboard.py", title="Ledger", icon=":material/menu_book:", default=True),
        st.Page("views/add_entry.py", title="Add entry", icon=":material/add:"),
        st.Page("views/edit_entries.py", title="Edit entries", icon=":material/edit_note:"),
    ],
    "Kept apart": [
        st.Page("views/interest.py", title="Interest", icon=":material/percent:"),
        st.Page("views/clearance.py", title="Debt clearance", icon=":material/handshake:"),
        st.Page("views/spending.py", title="Spending", icon=":material/receipt_long:"),
        st.Page("views/add_spending.py", title="Add spending", icon=":material/add_card:"),
    ],
    "Tools": [
        st.Page("views/assistant.py", title="Assistant", icon=":material/forum:"),
        st.Page("views/export.py", title="Download", icon=":material/download:"),
        st.Page("views/deleted.py", title="Deleted", icon=":material/restore_from_trash:"),
        st.Page("views/weekly_email.py", title="Weekly email", icon=":material/mail:"),
        st.Page("views/history.py", title="History", icon=":material/history:"),
    ],
}, expanded=True).run()
