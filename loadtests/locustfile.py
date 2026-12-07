"""Locust load test for the hybrid-search endpoint.

Usage:
    LOADTEST_EMAIL=... LOADTEST_PASSWORD=... LOADTEST_KB_ID=... \
        locust -f loadtests/locustfile.py --host http://localhost:8000

Seed a demo account and knowledge base first with scripts/seed_demo.py.
"""

import os
import random

from locust import HttpUser, between, task

QUERIES = [
    "报销需要谁审批",
    "差旅住宿标准是多少",
    "年假如何申请",
    "产品如何开通试用",
    "发票丢失了怎么办",
    "数据保留多久",
]


class SearchUser(HttpUser):
    wait_time = between(0.5, 2.0)

    def on_start(self) -> None:
        self.email = os.environ["LOADTEST_EMAIL"]
        self.password = os.environ["LOADTEST_PASSWORD"]
        self.kb_id = os.environ["LOADTEST_KB_ID"]

        response = self.client.post(
            "/api/v1/auth/login",
            json={"email": self.email, "password": self.password},
        )
        response.raise_for_status()
        self.token = response.json()["access_token"]
        self.headers = {"Authorization": f"Bearer {self.token}"}

    @task(4)
    def search(self) -> None:
        query = random.choice(QUERIES)
        with self.client.post(
            f"/api/v1/kbs/{self.kb_id}/search",
            json={"query": query, "top_k": 8},
            headers=self.headers,
            name="/api/v1/kbs/[kb_id]/search",
            catch_response=True,
        ) as response:
            if response.status_code == 200 and response.json():
                response.success()
            else:
                response.failure(f"unexpected response: {response.status_code}")

    @task(1)
    def health(self) -> None:
        self.client.get("/healthz", name="/healthz")
