"""Add synonym uniqueness constraint and Khata store+customer+created index (Phase 1 / P1-4).

Revision ID: 004_voice_khata
Revises: 003_rls
Create Date: 2026-12-13
"""
from alembic import op
from sqlalchemy import text


revision = '004_voice_khata'
down_revision = '003_rls'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()

    # Deduplicate existing (store_id, lower(trim(term)), maps_to_product_id) rows
    rows = conn.execute(
        text(
            "SELECT synonym_id, store_id, term, maps_to_product_id, evidence_count "
            "FROM product_synonyms ORDER BY evidence_count DESC, synonym_id ASC"
        )
    ).fetchall()

    seen = {}
    to_delete = []
    for row in rows:
        syn_id, store_id, term, pid, ev = row
        norm_term = (term or '').strip().lower()
        key = (store_id, norm_term, pid)
        if pid is not None and key in seen:
            keep_id, max_ev = seen[key]
            total_ev = int(max_ev or 1) + int(ev or 1)
            seen[key] = (keep_id, total_ev)
            to_delete.append(syn_id)
        else:
            if pid is not None:
                seen[key] = (syn_id, int(ev or 1))
            if term != norm_term:
                conn.execute(
                    text("UPDATE product_synonyms SET term = :t WHERE synonym_id = :id"),
                    {"t": norm_term, "id": syn_id},
                )

    for keep_id, total_ev in seen.values():
        conn.execute(
            text("UPDATE product_synonyms SET evidence_count = :ev WHERE synonym_id = :id"),
            {"ev": total_ev, "id": keep_id},
        )

    for del_id in to_delete:
        conn.execute(
            text("DELETE FROM product_synonyms WHERE synonym_id = :id"),
            {"id": del_id},
        )

    with op.batch_alter_table('product_synonyms', schema=None) as batch_op:
        batch_op.create_unique_constraint(
            'uq_synonym_store_term_product',
            ['store_id', 'term', 'maps_to_product_id'],
        )

    op.create_index(
        'ix_khata_store_customer_created',
        'khata_entries',
        ['store_id', 'customer_id', 'created_at'],
        unique=False,
    )


def downgrade():
    op.drop_index('ix_khata_store_customer_created', table_name='khata_entries')
    with op.batch_alter_table('product_synonyms', schema=None) as batch_op:
        batch_op.drop_constraint('uq_synonym_store_term_product', type_='unique')
