"""Phase 0B production hardening: Numeric(12,*), idempotency_keys, rate_limit_entries,
persistent draft_bills state, store invoice sequence, and audited SALE/opening-stock backfill.

Revision ID: 002_hardening
Revises: 001_baseline
Create Date: 2026-12-12
"""
from decimal import Decimal
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect, text


revision = '002_hardening'
down_revision = '001_baseline'
branch_labels = None
depends_on = None


def _fk_int():
    return sa.BigInteger().with_variant(sa.Integer, 'sqlite')


def upgrade():
    conn = op.get_bind()
    insp = inspect(conn)

    # 1. Widen Numeric(10, 2)/(10, 3) -> Numeric(12, 2)/(12, 3) & align FK widths
    with op.batch_alter_table('products') as batch_op:
        batch_op.alter_column('price', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)
        batch_op.alter_column('cost_price', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=True)

    with op.batch_alter_table('inventory') as batch_op:
        batch_op.alter_column('quantity_on_hand', existing_type=sa.Numeric(10, 3), type_=sa.Numeric(12, 3), existing_nullable=False)
        batch_op.alter_column('low_stock_threshold', existing_type=sa.Numeric(10, 3), type_=sa.Numeric(12, 3), existing_nullable=False)

    with op.batch_alter_table('inventory_movements') as batch_op:
        batch_op.alter_column('quantity', existing_type=sa.Numeric(10, 3), type_=sa.Numeric(12, 3), existing_nullable=False)
        batch_op.alter_column('previous_stock', existing_type=sa.Numeric(10, 3), type_=sa.Numeric(12, 3), existing_nullable=False)
        batch_op.alter_column('new_stock', existing_type=sa.Numeric(10, 3), type_=sa.Numeric(12, 3), existing_nullable=False)

    with op.batch_alter_table('inventory_adjustments') as batch_op:
        batch_op.alter_column('quantity_delta', existing_type=sa.Numeric(10, 3), type_=sa.Numeric(12, 3), existing_nullable=False)

    with op.batch_alter_table('transactions') as batch_op:
        batch_op.alter_column('total', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)

    with op.batch_alter_table('transaction_items') as batch_op:
        batch_op.alter_column('quantity', existing_type=sa.Numeric(10, 3), type_=sa.Numeric(12, 3), existing_nullable=False)
        batch_op.alter_column('unit_price', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)
        batch_op.alter_column('line_total', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)

    with op.batch_alter_table('transaction_adjustments') as batch_op:
        batch_op.alter_column('amount_delta', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)

    with op.batch_alter_table('khata_entries') as batch_op:
        batch_op.alter_column('amount', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)

    with op.batch_alter_table('price_change_log') as batch_op:
        batch_op.alter_column('old_price', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)
        batch_op.alter_column('new_price', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)

    # 2. Harden draft_bills (BigInteger FKs, Numeric(12,2), persistent cart/disambiguation state, updated_at)
    draft_cols = {c['name'] for c in insp.get_columns('draft_bills')}
    with op.batch_alter_table('draft_bills') as batch_op:
        batch_op.alter_column('store_id', existing_type=sa.Integer(), type_=_fk_int(), existing_nullable=False)
        batch_op.alter_column('customer_id', existing_type=sa.Integer(), type_=_fk_int(), existing_nullable=True)
        batch_op.alter_column('subtotal', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)
        batch_op.alter_column('total', existing_type=sa.Numeric(10, 2), type_=sa.Numeric(12, 2), existing_nullable=False)
        if 'disambiguation_state' not in draft_cols:
            batch_op.add_column(sa.Column('disambiguation_state', sa.Text(), nullable=True))
        if 'session_context' not in draft_cols:
            batch_op.add_column(sa.Column('session_context', sa.Text(), nullable=True))
        if 'updated_at' not in draft_cols:
            batch_op.add_column(sa.Column('updated_at', sa.DateTime(), nullable=True, server_default=sa.func.now()))

    # 3. Align chat_sessions reference columns to BigInteger
    with op.batch_alter_table('chat_sessions') as batch_op:
        batch_op.alter_column('last_referenced_customer_id', existing_type=sa.Integer(), type_=_fk_int(), existing_nullable=True)
        batch_op.alter_column('last_referenced_product_id', existing_type=sa.Integer(), type_=_fk_int(), existing_nullable=True)

    # 4. Add atomic daily invoice sequence columns on stores
    store_cols = {c['name'] for c in insp.get_columns('stores')}
    with op.batch_alter_table('stores') as batch_op:
        if 'daily_invoice_seq' not in store_cols:
            batch_op.add_column(sa.Column('daily_invoice_seq', sa.Integer(), nullable=False, server_default='0'))
        if 'daily_invoice_date' not in store_cols:
            batch_op.add_column(sa.Column('daily_invoice_date', sa.String(length=10), nullable=True))

    # 5. Create idempotency_keys table
    if not insp.has_table('idempotency_keys'):
        op.create_table(
            'idempotency_keys',
            sa.Column('id', _fk_int(), primary_key=True, autoincrement=True),
            sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
            sa.Column('idempotency_key', sa.String(length=128), nullable=False),
            sa.Column('endpoint', sa.String(length=128), nullable=False),
            sa.Column('request_hash', sa.String(length=64), nullable=False),
            sa.Column('response_status', sa.Integer(), nullable=False),
            sa.Column('response_body', sa.Text(), nullable=False),
            sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column('expires_at', sa.DateTime(), nullable=False),
            sa.UniqueConstraint('store_id', 'idempotency_key', name='uq_idempotency_store_key'),
        )
        op.create_index('ix_idempotency_expires', 'idempotency_keys', ['expires_at'])

    # 6. Create rate_limit_entries table (DB-backed login throttle)
    if not insp.has_table('rate_limit_entries'):
        op.create_table(
            'rate_limit_entries',
            sa.Column('id', _fk_int(), primary_key=True, autoincrement=True),
            sa.Column('bucket_key', sa.String(length=160), unique=True, nullable=False),
            sa.Column('window_start', sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column('attempt_count', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('locked_until', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )

    # 7. Audited one-off backfill for inventory_movements:
    #    (a) Flip historical positive SALE quantities to negative
    conn.execute(
        text("UPDATE inventory_movements SET quantity = -quantity WHERE movement_type = 'SALE' AND quantity > 0")
    )

    #    (b) Insert an audited reconciliation ADJUSTMENT row for any SKU whose SUM(movements) != quantity_on_hand
    rows = conn.execute(
        text(
            "SELECT p.store_id, p.product_id, i.quantity_on_hand, "
            "COALESCE((SELECT SUM(m.quantity) FROM inventory_movements m WHERE m.product_id = p.product_id), 0) AS ledger_sum "
            "FROM products p JOIN inventory i ON i.product_id = p.product_id"
        )
    ).fetchall()

    for store_id, product_id, qty_on_hand, ledger_sum in rows:
        on_hand_dec = Decimal(str(qty_on_hand or 0))
        ledger_dec = Decimal(str(ledger_sum or 0))
        diff = (on_hand_dec - ledger_dec).quantize(Decimal('0.001'))
        if diff != Decimal('0.000'):
            conn.execute(
                text(
                    "INSERT INTO inventory_movements "
                    "(store_id, product_id, movement_type, quantity, previous_stock, new_stock, reason, created_at) "
                    "VALUES (:store_id, :product_id, 'ADJUSTMENT', :qty, :prev_s, :new_s, :reason, CURRENT_TIMESTAMP)"
                ),
                {
                    "store_id": store_id,
                    "product_id": product_id,
                    "qty": str(diff),
                    "prev_s": str(ledger_dec.quantize(Decimal('0.001'))),
                    "new_s": str(on_hand_dec.quantize(Decimal('0.001'))),
                    "reason": "P0B-002 baseline ledger reconciliation backfill",
                },
            )


def downgrade():
    conn = op.get_bind()
    insp = inspect(conn)

    # Revert audited backfill movements inserted by this migration
    conn.execute(
        text("DELETE FROM inventory_movements WHERE reason = 'P0B-002 baseline ledger reconciliation backfill'")
    )
    conn.execute(
        text("UPDATE inventory_movements SET quantity = -quantity WHERE movement_type = 'SALE' AND quantity < 0")
    )

    if insp.has_table('rate_limit_entries'):
        op.drop_table('rate_limit_entries')

    if insp.has_table('idempotency_keys'):
        op.drop_index('ix_idempotency_expires', table_name='idempotency_keys')
        op.drop_table('idempotency_keys')

    store_cols = {c['name'] for c in insp.get_columns('stores')}
    with op.batch_alter_table('stores') as batch_op:
        if 'daily_invoice_date' in store_cols:
            batch_op.drop_column('daily_invoice_date')
        if 'daily_invoice_seq' in store_cols:
            batch_op.drop_column('daily_invoice_seq')

    with op.batch_alter_table('chat_sessions') as batch_op:
        batch_op.alter_column('last_referenced_customer_id', existing_type=_fk_int(), type_=sa.Integer(), existing_nullable=True)
        batch_op.alter_column('last_referenced_product_id', existing_type=_fk_int(), type_=sa.Integer(), existing_nullable=True)

    draft_cols = {c['name'] for c in insp.get_columns('draft_bills')}
    with op.batch_alter_table('draft_bills') as batch_op:
        if 'updated_at' in draft_cols:
            batch_op.drop_column('updated_at')
        if 'session_context' in draft_cols:
            batch_op.drop_column('session_context')
        if 'disambiguation_state' in draft_cols:
            batch_op.drop_column('disambiguation_state')
        batch_op.alter_column('total', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)
        batch_op.alter_column('subtotal', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)
        batch_op.alter_column('customer_id', existing_type=_fk_int(), type_=sa.Integer(), existing_nullable=True)
        batch_op.alter_column('store_id', existing_type=_fk_int(), type_=sa.Integer(), existing_nullable=False)

    with op.batch_alter_table('price_change_log') as batch_op:
        batch_op.alter_column('old_price', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)
        batch_op.alter_column('new_price', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)

    with op.batch_alter_table('khata_entries') as batch_op:
        batch_op.alter_column('amount', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)

    with op.batch_alter_table('transaction_adjustments') as batch_op:
        batch_op.alter_column('amount_delta', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)

    with op.batch_alter_table('transaction_items') as batch_op:
        batch_op.alter_column('quantity', existing_type=sa.Numeric(12, 3), type_=sa.Numeric(10, 3), existing_nullable=False)
        batch_op.alter_column('unit_price', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)
        batch_op.alter_column('line_total', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)

    with op.batch_alter_table('transactions') as batch_op:
        batch_op.alter_column('total', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)

    with op.batch_alter_table('inventory_adjustments') as batch_op:
        batch_op.alter_column('quantity_delta', existing_type=sa.Numeric(12, 3), type_=sa.Numeric(10, 3), existing_nullable=False)

    with op.batch_alter_table('inventory_movements') as batch_op:
        batch_op.alter_column('quantity', existing_type=sa.Numeric(12, 3), type_=sa.Numeric(10, 3), existing_nullable=False)
        batch_op.alter_column('previous_stock', existing_type=sa.Numeric(12, 3), type_=sa.Numeric(10, 3), existing_nullable=False)
        batch_op.alter_column('new_stock', existing_type=sa.Numeric(12, 3), type_=sa.Numeric(10, 3), existing_nullable=False)

    with op.batch_alter_table('inventory') as batch_op:
        batch_op.alter_column('quantity_on_hand', existing_type=sa.Numeric(12, 3), type_=sa.Numeric(10, 3), existing_nullable=False)
        batch_op.alter_column('low_stock_threshold', existing_type=sa.Numeric(12, 3), type_=sa.Numeric(10, 3), existing_nullable=False)

    with op.batch_alter_table('products') as batch_op:
        batch_op.alter_column('price', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=False)
        batch_op.alter_column('cost_price', existing_type=sa.Numeric(12, 2), type_=sa.Numeric(10, 2), existing_nullable=True)
