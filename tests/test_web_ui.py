from httpx import ASGITransport, AsyncClient

from app.main import app


async def test_root_redirects_to_web_ui() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/", follow_redirects=False)

    assert response.status_code in (302, 307)
    assert response.headers["location"] == "/ui/"


async def test_web_ui_is_served() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/ui/")

    assert response.status_code == 200
    assert "DocuMind" in response.text
    assert "/api/v1/auth/login" in response.text
