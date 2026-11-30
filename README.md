# Company Recommendations

A RabbitMQ consumer keeps a PostgreSQL company catalog up to date. A FastAPI endpoint uses pgvector cosine search to return similar active companies for the OneCredit portal. The supplied [OneCredit assessment](https://github.com/OneCreditMY/mle-take-home) is version mle-v2026.11.

## Run locally

Install Docker with Compose and uv. Run the commands from this repository's root. uv installs Python 3.14. The consumer's first start downloads the multilingual model to `.model-cache/` (about 250 MB). Subsequent starts can use the cache offline.

**Terminal 1**

~~~sh
uv sync --locked
docker compose up -d --wait
uv run --locked python -m recommender.db
uv run --locked python -m recommender.consumer
~~~

**Terminal 2**

~~~sh
uv run --locked python -m producer.publish
uv run --locked python -m uvicorn recommender.api:app
~~~

Wait for ingestion before expecting all recommendations. Publishing queues the feed, and the consumer processes it in the background. To check progress, run the following in another terminal. Once both message counts are zero, the queue has drained.

~~~sh
docker compose exec rabbitmq rabbitmqctl list_queues name messages_ready messages_unacknowledged
~~~

The Justfile offers `setup`, `up`, `init`, `consume`, `publish`, `serve` and `test` aliases. To stop the local services and delete their data, stop the consumer and API, then run `docker compose down -v`.

| Variable | What it changes |
| --- | --- |
| `POSTGRES_PORT` | Docker's host port and the app's default database port (5432) |
| `RABBITMQ_PORT` | Docker's host port and the default AMQP port for the producer and consumer (5672) |
| `RABBITMQ_UI_PORT` | Docker's RabbitMQ management UI host port (15672) |
| `DATABASE_URL` | PostgreSQL connection string for schema setup, consumer and API |
| `RABBITMQ_URL` | AMQP connection string for producer and consumer |
| `MODEL_CACHE_DIR` | Local model cache directory (defaults to `.model-cache/`) |

## Call the API

~~~sh
curl "http://127.0.0.1:8000/companies/SYN-001550/recommendations?limit=3"
~~~

In Windows PowerShell, use `curl.exe`. The service also exposes [interactive API docs](http://127.0.0.1:8000/docs).

The service returns the normalized source registration number, its `source_basis` and a `recommendations` array. Each card includes `registration_number`, `company_name`, `industry`, `state`, `embedding_basis` and `similarity`. Industry and state may be null. Cosine similarity ranges from −1 to 1. Cards are sorted highest first. An embedding basis of `industry` or `company_name` indicates that the description was missing.

| Status | Meaning |
| --- | --- |
| 200 | Active company. The array can be empty when there are no other active companies. |
| 404 | Unknown or struck-off company. An event still in the queue can temporarily yield this response. |
| 422 | Invalid registration number or limit. The limit defaults to 10 and accepts 1–50. |
| 503 | PostgreSQL or the recommendation query is temporarily unavailable. |

## Verify

~~~sh
uv run --locked python -m pytest
~~~

Parser tests run without services. To include the PostgreSQL integration test, set `TEST_DATABASE_URL` to a local maintenance database such as `postgresql://postgres:postgres@127.0.0.1:5432/postgres`, then run the same command. The role needs permission to create temporary test databases and install the vector extension there. The test creates and drops its own uniquely named database. It uses fixed vectors to exercise the ingestion transaction and API without a model download or RabbitMQ.

After a fresh full feed replay, expect 2,000 company rows (1,992 active and eight struck off) and 2,450 unique receipts (2,352 applied, 66 stale and 32 quarantined). Republishing the feed should leave both tables unchanged.

~~~sql
SELECT is_struck_off, count(*) FROM companies GROUP BY 1;
SELECT outcome, count(*) FROM message_receipts GROUP BY 1;
SELECT error, count(*) FROM message_receipts WHERE outcome = 'rejected' GROUP BY 1;
~~~

See [DESIGN.md](DESIGN.md) for the event handling, ranking and scale-up decisions.
