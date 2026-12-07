from httpx import ASGITransport, AsyncClient

from app.main import app


async def test_metrics_endpoint_exposes_custom_metrics() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/metrics")

    assert response.status_code == 200
    body = response.text
    assert "documind_retrieval_seconds" in body
    assert "documind_chunks_ingested_total" in body
    assert "documind_chat_first_token_seconds" in body
