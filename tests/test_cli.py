"""The menu is driven with scripted answers instead of a keyboard."""

from datetime import date

import pytest

from cfk import ANY_COACH
from cfk.cli import Menu, parse_date, parse_time


class Script:
    """Stands in for input() and print(): feeds answers in, records everything shown."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.shown = []

    def input(self, prompt=""):
        self.shown.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)

    def print(self, text=""):
        self.shown.append(str(text))

    @property
    def text(self):
        return "\n".join(self.shown)


def run_menu(system, *answers):
    script = Script(answers)
    Menu(system, script.input, script.print).run()
    return script.text


def day_of(slot):
    return slot.strftime("%Y-%m-%d")


# ---------- parsing ----------
def test_parse_date_accepts_dates_and_keywords():
    today = date(2026, 11, 1)
    assert parse_date("2026-11-02", today) == date(2026, 11, 2)
    assert parse_date("today", today) == today
    assert parse_date("Tomorrow", today) == date(2026, 11, 2)


@pytest.mark.parametrize("bad", ["02/11/2026", "tomorow", "2026-13-01", "abc"])
def test_parse_date_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        parse_date(bad, date(2026, 11, 1))


def test_parse_time():
    assert parse_time("19:00").hour == 19
    with pytest.raises(ValueError):
        parse_time("7pm")


# ---------- the menu loop ----------
def test_exit_says_goodbye(system):
    assert "Goodbye!" in run_menu(system, "0")


def test_unknown_option_is_explained(system):
    assert "Please enter a number from the menu." in run_menu(system, "99", "0")


def test_running_out_of_input_ends_cleanly(system):
    assert "Goodbye!" in run_menu(system)


def test_blank_answer_goes_back_to_the_menu(system):
    before = len(system.players)
    text = run_menu(system, "1", "", "0")
    assert "Cancelled" in text
    assert len(system.players) == before


# ---------- registration ----------
def test_register_player_retries_only_the_bad_field(system):
    before = len(system.players)
    text = run_menu(system, "1", "Aisha Nakato", "abc", "0772123456", "advanced", "0")
    assert "Phone number must have" in text
    assert len(system.players) == before + 1
    newest = system.players[-1]
    assert (newest.name, newest.phone, newest.skill_level) == ("Aisha Nakato", "0772123456", "advanced")


def test_skill_level_defaults_to_beginner(system):
    run_menu(system, "1", "Aisha Nakato", "0772123456", "", "0")
    assert system.players[-1].skill_level == "beginner"


def test_register_coach(system):
    before = len(system.coaches)
    run_menu(system, "2", "Coach Rita", "0700111222", "doubles", "0")
    assert len(system.coaches) == before + 1
    assert system.coaches[-1].specialisation == "doubles"


# ---------- booking through the menu ----------
def test_individual_booking_without_a_coach(system, slot):
    text = run_menu(system, "6", "P001", day_of(slot), "19:00", "1", "0")
    assert "Booked! B001" in text
    assert "UGX 30,000" in text


def test_invalid_start_time_is_reported_not_crashed(system, slot):
    text = run_menu(system, "6", "P001", day_of(slot), "19:15", "1", "0")
    assert "Could not complete that" in text
    assert system.bookings == ()


def test_unknown_player_is_asked_again(system, slot):
    text = run_menu(system, "6", "P999", "P001", day_of(slot), "19:00", "1", "0")
    assert "Player 'P999' was not found." in text
    assert len(system.bookings) == 1


def test_player_is_offered_a_shared_session_and_accepts(system, slot):
    system.book_individual("P001", slot, ANY_COACH)
    system.book_individual("P002", slot, ANY_COACH)  # both coaches now busy
    text = run_menu(system, "6", "P003", day_of(slot), "19:00", "2", "y", "0")
    assert "Share this session?" in text
    assert "UGX 40,000" in text
    shared = [b for b in system.active_bookings if len(b.participants) == 2]
    assert len(shared) == 1
    assert system.get_player("P003") in shared[0].participants


def test_player_can_decline_a_shared_session(system, slot):
    system.book_individual("P001", slot, ANY_COACH)
    system.book_individual("P002", slot, ANY_COACH)
    text = run_menu(system, "6", "P003", day_of(slot), "19:00", "2", "n", "0")
    assert "No booking was made." in text
    assert all(len(b.participants) == 1 for b in system.active_bookings)


def test_sparring_partner_cannot_be_the_same_player(system, slot):
    text = run_menu(system, "7", "P001", "P001", "P002", day_of(slot), "19:00", "0")
    assert "cannot be their own sparring partner" in text
    assert len(system.active_bookings) == 1  # the valid pair still got booked


def test_sparring_charges_each_player_30000(system, slot):
    text = run_menu(system, "7", "P001", "P002", day_of(slot), "19:00", "0")
    assert "each pay UGX 30,000" in text
    assert "total UGX 60,000" in text


def test_full_court_for_a_group_costs_a_flat_fee(system, slot):
    text = run_menu(system, "8", "P001", day_of(slot), "19:00", "1", "P002, p003", "0")
    assert "3 player(s). Flat fee UGX 150,000" in text
    assert len(system.active_bookings[0].participants) == 3


def test_full_court_with_no_free_court(system, slot):
    for court_id in (1, 2, 3, 4):
        system.book_full_court(f"P00{court_id}", court_id, slot)
    text = run_menu(system, "8", "P005", day_of(slot), "19:00", "0")
    assert "No court is free" in text


# ---------- viewing ----------
def test_availability_grid_marks_busy_slots(system, slot):
    system.book_full_court("P001", 1, slot)
    text = run_menu(system, "5", day_of(slot), "0")
    assert "Court 1" in text
    assert "BUSY" in text
    assert "free" in text


def test_court_view_lists_the_days_bookings(system, slot):
    system.book_individual("P001", slot, "C001")
    text = run_menu(system, "4", day_of(slot), "0")
    assert "19:00-20:30" in text
    assert "coach Brian" in text
    assert "Court 4: no bookings" in text


def test_booking_records_show_cancelled_bookings(system, slot):
    booking = system.book_individual("P001", slot)
    system.cancel_booking(booking.id)
    text = run_menu(system, "9", "1", "0")
    assert "[CANCELLED]" in text


def test_records_for_one_player(system, slot):
    system.book_individual("P001", slot)
    system.book_individual("P002", slot)
    text = run_menu(system, "9", "4", "P002", "0")
    assert "Player2" in text
    assert "1 booking(s)" in text


# ---------- cancelling ----------
def test_cancel_a_whole_booking(system, slot):
    booking = system.book_individual("P001", slot)
    text = run_menu(system, "10", booking.id, "y", "0")
    assert "cancelled and the court is free again" in text
    assert system.active_bookings == ()


def test_cancel_one_player_of_a_shared_session(system, slot):
    system.book_individual("P001", slot, "C001")
    system.book_individual("P002", slot, "C001")
    text = run_menu(system, "10", "B001", "P002", "y", "0")
    assert "continues with the remaining player" in text
    assert [p.id for p in system.get_booking("B001").participants] == ["P001"]


def test_cancel_can_be_called_off_at_the_confirmation(system, slot):
    booking = system.book_individual("P001", slot)
    text = run_menu(system, "10", booking.id, "n", "0")
    assert "Nothing was cancelled." in text
    assert booking.is_active


# ---------- reports and demo ----------
def test_reports_option_prints_the_management_report(system, slot):
    system.book_full_court("P001", 1, slot)
    text = run_menu(system, "14", "0")
    assert "MANAGEMENT REPORT" in text
    assert "UGX 150,000" in text


def test_demo_data_option_fills_the_system(system):
    text = run_menu(system, "15", "y", "0")
    assert "sample booking requests were accepted" in text
    assert len(system.bookings) > 20


# ---------- review fixes shown through the menu ----------
def test_registering_the_same_person_twice_is_refused_politely(system):
    before = len(system.players)
    text = run_menu(system, "1", "Aisha Nakato", "0772123999", "", "1", "aisha nakato", "0772-123-999", "", "0")
    assert "already registered as P009" in text
    assert len(system.players) == before + 1


def test_phone_made_only_of_dashes_is_asked_again(system):
    text = run_menu(system, "1", "Aisha Nakato", "-------", "0772123999", "", "0")
    assert "7-15 digits" in text
    assert system.players[-1].phone == "0772123999"


def test_menu_cancels_a_full_court_as_a_whole(system, slot):
    booking = system.book_full_court("P001", 1, slot, ("P002",))
    text = run_menu(system, "10", booking.id, "y", "0")
    assert "cancelled and the court is free again" in text


def test_share_prompt_uses_the_single_sharing_wording(system, slot):
    system.book_individual("P001", slot, ANY_COACH)
    system.book_individual("P002", slot, ANY_COACH)
    text = run_menu(system, "6", "P003", day_of(slot), "19:00", "2", "n", "0")
    assert "no court and coach you would accept are both free" in text
    assert "Every matching coach" not in text


def test_report_shows_occupancy_by_hour_and_booked_value(system, slot):
    system.book_individual("P001", slot)
    text = run_menu(system, "14", "0")
    assert "COURT OCCUPANCY BY HOUR" in text
    assert "BOOKED VALUE" in text


# ---------- payments through the menu ----------
from cfk.cli import parse_amount  # noqa: E402


@pytest.mark.parametrize("raw, expected", [("30000", 30000), ("30,000", 30000), ("UGX 30,000", 30000), (" ugx30 000 ", 30000)])
def test_amounts_can_be_typed_in_several_ways(raw, expected):
    assert parse_amount(raw) == expected


@pytest.mark.parametrize("raw", ["0", "-5", "12.5", "abc", "", "UGX"])
def test_bad_amounts_are_rejected(raw):
    with pytest.raises(ValueError, match="positive whole number"):
        parse_amount(raw)


def test_recording_a_payment_shows_the_balance(system, slot):
    system.book_individual("P001", slot)
    text = run_menu(system, "11", "B001", "P001", "10000", "", "0")
    assert "Recorded T001: UGX 10,000 by cash" in text
    assert "still owes UGX 20,000 (part paid)" in text
    assert system.total_received() == 10_000


def test_payment_by_mobile_money_with_a_formatted_amount(system, slot):
    system.book_individual("P001", slot)
    text = run_menu(system, "11", "B001", "P001", "UGX 30,000", "mobile money", "0")
    assert "by mobile money" in text and "(paid)" in text
    assert system.received_by_method()["mobile money"] == 30_000


def test_bad_amount_and_bad_method_are_asked_again(system, slot):
    system.book_individual("P001", slot)
    text = run_menu(system, "11", "B001", "P001", "lots", "5000", "bitcoin", "card", "0")
    assert "Enter a positive whole number" in text
    assert "Payment method must be one of" in text
    assert system.received_by_method()["card"] == 5_000


def test_only_players_who_owe_can_be_chosen(system, slot):
    system.book_full_court("P003", 3, slot, ("P004",))
    text = run_menu(system, "11", "B001", "P004", "P003", "150000", "", "0")
    assert "Choose one of: P003" in text
    assert system.payment_status("B001") == "paid"


def test_overpaying_through_the_menu_is_refused_politely(system, slot):
    system.book_individual("P001", slot)
    text = run_menu(system, "11", "B001", "P001", "30001", "", "0")
    assert "Could not complete that" in text and "still owes" in text
    assert system.payments == ()


def test_payment_on_a_cancelled_booking_or_when_nothing_is_owed(system, slot):
    system.book_individual("P001", slot)
    system.record_payment("B001", "P001", 30_000)
    assert "Nobody owes anything" in run_menu(system, "11", "B001", "0")
    system.cancel_booking("B001")
    assert "is cancelled" in run_menu(system, "11", "B001", "0")


def test_cancelling_after_paying_shows_the_refund_due(system, slot):
    system.book_individual("P001", slot)
    system.record_payment("B001", "P001", 30_000)
    text = run_menu(system, "10", "B001", "y", "0")
    assert "Refund due: Player1 (P001) is owed UGX 30,000. Record it with option 12." in text
    assert "[CANCELLED] [refund due]" in run_menu(system, "9", "1", "0")


def test_recording_a_refund_in_two_parts(system, slot):
    system.book_individual("P001", slot)
    system.record_payment("B001", "P001", 30_000)
    system.cancel_booking("B001")
    text = run_menu(system, "12", "B001", "P001", "10000", "", "0")
    assert "refunded UGX 10,000" in text and "UGX 20,000 is still due back to Player1" in text
    text = run_menu(system, "12", "B001", "P001", "20000", "card", "0")
    assert "still due back" not in text
    assert system.refunds_due() == []
    assert system.total_received() == 0


def test_refund_option_when_nothing_is_due(system, slot):
    assert "No refunds are due." in run_menu(system, "12", "0")
    system.book_individual("P001", slot)
    system.record_payment("B001", "P001", 30_000)
    system.book_individual("P002", slot.replace(hour=10))
    system.record_payment("B002", "P002", 30_000)
    system.cancel_booking("B002")
    assert "No refund is due on B001" in run_menu(system, "12", "B001", "0")


def test_records_show_each_bookings_payment_status(system, slot):
    system.book_individual("P001", slot)
    system.book_individual("P002", slot.replace(hour=10))
    system.record_payment("B002", "P002", 30_000)
    text = run_menu(system, "9", "2", "0")
    assert "[unpaid]" in text and "[paid]" in text


def test_view_payments_lists_owed_refunds_and_history(system, slot):
    assert "Nobody owes anything." in run_menu(system, "13", "1", "0")
    assert "No refunds are due." in run_menu(system, "13", "2", "0")
    assert "No payments have been recorded yet." in run_menu(system, "13", "3", "0")
    system.book_individual("P001", slot)
    system.book_individual("P002", slot.replace(hour=10))
    system.record_payment("B001", "P001", 10_000, "card")
    system.record_payment("B002", "P002", 30_000)
    system.cancel_booking("B002")
    owed = run_menu(system, "13", "1", "0")
    assert "P001 Player1: owes UGX 30,000, paid UGX 10,000, balance UGX 20,000 (part paid)  [B001]" in owed
    assert "Received (net of refunds): UGX 40,000" in owed and "Refunds due: UGX 30,000" in owed
    assert "P002 Player2" in run_menu(system, "13", "2", "0")
    history = run_menu(system, "13", "3", "0")
    assert "T001" in history and "T002" in history and "paid UGX 10,000 by card" in history
    one = run_menu(system, "13", "4", "B001", "0")
    assert "B001: part paid" in one and "T001" in one and "T002" not in one


def test_menu_lists_the_new_options(system):
    text = run_menu(system, "0")
    for label in ("Record a payment", "Record a refund", "View payments and balances", "Reports and analytics", "Load demo data"):
        assert label in text


def test_the_data_note_is_shown_under_the_title(system):
    script = Script(["0"])
    Menu(system, script.input, script.print, data_note="Saving automatically to x.json").run()
    assert "Saving automatically to x.json" in script.text


def test_default_input_and_print_are_looked_up_when_used(system, monkeypatch, capsys):
    answers = iter(["0"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    Menu(system).run()
    assert "Goodbye!" in capsys.readouterr().out
