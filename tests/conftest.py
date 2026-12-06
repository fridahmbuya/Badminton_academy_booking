"""Shared fixtures. The clock is fixed so tests never depend on today's date."""

from datetime import datetime

import pytest

from cfk import BookingSystem

NOW = datetime(2026, 11, 1, 9, 0)  # "current time" for every test
SLOT = datetime(2026, 11, 2, 19, 0)  # a peak-hour slot the next day: 19:00-20:30


@pytest.fixture
def system():
    """A system with 8 players (P001-P008) and 2 coaches (C001, C002)."""
    s = BookingSystem(clock=lambda: NOW)
    for i in range(1, 9):
        s.register_player(f"Player{i}", "0772123456")
    s.register_coach("Brian", "0701555888", "singles")
    s.register_coach("Sara", "0701555999", "doubles")
    return s


@pytest.fixture
def slot():
    return SLOT
