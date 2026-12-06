# CFK Badminton Academy Booking System

A booking system for CFK Badminton Academy, written in Python for the CSC8101 Object-Oriented
Programming project. It manages four courts, individual, sparring and full-court bookings, coaching,
pricing, payments and refunds, and management reports. It has a terminal menu and a Streamlit web
dashboard and it saves everything to a JSON
file automatically.

## What it does

- Register players and coaches (validated names, phone numbers and skill levels). The same name and
  phone number cannot be registered twice.
- Book **individual sessions** (with or without a coach), **sparring sessions** (two players, no coach)
  and **full courts** (any group size).
- Share a coached session between two players who booked separately (see the sharing rule below).
- Stop double bookings, overlapping reservations, bookings outside opening hours, bookings in the past,
  and over-full sessions.
- Show courts, free start times, shared sessions that still have a seat, and booking records.
- Cancel a whole booking, or just one player from a shared session. A booking that has already
  started cannot be cancelled, and a full court can only be cancelled as a whole.
- **Record payments** (cash, mobile money, card) in full or in instalments, see who still owes what,
  and **record refunds** when someone cancels after paying. These are records only: no money is processed.
- **Save automatically** to `data/cfk_data.json` after every change, and load it again next time.
- Produce a management report: booked value, payments collected and owed, peak-hour demand (7-9 PM),
  court occupancy by hour of the day, and court utilisation.

## Business rules

| Rule | Value |
|---|---|
| Courts | 4 |
| Opening hours | 08:00 - 22:00 |
| Session length | 1.5 hours, starting on the hour or half hour |
| Individual session, no coach | UGX 30,000 per person (training fee) |
| Individual session, with coach | UGX 40,000 per person (30,000 training + 10,000 coach) |
| Players per individual session | at most 2 (coached, or sparring partners) |
| Full court | UGX 150,000 flat, any number of players, no coach |
| Peak hours | 19:00 - 21:00 |
| Payments | may be made any time, in parts, per player, never more than the balance owed |
| Cancelling after paying | the money becomes a **refund due** until a refund is recorded |

**Sharing rule.** A coached player gets their own session if a court and a coach they would accept
are both free; otherwise they join a coached session at the same start time, with a coach they
would accept, that has one seat left. "A coach they would accept" is any coach if they chose "any
free coach", or only that coach if they named one. Once a session has two players it is closed.
In a shared session each player pays their own share. For a full court the person who booked pays
the flat fee. All of these values live in `cfk/config.py`.

**Names used in this project.** The business talks about three kinds of booking, the code has two
booking classes, and the report groups bookings into three categories:

| Business term | Class in the code | Report category |
|---|---|---|
| Individual session, no coach | `IndividualSession` (no coach, one player) | Non-coached session |
| Sparring session (two players) | `IndividualSession` (no coach, two players) | Non-coached session |
| Coached session (one or two players) | `IndividualSession` (with a coach) | Coached session |
| Full court | `FullCourtBooking` | Full court |

Skill level and coach specialisation are recorded for information only. No booking rule uses them.

## Requirements

- Python 3.10 or newer (developed and tested on Python 3.13)
- The program itself uses only the standard library. `pytest` runs the tests; `streamlit` (free) runs the
  web dashboard and brings `pandas` with it. All are in `requirements.txt`.

## Setup

Open the project folder (the one containing `cfk/`, `tests/` and this file) in a terminal.

**Windows**
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

**Mac / Linux**
```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Run the terminal menu

```
python main.py
```

(`python -m cfk` does the same.) Pick a number from the menu. Leave any answer blank to go back to the
menu. Dates are `YYYY-MM-DD` (or `today` / `tomorrow`), times are 24-hour `HH:MM`, and amounts can be
written `30000`, `30,000` or `UGX 30,000`.

| Option | What it does |
|---|---|
| 1-3 | register a player, register a coach, view people |
| 4-5 | view courts for a day, check free start times |
| 6-8 | book an individual session, a sparring session, a full court |
| 9-10 | view booking records, cancel a booking (shows any refund due) |
| 11-13 | record a payment, record a refund, view payments and balances |
| 14 | reports and analytics |
| 15 | load demo data |

**Saving.** Changes are saved automatically to `data/cfk_data.json` inside the project folder.

```
python main.py --file other.json     use a different data file
python main.py --no-save             work in memory only; nothing is loaded or saved
```

To start from scratch, delete `data/cfk_data.json`. If the file is damaged the program refuses to start
(exit code 1) and leaves it untouched, so nothing is overwritten by mistake.

For a quick tour without touching your real data, run `python main.py --no-save`, choose **15** (load demo
data), then **9**, **13** and **14**.

**Reading the report.** *Booked value* is what the active bookings are worth, paid or not; the PAYMENTS
section shows what has actually been received, what is still owed and what is due back as refunds.
*Court occupancy by hour* is the figure that shows demand: how much of all court time is booked at 19:00
compared with 10:00. *Court utilisation* per court comes out almost equal on purpose, because free courts
go to the least-used court, so it reflects that allocation rule and not demand. Utilisation is measured
against **bookable** hours (9 back-to-back sessions = 13.5 hours a day), so a fully booked court reads 100%.
The busiest start time (for example 18:00) can sit just before the 19:00-21:00 peak: a booking counts as peak
if it overlaps the window, which is true for 6 of the 26 possible start times (18:00 to 20:30).

## Run the web dashboard

```
streamlit run app.py
```

Streamlit is free and installs with `pip install -r requirements.txt`. A browser tab opens in the academy
colours. The **Dashboard** is interactive:

- Quick-action buttons jump to booking, payments, registration and reports.
- Pick a **date range** and **booking types**, and the tiles (bookings, player places, booked value, paid so
  far, still owed) and charts change with them. **All dates** resets the range.
- **Schedule** shows one day as a grid of half-hours by court. Use Previous day / Next day or pick a date; bookings
  with money still owed have a red edge and the 19:00-21:00 peak rows are tinted red. Choose a booking to see its
  details and payment status.
- **Trends** switches between booked value by day, bookings by start time and court occupancy by hour, with the
  peak bars drawn in red.
- **Needs attention** lists refunds due and who owes money, then the next bookings.

The other pages cover registering people, making bookings (individual, sparring, full court), courts and
availability, booking records with cancelling, payments and refunds, and reports with charts. **Load demo
data** in the sidebar fills everything with sample bookings and payments. The app uses exactly the same
`BookingSystem` and data file as the terminal menu, so **run only one of them at a time**. The colours are set
in `.streamlit/config.toml` and `cfk/dashboard.py`.

## Run the tests

```
pytest
```

The tests cover pricing, invalid bookings, overlapping reservations, court capacity, the sharing rule,
cancellation rules, duplicate registrations, availability, payments and refunds, saving and loading (including
damaged files), analytics, the dashboard's logic and the terminal menu.

## Project structure

```
cfk_badminton/
├── main.py              start the terminal menu
├── app.py               the Streamlit web dashboard
├── .streamlit/
│   └── config.toml      the academy colours for Streamlit
├── cfk/
│   ├── config.py        prices, hours and other rules in one place
│   ├── exceptions.py    BookingError and its specific subclasses
│   ├── person.py        Person (abstract), Player, Coach, validation
│   ├── court.py         Court and its schedule
│   ├── booking.py       Booking (abstract), IndividualSession, FullCourtBooking
│   ├── payment.py       Payment, Ledger, Account: what is owed, paid and refunded
│   ├── system.py        BookingSystem: all rules that involve many objects
│   ├── storage.py       saving and loading the JSON data file
│   ├── analytics.py     booked value, payments, peak-hour and utilisation reports
│   ├── dashboard.py     the dashboard's filters, figures, day schedule and colours
│   ├── demo.py          sample bookings and payments for demonstrations
│   └── cli.py           the terminal menu
├── tests/               pytest test files
├── data/                created on first save: cfk_data.json
├── docs/
│   ├── design_notes.md  design, OOP concepts and algorithms
│   ├── pytest.ini
└── requirements.txt
```

## Using it as a library

```python
from datetime import datetime
from cfk import BookingSystem, ANY_COACH

system = BookingSystem()                      # in memory; use open_system() to load and save a file
player = system.register_player("Aisha Nakato", "0772123456")
system.register_coach("Coach Patrick", "0700111222", "singles")

start = datetime(2027, 1, 12, 19, 0)          # must be a future date, so change it if this has passed
session = system.book_individual(player.id, start, ANY_COACH)
print(session)                                # B001 | Court 1 | ... | UGX 40,000

system.record_payment(session.id, player.id, 40_000, "mobile money")
print(system.payment_status(session.id))      # paid
```

## Known limitations

- Payments are **recorded, not processed**: there is no connection to mobile money or card services.
- Data lives in one JSON file, so only one program (menu or web app) should use it at a time, and there is no
  multi-user access.
- Streamlit needs a server that keeps running, so the dashboard runs on your computer or on Streamlit Community
  Cloud. It cannot run on Vercel, and a hosted copy would need a database instead of a local file.
- A player joining a shared session must match its exact start time, and the system picks the first free coach.
- No user accounts or staff/customer roles: whoever runs the program can do everything.
- Business assumption: a single player with no coach gets a whole court for UGX 30,000, while a full court
  costs UGX 150,000. At peak time one player can therefore occupy a court that could earn five times as much.
  The brief allows this, so the system does not prevent it; the academy may want a peak-time rule.
- The Streamlit pages are not covered by pytest; the rules and figures they show are (including `dashboard.py`).
