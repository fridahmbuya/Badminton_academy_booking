"""BookingSystem: the single entry point the terminal menu (and tests) talk to."""

from __future__ import annotations

import contextlib
import functools
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Callable

from . import config
from .booking import Booking, FullCourtBooking, IndividualSession, format_ugx
from .court import Court
from .exceptions import (
    BookingError,
    CancellationError,
    CoachUnavailableError,
    CourtUnavailableError,
    DoubleBookingError,
    DuplicateError,
    InvalidTimeError,
    NotFoundError,
    PaymentError,
    StorageError,
)
from .payment import (
    PAYMENT,
    REFUND,
    Account,
    Ledger,
    Payment,
    combine_statuses,
    validate_amount,
    validate_method,
)
from .person import Coach, Player, validate_name, validate_phone

ANY_COACH = "ANY"  # pass as coach_id to let the system choose a coach

# The one-sentence sharing rule, used by the menu, the web app and the docs:
SHARING_RULE = (
    "A coached player gets their own session if a court and a coach they would accept are both "
    "free; otherwise they join a coached session at the same start time, with a coach they "
    "would accept, that has one seat left."
)


def _notifies(method):
    """After a method changes the system, tell the change listener (autosave) about it."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        result = method(self, *args, **kwargs)
        if self._listener is not None:
            self._listener()
        return result

    return wrapper


@dataclass(frozen=True)
class Plan:
    """How a coached booking would be fulfilled. Exactly one of the two shapes is filled in.

    Plan.new(...)  -> a new session with `coach` on `court`.
    Plan.join(...) -> the player joins the existing one-player `session`.
    """

    session: IndividualSession | None = None  # set when joining
    coach: Coach | None = None  # set for a new session
    court: Court | None = None  # set for a new session

    @property
    def joins(self) -> bool:
        return self.session is not None


class BookingSystem:
    FORMAT_VERSION = 1  # version of the saved-file layout

    def __init__(self, clock: Callable[[], datetime] = datetime.now):
        self._clock = clock  # injectable so tests can fix "now"
        self._courts = [Court(i) for i in range(1, config.NUM_COURTS + 1)]
        self._players: dict[str, Player] = {}
        self._coaches: dict[str, Coach] = {}
        self._bookings: dict[str, Booking] = {}
        self._ledger = Ledger()
        self._counters = {"P": 0, "C": 0, "B": 0, "T": 0}  # T = payment ("transaction") ids
        self._listener: Callable[[], None] | None = None

    @contextlib.contextmanager
    def batched_changes(self):
        """Group many changes into one autosave: the listener is told once, when the block ends."""
        listener, self._listener = self._listener, None
        try:
            yield self
        finally:
            self._listener = listener
            if listener is not None:
                listener()

    def set_change_listener(self, listener: Callable[[], None] | None) -> None:
        """Call `listener()` after every successful change (used to save to a file)."""
        self._listener = listener

    # ---------- helpers ----------
    def _new_id(self, prefix: str) -> str:
        self._counters[prefix] += 1
        return f"{prefix}{self._counters[prefix]:03d}"

    @staticmethod
    def _lookup(store: dict, key: str, label: str):
        try:
            return store[key]
        except KeyError:
            raise NotFoundError(f"{label} '{key}' was not found.") from None

    # ---------- read access ----------
    def now(self) -> datetime:
        """The system's current time (the injected clock), used by the menu for 'today'."""
        return self._clock()

    @property
    def courts(self) -> tuple:
        return tuple(self._courts)

    @property
    def players(self) -> tuple:
        return tuple(self._players.values())

    @property
    def coaches(self) -> tuple:
        return tuple(self._coaches.values())

    @property
    def bookings(self) -> tuple:
        """Every booking ever made, including cancelled ones, in creation order."""
        return tuple(self._bookings.values())

    @property
    def active_bookings(self) -> tuple:
        return tuple(b for b in self._bookings.values() if b.is_active)

    def get_player(self, player_id: str) -> Player:
        return self._lookup(self._players, player_id, "Player")

    def get_coach(self, coach_id: str) -> Coach:
        return self._lookup(self._coaches, coach_id, "Coach")

    def get_court(self, court_id: int) -> Court:
        for court in self._courts:
            if court.id == court_id:
                return court
        raise NotFoundError(f"Court '{court_id}' was not found.")

    def get_booking(self, booking_id: str) -> Booking:
        return self._lookup(self._bookings, booking_id, "Booking")

    # ---------- registration ----------
    @staticmethod
    def _ensure_not_registered(people, name: str, phone: str) -> None:
        """Refuse a second registration with the same name and phone number."""
        key = (validate_name(name).casefold(), "".join(c for c in validate_phone(phone) if c.isdigit()))
        for person in people:
            if (person.name.casefold(), "".join(c for c in person.phone if c.isdigit())) == key:
                raise DuplicateError(f"{person.name} ({person.phone}) is already registered as {person.id}.")

    @_notifies
    def register_player(self, name: str, phone: str, skill_level: str = "beginner") -> Player:
        """Skill level is stored for information only; no booking rule uses it."""
        self._ensure_not_registered(self._players.values(), name, phone)
        player = Player(self._new_id("P"), name, phone, skill_level)
        self._players[player.id] = player
        return player

    @_notifies
    def register_coach(self, name: str, phone: str, specialisation: str = "general") -> Coach:
        """Specialisation is stored for information only; no booking rule uses it."""
        self._ensure_not_registered(self._coaches.values(), name, phone)
        coach = Coach(self._new_id("C"), name, phone, specialisation)
        self._coaches[coach.id] = coach
        return coach

    # ---------- validation ----------
    def _validate_slot(self, start: datetime) -> datetime:
        """Check the start time and return the end time."""
        if start.second or start.microsecond or start.minute % config.START_INTERVAL_MINUTES:
            raise InvalidTimeError(
                f"Sessions must start on a {config.START_INTERVAL_MINUTES}-minute mark (e.g. 18:00 or 18:30)."
            )
        end = start + config.SESSION_DURATION
        opening = datetime.combine(start.date(), config.OPENING_TIME)
        closing = datetime.combine(start.date(), config.CLOSING_TIME)
        if start < opening or end > closing:
            raise InvalidTimeError(
                f"A 1.5-hour session must fit between {config.OPENING_TIME:%H:%M} and {config.CLOSING_TIME:%H:%M}."
            )
        if start <= self._clock():
            raise InvalidTimeError("That time has already passed.")
        return end

    def _ensure_player_free(self, player: Player, start: datetime, end: datetime) -> None:
        for booking in self.active_bookings:
            if player in booking.participants and booking.overlaps(start, end):
                raise DoubleBookingError(
                    f"{player.name} already has booking {booking.id} at {booking.start:%H:%M}."
                )

    def _coach_is_free(self, coach: Coach, start: datetime, end: datetime) -> bool:
        return not any(
            isinstance(b, IndividualSession) and b.coach == coach and b.overlaps(start, end)
            for b in self.active_bookings
        )

    def _find_free_court(self, start: datetime, end: datetime, court: Court | None) -> Court | None:
        """A free court for the slot: the one with the fewest bookings so far, so wear is
        spread evenly (ties go to the lowest court number). None if no court is free."""
        candidates = [court] if court else self._courts
        free = [c for c in candidates if c.is_free(start, end)]
        return min(free, key=lambda c: (len(c.bookings), c.id), default=None)

    def _create_session(
        self, court: Court, start: datetime, coach: Coach | None, players: list[Player]
    ) -> IndividualSession:
        session = IndividualSession(self._new_id("B"), court, start, coach)
        for player in players:
            session.add_player(player)
        court.add_booking(session)
        self._bookings[session.id] = session
        return session

    # ---------- coached booking: who gets which session ----------
    def _plan_coached(self, start: datetime, end: datetime, coach_id: str, court: Court | None):
        """Decide how a coached booking is fulfilled, without changing anything.

        The rule (SHARING_RULE): the player gets their own session if a court and a coach
        they would accept are both free, otherwise they join a coached session at the same
        start time, with a coach they would accept, that has one seat left. "A coach they
        would accept" is any coach for ANY_COACH, or just the chosen coach otherwise.
        Returns a Plan.
        """
        if coach_id == ANY_COACH:
            candidates = list(self._coaches.values())
            if not candidates:
                raise CoachUnavailableError("No coaches are registered yet.")
        else:
            candidates = [self.get_coach(coach_id)]

        free_coaches = [c for c in candidates if self._coach_is_free(c, start, end)]
        free_court = self._find_free_court(start, end, court)
        if free_coaches and free_court is not None:
            return Plan(coach=free_coaches[0], court=free_court)

        # No acceptable coach or no court is free: share a session that has a seat left.
        for session in self.open_shared_sessions(start.date()):
            if (
                session.start == start
                and session.coach in candidates
                and (court is None or session.court == court)
            ):
                return Plan(session=session)

        if not free_coaches:
            raise CoachUnavailableError(f"No coach is available at {start:%a %d %b %H:%M}.")
        raise CourtUnavailableError(f"No court is free at {start:%a %d %b %H:%M}.")

    def would_share(
        self, player_id: str, start: datetime, coach_id: str, court_id: int | None = None
    ) -> IndividualSession | None:
        """Return the session this coached booking would join, or None if it gets its own.

        The terminal menu uses this to ask "share a session with another player?"
        before anything is booked.
        """
        player = self.get_player(player_id)
        court = self.get_court(court_id) if court_id is not None else None
        end = self._validate_slot(start)
        self._ensure_player_free(player, start, end)
        plan = self._plan_coached(start, end, coach_id, court)
        return plan.session

    # ---------- booking ----------
    @_notifies
    def book_individual(
        self,
        player_id: str,
        start: datetime,
        coach_id: str | None = None,
        court_id: int | None = None,
    ) -> IndividualSession:
        """Book one player into an individual session.

        coach_id=None      -> no coach: UGX 30,000, the player gets a court to themselves.
        coach_id=ANY_COACH -> any coach; a specific coach id also works.
                              UGX 40,000 (30,000 training + 10,000 coach).
        Coached sharing follows SHARING_RULE: after a second player joins, the session is full.
        """
        player = self.get_player(player_id)
        court = self.get_court(court_id) if court_id is not None else None
        end = self._validate_slot(start)
        self._ensure_player_free(player, start, end)

        if coach_id is None:
            free_court = self._find_free_court(start, end, court)
            if free_court is None:
                raise CourtUnavailableError(f"No court is free at {start:%a %d %b %H:%M}.")
            return self._create_session(free_court, start, None, [player])

        plan = self._plan_coached(start, end, coach_id, court)
        if plan.joins:
            plan.session.add_player(player)
            return plan.session
        return self._create_session(plan.court, start, plan.coach, [player])

    @_notifies
    def book_sparring(
        self, player_id: str, partner_id: str, start: datetime, court_id: int | None = None
    ) -> IndividualSession:
        """Two players spar on an empty court, no coach. Each pays UGX 30,000."""
        if player_id == partner_id:
            raise ValueError("A player cannot be their own sparring partner.")
        player = self.get_player(player_id)
        partner = self.get_player(partner_id)
        court = self.get_court(court_id) if court_id is not None else None
        end = self._validate_slot(start)
        self._ensure_player_free(player, start, end)
        self._ensure_player_free(partner, start, end)

        free_court = self._find_free_court(start, end, court)
        if free_court is None:
            raise CourtUnavailableError(f"No empty court at {start:%a %d %b %H:%M}.")
        return self._create_session(free_court, start, None, [player, partner])

    @_notifies
    def book_full_court(
        self,
        player_id: str,
        court_id: int,
        start: datetime,
        other_player_ids: tuple = (),
    ) -> FullCourtBooking:
        """Reserve an entire court for a flat UGX 150,000, whatever the group size."""
        player = self.get_player(player_id)
        court = self.get_court(court_id)
        others = [self.get_player(pid) for pid in dict.fromkeys(other_player_ids) if pid != player_id]
        end = self._validate_slot(start)
        for member in [player, *others]:
            self._ensure_player_free(member, start, end)
        if not court.is_free(start, end):
            raise CourtUnavailableError(
                f"{court.name} is not free at {start:%a %d %b %H:%M}."
            )

        booking = FullCourtBooking(self._new_id("B"), court, start, player, tuple(others))
        court.add_booking(booking)
        self._bookings[booking.id] = booking
        return booking

    @_notifies
    def cancel_booking(self, booking_id: str, player_id: str | None = None) -> Booking:
        """Cancel a booking. For a shared session, pass player_id to remove only that player.

        A booking that has already started cannot be cancelled (it would erase real
        revenue), and a full-court booking can only be cancelled as a whole.
        """
        booking = self.get_booking(booking_id)
        if not booking.is_active:
            raise NotFoundError(f"Booking '{booking_id}' is already cancelled.")
        if booking.start <= self._clock():
            raise CancellationError(f"Booking {booking_id} has already started, so it cannot be cancelled.")
        if player_id is not None and isinstance(booking, FullCourtBooking):
            raise CancellationError(
                f"{booking_id} is a full-court booking: it can only be cancelled as a whole, not per player."
            )

        if isinstance(booking, IndividualSession) and player_id is not None:
            player = self.get_player(player_id)
            if not booking.has_player(player):
                raise NotFoundError(f"{player.name} is not in session {booking_id}.")
            booking.remove_player(player)
            if booking.participants:
                return booking  # someone is still in the session, so it stays

        booking.cancel()
        booking.court.remove_booking(booking)
        return booking

    # ---------- payments and refunds (records only) ----------
    def _account(self, booking: Booking, player: Player) -> Account:
        return Account(
            booking.id, player.id, player.name, booking.amount_due(player), self._ledger.net_paid(booking.id, player.id)
        )

    def get_account(self, booking_id: str, player_id: str) -> Account:
        return self._account(self.get_booking(booking_id), self.get_player(player_id))

    def accounts(self, booking_id: str | None = None) -> list[Account]:
        """Every account that owes something or holds money, for one booking or for all of them."""
        bookings = [self.get_booking(booking_id)] if booking_id else list(self._bookings.values())
        result = []
        for booking in bookings:
            ids = [p.id for p in booking.participants] + self._ledger.player_ids(booking.id)
            for player_id in dict.fromkeys(ids):
                account = self._account(booking, self.get_player(player_id))
                if account.due or account.paid:
                    result.append(account)
        return result

    def payment_status(self, booking_id: str, player_id: str | None = None) -> str:
        """Status of one player's account, or of the whole booking when no player is given."""
        if player_id is not None:
            return self.get_account(booking_id, player_id).status
        return combine_statuses(account.status for account in self.accounts(booking_id))

    def outstanding(self) -> list[Account]:
        """Accounts that still owe money (cancelled bookings owe nothing)."""
        return [a for a in self.accounts() if a.balance > 0]

    def refunds_due(self) -> list[Account]:
        """Accounts where the academy holds money it must give back."""
        return [a for a in self.accounts() if a.balance < 0]

    @property
    def payments(self) -> tuple:
        return self._ledger.entries

    def payments_for(self, booking_id: str) -> list[Payment]:
        self.get_booking(booking_id)
        return self._ledger.for_booking(booking_id)

    def total_received(self) -> int:
        """Money in minus money out."""
        return self._ledger.total()

    def received_by_method(self) -> dict[str, int]:
        return self._ledger.by_method()

    @_notifies
    def record_payment(self, booking_id: str, player_id: str, amount: int, method: str = "cash") -> Payment:
        """Record money received from one player for one booking. Never more than they owe."""
        booking = self.get_booking(booking_id)
        player = self.get_player(player_id)
        amount = validate_amount(amount)
        method = validate_method(method)
        if not booking.is_active:
            raise PaymentError(f"Booking {booking_id} is cancelled, so no payment can be recorded.")
        account = self._account(booking, player)
        if account.due == 0:
            raise PaymentError(f"{player.name} owes nothing on booking {booking_id}.")
        if account.balance == 0:
            raise PaymentError(f"{player.name} has already paid {format_ugx(account.due)} in full.")
        if amount > account.balance:
            raise PaymentError(
                f"{format_ugx(amount)} is more than {player.name} still owes ({format_ugx(account.balance)})."
            )
        payment = Payment(self._new_id("T"), booking_id, player_id, amount, method, self._clock(), PAYMENT)
        self._ledger.add(payment)
        return payment

    @_notifies
    def record_refund(self, booking_id: str, player_id: str, amount: int, method: str = "cash") -> Payment:
        """Record money given back. Only possible while a refund is due, and never more than it."""
        booking = self.get_booking(booking_id)
        player = self.get_player(player_id)
        amount = validate_amount(amount)
        method = validate_method(method)
        account = self._account(booking, player)
        if account.balance >= 0:
            raise PaymentError(f"No refund is due to {player.name} on booking {booking_id}.")
        if amount > -account.balance:
            raise PaymentError(
                f"{format_ugx(amount)} is more than the refund due of {format_ugx(-account.balance)}."
            )
        refund = Payment(self._new_id("T"), booking_id, player_id, amount, method, self._clock(), REFUND)
        self._ledger.add(refund)
        return refund

    # ---------- availability ----------
    def available_start_times(self, day: date) -> dict[int, list[time]]:
        """Free start times per court id for the given day (past times are skipped)."""
        result: dict[int, list[time]] = {court.id: [] for court in self._courts}
        step = timedelta(minutes=config.START_INTERVAL_MINUTES)
        current = datetime.combine(day, config.OPENING_TIME)
        last_start = datetime.combine(day, config.CLOSING_TIME) - config.SESSION_DURATION
        now = self._clock()
        while current <= last_start:
            if current > now:
                end = current + config.SESSION_DURATION
                for court in self._courts:
                    if court.is_free(current, end):
                        result[court.id].append(current.time())
            current += step
        return result

    def open_shared_sessions(self, day: date) -> list[IndividualSession]:
        """Coached sessions on that day with one player in them and a seat still free."""
        return [
            b
            for b in self.active_bookings
            if isinstance(b, IndividualSession)
            and b.coach is not None
            and b.start.date() == day
            and not b.is_full
        ]

    # ---------- saving and loading ----------
    def to_dict(self) -> dict:
        """Everything as plain data, ready to be written as JSON."""
        return {
            "version": self.FORMAT_VERSION,
            "counters": dict(self._counters),
            "players": [p.to_dict() for p in self._players.values()],
            "coaches": [c.to_dict() for c in self._coaches.values()],
            "bookings": [b.to_dict() for b in self._bookings.values()],
            "payments": [p.to_dict() for p in self._ledger.entries],
        }

    @classmethod
    def from_dict(cls, data: dict, clock: Callable[[], datetime] = datetime.now) -> BookingSystem:
        """Rebuild a system from saved data. Anything invalid raises StorageError.

        Loading skips the "not in the past" check, so earlier bookings load normally,
        but every other rule is still checked (a court cannot hold overlapping bookings,
        a session cannot hold three players, and so on).
        """
        try:
            return cls._build(data, clock)
        except StorageError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError, BookingError) as error:
            raise StorageError(f"The saved data is not valid ({type(error).__name__}: {error}).") from None

    @classmethod
    def _build(cls, data: dict, clock: Callable[[], datetime]) -> BookingSystem:
        if not isinstance(data, dict):
            raise StorageError("The saved data is not valid (it is not a JSON object).")
        if data.get("version") != cls.FORMAT_VERSION:
            raise StorageError(
                f"The saved data has version {data.get('version')!r}; this program reads version {cls.FORMAT_VERSION}."
            )
        system = cls(clock)
        for item in data["players"]:
            player = Player.from_dict(item)
            if player.id in system._players:
                raise StorageError(f"Player id {player.id} appears twice.")
            system._players[player.id] = player
        for item in data["coaches"]:
            coach = Coach.from_dict(item)
            if coach.id in system._coaches:
                raise StorageError(f"Coach id {coach.id} appears twice.")
            system._coaches[coach.id] = coach
        for item in data["bookings"]:
            court = system.get_court(item["court"])
            if item["type"] == IndividualSession.TYPE:
                booking = IndividualSession.from_dict(item, court, system.get_player, system.get_coach)
            elif item["type"] == FullCourtBooking.TYPE:
                booking = FullCourtBooking.from_dict(item, court, system.get_player)
            else:
                raise StorageError(f"Unknown booking type {item['type']!r}.")
            if booking.id in system._bookings:
                raise StorageError(f"Booking id {booking.id} appears twice.")
            if booking.is_active:
                court.add_booking(booking)  # refuses overlapping bookings in a damaged file
            system._bookings[booking.id] = booking
        for item in data["payments"]:
            payment = Payment.from_dict(item)
            system.get_booking(payment.booking_id)
            system.get_player(payment.player_id)
            system._ledger.add(payment)

        used = {
            "P": system._players,
            "C": system._coaches,
            "B": system._bookings,
            "T": {p.id: p for p in system._ledger.entries},
        }
        for prefix, ids in used.items():
            saved = data["counters"][prefix]
            if isinstance(saved, bool) or not isinstance(saved, int) or saved < 0:
                raise StorageError(f"The counter for {prefix} is not valid.")
            highest = max((int(i[1:]) for i in ids if i[:1] == prefix and i[1:].isdigit()), default=0)
            system._counters[prefix] = max(saved, highest)  # never hand out an id that is already used
        return system
