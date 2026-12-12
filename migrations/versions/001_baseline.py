"""Baseline schema for all 23 pre-hardening Vyapar Saarthi tables.

Revision ID: 001_baseline
Revises: None
Create Date: 2026-12-12

For pre-existing databases created via db.create_all(), stamp this revision
before running `flask db upgrade`:
    flask db stamp 001_baseline
    flask db upgrade
"""
from alembic import op
import sqlalchemy as sa


revision = '001_baseline'
down_revision = None
branch_labels = None
depends_on = None


def _pk_col(name='id'):
    return sa.Column(name, sa.BigInteger().with_variant(sa.Integer, 'sqlite'), primary_key=True, autoincrement=True)


def _fk_int():
    return sa.BigInteger().with_variant(sa.Integer, 'sqlite')


def upgrade():
    op.create_table(
        'stores',
        _pk_col('store_id'),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('owner_user_id', _fk_int(), sa.ForeignKey('users.user_id', use_alter=True, name='fk_stores_owner'), nullable=True),
        sa.Column('address', sa.String(length=255), nullable=True),
        sa.Column('phone', sa.String(length=20), nullable=True),
        sa.Column('gstin', sa.String(length=20), nullable=True),
        sa.Column('language_pref', sa.String(length=20), nullable=False, server_default='hi-en'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        'users',
        _pk_col('user_id'),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('role', sa.Enum('owner', 'helper', name='user_roles'), nullable=False),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('phone', sa.String(length=20), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('store_id', 'phone', name='uq_users_store_phone'),
    )

    op.create_table(
        'owner_stores',
        _pk_col('id'),
        sa.Column('owner_id', _fk_int(), sa.ForeignKey('users.user_id', ondelete='CASCADE'), nullable=False),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id', ondelete='CASCADE'), nullable=False),
        sa.Column('is_primary', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('added_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('owner_id', 'store_id', name='uq_owner_stores'),
    )
    op.create_index('idx_owner_stores_owner', 'owner_stores', ['owner_id'])

    op.create_table(
        'products',
        _pk_col('product_id'),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('normalized_name', sa.String(length=150), nullable=False),
        sa.Column('unit', sa.String(length=20), nullable=False),
        sa.Column('price', sa.Numeric(10, 2), nullable=False),
        sa.Column('category', sa.String(length=100), nullable=True),
        sa.Column('brand', sa.String(length=100), nullable=True),
        sa.Column('cost_price', sa.Numeric(10, 2), nullable=True),
        sa.Column('sku', sa.String(length=100), nullable=True),
        sa.Column('barcode', sa.String(length=100), nullable=True),
        sa.Column('image_url', sa.String(length=500), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('store_id', 'sku', name='uq_products_store_sku'),
    )
    op.create_index('idx_products_store_normalized', 'products', ['store_id', 'normalized_name'])
    op.create_index('idx_products_store_category', 'products', ['store_id', 'category'])

    op.create_table(
        'inventory',
        sa.Column('product_id', _fk_int(), sa.ForeignKey('products.product_id'), primary_key=True),
        sa.Column('quantity_on_hand', sa.Numeric(10, 3), nullable=False, server_default='0'),
        sa.Column('low_stock_threshold', sa.Numeric(10, 3), nullable=False, server_default='0'),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        'inventory_movements',
        _pk_col('movement_id'),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('product_id', _fk_int(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('movement_type', sa.String(length=50), nullable=False),
        sa.Column('quantity', sa.Numeric(10, 3), nullable=False),
        sa.Column('previous_stock', sa.Numeric(10, 3), nullable=False),
        sa.Column('new_stock', sa.Numeric(10, 3), nullable=False),
        sa.Column('reason', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        'inventory_adjustments',
        _pk_col('adjustment_id'),
        sa.Column('product_id', _fk_int(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('quantity_delta', sa.Numeric(10, 3), nullable=False),
        sa.Column('reason', sa.String(length=255), nullable=False),
        sa.Column('adjusted_by_user_id', _fk_int(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        'customers',
        _pk_col('customer_id'),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('name', sa.String(length=150), nullable=False),
        sa.Column('phone', sa.String(length=20), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_customers_store_name', 'customers', ['store_id', 'name'])
    op.create_index('idx_customers_store_phone', 'customers', ['store_id', 'phone'])

    op.create_table(
        'transactions',
        _pk_col('txn_id'),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('customer_id', _fk_int(), sa.ForeignKey('customers.customer_id'), nullable=True),
        sa.Column('total', sa.Numeric(10, 2), nullable=False),
        sa.Column('payment_status', sa.Enum('paid', 'udhaar', name='txn_payment_status'), nullable=False),
        sa.Column('invoice_number', sa.String(length=50), nullable=False),
        sa.Column('created_by_user_id', _fk_int(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('voided_at', sa.DateTime(), nullable=True),
        sa.Column('void_reason', sa.String(length=255), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint('store_id', 'invoice_number', name='uq_txn_store_invoice'),
    )
    op.create_index('idx_txn_store_created', 'transactions', ['store_id', 'created_at'])

    op.create_table(
        'transaction_items',
        _pk_col('txn_item_id'),
        sa.Column('txn_id', _fk_int(), sa.ForeignKey('transactions.txn_id'), nullable=False),
        sa.Column('product_id', _fk_int(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('quantity', sa.Numeric(10, 3), nullable=False),
        sa.Column('unit_price', sa.Numeric(10, 2), nullable=False),
        sa.Column('line_total', sa.Numeric(10, 2), nullable=False),
    )
    op.create_index('idx_ti_txn', 'transaction_items', ['txn_id'])

    op.create_table(
        'transaction_adjustments',
        _pk_col('adjustment_id'),
        sa.Column('original_txn_id', _fk_int(), sa.ForeignKey('transactions.txn_id'), nullable=False),
        sa.Column('adjustment_type', sa.Enum('void', 'item_correction', 'refund', name='txn_adj_type'), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=False),
        sa.Column('amount_delta', sa.Numeric(10, 2), nullable=False),
        sa.Column('adjusted_by_user_id', _fk_int(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        'khata_entries',
        _pk_col('entry_id'),
        sa.Column('customer_id', _fk_int(), sa.ForeignKey('customers.customer_id'), nullable=False),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('txn_id', _fk_int(), sa.ForeignKey('transactions.txn_id'), nullable=True),
        sa.Column('amount', sa.Numeric(10, 2), nullable=False),
        sa.Column('type', sa.Enum('credit', 'payment', name='khata_entry_type'), nullable=False),
        sa.Column('recorded_by_user_id', _fk_int(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_khata_customer', 'khata_entries', ['customer_id', 'created_at'])

    op.create_table(
        'voice_sessions',
        sa.Column('session_id', sa.String(length=36), primary_key=True),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('user_id', _fk_int(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('transcript', sa.Text(), nullable=False),
        sa.Column('resolved_intent', sa.String(length=50), nullable=True),
        sa.Column('confidence_score', sa.Numeric(4, 3), nullable=True),
        sa.Column('needed_clarification', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('linked_txn_id', _fk_int(), sa.ForeignKey('transactions.txn_id'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_vs_store_created', 'voice_sessions', ['store_id', 'created_at'])

    op.create_table(
        'product_synonyms',
        _pk_col('synonym_id'),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=True),
        sa.Column('term', sa.String(length=100), nullable=False),
        sa.Column('maps_to_category', sa.String(length=100), nullable=True),
        sa.Column('maps_to_product_id', _fk_int(), sa.ForeignKey('products.product_id'), nullable=True),
        sa.Column('language', sa.String(length=10), nullable=True),
        sa.Column('evidence_count', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('last_confirmed_at', sa.DateTime(), nullable=True),
        sa.Column('is_auto_learned', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index('idx_syn_store_term', 'product_synonyms', ['store_id', 'term'])

    op.create_table(
        'draft_bills',
        sa.Column('draft_bill_id', sa.String(length=64), primary_key=True),
        sa.Column('store_id', sa.Integer(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('customer_id', sa.Integer(), sa.ForeignKey('customers.customer_id'), nullable=True),
        sa.Column('line_items_json', sa.Text(), nullable=False),
        sa.Column('subtotal', sa.Numeric(10, 2), nullable=False),
        sa.Column('total', sa.Numeric(10, 2), nullable=False),
        sa.Column('warnings_json', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True, server_default=sa.func.now()),
    )

    op.create_table(
        'billing_idempotency',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('cache_key', sa.String(length=128), unique=True, nullable=False),
        sa.Column('response_json', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True, server_default=sa.func.now()),
    )
    op.create_index('ix_billing_idempotency_cache_key', 'billing_idempotency', ['cache_key'], unique=True)

    op.create_table(
        'chat_sessions',
        sa.Column('session_id', sa.String(length=64), primary_key=True),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('user_id', _fk_int(), sa.ForeignKey('users.user_id'), nullable=False),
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
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("state IN ('idle','awaiting_confirm','awaiting_clarification','executing')", name='ck_chat_sessions_state'),
    )
    op.create_index('idx_chat_sessions_store', 'chat_sessions', ['store_id'])
    op.create_index('idx_chat_sessions_user_store', 'chat_sessions', ['user_id', 'store_id'])

    op.create_table(
        'chat_turns',
        sa.Column('turn_id', sa.String(length=64), primary_key=True),
        sa.Column('session_id', sa.String(length=64), sa.ForeignKey('chat_sessions.session_id', ondelete='CASCADE'), nullable=False),
        sa.Column('user_message', sa.Text(), nullable=False),
        sa.Column('bot_reply', sa.Text(), nullable=False),
        sa.Column('source', sa.String(length=20), server_default='text', nullable=False),
        sa.Column('turn_status', sa.String(length=20), server_default='ok', nullable=False),
        sa.Column('tool_calls_json', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("source IN ('text','voice','chotu_wake','api','button')", name='ck_chat_turns_source'),
        sa.CheckConstraint("turn_status IN ('ok','proposed','executed','cancelled','failed','degraded')", name='ck_chat_turns_status'),
    )
    op.create_index('idx_chat_turns_session', 'chat_turns', ['session_id'])

    op.create_table(
        'chat_action_log',
        _pk_col('log_id'),
        sa.Column('action_key', sa.String(length=128), unique=True, nullable=False),
        sa.Column('turn_id', sa.String(length=64), nullable=False),
        sa.Column('session_id', sa.String(length=64), sa.ForeignKey('chat_sessions.session_id', ondelete='CASCADE'), nullable=False),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('tool_name', sa.String(length=50), nullable=False),
        sa.Column('params_json', sa.Text(), nullable=True),
        sa.Column('result_json', sa.Text(), nullable=True),
        sa.Column('status', sa.String(length=10), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('started','success','failed')", name='ck_chat_action_log_status'),
    )
    op.create_index('idx_chat_action_log_store', 'chat_action_log', ['store_id'])
    op.create_index('idx_chat_action_log_session', 'chat_action_log', ['session_id'])
    op.create_index('idx_chat_action_log_turn', 'chat_action_log', ['turn_id'])

    op.create_table(
        'price_change_log',
        _pk_col('id'),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('product_id', _fk_int(), sa.ForeignKey('products.product_id'), nullable=False),
        sa.Column('old_price', sa.Numeric(10, 2), nullable=False),
        sa.Column('new_price', sa.Numeric(10, 2), nullable=False),
        sa.Column('changed_by_user_id', _fk_int(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_price_change_store', 'price_change_log', ['store_id'])
    op.create_index('idx_price_change_product', 'price_change_log', ['product_id'])

    op.create_table(
        'draft_bill_undo_log',
        _pk_col('log_id'),
        sa.Column('turn_id', sa.String(length=64), nullable=False),
        sa.Column('draft_bill_id', sa.String(length=64), sa.ForeignKey('draft_bills.draft_bill_id', ondelete='CASCADE'), nullable=False),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('action_label', sa.String(length=100), nullable=False),
        sa.Column('line_items_json', sa.Text(), nullable=False),
        sa.Column('after_hash', sa.String(length=64), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_draft_undo_draft', 'draft_bill_undo_log', ['draft_bill_id'])
    op.create_index('idx_draft_undo_turn', 'draft_bill_undo_log', ['turn_id'])

    op.create_table(
        'brain_query_logs',
        _pk_col('log_id'),
        sa.Column('store_id', _fk_int(), sa.ForeignKey('stores.store_id'), nullable=False),
        sa.Column('user_id', _fk_int(), sa.ForeignKey('users.user_id'), nullable=False),
        sa.Column('question', sa.Text(), nullable=False),
        sa.Column('language_detected', sa.String(length=10), nullable=True),
        sa.Column('generated_sql', sa.Text(), nullable=True),
        sa.Column('referenced_views', sa.String(length=255), nullable=True),
        sa.Column('execution_ms', sa.Integer(), nullable=True),
        sa.Column('row_count', sa.Integer(), nullable=True),
        sa.Column('error_code', sa.String(length=50), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index('idx_brain_log_store_created', 'brain_query_logs', ['store_id', 'created_at'])


def downgrade():
    op.drop_index('idx_brain_log_store_created', table_name='brain_query_logs')
    op.drop_table('brain_query_logs')
    op.drop_table('draft_bill_undo_log')
    op.drop_table('price_change_log')
    op.drop_table('chat_action_log')
    op.drop_table('chat_turns')
    op.drop_table('chat_sessions')
    op.drop_table('billing_idempotency')
    op.drop_table('draft_bills')
    op.drop_table('product_synonyms')
    op.drop_table('voice_sessions')
    op.drop_table('khata_entries')
    op.drop_table('transaction_adjustments')
    op.drop_table('transaction_items')
    op.drop_table('transactions')
    op.drop_table('customers')
    op.drop_table('inventory_adjustments')
    op.drop_table('inventory_movements')
    op.drop_table('inventory')
    op.drop_table('products')
    op.drop_table('owner_stores')
    op.drop_table('users')
    op.drop_table('stores')
