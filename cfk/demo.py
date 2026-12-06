"""Sample data so the menu, reports and your demo have something to show.

Every booking goes through the normal BookingSystem methods, so all the usual
rules apply; a random attempt that breaks a rule is simply skipped.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta

from . import config
from .analytics import Analytics
from .exceptions import BookingError
from .system import ANY_COACH, BookingSystem

PLAYER_NAMES = [
    ("Aisha Nakato", "beginner"),
    ("Brian Okello", "intermediate"),
    ("Charity Namuli", "advanced"),
    ("David Mugisha", "beginner"),
    ("Esther Akello", "intermediate"),
    ("Felix Ssemwogerere", "advanced"),
    ("Grace Atim", "beginner"),
    ("Hassan Kiggundu", "intermediate"),
    ("Irene Nabirye", "beginner"),
    ("Joseph Opio", "advanced"),
    ("Kevin Mwesigwa", "intermediate"),
    ("Linda Achieng", "beginner"),
    ("Moses Tumusiime", "advanced"),
    ("Naomi Auma", "beginner"),
]

COACH_NAMES = [
    ("Coach Patrick", "singles"),
    ("Coach Rita", "doubles"),
    ("Coach Samuel", "fitness and footwork"),
]


def load_demo_data(system: BookingSystem, days: int = 7, seed: int = 2026) -> int:
    """Load the demo data, saving once at the end instead of after each of the ~100 changes."""
    with system.batched_changes():
        return _load_demo_data(system, days, seed)


def _load_demo_data(system: BookingSystem, days: int, seed: int) -> int:
    """Register sample people and make sample bookings for the next `days` days.

    Also records sample payments, and cancels three paid bookings so that refunds are due.
    Returns the number of booking requests accepted. A player who joins someone
    else's shared session counts here but adds no new booking record, so the
    number of bookings in the system can be slightly lower. The same seed always
    gives the same data.
    """
    rng = random.Random(seed)
    before = list(system.bookings)
    base_phone = 700_000_000 + len(system.players) * 111
    player_ids = []
    for index, (name, level) in enumerate(PLAYER_NAMES):
        player = system.register_player(name, f"0{base_phone + index * 7919}", level)
        player_ids.append(player.id)
    for index, (name, focus) in enumerate(COACH_NAMES):
        system.register_coach(name, f"0{base_phone + 50_000 + index * 4003}", focus)

    created = 0
    tomorrow = system.now().date() + timedelta(days=1)
    step = timedelta(minutes=config.START_INTERVAL_MINUTES)
    last_start_time = (datetime.combine(tomorrow, config.CLOSING_TIME) - config.SESSION_DURATION).time()

    for offset in range(days):
        day = tomorrow + timedelta(days=offset)
        slot = datetime.combine(day, config.OPENING_TIME)
        while slot.time() <= last_start_time:
            peak = Analytics.is_peak_start(slot.time())
            attempts = 3 if peak else 1
            chance = 0.9 if peak else 0.3
            for _ in range(attempts):
                if rng.random() < chance and _try_booking(system, rng, player_ids, slot):
                    created += 1
            slot += step
    _add_sample_payments(system, rng, skip={b.id for b in before})
    return created


def _add_sample_payments(system: BookingSystem, rng: random.Random, skip: set[str] = frozenset()) -> None:
    """Most players pay in full, some pay half, some have not paid; three paid bookings are cancelled
    afterwards so the demo also shows refunds that are due.

    Bookings in `skip` (those that existed before the demo was loaded) are left alone, so loading the
    demo twice, or onto real data, never touches existing payments."""
    for booking in system.active_bookings:
        if booking.id in skip:
            continue
        for player in booking.participants:
            due = booking.amount_due(player)
            if not due or system.get_account(booking.id, player.id).paid:
                continue
            roll = rng.random()
            method = rng.choice(config.PAYMENT_METHODS)
            if roll < 0.65:
                system.record_payment(booking.id, player.id, due, method)
            elif roll < 0.80:
                system.record_payment(booking.id, player.id, due // 2 // 1000 * 1000, method)
    paid = [b for b in system.active_bookings if b.id not in skip and system.payment_status(b.id) == "paid"]
    for booking in rng.sample(paid, min(3, len(paid))):
        system.cancel_booking(booking.id)


def _try_booking(system: BookingSystem, rng: random.Random, player_ids: list[str], slot: datetime) -> bool:
    kind = rng.choices(["coached", "plain", "sparring", "full"], weights=[40, 15, 15, 30])[0]
    chosen = rng.sample(player_ids, 3 if kind == "full" else 2)
    try:
        if kind == "coached":
            system.book_individual(chosen[0], slot, ANY_COACH)
        elif kind == "plain":
            system.book_individual(chosen[0], slot)
        elif kind == "sparring":
            system.book_sparring(chosen[0], chosen[1], slot)
        else:
            court_id = rng.choice([court.id for court in system.courts])
            system.book_full_court(chosen[0], court_id, slot, tuple(chosen[1:]))
    except BookingError:
        return False
    return True