from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from main import api


def test_health():
    assert TestClient(api).get("/health").json() == {"status": "ok"}


def test_coming_soon_page():
    page = AppTest.from_file("../ui/app.py").run()
    assert not page.exception
    assert page.subheader[0].value == "Coming soon"
