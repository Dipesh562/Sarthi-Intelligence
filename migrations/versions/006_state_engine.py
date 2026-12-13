"""Business State Engine: daily_sku_states snapshot table with Postgres RLS (Phase 3 / P3-2).

Revision ID: 006_state_engine
Revises: 005_data_health
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


revision = '006_state_engine'
down_revision = '005_data_health'
branch_labels = None
depends_on = None


def _pk_type():
    return sa.BigInteger().with_variant(sa.Integer, 'sqlite')


def upgrade():
    op.create_table(
        'daily_sku_states',
        sa.Column('id', _pk_type(), primary_key=True, autoincrement=True),
        sa.Column('store_id', _pk_type(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('product_id', _pk_type(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('snapshot_date', sa.Date(), nullable=False),
        sa.Column('opening_stock', sa.Numeric(12, 3), nullable=False, server_default='0.000'),
        sa.Column('units_sold', sa.Numeric(12, 3), nullable=False, server_default='0.000'),
        sa.Column('units_received', sa.Numeric(12, 3), nullable=False, server_default='0.000'),
        sa.Column('lost_sales_qty', sa.Numeric(12, 3), nullable=False, server_default='0.000'),
        sa.Column('closing_stock', sa.Numeric(12, 3), nullable=False, server_default='0.000'),
        sa.Column('was_out_of_stock', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('unit_cost_price', sa.Numeric(12, 2), nullable=True),
        sa.Column('unit_selling_price', sa.Numeric(12, 2), nullable=True),
        sa.Column('trapped_capital_amount', sa.Numeric(12, 2), nullable=False, server_default='0.00'),
        sa.Column('computed_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('store_id', 'product_id', 'snapshot_date', name='uq_daily_sku_state'),
    )
    op.create_index('ix_daily_sku_state_lookup', 'daily_sku_states', ['store_id', 'snapshot_date', 'product_id'], unique=False)

    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        expr = "store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint"
        conn.execute(text('ALTER TABLE "daily_sku_states" ENABLE ROW LEVEL SECURITY;'))
        conn.execute(text('ALTER TABLE "daily_sku_states" FORCE ROW LEVEL SECURITY;'))
        conn.execute(text('DROP POLICY IF EXISTS sarthi_tenant_isolation ON "daily_sku_states";'))
        conn.execute(text(f'CREATE POLICY sarthi_tenant_isolation ON "daily_sku_states" USING ({expr}) WITH CHECK ({expr});'))


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        conn.execute(text('DROP POLICY IF EXISTS sarthi_tenant_isolation ON "daily_sku_states";'))
        conn.execute(text('ALTER TABLE "daily_sku_states" NO FORCE ROW LEVEL SECURITY;'))
        conn.execute(text('ALTER TABLE "daily_sku_states" DISABLE ROW LEVEL SECURITY;'))

    op.drop_index('ix_daily_sku_state_lookup', table_name='daily_sku_states')
    op.drop_table('daily_sku_states')
