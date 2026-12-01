"""Event store (spec 5.2, 5.3).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EVENT_TYPES = (
    "DEAL_CREATED", "CUSTOMER_ATTACHED", "VEHICLE_SELECTED", "TRADE_IN_ADDED", "PRICE_QUOTED",
    "PRICE_ACCEPTED", "TERMS_ACCEPTED", "FINANCE_TERMS_PROPOSED", "CREDIT_APP_SUBMITTED",
    "LENDER_DECISION", "RATE_CHANGED", "TERM_CHANGED", "DOWN_PAYMENT_CHANGED", "FEE_ADDED",
    "FEE_CHANGED", "PRODUCT_MENU_PRESENTED", "PRODUCT_ADDED", "PRODUCT_PRICE_CHANGED",
    "PRODUCT_REMOVED", "PRODUCT_DECLINED", "DISCLOSURE_PRESENTED", "DOCUMENT_ATTACHED",
    "NOTE_ADDED", "CONTRACT_SIGNED", "CANCELLATION_REQUESTED", "DEAL_UNWOUND",
)  # fmt: skip


def upgrade() -> None:
    event_types = ", ".join(f"'{t}'" for t in EVENT_TYPES)
    op.execute(
        f"""
        CREATE TABLE deals (
            id                 uuid PRIMARY KEY,
            dealer_group_id    uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            dealer_id          uuid NOT NULL REFERENCES dealers (id) ON DELETE RESTRICT,
            deal_number        text NOT NULL,
            external_ref       text,
            customer_initials  text CHECK (char_length(customer_initials) <= 3),
            is_synthetic       boolean NOT NULL DEFAULT true,
            created_at         timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_deals_group_number UNIQUE (dealer_group_id, deal_number),
            CONSTRAINT uq_deals_group_external_ref UNIQUE (dealer_group_id, external_ref)
        );

        CREATE TABLE deal_events (
            id               uuid PRIMARY KEY,
            global_position  bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
            deal_id          uuid NOT NULL REFERENCES deals (id) ON DELETE RESTRICT,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            seq              integer NOT NULL CHECK (seq >= 1),
            event_type       text NOT NULL CHECK (event_type IN ({event_types})),
            schema_version   smallint NOT NULL DEFAULT 1,
            payload          jsonb NOT NULL,
            actor_type       text NOT NULL CHECK (actor_type IN ('user', 'system', 'dms', 'ai')),
            actor_id         text NOT NULL,
            source           text NOT NULL,
            idempotency_key  text NOT NULL,
            correlation_id   uuid,
            causation_id     uuid,
            occurred_at      timestamptz NOT NULL,
            recorded_at      timestamptz NOT NULL,
            prev_hash        char(64) NOT NULL CHECK (prev_hash ~ '^[0-9a-f]{{64}}$'),
            hash             char(64) NOT NULL UNIQUE CHECK (hash ~ '^[0-9a-f]{{64}}$'),
            CONSTRAINT uq_deal_events_deal_seq UNIQUE (deal_id, seq),
            CONSTRAINT uq_deal_events_source_idempotency UNIQUE (source, idempotency_key)
        );
        CREATE INDEX ix_deal_events_dealer_group_id ON deal_events (dealer_group_id);

        CREATE TRIGGER trg_deal_events_append_only BEFORE UPDATE OR DELETE ON deal_events
            FOR EACH ROW EXECUTE FUNCTION dealtrace_append_only();
        CREATE TRIGGER trg_deal_events_no_truncate BEFORE TRUNCATE ON deal_events
            FOR EACH STATEMENT EXECUTE FUNCTION dealtrace_append_only();

        CREATE TABLE deal_versions (
            deal_id          uuid NOT NULL REFERENCES deals (id) ON DELETE RESTRICT,
            seq              integer NOT NULL,
            dealer_group_id  uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            event_id         uuid NOT NULL UNIQUE REFERENCES deal_events (id) ON DELETE RESTRICT,
            state            jsonb NOT NULL,
            computed         jsonb NOT NULL,
            state_hash       char(64) NOT NULL,
            PRIMARY KEY (deal_id, seq)
        );

        CREATE TABLE deal_current (
            deal_id            uuid PRIMARY KEY REFERENCES deals (id) ON DELETE RESTRICT,
            dealer_group_id    uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            dealer_id          uuid NOT NULL REFERENCES dealers (id) ON DELETE RESTRICT,
            deal_number        text NOT NULL,
            customer_initials  text,
            status             text NOT NULL CHECK (status IN
                                 ('open', 'price_accepted', 'in_finance', 'contracted', 'cancelled', 'unwound')),
            vehicle            jsonb,
            vehicle_price      numeric(12,2),
            total_price        numeric(12,2),
            down_payment       numeric(12,2),
            amount_financed    numeric(12,2),
            monthly_payment    numeric(12,2),
            total_of_payments  numeric(12,2),
            apr                numeric(6,3),
            term_months        smallint,
            products           jsonb NOT NULL DEFAULT '[]',
            price_accepted_at  timestamptz,
            contracted_at      timestamptz,
            last_seq           integer NOT NULL,
            head_hash          char(64) NOT NULL,
            priority_score     numeric(8,4),
            open_findings      integer NOT NULL DEFAULT 0
        );
        CREATE INDEX ix_deal_current_group_dealer ON deal_current (dealer_group_id, dealer_id);

        CREATE TABLE event_hash_checkpoints (
            id                     uuid PRIMARY KEY,
            dealer_group_id        uuid NOT NULL REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            up_to_global_position  bigint NOT NULL,
            deal_count             integer NOT NULL,
            merkle_root            char(64) NOT NULL,
            prev_checkpoint_id     uuid REFERENCES event_hash_checkpoints (id) ON DELETE RESTRICT,
            root_hash              char(64) NOT NULL,
            algorithm              text NOT NULL DEFAULT 'sha256-merkle-v1' CHECK (algorithm = 'sha256-merkle-v1'),
            created_at             timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE outbox (
            id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            topic            text NOT NULL,
            payload          jsonb NOT NULL,
            dealer_group_id  uuid REFERENCES dealer_groups (id) ON DELETE RESTRICT,
            available_at     timestamptz NOT NULL DEFAULT now(),
            processed_at     timestamptz,
            attempts         integer NOT NULL DEFAULT 0,
            last_error       text
        );
        CREATE INDEX ix_outbox_unprocessed ON outbox (available_at) WHERE processed_at IS NULL;
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE outbox, event_hash_checkpoints, deal_current, deal_versions, deal_events, deals")
