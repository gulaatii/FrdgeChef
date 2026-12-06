from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = Path(__file__).parent.parent / "app.py"


def test_app_renders_and_matches_without_exceptions():
    at = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not at.exception
    at.session_state["ingredients"] = ["egg", "cheese"]
    at.run()
    assert not at.exception
