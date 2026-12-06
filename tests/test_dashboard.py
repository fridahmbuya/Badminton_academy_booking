"""The dashboard's logic: filters, figures, the day schedule and the academy colours."""

from datetime import date, datetime, time

import pytest

from cfk import ANY_COACH, BookingSystem
from cfk.analytics import COACHED, FULL_COURT, NON_COACHED, Analytics
from cfk import dashboard as d


@pytest.fixture
def week(system, slot):
    """Mon 2 Nov: coached B001 19:00 (P001, 40k, unpaid) + full court B002 19:00 (P003, 150k, paid)
    + sparring B003 10:00 (60k). Tue 3 Nov: coached B004 08:00 (P007, 40k)."""
    system.book_individual("P001", slot, ANY_COACH)
    system.book_full_court("P003", 4, slot, ("P004",))
    system.book_sparring("P005", "P006", slot.replace(hour=10))
    system.book_individual("P007", slot.replace(day=3, hour=8), ANY_COACH)
    system.record_payment("B002", "P003", 150_000)
    return system


MON, TUE = date(2026, 11, 2), date(2026, 11, 3)


# ---------- filters ----------
def test_filter_by_date_range_is_inclusive(week):
    assert [b.id for b in d.filter_bookings(week, MON, MON)] == ["B003", "B001", "B002"]
    assert [b.id for b in d.filter_bookings(week, TUE, TUE)] == ["B004"]
    assert len(d.filter_bookings(week, MON, TUE)) == 4
    assert d.filter_bookings(week, date(2026, 12, 1), date(2026, 12, 2)) == []


def test_filter_by_booking_type(week):
    assert [b.id for b in d.filter_bookings(week, MON, TUE, [FULL_COURT])] == ["B002"]
    assert [b.id for b in d.filter_bookings(week, MON, TUE, [NON_COACHED])] == ["B003"]
    assert [b.id for b in d.filter_bookings(week, MON, TUE, [COACHED])] == ["B001", "B004"]  # Monday before Tuesday
    assert d.filter_bookings(week, MON, TUE, []) == []


def test_results_are_in_time_order_and_cancelled_bookings_are_left_out(week):
    week.cancel_booking("B003")
    found = d.filter_bookings(week, MON, TUE)
    assert [b.id for b in found] == ["B001", "B002", "B004"]
    assert found == sorted(found, key=lambda b: (b.start, b.court.id))


def test_default_range_covers_the_booked_days_or_the_coming_week(week, system):
    assert d.default_range(week) == (MON, TUE)
    empty = BookingSystem(clock=lambda: datetime(2026, 11, 1, 9, 0))
    assert d.default_range(empty) == (date(2026, 11, 1), date(2026, 11, 7))


# ---------- figures ----------
def test_figures_for_the_chosen_bookings(week):
    everything = d.figures(week, d.filter_bookings(week, MON, TUE))
    assert everything == d.Figures(bookings=4, players=6, booked_value=290_000, paid=150_000, owed=140_000, peak_bookings=2)


def test_figures_follow_the_filter(week):
    monday = d.figures(week, d.filter_bookings(week, MON, MON))
    assert (monday.bookings, monday.booked_value, monday.owed) == (3, 250_000, 100_000)
    assert d.figures(week, d.filter_bookings(week, MON, TUE, [FULL_COURT])).owed == 0


def test_figures_of_nothing_are_zero(week):
    assert d.figures(week, []) == d.Figures(0, 0, 0, 0, 0, 0)


def test_figures_agree_with_the_reports(week):
    numbers = d.figures(week, d.filter_bookings(week, MON, TUE))
    report = Analytics(week)
    assert numbers.booked_value == report.total_revenue()
    assert numbers.owed == report.outstanding_total()
    assert numbers.peak_bookings == len(report.peak_bookings())


def test_value_by_day_and_bookings_by_start(week):
    bookings = d.filter_bookings(week, MON, TUE)
    assert d.value_by_day(bookings) == {MON: 250_000, TUE: 40_000}
    counts = d.bookings_by_start(bookings)
    assert counts[time(19, 0)] == 2 and counts[time(10, 0)] == 1 and counts[time(8, 0)] == 1
    assert counts[time(14, 0)] == 0  # quiet times are present, with zero
    assert len(counts) == 26


def test_upcoming_lists_the_next_bookings_that_have_not_started(week):
    assert [b.id for b in d.upcoming(week, 2)] == ["B003", "B001"]
    assert d.upcoming(BookingSystem(), 3) == []


# ---------- peak colouring ----------
def test_peak_columns_split_values_so_peak_bars_can_be_red():
    labels, columns = d.peak_columns({time(10): 5, time(19): 7, time(20): 3}, d.is_peak_hour)
    assert labels == ["10:00", "19:00", "20:00"]
    assert columns[d.OFFPEAK_LABEL] == [5, 0, 0]
    assert columns[d.PEAK_LABEL] == [0, 7, 3]


def test_peak_hours_are_19_to_21_exclusive():
    assert [d.is_peak_hour(time(h)) for h in (18, 19, 20, 21)] == [False, True, True, False]


def test_start_times_are_coloured_by_overlapping_the_peak(week):
    counts = d.bookings_by_start(d.filter_bookings(week, MON, TUE))
    _, columns = d.peak_columns(counts, Analytics.is_peak_start)
    assert len(columns[d.PEAK_LABEL]) == len(columns[d.OFFPEAK_LABEL]) == 26
    assert columns[d.PEAK_LABEL][Analytics.start_times().index(time(18, 0))] == 0  # nothing starts at 18:00 here
    assert sum(columns[d.PEAK_LABEL]) == 2  # the two 19:00 bookings
    assert sum(columns[d.OFFPEAK_LABEL]) == 2


# ---------- the day schedule ----------
def test_day_grid_has_a_row_per_half_hour_and_a_cell_per_court(week):
    rows = d.day_grid(week, MON)
    assert len(rows) == 28
    assert rows[0][0] == time(8, 0) and rows[-1][0] == time(21, 30)
    assert all(len(cells) == 4 for _, _, cells in rows)


def test_a_booking_fills_its_three_half_hour_rows_and_starts_once(week):
    rows = {t: cells for t, _, cells in d.day_grid(week, MON)}
    first, second, third = rows[time(19, 0)][0], rows[time(19, 30)][0], rows[time(20, 0)][0]
    assert (first.booking_id, first.first) == ("B001", True)
    assert (second.booking_id, second.first) == ("B001", False)
    assert (third.booking_id, third.first) == ("B001", False)
    assert rows[time(20, 30)][0] is None  # the session ended at 20:30
    assert rows[time(18, 30)][0] is None


def test_cells_carry_kind_players_and_payment_status(week):
    cell = {t: cells for t, _, cells in d.day_grid(week, MON)}[time(19, 0)]
    assert cell[0] == d.Cell("B001", "Coached", "Player1", "unpaid", True)
    assert cell[3] == d.Cell("B002", "Full court", "Player3, Player4", "paid", True)
    sparring = next(c for c in {t: c for t, _, c in d.day_grid(week, MON)}[time(10, 0)] if c)
    assert sparring.kind == "Sparring" and sparring.players == "Player5, Player6"


def test_only_the_peak_rows_are_marked_as_peak(week):
    peak_rows = [t for t, peak, _ in d.day_grid(week, MON) if peak]
    assert peak_rows == [time(19, 0), time(19, 30), time(20, 0), time(20, 30)]


def test_other_days_and_cancelled_bookings_do_not_appear(week):
    week.cancel_booking("B001")
    rows = d.day_grid(week, MON)
    assert all(cell is None or cell.booking_id != "B001" for _, _, cells in rows for cell in cells)
    assert all(cell is None for _, _, cells in d.day_grid(week, date(2026, 11, 9)) for cell in cells)


def test_short_kind_names(week):
    assert [d.short_kind(week.get_booking(i)) for i in ("B001", "B002", "B003")] == ["Coached", "Full court", "Sparring"]
    week.book_individual("P002", datetime(2026, 11, 3, 12, 0))
    assert d.short_kind(week.get_booking("B005")) == "Solo"


# ---------- the HTML ----------
def test_schedule_html_has_a_header_per_court_and_colours_unpaid_bookings(week):
    page = d.schedule_html(week, MON)
    assert page.count("<th>Court ") == 4
    assert "cfk-unpaid" in page and "cfk-paid" in page
    assert 'class="cfk-peak"' in page
    assert "<b>B001</b> Coached" in page


def test_names_are_escaped_so_they_cannot_inject_html(system, slot):
    system.register_player("<script>alert(1)</script>", "0772999888")
    system.book_individual("P009", slot)
    page = d.schedule_html(system, date(2026, 11, 2))
    assert "<script>" not in page and "&lt;script&gt;" in page
    assert "&lt;b&gt;" in d.banner_html("<b>", "x")


def test_attention_items_list_refunds_first_and_cap_the_owed_list(week):
    week.cancel_booking("B002")
    week.record_payment("B001", "P001", 10_000)
    items = d.attention_items(week)
    assert items[0][0] == "red" and "Refund due" in items[0][1]
    assert all(level in ("red", "blue") for level, _ in items)
    assert d.attention_items(BookingSystem()) == []


def test_many_debts_are_summarised(system, slot):
    for index in range(7):
        system.book_individual(f"P00{index + 1}", slot.replace(hour=8 + index))
    items = d.attention_items(system)
    assert len(items) == 6 and "2 more accounts" in items[-1][1]


# ---------- the academy colours ----------
def test_the_palette_is_bright_blue_with_a_little_red():
    assert d.BLUE == "#0A5CFF" and d.RED == "#E5262B"
    assert d.BLUE in d.BRAND_CSS and d.RED in d.BRAND_CSS


def test_streamlit_theme_uses_the_same_blue():
    from pathlib import Path

    config = (Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml").read_text()
    assert f'primaryColor = "{d.BLUE}"' in config


def test_a_player_who_left_after_paying_does_not_reduce_what_is_owed(system, slot):
    system.book_individual("P001", slot, "C001")
    system.book_individual("P002", slot, "C001")
    system.record_payment("B001", "P002", 40_000)
    system.cancel_booking("B001", "P002")  # P002 leaves: a refund is due, the booking stays active
    numbers = d.figures(system, d.filter_bookings(system, MON, MON))
    assert numbers.owed == 40_000  # only P001 owes; P002's refund is not netted against it
    assert numbers.paid == 40_000


def test_upcoming_skips_bookings_that_have_already_started():
    now = {"value": datetime(2026, 11, 1, 9, 0)}
    system = BookingSystem(clock=lambda: now["value"])
    system.register_player("Aisha", "0772123456")
    system.register_player("Brian", "0772123457")
    system.book_individual("P001", datetime(2026, 11, 2, 10, 0))
    system.book_individual("P002", datetime(2026, 11, 2, 14, 0))
    now["value"] = datetime(2026, 11, 2, 12, 0)
    assert [b.id for b in d.upcoming(system)] == ["B002"]
