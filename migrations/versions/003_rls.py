"""PostgreSQL Row-Level Security (RLS) defense-in-depth policies (Phase 0B / P0B-8).

Revision ID: 003_rls
Revises: 002_hardening
Create Date: 2026-12-12
"""
from alembic import op
from sqlalchemy import text


revision = '003_rls'
down_revision = '002_hardening'
branch_labels = None
depends_on = None

# Tenant tables scoped directly by `store_id`.
# Tables intentionally OUTSIDE RLS (required prior to store context resolution):
#   stores, users, owner_stores, rate_limit_entries, billing_idempotency
TENANT_STORE_TABLES = (
    'products',
    'product_synonyms',
    'customers',
    'draft_bills',
    'transactions',
    'khata_entries',
    'inventory_movements',
    'inventory_adjustments',
    'voice_sessions',
    'price_change_log',
    'chat_sessions',
    'chat_action_logs',
    'draft_bill_undo_logs',
    'brain_query_logs',
    'idempotency_keys',
)

CHILD_JOIN_POLICIES = {
    'inventory': (
        "EXISTS (SELECT 1 FROM products p WHERE p.product_id = inventory.product_id "
        "AND p.store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint)"
    ),
    'transaction_items': (
        "EXISTS (SELECT 1 FROM transactions t WHERE t.txn_id = transaction_items.txn_id "
        "AND t.store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint)"
    ),
    'chat_turns': (
        "EXISTS (SELECT 1 FROM chat_sessions s WHERE s.session_id = chat_turns.session_id "
        "AND s.store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint)"
    ),
}


def build_rls_upgrade_sql() -> list[str]:
    """Return ordered PostgreSQL DDL statements enabling & forcing store RLS."""
    stmts: list[str] = []
    expr = "store_id = NULLIF(current_setting('app.current_store_id', true), '')::bigint"
    for tbl in TENANT_STORE_TABLES:
        stmts.append(f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY;')
        stmts.append(f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY;')
        stmts.append(f'DROP POLICY IF EXISTS sarthi_tenant_isolation ON "{tbl}";')
        stmts.append(
            f'CREATE POLICY sarthi_tenant_isolation ON "{tbl}" '
            f'USING ({expr}) WITH CHECK ({expr});'
        )
    for tbl, join_expr in CHILD_JOIN_POLICIES.items():
        stmts.append(f'ALTER TABLE "{tbl}" ENABLE ROW LEVEL SECURITY;')
        stmts.append(f'ALTER TABLE "{tbl}" FORCE ROW LEVEL SECURITY;')
        stmts.append(f'DROP POLICY IF EXISTS sarthi_tenant_isolation ON "{tbl}";')
        stmts.append(
            f'CREATE POLICY sarthi_tenant_isolation ON "{tbl}" '
            f'USING ({join_expr}) WITH CHECK ({join_expr});'
        )
    return stmts


def build_rls_downgrade_sql() -> list[str]:
    """Return ordered PostgreSQL DDL statements removing store RLS policies."""
    stmts: list[str] = []
    for tbl in (*TENANT_STORE_TABLES, *CHILD_JOIN_POLICIES.keys()):
        stmts.append(f'DROP POLICY IF EXISTS sarthi_tenant_isolation ON "{tbl}";')
        stmts.append(f'ALTER TABLE "{tbl}" NO FORCE ROW LEVEL SECURITY;')
        stmts.append(f'ALTER TABLE "{tbl}" DISABLE ROW LEVEL SECURITY;')
    return stmts


def upgrade():
    conn = op.get_bind()
    if conn.dialect.name != 'postgresql':
        return
    for stmt in build_rls_upgrade_sql():
        conn.execute(text(stmt))


def downgrade():
    conn = op.get_bind()
    if conn.dialect.name != 'postgresql':
        return
    for stmt in build_rls_downgrade_sql():
        conn.execute(text(stmt))
