import json
from uuid import uuid4

from app.services.chat import build_citations, build_context, build_messages, sse_event
from app.services.retrieval import SearchHit


def _hit(content: str = "示例内容", filename: str = "doc.md") -> SearchHit:
    return SearchHit(
        chunk_id=uuid4(),
        document_id=uuid4(),
        filename=filename,
        content=content,
        score=0.5,
    )


def test_build_citations_numbers_sources() -> None:
    hits = [_hit("第一段"), _hit("第二段", filename="other.pdf")]

    citations = build_citations(hits)

    assert [citation["index"] for citation in citations] == [1, 2]
    assert citations[1]["filename"] == "other.pdf"


def test_build_context_includes_numbered_sources() -> None:
    context = build_context([_hit("内容一"), _hit("内容二")])

    assert "[1]" in context
    assert "[2]" in context
    assert "内容一" in context


def test_build_messages_adds_context_and_history() -> None:
    history = [{"role": "user", "content": "上一个问题"}]

    messages = build_messages(history, "当前问题", "参考资料")

    assert messages[0]["role"] == "system"
    assert messages[1] == history[0]
    assert "当前问题" in messages[-1]["content"]
    assert "参考资料" in messages[-1]["content"]


def test_build_messages_without_context() -> None:
    messages = build_messages([], "问题", "")

    assert "没有检索到相关资料" in messages[-1]["content"]


def test_sse_event_format() -> None:
    frame = sse_event("delta", {"text": "你好"})

    assert frame.startswith("event: delta\ndata: ")
    assert frame.endswith("\n\n")
    payload = json.loads(frame.split("data: ", 1)[1].strip())
    assert payload == {"text": "你好"}
