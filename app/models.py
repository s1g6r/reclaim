"""ORM models.

Item lifecycle: unclaimed -> matched -> claimed -> picked_up
                unclaimed -> expiring -> donated
Corrections are the training-data feedback loop: every time a volunteer fixes
a model prediction at intake, we log (predicted, corrected) so the model owner
can retrain on real mistakes.
"""
import datetime
import json

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow():
    return datetime.datetime.now(datetime.timezone.utc)


class JSONColumn:
    """Helpers for storing lists (colors, embeddings) as JSON text in SQLite."""

    @staticmethod
    def dumps(value):
        return json.dumps(value if value is not None else [])

    @staticmethod
    def loads(value):
        try:
            return json.loads(value) if value else []
        except (TypeError, ValueError):
            return []


class School(Base):
    __tablename__ = "schools"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    pickup_location: Mapped[str] = mapped_column(String(200), default="Front office")


class FoundItem(Base):
    __tablename__ = "found_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    ticket: Mapped[str] = mapped_column(String(16), unique=True, index=True)  # e.g. R-1042
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    photo_path: Mapped[str] = mapped_column(String(400))
    category: Mapped[str] = mapped_column(String(60), index=True)
    colors_json: Mapped[str] = mapped_column(Text, default="[]")       # ["green", "black"]
    ocr_name: Mapped[str] = mapped_column(String(120), default="")     # name found on tag (PRIVATE — never shown publicly)
    embedding_json: Mapped[str] = mapped_column(Text, default="[]")
    bin_location: Mapped[str] = mapped_column(String(60), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="unclaimed", index=True)
    claimed_by_name: Mapped[str] = mapped_column(String(120), default="")
    claimed_by_email: Mapped[str] = mapped_column(String(200), default="")
    claim_detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    matches = relationship("Match", back_populates="item")

    @property
    def colors(self):
        return JSONColumn.loads(self.colors_json)

    @property
    def embedding(self):
        return JSONColumn.loads(self.embedding_json)


class MissingReport(Base):
    __tablename__ = "missing_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    school_id: Mapped[int] = mapped_column(ForeignKey("schools.id"))
    parent_name: Mapped[str] = mapped_column(String(120))
    parent_email: Mapped[str] = mapped_column(String(200))
    child_name: Mapped[str] = mapped_column(String(120), default="")   # matched against OCR names, never public
    category: Mapped[str] = mapped_column(String(60))
    colors_json: Mapped[str] = mapped_column(Text, default="[]")
    description: Mapped[str] = mapped_column(Text, default="")
    embedding_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | matched | resolved
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    matches = relationship("Match", back_populates="report")

    @property
    def colors(self):
        return JSONColumn.loads(self.colors_json)

    @property
    def embedding(self):
        return JSONColumn.loads(self.embedding_json)


class Match(Base):
    __tablename__ = "matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("found_items.id"))
    report_id: Mapped[int] = mapped_column(ForeignKey("missing_reports.id"))
    score: Mapped[float] = mapped_column(Float)
    match_type: Mapped[str] = mapped_column(String(20))  # name | visual
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending | confirmed | dismissed
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    item = relationship("FoundItem", back_populates="matches")
    report = relationship("MissingReport", back_populates="matches")


class Correction(Base):
    """Volunteer fixed a model prediction at intake — future training data."""
    __tablename__ = "corrections"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("found_items.id"))
    field: Mapped[str] = mapped_column(String(40))       # category | colors | ocr_name
    predicted: Mapped[str] = mapped_column(Text)
    corrected: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Notification(Base):
    """Outbound messages. In production this table feeds an email/push worker;
    in the demo it doubles as the visible 'sent mail' log."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("found_items.id"), nullable=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("missing_reports.id"), nullable=True)
    recipient: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
