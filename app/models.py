"""The site's own database tables (separate from the M-Pesa app's database)."""
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    """Current UTC time (stored without a timezone, always UTC)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Payment(Base):
    """One payment attempt made through the site's payment form.

    Only the minimum is kept: a masked phone number, the amount, the status
    and the M-Pesa receipt. The full phone number goes to the gateway only.
    """
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)  # unguessable, held by the payer's browser
    phone_masked: Mapped[str] = mapped_column(String(20))
    amount: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(String(80), nullable=True)           # invoice number or what the payment is for
    source: Mapped[str] = mapped_column(String(10), default="site")                 # "site" = paid on the website, "manual" = a review you added by hand
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending | completed | failed
    gateway_ref: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    receipt: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    review: Mapped["Review | None"] = relationship(back_populates="payment", uselist=False)


class Review(Base):
    """A rating and optional comment. Only possible after a completed payment."""
    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("payments.id"), unique=True)  # one review per payment
    name: Mapped[str | None] = mapped_column(String(60), nullable=True)
    rating: Mapped[int] = mapped_column(Integer)
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)  # pending | approved | rejected
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    payment: Mapped[Payment] = relationship(back_populates="review")


class ContactMessage(Base):
    """A message sent through the contact form (saved before any email is attempted)."""
    __tablename__ = "contact_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    email: Mapped[str] = mapped_column(String(254))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    emailed: Mapped[bool] = mapped_column(Boolean, default=False)
