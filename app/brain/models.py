from datetime import datetime, timezone
from app.extensions import db

class BrainQueryLog(db.Model):
    """
    Audit trail for Brain Text-to-SQL interactions.
    Records every merchant query, generated SQL, execution latency, and error state.
    """
    __tablename__ = 'brain_query_logs'

    log_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    store_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('stores.store_id'), nullable=False, index=True)
    user_id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), db.ForeignKey('users.user_id'), nullable=False, index=True)
    question = db.Column(db.Text, nullable=False)
    language_detected = db.Column(db.String(10), nullable=True)
    generated_sql = db.Column(db.Text, nullable=True)
    referenced_views = db.Column(db.String(255), nullable=True)
    execution_ms = db.Column(db.Integer, nullable=True)
    row_count = db.Column(db.Integer, nullable=True)
    error_code = db.Column(db.String(50), nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)

    __table_args__ = (
        db.Index('idx_brain_log_store_created', 'store_id', 'created_at'),
    )

    @classmethod
    def ensure_table_exists(cls, engine=None):
        """
        Idempotently creates the table if it does not exist (checkfirst=True).
        Ensures zero migration collision with existing production tables.
        """
        if engine is None:
            engine = db.engine
        cls.__table__.create(engine, checkfirst=True)

    def to_dict(self):
        return {
            "log_id": self.log_id,
            "store_id": self.store_id,
            "user_id": self.user_id,
            "question": self.question,
            "language_detected": self.language_detected,
            "generated_sql": self.generated_sql,
            "referenced_views": self.referenced_views.split(',') if self.referenced_views else [],
            "execution_ms": self.execution_ms,
            "row_count": self.row_count,
            "error_code": self.error_code,
            "created_at": self.created_at.isoformat() if self.created_at else None
        }
