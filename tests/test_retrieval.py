from uuid import uuid4

from app.services.retrieval import SearchHit, _rerank, reciprocal_rank_scores


def test_rrf_rewards_agreement_across_channels() -> None:
    a, b, c = uuid4(), uuid4(), uuid4()

    scores = reciprocal_rank_scores([[a, b, c], [b, c, a]], k=60)

    assert scores[b] > scores[a] > scores[c]


def test_rrf_union_of_channels() -> None:
    a, b = uuid4(), uuid4()

    scores = reciprocal_rank_scores([[a], [b]], k=60)

    assert scores[a] == scores[b]


def _hit(content: str) -> SearchHit:
    return SearchHit(
        chunk_id=uuid4(),
        document_id=uuid4(),
        filename="doc.md",
        content=content,
    )


class _FailingReranker:
    async def rerank(self, query: str, documents: list[str], top_n: int):
        raise RuntimeError("rerank service unavailable")

    async def aclose(self) -> None:
        return None


async def test_rerank_failure_falls_back_to_fused_order() -> None:
    hits = [_hit("first"), _hit("second"), _hit("third")]

    result = await _rerank("query", hits, limit=2, reranker=_FailingReranker())

    assert [hit.content for hit in result] == ["first", "second"]
