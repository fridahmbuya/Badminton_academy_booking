"""Invalid bookings, overlapping reservations, court capacity and coach sharing."""

from datetime import datetime, timedelta

import pytest

from cfk import ANY_COACH, BookingSystem, FullCourtBooking, IndividualSession
from cfk.exceptions import (
    CancellationError,
    CoachUnavailableError,
    CourtUnavailableError,
    DoubleBookingError,
    DuplicateError,
    InvalidTimeError,
    NotFoundError,
    SessionFullError,
)


# ---------- invalid times ----------
@pytest.mark.parametrize(
    "start",
    [
        datetime(2026, 11, 2, 18, 15),  # not on a half-hour mark
        datetime(2026, 11, 2, 7, 30),  # before opening (08:00)
        datetime(2026, 11, 2, 21, 0),  # would end 22:30, after closing
        datetime(2026, 10, 1, 10, 0),  # in the past
    ],
)
def test_invalid_times_are_rejected(system, start):
    with pytest.raises(InvalidTimeError):
        system.book_individual("P001", start)


def test_last_possible_session_ends_exactly_at_closing(system):
    session = system.book_individual("P001", datetime(2026, 11, 2, 20, 30))
    assert session.end == datetime(2026, 11, 2, 22, 0)


def test_first_session_starts_at_opening(system):
    assert system.book_individual("P001", datetime(2026, 11, 2, 8, 0)).id


def test_unknown_ids_raise_not_found(system, slot):
    with pytest.raises(NotFoundError):
        system.book_individual("P999", slot)
    with pytest.raises(NotFoundError):
        system.book_full_court("P001", 9, slot)
    with pytest.raises(NotFoundError):
        system.book_individual("P001", slot, "C999")


# ---------- overlapping reservations ----------
def test_player_cannot_hold_two_overlapping_bookings(system, slot):
    system.book_individual("P001", slot)
    with pytest.raises(DoubleBookingError):
        system.book_individual("P001", slot + timedelta(minutes=30))


def test_back_to_back_sessions_are_allowed(system, slot):
    system.book_individual("P001", slot)
    second = system.book_individual("P001", slot + timedelta(minutes=90))
    assert second.start == slot + timedelta(minutes=90)


def test_full_court_cannot_overlap_existing_booking(system, slot):
    system.book_full_court("P001", 1, slot)
    with pytest.raises(CourtUnavailableError):
        system.book_full_court("P002", 1, slot + timedelta(minutes=60))


def test_every_group_member_is_checked_for_clashes(system, slot):
    system.book_individual("P002", slot)
    with pytest.raises(DoubleBookingError):
        system.book_full_court("P001", 1, slot, ("P002",))


def test_sparring_with_yourself_is_rejected(system, slot):
    with pytest.raises(ValueError):
        system.book_sparring("P001", "P001", slot)


# ---------- court capacity ----------
def test_only_four_courts_exist_so_fifth_booking_fails(system, slot):
    for i in range(1, 5):
        system.book_individual(f"P00{i}", slot)
    with pytest.raises(CourtUnavailableError):
        system.book_individual("P005", slot)


def test_each_booking_gets_a_different_court(system, slot):
    courts = {system.book_individual(f"P00{i}", slot).court.id for i in range(1, 5)}
    assert courts == {1, 2, 3, 4}


def test_full_court_on_taken_court_fails_but_other_courts_work(system, slot):
    system.book_full_court("P001", 1, slot)
    with pytest.raises(CourtUnavailableError):
        system.book_full_court("P002", 1, slot)
    assert system.book_full_court("P002", 2, slot).court.id == 2


def test_sparring_needs_an_empty_court(system, slot):
    for i in range(1, 5):
        system.book_full_court(f"P00{i}", i, slot)
    with pytest.raises(CourtUnavailableError):
        system.book_sparring("P005", "P006", slot)


def test_full_court_booking_blocks_the_court_for_individuals(system, slot):
    for court_id in (1, 2, 3, 4):
        system.book_full_court(f"P00{court_id}", court_id, slot)
    with pytest.raises(CourtUnavailableError):
        system.book_individual("P005", slot)


# ---------- coach sharing: free coach first, share only when all are busy ----------
def test_free_coach_gets_a_new_session(system, slot):
    first = system.book_individual("P001", slot, ANY_COACH)
    second = system.book_individual("P002", slot, ANY_COACH)
    assert first.id != second.id
    assert first.coach != second.coach


def test_player_shares_when_every_coach_is_busy(system, slot):
    system.book_individual("P001", slot, ANY_COACH)
    system.book_individual("P002", slot, ANY_COACH)
    shared = system.book_individual("P003", slot, ANY_COACH)
    assert len(shared.participants) == 2
    assert shared.is_full


def test_would_share_reports_without_booking(system, slot):
    system.book_individual("P001", slot, ANY_COACH)
    assert system.would_share("P002", slot, ANY_COACH) is None  # Sara is free
    system.book_individual("P002", slot, ANY_COACH)
    target = system.would_share("P003", slot, ANY_COACH)
    assert isinstance(target, IndividualSession)
    assert len(target.participants) == 1  # nothing was booked by the preview


def test_third_player_is_refused_once_all_sessions_are_full(system, slot):
    for pid in ("P001", "P002", "P003", "P004"):
        system.book_individual(pid, slot, ANY_COACH)
    with pytest.raises(CoachUnavailableError):
        system.book_individual("P005", slot, ANY_COACH)


def test_session_never_holds_more_than_two_players(system, slot):
    session = system.book_individual("P001", slot, "C001")
    system.book_individual("P002", slot, "C001")
    with pytest.raises(SessionFullError):
        session.add_player(system.get_player("P003"))


def test_specific_coach_busy_means_share_that_coachs_session(system, slot):
    first = system.book_individual("P001", slot, "C001")
    joined = system.book_individual("P002", slot, "C001")
    assert joined.id == first.id


def test_sharing_requires_the_same_start_time(system, slot):
    system.book_individual("P001", slot, "C001")
    with pytest.raises(CoachUnavailableError):
        system.book_individual("P002", slot + timedelta(minutes=30), "C001")


def test_coach_with_no_coaches_registered():
    from cfk import BookingSystem

    empty = BookingSystem(clock=lambda: datetime(2026, 11, 1, 9, 0))
    empty.register_player("Aisha", "0772123456")
    with pytest.raises(CoachUnavailableError):
        empty.book_individual("P001", datetime(2026, 11, 2, 19, 0), ANY_COACH)


# ---------- cancellation ----------
def test_cancelling_frees_the_court(system, slot):
    for i in range(1, 5):
        system.book_individual(f"P00{i}", slot)
    with pytest.raises(CourtUnavailableError):
        system.book_individual("P005", slot)  # all four courts are full
    system.cancel_booking("B001")
    assert system.book_individual("P005", slot).court.id == 1


def test_cancelled_booking_is_kept_for_records_but_not_active(system, slot):
    booking = system.book_individual("P001", slot)
    system.cancel_booking(booking.id)
    assert booking in system.bookings
    assert booking not in system.active_bookings
    assert booking.status == "cancelled"


def test_cancelling_twice_is_an_error(system, slot):
    booking = system.book_individual("P001", slot)
    system.cancel_booking(booking.id)
    with pytest.raises(NotFoundError):
        system.cancel_booking(booking.id)


def test_cancelling_one_player_keeps_the_shared_session(system, slot):
    system.book_individual("P001", slot, "C001")
    session = system.book_individual("P002", slot, "C001")
    system.cancel_booking(session.id, "P001")
    assert session.is_active
    assert [p.id for p in session.participants] == ["P002"]


def test_cancelling_last_player_cancels_the_session(system, slot):
    session = system.book_individual("P001", slot, "C001")
    system.cancel_booking(session.id, "P001")
    assert not session.is_active


def test_cancelled_full_court_can_be_rebooked(system, slot):
    booking = system.book_full_court("P001", 1, slot)
    system.cancel_booking(booking.id)
    assert isinstance(system.book_full_court("P002", 1, slot), FullCourtBooking)


# ---------- the sharing rule, in one sentence ----------
def test_sharing_rule_text_is_the_single_wording():
    from cfk.system import SHARING_RULE

    assert "their own session if a court and a coach they would accept are both free" in SHARING_RULE
    assert "one seat left" in SHARING_RULE


def test_specific_coach_busy_shares_even_though_another_coach_is_free(system, slot):
    # Brian is busy; Sara is free, but this player only accepts Brian, so they join Brian's session.
    first = system.book_individual("P001", slot, "C001")
    joined = system.book_individual("P002", slot, "C001")
    assert joined is first
    assert system._coach_is_free(system.get_coach("C002"), slot, slot + timedelta(minutes=90))


def test_no_free_court_means_a_coached_player_joins_instead(system, slot):
    # three full courts + one coached session = all four courts used, Sara is free but no court is
    for court_id in (2, 3, 4):
        system.book_full_court(f"P00{court_id}", court_id, slot)
    first = system.book_individual("P005", slot, ANY_COACH)
    joined = system.book_individual("P006", slot, ANY_COACH)
    assert joined is first


def test_plan_says_whether_it_joins_or_starts_a_session(system, slot):
    end = slot + timedelta(minutes=90)
    plan = system._plan_coached(slot, end, ANY_COACH, None)
    assert not plan.joins and plan.session is None
    assert plan.coach is not None and plan.court is not None
    system.book_individual("P001", slot, "C001")
    plan = system._plan_coached(slot, end, "C001", None)
    assert plan.joins and plan.session.coach.id == "C001"
    assert plan.coach is None and plan.court is None


# ---------- duplicate registrations ----------
def test_same_name_and_phone_cannot_be_registered_twice(system):
    system.register_player("Aisha Nakato", "0772 123 999")
    with pytest.raises(DuplicateError, match="already registered as P009"):
        system.register_player("  aisha nakato ", "0772-123-999")  # case, spaces and dashes ignored
    assert len(system.players) == 9


def test_same_name_with_a_different_phone_is_a_different_person(system):
    system.register_player("Aisha Nakato", "0772123999")
    assert system.register_player("Aisha Nakato", "0772123888").id == "P010"


def test_same_phone_with_a_different_name_is_allowed(system):
    # a parent may register two children with one phone number
    assert system.register_player("Child One", "0772123999").id == "P009"
    assert system.register_player("Child Two", "0772123999").id == "P010"


def test_duplicate_coaches_are_refused_too(system):
    with pytest.raises(DuplicateError):
        system.register_coach("brian", "0701 555 888")


def test_a_refused_duplicate_does_not_use_up_an_id(system):
    with pytest.raises(DuplicateError):
        system.register_coach("Brian", "0701555888")
    assert system.register_coach("Third Coach", "0701000111").id == "C003"


# ---------- cancellation rules ----------
def test_a_booking_that_has_started_cannot_be_cancelled():
    from datetime import datetime

    now = {"value": datetime(2026, 11, 1, 9, 0)}
    system = BookingSystem(clock=lambda: now["value"])
    system.register_player("Aisha", "0772123456")
    booking = system.book_individual("P001", datetime(2026, 11, 2, 19, 0))
    now["value"] = datetime(2026, 11, 2, 19, 0)  # the session starts right now
    with pytest.raises(CancellationError, match="already started"):
        system.cancel_booking(booking.id)
    assert booking.is_active


def test_a_future_booking_can_still_be_cancelled(system, slot):
    booking = system.book_individual("P001", slot)
    assert not system.cancel_booking(booking.id).is_active


def test_cancelling_one_player_of_a_full_court_is_refused(system, slot):
    booking = system.book_full_court("P001", 1, slot, ("P002", "P003"))
    with pytest.raises(CancellationError, match="only be cancelled as a whole"):
        system.cancel_booking(booking.id, "P002")
    assert booking.is_active and len(booking.participants) == 3


def test_a_full_court_can_still_be_cancelled_as_a_whole(system, slot):
    booking = system.book_full_court("P001", 1, slot, ("P002",))
    assert not system.cancel_booking(booking.id).is_active


def test_player_asking_for_one_coach_never_joins_another_coachs_session(system, slot):
    first = system.book_individual("P001", slot, "C001")  # Brian, with P001
    second = system.book_individual("P002", slot, "C002")  # Sara, with P002
    joined = system.book_individual("P003", slot, "C002")
    assert joined is second and joined is not first
    assert [p.id for p in first.participants] == ["P001"]
    # and the preview agrees with what booking then does
    assert system.would_share("P004", slot, "C001") is first
