"""Policy lane and gold-card loading.

* The internal best-practice policy is stored like a legal document: source system `internal`, jurisdiction
  `POLICY`, instrument type `internal_policy`, status `adopted`.
* Findings carry one of two labels: the law lane's "Potential violation - human review required" or the policy
  lane's "Policy check - review recommended" (en dashes in the stored text).
* rule_tests may expect insufficient_data (gold card GAP test missing_book_value).
* gold_rule_cards.reviewed_by stays empty until the team has verified the card.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-02
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EN = chr(0x2013)
LAW = f"Potential violation {EN} human review required"
POLICY = f"Policy check {EN} review recommended"
OLD_STATUSES = (
    "introduced", "passed", "chaptered", "failed", "enacted", "operative", "repealed",
    "published", "effective", "stayed", "vacated", "withdrawn", "watch",
)  # fmt: skip
OLD_TYPES = ("statute_section", "bill", "final_rule", "proposed_rule", "notice", "enforcement_action")
OLD_SYSTEMS = ("ca_leginfo", "federal_register", "open_states", "ftc")


def _in(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _replace(table: str, column: str, values: Sequence[str]) -> None:
    name = f"{table}_{column}_check"
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT {name}")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({column} IN ({_in(values)}))")


def _apply(statuses: Sequence[str], types: Sequence[str], systems: Sequence[str], juris: Sequence[str],
           labels: Sequence[str], expected: Sequence[str]) -> None:  # fmt: skip
    _replace("legal_sources", "system", systems)
    _replace("legal_sources", "jurisdiction", juris)
    _replace("legal_documents", "jurisdiction", juris)
    _replace("legal_documents", "instrument_type", types)
    _replace("legal_documents", "legal_status", statuses)
    _replace("legal_status_history", "to_status", statuses)
    _replace("legal_status_history", "from_status", statuses)
    _replace("findings", "label", labels)
    _replace("rule_tests", "expected", expected)


def upgrade() -> None:
    _apply((*OLD_STATUSES, "adopted"), (*OLD_TYPES, "internal_policy"), (*OLD_SYSTEMS, "internal"),
           ("US-CA", "US-FED", "POLICY"), (LAW, POLICY), ("fire", "no_fire", "not_applicable", "insufficient_data"))  # fmt: skip
    op.execute("ALTER TABLE gold_rule_cards ALTER COLUMN reviewed_by DROP NOT NULL")
    op.execute("ALTER TABLE gold_rule_cards DROP CONSTRAINT ck_gold_rule_cards_two_people")
    op.execute("ALTER TABLE gold_rule_cards ADD CONSTRAINT ck_gold_rule_cards_two_people "
               "CHECK (reviewed_by IS NULL OR authored_by <> reviewed_by)")  # fmt: skip
    op.execute("CREATE UNIQUE INDEX uq_gold_rule_cards_rule_key ON gold_rule_cards (rule_key)")


def downgrade() -> None:
    op.execute("DROP INDEX uq_gold_rule_cards_rule_key")
    op.execute("ALTER TABLE gold_rule_cards DROP CONSTRAINT ck_gold_rule_cards_two_people")
    op.execute("ALTER TABLE gold_rule_cards ADD CONSTRAINT ck_gold_rule_cards_two_people CHECK (authored_by <> reviewed_by)")
    op.execute("ALTER TABLE gold_rule_cards ALTER COLUMN reviewed_by SET NOT NULL")
    _apply(OLD_STATUSES, OLD_TYPES, OLD_SYSTEMS, ("US-CA", "US-FED"), (LAW,), ("fire", "no_fire", "not_applicable"))
