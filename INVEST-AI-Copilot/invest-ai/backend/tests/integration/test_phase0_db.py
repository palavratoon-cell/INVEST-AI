from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import get_engine

pytestmark = pytest.mark.integration


def test_extensions_and_schemas_exist() -> None:
    with get_engine().connect() as conn:
        assert conn.execute(text("SELECT 1 FROM pg_extension WHERE extname='vector'")).first()
        schemas = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT schema_name FROM information_schema.schemata "
                    "WHERE schema_name IN ('market','research','portfolio','execution','audit')"
                )
            )
        }
    assert schemas == {"market", "research", "portfolio", "execution", "audit"}


def test_audit_events_is_append_only() -> None:
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit.audit_events (id, actor, action, payload) "
                "VALUES (gen_random_uuid(), 'test', 'phase0.append_only', '{}'::jsonb)"
            )
        )
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("DELETE FROM audit.audit_events"))
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text("UPDATE audit.audit_events SET actor = 'x'"))
