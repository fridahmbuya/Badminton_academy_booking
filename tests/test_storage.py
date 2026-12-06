"""Saving to JSON and loading it back: round trips, autosave, damaged files, and the menu's --file."""

import json
import os
from datetime import datetime

import pytest

from cfk import ANY_COACH, BookingSystem, load_system, open_system, save_system
from cfk.cli import main
from cfk.exceptions import StorageError
from cfk.storage import DEFAULT_DATA_FILE

NOW = datetime(2026, 11, 1, 9, 0)
SLOT = datetime(2026, 11, 2, 19, 0)


def clock():
    return NOW


@pytest.fixture
def filled(system, slot):
    """B001 coached+shared (P001, P002), B002 full court (P003 + P004), B003 cancelled sparring, with payments."""
    system.book_individual("P001", slot, "C001")
    system.book_individual("P002", slot, "C001")
    system.book_full_court("P003", 3, slot, ("P004",))
    system.book_sparring("P005", "P006", slot.replace(hour=10))
    system.cancel_booking("B003")
    system.record_payment("B001", "P001", 40_000, "card")
    system.record_payment("B001", "P002", 20_000, "mobile money")
    system.record_payment("B002", "P003", 150_000)
    system.cancel_booking("B001", "P001")  # P001 paid and left: a refund is due
    return system


def reloaded(system):
    return BookingSystem.from_dict(json.loads(json.dumps(system.to_dict())), clock)


# ---------- round trips ----------
def test_the_saved_data_is_plain_json(filled):
    data = json.loads(json.dumps(filled.to_dict()))
    assert data["version"] == 1
    assert set(data) == {"version", "counters", "players", "coaches", "bookings", "payments"}


def test_a_round_trip_gives_identical_data(filled):
    assert reloaded(filled).to_dict() == filled.to_dict()


def test_people_survive(filled):
    copy = reloaded(filled)
    assert [p.to_dict() for p in copy.players] == [p.to_dict() for p in filled.players]
    assert [c.to_dict() for c in copy.coaches] == [c.to_dict() for c in filled.coaches]
    assert copy.get_player("P003").skill_level == filled.get_player("P003").skill_level
    assert copy.get_coach("C002").specialisation == "doubles"


def test_bookings_survive_with_their_types_players_and_coach(filled):
    copy = reloaded(filled)
    assert [b.id for b in copy.bookings] == ["B001", "B002", "B003"]
    shared, full, cancelled = copy.bookings
    assert type(shared).__name__ == "IndividualSession" and shared.coach.id == "C001"
    assert [p.id for p in shared.participants] == ["P002"]  # P001 had left
    assert type(full).__name__ == "FullCourtBooking" and full.booked_by.id == "P003"
    assert [p.id for p in full.participants] == ["P003", "P004"]
    assert cancelled.status == "cancelled"


def test_active_bookings_are_back_on_their_courts_and_cancelled_ones_are_not(filled, slot):
    copy = reloaded(filled)
    assert copy.get_court(3).bookings == (copy.get_booking("B002"),)
    assert not copy.get_court(1).is_free(slot, slot.replace(minute=30))
    assert all(b.id != "B003" for court in copy.courts for b in court.bookings)


def test_payments_refund_due_and_totals_survive(filled):
    copy = reloaded(filled)
    assert [p.to_dict() for p in copy.payments] == [p.to_dict() for p in filled.payments]
    assert copy.total_received() == filled.total_received() == 210_000
    assert copy.received_by_method() == filled.received_by_method()
    assert [a.player_id for a in copy.refunds_due()] == ["P001"]
    assert copy.payment_status("B002") == "paid"


def test_the_loaded_system_keeps_enforcing_the_rules(filled, slot):
    from cfk.exceptions import DoubleBookingError

    copy = reloaded(filled)
    with pytest.raises(DoubleBookingError):
        copy.book_individual("P003", slot)  # P003 already has the full court


def test_old_bookings_load_even_though_their_time_has_passed(filled):
    later = BookingSystem.from_dict(filled.to_dict(), lambda: datetime(2027, 1, 1, 9, 0))
    assert len(later.bookings) == 3  # loading skips the "not in the past" rule


# ---------- id counters ----------
def test_new_ids_continue_after_loading(filled):
    copy = reloaded(filled)
    assert copy.register_player("New Person", "0772000111").id == "P009"
    assert copy.register_coach("New Coach", "0701000111").id == "C003"
    assert copy.book_individual("P007", SLOT.replace(hour=8)).id == "B004"
    assert copy.record_payment("B004", "P007", 1_000).id == "T004"


def test_counters_are_repaired_when_the_saved_ones_are_too_low(filled):
    data = filled.to_dict()
    data["counters"] = {"P": 0, "C": 0, "B": 0, "T": 0}
    copy = BookingSystem.from_dict(data, clock)
    assert copy.register_player("New Person", "0772000111").id == "P009"
    assert copy.book_individual("P007", SLOT.replace(hour=8)).id == "B004"


def test_a_higher_saved_counter_is_kept_so_old_ids_are_never_reused(system):
    system.register_player("Extra", "0772999000")  # P009
    data = system.to_dict()
    data["players"] = data["players"][:-1]  # P009 was deleted from the file...
    data["counters"]["P"] = 9  # ...but its id was handed out before
    copy = BookingSystem.from_dict(data, clock)
    assert copy.register_player("Another", "0772999111").id == "P010"


# ---------- damaged data is refused, never half-loaded ----------
def damaged(system, change):
    data = json.loads(json.dumps(system.to_dict()))
    change(data)
    return data


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda d: d.update(version=99), "version"),
        (lambda d: d.pop("version"), "version"),
        (lambda d: d.pop("players"), "not valid"),
        (lambda d: d.pop("payments"), "not valid"),
        (lambda d: d["counters"].pop("T"), "not valid"),
        (lambda d: d["counters"].update(P=-1), "counter"),
        (lambda d: d["counters"].update(B=True), "counter"),
        (lambda d: d["counters"].update(B="3"), "counter"),
        (lambda d: d["players"].append(dict(d["players"][0])), "appears twice"),
        (lambda d: d["coaches"].append(dict(d["coaches"][0])), "appears twice"),
        (lambda d: d["bookings"].append(dict(d["bookings"][0])), "appears twice"),
        (lambda d: d["bookings"][0].update(type="tennis"), "Unknown booking type"),
        (lambda d: d["bookings"][0].update(court=9), "not valid"),
        (lambda d: d["bookings"][0].update(players=["P999"]), "not valid"),
        (lambda d: d["bookings"][0].update(coach="C999"), "not valid"),
        (lambda d: d["bookings"][0].update(status="maybe"), "not valid"),
        (lambda d: d["bookings"][0].update(start="tomorrow-ish"), "not valid"),
        (lambda d: d["bookings"][0].update(players=["P001", "P002", "P003"]), "not valid"),
        (lambda d: d["bookings"][1].update(booked_by="P999"), "not valid"),
        (lambda d: d["players"][0].update(phone="abc"), "not valid"),
        (lambda d: d["players"][0].update(skill_level="expert"), "not valid"),
        (lambda d: d["payments"][0].update(booking="B999"), "not valid"),
        (lambda d: d["payments"][0].update(player="P999"), "not valid"),
        (lambda d: d["payments"][0].update(amount=-5), "not valid"),
        (lambda d: d["payments"][0].update(amount="lots"), "not valid"),
        (lambda d: d["payments"][0].update(method="gold"), "not valid"),
        (lambda d: d["payments"][0].update(kind="gift"), "not valid"),
        (lambda d: d["payments"][0].update(when="yesterday"), "not valid"),
    ],
)
def test_damaged_data_raises_storage_error(filled, change, message):
    with pytest.raises(StorageError, match=message):
        BookingSystem.from_dict(damaged(filled, change), clock)


def test_two_active_bookings_on_one_court_at_once_are_refused(filled):
    def overlap(data):
        data["bookings"][1]["court"] = 1  # the full court now clashes with the session on court 1

    with pytest.raises(StorageError, match="already booked"):
        BookingSystem.from_dict(damaged(filled, overlap), clock)


@pytest.mark.parametrize("not_an_object", [[], "text", 5, None])
def test_data_that_is_not_an_object_is_refused(not_an_object):
    with pytest.raises(StorageError, match="not a JSON object"):
        BookingSystem.from_dict(not_an_object, clock)


# ---------- files ----------
def test_save_creates_the_folder_and_a_readable_file(filled, tmp_path):
    path = tmp_path / "new" / "folder" / "data.json"
    assert save_system(filled, path) == path
    assert json.loads(path.read_text(encoding="utf-8")) == filled.to_dict()


def test_save_then_load_round_trips_through_a_file(filled, tmp_path):
    path = tmp_path / "data.json"
    save_system(filled, path)
    assert load_system(path, clock).to_dict() == filled.to_dict()


def test_saving_again_replaces_the_file_and_leaves_no_temporary_files(system, tmp_path):
    path = tmp_path / "data.json"
    save_system(system, path)
    system.register_player("Another Person", "0772555666")
    save_system(system, path)
    assert len(json.loads(path.read_text())["players"]) == 9
    assert os.listdir(tmp_path) == ["data.json"]


def test_a_failed_save_keeps_the_old_file_and_cleans_up(system, tmp_path, monkeypatch):
    path = tmp_path / "data.json"
    save_system(system, path)
    before = path.read_text()
    system.register_player("Another Person", "0772555666")

    def explode(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", explode)
    with pytest.raises(StorageError, match="could not be saved"):
        save_system(system, path)
    assert path.read_text() == before
    assert os.listdir(tmp_path) == ["data.json"]


def test_a_missing_file_gives_a_new_empty_system(tmp_path):
    system = load_system(tmp_path / "nothing.json", clock)
    assert system.players == () and system.bookings == () and system.payments == ()


def test_the_default_file_lives_in_a_data_folder_inside_the_project():
    assert DEFAULT_DATA_FILE.name == "cfk_data.json"
    assert DEFAULT_DATA_FILE.parent.name == "data"


@pytest.mark.parametrize("content", ["", "{oops", "[1, 2", "null", "just words"])
def test_a_file_that_is_not_valid_json_is_refused_and_left_alone(tmp_path, content):
    path = tmp_path / "data.json"
    path.write_text(content)
    with pytest.raises(StorageError):
        load_system(path, clock)
    assert path.read_text() == content


def test_a_file_that_is_not_text_is_refused(tmp_path):
    path = tmp_path / "data.json"
    path.write_bytes(b"\xff\xfe\x00\x01")
    with pytest.raises(StorageError, match="Could not read"):
        load_system(path, clock)


def test_a_folder_in_place_of_the_file_is_refused(tmp_path):
    with pytest.raises(StorageError):
        load_system(tmp_path, clock)


def test_valid_json_with_wrong_contents_is_refused_and_left_alone(tmp_path):
    path = tmp_path / "data.json"
    path.write_text('{"version": 1}')
    with pytest.raises(StorageError):
        load_system(path, clock)
    assert path.read_text() == '{"version": 1}'


# ---------- autosave ----------
def load_fresh(path):
    return open_system(path, clock)


def saved(path):
    return json.loads(path.read_text())


@pytest.fixture
def auto(tmp_path):
    path = tmp_path / "auto.json"
    system = open_system(path, clock)
    system.register_player("Aisha Nakato", "0772100001")
    system.register_player("Brian Okello", "0772100002")
    system.register_coach("Coach Rita", "0700100003", "doubles")
    return system, path


def test_registering_saves(tmp_path):
    path = tmp_path / "auto.json"
    system = open_system(path, clock)
    assert not path.exists()  # nothing changed yet
    system.register_player("Aisha Nakato", "0772100001")
    assert [p["name"] for p in saved(path)["players"]] == ["Aisha Nakato"]
    system.register_coach("Coach Rita", "0700100003")
    assert [c["name"] for c in saved(path)["coaches"]] == ["Coach Rita"]


def test_every_booking_kind_saves(auto):
    system, path = auto
    system.register_player("Charity Namuli", "0772100004")
    system.book_individual("P001", SLOT)
    assert len(saved(path)["bookings"]) == 1
    system.book_sparring("P002", "P003", SLOT.replace(hour=10))
    assert len(saved(path)["bookings"]) == 2
    system.book_full_court("P001", 2, SLOT.replace(hour=12))
    assert len(saved(path)["bookings"]) == 3


def test_joining_a_shared_session_saves(auto):
    system, path = auto
    system.book_individual("P001", SLOT, "C001")
    system.book_individual("P002", SLOT, "C001")
    assert saved(path)["bookings"][0]["players"] == ["P001", "P002"]


def test_cancelling_saves(auto):
    system, path = auto
    system.book_individual("P001", SLOT)
    system.cancel_booking("B001")
    assert saved(path)["bookings"][0]["status"] == "cancelled"


def test_cancelling_one_player_saves(auto):
    system, path = auto
    system.book_individual("P001", SLOT, "C001")
    system.book_individual("P002", SLOT, "C001")
    system.cancel_booking("B001", "P001")
    assert saved(path)["bookings"][0]["players"] == ["P002"]


def test_payments_and_refunds_save(auto):
    system, path = auto
    system.book_individual("P001", SLOT)
    system.record_payment("B001", "P001", 30_000, "card")
    assert [p["kind"] for p in saved(path)["payments"]] == ["payment"]
    system.cancel_booking("B001")
    system.record_refund("B001", "P001", 30_000)
    assert [p["kind"] for p in saved(path)["payments"]] == ["payment", "refund"]


def test_a_refused_change_does_not_touch_the_file(auto):
    from cfk.exceptions import BookingError

    system, path = auto
    system.book_individual("P001", SLOT)
    before = path.read_text()
    for attempt in (
        lambda: system.book_individual("P001", SLOT),  # double booking
        lambda: system.book_individual("P002", SLOT.replace(minute=15)),  # bad time
        lambda: system.record_payment("B001", "P001", 99_999_999),  # overpayment
        lambda: system.register_player("Aisha Nakato", "0772100001"),  # duplicate
    ):
        with pytest.raises(BookingError):
            attempt()
    assert path.read_text() == before


def test_reopening_gives_back_everything(auto):
    system, path = auto
    system.book_individual("P001", SLOT, ANY_COACH)
    system.record_payment("B001", "P001", 10_000)
    again = load_fresh(path)
    assert again.to_dict() == system.to_dict()
    again.register_player("Charity Namuli", "0772100004")
    assert len(load_fresh(path).players) == 3


def test_without_autosave_nothing_is_written(tmp_path):
    path = tmp_path / "auto.json"
    system = open_system(path, clock, autosave=False)
    system.register_player("Aisha Nakato", "0772100001")
    assert not path.exists()


def test_the_listener_can_be_removed(auto):
    system, path = auto
    system.set_change_listener(None)
    system.register_player("Late Arrival", "0772100009")
    assert len(saved(path)["players"]) == 2  # the last save was before this change


def test_a_damaged_file_stops_open_system_and_stays_as_it_was(tmp_path):
    path = tmp_path / "auto.json"
    path.write_text("{broken")
    with pytest.raises(StorageError):
        open_system(path, clock)
    assert path.read_text() == "{broken"


def test_a_failed_autosave_is_reported_but_the_change_is_kept(auto, monkeypatch):
    system, path = auto

    def explode(source, target):
        raise OSError("read-only disk")

    monkeypatch.setattr(os, "replace", explode)
    with pytest.raises(StorageError, match="made in memory"):
        system.register_player("Unsaved Person", "0772100008")
    assert len(system.players) == 3  # the change itself happened


# ---------- the menu's --file and --no-save ----------
@pytest.fixture
def keyboard(monkeypatch):
    def type_answers(*answers):
        items = iter(answers)
        monkeypatch.setattr("builtins.input", lambda prompt="": next(items))

    return type_answers


def test_menu_saves_to_the_chosen_file_and_loads_it_next_time(tmp_path, keyboard, capsys):
    path = tmp_path / "menu.json"
    keyboard("1", "Aisha Nakato", "0772123456", "", "0")
    assert main(["--file", str(path)]) == 0
    assert "Saving automatically" in capsys.readouterr().out
    assert [p["name"] for p in saved(path)["players"]] == ["Aisha Nakato"]

    keyboard("3", "0")
    main(["--file", str(path)])
    assert "Aisha Nakato" in capsys.readouterr().out


def test_no_save_neither_loads_nor_saves(tmp_path, keyboard, capsys):
    path = tmp_path / "menu.json"
    save_system(BookingSystem(), path)
    path.write_text(path.read_text())  # an existing, empty system
    system = BookingSystem()
    system.register_player("Hidden Person", "0772123456")
    save_system(system, path)
    before = path.read_text()

    keyboard("3", "1", "Aisha Nakato", "0772123999", "", "0")
    assert main(["--no-save", "--file", str(path)]) == 0
    out = capsys.readouterr().out
    assert "Not saving" in out and "Hidden Person" not in out
    assert path.read_text() == before


def test_a_damaged_file_stops_the_menu_with_exit_code_1_and_is_not_overwritten(tmp_path, keyboard, capsys):
    path = tmp_path / "menu.json"
    path.write_text("{broken")
    keyboard("0")
    assert main(["--file", str(path)]) == 1
    out = capsys.readouterr().out
    assert "Cannot start" in out and "has not been changed" in out
    assert path.read_text() == "{broken"


# ---------- Windows file locking and bulk changes ----------
def test_save_retries_when_the_file_is_briefly_locked(system, tmp_path, monkeypatch):
    import os

    from cfk import storage

    real_replace, calls = os.replace, []

    def flaky(source, target):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(5, "Access is denied")
        real_replace(source, target)

    monkeypatch.setattr(storage.os, "replace", flaky)
    monkeypatch.setattr(storage.time, "sleep", lambda _: None)
    path = tmp_path / "data.json"
    storage.save_system(system, path)
    assert len(calls) == 3 and path.exists()


def test_save_gives_up_with_a_clear_error_if_the_file_stays_locked(system, tmp_path, monkeypatch):
    from cfk import storage
    from cfk.exceptions import StorageError

    def locked(source, target):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(storage.os, "replace", locked)
    monkeypatch.setattr(storage.time, "sleep", lambda _: None)
    with pytest.raises(StorageError, match="could not be saved"):
        storage.save_system(system, tmp_path / "data.json")
    assert list(tmp_path.glob("*.tmp")) == []  # no leftover temporary file


def test_batched_changes_save_once_at_the_end(system):
    saves = []
    system.set_change_listener(lambda: saves.append(1))
    with system.batched_changes():
        system.register_player("Aisha Nakato", "0772123456")
        system.register_player("Brian Okello", "0772123457")
        assert saves == []
    assert saves == [1]
    system.register_player("Carol Atim", "0772123458")
    assert saves == [1, 1]  # autosave works normally again afterwards


def test_loading_demo_data_saves_once(system):
    from cfk.demo import load_demo_data

    saves = []
    system.set_change_listener(lambda: saves.append(1))
    load_demo_data(system)
    assert saves == [1]