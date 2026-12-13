"""Data Health Foundation tables & audit columns: lost_sales, margin_alerts, movement cost, price change types (Phase 2 / P2-1).

Revision ID: 005_data_health
Revises: 004_voice_khata
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


revision = '005_data_health'
down_revision = '004_voice_khata'
branch_labels = None
depends_on = None


def _pk_type():
    return sa.BigInteger().with_variant(sa.Integer, 'sqlite')


def upgrade():
    op.create_table(
        'lost_sales',
        sa.Column('id', _pk_type(), primary_key=True, autoincrement=True),
        sa.Column('store_id', _pk_type(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('product_id', _pk_type(), sa.ForeignKey('products.product_id'), nullable=True),
        sa.Column('raw_spoken_name', sa.String(length=255), nullable=False),
        sa.Column('requested_qty', sa.Numeric(12, 3), nullable=False, server_default='1.000'),
        sa.Column('estimated_lost_revenue', sa.Numeric(12, 2), nullable=False, server_default='0.00'),
        sa.Column('source', sa.String(length=20), nullable=False, server_default='touch'),
        sa.Column('reported_by_user_id', _pk_type(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_lost_sales_store_product_date', 'lost_sales', ['store_id', 'product_id', 'created_at'], unique=False)

    op.create_table(
        'margin_alerts',
        sa.Column('id', _pk_type(), primary_key=True, autoincrement=True),
        sa.Column('store_id', _pk_type(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('product_id', _pk_type(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('old_cost_price', sa.Numeric(12, 2), nullable=True),
        sa.Column('new_cost_price', sa.Numeric(12, 2), nullable=False),
        sa.Column('selling_price', sa.Numeric(12, 2), nullable=False),
        sa.Column('old_margin_pct', sa.Numeric(6, 2), nullable=True),
        sa.Column('new_margin_pct', sa.Numeric(6, 2), nullable=False),
        sa.Column('suggested_selling_price', sa.Numeric(12, 2), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='OPEN'),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_margin_alerts_store_status', 'margin_alerts', ['store_id', 'status', 'created_at'], unique=False)

    with op.batch_alter_table('inventory_movements', schema=None) as batch_op:
        batch_op.add_column(sa.Column('unit_cost_price', sa.Numeric(12, 2), nullable=True))
        batch_op.add_column(sa.Column('supplier_name', sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column('source', sa.String(length=20), nullable=True))

    with op.batch_alter_table('price_change_log', schema=None) as batch_op:
        batch_op.add_column(sa.Column('change_type', sa.String(length=20), nullable=False, server_default='SELLING'))
        batch_op.add_column(sa.Column('cost_price_old', sa.Numeric(12, 2), nullable=True))
        batch_op.add_column(sa.Column('cost_price_new', sa.Numeric(12, 2), nullable=True))

    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        expr = "store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint"
        for tbl in ('lost_sales', 'margin_alerts'):
            conn.execute(text(f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY;'))
            conn.execute(text(f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY;'))
            conn.execute(text(f'DROP POLICY IF EXISTS sarthi_tenant_isolation ON "{tbl}";'))
            conn.execute(text(f'CREATE POLICY sarthi_tenant_isolation ON "{tbl}" USING ({expr}) WITH CHECK ({expr});'))


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        for tbl in ('margin_alerts', 'lost_sales'):
            conn.execute(text(f'DROP POLICY IF EXISTS sarthi_tenant_isolation ON "{tbl}";'))
            conn.execute(text(f'ALTER TABLE "{tbl}" NO FORCE ROW LEVEL SECURITY;'))
            conn.execute(text(f'ALTER TABLE "{tbl}" DISABLE ROW LEVEL SECURITY;'))

    with op.batch_alter_table('price_change_log', schema=None) as batch_op:
        batch_op.drop_column('cost_price_new')
        batch_op.drop_column('cost_price_old')
        batch_op.drop_column('change_type')

    with op.batch_alter_table('inventory_movements', schema=None) as batch_op:
        batch_op.drop_column('source')
        batch_op.drop_column('supplier_name')
        batch_op.drop_column('unit_cost_price')

    op.drop_index('ix_margin_alerts_store_status', table_name='margin_alerts')
    op.drop_table('margin_alerts')
    op.drop_index('ix_lost_sales_store_product_date', table_name='lost_sales')
    op.drop_table('lost_sales')
