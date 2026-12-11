import os

os.environ.setdefault("DATABASE_URL", "postgresql://hexin@127.0.0.1:15432/hexin")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("PROJECT_ID", "hexin-test")
os.environ.setdefault("JWT_SECRET", "local-demo-change-this-jwt-key-at-deployment")

import psycopg
import pytest

from core.bootstrap import migrate
from core.config import DATABASE_URL
from core.db import transaction
from core.passwords import encode_password

RESET_TABLES = (
    "spray_followups", "shift_screens", "patrol_readings", "patrol_shifts",
    "wash_backfill_receipts", "wash_windows", "reference_samples",
    "spray_zones", "jobs", "audit_events", "users",
)


@pytest.fixture(scope="session", autouse=True)
def _migrated():
    migrate()


def _reset_database():
    with psycopg.connect(DATABASE_URL, autocommit=True) as db:
        for table in RESET_TABLES:
            db.execute(f"TRUNCATE TABLE {table} RESTART IDENTITY CASCADE")
        for role, password in (
            ("admin", "admin-pw"), ("operator", "operator-pw"), ("viewer", "viewer-pw"),
        ):
            db.execute(
                "INSERT INTO users(username,password,role) VALUES (%s,%s,%s)",
                (role, encode_password(password), role),
            )


@pytest.fixture()
def conn():
    _reset_database()
    with transaction() as db:
        yield db
        db.rollback()
