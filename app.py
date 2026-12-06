"""Streamlit interface for CFK Badminton Academy.

Run it from the project folder with:   streamlit run app.py

This file only draws the screens. Every booking rule, price and check is done by
the same BookingSystem the terminal menu uses, so the two interfaces always agree.
"""

from __future__ import annotations

import html
from datetime import date, datetime, time, timedelta

import pandas as pd
import streamlit as st

from cfk import ANY_COACH, BookingSystem, config
from cfk.analytics import Analytics
from cfk.booking import IndividualSession, format_ugx
from cfk.demo import load_demo_data
from cfk.exceptions import BookingError, StorageError
from cfk.person import SKILL_LEVELS
from cfk.dashboard import (
    BLUE,
    BRAND_CSS,
    CATEGORIES,
    LEGEND_HTML,
    RED,
    attention_items,
    banner_html,
    bookings_by_start,
    default_range,
    figures,
    filter_bookings,
    is_peak_hour,
    peak_columns,
    schedule_html,
    upcoming,
    value_by_day,
)
from cfk.storage import DEFAULT_DATA_FILE, open_system
from cfk.system import SHARING_RULE

NO_COACH = f"No coach ({format_ugx(config.PRICE_PER_PERSON_INDIVIDUAL)} per person)"
CHOOSE_COACH = (
    f"A coach ({format_ugx(config.PRICE_PER_PERSON_INDIVIDUAL + config.COACH_FEE_PER_PERSON)} per person)"
)
ANY_FREE_COACH = "Any free coach"
SPECIFIC_COACH = "A specific coach"


# ---------- small helpers ----------
def get_system() -> BookingSystem:
    """One BookingSystem per browser session (Streamlit re-runs this script on every click).

    It is loaded from the data file and saved back after every change. A damaged file is
    never overwritten: the app shows the problem and stops.
    """
    if "system" not in st.session_state:
        try:
            st.session_state["system"] = open_system()
        except StorageError as error:
            st.error(f"Cannot start: {error}")
            st.info("The data file has not been changed. Fix or move it, then reload this page.")
            st.stop()
    return st.session_state["system"]


def start_times() -> list[time]:
    """Every valid start time: 08:00, 08:30, ... up to the last one that ends by closing time."""
    slot = datetime.combine(date.min, config.OPENING_TIME)
    last = datetime.combine(date.min, config.CLOSING_TIME) - config.SESSION_DURATION
    step = timedelta(minutes=config.START_INTERVAL_MINUTES)
    times = []
    while slot <= last:
        times.append(slot.time())
        slot += step
    return times


def person_labels(people) -> dict[str, str]:
    return {person.id: f"{person.id} - {person.name}" for person in people}


def booking_row(system, booking) -> dict:
    coach = "-"
    if isinstance(booking, IndividualSession):
        coach = booking.coach.name if booking.coach else "none"
    return {
        "ID": booking.id,
        "Court": booking.court.name,
        "Date": booking.start.strftime("%a %d %b %Y"),
        "Time": f"{booking.start:%H:%M}-{booking.end:%H:%M}",
        "Type": booking.kind,
        "Players": ", ".join(player.name for player in booking.participants),
        "Coach": coach,
        "Price (UGX)": booking.price,
        "Status": booking.status,
        "Payment": system.payment_status(booking.id),
    }


def show_table(rows: list[dict]) -> None:
    st.dataframe(pd.DataFrame(rows), hide_index=True)


def show_error(error: Exception) -> None:
    st.error(str(error))


def show_booked(booking, player=None) -> None:
    st.success(
        f"Booked {booking.id}: {booking.court.name}, "
        f"{booking.start:%a %d %b %Y %H:%M}-{booking.end:%H:%M}"
    )
    if isinstance(booking, IndividualSession) and player is not None:
        coach = booking.coach.name if booking.coach else "none"
        st.write(f"Coach: {coach}. {player.name} pays {format_ugx(booking.price_for(player))}.")
    else:
        st.write(f"Price: {format_ugx(booking.price)}.")


def pick_player(system, label: str, key: str, exclude_id: str | None = None):
    """A drop-down of registered players. Returns the chosen player's ID, or None."""
    players = [p for p in system.players if p.id != exclude_id]
    if not players:
        st.info("Register a player first (see 'Register people').")
        return None
    labels = person_labels(players)
    return st.selectbox(label, list(labels), format_func=labels.get, key=key)


def pick_slot(system, key: str) -> datetime:
    today = system.now().date()
    times = start_times()
    left, right = st.columns(2)
    with left:
        day = st.date_input("Date", value=today + timedelta(days=1), min_value=today, key=f"{key}_date")
    with right:
        default = times.index(time(18, 0)) if time(18, 0) in times else 0
        start = st.selectbox(
            "Start time", times, index=default, format_func=lambda t: t.strftime("%H:%M"), key=f"{key}_time"
        )
    return datetime.combine(day, start)


# ---------- pages ----------
def go_to(page: str) -> None:
    """Button callback: jump to another page (callbacks may change the sidebar choice)."""
    st.session_state["nav"] = page


def show_all_dates() -> None:
    st.session_state["dash_range"] = default_range(get_system())


def shift_day(days: int) -> None:
    st.session_state["dash_day"] = st.session_state["dash_day"] + timedelta(days=days)


def page_dashboard(system: BookingSystem) -> None:
    st.markdown(
        banner_html("CFK Badminton Academy", "Courts, coaching, payments and demand at a glance"),
        unsafe_allow_html=True,
    )

    quick = st.columns(4)
    quick[0].button("New booking", on_click=go_to, args=("Make a booking",), type="primary", key="qa_book", use_container_width=True)
    quick[1].button("Record payment", on_click=go_to, args=("Payments",), type="primary", key="qa_pay", use_container_width=True)
    quick[2].button("Register someone", on_click=go_to, args=("Register people",), key="qa_register", use_container_width=True)
    quick[3].button("See reports", on_click=go_to, args=("Reports",), key="qa_reports", use_container_width=True)

    first_day, last_day = default_range(system)
    left, middle, right = st.columns([3, 3, 1])
    with left:
        picked = st.date_input("Dates shown", value=(first_day, last_day), key="dash_range")
    with middle:
        kinds = st.multiselect("Booking types", list(CATEGORIES), default=list(CATEGORIES), key="dash_kinds")
    with right:
        st.write("")
        st.button("All dates", on_click=show_all_dates, key="dash_all")
    # while someone is still choosing the end date, date_input gives one date: use it for both ends
    days = list(picked) if isinstance(picked, (tuple, list)) else [picked]
    first, last = days[0], days[-1]

    bookings = filter_bookings(system, first, last, kinds)
    numbers = figures(system, bookings)
    tiles = st.columns(5)
    tiles[0].metric("Bookings", numbers.bookings)
    tiles[1].metric("Player places", numbers.players)
    tiles[2].metric("Booked value", format_ugx(numbers.booked_value))
    tiles[3].metric("Paid so far", format_ugx(numbers.paid))
    tiles[4].metric("Still owed", format_ugx(numbers.owed))
    if not system.active_bookings:
        st.info("There are no bookings yet. Make one, or load the demo data from the sidebar.")

    schedule_tab, trends_tab, attention_tab, rules_tab = st.tabs(
        ["Schedule", "Trends", "Needs attention", "Prices and rules"]
    )

    with schedule_tab:
        st.session_state.setdefault("dash_day", min(max(first_day, system.now().date()), last_day) if first_day <= last_day else first_day)
        back, pick, forward = st.columns([1, 3, 1])
        back.button("Previous day", on_click=shift_day, args=(-1,), key="day_back")
        forward.button("Next day", on_click=shift_day, args=(1,), key="day_next")
        with pick:
            day = st.date_input("Day", key="dash_day")
        st.markdown(LEGEND_HTML + schedule_html(system, day), unsafe_allow_html=True)
        todays = [b for b in system.active_bookings if b.start.date() == day]
        if todays:
            ids = [b.id for b in sorted(todays, key=lambda b: (b.start, b.court.id))]
            chosen = st.selectbox("Look at a booking", ids, key="dash_booking")
            booking = system.get_booking(chosen)
            st.write(booking.describe())
            st.write(f"Payment: **{system.payment_status(booking.id)}**")
        else:
            st.caption("Nothing is booked on this day.")

    with trends_tab:
        view = st.radio(
            "Show",
            ["Booked value by day", "Bookings by start time", "Court occupancy by hour (all bookings)"],
            horizontal=True,
            key="dash_view",
        )
        if not bookings and view != "Court occupancy by hour (all bookings)":
            st.info("No bookings match these filters.")
        elif view == "Booked value by day":
            by_day = value_by_day(bookings)
            st.bar_chart(pd.DataFrame({"UGX": list(by_day.values())}, index=list(by_day)), color=BLUE)
        elif view == "Bookings by start time":
            labels, columns = peak_columns(bookings_by_start(bookings), Analytics.is_peak_start)
            st.bar_chart(pd.DataFrame(columns, index=labels), color=[BLUE, RED])
            st.caption(
                f"{numbers.peak_bookings} of {numbers.bookings} bookings overlap the peak window (red bars)."
            )
        else:
            occupancy = {t: round(v * 100, 1) for t, v in Analytics(system).occupancy_by_hour().items()}
            labels, columns = peak_columns(occupancy, is_peak_hour)
            st.bar_chart(pd.DataFrame(columns, index=labels), color=[BLUE, RED])
            st.caption("Percent of all court time that is booked, hour by hour. This is the figure that shows demand.")

    with attention_tab:
        items = attention_items(system)
        if not items:
            st.success("Nothing needs attention: no money is owed and no refunds are due.")
        for level, text in items:
            st.markdown(f'<div class="cfk-alert {level}">{html.escape(text)}</div>', unsafe_allow_html=True)
        coming = upcoming(system)
        if coming:
            st.subheader("Next bookings")
            show_table([booking_row(system, b) for b in coming])

    with rules_tab:
        show_table(
            [
                {"Item": "Individual session, no coach", "Rule": f"{format_ugx(config.PRICE_PER_PERSON_INDIVIDUAL)} per person"},
                {
                    "Item": "Individual session, with coach",
                    "Rule": f"{format_ugx(config.PRICE_PER_PERSON_INDIVIDUAL + config.COACH_FEE_PER_PERSON)} per person",
                },
                {"Item": "Players per individual session", "Rule": f"up to {config.MAX_PLAYERS_PER_SESSION}"},
                {"Item": "Full court", "Rule": f"{format_ugx(config.PRICE_FULL_COURT)} flat, any number of players"},
                {"Item": "Session length", "Rule": "1.5 hours, starting on the hour or half hour"},
                {
                    "Item": "Courts and hours",
                    "Rule": f"{config.NUM_COURTS} courts, {config.OPENING_TIME:%H:%M}-{config.CLOSING_TIME:%H:%M}",
                },
                {"Item": "Peak hours", "Rule": f"{config.PEAK_START:%H:%M}-{config.PEAK_END:%H:%M}"},
            ]
        )
        st.info(SHARING_RULE)


def page_register(system: BookingSystem) -> None:
    st.title("Register people")
    player_tab, coach_tab = st.tabs(["Player", "Coach"])

    with player_tab:
        with st.form("player_form", clear_on_submit=True):
            name = st.text_input("Full name", key="player_name")
            phone = st.text_input("Phone number", key="player_phone")
            level = st.selectbox("Skill level", list(SKILL_LEVELS), key="player_level")
            submitted = st.form_submit_button("Register player")
        if submitted:
            try:
                st.success(f"Registered: {system.register_player(name, phone, level)}")
            except (BookingError, ValueError) as error:
                show_error(error)
        if system.players:
            show_table(
                [
                    {"ID": p.id, "Name": p.name, "Phone": p.phone, "Skill level": p.skill_level}
                    for p in system.players
                ]
            )

    with coach_tab:
        with st.form("coach_form", clear_on_submit=True):
            name = st.text_input("Full name", key="coach_name")
            phone = st.text_input("Phone number", key="coach_phone")
            focus = st.text_input("Specialisation (for example singles, doubles)", key="coach_focus")
            submitted = st.form_submit_button("Register coach")
        if submitted:
            try:
                st.success(f"Registered: {system.register_coach(name, phone, focus or 'general')}")
            except (BookingError, ValueError) as error:
                show_error(error)
        if system.coaches:
            show_table(
                [
                    {"ID": c.id, "Name": c.name, "Phone": c.phone, "Specialisation": c.specialisation}
                    for c in system.coaches
                ]
            )


def individual_tab(system: BookingSystem) -> None:
    player_id = pick_player(system, "Player", "ind_player")
    slot = pick_slot(system, "ind")
    choice = st.radio("Coaching", [NO_COACH, ANY_FREE_COACH, SPECIFIC_COACH], key="ind_coaching")

    coach_id = None
    if choice == ANY_FREE_COACH:
        coach_id = ANY_COACH
    elif choice == SPECIFIC_COACH:
        if system.coaches:
            labels = person_labels(system.coaches)
            coach_id = st.selectbox("Coach", list(labels), format_func=labels.get, key="ind_coach")
        else:
            st.warning("No coaches are registered yet.")

    ready = player_id is not None and (choice == NO_COACH or coach_id is not None)
    if st.button("Book session", key="ind_book") and ready:
        st.session_state.pop("pending_share", None)
        try:
            shared = system.would_share(player_id, slot, coach_id) if coach_id else None
            if shared is not None:
                st.session_state["pending_share"] = {
                    "player_id": player_id,
                    "slot": slot,
                    "coach_id": coach_id,
                    "session_id": shared.id,
                }
            else:
                show_booked(system.book_individual(player_id, slot, coach_id), system.get_player(player_id))
        except (BookingError, ValueError) as error:
            show_error(error)

    pending = st.session_state.get("pending_share")
    if pending:
        session = system.get_booking(pending["session_id"])
        others = ", ".join(p.name for p in session.participants)
        st.info(
            f"At {pending['slot']:%H:%M} no court and coach you would accept are both free, but "
            f"{session.coach.name} has a session on {session.court.name} with {others}. You can share it: each player pays "
            f"{format_ugx(session.price_per_person)}."
        )
        yes_column, no_column = st.columns(2)
        with yes_column:
            confirmed = st.button("Yes, share this session", key="ind_share_yes")
        with no_column:
            declined = st.button("No, do not book", key="ind_share_no")
        if confirmed:
            st.session_state.pop("pending_share", None)
            try:
                booking = system.book_individual(pending["player_id"], pending["slot"], pending["coach_id"])
                show_booked(booking, system.get_player(pending["player_id"]))
            except (BookingError, ValueError) as error:
                show_error(error)
        elif declined:
            st.session_state.pop("pending_share", None)
            st.info("No booking was made.")


def sparring_tab(system: BookingSystem) -> None:
    st.caption(
        f"Two players, no coach, an empty court. Each pays {format_ugx(config.PRICE_PER_PERSON_INDIVIDUAL)}."
    )
    player_id = pick_player(system, "First player", "spar_first")
    partner_id = pick_player(system, "Sparring partner", "spar_partner", exclude_id=player_id)
    slot = pick_slot(system, "spar")
    if st.button("Book sparring session", key="spar_book") and player_id and partner_id:
        try:
            session = system.book_sparring(player_id, partner_id, slot)
            show_booked(session)
            st.write(f"Each player pays {format_ugx(session.price_per_person)} (total {format_ugx(session.price)}).")
        except (BookingError, ValueError) as error:
            show_error(error)


def full_court_tab(system: BookingSystem) -> None:
    st.caption(f"{format_ugx(config.PRICE_FULL_COURT)} flat for the whole court, however many players come.")
    player_id = pick_player(system, "Person booking", "full_player")
    slot = pick_slot(system, "full")
    end = slot + config.SESSION_DURATION

    free_courts = [court for court in system.courts if court.is_free(slot, end)]
    if not free_courts:
        st.warning(f"No court is free at {slot:%a %d %b %H:%M}.")
        return
    court_id = st.selectbox(
        "Court", [court.id for court in free_courts], format_func=lambda cid: f"Court {cid}", key="full_court"
    )
    others = []
    if player_id:
        labels = person_labels(p for p in system.players if p.id != player_id)
        others = st.multiselect("Other players (optional)", list(labels), format_func=labels.get, key="full_others")

    if st.button("Book full court", key="full_book") and player_id:
        try:
            booking = system.book_full_court(player_id, court_id, slot, tuple(others))
            show_booked(booking)
            count = len(booking.participants)
            if count > 1:
                st.write(f"{count} players: about {format_ugx(booking.price // count)} each if split equally.")
        except (BookingError, ValueError) as error:
            show_error(error)


def page_book(system: BookingSystem) -> None:
    st.title("Make a booking")
    individual, sparring, full_court = st.tabs(["Individual session", "Sparring", "Full court"])
    with individual:
        individual_tab(system)
    with sparring:
        sparring_tab(system)
    with full_court:
        full_court_tab(system)


def page_availability(system: BookingSystem) -> None:
    st.title("Courts and availability")
    day = st.date_input("Date", value=system.now().date() + timedelta(days=1), key="avail_date")
    free = {cid: set(times) for cid, times in system.available_start_times(day).items()}
    now = system.now()

    rows = []
    for start in start_times():
        if datetime.combine(day, start) <= now:
            continue  # hide times that have already passed
        row = {"Start": f"{start:%H:%M}"}
        for court in system.courts:
            row[court.name] = "free" if start in free[court.id] else "BUSY"
        rows.append(row)
    st.subheader(f"Free start times on {day:%A %d %B %Y}")
    if rows:
        show_table(rows)
    else:
        st.info("No start times are left on that day.")

    open_sessions = system.open_shared_sessions(day)
    if open_sessions:
        st.subheader("Coached sessions with one seat open")
        show_table(
            [
                {
                    "ID": s.id,
                    "Time": f"{s.start:%H:%M}",
                    "Court": s.court.name,
                    "Coach": s.coach.name,
                    "Player": s.participants[0].name,
                }
                for s in open_sessions
            ]
        )


def page_bookings(system: BookingSystem) -> None:
    st.title("Booking records")
    view = st.radio("Show", ["Active bookings", "All bookings (including cancelled)"], horizontal=True, key="rec_view")
    bookings = system.active_bookings if view == "Active bookings" else system.bookings
    if bookings:
        show_table([booking_row(system, b) for b in bookings])
        active_total = sum(b.price for b in bookings if b.is_active)
        st.metric("Booked value of active bookings shown", format_ugx(active_total))
    else:
        st.info("No bookings yet.")

    st.subheader("Cancel a booking")
    active = system.active_bookings
    if not active:
        st.caption("There are no active bookings to cancel.")
        return
    by_id = {b.id: f"{b.id} - {b.court.name}, {b.start:%a %d %b %H:%M}, {b.kind}" for b in active}
    booking_id = st.selectbox("Booking", list(by_id), format_func=by_id.get, key="cancel_booking")
    booking = system.get_booking(booking_id)

    player_id = None
    if isinstance(booking, IndividualSession) and len(booking.participants) > 1:
        what = st.radio("Cancel", ["The whole session", "Only one player"], key="cancel_what")
        if what == "Only one player":
            labels = person_labels(booking.participants)
            player_id = st.selectbox("Player to remove", list(labels), format_func=labels.get, key="cancel_player")
    if st.button("Cancel booking", key="cancel_go"):
        try:
            result = system.cancel_booking(booking_id, player_id)
            if result.is_active:
                st.success(f"Player removed. {result.id} continues with the remaining player.")
            else:
                st.success(f"Booking {result.id} cancelled and the court is free again.")
            for account in system.refunds_due():
                if account.booking_id == result.id:
                    st.warning(
                        f"Refund due: {account.player_name} is owed {format_ugx(-account.balance)}. "
                        "Record it on the Payments page."
                    )
        except (BookingError, ValueError) as error:
            show_error(error)


def page_reports(system: BookingSystem) -> None:
    st.title("Reports and analytics")
    analytics = Analytics(system)
    if not system.active_bookings:
        st.info("There are no bookings yet. Make some, or load the demo data from the sidebar.")
        return

    counts = analytics.booking_counts()
    first, second, third, fourth = st.columns(4)
    first.metric("Total booked value", format_ugx(analytics.total_revenue()))
    second.metric("Active bookings", counts["active"])
    third.metric("Peak-hour share", f"{analytics.peak_share():.0%}")
    fourth.metric("Collected", f"{analytics.collection_rate():.0%}")

    st.write(
        f"Received {format_ugx(analytics.total_received())} (net of refunds), still owed "
        f"{format_ugx(analytics.outstanding_total())}, refunds due {format_ugx(analytics.refunds_due_total())}."
    )

    st.subheader("What this means")
    for note in analytics.insights():
        st.write(f"- {note}")

    revenue = analytics.revenue_by_category()
    st.subheader("Booked value by booking type (UGX)")
    st.bar_chart(pd.DataFrame({"UGX": list(revenue.values())}, index=list(revenue)), color=BLUE)

    by_day = analytics.revenue_by_day()
    st.subheader("Booked value by day (UGX)")
    st.bar_chart(pd.DataFrame({"UGX": list(by_day.values())}, index=[d.isoformat() for d in by_day]), color=BLUE)

    demand = analytics.demand_by_start_time()
    st.subheader(
        f"Bookings by start time (the {config.PEAK_START:%H:%M}-{config.PEAK_END:%H:%M} peak is the evening bulge)"
    )
    labels, columns = peak_columns(demand, Analytics.is_peak_start)
    st.bar_chart(pd.DataFrame(columns, index=labels), color=[BLUE, RED])
    st.write(
        f"{len(analytics.peak_bookings())} of {counts['active']} bookings overlap the peak window, "
        f"worth {format_ugx(analytics.peak_revenue())}. {analytics.peak_start_counts()[0]} of the "
        f"{analytics.peak_start_counts()[1]} possible start times overlap the peak, which is why the "
        "busiest start time can be just before it."
    )

    occupancy = analytics.occupancy_by_hour()
    st.subheader("Court occupancy by hour (% of all court time booked): this shows demand")
    labels, columns = peak_columns({t: round(v * 100, 1) for t, v in occupancy.items()}, is_peak_hour)
    st.bar_chart(pd.DataFrame(columns, index=labels), color=[BLUE, RED])
    st.write(
        f"Peak window {analytics.peak_occupancy():.0%} booked, outside it {analytics.offpeak_occupancy():.0%}."
    )

    usage = analytics.court_utilisation()
    st.subheader("Court utilisation (% of bookable hours): shows the allocation rule, not demand")
    st.bar_chart(
        pd.DataFrame({"Utilisation %": [round(v * 100, 1) for v in usage.values()]}, index=[f"Court {c}" for c in usage]),
        color=BLUE,
    )

    with st.expander("Full text report"):
        st.code(analytics.summary_report())


def page_payments(system: BookingSystem) -> None:
    st.title("Payments")
    st.caption("These are records only: no money is sent or received through this app.")
    analytics = Analytics(system)
    first, second, third, fourth = st.columns(4)
    first.metric("Received (net of refunds)", format_ugx(analytics.total_received()))
    second.metric("Still owed", format_ugx(analytics.outstanding_total()))
    third.metric("Refunds due", format_ugx(analytics.refunds_due_total()))
    fourth.metric("Collected", f"{analytics.collection_rate():.0%}")

    pay_tab, refund_tab, balances_tab, history_tab = st.tabs(
        ["Record a payment", "Record a refund", "Balances", "History"]
    )

    with pay_tab:
        owing = system.outstanding()
        if not owing:
            st.info("Nobody owes anything right now.")
        else:
            labels = {
                (a.booking_id, a.player_id): f"{a.booking_id} - {a.player_name} owes {format_ugx(a.balance)}"
                for a in owing
            }
            choice = st.selectbox("Who is paying", list(labels), format_func=labels.get, key="pay_who")
            account = system.get_account(*choice)
            with st.form("payment_form", clear_on_submit=True):
                amount = st.number_input(
                    "Amount (UGX)", min_value=1, max_value=account.balance, value=account.balance, step=1000
                )
                method = st.selectbox("Method", list(config.PAYMENT_METHODS), key="pay_method")
                if st.form_submit_button("Record payment"):
                    try:
                        payment = system.record_payment(account.booking_id, account.player_id, int(amount), method)
                        st.success(f"Recorded {payment.id}: {format_ugx(payment.amount)} by {payment.method}.")
                    except (BookingError, ValueError) as error:
                        show_error(error)

    with refund_tab:
        due = system.refunds_due()
        if not due:
            st.info("No refunds are due.")
        else:
            labels = {
                (a.booking_id, a.player_id): f"{a.booking_id} - {a.player_name} is owed {format_ugx(-a.balance)}"
                for a in due
            }
            choice = st.selectbox("Refund to", list(labels), format_func=labels.get, key="refund_who")
            account = system.get_account(*choice)
            with st.form("refund_form", clear_on_submit=True):
                amount = st.number_input(
                    "Amount (UGX)", min_value=1, max_value=-account.balance, value=-account.balance, step=1000
                )
                method = st.selectbox("Method", list(config.PAYMENT_METHODS), key="refund_method")
                if st.form_submit_button("Record refund"):
                    try:
                        refund = system.record_refund(account.booking_id, account.player_id, int(amount), method)
                        st.success(f"Recorded {refund.id}: refunded {format_ugx(refund.amount)} by {refund.method}.")
                    except (BookingError, ValueError) as error:
                        show_error(error)

    with balances_tab:
        accounts = system.accounts()
        if accounts:
            show_table(
                [
                    {
                        "Booking": a.booking_id,
                        "Player": f"{a.player_id} - {a.player_name}",
                        "Owes (UGX)": a.due,
                        "Paid (UGX)": a.paid,
                        "Balance (UGX)": a.balance,
                        "Status": a.status,
                    }
                    for a in accounts
                ]
            )
        else:
            st.info("No bookings have been charged yet.")

    with history_tab:
        if system.payments:
            show_table(
                [
                    {
                        "ID": p.id,
                        "When": f"{p.when:%d %b %Y %H:%M}",
                        "Booking": p.booking_id,
                        "Player": p.player_id,
                        "Kind": p.kind,
                        "Method": p.method,
                        "Amount (UGX)": p.signed_amount,
                    }
                    for p in reversed(system.payments)
                ]
            )
        else:
            st.info("No payments have been recorded yet.")


PAGES = {
    "Dashboard": page_dashboard,
    "Register people": page_register,
    "Make a booking": page_book,
    "Courts and availability": page_availability,
    "Booking records": page_bookings,
    "Payments": page_payments,
    "Reports": page_reports,
}


def main() -> None:
    st.set_page_config(page_title="CFK Badminton Academy", layout="wide")
    st.markdown(f"<style>{BRAND_CSS}</style>", unsafe_allow_html=True)
    system = get_system()

    st.sidebar.title("CFK Badminton")
    page = st.sidebar.radio("Go to", list(PAGES), key="nav")
    st.sidebar.caption(f"Saved automatically to {DEFAULT_DATA_FILE.name}. Use only one of the menu or this app at a time.")
    if st.sidebar.button("Load demo data", key="demo_load"):
        count = load_demo_data(system)
        st.sidebar.success(f"Added sample players, coaches and {count} booking requests.")

    PAGES[page](system)


if __name__ == "__main__":
    main()
