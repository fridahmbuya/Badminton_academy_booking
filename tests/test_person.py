import pytest

from cfk import Coach, Person, Player


def test_person_is_abstract():
    with pytest.raises(TypeError):
        Person("X001", "Nobody", "0772123456")


def test_player_and_coach_roles_differ():
    assert Player("P001", "Aisha", "0772123456").role == "Player"
    assert Coach("C001", "Brian", "0701555888").role == "Coach"


def test_name_is_trimmed():
    assert Player("P001", "  Aisha  ", "0772123456").name == "Aisha"


@pytest.mark.parametrize("bad_name", ["", "   ", None])
def test_empty_name_rejected(bad_name):
    with pytest.raises(ValueError):
        Player("P001", bad_name, "0772123456")


@pytest.mark.parametrize("bad_phone", ["", "abc", "12345", "0772-ABC-456", "1" * 20, "-------", "+- - -  - -", "123 45-6", "+ 1 2 3 4 5 6"])
def test_invalid_phone_rejected(bad_phone):
    with pytest.raises(ValueError):
        Player("P001", "Aisha", bad_phone)


@pytest.mark.parametrize("good_phone", ["0772123456", "+256 772 123 456", "0772-123-456"])
def test_valid_phone_accepted(good_phone):
    assert Player("P001", "Aisha", good_phone).phone == good_phone


def test_phone_counts_digits_not_characters():
    # 7 separators are not 7 digits, and the message names the digit rule
    with pytest.raises(ValueError, match="7-15 digits"):
        Player("P001", "Aisha", "-------")
    assert Player("P001", "Aisha", "+1 2 3 4 5 6 7").phone == "+1 2 3 4 5 6 7"  # exactly 7 digits
    assert Player("P001", "Aisha", "1" * 15).phone == "1" * 15  # the longest allowed
    with pytest.raises(ValueError):
        Player("P001", "Aisha", "1" * 16)


def test_skill_level_is_normalised_and_validated():
    assert Player("P001", "Aisha", "0772123456", " Advanced ").skill_level == "advanced"
    with pytest.raises(ValueError):
        Player("P001", "Aisha", "0772123456", "expert")


def test_id_is_read_only():
    player = Player("P001", "Aisha", "0772123456")
    with pytest.raises(AttributeError):
        player.id = "P999"


def test_people_with_same_id_are_equal():
    assert Player("P001", "Aisha", "0772123456") == Player("P001", "Other", "0701555888")
    assert Player("P001", "Aisha", "0772123456") != Player("P002", "Aisha", "0772123456")
