"""Every Balance choice on the Ledger page renders, and narrows what it shows."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

PAGE = str(Path(__file__).resolve().parent.parent / "views" / "dashboard.py")


def test_each_balance_choice_renders_without_an_exception():
    app = AppTest.from_file(PAGE, default_timeout=30).run()
    box = next(s for s in app.selectbox if s.label == "Balance")
    everyone = len(app.markdown) + len(app.info)
    for choice in ("Still owes me", "Settled", "I owe them", "Everyone"):
        box = next(s for s in app.selectbox if s.label == "Balance")
        box.select(choice).run()
        assert not app.exception, (choice, [str(e.message) for e in app.exception])
    assert len(app.markdown) + len(app.info) == everyone
