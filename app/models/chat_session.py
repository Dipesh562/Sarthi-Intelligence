from datetime import datetime, timezone
import json
from app.extensions import db

class ChatSession(db.Model):
    __tablename__ = 'chat_sessions'

    session_id = db.Column(db.String(64), primary_key=True)
    store_id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        db.ForeignKey('stores.store_id'),
        nullable=False
    )
    user_id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        db.ForeignKey('users.user_id'),
        nullable=False
    )
    language = db.Column(db.String(10), default='hi', nullable=False)
    state = db.Column(
        db.String(20),
        db.CheckConstraint(
            "state IN ('idle','awaiting_confirm','awaiting_clarification','executing')",
            name='ck_chat_sessions_state'
        ),
        default='idle',
        nullable=False
    )
    pending_id = db.Column(db.String(64), nullable=True, unique=True)
    pending_tool = db.Column(db.String(50), nullable=True)
    pending_params = db.Column(db.Text, nullable=True)
    pending_reply = db.Column(db.Text, nullable=True)
    pending_expires_at = db.Column(db.DateTime, nullable=True)
    active_draft_bill_id = db.Column(db.String(64), nullable=True)
    last_referenced_customer_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), nullable=True)
    last_referenced_product_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), nullable=True)
    history_json = db.Column(db.Text, default='[]', nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    __table_args__ = (
        db.Index('idx_chat_sessions_store', 'store_id'),
        db.Index('idx_chat_sessions_user_store', 'user_id', 'store_id'),
    )

    def to_dict(self):
        try:
            hist = json.loads(self.history_json) if self.history_json else []
        except Exception:
            hist = []
        try:
            params = json.loads(self.pending_params) if self.pending_params else None
        except Exception:
            params = self.pending_params

        return {
            "session_id": self.session_id,
            "store_id": self.store_id,
            "user_id": self.user_id,
            "language": self.language,
            "state": self.state,
            "pending_id": self.pending_id,
            "pending_tool": self.pending_tool,
            "pending_params": params,
            "pending_reply": self.pending_reply,
            "pending_expires_at": self.pending_expires_at.isoformat() if self.pending_expires_at else None,
            "active_draft_bill_id": self.active_draft_bill_id,
            "last_referenced_customer_id": self.last_referenced_customer_id,
            "last_referenced_product_id": self.last_referenced_product_id,
            "history": hist,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
