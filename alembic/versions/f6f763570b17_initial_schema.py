"""
initial_schema

Revision ID: f6f763570b17
Revises:
Create Date: 2026-12-09 15:58:25.512685

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f6f763570b17"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "work_centers",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("identifier", sa.String(100), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_work_centers_id", "work_centers", ["id"])
    op.create_index(
        "ix_work_centers_identifier", "work_centers", ["identifier"], unique=True
    )
    op.create_index("ix_work_centers_name", "work_centers", ["name"])

    op.create_table(
        "batches",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("is_closed", sa.Boolean(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("task_description", sa.String(2000), nullable=False),
        sa.Column(
            "work_center_id",
            sa.Integer(),
            sa.ForeignKey("work_centers.id"),
            nullable=False,
        ),
        sa.Column("shift", sa.String(100), nullable=False),
        sa.Column("team", sa.String(100), nullable=False),
        sa.Column("batch_number", sa.Integer(), nullable=False),
        sa.Column("batch_date", sa.Date(), nullable=False),
        sa.Column("nomenclature", sa.String(2000), nullable=False),
        sa.Column("ekn_code", sa.String(100), nullable=False),
        sa.Column("shift_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("shift_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("shift_end > shift_start", name="check_batches_shift_range"),
        sa.UniqueConstraint(
            "batch_number", "batch_date", name="unique_batches_number_date"
        ),
    )
    op.create_index("ix_batches_id", "batches", ["id"])
    op.create_index("ix_batches_is_closed", "batches", ["is_closed"])
    op.create_index("ix_batches_closed_at", "batches", ["closed_at"])
    op.create_index("ix_batches_work_center_id", "batches", ["work_center_id"])
    op.create_index("ix_batches_shift", "batches", ["shift"])
    op.create_index("ix_batches_team", "batches", ["team"])
    op.create_index("ix_batches_batch_number", "batches", ["batch_number"])
    op.create_index("ix_batches_batch_date", "batches", ["batch_date"])
    op.create_index("ix_batches_ekn_code", "batches", ["ekn_code"])
    op.create_index("ix_batches_shift_start", "batches", ["shift_start"])
    op.create_index("ix_batches_shift_end", "batches", ["shift_end"])
    op.create_index(
        "index_batches_shift_start_shift_end", "batches", ["shift_start", "shift_end"]
    )

    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("unique_code", sa.String(200), nullable=False),
        sa.Column(
            "batch_id", sa.Integer(), sa.ForeignKey("batches.id"), nullable=False
        ),
        sa.Column("is_aggregated", sa.Boolean(), nullable=False),
        sa.Column("aggregated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_products_id", "products", ["id"])
    op.create_index("ix_products_unique_code", "products", ["unique_code"], unique=True)
    op.create_index("ix_products_batch_id", "products", ["batch_id"])
    op.create_index("ix_products_is_aggregated", "products", ["is_aggregated"])
    op.create_index("ix_products_aggregated_at", "products", ["aggregated_at"])
    op.create_index(
        "ix_products_batch_id_is_aggregated", "products", ["batch_id", "is_aggregated"]
    )

    op.create_table(
        "webhook_subscriptions",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column("url", sa.String(300), nullable=False),
        sa.Column("events", postgresql.ARRAY(sa.String()), nullable=False),
        sa.Column("secret_key", sa.String(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("timeout", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("retry_count BETWEEN 0 AND 10", name="check_retry_count"),
        sa.CheckConstraint("timeout BETWEEN 1 AND 30", name="check_timeout"),
    )
    op.create_index("ix_webhook_subscriptions_id", "webhook_subscriptions", ["id"])
    op.create_index("ix_webhook_subscriptions_url", "webhook_subscriptions", ["url"])
    op.create_index(
        "ix_webhook_subscriptions_events", "webhook_subscriptions", ["events"]
    )
    op.create_index(
        "ix_webhook_subscriptions_is_active", "webhook_subscriptions", ["is_active"]
    )
    op.create_index(
        "ix_webhook_subscriptions_retry_count", "webhook_subscriptions", ["retry_count"]
    )
    op.create_index(
        "ix_webhook_subscriptions_timeout", "webhook_subscriptions", ["timeout"]
    )

    op.create_table(
        "webhook_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True, nullable=False),
        sa.Column(
            "subscription_id",
            sa.Integer(),
            sa.ForeignKey("webhook_subscriptions.id"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("response_body", sa.String(2000), nullable=True),
        sa.Column("error_message", sa.String(), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'success', 'failed')", name="check_status"
        ),
    )
    op.create_index("ix_webhook_deliveries_id", "webhook_deliveries", ["id"])
    op.create_index(
        "ix_webhook_deliveries_subscription_id",
        "webhook_deliveries",
        ["subscription_id"],
    )
    op.create_index(
        "ix_webhook_deliveries_event_type", "webhook_deliveries", ["event_type"]
    )
    op.create_index("ix_webhook_deliveries_status", "webhook_deliveries", ["status"])
    op.create_index(
        "ix_webhook_deliveries_attempts", "webhook_deliveries", ["attempts"]
    )
    op.create_index(
        "ix_webhook_deliveries_response_status",
        "webhook_deliveries",
        ["response_status"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("webhook_deliveries")
    op.drop_table("webhook_subscriptions")
    op.drop_table("products")
    op.drop_table("batches")
    op.drop_table("work_centers")
