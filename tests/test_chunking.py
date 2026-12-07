import pytest

from app.services.chunking import split_text


def test_short_text_is_single_chunk() -> None:
    assert split_text("hello world", chunk_size=100, overlap=10) == ["hello world"]


def test_empty_text_returns_no_chunks() -> None:
    assert split_text("  \n\n\t  ", chunk_size=100, overlap=10) == []


def test_chunks_respect_max_size() -> None:
    text = "这是一个用于测试分块的中文句子。" * 300
    chunks = split_text(text, chunk_size=120, overlap=20)

    assert len(chunks) > 1
    assert all(len(chunk) <= 120 for chunk in chunks)


def test_unbroken_text_is_hard_split() -> None:
    chunks = split_text("x" * 500, chunk_size=100, overlap=10)

    assert len(chunks) == 5
    assert all(len(chunk) <= 100 for chunk in chunks)


def test_consecutive_chunks_overlap() -> None:
    text = "。".join(f"第{index}条内容" for index in range(100)) + "。"
    chunks = split_text(text, chunk_size=100, overlap=30)

    assert len(chunks) > 1
    for previous, current in zip(chunks, chunks[1:], strict=False):
        assert previous[-10:] in current


def test_overlap_must_be_smaller_than_chunk_size() -> None:
    with pytest.raises(ValueError):
        split_text("abc", chunk_size=100, overlap=100)
