-- Run this only in a development/test database you are authorized to manage.
-- The application role should receive SELECT only; it does not need DDL or write permissions.
CREATE TABLE IF NOT EXISTS transactions (
    transaction_id BIGSERIAL PRIMARY KEY,
    reference VARCHAR(100) NOT NULL UNIQUE,
    status VARCHAR(20) NOT NULL CHECK (status IN ('successful','pending','failed','processing')),
    transaction_type VARCHAR(80) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Example restricted role setup (run as a database administrator, adjust names/password):
-- CREATE ROLE finance_reader LOGIN PASSWORD 'use-a-strong-secret';
-- GRANT CONNECT ON DATABASE companydb TO finance_reader;
-- GRANT USAGE ON SCHEMA public TO finance_reader;
-- GRANT SELECT ON TABLE transactions TO finance_reader;
-- REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON TABLE transactions FROM finance_reader;
