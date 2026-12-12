from __future__ import annotations

import json
import time
import uuid
from collections.abc import MutableMapping
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, Optional

from app.extensions import db
from app.models.draft_bill import DraftBill
from app.utils.decimal_math import decimal_json_dumps

# Session timeout: 15 minutes (900 seconds) of inactivity for pronoun/disambiguation context
SESSION_TIMEOUT_SECONDS = 15 * 60


def _default_context(draft_bill_id: str, store_id: int, now_ts: Optional[float] = None) -> Dict[str, Any]:
    ts = now_ts if now_ts is not None else time.time()
    return {
        "session_id": draft_bill_id,
        "store_id": store_id,
        "cart": [],
        "last_referenced_item": None,
        "last_referenced_customer": None,
        "created_at": ts,
        "last_active": ts,
    }


def _find_or_create_draft(store_id: int, draft_bill_id: Optional[str] = None, create: bool = True) -> Optional[DraftBill]:
    draft = None
    if draft_bill_id:
        draft = DraftBill.query.filter_by(draft_bill_id=draft_bill_id, store_id=store_id).first()
    if not draft:
        draft = (
            DraftBill.query.filter_by(store_id=store_id)
            .order_by(DraftBill.updated_at.desc(), DraftBill.created_at.desc())
            .first()
        )
    if not draft and create:
        now = datetime.now(timezone.utc)
        draft = DraftBill(
            draft_bill_id=f"draft_{uuid.uuid4().hex[:16]}",
            store_id=store_id,
            customer_id=None,
            line_items_json="[]",
            subtotal=Decimal("0.00"),
            total=Decimal("0.00"),
            warnings_json="[]",
            disambiguation_state=None,
            session_context=decimal_json_dumps(_default_context("", store_id)),
            created_at=now,
            updated_at=now,
        )
        # Patch session_id inside context cleanly
        ctx = _default_context(draft.draft_bill_id, store_id)
        draft.session_context = decimal_json_dumps(ctx)
        db.session.add(draft)
        db.session.commit()
    return draft


def _load_context(draft: DraftBill, store_id: int) -> Dict[str, Any]:
    raw = draft.session_context
    if raw:
        try:
            ctx = json.loads(raw)
            if isinstance(ctx, dict):
                ctx.setdefault("session_id", draft.draft_bill_id)
                ctx.setdefault("store_id", store_id)
                ctx.setdefault("cart", [])
                ctx.setdefault("last_referenced_item", None)
                ctx.setdefault("last_referenced_customer", None)
                ctx.setdefault("last_active", time.time())
                return ctx
        except (TypeError, ValueError):
            pass
    return _default_context(draft.draft_bill_id, store_id)


def _save_context(draft: DraftBill, ctx: Dict[str, Any], disambig: Any = None, update_disambig: bool = False) -> None:
    draft.session_context = decimal_json_dumps(ctx)
    if update_disambig:
        draft.disambiguation_state = decimal_json_dumps(disambig) if disambig is not None else None
    draft.updated_at = datetime.now(timezone.utc)
    db.session.commit()


class _DBSessionView(MutableMapping):
    """Stateless view over a store's DB-persisted session_context on DraftBill."""

    def __init__(self, store_id: int):
        self._store_id = store_id

    def _load(self):
        draft = _find_or_create_draft(self._store_id, create=True)
        return draft, _load_context(draft, self._store_id)

    def __getitem__(self, key: str) -> Any:
        _, ctx = self._load()
        return ctx[key]

    def __setitem__(self, key: str, value: Any) -> None:
        draft, ctx = self._load()
        ctx[key] = value
        _save_context(draft, ctx)

    def __delitem__(self, key: str) -> None:
        draft, ctx = self._load()
        del ctx[key]
        _save_context(draft, ctx)

    def __iter__(self):
        _, ctx = self._load()
        return iter(ctx)

    def __len__(self) -> int:
        _, ctx = self._load()
        return len(ctx)


class _DBSessionMap(MutableMapping):
    """
    Backwards-compatible mapping shim holding ZERO process-local state.
    Every read/write goes directly to `draft_bills` in the database.
    """

    def __getitem__(self, store_id: int) -> _DBSessionView:
        draft = _find_or_create_draft(store_id, create=False)
        if not draft:
            raise KeyError(store_id)
        return _DBSessionView(store_id)

    def __setitem__(self, store_id: int, value: Dict[str, Any]) -> None:
        draft = _find_or_create_draft(store_id, create=True)
        _save_context(draft, dict(value))

    def __delitem__(self, store_id: int) -> None:
        MerchantCartSession.clear_session(store_id)

    def __iter__(self):
        store_ids = [r[0] for r in db.session.query(DraftBill.store_id).distinct().all()]
        return iter(store_ids)

    def __len__(self) -> int:
        return db.session.query(DraftBill.store_id).distinct().count()


class MerchantCartSession:
    """DB-persisted session & disambiguation store backed by `draft_bills` (multi-worker safe)."""

    _sessions: MutableMapping = _DBSessionMap()

    @classmethod
    def get_session(cls, store_id: int, draft_bill_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Retrieves or initializes the active DB-backed session for store_id.
        Applies lazy expiry: if session inactivity > 15 minutes, resets context references.
        """
        now_ts = time.time()
        draft = _find_or_create_draft(store_id, draft_bill_id=draft_bill_id, create=True)
        ctx = _load_context(draft, store_id)

        last_active = float(ctx.get("last_active") or 0)
        if now_ts - last_active > SESSION_TIMEOUT_SECONDS:
            ctx = _default_context(draft.draft_bill_id, store_id, now_ts=now_ts)
            _save_context(draft, ctx, disambig=None, update_disambig=True)
        else:
            ctx["last_active"] = now_ts
            _save_context(draft, ctx)
        return ctx

    @classmethod
    def update_cart(cls, store_id: int, items: list, draft_bill_id: Optional[str] = None) -> Dict[str, Any]:
        draft = _find_or_create_draft(store_id, draft_bill_id=draft_bill_id, create=True)
        ctx = _load_context(draft, store_id)
        ctx["cart"] = items
        ctx["last_active"] = time.time()
        _save_context(draft, ctx)
        return ctx

    @classmethod
    def set_last_item(cls, store_id: int, item_data: Dict[str, Any], draft_bill_id: Optional[str] = None) -> None:
        draft = _find_or_create_draft(store_id, draft_bill_id=draft_bill_id, create=True)
        ctx = _load_context(draft, store_id)
        ctx["last_referenced_item"] = item_data
        ctx["last_active"] = time.time()
        _save_context(draft, ctx)

    @classmethod
    def set_last_customer(cls, store_id: int, customer_data: Dict[str, Any], draft_bill_id: Optional[str] = None) -> None:
        draft = _find_or_create_draft(store_id, draft_bill_id=draft_bill_id, create=True)
        ctx = _load_context(draft, store_id)
        ctx["last_referenced_customer"] = customer_data
        ctx["last_active"] = time.time()
        _save_context(draft, ctx)

    @classmethod
    def set_disambiguation_state(
        cls,
        store_id: int,
        state: Optional[Dict[str, Any]],
        draft_bill_id: Optional[str] = None,
    ) -> str:
        draft = _find_or_create_draft(store_id, draft_bill_id=draft_bill_id, create=True)
        ctx = _load_context(draft, store_id)
        ctx["last_active"] = time.time()
        _save_context(draft, ctx, disambig=state, update_disambig=True)
        return draft.draft_bill_id

    @classmethod
    def get_disambiguation_state(
        cls,
        store_id: int,
        draft_bill_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        draft = _find_or_create_draft(store_id, draft_bill_id=draft_bill_id, create=False)
        if not draft or not draft.disambiguation_state:
            return None
        try:
            return json.loads(draft.disambiguation_state)
        except (TypeError, ValueError):
            return None

    @classmethod
    def resolve_reference(
        cls,
        store_id: int,
        ref_type: str = "item",
        draft_bill_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Resolves a spoken reference like 'add two more' to the last referenced item or customer.
        Applies 15-minute lazy expiry check from DB state.
        """
        draft = _find_or_create_draft(store_id, draft_bill_id=draft_bill_id, create=False)
        if not draft:
            return None
        ctx = _load_context(draft, store_id)
        now_ts = time.time()
        if now_ts - float(ctx.get("last_active") or 0) > SESSION_TIMEOUT_SECONDS:
            cls.clear_session(store_id)
            return None

        ctx["last_active"] = now_ts
        _save_context(draft, ctx)
        if ref_type == "item":
            return ctx.get("last_referenced_item")
        if ref_type == "customer":
            return ctx.get("last_referenced_customer")
        return None

    @classmethod
    def get_context(cls, store_id: int, draft_bill_id: Optional[str] = None) -> Dict[str, Any]:
        """Returns structured DB-backed context for AIOrchestrationService."""
        session = cls.get_session(store_id, draft_bill_id=draft_bill_id)
        return {
            "session_id": session.get("session_id"),
            "last_referenced_item": session.get("last_referenced_item"),
            "last_referenced_customer": session.get("last_referenced_customer"),
            "cart_count": len(session.get("cart", [])),
        }

    @classmethod
    def clear_session(cls, store_id: int) -> None:
        drafts = DraftBill.query.filter_by(store_id=store_id).all()
        now_ts = time.time()
        now = datetime.now(timezone.utc)
        for draft in drafts:
            fresh = _default_context(draft.draft_bill_id, store_id, now_ts=now_ts)
            draft.session_context = decimal_json_dumps(fresh)
            draft.disambiguation_state = None
            draft.updated_at = now
        if drafts:
            db.session.commit()
