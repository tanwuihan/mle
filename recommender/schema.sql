CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS companies (
    registration_number text COLLATE "C" PRIMARY KEY,
    source_updated_at timestamptz NOT NULL,
    last_message_id text COLLATE "C" NOT NULL,
    is_struck_off boolean NOT NULL,
    company_name text,
    nature_of_business text,
    state text,
    industry text,
    embedding vector(384),
    embedding_basis text CHECK (embedding_basis IN ('description', 'industry', 'company_name')),
    CHECK (
        (is_struck_off AND embedding IS NULL AND embedding_basis IS NULL)
        OR
        (NOT is_struck_off AND company_name IS NOT NULL
            AND embedding IS NOT NULL AND embedding_basis IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS message_receipts (
    receipt_key text PRIMARY KEY,
    outcome text NOT NULL CHECK (outcome IN ('applied', 'stale', 'rejected')),
    received_at timestamptz NOT NULL DEFAULT now(),
    error text,
    rejected_body bytea,
    CHECK (
        (outcome = 'rejected' AND error IS NOT NULL AND rejected_body IS NOT NULL)
        OR (outcome != 'rejected' AND error IS NULL AND rejected_body IS NULL)
    )
);
