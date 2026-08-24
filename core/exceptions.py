"""Domain-specific exceptions for W-ZERO.

Per CLAUDE.md rule 5: never return NaN silently. Every failure mode in `core/`
raises one of these with a message a user could act on.
"""

from __future__ import annotations


class WZeroError(Exception):
    """Base class for every error raised by `core/`."""


class AltitudeRangeError(WZeroError):
    """Requested altitude is outside the range the atmosphere model covers."""


class UnitError(WZeroError):
    """Unknown unit, or a conversion between incompatible quantities."""


class ConvergenceError(WZeroError):
    """A fixed-point iteration failed to converge.

    Carries the iteration history so the caller can show the user *how* it
    diverged rather than just that it did.
    """

    def __init__(self, message: str, history: list[float] | None = None) -> None:
        """Record the failure message and, optionally, the iterate history.

        The history is copied rather than aliased, so a caller that keeps
        mutating its working list cannot retroactively rewrite what the
        exception reports.
        """
        super().__init__(message)
        self.history: list[float] = list(history) if history else []


class ValidityWarningError(WZeroError):
    """Inputs fall outside the fitted range of an empirical correlation.

    Only raised where continuing would be meaningless. Where the result is still
    usable but suspect, emit a `core.validity.ValidityWarning` record instead.
    """


class DesignInfeasibleError(WZeroError):
    """No aircraft satisfies the sizing equation as posed.

    Distinct from `ConvergenceError`: the iteration is not struggling, there is
    simply no positive W0 at which structure, fuel, crew and payload add up to
    the whole aircraft. Usually the payload is too heavy for the class, or the
    mission too long. The UI should say so rather than reporting a numerical
    failure the user cannot act on.
    """


class MissionSpecificationError(WZeroError):
    """A mission or segment is under-specified, or specified inconsistently.

    Raised at the point of use rather than at construction, so the message can
    name the offending segment: a prop cruise with no propeller efficiency is
    only wrong once someone asks it for a weight fraction.
    """


class MissingCoefficientError(WZeroError, NotImplementedError):
    """An empirical coefficient has not been entered from its source table yet.

    CLAUDE.md rule 2: a plausible-looking invented constant is worse than a
    missing one, because it fails silently. Every stubbed table entry raises
    this, naming the exact table and page the value must come from.

    Subclasses `NotImplementedError` as well as `WZeroError` so that a caller
    written against either contract catches it.
    """
