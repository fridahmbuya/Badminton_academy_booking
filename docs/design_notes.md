# Design notes

## 1. Rules the system enforces

| # | Rule | Enforced in |
|---|---|---|
| 1 | Four courts | `config.NUM_COURTS`, `BookingSystem` creates the `Court` objects |
| 2 | Open 08:00-22:00; a 1.5-hour session must fit inside | `BookingSystem._validate_slot` |
| 3 | Sessions start on the hour or half hour | `BookingSystem._validate_slot` |
| 4 | No bookings in the past | `BookingSystem._validate_slot` (uses an injectable clock) |
| 5 | A court cannot hold two overlapping bookings | `Court.add_booking`, `Booking.overlaps` |
| 6 | A player cannot be in two overlapping bookings | `BookingSystem._ensure_player_free` |
| 7 | A coach cannot run two overlapping sessions | `BookingSystem._coach_is_free` |
| 8 | At most 2 players in an individual session | `IndividualSession.add_player` |
| 9 | Individual: UGX 30,000 each; coach adds UGX 10,000 each | `IndividualSession.price_per_person` |
| 10 | Full court: UGX 150,000 flat, any group size, no coach | `FullCourtBooking.price` |
| 11 | Sharing rule: a coached player gets their own session if a court and a coach they would accept are both free; otherwise they join a coached session at the same start time, with a coach they would accept, that has one seat left | `BookingSystem._plan_coached` (`SHARING_RULE`) |
| 12 | Sparring needs an empty court, both players pay | `BookingSystem.book_sparring` |
| 13 | The same name and phone number cannot be registered twice (per role) | `BookingSystem._ensure_not_registered` |
| 14 | A booking that has started cannot be cancelled; a full court cannot be cancelled per player | `BookingSystem.cancel_booking` |
| 15 | A phone number has 7-15 digits (separators do not count) | `person.validate_phone` |
| 16 | Each player owes their own share (the booker owes a full court); a cancelled booking owes nothing | `Booking.amount_due`, `price_for` |
| 17 | A payment is a positive whole number of UGX, by cash, mobile money or card, never more than the balance owed, and not on a cancelled booking | `BookingSystem.record_payment`, `payment.validate_*` |
| 18 | Cancelling after paying creates a refund due; a refund is a separate entry and never more than is due | `BookingSystem.record_refund`, `Account.balance` |
| 19 | Every change is saved; a damaged file is refused and never overwritten | `storage.py`, `BookingSystem.from_dict` |

## 2. Classes

```
                    Exception
                        |
                  BookingError --- InvalidTimeError, CourtUnavailableError,
                                   CoachUnavailableError, SessionFullError,
                                   DoubleBookingError, NotFoundError,
                                   CancellationError, DuplicateError,
                                   PaymentError, StorageError

        Person (abstract)                    Booking (abstract)
        - id, name, phone                    - id, court, start, end, status
        - role (abstract)                    - overlaps(), cancel()
           /          \                      - kind, participants, price,
        Player        Coach                    describe()  (abstract)
        - skill_level - specialisation          /                  \
                                       IndividualSession      FullCourtBooking
                                       - coach (optional)     - booked_by
                                       - up to 2 players      - any number of players
                                       - price per person     - flat price

        Court                       BookingSystem                  Analytics
        - id, bookings              - courts, players, coaches,    - booked value, peak
        - is_free()                   bookings, ledger               demand, occupancy,
        - add/remove_booking()      - register_*, book_*,            utilisation, payments
                                      cancel_booking               - summary_report()
                                    - record_payment/refund
                                    - accounts, outstanding,       dashboard.py
                                      refunds_due                  - filters, figures,
                                    - to_dict / from_dict            day schedule, colours
                                    - set_change_listener
        Payment                     Ledger                         Menu (cli.py), app.py
        - id, booking, player       - add, net_paid, total,        - talk only to
        - amount, method, when        by_method                      BookingSystem,
        - kind: payment | refund                                     Analytics, dashboard
        Account (booking, player,   storage.py
          due, paid -> balance,     - save_system (atomic), load_system, open_system
          status)
```

Relationships:

- `BookingSystem` **has** four `Court`s, many `Player`s, many `Coach`es and many `Booking`s (composition).
- A `Court` **has** the active `Booking`s scheduled on it (association).
- An `IndividualSession` **has** an optional `Coach` and up to two `Player`s; a `FullCourtBooking` **has** a booker and a group of `Player`s.
- `BookingSystem` **has** a `Ledger` of `Payment`s; an `Account` is computed on demand from a booking's `amount_due` and the ledger (association).
- `storage` **uses** a `BookingSystem`: it registers itself as the change listener, so the booking code knows nothing about files.
- `Analytics`, `dashboard`, `Menu` and `app.py` **use** a `BookingSystem` but never change its data directly.

## 3. OOP concepts and where to find them

| Concept | Example | Where |
|---|---|---|
| **Abstraction** | `Person` and `Booking` are abstract; they list what every subclass must provide (`role`; `kind`, `participants`, `price`, `describe`) and cannot be created directly | `person.py`, `booking.py` |
| **Inheritance** | `Player` and `Coach` extend `Person`; `IndividualSession` and `FullCourtBooking` extend `Booking`; every error extends `BookingError` | all modules |
| **Encapsulation** | Private attributes (`_name`, `_players`, `_bookings`); read-only properties; setters that validate; getters that return copies (`participants`, `Court.bookings`, `BookingSystem.players`) | all modules |
| **Polymorphism** | `booking.price` is per-person for an individual session and flat for a full court, yet revenue code just adds up `booking.price`; `price_for(player)` and `amount_due(player)` let payment code ask any booking what a player owes; `describe()` and `__str__` differ per subclass | `booking.py`, `analytics.py`, `system.py` |
| **Separation of concerns** | Objects guard their own rules (a session refuses a third player); `BookingSystem` guards rules that span objects (a player cannot be in two places); `Menu` only handles input/output | `booking.py`, `system.py`, `cli.py` |
| **Custom exceptions** | Each failed rule raises a specific error, so the menu can explain it and tests can assert on it | `exceptions.py` |
| **Single source of truth** | Prices, hours and limits live in `config.py` | `config.py` |
| **Dependency injection** | `BookingSystem(clock=...)` and `Menu(system, input_fn, output_fn)` make time and the keyboard replaceable in tests; `set_change_listener` lets storage hook into changes without the system importing it | `system.py`, `cli.py`, `storage.py` |
| **Serialisation** | Every class that is saved has `to_dict` / `from_dict`; the system rebuilds itself from plain data and validates as it goes | `person.py`, `booking.py`, `payment.py`, `system.py` |
| **Thin interfaces** | The dashboard's filters, figures, day schedule and colours are plain functions in `dashboard.py`, so they are tested with pytest; `app.py` only draws them | `dashboard.py`, `app.py` |

## 4. Key algorithms

**Overlap test.** Two time slots overlap when each starts before the other ends:

```python
self._start < end and start < self.end
```

A 19:00-20:30 booking and a request for 20:30-22:00 do not overlap, so back-to-back sessions are allowed.

**Coached booking (`_plan_coached`).** Without changing anything it returns a `Plan` (a small frozen dataclass).
"A coach they would accept" is any coach for "any free coach", or just the named coach:

1. A new session (`Plan(coach=..., court=...)`) if a coach they would accept and a court are both free.
2. Otherwise a join (`Plan(session=...)`) of a coached session at the same start time, with a coach they
   would accept, that has one seat left. This also happens when a named coach is busy while another coach is free.
3. Otherwise `CoachUnavailableError` (no coach) or `CourtUnavailableError` (no court).

Because planning is separate from booking, `would_share()` can tell the menu "you would share with X"
before asking the player to confirm. A `Plan` replaced an earlier tuple like `("new", coach, court)` so that
callers use named fields instead of remembering what each position means.

**Choosing a court (`_find_free_court`).** Among free courts it picks the one with the fewest bookings so far
(ties go to the lowest number). This spreads use evenly; the first version always chose Court 1,
which made the utilisation report show Court 1 busy and Court 4 idle purely because of the allocation rule.

**Utilisation.** `booked hours / bookable hours` per court over the period from the first to the last booking
day. Bookable hours are whole sessions back to back: 9 x 1.5 = 13.5 hours a day (not the 14 open hours), so a
fully booked court reads 100%. A shared session occupies its court once, however many players it holds.
Because free courts go to the least-used court, per-court utilisation comes out almost equal: it measures the
allocation rule, not demand.

**Occupancy by time of day.** This is the figure that shows demand: for each hour, the court time booked
divided by all court time (4 courts x days x 1 hour). A booking is clipped to each window, so an 18:00-19:30
booking counts 1 hour towards 18:00-19:00 and half an hour towards 19:00-20:00. Peak and off-peak occupancy
are the same calculation over 19:00-21:00 and the other 12 open hours.

**Payments and refunds.** Each player has an `Account` per booking: `due` (from `amount_due`, zero once cancelled),
`paid` (net of refunds, from the ledger) and `balance = due - paid`. The status is derived: unpaid, part paid, paid,
no charge, or refund due (`paid > due`). A payment may not exceed a positive balance. When a booking is cancelled, or a
player leaves a shared session, `due` falls to zero while `paid` stays, so the balance goes negative and the account
shows as a refund due. A refund is a new ledger entry (never an edit), limited to the refund due, so totals are
"money in minus money out" and the history is complete. A booking's status combines its players' statuses.
The collection rate is `1 - still owed / booked value`.

**Saving and loading.** After each successful change a decorator (`@_notifies`) calls the change listener, which
writes the whole system to JSON. The write is atomic: data goes to a temporary file in the same folder, is flushed
to disk, and `os.replace` swaps it over the real file, so a crash cannot leave half a file. Loading rebuilds the
objects with `from_dict`, skips the "not in the past" rule (old bookings must load), but still re-checks everything
else: duplicate ids, unknown players or coaches, a third player in a session, overlapping bookings on a court, and
bad payments. Any problem raises `StorageError`. The id counters are set to the larger of the saved counter and the
highest id in use, so an id is never reused. A damaged file is never overwritten.

**Dashboard.** Filters (date range and booking types) pick the active bookings; `figures` totals them (bookings, player
places, booked value, paid, still owed, peak bookings). The day schedule has one row per half hour and one column per
court; a booking fills the rows from its start to its end and is marked paid or "money still owed". Peak bars are drawn
by splitting one series into a peak column and an other column, which is how Streamlit colours them differently.

**Peak demand.** A booking is "peak" if it overlaps 19:00-21:00 (so a 18:00-19:30 session counts, a 17:30-19:00 one does not).
That makes 6 of the 26 possible start times peak (18:00, 18:30, 19:00, 19:30, 20:00, 20:30). The busiest start time
can therefore be 18:00, just before the window: it is not a contradiction. In the demo data it is also a
by-product of filling slots in time order, because 18:00 takes the empty evening courts first and blocks later starts.

## 5. Assumptions

- Opening hours are 08:00-22:00 (confirmed by the client for this project).
- Sessions always last exactly 1.5 hours.
- The coach fee is paid by each player in a coached session, so two players sharing a coach each pay UGX 40,000.
- Coaches work only in individual sessions, never in full-court bookings.
- Skill level and coach specialisation are stored for information only; no rule uses them. (A possible rule:
  only pair players of the same level in a shared coached session.)
- A single player without a coach gets a whole court for UGX 30,000, while a full court costs UGX 150,000, so at peak
  time one player can tie up a court worth five times as much. The brief allows it; the academy may want a peak rule.
- Booked value is what active bookings are worth; revenue received is what the ledger shows. Payments are records only: no money is processed.
- A payment can be recorded at any time, even before the session; refunds are recorded in full or in parts.
- A full-court booking has no player limit and one flat fee, regardless of group size.
- Times are local; there is no time-zone handling.

## 6. Limitations and possible extensions

- **Storage:** one JSON file, so one program (menu or web app) at a time and no multi-user access. A database would remove this.
- **Payments:** recorded, not processed. A payment-provider interface behind the ledger is the natural extension.
- **Hosting:** Streamlit needs a long-running server, so it runs on a computer or on Streamlit Community Cloud, not on Vercel
  (which has no persistent disk). A hosted version would need a database.
- **Coach preference:** the system picks the first free coach.
- **Sharing:** a joining player must match the other player's exact start time.
- **Users:** no log-in or roles.
- **Interfaces:** there are two, the terminal `Menu` and the Streamlit dashboard in `app.py`. Both only call `BookingSystem`, `Analytics` and `dashboard`, so adding the second interface needed no change to the rules.
- **Testing the web app:** `pytest` covers the rules, the dashboard's logic and the terminal menu. The Streamlit drawing code in `app.py` is a thin layer over those and is checked by using it.
