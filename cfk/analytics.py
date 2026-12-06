"""Reports that help CFK manage its resources: revenue, bookings, peak demand, utilisation.

Everything here is read-only. Cancelled bookings never count towards revenue or
court use; they are only counted in the booking totals.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

from . import config
from .booking import Booking, FullCourtBooking, IndividualSession, format_ugx
from .system import BookingSystem

COACHED = "Coached session"
NON_COACHED = "Non-coached session"
FULL_COURT = "Full court"


def category(booking: Booking) -> str:
    """The revenue category a booking belongs to."""
    if isinstance(booking, FullCourtBooking):
        return FULL_COURT
    if isinstance(booking, IndividualSession) and booking.coach is not None:
        return COACHED
    return NON_COACHED


def bar(value: float, maximum: float, width: int = 24) -> str:
    """A text bar chart segment, e.g. '#########'."""
    if maximum <= 0:
        return ""
    return "#" * round(width * value / maximum)


class Analytics:
    def __init__(self, system: BookingSystem):
        self._system = system

    @property
    def _active(self) -> tuple:
        return self._system.active_bookings

    # ---------- revenue ----------
    def total_revenue(self) -> int:
        return sum(b.price for b in self._active)

    def revenue_by_category(self) -> dict[str, int]:
        totals = {COACHED: 0, NON_COACHED: 0, FULL_COURT: 0}
        for booking in self._active:
            totals[category(booking)] += booking.price
        return totals

    def revenue_by_day(self) -> dict[date, int]:
        totals: dict[date, int] = defaultdict(int)
        for booking in self._active:
            totals[booking.start.date()] += booking.price
        return dict(sorted(totals.items()))

    # ---------- payments ----------
    def total_received(self) -> int:
        """Money in minus refunds paid out, across every booking (cancelled ones too)."""
        return self._system.total_received()

    def outstanding_total(self) -> int:
        """Still owed on active bookings."""
        return sum(a.balance for a in self._system.outstanding())

    def refunds_due_total(self) -> int:
        """Held for cancelled bookings or players who left, and not yet given back."""
        return sum(-a.balance for a in self._system.refunds_due())

    def collection_rate(self) -> float:
        """Share (0-1) of the active bookings' booked value that has been paid."""
        billed = self.total_revenue()
        return 1 - self.outstanding_total() / billed if billed else 0.0

    def received_by_method(self) -> dict[str, int]:
        return self._system.received_by_method()

    # ---------- bookings ----------
    def booking_counts(self) -> dict[str, int]:
        everything = self._system.bookings
        counts = {
            "total": len(everything),
            "active": len(self._active),
            "cancelled": len(everything) - len(self._active),
        }
        by_category = Counter(category(b) for b in self._active)
        for name in (COACHED, NON_COACHED, FULL_COURT):
            counts[name] = by_category.get(name, 0)
        return counts

    def player_sessions(self) -> int:
        """Total places taken: every player in every active booking."""
        return sum(len(b.participants) for b in self._active)

    # ---------- peak-hour demand (7-9 PM) ----------
    @staticmethod
    def is_peak(booking: Booking) -> bool:
        """True when the booking overlaps the 19:00-21:00 peak window on its day."""
        day = booking.start.date()
        peak_start = datetime.combine(day, config.PEAK_START)
        peak_end = datetime.combine(day, config.PEAK_END)
        return booking.overlaps(peak_start, peak_end)

    @staticmethod
    def is_peak_start(start: time) -> bool:
        """True when a session starting at this time overlaps the peak window."""
        day = date.min
        begin = datetime.combine(day, start)
        return begin < datetime.combine(day, config.PEAK_END) and (
            datetime.combine(day, config.PEAK_START) < begin + config.SESSION_DURATION
        )

    def peak_bookings(self) -> list[Booking]:
        return [b for b in self._active if self.is_peak(b)]

    def peak_share(self) -> float:
        """Fraction (0-1) of active bookings that fall in the peak window."""
        if not self._active:
            return 0.0
        return len(self.peak_bookings()) / len(self._active)

    def peak_revenue(self) -> int:
        return sum(b.price for b in self.peak_bookings())

    def demand_by_start_time(self) -> dict[time, int]:
        counts = Counter(b.start.time() for b in self._active)
        return dict(sorted(counts.items()))

    def busiest_start_time(self) -> tuple[time, int] | None:
        demand = self.demand_by_start_time()
        if not demand:
            return None
        start = max(demand, key=lambda t: (demand[t], -t.hour * 60 - t.minute))
        return start, demand[start]

    @staticmethod
    def start_times() -> list[time]:
        """Every valid start time: 08:00, 08:30, ... up to the last one that ends by closing time."""
        step = timedelta(minutes=config.START_INTERVAL_MINUTES)
        current = datetime.combine(date.min, config.OPENING_TIME)
        last = datetime.combine(date.min, config.CLOSING_TIME) - config.SESSION_DURATION
        starts = []
        while current <= last:
            starts.append(current.time())
            current += step
        return starts

    @staticmethod
    def peak_start_counts() -> tuple[int, int]:
        """(start times that overlap the peak window, all possible start times)."""
        starts = Analytics.start_times()
        return sum(Analytics.is_peak_start(t) for t in starts), len(starts)

    # ---------- court utilisation ----------
    @staticmethod
    def _open_hours_per_day() -> float:
        opening = datetime.combine(date.min, config.OPENING_TIME)
        closing = datetime.combine(date.min, config.CLOSING_TIME)
        return (closing - opening).total_seconds() / 3600

    @staticmethod
    def _bookable_hours_per_day() -> float:
        """Most hours one court can be booked in a day: whole sessions back to back.

        With 14 open hours and 1.5-hour sessions that is 9 sessions = 13.5 hours, so a
        court that is fully booked reads 100%, not 96%.
        """
        session_hours = config.SESSION_DURATION / timedelta(hours=1)
        return int(Analytics._open_hours_per_day() // session_hours) * session_hours

    def reporting_period(self) -> tuple[date, date] | None:
        """First and last day that has an active booking, or None when there are none."""
        days = [b.start.date() for b in self._active]
        return (min(days), max(days)) if days else None

    def court_utilisation(
        self, first_day: date | None = None, last_day: date | None = None
    ) -> dict[int, float]:
        """Share (0-1) of bookable hours each court was booked, over the period.

        Because free courts are allocated to the least-used one, this comes out almost
        equal for every court. It measures the allocation rule, not demand; for demand
        see occupancy_by_hour() and peak_occupancy().

        A shared session occupies its court once, so it counts once however many
        players are in it. With no dates given, the period runs from the first to
        the last day that has a booking.
        """
        period = self.reporting_period()
        result = {court.id: 0.0 for court in self._system.courts}
        if period is None and (first_day is None or last_day is None):
            return result
        first_day = first_day or period[0]
        last_day = last_day or period[1]
        days = (last_day - first_day).days + 1
        available_hours = days * self._bookable_hours_per_day()
        session_hours = config.SESSION_DURATION / timedelta(hours=1)

        booked = Counter(
            b.court.id for b in self._active if first_day <= b.start.date() <= last_day
        )
        for court_id in result:
            result[court_id] = booked.get(court_id, 0) * session_hours / available_hours
        return result

    def average_utilisation(self) -> float:
        values = list(self.court_utilisation().values())
        return sum(values) / len(values) if values else 0.0

    # ---------- occupancy by time of day (this is what shows demand) ----------
    def _occupied_hours(self, window_start: time, window_end: time, first: date, last: date) -> float:
        """Court-hours booked inside [window_start, window_end) on each day from first to last."""
        total = 0.0
        for booking in self._active:
            day = booking.start.date()
            if not first <= day <= last:
                continue
            begin = max(booking.start, datetime.combine(day, window_start))
            finish = min(booking.end, datetime.combine(day, window_end))
            if finish > begin:
                total += (finish - begin).total_seconds() / 3600
        return total

    def _window_occupancy(self, window_start: time, window_end: time) -> float:
        period = self.reporting_period()
        if period is None:
            return 0.0
        days = (period[1] - period[0]).days + 1
        hours = (
            datetime.combine(date.min, window_end) - datetime.combine(date.min, window_start)
        ).total_seconds() / 3600
        capacity = len(self._system.courts) * days * hours
        return self._occupied_hours(window_start, window_end, *period) / capacity

    def occupancy_by_hour(self) -> dict[time, float]:
        """Share (0-1) of all court time that is booked, for each opening hour of the day."""
        result: dict[time, float] = {}
        for hour in range(config.OPENING_TIME.hour, config.CLOSING_TIME.hour):
            result[time(hour)] = self._window_occupancy(time(hour), time(hour + 1))
        return result

    def peak_occupancy(self) -> float:
        """Share (0-1) of court time booked inside the peak window."""
        return self._window_occupancy(config.PEAK_START, config.PEAK_END)

    def offpeak_occupancy(self) -> float:
        """Share (0-1) of court time booked outside the peak window."""
        period = self.reporting_period()
        if period is None:
            return 0.0
        days = (period[1] - period[0]).days + 1
        open_hours = self._open_hours_per_day()
        peak_hours = (
            datetime.combine(date.min, config.PEAK_END) - datetime.combine(date.min, config.PEAK_START)
        ).total_seconds() / 3600
        capacity = len(self._system.courts) * days * (open_hours - peak_hours)
        total = self._occupied_hours(config.OPENING_TIME, config.CLOSING_TIME, *period)
        peak = self._occupied_hours(config.PEAK_START, config.PEAK_END, *period)
        return (total - peak) / capacity

    # ---------- plain-language findings ----------
    def insights(self) -> list[str]:
        if not self._active:
            return ["There are no bookings yet, so there is nothing to analyse."]
        notes = []
        share = self.peak_share()
        peak_window = f"{config.PEAK_START:%H:%M}-{config.PEAK_END:%H:%M}"
        notes.append(
            f"{share:.0%} of active bookings fall in the {peak_window} peak window "
            f"and bring in {format_ugx(self.peak_revenue())}."
        )
        busiest = self.busiest_start_time()
        if busiest:
            notes.append(f"The busiest start time is {busiest[0]:%H:%M} ({busiest[1]} bookings).")

        notes.append(
            f"Courts are {self.peak_occupancy():.0%} booked during the peak window and "
            f"{self.offpeak_occupancy():.0%} booked outside it."
        )
        usage = self.court_utilisation()
        spread = max(usage.values()) - min(usage.values())
        notes.append(
            f"Each court is booked about {self.average_utilisation():.0%} of its bookable hours. "
            + (
                "The figures are almost equal because free courts go to the least-used court, "
                "so they reflect that rule, not demand."
                if spread < 0.02
                else f"The gap between busiest and quietest court is {spread:.0%}."
            )
        )

        revenue = self.revenue_by_category()
        top = max(revenue, key=revenue.get)
        notes.append(f"{top}s bring in the most booked value: {format_ugx(revenue[top])}.")

        owed = self.outstanding_total()
        if owed:
            notes.append(
                f"{format_ugx(owed)} is still owed on active bookings "
                f"({self.collection_rate():.0%} of booked value has been paid)."
            )
        due_back = self.refunds_due_total()
        if due_back:
            notes.append(f"{format_ugx(due_back)} is due back to players as refunds that are not yet recorded.")

        if share >= 0.5:
            notes.append(
                "Demand is concentrated in the evening peak: consider coach cover and "
                "court maintenance outside peak hours."
            )
        return notes

    # ---------- the printable report ----------
    def summary_report(self) -> str:
        counts = self.booking_counts()
        lines = ["=" * 60, "CFK BADMINTON ACADEMY - MANAGEMENT REPORT", "=" * 60]

        period = self.reporting_period()
        if period:
            lines.append(f"Period covered: {period[0]:%d %b %Y} to {period[1]:%d %b %Y}")

        lines += [
            "",
            "BOOKINGS",
            f"  Total made        : {counts['total']}",
            f"  Active            : {counts['active']}",
            f"  Cancelled         : {counts['cancelled']}",
            f"  Player places     : {self.player_sessions()}",
        ]
        for name in (COACHED, NON_COACHED, FULL_COURT):
            lines.append(f"  {name:<18}: {counts[name]}")

        revenue = self.revenue_by_category()
        top_revenue = max(revenue.values(), default=0)
        lines += [
            "",
            "BOOKED VALUE (what the active bookings are worth, paid or not)",
            f"  Total: {format_ugx(self.total_revenue())}",
        ]
        for name, amount in revenue.items():
            lines.append(f"  {name:<20} {format_ugx(amount):>14}  {bar(amount, top_revenue)}")

        by_day = self.revenue_by_day()
        if by_day:
            top_day = max(by_day.values())
            lines += ["", "BOOKED VALUE BY DAY"]
            for day, amount in by_day.items():
                lines.append(f"  {day:%a %d %b}  {format_ugx(amount):>14}  {bar(amount, top_day)}")

        demand = self.demand_by_start_time()
        if demand:
            top_demand = max(demand.values())
            peak_starts, all_starts = self.peak_start_counts()
            lines += [
                "",
                f"DEMAND BY START TIME (* = overlaps the {config.PEAK_START:%H:%M}-{config.PEAK_END:%H:%M} "
                f"peak: {peak_starts} of {all_starts} start times)",
            ]
            for start, count in demand.items():
                marker = "*" if self.is_peak_start(start) else " "
                lines.append(f"  {start:%H:%M} {marker} {count:>3}  {bar(count, top_demand)}")
            lines.append(
                f"  Peak share: {self.peak_share():.0%} of bookings, "
                f"{format_ugx(self.peak_revenue())} booked value"
            )

        lines += ["", "COURT OCCUPANCY BY HOUR (share of all court time booked)"]
        for hour, share in self.occupancy_by_hour().items():
            marker = "*" if config.PEAK_START <= hour < config.PEAK_END else " "
            lines.append(f"  {hour:%H:%M} {marker} {share:>5.0%}  {bar(share, 1.0)}")
        lines.append(
            f"  Peak window {self.peak_occupancy():.0%}, outside it {self.offpeak_occupancy():.0%}"
        )

        lines += ["", "COURT UTILISATION (share of bookable hours; shows the allocation rule, not demand)"]
        for court_id, share in self.court_utilisation().items():
            lines.append(f"  Court {court_id}  {share:>5.0%}  {bar(share, 1.0)}")
        lines.append(f"  Average   {self.average_utilisation():>5.0%}")

        lines += [
            "",
            "PAYMENTS (records only; no money is processed here)",
            f"  Received (net of refunds) : {format_ugx(self.total_received())}",
            f"  Still owed                : {format_ugx(self.outstanding_total())}",
            f"  Refunds due               : {format_ugx(self.refunds_due_total())}",
            f"  Collection rate           : {self.collection_rate():.0%} of booked value",
        ]
        for method, amount in self.received_by_method().items():
            lines.append(f"  {method.title():<14} {format_ugx(amount):>16}")

        lines += ["", "WHAT THIS MEANS"]
        lines += [f"  - {note}" for note in self.insights()]
        return "\n".join(lines)
