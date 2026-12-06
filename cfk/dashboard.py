"""What the web dashboard shows: filters, figures, the day schedule and the academy colours.

This module has no Streamlit in it, so everything here is tested with pytest. `app.py`
only draws what these functions return.
"""

from __future__ import annotations

import html
from datetime import date, datetime, time, timedelta
from typing import Callable, NamedTuple

from . import config
from .analytics import COACHED, FULL_COURT, NON_COACHED, Analytics, category
from .booking import Booking, FullCourtBooking, IndividualSession, format_ugx
from .system import BookingSystem

# ---------- the academy colours: bright blue, with a little red ----------
BLUE = "#0A5CFF"
NAVY = "#0B1F44"
LIGHT_BLUE = "#EAF1FF"
MID_BLUE = "#9DBBFF"
RED = "#E5262B"
LIGHT_RED = "#FDECEC"

CATEGORIES = (COACHED, NON_COACHED, FULL_COURT)
PEAK_LABEL = f"Peak ({config.PEAK_START:%H:%M}-{config.PEAK_END:%H:%M})"
OFFPEAK_LABEL = "Other times"


# ---------- filters and figures ----------
def filter_bookings(
    system: BookingSystem, first: date, last: date, categories=CATEGORIES
) -> list[Booking]:
    """Active bookings that start between two dates (inclusive), of the chosen kinds, earliest first."""
    chosen = set(categories)
    return sorted(
        (
            b
            for b in system.active_bookings
            if first <= b.start.date() <= last and category(b) in chosen
        ),
        key=lambda b: (b.start, b.court.id),
    )


class Figures(NamedTuple):
    bookings: int
    players: int
    booked_value: int
    paid: int
    owed: int
    peak_bookings: int


def figures(system: BookingSystem, bookings: list[Booking]) -> Figures:
    """The tiles at the top of the dashboard, for exactly the bookings the filters picked."""
    accounts = [a for b in bookings for a in system.accounts(b.id)]
    return Figures(
        bookings=len(bookings),
        players=sum(len(b.participants) for b in bookings),
        booked_value=sum(b.price for b in bookings),
        paid=sum(a.paid for a in accounts),
        owed=sum(a.balance for a in accounts if a.balance > 0),
        peak_bookings=sum(Analytics.is_peak(b) for b in bookings),
    )


def default_range(system: BookingSystem) -> tuple[date, date]:
    """The days that have bookings, or the coming week when there are none yet."""
    days = [b.start.date() for b in system.active_bookings]
    if days:
        return min(days), max(days)
    today = system.now().date()
    return today, today + timedelta(days=6)


def value_by_day(bookings: list[Booking]) -> dict[date, int]:
    totals: dict[date, int] = {}
    for booking in bookings:
        totals[booking.start.date()] = totals.get(booking.start.date(), 0) + booking.price
    return dict(sorted(totals.items()))


def bookings_by_start(bookings: list[Booking]) -> dict[time, int]:
    """Every possible start time (zero when nothing starts then), so quiet times show as gaps."""
    counts = {t: 0 for t in Analytics.start_times()}
    for booking in bookings:
        counts[booking.start.time()] += 1
    return counts


def is_peak_hour(hour: time) -> bool:
    return config.PEAK_START <= hour < config.PEAK_END


def peak_columns(values: dict[time, float], is_peak: Callable[[time], bool]):
    """Split one series into two columns (peak, other), so the peak bars can be drawn in red.

    Returns (labels, {"Other times": [...], "Peak (19:00-21:00)": [...]}); each time has a value
    in exactly one column and zero in the other.
    """
    labels = [f"{t:%H:%M}" for t in values]
    return labels, {
        OFFPEAK_LABEL: [0 if is_peak(t) else v for t, v in values.items()],
        PEAK_LABEL: [v if is_peak(t) else 0 for t, v in values.items()],
    }


def upcoming(system: BookingSystem, count: int = 5) -> list[Booking]:
    """The next bookings that have not started yet."""
    now = system.now()
    return sorted((b for b in system.active_bookings if b.start >= now), key=lambda b: (b.start, b.court.id))[:count]


# ---------- the day schedule: half-hour rows, one column per court ----------
def short_kind(booking: Booking) -> str:
    if isinstance(booking, FullCourtBooking):
        return "Full court"
    if isinstance(booking, IndividualSession):
        if booking.coach is not None:
            return "Coached"
        return "Sparring" if len(booking.participants) == 2 else "Solo"
    return booking.kind


class Cell(NamedTuple):
    booking_id: str
    kind: str
    players: str
    status: str  # the booking's payment status
    first: bool  # True on the slot where the booking starts


def day_grid(system: BookingSystem, day: date) -> list[tuple[time, bool, list[Cell | None]]]:
    """One row per half hour: (time, is_peak_row, [cell or None for each court])."""
    step = timedelta(minutes=config.START_INTERVAL_MINUTES)
    opening = datetime.combine(day, config.OPENING_TIME)
    closing = datetime.combine(day, config.CLOSING_TIME)
    courts = [c.id for c in system.courts]

    occupied: dict[tuple[datetime, int], Cell] = {}
    for booking in system.active_bookings:
        if booking.start.date() != day:
            continue
        cell = lambda first: Cell(  # noqa: E731
            booking.id,
            short_kind(booking),
            ", ".join(p.name for p in booking.participants),
            system.payment_status(booking.id),
            first,
        )
        slot = booking.start
        while slot < booking.end:
            occupied[(slot, booking.court.id)] = cell(slot == booking.start)
            slot += step

    rows = []
    slot = opening
    while slot < closing:
        rows.append((slot.time(), is_peak_hour(slot.time()), [occupied.get((slot, c)) for c in courts]))
        slot += step
    return rows


def schedule_html(system: BookingSystem, day: date) -> str:
    """The day schedule as an HTML table in the academy colours. Names are escaped."""
    head = "".join(f"<th>{html.escape(c.name)}</th>" for c in system.courts)
    body = []
    for slot, peak, cells in day_grid(system, day):
        row_class = "cfk-peak" if peak else ""
        tds = []
        for cell in cells:
            if cell is None:
                tds.append('<td class="cfk-free"></td>')
                continue
            state = "cfk-unpaid" if cell.status in ("unpaid", "part paid") else "cfk-paid"
            if cell.first:
                text = (
                    f"<b>{html.escape(cell.booking_id)}</b> {html.escape(cell.kind)}"
                    f"<br><span>{html.escape(cell.players)}</span>"
                )
            else:
                text = ""
            tds.append(f'<td class="cfk-booked {state}{"" if cell.first else " cfk-cont"}">{text}</td>')
        body.append(f'<tr class="{row_class}"><th>{slot:%H:%M}</th>{"".join(tds)}</tr>')
    return f'<table class="cfk-grid"><thead><tr><th></th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


LEGEND_HTML = (
    '<div class="cfk-legend">'
    '<span class="cfk-key cfk-key-paid"></span> booked and paid '
    '<span class="cfk-key cfk-key-unpaid"></span> booked, money still owed '
    '<span class="cfk-key cfk-key-peak"></span> peak hours</div>'
)


def banner_html(title: str, subtitle: str) -> str:
    return (
        f'<div class="cfk-banner"><div class="cfk-title">{html.escape(title)}</div>'
        f'<div class="cfk-sub">{html.escape(subtitle)}</div></div>'
    )


def attention_items(system: BookingSystem) -> list[tuple[str, str]]:
    """(level, text) pairs for the 'needs attention' panel. Level is 'red' or 'blue'."""
    items = []
    for account in system.refunds_due():
        items.append(
            ("red", f"Refund due: {account.player_name} is owed {format_ugx(-account.balance)} ({account.booking_id}).")
        )
    owing = sorted(system.outstanding(), key=lambda a: -a.balance)
    for account in owing[:5]:
        items.append(("blue", f"{account.player_name} owes {format_ugx(account.balance)} on {account.booking_id}."))
    if len(owing) > 5:
        items.append(("blue", f"... and {len(owing) - 5} more accounts that owe money."))
    return items


# ---------- styling (injected once by app.py) ----------
BRAND_CSS = f"""
.stApp {{ color: {NAVY}; }}
h1, h2, h3 {{ color: {NAVY}; }}
.cfk-banner {{ background: linear-gradient(100deg, {BLUE} 0%, #0846C4 100%); color: white; padding: 18px 24px;
  border-radius: 12px; border-bottom: 5px solid {RED}; margin-bottom: 18px; }}
.cfk-title {{ font-size: 1.9rem; font-weight: 800; letter-spacing: .3px; }}
.cfk-sub {{ opacity: .92; margin-top: 2px; }}
[data-testid="stMetric"] {{ background: {LIGHT_BLUE}; border-left: 5px solid {BLUE}; border-radius: 10px;
  padding: 10px 14px; }}
[data-testid="stMetricLabel"] {{ color: {NAVY}; }}
[data-testid="stMetricValue"] {{ color: {BLUE}; font-weight: 800; }}
.stButton > button[kind="primary"] {{ background: {BLUE}; border-color: {BLUE}; }}
.stButton > button[kind="primary"]:hover {{ background: #0846C4; border-color: #0846C4; }}
[data-testid="stSidebar"] {{ border-right: 4px solid {BLUE}; }}
.cfk-grid {{ border-collapse: collapse; width: 100%; font-size: .85rem; table-layout: fixed; }}
.cfk-grid th {{ background: {BLUE}; color: white; padding: 6px; text-align: center; }}
.cfk-grid tbody th {{ background: {LIGHT_BLUE}; color: {NAVY}; width: 64px; }}
.cfk-grid tr.cfk-peak th {{ background: {LIGHT_RED}; color: {RED}; border-left: 4px solid {RED}; }}
.cfk-grid td {{ border: 1px solid {LIGHT_BLUE}; height: 26px; padding: 2px 6px; vertical-align: top; }}
.cfk-grid td.cfk-free {{ background: white; }}
.cfk-grid tr.cfk-peak td.cfk-free {{ background: #FFF8F8; }}
.cfk-grid td.cfk-booked {{ background: {BLUE}; color: white; border-color: {BLUE}; }}
.cfk-grid td.cfk-booked span {{ opacity: .9; font-size: .78rem; }}
.cfk-grid td.cfk-cont {{ background: #3B7BFF; }}
.cfk-grid td.cfk-unpaid {{ box-shadow: inset 5px 0 0 {RED}; }}
.cfk-legend {{ margin: 8px 0 14px; font-size: .85rem; }}
.cfk-key {{ display: inline-block; width: 14px; height: 14px; border-radius: 3px; margin: 0 4px 0 12px;
  vertical-align: middle; }}
.cfk-key-paid {{ background: {BLUE}; }}
.cfk-key-unpaid {{ background: {BLUE}; box-shadow: inset 4px 0 0 {RED}; }}
.cfk-key-peak {{ background: {LIGHT_RED}; border: 1px solid {RED}; }}
.cfk-alert {{ border-left: 5px solid {BLUE}; background: {LIGHT_BLUE}; padding: 8px 12px; border-radius: 8px;
  margin-bottom: 6px; }}
.cfk-alert.red {{ border-left-color: {RED}; background: {LIGHT_RED}; }}
"""
