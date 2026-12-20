from sqlalchemy import inspect, text

from app.db import IS_SQLITE, engine

# Dialect-neutral logical types; mapped at migrate time.
COLUMNS = {
    "users": [("affiliate_id", "INTEGER")],
    "affiliates": [("user_id", "INTEGER")],
    "offers": [
        ("devices", "VARCHAR(120)"),
        ("os_allow", "VARCHAR(160)"),
        ("sources", "VARCHAR(240)"),
        ("trafficback_url", "TEXT"),
        ("daily_click_cap", "INTEGER"),
        ("pricing_model", "VARCHAR(16) DEFAULT 'cpa'"),
    ],
    "clicks": [
        ("country", "VARCHAR(8)"),
        ("device", "VARCHAR(40)"),
        ("os", "VARCHAR(40)"),
        ("source", "VARCHAR(80)"),
    ],
    "conversions": [
        ("payout_status", "VARCHAR(40) DEFAULT 'unpaid'"),
        ("invoice_status", "VARCHAR(40) DEFAULT 'unbilled'"),
        ("payout_id", "INTEGER"),
        ("invoice_id", "INTEGER"),
        ("reviewed_at", "DATETIME"),
    ],
}


def _sql_type(ddl: str) -> str:
    if IS_SQLITE:
        return ddl
    # PostgreSQL: DATETIME → TIMESTAMP
    return ddl.replace("DATETIME", "TIMESTAMP")


def migrate() -> None:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, cols in COLUMNS.items():
            if table not in tables:
                continue
            existing = {col["name"] for col in inspector.get_columns(table)}
            for name, ddl in cols:
                if name not in existing:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {_sql_type(ddl)}"))
        if "conversions" in tables:
            conn.execute(
                text(
                    "UPDATE conversions SET payout_status = 'unpaid' "
                    "WHERE payout_status IS NULL OR payout_status = ''"
                )
            )
            conn.execute(
                text(
                    "UPDATE conversions SET invoice_status = 'unbilled' "
                    "WHERE invoice_status IS NULL OR invoice_status = ''"
                )
            )
        if "offers" in tables:
            conn.execute(
                text(
                    "UPDATE offers SET pricing_model = 'cpa' "
                    "WHERE pricing_model IS NULL OR pricing_model = ''"
                )
            )
