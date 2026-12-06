"""Charges: UGX 30,000 training, +10,000 coach per person, 150,000 flat full court."""

from cfk import ANY_COACH


def test_solo_session_without_coach_costs_30000(system, slot):
    session = system.book_individual("P001", slot)
    assert session.price == 30_000


def test_coached_session_costs_40000_per_person(system, slot):
    session = system.book_individual("P001", slot, ANY_COACH)
    assert session.price_per_person == 40_000
    assert session.price == 40_000


def test_two_players_sharing_a_coach_each_pay_40000(system, slot):
    system.book_individual("P001", slot, "C001")
    session = system.book_individual("P002", slot, "C001")
    assert session.price == 80_000
    assert session.price_for(system.get_player("P001")) == 40_000
    assert session.price_for(system.get_player("P002")) == 40_000


def test_sparring_pair_each_pay_30000(system, slot):
    session = system.book_sparring("P001", "P002", slot)
    assert session.price == 60_000
    assert session.price_for(system.get_player("P001")) == 30_000


def test_price_for_player_not_in_session_is_zero(system, slot):
    session = system.book_individual("P001", slot)
    assert session.price_for(system.get_player("P002")) == 0


def test_full_court_is_flat_150000_for_one_player(system, slot):
    assert system.book_full_court("P001", 1, slot).price == 150_000


def test_full_court_price_does_not_grow_with_group_size(system, slot):
    group = ("P002", "P003", "P004", "P005", "P006")
    booking = system.book_full_court("P001", 1, slot, group)
    assert len(booking.participants) == 6
    assert booking.price == 150_000


def test_cancelled_player_is_no_longer_charged(system, slot):
    system.book_individual("P001", slot, "C001")
    session = system.book_individual("P002", slot, "C001")
    system.cancel_booking(session.id, "P002")
    assert session.price == 40_000
