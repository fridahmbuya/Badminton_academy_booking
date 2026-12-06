from datetime import date, time

from cfk import ANY_COACH


def test_empty_day_lists_every_slot_for_every_court(system):
    free = system.available_start_times(date(2026, 11, 2))
    assert set(free) == {1, 2, 3, 4}
    # 08:00 to 20:30 inclusive in 30-minute steps = 26 start times
    assert all(len(times) == 26 for times in free.values())
    assert free[1][0] == time(8, 0)
    assert free[1][-1] == time(20, 30)


def test_booked_slots_disappear_from_that_court_only(system, slot):
    system.book_full_court("P001", 1, slot)
    free = system.available_start_times(slot.date())
    assert time(19, 0) not in free[1]
    assert time(18, 0) not in free[1]  # 18:00-19:30 overlaps the booking
    assert time(17, 30) in free[1]  # 17:30-19:00 ends as the booking starts
    assert time(19, 0) in free[2]


def test_past_times_are_not_offered(system):
    free = system.available_start_times(date(2026, 11, 1))  # "today" is 09:00
    assert time(8, 30) not in free[1]
    assert time(9, 30) in free[1]


def test_open_shared_sessions_lists_one_player_coached_sessions(system, slot):
    system.book_individual("P001", slot, ANY_COACH)
    system.book_individual("P002", slot)  # no coach: not shareable
    open_sessions = system.open_shared_sessions(slot.date())
    assert len(open_sessions) == 1
    assert open_sessions[0].coach is not None


def test_full_sessions_are_not_listed_as_open(system, slot):
    system.book_individual("P001", slot, "C001")
    system.book_individual("P002", slot, "C001")
    assert system.open_shared_sessions(slot.date()) == []
