"""Payments and refunds: records of money in and out. Nothing here moves real money.

Each player has an *account* on each booking: what they owe (`due`), what they have
paid so far (`paid`, net of refunds) and the difference (`balance`). A refund is
recorded as its own entry in the ledger, never by editing or deleting a payment, so
the history stays complete.
"""

from __future__ import annotations

from datetime import datetime
from typing import NamedTuple

from . import config
from .exceptions import PaymentError

PAYMENT = "payment"
REFUND = "refund"

UNPAID = "unpaid"
PART_PAID = "part paid"
PAID = "paid"
REFUND_DUE = "refund due"
NO_CHARGE = "no charge"


def validate_amount(value) -> int:
    """A payment is a positive whole number of UGX (bool is not accepted, even though True == 1)."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise PaymentError("The amount must be a positive whole number of UGX.")
    return value


def validate_method(value) -> str:
    method = str(value or "").strip().lower()
    if method not in config.PAYMENT_METHODS:
        raise PaymentError(f"Payment method must be one of: {', '.join(config.PAYMENT_METHODS)}.")
    return method


def status_for(due: int, paid: int) -> str:
    """The status of one account. `paid` is net of refunds."""
    if paid > due:
        return REFUND_DUE  # money is held that is not owed (booking cancelled, or player left)
    if due == 0:
        return NO_CHARGE
    if paid == 0:
        return UNPAID
    return PAID if paid == due else PART_PAID


def combine_statuses(statuses) -> str:
    """The status of a whole booking from the statuses of its players' accounts."""
    statuses = list(statuses)
    if REFUND_DUE in statuses:
        return REFUND_DUE
    charged = [s for s in statuses if s != NO_CHARGE]
    if not charged:
        return NO_CHARGE
    if all(s == PAID for s in charged):
        return PAID
    if all(s == UNPAID for s in charged):
        return UNPAID
    return PART_PAID


class Payment:
    """One entry in the ledger: a payment received, or a refund given back."""

    def __init__(
        self,
        payment_id: str,
        booking_id: str,
        player_id: str,
        amount: int,
        method: str,
        when: datetime,
        kind: str = PAYMENT,
    ):
        if kind not in (PAYMENT, REFUND):
            raise PaymentError(f"Unknown payment kind '{kind}'.")
        self._id = payment_id
        self._booking_id = booking_id
        self._player_id = player_id
        self._amount = validate_amount(amount)
        self._method = validate_method(method)
        self._when = when
        self._kind = kind

    @property
    def id(self) -> str:
        return self._id

    @property
    def booking_id(self) -> str:
        return self._booking_id

    @property
    def player_id(self) -> str:
        return self._player_id

    @property
    def amount(self) -> int:
        return self._amount

    @property
    def method(self) -> str:
        return self._method

    @property
    def when(self) -> datetime:
        return self._when

    @property
    def kind(self) -> str:
        return self._kind

    @property
    def signed_amount(self) -> int:
        """Money in is positive, money out (a refund) is negative."""
        return self._amount if self._kind == PAYMENT else -self._amount

    def to_dict(self) -> dict:
        return {
            "id": self._id,
            "booking": self._booking_id,
            "player": self._player_id,
            "amount": self._amount,
            "method": self._method,
            "when": self._when.isoformat(timespec="seconds"),
            "kind": self._kind,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Payment:
        return cls(
            data["id"],
            data["booking"],
            data["player"],
            data["amount"],
            data["method"],
            datetime.fromisoformat(data["when"]),
            data["kind"],
        )

    def __str__(self) -> str:
        word = "paid" if self._kind == PAYMENT else "refunded"
        return (
            f"{self._id} | {self._when:%d %b %Y %H:%M} | {self._booking_id} | {self._player_id} "
            f"{word} UGX {self._amount:,} by {self._method}"
        )


class Account(NamedTuple):
    """What one player owes and has paid on one booking."""

    booking_id: str
    player_id: str
    player_name: str
    due: int
    paid: int

    @property
    def balance(self) -> int:
        """Positive: still owed. Negative: the academy owes this much back."""
        return self.due - self.paid

    @property
    def status(self) -> str:
        return status_for(self.due, self.paid)


class Ledger:
    """Every payment and refund, in the order they were recorded."""

    def __init__(self):
        self._entries: list[Payment] = []

    @property
    def entries(self) -> tuple:
        return tuple(self._entries)

    def add(self, payment: Payment) -> None:
        self._entries.append(payment)

    def net_paid(self, booking_id: str, player_id: str) -> int:
        return sum(
            p.signed_amount for p in self._entries if p.booking_id == booking_id and p.player_id == player_id
        )

    def for_booking(self, booking_id: str) -> list[Payment]:
        return [p for p in self._entries if p.booking_id == booking_id]

    def player_ids(self, booking_id: str) -> list[str]:
        """Everyone with at least one entry on the booking, in first-seen order."""
        return list(dict.fromkeys(p.player_id for p in self._entries if p.booking_id == booking_id))

    def total(self) -> int:
        return sum(p.signed_amount for p in self._entries)

    def by_method(self) -> dict[str, int]:
        totals = {method: 0 for method in config.PAYMENT_METHODS}
        for payment in self._entries:
            totals[payment.method] += payment.signed_amount
        return totals
