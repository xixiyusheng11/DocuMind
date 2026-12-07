"""Create a demo account, knowledge base and upload sample documents.

Requires the API and ARQ worker to be running, and real provider keys in .env.

    .venv/Scripts/python.exe scripts/seed_demo.py
"""

import os
import sys
import time
from pathlib import Path

import httpx

API_URL = os.getenv("API_URL", "http://localhost:8000")
EMAIL = os.getenv("SEED_EMAIL", "demo@example.com")
PASSWORD = os.getenv("SEED_PASSWORD", "DemoPass123!")
KB_NAME = os.getenv("SEED_KB_NAME", "DocuMind Demo Knowledge Base")
DOCS_DIR = Path(__file__).parent / "sample_docs"


def main() -> None:
    with httpx.Client(base_url=API_URL, timeout=60.0, trust_env=False) as client:
        register = client.post(
            "/api/v1/auth/register", json={"email": EMAIL, "password": PASSWORD}
        )
        if register.status_code not in (201, 409):
            register.raise_for_status()

        login = client.post(
            "/api/v1/auth/login", json={"email": EMAIL, "password": PASSWORD}
        )
        login.raise_for_status()
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        created = client.post(
            "/api/v1/kbs",
            json={"name": KB_NAME, "description": "Seeded demo knowledge base"},
            headers=headers,
        )
        if created.status_code == 409:
            knowledge_bases = client.get("/api/v1/kbs", headers=headers).json()
            kb = next(item for item in knowledge_bases if item["name"] == KB_NAME)
        else:
            created.raise_for_status()
            kb = created.json()

        kb_id = kb["id"]
        print(f"Knowledge base: {kb_id}")

        document_ids: list[str] = []
        failed_uploads: list[str] = []
        for path in sorted(DOCS_DIR.iterdir()):
            if path.suffix.lower() not in {".md", ".txt", ".pdf"}:
                continue
            with path.open("rb") as fh:
                upload = client.post(
                    f"/api/v1/kbs/{kb_id}/documents",
                    headers=headers,
                    files={"file": (path.name, fh, "application/octet-stream")},
                )
            if upload.status_code in (200, 201):
                document = upload.json()
                document_ids.append(document["id"])
                print(f"Uploaded {path.name}: {document['status']}")
            else:
                failed_uploads.append(path.name)
                print(f"Failed to upload {path.name}: {upload.status_code} {upload.text}")

        pending = set(document_ids)
        failed_documents: list[str] = []
        deadline = time.time() + 180
        while pending and time.time() < deadline:
            for document_id in list(pending):
                response = client.get(
                    f"/api/v1/kbs/{kb_id}/documents/{document_id}", headers=headers
                )
                if response.status_code != 200:
                    continue
                document = response.json()
                status = document["status"]
                if status in {"ready", "failed"}:
                    print(
                        f"Document {document_id}: {status} "
                        f"{document.get('error_message') or ''}"
                    )
                    if status == "failed":
                        failed_documents.append(document_id)
                    pending.discard(document_id)
            time.sleep(2)

        if failed_uploads or failed_documents or not document_ids:
            print(
                "Demo setup failed: "
                f"failed_uploads={failed_uploads}, "
                f"failed_documents={failed_documents}, "
                f"uploaded={len(document_ids)}",
                file=sys.stderr,
            )
            if pending:
                print(f"Still pending after timeout: {pending}", file=sys.stderr)
            sys.exit(1)

        print("\nDemo environment ready.")
        print(f"KB_ID={kb_id}")
        print(f"SEED_EMAIL={EMAIL}")
        print(f"SEED_PASSWORD={PASSWORD}")


if __name__ == "__main__":
    main()
