"""Turn an uploaded PDF/DOCX into plain text."""
import io
import re

from docx import Document
from pypdf import PdfReader

MAX_BYTES = 5 * 1024 * 1024  # 5 MB


class ResumeTextError(ValueError):
    """Raised for files we can't read; the message is shown to the user."""


def extract_text(filename: str, data: bytes) -> str:
    if not data:
        raise ResumeTextError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise ResumeTextError("File is larger than 5 MB.")

    name = (filename or "").lower()
    try:
        if name.endswith(".pdf"):
            text = _pdf_text(data)
        elif name.endswith(".docx"):
            text = _docx_text(data)
        else:
            raise ResumeTextError("Only .pdf and .docx files are supported.")
    except ResumeTextError:
        raise
    except Exception as exc:  # corrupt / encrypted file etc.
        raise ResumeTextError(f"Couldn't read the file ({exc.__class__.__name__}).") from exc

    text = _clean(text)
    if len(text) < 100:
        raise ResumeTextError(
            "Almost no text found. If this is a scanned/image PDF, export it as a text PDF or DOCX."
        )
    return text


def _pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _docx_text(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:  # many resume templates put content in tables
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    return "\n".join(parts)


def _clean(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()
