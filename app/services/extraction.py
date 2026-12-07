from pathlib import Path

from pypdf import PdfReader

from app.core.exceptions import UnprocessableError


def extract_text(path: Path) -> str:
    """Extract plain text from a stored upload. Synchronous: run in a thread."""
    suffix = path.suffix.lower()

    if suffix == ".pdf":
        try:
            reader = PdfReader(str(path))
            if reader.is_encrypted:
                raise UnprocessableError("Encrypted PDFs are not supported")
            pages = [page.extract_text() or "" for page in reader.pages]
        except UnprocessableError:
            raise
        except Exception as exc:
            raise UnprocessableError("Failed to parse PDF file") from exc
        return "\n\n".join(pages)

    if suffix in {".txt", ".md"}:
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise UnprocessableError("Text files must be UTF-8 encoded") from exc

    raise UnprocessableError(f"Unsupported file type: {suffix}")
