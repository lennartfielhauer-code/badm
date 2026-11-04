"""Text extraction for files the business uploads to its knowledge base (PDF, Word, plain text)."""

from __future__ import annotations

import io
import re
import zipfile
from xml.etree import ElementTree

from pypdf import PdfReader

SUPPORTED = (".pdf", ".docx", ".txt", ".md", ".csv")
# Uploaded files go into the prompt in full; this keeps one file from crowding out the website content.
MAX_CHARS_PER_FILE = 50_000
WORD_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class UnsupportedFile(ValueError):
    pass


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        text = "\n\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    elif name.endswith(".docx"):
        text = _docx_text(data)
    elif name.endswith((".txt", ".md", ".csv")):
        text = data.decode("utf-8", errors="replace")
    else:
        raise UnsupportedFile(f"Supported file types: {', '.join(SUPPORTED)}")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        # E.g. a scanned PDF without a text layer.
        raise UnsupportedFile("No text found in this file")
    return text[:MAX_CHARS_PER_FILE]


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as docx:
            root = ElementTree.fromstring(docx.read("word/document.xml"))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise UnsupportedFile("Could not read this Word file") from exc
    paragraphs = ("".join(t.text or "" for t in p.iter(f"{WORD_NS}t")) for p in root.iter(f"{WORD_NS}p"))
    return "\n".join(p for p in paragraphs if p.strip())
