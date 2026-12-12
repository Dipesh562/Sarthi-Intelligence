# Vyapar Saarthi — Alembic Migration Runbook

## Revision Chain
1. `001_baseline` (`down_revision = None`): Standalone baseline creating all 23 pre-hardening core tables.
2. `002_hardening` (`down_revision = 001_baseline`): Widens money/qty to `Numeric(12,2)/(12,3)`, adds `idempotency_keys`, `rate_limit_entries`, `draft_bills` persistent state columns, `stores` atomic invoice sequence, and runs the audited `SALE` sign flip + opening-balance `inventory_movements` reconciliation backfill.
3. `003_rls` (`down_revision = 002_hardening`): PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`) policies for tenant-scoped tables (added in `P0B-8`).

## Fresh Database (Empty PostgreSQL or SQLite)
```bash
flask db upgrade
```

## Existing `db.create_all()` Database (e.g., `instance/vyapar_saarthi_dev.db`)
If your database already has the 23 core tables created via `db.create_all()` (0 rows in `alembic_version`), stamp `001_baseline` BEFORE upgrading:
```bash
flask db stamp 001_baseline
flask db upgrade
```
To verify current state:
```bash
flask db current
flask db heads
```
