"""Create copilot_recommendations table for Morning Briefing & XAI decisions (Phase 5 / P5-4).

Revision ID: 008_decisions
Revises: 007_forecast_logs
Create Date: 2026-12-13
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import text


revision = '008_decisions'
down_revision = '007_forecast_logs'
branch_labels = None
depends_on = None


def _pk_type():
    return sa.BigInteger().with_variant(sa.Integer, 'sqlite')


def upgrade():
    op.create_table(
        'copilot_recommendations',
        sa.Column('id', _pk_type(), primary_key=True, autoincrement=True),
        sa.Column('store_id', _pk_type(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('product_id', _pk_type(), sa.ForeignKey('products.product_id'), nullable=True),
        sa.Column('customer_id', _pk_type(), sa.ForeignKey('customers.customer_id'), nullable=True),
        sa.Column('briefing_date', sa.Date(), nullable=False),
        sa.Column('action_type', sa.String(length=32), nullable=False),
        sa.Column('priority_rank', sa.Integer(), nullable=False),
        sa.Column('recommended_qty', sa.Numeric(12, 3), nullable=True),
        sa.Column('rupee_impact', sa.Numeric(12, 2), nullable=False, server_default='0'),
        sa.Column('explanation_context', sa.JSON(), nullable=False),
        sa.Column('explanation_text', sa.Text(), nullable=False),
        sa.Column('merchant_action', sa.String(length=20), nullable=False, server_default='SHOWN'),
        sa.Column('acted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('ix_copilot_rec_store_date', 'copilot_recommendations', ['store_id', 'briefing_date'], unique=False)

    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        expr = "store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint"
        conn.execute(text('ALTER TABLE "copilot_recommendations" ENABLE ROW LEVEL SECURITY;'))
        conn.execute(text('ALTER TABLE "copilot_recommendations" FORCE ROW LEVEL SECURITY;'))
        conn.execute(text('DROP POLICY IF EXISTS sarthi_tenant_isolation ON "copilot_recommendations";'))
        conn.execute(text(f'CREATE POLICY sarthi_tenant_isolation ON "copilot_recommendations" USING ({expr}) WITH CHECK ({expr});'))


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name == 'postgresql':
        conn.execute(text('DROP POLICY IF EXISTS sarthi_tenant_isolation ON "copilot_recommendations";'))
        conn.execute(text('ALTER TABLE "copilot_recommendations" NO FORCE ROW LEVEL SECURITY;'))
        conn.execute(text('ALTER TABLE "copilot_recommendations" DISABLE ROW LEVEL SECURITY;'))

    op.drop_index('ix_copilot_rec_store_date', table_name='copilot_recommendations')
    op.drop_table('copilot_recommendations')
