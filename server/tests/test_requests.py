"""Smallest checks that fail if request validation or language handling breaks."""
import pytest
from pydantic import ValidationError

from server.app import (MAX_TEXT_CHARS, SimplifyRequest, TranslateRequest,
                        normalize_language_input)


def test_language_codes_and_names_normalize():
    assert normalize_language_input("fr") == "French"
    assert normalize_language_input(" French ") == "French"
    assert normalize_language_input("iu") == "Inuktitut"
    assert normalize_language_input("klingon") == "Klingon"


def test_simplify_rejects_oversized_text_and_bad_grade():
    with pytest.raises(ValidationError):
        SimplifyRequest(text="x" * (MAX_TEXT_CHARS + 1))
    with pytest.raises(ValidationError):
        SimplifyRequest(text="hello", target_grade=0)
    with pytest.raises(ValidationError):
        SimplifyRequest(text="")
    assert SimplifyRequest(text="hello", target_grade=12).target_grade == 12


def test_translate_defaults():
    req = TranslateRequest(text="Bonjour")
    assert req.target_language == "French"
    assert req.preserve_terms is True


def test_health_reports_where_text_is_processed(monkeypatch):
    """Groq without an API key falls back to demo mode: nothing leaves the device."""
    from fastapi.testclient import TestClient

    from server import app as app_module

    monkeypatch.setattr(app_module.Config, "BACKEND", "groq")
    monkeypatch.delenv("GROQ", raising=False)
    with TestClient(app_module.app) as client:
        data = client.get("/health").json()
    assert data["demo_mode"] is True
    assert data["local_mode"] is True


def test_health_reports_demo_mode_for_non_groq_backend(monkeypatch):
    """A local backend with no model loaded also serves canned demo output."""
    from fastapi.testclient import TestClient

    from server import app as app_module

    # vLLM is not installed in the test environment, so the backend falls back
    # to demo responses. /health must surface that, not report it as ready.
    monkeypatch.setattr(app_module.Config, "BACKEND", "vllm")
    with TestClient(app_module.app) as client:
        data = client.get("/health").json()
    assert data["demo_mode"] is True
    assert data["local_mode"] is True


def test_expand_acronyms_reads_seeded_database(monkeypatch, tmp_path):
    """Known acronyms come back from the seeded terms database."""
    import sqlite3

    from fastapi.testclient import TestClient

    from server import app as app_module

    db_path = tmp_path / "terms.sqlite"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE acronyms (acronym TEXT, expansion TEXT, definition TEXT, source_url TEXT)")
        conn.execute(
            "INSERT INTO acronyms VALUES ('CRA', 'Canada Revenue Agency', 'Tax agency', 'https://www.canada.ca/')")
    conn.close()

    monkeypatch.setattr(app_module.Config, "TERMS_DB", str(db_path))
    monkeypatch.delenv("GROQ", raising=False)
    with TestClient(app_module.app) as client:
        data = client.post("/expand-acronyms", json={"text": "Ask the CRA or the XYZ"}).json()
    assert [a["acronym"] for a in data["acronyms"]] == ["CRA"]
    assert data["acronyms"][0]["expansion"] == "Canada Revenue Agency"


def test_expand_acronyms_does_not_create_missing_database(monkeypatch, tmp_path):
    """A missing database is not created empty; lookups just return nothing."""
    from fastapi.testclient import TestClient

    from server import app as app_module

    db_path = tmp_path / "missing" / "terms.sqlite"
    monkeypatch.setattr(app_module.Config, "TERMS_DB", str(db_path))
    monkeypatch.delenv("GROQ", raising=False)
    with TestClient(app_module.app) as client:
        response = client.post("/expand-acronyms", json={"text": "CRA"})
    assert response.status_code == 200
    assert response.json() == {"acronyms": []}
    assert not db_path.exists()
