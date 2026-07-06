import re
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, Text, DateTime, Boolean, Float
from backend.database import Base


def utcnow():
    # naive UTC datetime (SQLite has no real timezone type) — the API layer
    # marks it as UTC with a trailing 'Z' so every browser interprets it
    # correctly regardless of where the server or the viewer physically are.
    return datetime.now(timezone.utc).replace(tzinfo=None)


_PHONE_RE = re.compile(r"^\+?\d{7,15}$")


def looks_like_phone_number(value: str) -> bool:
    """True if the Table Number field was actually used to enter a mobile
    number (7+ digits, optional leading +) rather than a short table number."""
    if not value:
        return False
    stripped = re.sub(r"[\s\-\(\)]", "", value)
    return bool(_PHONE_RE.match(stripped))


# Statuses in the order they normally flow through.
STATUS_FLOW = ["PAYMENT", "PENDING", "PREPARING", "READY", "SERVED"]
# Terminal statuses -> order disappears from both live screens once it hits one of these.
CLOSED_STATUSES = ["CLOSED", "CANCELLED"]
ALL_STATUSES = STATUS_FLOW + CLOSED_STATUSES


class Order(Base):
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, index=True)
    order_number = Column(String, unique=True, index=True)  # e.g. ORD-1001
    table_no = Column(String, nullable=False)  # can hold a real table number OR a mobile number for SMS-on-ready
    items = Column(Text, nullable=False)  # JSON-encoded list of {name, qty, notes}
    status = Column(String, default="PENDING", index=True)
    notes = Column(String, nullable=True)
    payment_type = Column(String, default="cash", nullable=False, index=True)
    discount = Column(Float, default=0.0)
    cash_paid = Column(Float, default=0.0)
    sms_sent = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    closed_at = Column(DateTime, nullable=True)


class MenuItem(Base):
    __tablename__ = "menu_items"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True, nullable=False)
    category = Column(String, default="Main")
    price = Column(Float, default=0.0)
    available = Column(Boolean, default=True)
