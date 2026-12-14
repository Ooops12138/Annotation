import pytest

from annotation import config, development


@pytest.mark.parametrize("name,minimum,maximum", [
    ("model_max_output_tokens", 1000, 32000),
    ("blueprint_max_attempts", 1, 3),
    ("content_reflection_max_attempts", 1, 3),
    ("interactive_component_max_attempts", 1, 3),
    ("fact_check_max_corrections", 0, 2),
    ("fact_check_max_claims_per_unit", 1, 50),
    ("fact_check_web_query_limit", 0, 20),
])
def test_bounded_integer_contract(name, minimum, maximum, monkeypatch):
    function = getattr(config, name)
    assert function(minimum) == minimum
    assert function(maximum + 100) == maximum
    with pytest.raises(ValueError):
        function(minimum - 1)
    with pytest.raises(ValueError):
        function("not-an-integer")
    monkeypatch.setenv(name.upper(), str(minimum))
    assert function() == minimum


def test_default_does_not_define_hard_limit(monkeypatch):
    monkeypatch.delenv("BLUEPRINT_MAX_ATTEMPTS", raising=False)
    monkeypatch.setattr(config, "BLUEPRINT_MAX_ATTEMPTS", 1)
    assert config.blueprint_max_attempts() == 1
    assert config.blueprint_max_attempts(3) == 3


def test_web_alias_precedence(monkeypatch):
    monkeypatch.setenv("FACT_CHECK_WEB_ENABLED", "true")
    monkeypatch.delenv("WEB_SEARCH_ENABLED", raising=False)
    assert config.fact_check_web_enabled() is config.web_search_enabled() is True
    monkeypatch.setenv("WEB_SEARCH_ENABLED", "false")
    assert config.fact_check_web_enabled() is config.web_search_enabled() is False
    assert config.fact_check_web_enabled(True) is True


def test_local_pdf_fallback_requires_explicit_development_opt_in(monkeypatch, tmp_path):
    monkeypatch.delenv("ANNOTATION_DEV_BOOKS_DIR", raising=False)
    monkeypatch.setattr(config, "BOOKS_DIR", tmp_path)
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"fixture")
    monkeypatch.delenv("ANNOTATION_DEV_SEED_BOOK", raising=False)
    with pytest.raises(FileNotFoundError, match="pdf_path"):
        development.first_book_pdf()
    monkeypatch.setenv("ANNOTATION_DEV_SEED_BOOK", "true")
    assert development.first_book_pdf() == pdf
