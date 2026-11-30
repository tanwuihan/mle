import json
from pathlib import Path

import psycopg
from psycopg_pool import AsyncConnectionPool

from .events import CompanyEvent, EmbeddingBasis
from .settings import database_url

UPSERT_COMPANY = """
    INSERT INTO companies (
        registration_number, source_updated_at, last_message_id, is_struck_off,
        company_name, nature_of_business, state, industry, embedding, embedding_basis
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::vector, %s)
    ON CONFLICT (registration_number) DO UPDATE
    SET source_updated_at = EXCLUDED.source_updated_at,
        last_message_id = EXCLUDED.last_message_id,
        is_struck_off = EXCLUDED.is_struck_off,
        company_name = EXCLUDED.company_name,
        nature_of_business = EXCLUDED.nature_of_business,
        state = EXCLUDED.state,
        industry = EXCLUDED.industry,
        embedding = EXCLUDED.embedding,
        embedding_basis = EXCLUDED.embedding_basis
    WHERE (companies.source_updated_at, companies.is_struck_off, companies.last_message_id)
        < (EXCLUDED.source_updated_at, EXCLUDED.is_struck_off, EXCLUDED.last_message_id)
    RETURNING 1
"""

INSERT_RECEIPT = """
    INSERT INTO message_receipts (receipt_key, outcome, error, rejected_body)
    VALUES (%s, %s, %s, %s)
    ON CONFLICT (receipt_key) DO NOTHING
    RETURNING 1
"""

RECOMMENDATIONS = """
    SELECT source.embedding_basis AS source_basis, neighbour.*, 1 - neighbour.distance AS similarity
    FROM companies AS source
    LEFT JOIN LATERAL (
        SELECT candidate.registration_number, candidate.company_name, candidate.state,
            candidate.industry, candidate.embedding_basis,
            candidate.embedding <=> source.embedding AS distance
        FROM companies AS candidate
        WHERE NOT candidate.is_struck_off
            AND candidate.registration_number <> source.registration_number
        ORDER BY distance, candidate.registration_number
        LIMIT %s
    ) AS neighbour ON true
    WHERE source.registration_number = %s AND NOT source.is_struck_off
    ORDER BY neighbour.distance, neighbour.registration_number
"""


async def has_receipt(pool: AsyncConnectionPool, receipt_key: str) -> bool:
    async with pool.connection() as conn:
        result = await conn.execute(
            "SELECT 1 FROM message_receipts WHERE receipt_key = %s", (receipt_key,)
        )
        return await result.fetchone() is not None


async def quarantine(pool: AsyncConnectionPool, receipt_key: str, reason: str, body: bytes) -> bool:
    async with pool.connection() as conn:
        result = await conn.execute(INSERT_RECEIPT, (receipt_key, "rejected", reason, body))
        return await result.fetchone() is not None


async def save_event(
    pool: AsyncConnectionPool,
    receipt_key: str,
    message_id: str,
    event: CompanyEvent,
    embedding_basis: EmbeddingBasis | None,
    embedding: list[float] | None,
) -> str:
    # The pool connection context commits the receipt and upsert together.
    async with pool.connection() as conn:
        receipt = await conn.execute(INSERT_RECEIPT, (receipt_key, "applied", None, None))
        if await receipt.fetchone() is None:
            return "duplicate"

        details = event.details
        result = await conn.execute(
            UPSERT_COMPANY,
            (
                event.registration_number,
                event.updated_at,
                message_id,
                details is None,
                details.name if details else None,
                details.description if details else None,
                details.state if details else None,
                details.industry if details else None,
                json.dumps(embedding, allow_nan=False) if embedding is not None else None,
                embedding_basis,
            ),
        )
        if await result.fetchone() is None:
            await conn.execute(
                "UPDATE message_receipts SET outcome = 'stale' WHERE receipt_key = %s",
                (receipt_key,),
            )
            return "stale"
        return "applied"


def initialize() -> None:
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with psycopg.connect(database_url()) as conn:
        conn.execute(schema)
    print("Company schema initialized")


if __name__ == "__main__":
    initialize()
