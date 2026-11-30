"""Consume registry events with manual acknowledgements."""

import asyncio
import hashlib
import logging
import sys

import aio_pika
from aio_pika.abc import AbstractIncomingMessage
from psycopg_pool import AsyncConnectionPool

from . import db
from .embeddings import Embed, load_embedder
from .events import InvalidEvent, parse_event
from .settings import database_url, rabbitmq_url

QUEUE = "company-events"
log = logging.getLogger(__name__)


async def process_delivery(
    pool: AsyncConnectionPool, embed: Embed, message_id: str | None, body: bytes
) -> str:
    if not message_id or not message_id.strip() or "\x00" in message_id:
        receipt_key = "body:" + hashlib.sha256(body).hexdigest()
        saved = await db.quarantine(pool, receipt_key, "missing or invalid AMQP message_id", body)
        return "rejected" if saved else "duplicate"

    receipt_key = "amqp:" + message_id
    if await db.has_receipt(pool, receipt_key):
        return "duplicate"

    try:
        event = parse_event(body)
    except InvalidEvent as exc:
        saved = await db.quarantine(pool, receipt_key, str(exc), body)
        return "rejected" if saved else "duplicate"

    basis, embedding = None, None
    if event.details:
        basis, text = event.details.embedding_input()
        embedding = await asyncio.to_thread(embed, text)
    return await db.save_event(pool, receipt_key, message_id, event, basis, embedding)


async def run() -> None:
    embed = await asyncio.to_thread(load_embedder)
    backoff = 1
    async with AsyncConnectionPool(
        database_url(), min_size=1, max_size=1, timeout=5, kwargs={"connect_timeout": 3}
    ) as pool:
        await pool.wait(timeout=10)
        async with await aio_pika.connect_robust(rabbitmq_url(), timeout=10) as connection:
            channel = await connection.channel()
            await channel.set_qos(prefetch_count=1)
            queue = await channel.declare_queue(QUEUE, durable=True)

            async def handle(message: AbstractIncomingMessage) -> None:
                nonlocal backoff
                try:
                    outcome = await process_delivery(pool, embed, message.message_id, message.body)
                except Exception:
                    log.exception(
                        "Processing failed for message %r, retrying in %ss",
                        message.message_id, backoff,
                    )
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 30)
                    await message.nack(requeue=True)
                    return

                backoff = 1
                if outcome == "rejected":
                    log.warning("Quarantined message %r", message.message_id)
                else:
                    log.debug("%s message %r", outcome, message.message_id)
                await message.ack()

            await queue.consume(handle)
            log.info("Consuming %s", QUEUE)
            await asyncio.Future()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        # Psycopg async connections need a selector loop on Windows.
        loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
        asyncio.run(run(), loop_factory=loop_factory)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
