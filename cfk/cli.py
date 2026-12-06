"""The terminal menu for CFK Badminton Academy.

Menu takes its input and output functions as parameters. By default they are
Python's input() and print(), but the tests pass in scripted answers instead,
so the whole menu can be tested without a keyboard.

Run it with `python main.py`. `--file PATH` chooses the data file and `--no-save`
works in memory only.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta
from typing import Callable

from . import config
from .analytics import Analytics
from .booking import Booking, IndividualSession, format_ugx
from .demo import load_demo_data
from .exceptions import BookingError, StorageError
from .payment import validate_method
from .person import validate_name, validate_phone, validate_skill_level
from .storage import DEFAULT_DATA_FILE, open_system
from .system import ANY_COACH, BookingSystem

DATE_HELP = "Date (YYYY-MM-DD, or 'today' / 'tomorrow')"
TIME_HELP = "Start time (24-hour HH:MM, on the hour or half hour, e.g. 19:00)"


class Cancelled(Exception):
    """The user left an answer blank, which means 'go back to the menu'."""


def parse_date(raw: str, today: date) -> date:
    word = raw.strip().lower()
    if word == "today":
        return today
    if word == "tomorrow":
        return today + timedelta(days=1)
    try:
        return datetime.strptime(raw.strip(), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("Use YYYY-MM-DD (for example 2026-11-02), or 'today' / 'tomorrow'.") from None


def parse_time(raw: str):
    try:
        return datetime.strptime(raw.strip(), "%H:%M").time()
    except ValueError:
        raise ValueError("Use 24-hour HH:MM, for example 19:00 or 18:30.") from None


def parse_amount(raw: str) -> int:
    """'30000', '30,000' and 'UGX 30,000' all mean thirty thousand."""
    text = raw.strip().lower().removeprefix("ugx").replace(",", "").replace(" ", "")
    if not text.isdigit() or int(text) <= 0:
        raise ValueError("Enter a positive whole number of UGX, for example 30000.")
    return int(text)


def one_of(options: tuple):
    def parse(raw: str) -> str:
        if raw not in options:
            raise ValueError(f"Please choose one of: {', '.join(options)}.")
        return raw

    return parse


class Menu:
    def __init__(
        self,
        system: BookingSystem | None = None,
        input_fn: Callable[[str], str] | None = None,
        output_fn: Callable[[str], None] | None = None,
        data_note: str = "",
    ):
        self.system = system or BookingSystem()
        # Looked up when used (not when defined), so a replaced input()/print() is honoured.
        self._input = input_fn or (lambda prompt="": input(prompt))
        self._print = output_fn or (lambda text="": print(text))
        self._data_note = data_note
        self._actions = {
            "1": ("Register a player", self.register_player),
            "2": ("Register a coach", self.register_coach),
            "3": ("View players and coaches", self.view_people),
            "4": ("View courts and their bookings for a day", self.view_courts),
            "5": ("Check availability", self.check_availability),
            "6": ("Book an individual session (with or without a coach)", self.book_individual),
            "7": ("Book a sparring session (two players, no coach)", self.book_sparring),
            "8": ("Book a full court", self.book_full_court),
            "9": ("View booking records", self.view_records),
            "10": ("Cancel a booking", self.cancel_booking),
            "11": ("Record a payment", self.record_payment),
            "12": ("Record a refund", self.record_refund),
            "13": ("View payments and balances", self.view_payments),
            "14": ("Reports and analytics", self.show_reports),
            "15": ("Load demo data", self.load_demo),
        }

    # ---------- input and output helpers ----------
    def _say(self, text: str = "") -> None:
        self._print(text)

    def _begin(self, title: str) -> None:
        self._say()
        self._say(f"--- {title} ---")
        self._say("(Leave an answer blank to go back to the menu.)")

    def ask(self, prompt: str, required: bool = True) -> str:
        raw = self._input(f"{prompt}: ").strip()
        if required and not raw:
            raise Cancelled
        return raw

    def ask_until(self, prompt: str, parse: Callable[[str], object]):
        """Keep asking until parse() accepts the answer. A blank answer cancels."""
        while True:
            raw = self.ask(prompt)
            try:
                return parse(raw)
            except (ValueError, BookingError) as error:
                self._say(f"  ! {error}")

    def ask_optional(self, prompt: str, parse: Callable[[str], object], default):
        """Like ask_until, but a blank answer means 'use the default' instead of cancelling."""
        while True:
            raw = self.ask(prompt, required=False)
            if not raw:
                return default
            try:
                return parse(raw)
            except (ValueError, BookingError) as error:
                self._say(f"  ! {error}")

    def ask_yes_no(self, prompt: str) -> bool:
        return self.ask_until(f"{prompt} (y/n)", one_of(("y", "n", "yes", "no"))).startswith("y")

    def ask_player(self, prompt: str = "Player ID (e.g. P001)"):
        return self.ask_until(prompt, lambda raw: self.system.get_player(raw.upper()))

    def ask_day(self) -> date:
        today = self.system.now().date()
        return self.ask_until(DATE_HELP, lambda raw: parse_date(raw, today))

    def ask_slot(self) -> datetime:
        day = self.ask_day()
        start_time = self.ask_until(TIME_HELP, parse_time)
        return datetime.combine(day, start_time)

    def _parse_partner(self, raw: str, player):
        partner = self.system.get_player(raw.upper())
        if partner == player:
            raise ValueError("A player cannot be their own sparring partner.")
        return partner

    def _parse_court(self, raw: str) -> int:
        if not raw.isdigit():
            raise ValueError("Enter the court number, for example 2.")
        return self.system.get_court(int(raw)).id

    def _show_people(self, people) -> None:
        for person in people:
            self._say(f"  {person}")

    def _booking_line(self, booking: Booking) -> str:
        if not booking.is_active:
            suffix = "  [CANCELLED]"
            if self.system.payment_status(booking.id) == "refund due":
                suffix += " [refund due]"
        else:
            suffix = f"  [{self.system.payment_status(booking.id)}]"
        return f"  {booking.describe()}{suffix}"

    def _show_bookings(self, bookings) -> None:
        bookings = list(bookings)
        if not bookings:
            self._say("  No bookings found.")
            return
        for booking in bookings:
            self._say(self._booking_line(booking))
        total = sum(b.price for b in bookings if b.is_active)
        self._say(f"  {len(bookings)} booking(s). Booked value of active ones: {format_ugx(total)}")

    # ---------- registration ----------
    def register_player(self) -> None:
        self._begin("Register a player")
        name = self.ask_until("Full name", validate_name)
        phone = self.ask_until("Phone number", validate_phone)
        level = self.ask_optional(
            "Skill level (beginner / intermediate / advanced) [beginner]", validate_skill_level, "beginner"
        )
        self._say(f"Registered: {self.system.register_player(name, phone, level)}")

    def register_coach(self) -> None:
        self._begin("Register a coach")
        name = self.ask_until("Full name", validate_name)
        phone = self.ask_until("Phone number", validate_phone)
        focus = self.ask("Specialisation (e.g. singles, doubles) [general]", required=False)
        self._say(f"Registered: {self.system.register_coach(name, phone, focus or 'general')}")

    def view_people(self) -> None:
        self._say()
        self._say("--- Players ---")
        if self.system.players:
            self._show_people(self.system.players)
        else:
            self._say("  None registered yet.")
        self._say("--- Coaches ---")
        if self.system.coaches:
            self._show_people(self.system.coaches)
        else:
            self._say("  None registered yet.")

    # ---------- courts and availability ----------
    def view_courts(self) -> None:
        self._begin("Courts and their bookings")
        day = self.ask_day()
        self._say(
            f"{config.NUM_COURTS} courts, open {config.OPENING_TIME:%H:%M}-{config.CLOSING_TIME:%H:%M}, "
            f"{day:%A %d %B %Y}:"
        )
        for court in self.system.courts:
            todays = [b for b in court.bookings if b.start.date() == day]
            self._say(f"  {court.name}:" + (" no bookings" if not todays else ""))
            for booking in todays:
                names = ", ".join(p.name for p in booking.participants)
                coach = ""
                if isinstance(booking, IndividualSession):
                    coach = f", coach {booking.coach.name}" if booking.coach else ", no coach"
                self._say(
                    f"      {booking.start:%H:%M}-{booking.end:%H:%M}  {booking.id}  "
                    f"{booking.kind}: {names}{coach}"
                )

    def check_availability(self) -> None:
        self._begin("Check availability")
        day = self.ask_day()
        free = {court_id: set(times) for court_id, times in self.system.available_start_times(day).items()}
        now = self.system.now()
        header = "  Start  " + "  ".join(f"Court {court.id}" for court in self.system.courts)
        self._say(f"Free start times on {day:%A %d %B %Y} (each session lasts 1.5 hours):")
        self._say(header)

        step = timedelta(minutes=config.START_INTERVAL_MINUTES)
        slot = datetime.combine(day, config.OPENING_TIME)
        last = datetime.combine(day, config.CLOSING_TIME) - config.SESSION_DURATION
        shown = 0
        while slot <= last:
            if slot > now:
                cells = "  ".join(
                    f"{'free' if slot.time() in free[court.id] else 'BUSY':<7}" for court in self.system.courts
                )
                self._say(f"  {slot:%H:%M}  {cells}")
                shown += 1
            slot += step
        if not shown:
            self._say("  No start times are left on that day.")

        open_sessions = self.system.open_shared_sessions(day)
        if open_sessions:
            self._say("Coached sessions with one seat still open (you can join one that has a coach you would accept):")
            for session in open_sessions:
                self._say(
                    f"  {session.id}: {session.start:%H:%M} {session.court.name}, "
                    f"coach {session.coach.name}, with {session.participants[0].name}"
                )

    # ---------- booking ----------
    def book_individual(self) -> None:
        self._begin("Book an individual session")
        player = self.ask_player()
        start = self.ask_slot()

        coached_price = config.PRICE_PER_PERSON_INDIVIDUAL + config.COACH_FEE_PER_PERSON
        self._say("Coaching options:")
        self._say(f"  1) No coach          {format_ugx(config.PRICE_PER_PERSON_INDIVIDUAL)}")
        self._say(f"  2) Any free coach    {format_ugx(coached_price)}")
        self._say(f"  3) A specific coach  {format_ugx(coached_price)}")
        option = self.ask_until("Choose 1, 2 or 3", one_of(("1", "2", "3")))

        coach_id = None
        if option == "2":
            coach_id = ANY_COACH
        elif option == "3":
            if not self.system.coaches:
                self._say("No coaches are registered yet.")
                return
            self._show_people(self.system.coaches)
            coach_id = self.ask_until("Coach ID (e.g. C001)", lambda raw: self.system.get_coach(raw.upper()).id)

        if coach_id is not None:
            shared = self.system.would_share(player.id, start, coach_id)
            if shared is not None:
                others = ", ".join(p.name for p in shared.participants)
                self._say(
                    f"At {start:%H:%M} no court and coach you would accept are both free, but "
                    f"{shared.coach.name} has a session on {shared.court.name} with {others}."
                )
                self._say(f"You can share it. Each player pays {format_ugx(shared.price_per_person)}.")
                if not self.ask_yes_no("Share this session?"):
                    self._say("No booking was made.")
                    return

        session = self.system.book_individual(player.id, start, coach_id)
        coach = session.coach.name if session.coach else "none"
        self._say(
            f"Booked! {session.id}: {session.court.name}, "
            f"{session.start:%a %d %b %Y %H:%M}-{session.end:%H:%M}"
        )
        self._say(f"  Coach: {coach}.  {player.name} pays {format_ugx(session.price_for(player))}.")

    def book_sparring(self) -> None:
        self._begin("Book a sparring session")
        player = self.ask_player("First player ID")
        partner = self.ask_until("Sparring partner ID", lambda raw: self._parse_partner(raw, player))
        start = self.ask_slot()
        session = self.system.book_sparring(player.id, partner.id, start)
        self._say(
            f"Booked! {session.id}: {session.court.name}, "
            f"{session.start:%a %d %b %Y %H:%M}-{session.end:%H:%M}"
        )
        self._say(
            f"  {player.name} and {partner.name} each pay "
            f"{format_ugx(session.price_per_person)} (total {format_ugx(session.price)})."
        )

    def book_full_court(self) -> None:
        self._begin("Book a full court")
        player = self.ask_player("Player ID of the person booking")
        start = self.ask_slot()
        end = start + config.SESSION_DURATION

        free_courts = [court for court in self.system.courts if court.is_free(start, end)]
        if not free_courts:
            self._say(f"No court is free at {start:%a %d %b %H:%M}.")
            return
        self._say("Free courts then: " + ", ".join(str(court.id) for court in free_courts))
        court_id = self.ask_until("Court number", self._parse_court)

        raw_ids = self.ask("IDs of the other players, separated by commas (blank for none)", required=False)
        others = tuple(item.strip().upper() for item in raw_ids.split(",") if item.strip())

        booking = self.system.book_full_court(player.id, court_id, start, others)
        count = len(booking.participants)
        self._say(
            f"Booked! {booking.id}: {booking.court.name}, "
            f"{booking.start:%a %d %b %Y %H:%M}-{booking.end:%H:%M}"
        )
        fee = f"  {count} player(s). Flat fee {format_ugx(booking.price)}"
        if count > 1:
            fee += f" (about {format_ugx(booking.price // count)} each if split equally)"
        self._say(fee + ".")

    # ---------- records and cancellation ----------
    def view_records(self) -> None:
        self._begin("Booking records")
        self._say("  1) All bookings, including cancelled ones")
        self._say("  2) Active bookings only")
        self._say("  3) Bookings on one date")
        self._say("  4) Bookings for one player")
        option = self.ask_until("Choose 1-4", one_of(("1", "2", "3", "4")))
        if option == "1":
            self._show_bookings(self.system.bookings)
        elif option == "2":
            self._show_bookings(self.system.active_bookings)
        elif option == "3":
            day = self.ask_day()
            self._show_bookings(b for b in self.system.bookings if b.start.date() == day)
        else:
            player = self.ask_player()
            self._show_bookings(b for b in self.system.bookings if player in b.participants)

    def cancel_booking(self) -> None:
        self._begin("Cancel a booking")
        booking = self.ask_until("Booking ID (e.g. B001)", lambda raw: self.system.get_booking(raw.upper()))
        self._say(self._booking_line(booking))

        player_id = None
        if isinstance(booking, IndividualSession) and len(booking.participants) > 1 and booking.is_active:
            self._say("This session is shared. You can remove one player and keep it for the other.")
            raw = self.ask("Player ID to remove (blank to cancel the whole session)", required=False)
            player_id = raw.upper() or None

        if not self.ask_yes_no("Are you sure"):
            self._say("Nothing was cancelled.")
            return
        result = self.system.cancel_booking(booking.id, player_id)
        if result.is_active:
            self._say(f"Player removed. {result.id} continues with the remaining player.")
        else:
            self._say(f"Booking {result.id} cancelled and the court is free again.")
        for account in self.system.refunds_due():
            if account.booking_id == result.id:
                self._say(
                    f"  Refund due: {account.player_name} ({account.player_id}) is owed "
                    f"{format_ugx(-account.balance)}. Record it with option 12."
                )

    # ---------- payments ----------
    @staticmethod
    def _account_line(account) -> str:
        return (
            f"  {account.player_id} {account.player_name}: owes {format_ugx(account.due)}, "
            f"paid {format_ugx(account.paid)}, balance {format_ugx(account.balance)} ({account.status})"
        )

    def _ask_account(self, accounts: list):
        by_id = {account.player_id: account for account in accounts}

        def parse(raw: str):
            try:
                return by_id[raw.upper()]
            except KeyError:
                raise ValueError(f"Choose one of: {', '.join(by_id)}.") from None

        for account in accounts:
            self._say(self._account_line(account))
        return self.ask_until("Player ID", parse)

    def _ask_money(self, account_balance: int):
        amount = self.ask_until(f"Amount in UGX (up to {account_balance:,})", parse_amount)
        method = self.ask_optional(
            f"Method ({' / '.join(config.PAYMENT_METHODS)}) [cash]", validate_method, "cash"
        )
        return amount, method

    def record_payment(self) -> None:
        self._begin("Record a payment")
        booking = self.ask_until("Booking ID (e.g. B001)", lambda raw: self.system.get_booking(raw.upper()))
        if not booking.is_active:
            self._say(f"{booking.id} is cancelled, so no payment can be recorded.")
            return
        owing = [a for a in self.system.accounts(booking.id) if a.balance > 0]
        if not owing:
            self._say("Nobody owes anything on this booking.")
            return
        account = self._ask_account(owing)
        amount, method = self._ask_money(account.balance)
        payment = self.system.record_payment(booking.id, account.player_id, amount, method)
        left = self.system.get_account(booking.id, account.player_id)
        self._say(f"Recorded {payment.id}: {format_ugx(payment.amount)} by {payment.method}.")
        self._say(f"  {account.player_name} still owes {format_ugx(left.balance)} ({left.status}).")

    def record_refund(self) -> None:
        self._begin("Record a refund")
        due = self.system.refunds_due()
        if not due:
            self._say("No refunds are due.")
            return
        booking = self.ask_until("Booking ID (e.g. B001)", lambda raw: self.system.get_booking(raw.upper()))
        here = [a for a in due if a.booking_id == booking.id]
        if not here:
            self._say(f"No refund is due on {booking.id}.")
            return
        account = self._ask_account(here)
        amount, method = self._ask_money(-account.balance)
        refund = self.system.record_refund(booking.id, account.player_id, amount, method)
        left = self.system.get_account(booking.id, account.player_id)
        self._say(f"Recorded {refund.id}: refunded {format_ugx(refund.amount)} by {refund.method}.")
        if left.balance < 0:
            self._say(f"  {format_ugx(-left.balance)} is still due back to {account.player_name}.")

    def view_payments(self) -> None:
        self._begin("Payments and balances")
        analytics = Analytics(self.system)
        self._say(
            f"  Received (net of refunds): {format_ugx(analytics.total_received())}   "
            f"Still owed: {format_ugx(analytics.outstanding_total())}   "
            f"Refunds due: {format_ugx(analytics.refunds_due_total())}"
        )
        self._say("  1) Who still owes money")
        self._say("  2) Refunds that are due")
        self._say("  3) Every payment and refund recorded")
        self._say("  4) Payments for one booking")
        option = self.ask_until("Choose 1-4", one_of(("1", "2", "3", "4")))
        if option == "1":
            rows = [self._account_line(a) + f"  [{a.booking_id}]" for a in self.system.outstanding()]
            empty = "Nobody owes anything."
        elif option == "2":
            rows = [self._account_line(a) + f"  [{a.booking_id}]" for a in self.system.refunds_due()]
            empty = "No refunds are due."
        elif option == "3":
            rows = [f"  {payment}" for payment in self.system.payments]
            empty = "No payments have been recorded yet."
        else:
            booking = self.ask_until("Booking ID (e.g. B001)", lambda raw: self.system.get_booking(raw.upper()))
            self._say(f"  {booking.id}: {self.system.payment_status(booking.id)}")
            rows = [self._account_line(a) for a in self.system.accounts(booking.id)]
            rows += [f"  {payment}" for payment in self.system.payments_for(booking.id)]
            empty = "Nothing has been charged or paid on this booking."
        for row in rows or [f"  {empty}"]:
            self._say(row)

    # ---------- reports and demo ----------
    def show_reports(self) -> None:
        self._say()
        self._say(Analytics(self.system).summary_report())

    def load_demo(self) -> None:
        self._begin("Load demo data")
        self._say("This adds sample players, coaches and a week of bookings starting tomorrow.")
        if not self.ask_yes_no("Continue"):
            return
        count = load_demo_data(self.system)
        self._say(f"Done: {count} sample booking requests were accepted. Try options 9, 13 and 14.")

    # ---------- main loop ----------
    def _show_menu(self) -> None:
        self._say()
        self._say("=" * 52)
        self._say("  CFK BADMINTON ACADEMY - BOOKING SYSTEM")
        self._say("=" * 52)
        if self._data_note:
            self._say(f"  {self._data_note}")
        for key, (label, _) in self._actions.items():
            self._say(f" {key:>2}  {label}")
        self._say("  0  Exit")

    def run(self) -> None:
        while True:
            self._show_menu()
            try:
                choice = self._input("Choose an option: ").strip()
                if choice == "0":
                    break
                action = self._actions.get(choice)
                if action is None:
                    self._say("Please enter a number from the menu.")
                    continue
                try:
                    action[1]()
                except Cancelled:
                    self._say("Cancelled. Back to the menu.")
                except (BookingError, ValueError) as error:
                    self._say(f"Could not complete that: {error}")
            except (EOFError, KeyboardInterrupt):
                self._say()
                break
        self._say("Goodbye!")


def main(argv: list[str] | None = None) -> int:
    """Start the menu. Returns 0 normally, or 1 if the data file is damaged (it is never overwritten)."""
    parser = argparse.ArgumentParser(description="CFK Badminton Academy booking system")
    parser.add_argument("--file", default=str(DEFAULT_DATA_FILE), help="the data file (default: %(default)s)")
    parser.add_argument("--no-save", action="store_true", help="work in memory only: nothing is loaded or saved")
    args = parser.parse_args(argv)

    if args.no_save:
        system, note = BookingSystem(), "Not saving: changes are lost when you exit."
    else:
        try:
            system = open_system(args.file)
        except StorageError as error:
            print(f"Cannot start: {error}")
            print("The file has not been changed. Fix or move it, or use --file to pick another one.")
            return 1
        note = f"Saving automatically to {args.file}"
    Menu(system, data_note=note).run()
    return 0
