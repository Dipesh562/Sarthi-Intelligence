from datetime import datetime, timezone
import json
from app.extensions import db

class ChatActionLog(db.Model):
    __tablename__ = 'chat_action_log'

    log_id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        primary_key=True,
        autoincrement=True
    )
    action_key = db.Column(db.String(128), unique=True, nullable=False)
    turn_id = db.Column(db.String(64), nullable=False, index=True)
    session_id = db.Column(
        db.String(64),
        db.ForeignKey('chat_sessions.session_id', ondelete='CASCADE'),
        nullable=False
    )
    store_id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        db.ForeignKey('stores.store_id'),
        nullable=False
    )
    tool_name = db.Column(db.String(50), nullable=False)
    params_json = db.Column(db.Text, nullable=True)
    result_json = db.Column(db.Text, nullable=True)
    status = db.Column(
        db.String(10),
        db.CheckConstraint(
            "status IN ('started','success','failed')",
            name='ck_chat_action_log_status'
        ),
        nullable=False
    )
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    __table_args__ = (
        db.Index('idx_chat_action_log_store', 'store_id'),
        db.Index('idx_chat_action_log_session', 'session_id'),
        db.Index('idx_chat_action_log_turn', 'turn_id'),
    )

    def to_dict(self):
        try:
            params = json.loads(self.params_json) if self.params_json else {}
        except Exception:
            params = self.params_json
        try:
            result = json.loads(self.result_json) if self.result_json else {}
        except Exception:
            result = self.result_json

        return {
            "log_id": self.log_id,
            "action_key": self.action_key,
            "turn_id": self.turn_id,
            "session_id": self.session_id,
            "store_id": self.store_id,
            "tool_name": self.tool_name,
            "params": params,
            "result": result,
            "status": self.status,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
