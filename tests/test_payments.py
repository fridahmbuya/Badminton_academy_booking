"""Payments and refunds: who owes what, what has been paid, and what is owed back."""

import pytest

from cfk import ANY_COACH, Payment
from cfk.exceptions import NotFoundError, PaymentError
from cfk.payment import combine_statuses, status_for, validate_amount, validate_method


@pytest.fixture
def shared(system, slot):
    """B001: a coached session shared by P001 and P002 (UGX 40,000 each). B002: P003's full court."""
    system.book_individual("P001", slot, "C001")
    system.book_individual("P002", slot, "C001")
    system.book_full_court("P003", 3, slot, ("P004",))
    return system


# ---------- what is owed ----------
def test_each_player_in_a_shared_session_owes_their_own_share(shared):
    assert shared.get_account("B001", "P001").due == 40_000
    assert shared.get_account("B001", "P002").due == 40_000


def test_only_the_person_who_booked_a_full_court_owes(shared):
    assert shared.get_account("B002", "P003").due == 150_000
    assert shared.get_account("B002", "P004").due == 0


def test_nothing_is_owed_on_a_cancelled_booking(shared):
    shared.cancel_booking("B002")
    assert shared.get_account("B002", "P003").due == 0


def test_everything_starts_unpaid(shared):
    assert shared.payment_status("B001") == "unpaid"
    assert len(shared.outstanding()) == 3  # P001, P002, P003
    assert shared.total_received() == 0


# ---------- recording payments ----------
def test_status_moves_from_unpaid_to_part_paid_to_paid(shared):
    shared.record_payment("B001", "P001", 25_000, "mobile money")
    assert shared.payment_status("B001", "P001") == "part paid"
    shared.record_payment("B001", "P001", 15_000)
    assert shared.payment_status("B001", "P001") == "paid"


def test_booking_status_combines_its_players(shared):
    shared.record_payment("B001", "P001", 40_000)
    assert shared.payment_status("B001") == "part paid"  # P002 still owes
    shared.record_payment("B001", "P002", 40_000)
    assert shared.payment_status("B001") == "paid"


def test_payment_details_are_recorded(shared):
    payment = shared.record_payment("B001", "P001", 10_000, "Mobile Money")
    assert isinstance(payment, Payment)
    assert (payment.id, payment.booking_id, payment.player_id) == ("T001", "B001", "P001")
    assert payment.amount == 10_000
    assert payment.method == "mobile money"  # method is normalised
    assert payment.kind == "payment"
    assert shared.payments == (payment,)
    assert shared.payments_for("B001") == [payment]


def test_payment_is_stamped_with_the_system_clock(shared):
    assert shared.record_payment("B001", "P001", 1_000).when == shared.now()


def test_payment_ids_continue_in_order(shared):
    first = shared.record_payment("B001", "P001", 1_000)
    second = shared.record_payment("B001", "P002", 1_000)
    assert (first.id, second.id) == ("T001", "T002")


def test_a_refused_payment_does_not_use_up_an_id(shared):
    with pytest.raises(PaymentError):
        shared.record_payment("B001", "P001", 999_999)
    assert shared.record_payment("B001", "P001", 1_000).id == "T001"


def test_full_court_booker_pays_the_flat_fee(shared):
    shared.record_payment("B002", "P003", 150_000, "card")
    assert shared.payment_status("B002") == "paid"


def test_paying_in_instalments_adds_up(shared):
    for amount in (50_000, 50_000, 50_000):
        shared.record_payment("B002", "P003", amount)
    assert shared.get_account("B002", "P003").balance == 0


def test_payments_can_be_recorded_before_the_session_date(shared):
    # the clock is the day before the session: paying in advance is allowed
    assert shared.record_payment("B001", "P001", 40_000).amount == 40_000


# ---------- payments that are refused ----------
@pytest.mark.parametrize("bad", [0, -5, 12.5, "1000", None, True])
def test_amount_must_be_a_positive_whole_number(shared, bad):
    with pytest.raises(PaymentError, match="positive whole number"):
        shared.record_payment("B001", "P001", bad)


def test_unknown_payment_method_is_rejected(shared):
    with pytest.raises(PaymentError, match="Payment method must be one of"):
        shared.record_payment("B001", "P001", 1_000, "bitcoin")


def test_cannot_pay_more_than_is_owed(shared):
    with pytest.raises(PaymentError, match="more than Player1 still owes"):
        shared.record_payment("B001", "P001", 40_001)
    assert shared.payments == ()  # nothing was recorded


def test_cannot_overpay_in_instalments(shared):
    shared.record_payment("B001", "P001", 30_000)
    with pytest.raises(PaymentError, match="still owes"):
        shared.record_payment("B001", "P001", 10_001)


def test_cannot_pay_again_once_paid_in_full(shared):
    shared.record_payment("B001", "P001", 40_000)
    with pytest.raises(PaymentError, match="already paid"):
        shared.record_payment("B001", "P001", 1_000)


def test_group_member_who_owes_nothing_cannot_pay(shared):
    with pytest.raises(PaymentError, match="owes nothing"):
        shared.record_payment("B002", "P004", 1_000)


def test_cannot_pay_on_a_cancelled_booking(shared):
    shared.cancel_booking("B002")
    with pytest.raises(PaymentError, match="cancelled"):
        shared.record_payment("B002", "P003", 1_000)


def test_unknown_booking_or_player(shared):
    with pytest.raises(NotFoundError):
        shared.record_payment("B999", "P001", 1_000)
    with pytest.raises(NotFoundError):
        shared.record_payment("B001", "P999", 1_000)


# ---------- refunds ----------
def test_leaving_a_shared_session_after_paying_creates_a_refund_due(shared):
    shared.record_payment("B001", "P002", 40_000)
    shared.cancel_booking("B001", "P002")
    account = shared.get_account("B001", "P002")
    assert (account.due, account.paid, account.balance) == (0, 40_000, -40_000)
    assert shared.payment_status("B001", "P002") == "refund due"
    assert [a.player_id for a in shared.refunds_due()] == ["P002"]


def test_recording_the_refund_clears_it(shared):
    shared.record_payment("B001", "P002", 40_000)
    shared.cancel_booking("B001", "P002")
    refund = shared.record_refund("B001", "P002", 40_000, "cash")
    assert refund.kind == "refund"
    assert refund.signed_amount == -40_000
    assert shared.refunds_due() == []
    assert shared.total_received() == 0  # money in minus money out
    assert shared.payment_status("B001", "P002") == "no charge"


def test_refund_can_be_given_in_parts(shared):
    shared.record_payment("B002", "P003", 150_000)
    shared.cancel_booking("B002")
    shared.record_refund("B002", "P003", 100_000)
    assert shared.refunds_due()[0].balance == -50_000
    shared.record_refund("B002", "P003", 50_000)
    assert shared.refunds_due() == []


def test_whole_booking_cancelled_after_payment_is_a_refund_due(shared):
    shared.record_payment("B002", "P003", 150_000)
    shared.cancel_booking("B002")
    assert shared.payment_status("B002") == "refund due"


def test_cancelled_booking_nobody_paid_for_has_no_refund(shared):
    shared.cancel_booking("B002")
    assert shared.refunds_due() == []
    assert shared.payment_status("B002") == "no charge"


def test_cannot_refund_more_than_is_due(shared):
    shared.record_payment("B001", "P002", 40_000)
    shared.cancel_booking("B001", "P002")
    with pytest.raises(PaymentError, match="more than the refund due"):
        shared.record_refund("B001", "P002", 40_001)


def test_cannot_refund_when_nothing_is_due(shared):
    shared.record_payment("B001", "P001", 40_000)  # still in the session
    with pytest.raises(PaymentError, match="No refund is due"):
        shared.record_refund("B001", "P001", 1_000)


def test_a_refund_is_a_new_entry_and_the_payment_is_untouched(shared):
    payment = shared.record_payment("B002", "P003", 150_000)
    shared.cancel_booking("B002")
    shared.record_refund("B002", "P003", 150_000)
    assert [p.kind for p in shared.payments] == ["payment", "refund"]
    assert payment.amount == 150_000


# ---------- totals ----------
def test_totals_and_methods_are_net_of_refunds(shared):
    shared.record_payment("B001", "P001", 40_000, "cash")
    shared.record_payment("B001", "P002", 40_000, "mobile money")
    shared.record_payment("B002", "P003", 150_000, "card")
    shared.cancel_booking("B001", "P002")
    shared.record_refund("B001", "P002", 40_000, "mobile money")
    assert shared.total_received() == 190_000
    assert shared.received_by_method() == {"cash": 40_000, "mobile money": 0, "card": 150_000}


def test_outstanding_lists_only_active_unpaid_amounts(shared):
    shared.record_payment("B001", "P001", 10_000)
    owed = {(a.booking_id, a.player_id): a.balance for a in shared.outstanding()}
    assert owed == {("B001", "P001"): 30_000, ("B001", "P002"): 40_000, ("B002", "P003"): 150_000}


def test_a_cancelled_booking_is_not_outstanding(shared):
    shared.cancel_booking("B002")
    assert ("B002", "P003") not in {(a.booking_id, a.player_id) for a in shared.outstanding()}


# ---------- the small pieces ----------
def test_status_rules():
    assert status_for(40_000, 0) == "unpaid"
    assert status_for(40_000, 10_000) == "part paid"
    assert status_for(40_000, 40_000) == "paid"
    assert status_for(0, 0) == "no charge"
    assert status_for(0, 5_000) == "refund due"


def test_combining_statuses():
    assert combine_statuses([]) == "no charge"
    assert combine_statuses(["paid", "paid"]) == "paid"
    assert combine_statuses(["unpaid", "unpaid"]) == "unpaid"
    assert combine_statuses(["paid", "unpaid"]) == "part paid"
    assert combine_statuses(["paid", "no charge"]) == "paid"
    assert combine_statuses(["unpaid", "refund due"]) == "refund due"


def test_validators():
    assert validate_amount(30_000) == 30_000
    assert validate_method(" CASH ") == "cash"
    with pytest.raises(PaymentError):
        validate_amount(0)
    with pytest.raises(PaymentError):
        validate_method("")


def test_payment_round_trips_through_a_dict(shared):
    payment = shared.record_payment("B001", "P001", 5_000, "card")
    clone = Payment.from_dict(payment.to_dict())
    assert clone.to_dict() == payment.to_dict()
    assert clone.when == payment.when


def test_payment_with_an_unknown_kind_is_rejected(shared):
    data = shared.record_payment("B001", "P001", 5_000).to_dict()
    data["kind"] = "gift"
    with pytest.raises(PaymentError):
        Payment.from_dict(data)


def test_a_fully_paid_account_is_no_longer_outstanding(shared):
    shared.record_payment("B001", "P001", 40_000)
    assert ("B001", "P001") not in {(a.booking_id, a.player_id) for a in shared.outstanding()}
    assert shared.get_account("B001", "P001").balance == 0
