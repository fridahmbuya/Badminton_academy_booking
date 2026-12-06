"""Saving the booking system to a JSON file, and loading it again.

Writes are atomic: the data goes to a temporary file first and is then moved over the real
file, so a crash or a full disk cannot leave a half-written file behind. A damaged file is
never overwritten; loading it raises StorageError and the file is left exactly as it was.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from .exceptions import StorageError
from .system import BookingSystem

DEFAULT_DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "cfk_data.json"


def _replace_with_retry(source, target, attempts: int = 20, pause: float = 0.1) -> None:
    """os.replace, retried briefly: on Windows an antivirus scanner, search indexer or sync tool can
    hold the file for a moment and make the swap fail with 'Access is denied'."""
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(pause)


def save_system(system: BookingSystem, path: str | os.PathLike = DEFAULT_DATA_FILE) -> Path:
    """Write the whole system to `path` (creating its folder if needed). Returns the path."""
    path = Path(path)
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump(system.to_dict(), file, indent=2, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        _replace_with_retry(temporary, path)
        temporary = None
    except (OSError, TypeError, ValueError) as error:
        raise StorageError(
            f"The change was made in memory but could not be saved to {path}: {error}"
        ) from None
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)
    return path


def load_system(
    path: str | os.PathLike = DEFAULT_DATA_FILE, clock: Callable[[], datetime] = datetime.now
) -> BookingSystem:
    """Read a saved system. A missing file gives a new, empty system; a damaged one raises StorageError."""
    path = Path(path)
    if not path.exists():
        return BookingSystem(clock)
    try:
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
    except (OSError, UnicodeDecodeError) as error:
        raise StorageError(f"Could not read {path}: {error}") from None
    except json.JSONDecodeError as error:
        raise StorageError(f"{path} is not valid JSON ({error}). It has been left untouched.") from None
    return BookingSystem.from_dict(data, clock)


def open_system(
    path: str | os.PathLike = DEFAULT_DATA_FILE,
    clock: Callable[[], datetime] = datetime.now,
    autosave: bool = True,
) -> BookingSystem:
    """Load the system from `path` and, with autosave, save it again after every change."""
    system = load_system(path, clock)
    if autosave:
        system.set_change_listener(lambda: save_system(system, path))
    return system
