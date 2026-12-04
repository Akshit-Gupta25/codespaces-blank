from typing import Any
from app.config import settings

ALLOWED_STATUSES = {"successful", "pending", "failed", "processing"}

class DatabaseUnavailable(RuntimeError):
    pass

def get_transactions(status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """Read-only, parameterized transaction retrieval. No arbitrary SQL is accepted."""
    if not settings.database_url:
        raise DatabaseUnavailable("PostgreSQL is not configured. Set DATABASE_URL in .env.")
    if status and status.lower() not in ALLOWED_STATUSES:
        raise ValueError("Unsupported transaction status.")
    limit = max(1, min(int(limit), 100))
    try:
        import psycopg
        from psycopg.rows import dict_row
        with psycopg.connect(settings.database_url, connect_timeout=5, options="-c default_transaction_read_only=on") as conn:
            with conn.cursor(row_factory=dict_row) as cur:
                if status:
                    cur.execute("SELECT transaction_id, reference, status, transaction_type, created_at FROM transactions WHERE status = %s ORDER BY created_at DESC LIMIT %s", (status.lower(), limit))
                else:
                    cur.execute("SELECT transaction_id, reference, status, transaction_type, created_at FROM transactions ORDER BY created_at DESC LIMIT %s", (limit,))
                return [dict(row) for row in cur.fetchall()]
    except (ValueError, DatabaseUnavailable):
        raise
    except Exception as exc:
        raise DatabaseUnavailable("Unable to retrieve transaction records. Check database connectivity and schema.") from exc
