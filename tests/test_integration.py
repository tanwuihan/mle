"""Opt-in integration tests against a real PostgreSQL instance with pgvector."""

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool

from recommender.api import app
from recommender.consumer import process_delivery
from recommender.db import initialize

BASE_TIME = datetime(2026, 8, 14, 1, tzinfo=UTC)


@pytest.fixture
def database(monkeypatch):
    server_url = os.getenv("TEST_DATABASE_URL")
    if not server_url:
        pytest.skip("set TEST_DATABASE_URL to run the pgvector integration test")

    database_name = "onecredit_test_" + uuid4().hex
    identifier = sql.Identifier(database_name)
    with psycopg.connect(server_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(identifier))
        try:
            url = make_conninfo(server_url, dbname=database_name)
            monkeypatch.setenv("DATABASE_URL", url)
            initialize()
            yield url
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(identifier))


def body(number, seconds, name=None, description=None, industry=None):
    return json.dumps({
        "type": "company-upserted" if name else "company-struck-off",
        "registrationNumber": f"SYN-{number:06}",
        "updatedAt": (BASE_TIME + timedelta(seconds=seconds)).isoformat(),
        "data": {
            "companyName": name,
            "natureOfBusiness": description,
            "state": "SELANGOR",
            "industry": industry,
        } if name else None,
    }).encode()


def embed(text):
    # Deterministic nonzero vectors isolate ingestion and ranking from model downloads.
    return {
        "coffee": [1.0, 0.0],
        "Food & Beverage": [0.8, 0.6],
        "accounting": [0.0, 1.0],
    }[text] + [0.0] * 382


def test_recency_quarantine_and_recommendations(database):
    async def ingest():
        async with AsyncConnectionPool(database, min_size=1, max_size=2) as pool:
            async def deliver(message_id, payload):
                return await process_delivery(pool, embed, message_id, payload)

            assert await deliver("anchor", body(1, 10, "Coffee shop", "coffee")) == "applied"
            assert await deliver("older", body(1, 1, "Old name", "accounting")) == "stale"
            cafe = body(2, 10, "Kedai Kopi", industry="Food & Beverage")
            outcomes = await asyncio.gather(deliver("cafe", cafe), deliver("cafe", cafe))
            assert sorted(outcomes) == ["applied", "duplicate"]
            assert await deliver("accounting", body(3, 10, "Accounts", "accounting")) == "applied"
            assert await deliver("strike", body(4, 20)) == "applied"
            assert await deliver("late-upsert", body(4, 20, "Former cafe", "coffee")) == "stale"
            assert await deliver("reactivated", body(4, 30, "New cafe", "coffee")) == "applied"
            assert await deliver("struck-after-upsert", body(4, 30)) == "applied"
            assert await deliver("invalid", b"{truncated") == "rejected"
            assert await deliver("invalid", b"{truncated") == "duplicate"
            assert await deliver(None, b"null") == "rejected"
            assert await deliver(None, b"null") == "duplicate"

            # A vector write failure must roll back its receipt so the delivery can be retried.
            retried = body(5, 20, "Another cafe", "coffee")
            with pytest.raises(psycopg.errors.DataException):
                await process_delivery(pool, lambda text: [1.0], "retry", retried)
            assert await deliver("retry", retried) == "applied"

    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with TestClient(app) as client:
        path = "/companies/syn-000001/recommendations"
        assert client.get(path).status_code == 404

        with psycopg.connect(database) as conn:
            conn.execute("""
                INSERT INTO companies (
                    registration_number, source_updated_at, last_message_id, is_struck_off,
                    company_name, nature_of_business, embedding, embedding_basis
                ) VALUES (
                    'SYN-000001', %s, 'bootstrap', false,
                    'Coffee shop', 'coffee', %s::vector, 'description'
                )
                """, (BASE_TIME, json.dumps(embed("coffee"))))
        assert client.get(path).json()["recommendations"] == []

        asyncio.run(ingest(), loop_factory=loop_factory)
        response = client.get(path, params={"limit": 2})
        assert response.status_code == 200
        payload = response.json()
        assert payload["registration_number"] == "SYN-000001"
        assert payload["source_basis"] == "description"
        assert [card["registration_number"] for card in payload["recommendations"]] == [
            "SYN-000005", "SYN-000002"
        ]
        cafe = payload["recommendations"][1]
        assert cafe["company_name"] == "Kedai Kopi"
        assert cafe["industry"] == "Food & Beverage"
        assert cafe["state"] == "Selangor"
        assert cafe["embedding_basis"] == "industry"
        assert cafe["similarity"] == pytest.approx(0.8)
        assert client.get("/companies/SYN-000004/recommendations").status_code == 404
        assert client.get(path, params={"limit": 0}).status_code == 422

    with psycopg.connect(database) as conn:
        assert conn.execute("""
            SELECT source_updated_at, nature_of_business FROM companies
            WHERE registration_number = 'SYN-000001'
            """).fetchone() == (BASE_TIME + timedelta(seconds=10), "coffee")
        assert conn.execute("""
            SELECT outcome, rejected_body FROM message_receipts WHERE receipt_key = 'amqp:invalid'
            """).fetchone() == ("rejected", b"{truncated")
