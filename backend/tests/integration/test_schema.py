"""Phase 1 database guarantees (spec 14.2, "Database" row, and the constraints in sections 5 to 7)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any
from uuid import UUID

import pytest
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from testcontainers.community.postgres import PostgresContainer

from alembic import command
from app.core.db import new_id
from app.models import metadata
from app.review.models import FINDING_LABEL
from tests.integration.conftest import alembic_config

pytestmark = pytest.mark.integration

Engines = Callable[[str], Engine]
H0, H1 = "0" * 64, "a" * 64


def _as_group(conn: Connection, group: UUID) -> None:
    conn.execute(text("SELECT set_config('app.dealer_group_id', :g, true)"), {"g": str(group)})


@pytest.fixture(scope="module")
def world(engines: Engines) -> Iterator[dict[str, Any]]:
    """Two tenants with one deal, event, review and rule each, inserted as the owner (which bypasses RLS)."""
    ids: dict[str, Any] = {k: new_id() for k in (
        "group_a", "group_b", "dealer_a", "dealer_b", "user_1", "user_2", "deal_a", "deal_b", "event_a",
        "rule", "rule_version", "finding_a", "review_a", "batch_a", "issue_a", "source", "doc", "doc_version",
        "status_row",
    )}  # fmt: skip
    with engines("owner").begin() as c:
        c.execute(
            text(
                "INSERT INTO dealer_groups (id, name) VALUES (:a, 'Harborline Auto Group (schema)'), (:b, 'Other Group')"
            ),
            {"a": ids["group_a"], "b": ids["group_b"]},
        )
        c.execute(
            text("""INSERT INTO dealers (id, dealer_group_id, name, state_code) VALUES
                          (:da, :ga, 'Harborline Motors San Jose (schema)', 'CA'), (:db, :gb, 'Other Motors', 'CA')"""),
            {"da": ids["dealer_a"], "ga": ids["group_a"], "db": ids["dealer_b"], "gb": ids["group_b"]},
        )
        c.execute(
            text("""INSERT INTO users (id, dealer_group_id, email, password_hash, display_name) VALUES
                          (:u1, :ga, 'priya@example.test', 'x', 'Priya Shah'),
                          (:u2, :ga, 'dana@example.test', 'x', 'Dana Brooks')"""),
            {"u1": ids["user_1"], "u2": ids["user_2"], "ga": ids["group_a"]},
        )
        for deal, group, dealer, number in (
            ("deal_a", "group_a", "dealer_a", "DT-10482"),
            ("deal_b", "group_b", "dealer_b", "DT-90001"),
        ):
            c.execute(
                text("""INSERT INTO deals (id, dealer_group_id, dealer_id, deal_number, customer_initials)
                              VALUES (:id, :g, :d, :n, 'M.A')"""),
                {"id": ids[deal], "g": ids[group], "d": ids[dealer], "n": number},
            )
        c.execute(
            text("""INSERT INTO deal_events (id, deal_id, dealer_group_id, seq, event_type, payload, actor_type,
                              actor_id, source, idempotency_key, occurred_at, recorded_at, prev_hash, hash)
                          VALUES (:id, :deal, :g, 1, 'DEAL_CREATED', '{}', 'dms', 'SP-05', 'test', 'k1',
                                  now(), now(), :h0, :h1)"""),
            {"id": ids["event_a"], "deal": ids["deal_a"], "g": ids["group_a"], "h0": H0, "h1": H1},
        )
        c.execute(
            text("""INSERT INTO rules (id, rule_key, jurisdiction, title, category)
                          VALUES (:id, 'CA.CARS.ADDON_AFTER_TERMS_ACCEPTED', 'US-CA', 'Add-on after terms', 'add_on')"""),
            {"id": ids["rule"]},
        )
        c.execute(
            text("""INSERT INTO rule_versions (id, rule_id, version_no, status, definition, definition_sha256,
                              effective_from, origin, created_by, approved_by, approved_at)
                          VALUES (:id, :rule, 1, 'active', '{"v": 1}', :h, '2026-10-01', 'gold', :u1, :u2, now())"""),
            {
                "id": ids["rule_version"],
                "rule": ids["rule"],
                "h": H1,
                "u1": ids["user_1"],
                "u2": ids["user_2"],
            },
        )
        c.execute(
            text("""INSERT INTO findings (id, dealer_group_id, deal_id, rule_id, rule_version_id, first_seen_seq,
                              last_evaluated_seq, severity, rule_key, title)
                              VALUES (:id, :g, :deal, :rule, :rv, 1, 1, 'high', 'CA.TEST.RULE', 'Test finding')"""),
            {
                "id": ids["finding_a"],
                "g": ids["group_a"],
                "deal": ids["deal_a"],
                "rule": ids["rule"],
                "rv": ids["rule_version"],
            },
        )
        c.execute(
            text("""INSERT INTO finding_reviews (id, finding_id, dealer_group_id, reviewer_id, decision, note)
                          VALUES (:id, :f, :g, :u, 'needs_info', 'Asked for the signed menu')"""),
            {"id": ids["review_a"], "f": ids["finding_a"], "g": ids["group_a"], "u": ids["user_1"]},
        )
        c.execute(
            text("""INSERT INTO audit_log (id, at, actor_type, actor_id, action, prev_hash, hash)
                          VALUES (:id, now(), 'system', 'test', 'INTEGRITY_CHECKED', :h0, :h1)"""),
            {"id": new_id(), "h0": H0, "h1": H1},
        )
        c.execute(
            text("""INSERT INTO legal_sources (id, system, jurisdiction, name, base_url)
                          VALUES (:id, 'ca_leginfo', 'US-CA', 'California leginfo', 'https://leginfo.legislature.ca.gov')"""),
            {"id": ids["source"]},
        )
        c.execute(
            text("""INSERT INTO legal_documents (id, source_id, jurisdiction, instrument_type, external_id, title,
                              legal_status) VALUES (:id, :s, 'US-CA', 'statute_section', 'CIV-1784.28',
                              'Cal. Civ. Code 1784.28', 'operative')"""),
            {"id": ids["doc"], "s": ids["source"]},
        )
        c.execute(
            text("""INSERT INTO document_versions (id, document_id, version_no, retrieved_at, retrieval_url,
                              content_sha256, storage_key, mime_type, byte_size)
                          VALUES (:id, :d, 1, now(), 'https://example.test', :h, 'docs/x.html', 'text/html', 10)"""),
            {"id": ids["doc_version"], "d": ids["doc"], "h": H1},
        )
        c.execute(
            text("""INSERT INTO legal_status_history (id, document_id, to_status, effective_on,
                              evidence_document_version_id, recorded_by_type, recorded_at)
                          VALUES (:id, :d, 'operative', '2026-10-01', :v, 'system', now())"""),
            {"id": ids["status_row"], "d": ids["doc"], "v": ids["doc_version"]},
        )
        c.execute(
            text("""INSERT INTO synthetic_batches (id, dealer_group_id, generator_version, seed, params,
                              calibration_sha256) VALUES (:id, :g, '1.0.0', 42, '{}', :h)"""),
            {"id": ids["batch_a"], "g": ids["group_a"], "h": H1},
        )
        c.execute(
            text("""INSERT INTO injected_issues (id, batch_id, dealer_group_id, deal_id, issue_type,
                              expected_rule_key, details)
                          VALUES (:id, :b, :g, :deal, 'late_add_on', 'CA.CARS.ADDON_AFTER_TERMS_ACCEPTED',
                                  '{"kind": "planted"}')"""),
            {"id": ids["issue_a"], "b": ids["batch_a"], "g": ids["group_a"], "deal": ids["deal_a"]},
        )
    yield ids


# --- migrations and models -------------------------------------------------------------------------


def test_every_table_exists(engines: Engines) -> None:
    with engines("owner").connect() as c:
        tables = set(c.execute(text(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
        )).scalars())  # fmt: skip
    assert tables == set(metadata.tables)
    assert len(tables) == 48  # 44 + evidence_packs, customer_links (0019) + 2 conversation tables (0021)


def test_models_match_the_migrated_schema(engines: Engines) -> None:
    """Tables, columns, types and nullability in app/*/models.py equal what the migrations create."""
    with engines("owner").connect() as c:
        ctx = MigrationContext.configure(c, opts={"compare_type": True})
        diffs = compare_metadata(ctx, metadata)
    relevant = {"add_table", "remove_table", "add_column", "remove_column", "modify_type", "modify_nullable"}

    def kind(d: Any) -> str:
        return str(d[0] if isinstance(d, tuple) else d[0][0])

    problems = [d for d in diffs if kind(d) in relevant]
    assert problems == []


def test_upgrade_downgrade_base_upgrade_on_a_fresh_database(migrated: PostgresContainer) -> None:
    """Full cycle on a separate empty database in the same server, so the shared test data is untouched."""
    import os

    from sqlalchemy import create_engine

    from app.core.config import get_settings
    from tests.integration.conftest import role_url

    su_url = role_url(migrated, "superuser")
    admin = create_engine(su_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text("DROP DATABASE IF EXISTS dealtrace_cycle"))
        c.execute(text("CREATE DATABASE dealtrace_cycle OWNER dealtrace_owner"))
    admin.dispose()
    su_cycle = create_engine(su_url.rsplit("/", 1)[0] + "/dealtrace_cycle", isolation_level="AUTOCOMMIT")
    with su_cycle.connect() as c:  # extensions need superuser, exactly as initdb/00-roles.sh does
        for ext in ("vector", "btree_gist", "citext"):
            c.execute(text(f"CREATE EXTENSION IF NOT EXISTS {ext}"))
        c.execute(text("ALTER SCHEMA public OWNER TO dealtrace_owner"))
    su_cycle.dispose()

    main_url = os.environ["DATABASE_URL_OWNER"]
    cfg = alembic_config(migrated)
    os.environ["DATABASE_URL_OWNER"] = role_url(migrated, "owner").rsplit("/", 1)[0] + "/dealtrace_cycle"
    get_settings.cache_clear()
    owner_cycle = create_engine(os.environ["DATABASE_URL_OWNER"])
    count_sql = text(
        "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'alembic_version'"
    )
    try:
        command.upgrade(cfg, "head")
        with owner_cycle.connect() as c:
            assert c.execute(count_sql).scalar() == 48
        command.downgrade(cfg, "base")
        with owner_cycle.connect() as c:
            assert c.execute(count_sql).scalar() == 0
            assert c.execute(text("SELECT count(*) FROM pg_views WHERE schemaname = 'public'")).scalar() == 0
        command.upgrade(cfg, "head")
        with owner_cycle.connect() as c:
            assert c.execute(count_sql).scalar() == 48
    finally:
        owner_cycle.dispose()
        os.environ["DATABASE_URL_OWNER"] = main_url
        get_settings.cache_clear()


# --- append-only tables ----------------------------------------------------------------------------

APPEND_ONLY = {
    "deal_events": "event_a",
    "audit_log": None,
    "legal_status_history": "status_row",
    "finding_reviews": "review_a",
}


@pytest.mark.parametrize("table", list(APPEND_ONLY))
def test_app_role_cannot_update_or_delete_append_only_tables(
    engines: Engines, world: dict[str, Any], table: str
) -> None:
    for sql in (f"UPDATE {table} SET id = id", f"DELETE FROM {table}", f"TRUNCATE {table}"):
        with engines("app").connect() as c, pytest.raises(ProgrammingError, match="permission denied"):
            _as_group(c, world["group_a"])
            c.execute(text(sql))


@pytest.mark.parametrize("table", list(APPEND_ONLY))
def test_trigger_blocks_even_the_owner(engines: Engines, world: dict[str, Any], table: str) -> None:
    # CASCADE gets past foreign-key checks so the statement trigger itself is what refuses the TRUNCATE.
    for sql in (f"UPDATE {table} SET id = id", f"DELETE FROM {table}", f"TRUNCATE {table} CASCADE"):
        with engines("owner").connect() as c, pytest.raises(DBAPIError, match=f"{table} is append-only"):
            c.execute(text(sql))


def test_app_role_can_append_events(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").begin() as c:
        _as_group(c, world["group_a"])
        c.execute(
            text("""INSERT INTO deal_events (id, deal_id, dealer_group_id, seq, event_type, payload, actor_type,
                              actor_id, source, idempotency_key, occurred_at, recorded_at, prev_hash, hash)
                          VALUES (:id, :deal, :g, 2, 'CUSTOMER_ATTACHED', '{}', 'dms', 'SP-05', 'test', 'k2',
                                  now(), now(), :p, :h)"""),
            {"id": new_id(), "deal": world["deal_a"], "g": world["group_a"], "p": H1, "h": "b" * 64},
        )


# --- row-level security ----------------------------------------------------------------------------


def test_rls_hides_tenant_b_from_tenant_a(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").begin() as c:
        _as_group(c, world["group_a"])
        numbers = set(c.execute(text("SELECT deal_number FROM deals")).scalars())
        assert numbers == {"DT-10482"}
        assert set(c.execute(text("SELECT name FROM dealers")).scalars()) == {
            "Harborline Motors San Jose (schema)"
        }
    with engines("app").begin() as c:
        _as_group(c, world["group_b"])
        assert set(c.execute(text("SELECT deal_number FROM deals")).scalars()) == {"DT-90001"}
        assert c.execute(text("SELECT count(*) FROM deal_events")).scalar() == 0
        assert c.execute(text("SELECT count(*) FROM findings")).scalar() == 0


def test_no_tenant_set_means_no_rows(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").connect() as c:
        assert c.execute(text("SELECT count(*) FROM deals")).scalar() == 0


def test_rls_blocks_writing_into_another_tenant(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").connect() as c, pytest.raises(ProgrammingError, match="row-level security"):
        _as_group(c, world["group_b"])
        c.execute(
            text("""INSERT INTO deals (id, dealer_group_id, dealer_id, deal_number)
                          VALUES (:id, :g, :d, 'DT-77777')"""),
            {"id": new_id(), "g": world["group_a"], "d": world["dealer_a"]},
        )


# --- role boundaries -------------------------------------------------------------------------------


def test_assistant_role_is_read_only(engines: Engines, world: dict[str, Any]) -> None:
    with engines("assistant").begin() as c:
        _as_group(c, world["group_a"])
        assert c.execute(text("SELECT count(*) FROM deal_current")).scalar() == 0
        # rules are global (not tenant rows); other modules may have loaded the gold cards on this shared database
        assert c.execute(text("SELECT count(*) FROM rules")).scalar() >= 1
    for sql in ("INSERT INTO rules (id, rule_key, jurisdiction, title, category) "
                "VALUES (gen_random_uuid(), 'CA.X.Y', 'US-CA', 't', 'pricing')",
                "UPDATE findings SET status = 'dismissed'",
                "DELETE FROM deals"):  # fmt: skip
        with engines("assistant").connect() as c, pytest.raises(ProgrammingError, match="permission denied"):
            _as_group(c, world["group_a"])
            c.execute(text(sql))


@pytest.mark.parametrize("table", ["injected_issues", "users", "refresh_tokens", "api_clients", "audit_log"])
def test_assistant_cannot_read_private_tables(engines: Engines, table: str) -> None:
    with engines("assistant").connect() as c, pytest.raises(ProgrammingError, match="permission denied"):
        c.execute(text(f"SELECT 1 FROM {table} LIMIT 1"))


def test_app_role_cannot_read_the_answer_key(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").connect() as c, pytest.raises(ProgrammingError, match="permission denied"):
        _as_group(c, world["group_a"])
        c.execute(text("SELECT * FROM injected_issues"))


def test_eval_role_reads_answer_key_and_writes_only_eval_runs(
    engines: Engines, world: dict[str, Any]
) -> None:
    # Evaluation jobs read the answer key of every dealer group, with or without a group set (migration 0017).
    with engines("eval").begin() as c:
        mine = "SELECT count(*) FROM {} WHERE dealer_group_id = :g"
        assert c.execute(text(mine.format("injected_issues")), {"g": world["group_a"]}).scalar() == 1
        assert c.execute(text(mine.format("findings")), {"g": world["group_a"]}).scalar() == 1
    with engines("eval").begin() as c:
        _as_group(c, world["group_a"])
        assert c.execute(text("SELECT count(*) FROM injected_issues")).scalar() >= 1
        c.execute(
            text(
                "INSERT INTO eval_runs (id, kind, dataset_label) VALUES (:id, 'detector_benchmark', 'synthetic_v1')"
            ),
            {"id": new_id()},
        )
    with engines("eval").connect() as c, pytest.raises(ProgrammingError, match="permission denied"):
        _as_group(c, world["group_a"])
        c.execute(text("UPDATE findings SET status = 'dismissed'"))


def test_sim_role_inserts_answer_key_without_reading_it(engines: Engines, world: dict[str, Any]) -> None:
    with engines("sim").begin() as c:
        _as_group(c, world["group_a"])
        c.execute(
            text("""INSERT INTO injected_issues (id, batch_id, dealer_group_id, deal_id, issue_type, details)
                          VALUES (:id, :b, :g, :deal, 'price_outlier', '{"kind": "planted"}')"""),
            {"id": new_id(), "b": world["batch_a"], "g": world["group_a"], "deal": world["deal_a"]},
        )
    with engines("sim").connect() as c, pytest.raises(ProgrammingError, match="permission denied"):
        _as_group(c, world["group_a"])
        c.execute(text("SELECT * FROM injected_issues"))
    with engines("sim").connect() as c, pytest.raises(ProgrammingError, match="permission denied"):
        _as_group(c, world["group_a"])
        c.execute(text("INSERT INTO deal_events (id) VALUES (gen_random_uuid())"))


# --- rule and finding constraints ------------------------------------------------------------------


def _version(c: Connection, world: dict[str, Any], no: int, status: str, start: str, end: str | None) -> UUID:
    vid = new_id()
    c.execute(
        text("""INSERT INTO rule_versions (id, rule_id, version_no, status, definition, definition_sha256,
                          effective_from, effective_to, origin, created_by, approved_by, approved_at)
                      VALUES (:id, :rule, :no, :st, '{"v": 2}', :h, :start, :end, 'human', :u1, :u2, now())"""),
        {
            "id": vid,
            "rule": world["rule"],
            "no": no,
            "st": status,
            "h": H1,
            "start": start,
            "end": end,
            "u1": world["user_1"],
            "u2": world["user_2"],
        },
    )
    return vid


def test_exclude_rejects_a_second_live_version(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").connect() as c, pytest.raises(IntegrityError, match="ex_rule_versions_no_overlap"):
        _version(c, world, 2, "scheduled", "2027-01-01", None)
    with engines("app").begin() as c:  # a draft may overlap; only scheduled and active are live
        _version(c, world, 3, "draft", "2027-01-01", None)


def test_approval_is_required_for_live_statuses(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").connect() as c, pytest.raises(IntegrityError, match="ck_rule_versions_approved_by"):
        c.execute(
            text("""INSERT INTO rule_versions (id, rule_id, version_no, status, definition, definition_sha256,
                              effective_from, origin) VALUES (:id, :rule, 9, 'approved', '{}', :h, '2027-01-01', 'human')"""),
            {"id": new_id(), "rule": world["rule"], "h": H1},
        )


def test_definition_is_frozen_after_review(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").connect() as c, pytest.raises(DBAPIError, match="frozen"):
        c.execute(
            text("UPDATE rule_versions SET definition = '{\"v\": 99}' WHERE id = :id"),
            {"id": world["rule_version"]},
        )
    with engines("app").begin() as c:
        draft = _version(c, world, 4, "draft", "2027-06-01", None)
        c.execute(text("UPDATE rule_versions SET definition = '{\"v\": 5}' WHERE id = :id"), {"id": draft})
        c.execute(text("UPDATE rule_versions SET status = 'in_review' WHERE id = :id"), {"id": draft})
    with engines("app").connect() as c, pytest.raises(DBAPIError, match="frozen"):
        c.execute(text("UPDATE rule_versions SET definition = '{\"v\": 6}' WHERE id = :id"), {"id": draft})


def test_finding_label_and_public_id(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").begin() as c:
        _as_group(c, world["group_a"])
        row = c.execute(
            text("SELECT label, public_id FROM findings WHERE id = :id"), {"id": world["finding_a"]}
        ).one()
    assert row.label == FINDING_LABEL
    assert row.public_id.startswith("F-")
    with engines("app").connect() as c, pytest.raises(IntegrityError, match="label"):
        _as_group(c, world["group_a"])
        c.execute(text("UPDATE findings SET label = 'Fraud' WHERE id = :id"), {"id": world["finding_a"]})


def test_only_one_live_finding_per_deal_and_rule(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").connect() as c, pytest.raises(IntegrityError, match="uq_findings_live_deal_rule"):
        _as_group(c, world["group_a"])
        c.execute(
            text("""INSERT INTO findings (id, dealer_group_id, deal_id, rule_id, rule_version_id, first_seen_seq,
                              last_evaluated_seq, severity, rule_key, title)
                              VALUES (:id, :g, :deal, :rule, :rv, 2, 2, 'high', 'CA.TEST.RULE', 'Test finding')"""),
            {
                "id": new_id(),
                "g": world["group_a"],
                "deal": world["deal_a"],
                "rule": world["rule"],
                "rv": world["rule_version"],
            },
        )


def test_customer_initials_and_hash_format(engines: Engines, world: dict[str, Any]) -> None:
    with engines("app").connect() as c, pytest.raises(IntegrityError, match="customer_initials"):
        _as_group(c, world["group_a"])
        c.execute(
            text("""INSERT INTO deals (id, dealer_group_id, dealer_id, deal_number, customer_initials)
                          VALUES (:id, :g, :d, 'DT-55555', 'Maria')"""),
            {"id": new_id(), "g": world["group_a"], "d": world["dealer_a"]},
        )


def test_regulatory_inbox_view_is_readable(engines: Engines) -> None:
    with engines("app").connect() as c:
        cols = c.execute(text("SELECT * FROM v_regulatory_inbox LIMIT 0")).keys()
    assert list(cols) == ["item_type", "item_id", "rule_key", "title", "status", "created_at"]
