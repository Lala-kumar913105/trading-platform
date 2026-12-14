"""Martingale-specific exceptions."""


class MartingaleError(Exception):
    """Base exception for martingale errors."""
    pass


class MartingaleCalculationError(MartingaleError):
    """Raised when a martingale calculation is invalid."""
    pass


class MartingaleStateError(MartingaleError):
    """Raised when martingale state transition is invalid."""
    pass


class MartingaleCapitalError(MartingaleError):
    """Raised when capital limits are exceeded."""
    pass


class MartingaleValidationError(MartingaleError):
    """Raised when martingale input validation fails."""
    pass
