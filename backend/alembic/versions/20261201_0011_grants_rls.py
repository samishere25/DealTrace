"""Role grants and row-level security (spec section 4: roles table and database conventions).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ALL_TABLES = (
    "dealer_groups", "dealers", "users", "user_roles", "refresh_tokens", "api_clients",
    "deals", "deal_events", "deal_versions", "deal_current", "event_hash_checkpoints", "outbox",
    "legal_sources", "legal_documents", "document_versions", "legal_status_history", "document_sections",
    "watchlist_items", "ai_draft_runs",
    "rules", "rule_versions", "rule_citations", "rule_tests", "rule_validation_runs", "rule_impact_results",
    "rule_conflicts", "threshold_suggestions", "rule_retirement_proposals",
    "evaluations", "findings", "finding_reviews",
    "ml_models", "product_price_scores",
    "assistant_threads", "assistant_messages", "audit_log", "job_runs",
    "synthetic_batches", "injected_issues", "gold_rule_cards", "eval_runs",
    "notifications", "dealer_group_rule_settings",
)  # fmt: skip

# dealtrace_app may only INSERT and SELECT these (spec 5.2 and section 16).
APPEND_ONLY = ("deal_events", "audit_log", "legal_status_history", "finding_reviews")
# The answer key: no grant to dealtrace_app or dealtrace_assistant.
ANSWER_KEY = ("injected_issues",)

# Read models, rules, citations and sections for the read-only assistant (spec 12.4 tools).
ASSISTANT_READ = (
    "dealer_groups", "dealers", "deals", "deal_events", "deal_versions", "deal_current",
    "evaluations", "findings", "rules", "rule_versions", "rule_citations",
    "legal_sources", "legal_documents", "document_versions", "document_sections", "product_price_scores",
)  # fmt: skip

# Tables that carry dealer_group_id NOT NULL get the tenant policy.
TENANT_TABLES = (
    "dealers", "api_clients", "deals", "deal_events", "deal_versions", "deal_current",
    "event_hash_checkpoints", "rule_impact_results", "evaluations", "findings", "finding_reviews",
    "product_price_scores", "assistant_threads", "synthetic_batches", "injected_issues",
    "notifications", "dealer_group_rule_settings",
)  # fmt: skip

APP_ROLES = "dealtrace_app, dealtrace_assistant, dealtrace_sim, dealtrace_eval"


def upgrade() -> None:
    statements: list[str] = []

    app_rw = [t for t in ALL_TABLES if t not in APPEND_ONLY and t not in ANSWER_KEY]
    statements.append(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(app_rw)} TO dealtrace_app")
    statements.append(f"GRANT SELECT, INSERT ON {', '.join(APPEND_ONLY)} TO dealtrace_app")
    statements.append("GRANT SELECT ON v_regulatory_inbox TO dealtrace_app")
    statements.append("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO dealtrace_app")

    statements.append(f"GRANT SELECT ON {', '.join(ASSISTANT_READ)} TO dealtrace_assistant")

    statements.append("GRANT INSERT ON synthetic_batches, injected_issues TO dealtrace_sim")

    statements.append("GRANT SELECT ON injected_issues, findings, evaluations TO dealtrace_eval")
    statements.append("GRANT INSERT ON eval_runs TO dealtrace_eval")

    for table in TENANT_TABLES:
        statements.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        statements.append(
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING (dealer_group_id = dealtrace_current_group()) "
            "WITH CHECK (dealer_group_id = dealtrace_current_group())"
        )
    # Messages carry no tenant column: they are visible exactly when their thread is.
    statements.append("ALTER TABLE assistant_messages ENABLE ROW LEVEL SECURITY")
    statements.append(
        "CREATE POLICY tenant_isolation ON assistant_messages "
        "USING (EXISTS (SELECT 1 FROM assistant_threads t WHERE t.id = thread_id)) "
        "WITH CHECK (EXISTS (SELECT 1 FROM assistant_threads t WHERE t.id = thread_id))"
    )

    for sql in statements:
        op.execute(sql)


def downgrade() -> None:
    for table in (*TENANT_TABLES, "assistant_messages"):
        op.execute(f"DROP POLICY tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.execute(f"REVOKE ALL ON {', '.join(ALL_TABLES)}, v_regulatory_inbox FROM {APP_ROLES}")
    op.execute(f"REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM {APP_ROLES}")
