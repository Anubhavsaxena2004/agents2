from pathlib import Path

import pymupdf

MAX_RESUME_BYTES = 5 * 1024 * 1024
MAX_EXTRACTED_CHARS = 50_000


class PDFExtractionError(Exception):
    """Raised when a resume PDF cannot be read or contains no extractable text."""


def _normalize_text(raw: str) -> str:
    lines = [" ".join(line.split()) for line in raw.splitlines()]
    non_empty = [line for line in lines if line]
    return "\n".join(non_empty)[:MAX_EXTRACTED_CHARS]


def extract_text_from_pdf(
    *,
    pdf_bytes: bytes | None = None,
    file_path: str = "",
) -> tuple[str, int]:
    """Extract normalized text and page count from PDF bytes or a local file path."""
    if pdf_bytes is None:
        path = Path(file_path)
        if not path.is_file():
            raise PDFExtractionError("Resume file could not be found.")
        pdf_bytes = path.read_bytes()

    if not pdf_bytes:
        raise PDFExtractionError("Uploaded resume file is empty.")
    if len(pdf_bytes) > MAX_RESUME_BYTES:
        raise PDFExtractionError("Resume PDF exceeds the 5 MB limit.")
    if not pdf_bytes.lstrip().startswith(b"%PDF-"):
        raise PDFExtractionError("File does not appear to be a valid PDF document.")

    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
            page_count = document.page_count
            pages = [page.get_text("text") for page in document]
    except Exception as exc:
        raise PDFExtractionError(f"Unable to read PDF document ({type(exc).__name__}).") from exc

    extracted = _normalize_text("\n".join(pages))
    if not extracted:
        raise PDFExtractionError(
            "No selectable text was found in this PDF (scanned image PDFs are not supported without OCR)."
        )
    return extracted, page_count
