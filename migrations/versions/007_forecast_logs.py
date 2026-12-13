"""Demand forecasting columns & demand_forecast_logs table (Phase 4 / P4-1).

Revision ID: 007_forecast_logs
Revises: 006_state_engine
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


revision = '007_forecast_logs'
down_revision = '006_state_engine'
branch_labels = None
depends_on = None


def _pk_type():
    return sa.BigInteger().with_variant(sa.Integer, 'sqlite')


def upgrade():
    with op.batch_alter_table('daily_sku_states', schema=None) as batch_op:
        batch_op.add_column(sa.Column('rolling_7d_velocity', sa.Numeric(12, 4), nullable=True))
        batch_op.add_column(sa.Column('rolling_14d_velocity', sa.Numeric(12, 4), nullable=True))
        batch_op.add_column(sa.Column('censored_daily_velocity', sa.Numeric(12, 4), nullable=True))
        batch_op.add_column(sa.Column('days_until_stockout', sa.Numeric(10, 2), nullable=True))
        batch_op.add_column(sa.Column('forecast_model_used', sa.String(length=32), nullable=True))

    op.create_table(
        'demand_forecast_logs',
        sa.Column('id', _pk_type(), primary_key=True, autoincrement=True),
        sa.Column('store_id', _pk_type(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('product_id', _pk_type(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('forecast_date', sa.Date(), nullable=False),
        sa.Column('horizon_days', sa.Integer(), nullable=False, server_default='7'),
        sa.Column('model_used', sa.String(length=64), nullable=False),
        sa.Column('predicted_demand_qty', sa.Numeric(12, 3), nullable=False),
        sa.Column('actual_demand_qty', sa.Numeric(12, 3), nullable=True),
        sa.Column('absolute_error', sa.Numeric(12, 3), nullable=True),
        sa.Column('ape_percent', sa.Numeric(8, 2), nullable=True),
        sa.Column('naive_baseline_error', sa.Numeric(12, 3), nullable=True),
        sa.Column('evaluated_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index('ix_forecast_logs_store_prod_date', 'demand_forecast_logs', ['store_id', 'product_id', 'forecast_date'], unique=False)

    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        expr = "store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint"
        conn.execute(text('ALTER TABLE "demand_forecast_logs" ENABLE ROW LEVEL SECURITY;'))
        conn.execute(text('ALTER TABLE "demand_forecast_logs" FORCE ROW LEVEL SECURITY;'))
        conn.execute(text('DROP POLICY IF EXISTS sarthi_tenant_isolation ON "demand_forecast_logs";'))
        conn.execute(text(f'CREATE POLICY sarthi_tenant_isolation ON "demand_forecast_logs" USING ({expr}) WITH CHECK ({expr});'))


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        conn.execute(text('DROP POLICY IF EXISTS sarthi_tenant_isolation ON "demand_forecast_logs";'))
        conn.execute(text('ALTER TABLE "demand_forecast_logs" NO FORCE ROW LEVEL SECURITY;'))
        conn.execute(text('ALTER TABLE "demand_forecast_logs" DISABLE ROW LEVEL SECURITY;'))

    op.drop_index('ix_forecast_logs_store_prod_date', table_name='demand_forecast_logs')
    op.drop_table('demand_forecast_logs')

    with op.batch_alter_table('daily_sku_states', schema=None) as batch_op:
        batch_op.drop_column('forecast_model_used')
        batch_op.drop_column('days_until_stockout')
        batch_op.drop_column('censored_daily_velocity')
        batch_op.drop_column('rolling_14d_velocity')
        batch_op.drop_column('rolling_7d_velocity')
