"""Create procurement tables: suppliers, supplier_products, purchase_orders, purchase_order_items (Phase 6 / P6-1).

Revision ID: 009_procurement
Revises: 008_decisions
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


revision = '009_procurement'
down_revision = '008_decisions'
branch_labels = None
depends_on = None

_RLS_TABLES = ('suppliers', 'supplier_products', 'purchase_orders', 'purchase_order_items')


def _pk_type():
    return sa.BigInteger().with_variant(sa.Integer, 'sqlite')


def upgrade():
    op.create_table(
        'suppliers',
        sa.Column('id', _pk_type(), primary_key=True, autoincrement=True),
        sa.Column('store_id', _pk_type(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('phone_whatsapp', sa.String(length=32), nullable=True),
        sa.Column('ondc_seller_id', sa.String(length=128), nullable=True),
        sa.Column('default_lead_time_days', sa.Integer(), nullable=False, server_default='2'),
        sa.Column('min_order_value_inr', sa.Numeric(12, 2), nullable=False, server_default='0'),
        sa.Column('delivery_fee_inr', sa.Numeric(12, 2), nullable=False, server_default='0'),
        sa.Column('on_time_delivery_rate', sa.Numeric(5, 2), nullable=False, server_default='85.00'),
        sa.Column('fulfillment_rate', sa.Numeric(5, 2), nullable=False, server_default='90.00'),
        sa.Column('price_stability_score', sa.Numeric(5, 2), nullable=False, server_default='90.00'),
        sa.Column('composite_reliability_score', sa.Numeric(5, 2), nullable=False, server_default='88.00'),
        sa.Column('total_orders_completed', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_suppliers_store_active', 'suppliers', ['store_id', 'is_active'], unique=False)

    op.create_table(
        'supplier_products',
        sa.Column('id', _pk_type(), primary_key=True, autoincrement=True),
        sa.Column('store_id', _pk_type(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('supplier_id', _pk_type(), sa.ForeignKey('suppliers.id'), nullable=False),
        sa.Column('product_id', _pk_type(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('quoted_unit_cost', sa.Numeric(12, 2), nullable=False),
        sa.Column('moq_qty', sa.Numeric(12, 3), nullable=False, server_default='1.000'),
        sa.Column('pack_size_multiple', sa.Numeric(12, 3), nullable=False, server_default='1.000'),
        sa.Column('lead_time_days', sa.Integer(), nullable=False, server_default='2'),
        sa.Column('last_purchased_at', sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint('store_id', 'supplier_id', 'product_id', name='uq_supplier_product'),
    )
    op.create_index('ix_supplier_products_lookup', 'supplier_products', ['store_id', 'product_id'], unique=False)

    op.create_table(
        'purchase_orders',
        sa.Column('id', _pk_type(), primary_key=True, autoincrement=True),
        sa.Column('store_id', _pk_type(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('supplier_id', _pk_type(), sa.ForeignKey('suppliers.id'), nullable=True),
        sa.Column('po_number', sa.String(length=64), nullable=False),
        sa.Column('status', sa.String(length=32), nullable=False, server_default='DRAFT'),
        sa.Column('budget_cap_inr', sa.Numeric(12, 2), nullable=True),
        sa.Column('total_estimated_inr', sa.Numeric(12, 2), nullable=False, server_default='0'),
        sa.Column('delivery_fee_inr', sa.Numeric(12, 2), nullable=False, server_default='0'),
        sa.Column('total_received_inr', sa.Numeric(12, 2), nullable=False, server_default='0'),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_by_user_id', _pk_type(), sa.ForeignKey('users.user_id'), nullable=True),
        sa.Column('approved_by_user_id', _pk_type(), sa.ForeignKey('users.user_id'), nullable=True),
        sa.Column('approved_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('dispatched_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('store_id', 'po_number', name='uq_po_store_number'),
    )
    op.create_index('ix_po_store_status_created', 'purchase_orders', ['store_id', 'status', 'created_at'], unique=False)

    op.create_table(
        'purchase_order_items',
        sa.Column('id', _pk_type(), primary_key=True, autoincrement=True),
        sa.Column('store_id', _pk_type(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('po_id', _pk_type(), sa.ForeignKey('purchase_orders.id'), nullable=False),
        sa.Column('product_id', _pk_type(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('ordered_qty', sa.Numeric(12, 3), nullable=False),
        sa.Column('received_qty', sa.Numeric(12, 3), nullable=False, server_default='0'),
        sa.Column('quoted_unit_cost', sa.Numeric(12, 2), nullable=False),
        sa.Column('actual_unit_cost', sa.Numeric(12, 2), nullable=True),
        sa.Column('line_total_inr', sa.Numeric(12, 2), nullable=False),
        sa.Column('reason_text', sa.Text(), nullable=True),
    )
    op.create_index('ix_po_items_po', 'purchase_order_items', ['po_id', 'product_id'], unique=False)

    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        expr = "store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint"
        for tbl in _RLS_TABLES:
            conn.execute(text(f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY;'))
            conn.execute(text(f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY;'))
            conn.execute(text(f'DROP POLICY IF EXISTS sarthi_tenant_isolation ON "{tbl}";'))
            conn.execute(text(f'CREATE POLICY sarthi_tenant_isolation ON "{tbl}" USING ({expr}) WITH CHECK ({expr});'))


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        for tbl in reversed(_RLS_TABLES):
            conn.execute(text(f'DROP POLICY IF EXISTS sarthi_tenant_isolation ON "{tbl}";'))
            conn.execute(text(f'ALTER TABLE "{tbl}" NO FORCE ROW LEVEL SECURITY;'))
            conn.execute(text(f'ALTER TABLE "{tbl}" DISABLE ROW LEVEL SECURITY;'))

    op.drop_index('ix_po_items_po', table_name='purchase_order_items')
    op.drop_table('purchase_order_items')
    op.drop_index('ix_po_store_status_created', table_name='purchase_orders')
    op.drop_table('purchase_orders')
    op.drop_index('ix_supplier_products_lookup', table_name='supplier_products')
    op.drop_table('supplier_products')
    op.drop_index('ix_suppliers_store_active', table_name='suppliers')
    op.drop_table('suppliers')
