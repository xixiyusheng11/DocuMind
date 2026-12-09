from httpx import ASGITransport, AsyncClient

from app.main import app


async def test_openapi_metadata_is_chinese() -> None:
    schema = app.openapi()

    assert schema["info"]["title"] == "DocuMind 知识库服务"
    tag_names = {tag["name"] for tag in schema["tags"]}
    assert {"认证", "知识库", "文档", "检索", "问答", "会话"} <= tag_names


async def test_business_errors_are_reported_in_chinese() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/kbs")

    assert response.status_code == 401
    assert response.json()["detail"] == "未登录"


async def test_missing_fields_are_reported_in_chinese() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/api/v1/auth/register", json={})

    assert response.status_code == 422
    body = response.json()
    assert body["detail"] == "请求参数校验失败"
    messages = {error["field"]: error["message"] for error in body["errors"]}
    assert messages["email"] == "该字段为必填项"
    assert messages["password"] == "该字段为必填项"


async def test_invalid_email_and_short_password_are_reported_in_chinese() -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/auth/register",
            json={"email": "not-an-email", "password": "123"},
        )

    assert response.status_code == 422
    messages = {error["field"]: error["message"] for error in response.json()["errors"]}
    assert messages["email"] == "邮箱格式不正确"
    assert messages["password"] == "长度不能少于 8 个字符"
