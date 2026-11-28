import pytest


@pytest.fixture(autouse=True)
def _no_history_log(monkeypatch):
    """The History log writes on a background thread; against a fake sheet it
    would race the test's own counts. tests/test_history.py turns it back on."""
    from ledger import history

    monkeypatch.setattr(history, "ENABLED", False)
