import os


def database_url() -> str:
    port = os.getenv("POSTGRES_PORT", "5432")
    return os.getenv("DATABASE_URL", f"postgresql://postgres:postgres@127.0.0.1:{port}/companies")


def rabbitmq_url() -> str:
    port = os.getenv("RABBITMQ_PORT", "5672")
    return os.getenv("RABBITMQ_URL", f"amqp://guest:guest@127.0.0.1:{port}/")
