"""Explicit local-development textbook fallback; production must supply a PDF."""
import os
from pathlib import Path

from annotation import config


def seed_book_enabled() -> bool:
    return os.getenv("ANNOTATION_DEV_SEED_BOOK", "false").strip().lower() in {"1", "true", "yes", "on"}


def first_book_pdf() -> Path:
    if not seed_book_enabled():
        raise FileNotFoundError("请上传教材或显式传入 pdf_path；开发种子需 ANNOTATION_DEV_SEED_BOOK=true")
    books_dir = Path(os.getenv("ANNOTATION_DEV_BOOKS_DIR", str(config.BOOKS_DIR)))
    pdfs = sorted(books_dir.glob("*.pdf"))
    if not pdfs:
        raise FileNotFoundError(f"开发教材目录中没有 PDF: {books_dir}")
    return pdfs[0]
