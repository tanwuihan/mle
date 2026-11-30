set shell := ["bash", "-euo", "pipefail", "-c"]

default: setup

# Install the project's locked dependencies.
setup:
    uv sync --locked

# Start Postgres (with pgvector) and RabbitMQ, and wait until both are healthy.
up:
    docker compose up -d --wait

# Stop everything and delete the volumes.
down:
    docker compose down -v

# Replay the registry feed onto the company-events queue.
publish:
    uv run --locked python -m producer.publish

# Create the database schema.
init:
    uv run --locked python -m recommender.db

consume:
    uv run --locked python -m recommender.consumer

serve:
    uv run --locked python -m uvicorn recommender.api:app

test:
    uv run --locked python -m pytest
