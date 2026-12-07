import math

from app.providers.embeddings import FakeEmbeddingProvider


async def test_fake_embeddings_are_deterministic_and_normalized() -> None:
    provider = FakeEmbeddingProvider(dim=32)
    first, second = await provider.embed(["hello", "hello"])
    other = (await provider.embed(["different"]))[0]

    assert len(first) == 32
    assert first == second
    assert first != other
    assert math.isclose(math.sqrt(sum(value * value for value in first)), 1.0, rel_tol=1e-6)

    await provider.aclose()
