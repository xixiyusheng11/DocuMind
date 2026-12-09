import json
import os
import uuid
from uuid import UUID

import pytest

from app.core.config import settings
from app.providers.embeddings import FakeEmbeddingProvider
from app.services.retrieval import SearchHit, retrieve

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1 to run database integration tests",
)


async def _register_and_login(api, email: str | None = None) -> tuple[str, str]:
    email = email or f"user-{uuid.uuid4().hex[:10]}@example.com"
    password = "test-password-123"

    register = await api.http.post(
        "/api/v1/auth/register", json={"email": email, "password": password}
    )
    assert register.status_code == 201, register.text

    login = await api.http.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert login.status_code == 200, login.text
    return email, login.json()["access_token"]


async def _create_kb(api, token: str) -> str:
    response = await api.http.post(
        "/api/v1/kbs",
        json={"name": f"kb-{uuid.uuid4().hex[:8]}", "description": "test"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_auth_and_kb_crud(api) -> None:
    email, token = await _register_and_login(api)

    me = await api.http.get("/api/v1/auth/me", headers=_auth(token))
    assert me.status_code == 200
    assert me.json()["email"] == email

    kb_id = await _create_kb(api, token)
    listed = await api.http.get("/api/v1/kbs", headers=_auth(token))
    assert listed.status_code == 200
    assert any(item["id"] == kb_id for item in listed.json())

    unauthorized = await api.http.get(f"/api/v1/kbs/{kb_id}")
    assert unauthorized.status_code == 401


async def test_upload_ingest_and_retrieve(
    api, sessionmaker, monkeypatch, tmp_path
) -> None:
    _, token = await _register_and_login(api)
    kb_id = await _create_kb(api, token)
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))

    content = (
        "# 报销制度\n\n"
        "员工差旅费用报销需要提交发票，并由直属主管审批。\n\n"
        "报销申请应在费用发生后的 30 天内提交，逾期需要财务总监特批。\n"
    )
    upload = await api.http.post(
        f"/api/v1/kbs/{kb_id}/documents",
        headers=_auth(token),
        files={"file": ("policy.md", content.encode("utf-8"), "text/markdown")},
    )
    assert upload.status_code == 201, upload.text
    document = upload.json()
    assert document["status"] == "pending"
    assert api.arq.jobs and api.arq.jobs[0][0] == "ingest_document"

    monkeypatch.setattr("app.services.ingestion.SessionLocal", sessionmaker)
    from app.services.ingestion import ingest_document

    await ingest_document(UUID(document["id"]), FakeEmbeddingProvider())

    fetched = await api.http.get(
        f"/api/v1/kbs/{kb_id}/documents/{document['id']}", headers=_auth(token)
    )
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "ready"

    monkeypatch.setattr(settings, "rerank_enabled", False)
    async with sessionmaker() as session:
        hits = await retrieve(
            session,
            UUID(kb_id),
            "报销需要谁审批",
            provider=FakeEmbeddingProvider(),
        )

    assert hits
    assert any("审批" in hit.content for hit in hits)


async def test_login_reports_specific_errors(api) -> None:
    email, _ = await _register_and_login(api)

    unknown = await api.http.post(
        "/api/v1/auth/login",
        json={"email": "missing-user@example.com", "password": "test-password-123"},
    )
    assert unknown.status_code == 401
    assert unknown.json()["detail"] == "用户不存在"

    wrong_password = await api.http.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "wrong-password-123"},
    )
    assert wrong_password.status_code == 401
    assert wrong_password.json()["detail"] == "密码错误"


async def test_duplicate_upload_is_idempotent(
    api, sessionmaker, monkeypatch, tmp_path
) -> None:
    _, token = await _register_and_login(api)
    kb_id = await _create_kb(api, token)
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))

    content = b"# Idempotency\n\nSame content should only be stored once.\n"
    upload_url = f"/api/v1/kbs/{kb_id}/documents"

    first = await api.http.post(
        upload_url,
        headers=_auth(token),
        files={"file": ("first.md", content, "text/markdown")},
    )
    assert first.status_code == 201
    document = first.json()

    monkeypatch.setattr("app.services.ingestion.SessionLocal", sessionmaker)
    from app.services.ingestion import ingest_document

    await ingest_document(UUID(document["id"]), FakeEmbeddingProvider())
    jobs_before = len(api.arq.jobs)

    second = await api.http.post(
        upload_url,
        headers=_auth(token),
        files={"file": ("renamed.md", content, "text/markdown")},
    )
    assert second.status_code == 200
    assert second.json()["id"] == document["id"]
    assert second.json()["status"] == "ready"
    assert len(api.arq.jobs) == jobs_before

    listed = await api.http.get(upload_url, headers=_auth(token))
    assert listed.status_code == 200
    assert len(listed.json()) == 1


async def test_cross_tenant_isolation(api, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(settings, "upload_dir", str(tmp_path))
    _, token_a = await _register_and_login(api)
    kb_id = await _create_kb(api, token_a)
    upload = await api.http.post(
        f"/api/v1/kbs/{kb_id}/documents",
        headers=_auth(token_a),
        files={"file": ("private.md", b"# private\n\nsecret\n", "text/markdown")},
    )
    assert upload.status_code == 201
    document_id = upload.json()["id"]
    assert (
        await api.http.get(
            f"/api/v1/kbs/{kb_id}/documents/{document_id}", headers=_auth(token_a)
        )
    ).status_code == 200

    _, token_b = await _register_and_login(api)

    assert (
        await api.http.get(f"/api/v1/kbs/{kb_id}", headers=_auth(token_b))
    ).status_code == 404
    assert (
        await api.http.get(
            f"/api/v1/kbs/{kb_id}/documents", headers=_auth(token_b)
        )
    ).status_code == 404
    assert (
        await api.http.get(
            f"/api/v1/kbs/{kb_id}/documents/{document_id}", headers=_auth(token_b)
        )
    ).status_code == 404
    assert (
        await api.http.delete(
            f"/api/v1/kbs/{kb_id}/documents/{document_id}", headers=_auth(token_b)
        )
    ).status_code == 404
    assert (
        await api.http.post(
            f"/api/v1/kbs/{kb_id}/search",
            headers=_auth(token_b),
            json={"query": "test"},
        )
    ).status_code == 404
    assert (
        await api.http.post(
            f"/api/v1/kbs/{kb_id}/chat/stream",
            headers=_auth(token_b),
            json={"message": "test"},
        )
    ).status_code == 404
    assert (
        await api.http.get(
            f"/api/v1/kbs/{kb_id}/conversations", headers=_auth(token_b)
        )
    ).status_code == 404


async def test_abstains_when_no_context(api, sessionmaker, monkeypatch) -> None:
    _, token = await _register_and_login(api)
    kb_id = await _create_kb(api, token)
    monkeypatch.setattr("app.services.chat.SessionLocal", sessionmaker)

    class ExplodingChatProvider:
        stream_called = False

        def __init__(self) -> None:
            pass

        async def stream_chat(self, messages):
            ExplodingChatProvider.stream_called = True
            raise AssertionError("LLM should not be called without retrieval hits")

        async def aclose(self) -> None:
            return None

    async def empty_retrieve(*args, **kwargs):
        return []

    monkeypatch.setattr("app.services.chat.retrieve", empty_retrieve)
    monkeypatch.setattr("app.services.chat.DeepSeekChatProvider", ExplodingChatProvider)

    async with api.http.stream(
        "POST",
        f"/api/v1/kbs/{kb_id}/chat/stream",
        headers=_auth(token),
        json={"message": "完全不相关的问题"},
    ) as response:
        assert response.status_code == 200
        raw = "".join([chunk async for chunk in response.aiter_text()])

    assert "没有检索到相关资料" in raw
    assert '"abstained": true' in raw
    assert ExplodingChatProvider.stream_called is False


async def test_chat_sse_flow(api, sessionmaker, monkeypatch) -> None:
    _, token = await _register_and_login(api)
    kb_id = await _create_kb(api, token)
    monkeypatch.setattr("app.services.chat.SessionLocal", sessionmaker)

    hit = SearchHit(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        filename="policy.md",
        content="报销需要直属主管审批。",
        score=0.9,
    )

    class FakeChatProvider:
        def __init__(self) -> None:
            self.seen_messages: list[dict] = []

        async def stream_chat(self, messages: list[dict]):
            self.seen_messages = messages
            yield {"type": "delta", "content": "根据资料，"}
            yield {"type": "delta", "content": "报销需直属主管审批 [1]。"}
            yield {"type": "usage", "prompt_tokens": 12, "completion_tokens": 8}

        async def aclose(self) -> None:
            return None

    async def fake_retrieve(*args, **kwargs):
        return [hit]

    monkeypatch.setattr("app.services.chat.retrieve", fake_retrieve)
    monkeypatch.setattr("app.services.chat.DeepSeekChatProvider", FakeChatProvider)

    async with api.http.stream(
        "POST",
        f"/api/v1/kbs/{kb_id}/chat/stream",
        headers=_auth(token),
        json={"message": "报销需要谁审批？"},
    ) as response:
        assert response.status_code == 200
        raw = "".join([chunk async for chunk in response.aiter_text()])

    assert "event: meta" in raw
    assert "event: citations" in raw
    assert '"text": "根据资料，"' in raw
    assert "event: done" in raw

    meta_line = next(
        line
        for line in raw.splitlines()
        if line.startswith("data: ") and "conversation_id" in line
    )
    conversation_id = json.loads(meta_line.removeprefix("data: "))["conversation_id"]

    messages = await api.http.get(
        f"/api/v1/kbs/{kb_id}/conversations/{conversation_id}/messages",
        headers=_auth(token),
    )
    assert messages.status_code == 200
    roles = [message["role"] for message in messages.json()]
    assert roles == ["user", "assistant"]
    assert "主管审批" in messages.json()[-1]["content"]
