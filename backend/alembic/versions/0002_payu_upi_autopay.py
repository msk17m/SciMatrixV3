"""PayU India UPI AutoPay mandates, transactions, invoices, and subscription lifecycle extension.

Revision ID: 0002_payu_upi_autopay
Revises: 0001_initial_saas
Create Date: 2026-11-03 19:40:00
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "0002_payu_upi_autopay"
down_revision: Union[str, None] = "0001_initial_saas"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("phone", sa.String(20), nullable=True))

    with op.batch_alter_table("subscriptions") as batch_op:
        batch_op.alter_column(
            "provider_subscription_id",
            existing_type=sa.String(128),
            nullable=True,
        )
        batch_op.add_column(sa.Column("amount_paise", sa.Integer(), nullable=False, server_default="29900"))
        batch_op.add_column(sa.Column("currency", sa.String(8), nullable=False, server_default="INR"))
        batch_op.add_column(sa.Column("billing_interval", sa.String(16), nullable=False, server_default="MONTHLY"))
        batch_op.add_column(sa.Column("start_date", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("next_billing_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("grace_until", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("last_retry_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_index("ix_subscriptions_next_billing_at", ["next_billing_at"])

    op.create_table(
        "payment_mandates",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "subscription_id",
            sa.String(64),
            sa.ForeignKey("subscriptions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("gateway", sa.String(32), nullable=False, server_default="payu"),
        sa.Column("payu_txnid", sa.String(64), nullable=False),
        sa.Column("payu_mandate_id", sa.String(128), nullable=True),
        sa.Column("upi_handle_masked", sa.String(128), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="initiated"),
        sa.Column("max_amount_paise", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("billing_cycle", sa.String(16), nullable=False, server_default="MONTHLY"),
        sa.Column("billing_interval", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("mandate_start_date", sa.String(16), nullable=False),
        sa.Column("mandate_end_date", sa.String(16), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_payment_mandates_user_id", "payment_mandates", ["user_id"])
    op.create_index("ix_payment_mandates_subscription_id", "payment_mandates", ["subscription_id"])
    op.create_index("ix_payment_mandates_payu_txnid", "payment_mandates", ["payu_txnid"], unique=True)
    op.create_index("ix_payment_mandates_payu_mandate_id", "payment_mandates", ["payu_mandate_id"], unique=True)

    op.create_table(
        "payment_transactions",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column(
            "subscription_id",
            sa.String(64),
            sa.ForeignKey("subscriptions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "mandate_id",
            sa.String(64),
            sa.ForeignKey("payment_mandates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("gateway", sa.String(32), nullable=False, server_default="payu"),
        sa.Column("payu_txnid", sa.String(64), nullable=False),
        sa.Column("payu_payment_id", sa.String(128), nullable=True),
        sa.Column("bank_ref_num", sa.String(128), nullable=True),
        sa.Column("amount_paise", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("payment_type", sa.String(32), nullable=False, server_default="initial_charge"),
        sa.Column("status", sa.String(32), nullable=False, server_default="initiated"),
        sa.Column("gateway_response_ref", sa.String(256), nullable=True),
        sa.Column("failure_reason", sa.String(512), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("pre_debit_request_id", sa.String(128), nullable=True),
        sa.Column("pre_debit_notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("transaction_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_payment_transactions_user_id", "payment_transactions", ["user_id"])
    op.create_index("ix_payment_transactions_subscription_id", "payment_transactions", ["subscription_id"])
    op.create_index("ix_payment_transactions_mandate_id", "payment_transactions", ["mandate_id"])
    op.create_index("ix_payment_transactions_payu_txnid", "payment_transactions", ["payu_txnid"], unique=True)
    op.create_index("ix_payment_transactions_payu_payment_id", "payment_transactions", ["payu_payment_id"])
    op.create_index("ix_payment_transactions_idempotency_key", "payment_transactions", ["idempotency_key"], unique=True)

    op.create_table(
        "invoices",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("invoice_number", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("customer_email", sa.String(255), nullable=False),
        sa.Column("customer_name", sa.String(120), nullable=False, server_default=""),
        sa.Column(
            "subscription_id",
            sa.String(64),
            sa.ForeignKey("subscriptions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "transaction_id",
            sa.String(64),
            sa.ForeignKey("payment_transactions.id", ondelete="SET NULL"),
            nullable=True,
            unique=True,
        ),
        sa.Column("plan_code", sa.String(64), nullable=False),
        sa.Column("subtotal_paise", sa.Integer(), nullable=False),
        sa.Column("tax_paise", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_paise", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default="INR"),
        sa.Column("tax_details_json", sa.Text(), nullable=True),
        sa.Column("status", sa.String(32), nullable=False, server_default="paid"),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_invoices_invoice_number", "invoices", ["invoice_number"], unique=True)
    op.create_index("ix_invoices_user_id", "invoices", ["user_id"])
    op.create_index("ix_invoices_subscription_id", "invoices", ["subscription_id"])

    with op.batch_alter_table("webhook_events") as batch_op:
        batch_op.add_column(sa.Column("gateway_reference", sa.String(128), nullable=True))
        batch_op.add_column(sa.Column("signature_valid", sa.Boolean(), nullable=False, server_default=sa.text("true")))
        batch_op.add_column(
            sa.Column(
                "received_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("CURRENT_TIMESTAMP"),
            )
        )
        batch_op.alter_column(
            "processed_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=True,
        )
        batch_op.create_index("ix_webhook_events_gateway_reference", ["gateway_reference"])


def downgrade() -> None:
    with op.batch_alter_table("webhook_events") as batch_op:
        batch_op.drop_index("ix_webhook_events_gateway_reference")
        batch_op.alter_column(
            "processed_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
        )
        batch_op.drop_column("received_at")
        batch_op.drop_column("signature_valid")
        batch_op.drop_column("gateway_reference")

    op.drop_table("invoices")
    op.drop_table("payment_transactions")
    op.drop_table("payment_mandates")

    with op.batch_alter_table("subscriptions") as batch_op:
        batch_op.drop_index("ix_subscriptions_next_billing_at")
        batch_op.drop_column("locked_until")
        batch_op.drop_column("last_retry_at")
        batch_op.drop_column("retry_count")
        batch_op.drop_column("cancelled_at")
        batch_op.drop_column("ended_at")
        batch_op.drop_column("grace_until")
        batch_op.drop_column("next_billing_at")
        batch_op.drop_column("start_date")
        batch_op.drop_column("billing_interval")
        batch_op.drop_column("currency")
        batch_op.drop_column("amount_paise")
        batch_op.alter_column(
            "provider_subscription_id",
            existing_type=sa.String(128),
            nullable=False,
        )

    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("phone")

