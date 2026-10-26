"""Add action chatbot tables: chat_sessions, chat_turns, chat_action_log, price_change_log, draft_bill_undo_log

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-10-11

"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = 'b2c3d4e5f6a7'
down_revision = 'a1b2c3d4e5f6'
branch_labels = None
depends_on = None

def upgrade():
    # 1. chat_sessions
    op.create_table(
        'chat_sessions',
        sa.Column('session_id', sa.String(length=64), primary_key=True),
        sa.Column('store_id', sa.BigInteger(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('user_id', sa.BigInteger(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('language', sa.String(length=10), server_default='hi', nullable=False),
        sa.Column('state', sa.String(length=20), server_default='idle', nullable=False),
        sa.Column('pending_id', sa.String(length=64), nullable=True, unique=True),
        sa.Column('pending_tool', sa.String(length=50), nullable=True),
        sa.Column('pending_params', sa.Text(), nullable=True),
        sa.Column('pending_reply', sa.Text(), nullable=True),
        sa.Column('pending_expires_at', sa.DateTime(), nullable=True),
        sa.Column('active_draft_bill_id', sa.String(length=64), nullable=True),
        sa.Column('last_referenced_customer_id', sa.Integer(), nullable=True),
        sa.Column('last_referenced_product_id', sa.Integer(), nullable=True),
        sa.Column('history_json', sa.Text(), server_default='[]', nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "state IN ('idle','awaiting_confirm','awaiting_clarification','executing')",
            name='ck_chat_sessions_state'
        )
    )
    op.create_index('idx_chat_sessions_store', 'chat_sessions', ['store_id'])
    op.create_index('idx_chat_sessions_user_store', 'chat_sessions', ['user_id', 'store_id'])

    # 2. chat_turns
    op.create_table(
        'chat_turns',
        sa.Column('turn_id', sa.String(length=64), primary_key=True),
        sa.Column('session_id', sa.String(length=64), sa.ForeignKey('chat_sessions.session_id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_message', sa.Text(), nullable=False),
        sa.Column('bot_reply', sa.Text(), nullable=False),
        sa.Column('source', sa.String(length=20), server_default='text', nullable=False),
        sa.Column('turn_status', sa.String(length=20), server_default='ok', nullable=False),
        sa.Column('tool_calls_json', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "source IN ('text','voice','chotu_wake','api','button')",
            name='ck_chat_turns_source'
        ),
        sa.CheckConstraint(
            "turn_status IN ('ok','proposed','executed','cancelled','failed','degraded')",
            name='ck_chat_turns_status'
        )
    )
    op.create_index('idx_chat_turns_session', 'chat_turns', ['session_id'])

    # 3. chat_action_log
    op.create_table(
        'chat_action_log',
        sa.Column('log_id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('action_key', sa.String(length=128), unique=True, nullable=False),
        sa.Column('turn_id', sa.String(length=64), nullable=False),
        sa.Column('session_id', sa.String(length=64), sa.ForeignKey('chat_sessions.session_id', ondelete='CASCADE'), nullable=False),
        sa.Column('store_id', sa.BigInteger(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('tool_name', sa.String(length=50), nullable=False),
        sa.Column('params_json', sa.Text(), nullable=True),
        sa.Column('result_json', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "status IN ('started','success','failed')",
            name='ck_chat_action_log_status'
        )
    )
    op.create_index('idx_chat_action_log_store', 'chat_action_log', ['store_id'])
    op.create_index('idx_chat_action_log_session', 'chat_action_log', ['session_id'])
    op.create_index('idx_chat_action_log_turn', 'chat_action_log', ['turn_id'])

    # 4. price_change_log
    op.create_table(
        'price_change_log',
        sa.Column('id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('store_id', sa.BigInteger(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('product_id', sa.BigInteger(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('old_price', sa.Numeric(10, 2), nullable=False),
        sa.Column('new_price', sa.Numeric(10, 2), nullable=False),
        sa.Column('changed_by_user_id', sa.BigInteger(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False)
    )
    op.create_index('idx_price_change_store', 'price_change_log', ['store_id'])
    op.create_index('idx_price_change_product', 'price_change_log', ['product_id'])

    # 5. draft_bill_undo_log
    op.create_table(
        'draft_bill_undo_log',
        sa.Column('log_id', sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column('turn_id', sa.String(length=64), nullable=False),
        sa.Column('draft_bill_id', sa.String(length=64), sa.ForeignKey('draft_bills.draft_bill_id', ondelete='CASCADE'), nullable=False),
        sa.Column('store_id', sa.BigInteger(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('action_label', sa.String(length=100), nullable=False),
        sa.Column('line_items_json', sa.Text(), nullable=False),
        sa.Column('after_hash', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False)
    )
    op.create_index('idx_draft_undo_draft', 'draft_bill_undo_log', ['draft_bill_id'])
    op.create_index('idx_draft_undo_turn', 'draft_bill_undo_log', ['turn_id'])

def downgrade():
    op.drop_table('draft_bill_undo_log')
    op.drop_table('price_change_log')
    op.drop_table('chat_action_log')
    op.drop_table('chat_turns')
    op.drop_table('chat_sessions')
