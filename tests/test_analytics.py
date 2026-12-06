from datetime import date, time, timedelta

import pytest

from cfk import ANY_COACH, BookingSystem
from cfk.analytics import COACHED, FULL_COURT, NON_COACHED, Analytics


@pytest.fixture
def busy(system, slot):
    """Four bookings on one day: 2 at the 19:00 peak, 2 off-peak. Revenue UGX 290,000."""
    system.book_individual("P001", slot, ANY_COACH)  # 40,000  peak, coached
    system.book_full_court("P003", 4, slot)  # 150,000 peak, full court
    system.book_sparring("P005", "P006", slot.replace(hour=10))  # 60,000  non-coached
    system.book_individual("P007", slot.replace(hour=8), ANY_COACH)  # 40,000  coached
    return Analytics(system)


def test_total_revenue_adds_every_active_booking(busy):
    assert busy.total_revenue() == 290_000


def test_revenue_by_category(busy):
    assert busy.revenue_by_category() == {COACHED: 80_000, NON_COACHED: 60_000, FULL_COURT: 150_000}


def test_booking_counts(busy):
    counts = busy.booking_counts()
    assert counts["total"] == 4
    assert counts["active"] == 4
    assert counts["cancelled"] == 0
    assert counts[COACHED] == 2
    assert counts[FULL_COURT] == 1


def test_player_places_count_every_player(busy):
    assert busy.player_sessions() == 5  # 1 + 1 + 2 + 1


def test_revenue_by_day_groups_by_date(busy, slot):
    assert busy.revenue_by_day() == {slot.date(): 290_000}


def test_cancelled_bookings_leave_revenue_but_stay_in_the_count(system, busy):
    system.cancel_booking("B002")  # the full court
    assert busy.total_revenue() == 140_000
    counts = busy.booking_counts()
    assert counts["total"] == 4
    assert counts["cancelled"] == 1
    assert counts["active"] == 3


# ---------- peak hours ----------
@pytest.mark.parametrize(
    "start, expected",
    [
        (time(8, 0), False),
        (time(17, 30), False),  # 17:30-19:00 ends exactly as the peak begins
        (time(18, 0), True),
        (time(19, 0), True),
        (time(20, 30), True),  # starts inside the peak window
    ],
)
def test_peak_window_boundaries(start, expected):
    assert Analytics.is_peak_start(start) is expected


def test_peak_share_and_revenue(busy):
    assert busy.peak_share() == 0.5
    assert busy.peak_revenue() == 190_000


def test_busiest_start_time(busy):
    assert busy.busiest_start_time() == (time(19, 0), 2)


def test_demand_by_start_time_is_sorted(busy):
    assert list(busy.demand_by_start_time()) == [time(8, 0), time(10, 0), time(19, 0)]


# ---------- court utilisation (share of BOOKABLE hours) ----------
def test_bookable_hours_are_whole_sessions_back_to_back():
    # 14 open hours hold 9 sessions of 1.5 hours = 13.5 hours, so 100% is reachable
    assert Analytics._bookable_hours_per_day() == 13.5


def test_utilisation_is_booked_hours_over_bookable_hours(busy):
    usage = busy.court_utilisation()
    assert set(usage) == {1, 2, 3, 4}
    for share in usage.values():
        assert share == pytest.approx(1.5 / 13.5)


def test_a_court_booked_back_to_back_all_day_is_one_hundred_percent(system, slot):
    first = slot.replace(hour=8, minute=0)
    for index in range(9):  # 08:00, 09:30, ... 20:00
        system.book_full_court("P001", 1, first + index * timedelta(minutes=90))
    assert Analytics(system).court_utilisation()[1] == pytest.approx(1.0)


def test_shared_session_counts_once_for_its_court(system, slot):
    system.book_individual("P001", slot, "C001")
    system.book_individual("P002", slot, "C001")  # joins the same session
    usage = Analytics(system).court_utilisation()
    assert sum(usage.values()) == pytest.approx(1.5 / 13.5)


def test_utilisation_over_a_longer_period(system, slot):
    system.book_full_court("P001", 1, slot)
    usage = Analytics(system).court_utilisation(date(2026, 11, 2), date(2026, 11, 8))
    assert usage[1] == pytest.approx(1.5 / (7 * 13.5))
    assert usage[2] == 0


# ---------- occupancy by time of day (what shows demand) ----------
def test_occupancy_by_hour_follows_the_bookings(busy):
    hours = busy.occupancy_by_hour()
    assert list(hours)[0] == time(8) and list(hours)[-1] == time(21)
    assert len(hours) == 14
    assert hours[time(19)] == pytest.approx(2 / 4)  # two of four courts busy all hour
    assert hours[time(20)] == pytest.approx(1 / 4)  # both end at 20:30
    assert hours[time(10)] == pytest.approx(1 / 4)
    assert hours[time(11)] == pytest.approx(0.5 / 4)
    assert hours[time(14)] == 0


def test_peak_and_offpeak_occupancy(busy):
    assert busy.peak_occupancy() == pytest.approx(3 / 8)  # 3 court-hours of 4 courts x 2 hours
    assert busy.offpeak_occupancy() == pytest.approx(3 / 48)  # 3 court-hours of 4 courts x 12 hours


def test_a_booking_that_straddles_the_peak_is_split_between_peak_and_offpeak(system, slot):
    system.book_full_court("P001", 1, slot.replace(hour=18))  # 18:00-19:30
    report = Analytics(system)
    assert report.peak_occupancy() == pytest.approx(0.5 / 8)  # 19:00-19:30 only
    assert report.offpeak_occupancy() == pytest.approx(1.0 / 48)  # 18:00-19:00 only


def test_six_of_twenty_six_start_times_count_as_peak():
    assert Analytics.peak_start_counts() == (6, 26)


def test_occupancy_is_zero_without_bookings():
    empty = Analytics(BookingSystem())
    assert empty.peak_occupancy() == 0.0
    assert empty.offpeak_occupancy() == 0.0
    assert set(empty.occupancy_by_hour().values()) == {0.0}


# ---------- insights ----------
def test_insight_says_even_courts_reflect_the_allocation_rule(busy):
    notes = busy.insights()
    assert any("reflect that rule, not demand" in note for note in notes)


def test_insight_reports_the_gap_when_courts_differ(system, slot):
    system.book_full_court("P001", 1, slot)
    system.book_full_court("P002", 1, slot.replace(hour=10))
    system.book_full_court("P003", 1, slot.replace(hour=8))
    notes = Analytics(system).insights()
    assert any("gap between busiest and quietest court" in note for note in notes)
    assert not any("spare capacity" in note for note in notes)


def test_insight_compares_peak_with_offpeak_occupancy(busy):
    notes = busy.insights()
    assert any("38% booked during the peak window and 6% booked outside it" in note for note in notes)


# ---------- reports ----------
def test_empty_system_reports_zeros_without_crashing():
    empty = Analytics(BookingSystem())
    assert empty.total_revenue() == 0
    assert empty.peak_share() == 0.0
    assert empty.busiest_start_time() is None
    assert set(empty.court_utilisation().values()) == {0.0}
    assert "no bookings" in empty.insights()[0].lower()
    assert "MANAGEMENT REPORT" in empty.summary_report()


def test_summary_report_mentions_every_section(busy):
    report = busy.summary_report()
    for heading in (
        "BOOKINGS",
        "BOOKED VALUE",
        "DEMAND BY START TIME",
        "COURT OCCUPANCY BY HOUR",
        "COURT UTILISATION",
        "WHAT THIS MEANS",
    ):
        assert heading in report
    assert "UGX 290,000" in report
    assert "6 of 26 start times" in report
    assert "not demand" in report
    assert "REVENUE" not in report  # nothing has been paid, so it is booked value, not revenue


# ---------- payments ----------
def test_nothing_is_received_until_a_payment_is_recorded(busy):
    assert busy.total_received() == 0
    assert busy.outstanding_total() == 290_000
    assert busy.refunds_due_total() == 0
    assert busy.collection_rate() == 0.0
    assert busy.received_by_method() == {"cash": 0, "mobile money": 0, "card": 0}


def test_payment_figures_follow_the_ledger(system, busy):
    system.record_payment("B002", "P003", 150_000, "card")  # the full court, paid in full
    system.record_payment("B001", "P001", 10_000, "cash")  # part of 40,000
    assert busy.total_received() == 160_000
    assert busy.outstanding_total() == 130_000
    assert busy.collection_rate() == pytest.approx(160_000 / 290_000)
    assert busy.received_by_method() == {"cash": 10_000, "mobile money": 0, "card": 150_000}


def test_a_cancelled_paid_booking_is_a_refund_not_collected_revenue(system, busy):
    system.record_payment("B002", "P003", 150_000)
    system.cancel_booking("B002")
    assert busy.total_revenue() == 140_000  # the full court no longer counts
    assert busy.total_received() == 150_000  # but the money is still held
    assert busy.refunds_due_total() == 150_000
    assert busy.outstanding_total() == 140_000
    assert busy.collection_rate() == 0.0  # none of the active bookings has been paid
    system.record_refund("B002", "P003", 150_000)
    assert busy.total_received() == 0 and busy.refunds_due_total() == 0


def test_collection_rate_is_one_when_everything_is_paid(system, busy):
    for account in system.outstanding():
        system.record_payment(account.booking_id, account.player_id, account.balance)
    assert busy.outstanding_total() == 0
    assert busy.collection_rate() == pytest.approx(1.0)
    assert busy.total_received() == busy.total_revenue() == 290_000


def test_collection_rate_of_an_empty_system_is_zero():
    assert Analytics(BookingSystem()).collection_rate() == 0.0


def test_report_has_a_payments_section_and_insights_mention_money_owed(system, busy):
    system.record_payment("B002", "P003", 150_000, "mobile money")
    system.cancel_booking("B002")
    report = busy.summary_report()
    assert "PAYMENTS" in report
    assert "Received (net of refunds) : UGX 150,000" in report
    assert "Still owed                : UGX 140,000" in report
    assert "Refunds due               : UGX 150,000" in report
    assert "Mobile Money" in report
    notes = busy.insights()
    assert any("UGX 140,000 is still owed" in n for n in notes)
    assert any("UGX 150,000 is due back to players" in n for n in notes)


def test_no_payment_notes_when_nothing_is_owed_or_due(system, busy):
    for account in system.outstanding():
        system.record_payment(account.booking_id, account.player_id, account.balance)
    notes = busy.insights()
    assert not any("still owed" in n or "due back" in n for n in notes)
