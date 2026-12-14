"""Keep the test suite deterministic and offline.

Production/API runs still load the repository `.env`; tests explicitly override
the provider before the factory reads it.
"""

import os
import tempfile
import atexit
from pathlib import Path

# Set this before test collection imports configuration. Subprocesses inherit
# the same isolated root, including modules that import path constants.
_storage = tempfile.TemporaryDirectory(prefix="annotation-pytest-", ignore_cleanup_errors=True)
atexit.register(_storage.cleanup)
os.environ["ANNOTATION_STORAGE_DIR"] = str(Path(_storage.name).resolve())
os.environ["BLUEPRINT_CACHE_PATH"] = str(Path(_storage.name) / "cache" / "blueprint")
os.environ["RAG_CHROMA_PATH"] = str(Path(_storage.name) / "chroma")


# Tests explicitly opt into local development defaults.
os.environ["ANNOTATION_DEV_SEED_BOOK"] = "true"
os.environ["MODEL_PROFILE"] = "offline"
os.environ["MODEL_PROVIDER"] = ""
os.environ["MODEL_NAME"] = "offline-fixture"
os.environ["RAG_ENABLED"] = "false"
os.environ.pop("MODEL_BASE_URL", None)


import pytest
import pymupdf

from annotation import config as _config
from annotation import token_counting as _token_counting

_reference_encoding_factory = _token_counting._encoding
_books = Path(_storage.name) / "test-textbooks"
_books.mkdir()
# Resolve test imports and the development helper to a generated local corpus,
# never to a developer's ignored books/ directory.
_config.BOOKS_DIR = _books
os.environ["ANNOTATION_DEV_BOOKS_DIR"] = str(_books)


@pytest.fixture(scope="session", autouse=True)
def generated_textbook():
    path = _books / "test-textbook.pdf"
    with pymupdf.open() as document:
        topics = ["上确界", "函数", "复数"]
        for index, topic in enumerate(topics, start=1):
            page = document.new_page()
            page.insert_text((72, 72), f"第{index}章 {topic}", fontsize=20, fontname="china-s")
            page.insert_text((72, 100), f"本节学习{topic}，通过定义、例子和教材依据理解{topic}。", fontname="china-s")
            page.insert_text((72, 115), "A real number can be compared and ordered.")
            page.insert_text((72, 145), "An upper bound is greater than or equal to every member of a set.")
            page.insert_text((72, 175), "Integers include zero, positive and negative whole numbers.")
        document.set_toc([[1, f"第{i}章 {topic}", i] for i, topic in enumerate(topics, start=1)])
        document.save(path)
    yield path


class ApproximateEncoding:
    """A deterministic UTF-8 size estimate for test budgets, with no downloads."""
    def encode_ordinary(self, text):
        return list(range((len(text.encode("utf-8")) + 3) // 4))


@pytest.fixture(autouse=True)
def deterministic_encoding(monkeypatch):
    encoding = ApproximateEncoding()
    monkeypatch.setattr(_token_counting, "_encoding", lambda: encoding)
    return encoding


@pytest.fixture
def reference_encoding_factory():
    # Exercise production factory selection with a stub tiktoken adapter.
    _reference_encoding_factory.cache_clear()
    yield _reference_encoding_factory
    _reference_encoding_factory.cache_clear()


@pytest.fixture
def offline_python_bootstrap():
    """Apply the same test-only encoder in explicit Python subprocess tests."""
    import inspect
    return ("from annotation import token_counting\n" + inspect.getsource(ApproximateEncoding)
            + "\ntoken_counting._encoding = lambda: ApproximateEncoding()\n")
