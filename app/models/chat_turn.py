from datetime import datetime, timezone
import json
from app.extensions import db

class ChatTurn(db.Model):
    __tablename__ = 'chat_turns'

    turn_id = db.Column(db.String(64), primary_key=True)
    session_id = db.Column(
        db.String(64),
        db.ForeignKey('chat_sessions.session_id', ondelete='CASCADE'),
        nullable=False
    )
    user_message = db.Column(db.Text, nullable=False)
    bot_reply = db.Column(db.Text, nullable=False)
    source = db.Column(
        db.String(20),
        db.CheckConstraint(
            "source IN ('text','voice','chotu_wake','api','button')",
            name='ck_chat_turns_source'
        ),
        default='text',
        nullable=False
    )
    turn_status = db.Column(
        db.String(20),
        db.CheckConstraint(
            "turn_status IN ('ok','proposed','executed','cancelled','failed','degraded')",
            name='ck_chat_turns_status'
        ),
        default='ok',
        nullable=False
    )
    tool_calls_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    __table_args__ = (
        db.Index('idx_chat_turns_session', 'session_id'),
    )

    def to_dict(self):
        try:
            tool_calls = json.loads(self.tool_calls_json) if self.tool_calls_json else []
        except Exception:
            tool_calls = []

        return {
            "turn_id": self.turn_id,
            "session_id": self.session_id,
            "user_message": self.user_message,
            "bot_reply": self.bot_reply,
            "source": self.source,
            "turn_status": self.turn_status,
            "tool_calls": tool_calls,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
