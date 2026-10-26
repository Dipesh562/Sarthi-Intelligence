from datetime import datetime, timezone
import json
from app.extensions import db

class DraftBillUndoLog(db.Model):
    """
    Stores undo snapshots per draft bill keyed by turn_id with after_hash tamper detection.
    When draft_bill is deleted upon confirmation, ON DELETE CASCADE cleans up undo entries.
    """
    __tablename__ = 'draft_bill_undo_log'

    log_id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        primary_key=True,
        autoincrement=True
    )
    turn_id = db.Column(db.String(64), nullable=False, index=True)
    draft_bill_id = db.Column(
        db.String(64),
        db.ForeignKey('draft_bills.draft_bill_id', ondelete='CASCADE'),
        nullable=False
    )
    store_id = db.Column(
        db.BigInteger().with_variant(db.Integer, "sqlite"),
        db.ForeignKey('stores.store_id'),
        nullable=False
    )
    action_label = db.Column(db.String(100), nullable=False)
    line_items_json = db.Column(db.Text, nullable=False)
    after_hash = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)

    __table_args__ = (
        db.Index('idx_draft_undo_draft', 'draft_bill_id'),
        db.Index('idx_draft_undo_turn', 'turn_id'),
    )

    def to_dict(self):
        try:
            items = json.loads(self.line_items_json) if self.line_items_json else []
        except Exception:
            items = []

        return {
            "log_id": self.log_id,
            "turn_id": self.turn_id,
            "draft_bill_id": self.draft_bill_id,
            "store_id": self.store_id,
            "action_label": self.action_label,
            "line_items": items,
            "after_hash": self.after_hash,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
