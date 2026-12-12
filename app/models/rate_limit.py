from datetime import datetime, timezone
from app.extensions import db


class RateLimitEntry(db.Model):
    __tablename__ = 'rate_limit_entries'

    id = db.Column(db.BigInteger().with_variant(db.Integer, "sqlite"), primary_key=True, autoincrement=True)
    bucket_key = db.Column(db.String(160), unique=True, nullable=False)
    window_start = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    attempt_count = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime, nullable=True)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
