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
                raise UnprocessableError("不支持加密 PDF")
            pages = [page.extract_text() or "" for page in reader.pages]
        except UnprocessableError:
            raise
        except Exception as exc:
            raise UnprocessableError("PDF 解析失败") from exc
        return "\n\n".join(pages)

    if suffix in {".txt", ".md"}:
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise UnprocessableError("文本文件必须为 UTF-8 编码") from exc

    raise UnprocessableError(f"不支持的文件类型：{suffix}")
