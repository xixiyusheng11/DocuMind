from __future__ import annotations

import re

# Ordered from coarse to fine. Keeps Chinese/English sentence boundaries intact
# while never exceeding the hard character limit.
_SEPARATORS = [
    "\n\n",
    "\n",
    "。",
    "！",
    "？",
    "；",
    ". ",
    "! ",
    "? ",
    "; ",
    "，",
    ", ",
    " ",
]


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_text(text: str, chunk_size: int = 800, overlap: int = 120) -> list[str]:
    """Split text into chunks of at most ``chunk_size`` characters.

    Splits recursively on paragraph/sentence boundaries, then greedily merges
    pieces and seeds each new chunk with the tail of the previous one so that
    context crossing a boundary is not lost.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap < 0:
        raise ValueError("overlap must be non-negative")
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")

    text = normalize_text(text)
    if not text:
        return []

    pieces = _split_recursive(text, chunk_size, _SEPARATORS)

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if not piece:
            continue
        if not current:
            current = piece
        elif len(current) + len(piece) <= chunk_size:
            current += piece
        else:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            max_tail = chunk_size - len(piece)
            if max_tail <= 0:
                tail = ""
            elif len(tail) > max_tail:
                tail = tail[-max_tail:]
            current = tail + piece

    if current:
        chunks.append(current)
    return [chunk.strip() for chunk in chunks if chunk.strip()]


def _split_recursive(text: str, max_len: int, separators: list[str]) -> list[str]:
    if len(text) <= max_len:
        return [text]

    sep_index = next((index for index, sep in enumerate(separators) if sep in text), None)
    if sep_index is None:
        return [text[start : start + max_len] for start in range(0, len(text), max_len)]

    sep = separators[sep_index]
    parts = text.split(sep)
    remaining = separators[sep_index + 1 :]

    pieces: list[str] = []
    for index, part in enumerate(parts):
        # Re-attach the separator so chunk text stays faithful to the source.
        piece = part + sep if index < len(parts) - 1 else part
        if not piece.strip():
            continue
        if len(piece) > max_len:
            pieces.extend(_split_recursive(piece, max_len, remaining))
        else:
            pieces.append(piece)
    return pieces
