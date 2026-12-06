"""Bookings. Booking is abstract; each subclass decides its own price and rules."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Callable, TYPE_CHECKING

from . import config
from .exceptions import DoubleBookingError, SessionFullError

if TYPE_CHECKING:
    from .court import Court
    from .person import Coach, Player


def format_ugx(amount: int) -> str:
    return f"UGX {amount:,}"


class Booking(ABC):
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    TYPE = "booking"  # saved in the JSON file so loading knows which subclass to build

    def __init__(self, booking_id: str, court: Court, start: datetime):
        self._id = booking_id
        self._court = court
        self._start = start
        self._status = self.CONFIRMED

    @property
    def id(self) -> str:
        return self._id

    @property
    def court(self) -> Court:
        return self._court

    @property
    def start(self) -> datetime:
        return self._start

    @property
    def end(self) -> datetime:
        return self._start + config.SESSION_DURATION

    @property
    def status(self) -> str:
        return self._status

    @property
    def is_active(self) -> bool:
        return self._status == self.CONFIRMED

    def overlaps(self, start: datetime, end: datetime) -> bool:
        return self._start < end and start < self.end

    def cancel(self) -> None:
        self._status = self.CANCELLED

    def restore_status(self, status: str) -> None:
        """Used only when loading a saved booking."""
        if status not in (self.CONFIRMED, self.CANCELLED):
            raise ValueError(f"Unknown booking status '{status}'.")
        self._status = status

    def amount_due(self, player: Player) -> int:
        """What this player owes for the booking: nothing once it is cancelled."""
        return self.price_for(player) if self.is_active else 0

    def to_dict(self) -> dict:
        return {
            "id": self._id,
            "type": self.TYPE,
            "court": self._court.id,
            "start": self._start.isoformat(timespec="minutes"),
            "status": self._status,
        }

    # Each booking type must say what it is, who is in it, what it costs and how it reads.
    @property
    @abstractmethod
    def kind(self) -> str: ...

    @property
    @abstractmethod
    def participants(self) -> list: ...

    @property
    @abstractmethod
    def price(self) -> int:
        """Total charge in UGX."""

    @abstractmethod
    def price_for(self, player: Player) -> int:
        """What one player owes: their share of an individual session, or the flat fee for a booker."""

    @abstractmethod
    def describe(self) -> str: ...

    def _header(self) -> str:
        return (
            f"{self._id} | {self._court.name} | "
            f"{self._start:%a %d %b %Y %H:%M}-{self.end:%H:%M} | {self.kind}"
        )

    def __str__(self) -> str:
        return self.describe()


class IndividualSession(Booking):
    """A pay-per-person session on a court: up to two players.

    Each player pays the UGX 30,000 training fee. With a coach, each player
    also pays the UGX 10,000 coach fee (UGX 40,000 each), and the two players
    need not know each other. Without a coach, the two players are sparring
    partners paying UGX 30,000 each. Either way the court is used by this
    session alone.
    """

    TYPE = "individual"

    def __init__(self, booking_id: str, court: Court, start: datetime, coach: Coach | None = None):
        super().__init__(booking_id, court, start)
        self._coach = coach
        self._players: list[Player] = []

    @property
    def kind(self) -> str:
        return "Individual session"

    @property
    def coach(self) -> Coach | None:
        return self._coach

    @property
    def participants(self) -> list:
        return list(self._players)

    @property
    def seats_left(self) -> int:
        return config.MAX_PLAYERS_PER_SESSION - len(self._players)

    @property
    def is_full(self) -> bool:
        return self.seats_left <= 0

    def has_player(self, player: Player) -> bool:
        return player in self._players

    def add_player(self, player: Player) -> None:
        if self.has_player(player):
            raise DoubleBookingError(f"{player.name} is already in session {self._id}.")
        if self.is_full:
            raise SessionFullError(
                f"Session {self._id} already has {config.MAX_PLAYERS_PER_SESSION} players."
            )
        self._players.append(player)

    def remove_player(self, player: Player) -> None:
        if self.has_player(player):
            self._players.remove(player)

    @property
    def price_per_person(self) -> int:
        """Training fee, plus the coach fee when the session has a coach."""
        fee = config.PRICE_PER_PERSON_INDIVIDUAL
        if self._coach is not None:
            fee += config.COACH_FEE_PER_PERSON
        return fee

    @property
    def price(self) -> int:
        return self.price_per_person * len(self._players)

    def price_for(self, player: Player) -> int:
        return self.price_per_person if self.has_player(player) else 0

    def to_dict(self) -> dict:
        data = super().to_dict()
        data["coach"] = self._coach.id if self._coach else None
        data["players"] = [p.id for p in self._players]
        return data

    @classmethod
    def from_dict(
        cls, data: dict, court: Court, find_player: Callable[[str], Player], find_coach: Callable[[str], Coach]
    ) -> IndividualSession:
        coach = find_coach(data["coach"]) if data["coach"] else None
        session = cls(data["id"], court, datetime.fromisoformat(data["start"]), coach)
        for player_id in data["players"]:
            session.add_player(find_player(player_id))  # re-checks the two-player limit
        session.restore_status(data["status"])
        return session

    def describe(self) -> str:
        names = ", ".join(p.name for p in self._players) or "none"
        coach = self._coach.name if self._coach else "no coach"
        return f"{self._header()} | players: {names} | {coach} | {format_ugx(self.price)}"


class FullCourtBooking(Booking):
    """A group reserves the whole court for one flat fee.

    There is no limit on the number of players: the person who books pays
    UGX 150,000 whether 1 or 10 people turn up.
    """

    TYPE = "full_court"

    def __init__(
        self,
        booking_id: str,
        court: Court,
        start: datetime,
        booked_by: Player,
        other_players: tuple = (),
    ):
        super().__init__(booking_id, court, start)
        self._booked_by = booked_by
        self._players: list[Player] = [booked_by]
        for player in other_players:
            if player not in self._players:  # ignore duplicates
                self._players.append(player)

    @property
    def kind(self) -> str:
        return "Full court"

    @property
    def booked_by(self) -> Player:
        return self._booked_by

    @property
    def participants(self) -> list:
        return list(self._players)

    @property
    def price(self) -> int:
        return config.PRICE_FULL_COURT  # flat fee, however many players

    def price_for(self, player: Player) -> int:
        """Only the person who booked pays; the rest of the group owe nothing."""
        return self.price if player == self._booked_by else 0

    def to_dict(self) -> dict:
        data = super().to_dict()
        data["booked_by"] = self._booked_by.id
        data["players"] = [p.id for p in self._players]
        return data

    @classmethod
    def from_dict(cls, data: dict, court: Court, find_player: Callable[[str], Player]) -> FullCourtBooking:
        booker = find_player(data["booked_by"])
        others = tuple(find_player(pid) for pid in data["players"] if pid != data["booked_by"])
        booking = cls(data["id"], court, datetime.fromisoformat(data["start"]), booker, others)
        booking.restore_status(data["status"])
        return booking

    def describe(self) -> str:
        names = ", ".join(p.name for p in self._players)
        return (
            f"{self._header()} | booked by: {self._booked_by.name} | "
            f"players ({len(self._players)}): {names} | {format_ugx(self.price)}"
        )
