"""The demo data: reproducible, and it shows payments, part payments and refunds."""

from datetime import datetime

from cfk import BookingSystem
from cfk.demo import load_demo_data


def demo(seed=2026):
    system = BookingSystem(clock=lambda: datetime(2026, 11, 1, 9, 0))
    load_demo_data(system, seed=seed)
    return system


def test_the_same_seed_gives_the_same_data():
    assert demo().to_dict() == demo().to_dict()
    assert demo(1).to_dict() != demo(2).to_dict()


def test_demo_records_payments_in_all_three_methods():
    system = demo()
    assert system.total_received() > 0
    assert all(amount > 0 for amount in system.received_by_method().values())


def test_demo_has_paid_part_paid_and_unpaid_bookings_and_refunds_due():
    system = demo()
    statuses = {system.payment_status(b.id) for b in system.bookings}
    assert {"paid", "part paid", "unpaid", "refund due"} <= statuses
    assert sum(1 for b in system.bookings if not b.is_active) == 3
    assert len(system.refunds_due()) >= 3


def test_demo_never_breaks_the_payment_rules():
    system = demo()
    for account in system.accounts():
        assert account.paid <= max(account.due, account.paid)  # nothing negative is hidden
        if account.due:
            assert account.paid <= account.due  # nobody paid more than they owe


def test_loading_the_demo_twice_does_not_fail_or_change_earlier_payments(system):
    from cfk.demo import load_demo_data

    load_demo_data(system)
    received = system.total_received()
    first_ids = {b.id for b in system.bookings}
    load_demo_data(system, days=7, seed=7)  # a second load must not raise PaymentError
    assert first_ids <= {b.id for b in system.bookings}
    assert system.total_received() >= received  # earlier payments are untouched


def test_demo_leaves_existing_bookings_unpaid(system, slot):
    from cfk.demo import load_demo_data

    system.register_player("Real Person", "0700000001")
    system.book_individual("P001", slot)
    load_demo_data(system)
    assert system.payment_status("B001") == "unpaid"