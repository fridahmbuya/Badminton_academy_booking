"""Custom exceptions so the interface can show clear, specific messages."""


class BookingError(Exception):
    """Base class for every booking-related error."""


class InvalidTimeError(BookingError):
    """The requested time is outside opening hours, off-grid or in the past."""


class CourtUnavailableError(BookingError):
    """No court is free for the requested slot."""


class CoachUnavailableError(BookingError):
    """No coach the player would accept is free, and there is no shared session left to join."""


class SessionFullError(BookingError):
    """The shared session already has the maximum number of players."""


class DoubleBookingError(BookingError):
    """A player or coach already has an overlapping booking."""


class NotFoundError(BookingError):
    """A player, coach, court or booking id does not exist."""


class CancellationError(BookingError):
    """The booking cannot be cancelled this way (it has already started, or the request does not fit)."""


class DuplicateError(BookingError):
    """A person with the same name and phone number is already registered."""


class PaymentError(BookingError):
    """A payment or refund was refused (bad amount, unknown method, or more than is owed)."""


class StorageError(BookingError):
    """The data file could not be read or written, or its contents are not valid."""
