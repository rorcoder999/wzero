"""Validity warnings for empirical correlations.

CLAUDE.md: the empty-weight and fuselage correlations are regressions over
historical aircraft. When inputs fall outside the fitted range, the result must
carry a warning that propagates to the UI.

A warning is a *record*, not an exception. The distinction matters: an
extrapolated result is still the best answer available and the user should see
it, but they should see it labelled. Raising would hide the number; returning it
silently would launder a guess as a result.

Phase 6 renders these in the UI warnings panel. Nothing here imports anything
outside the standard library, so warnings can be attached anywhere in `core/`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

__all__ = ["Severity", "ValidityWarning", "range_check"]


class Severity(StrEnum):
    """How far outside its fitted range a correlation has been pushed."""

    INFO = "info"
    """Worth knowing, but the result is inside the range the method covers."""

    CAUTION = "caution"
    """Outside the fitted range, but not far. Treat the result as indicative."""

    SEVERE = "severe"
    """Well outside the fitted range. The result is an extrapolation only."""


@dataclass(frozen=True)
class ValidityWarning:
    """One reason a result should be treated with suspicion.

    Attributes
    ----------
    code:
        Stable machine-readable identifier, e.g. ``"w0_outside_class_range"``.
        The UI keys off this; the message is for humans and may be reworded.
    message:
        One sentence a user can act on, stating the value and the bound.
    severity:
        See `Severity`.
    source:
        Where the fitted range comes from, so the user can check it.

    """

    code: str
    message: str
    severity: Severity = Severity.CAUTION
    source: str = ""

    def __str__(self) -> str:
        """Render as ``[severity] message``."""
        return f"[{self.severity.value}] {self.message}"


@dataclass
class WarningCollector:
    """Accumulates warnings during a computation.

    Deliberately mutable and deliberately local: pass one down a call chain,
    never store one at module level (CLAUDE.md rule 1 forbids globals).
    """

    warnings: list[ValidityWarning] = field(default_factory=list)

    def add(self, warning: ValidityWarning) -> None:
        """Append a warning."""
        self.warnings.append(warning)

    def extend(self, warnings: list[ValidityWarning]) -> None:
        """Append several warnings."""
        self.warnings.extend(warnings)

    def as_tuple(self) -> tuple[ValidityWarning, ...]:
        """Freeze the accumulated warnings for attaching to a result."""
        return tuple(self.warnings)

    @property
    def worst(self) -> Severity | None:
        """The highest severity present, or None if there are no warnings."""
        if not self.warnings:
            return None
        order = [Severity.INFO, Severity.CAUTION, Severity.SEVERE]
        return max((w.severity for w in self.warnings), key=order.index)


def range_check(
    value: float,
    bounds: tuple[float, float] | None,
    *,
    code: str,
    quantity: str,
    units: str,
    source: str = "",
    severe_factor: float = 2.0,
) -> ValidityWarning | None:
    """Check `value` against a fitted range, returning a warning or None.

    Parameters
    ----------
    value:
        The quantity being checked.
    bounds:
        ``(low, high)`` of the fitted range, or ``None`` if the range is not
        known -- in which case no warning is produced, because "we do not know
        the range" is not evidence that the value is outside it.
    code, quantity, units, source:
        Populate the resulting `ValidityWarning`.
    severe_factor:
        How far past a bound counts as `Severity.SEVERE` rather than
        `Severity.CAUTION`. A value more than `severe_factor` times the high
        bound (or less than the low bound divided by it) is severe.

    Returns
    -------
    ValidityWarning | None

    """
    if bounds is None:
        return None

    low, high = bounds
    if low <= value <= high:
        return None

    if value > high:
        severity = Severity.SEVERE if value > high * severe_factor else Severity.CAUTION
        comparison = f"above the fitted upper bound of {high:,.0f} {units}"
    else:
        severity = Severity.SEVERE if value < low / severe_factor else Severity.CAUTION
        comparison = f"below the fitted lower bound of {low:,.0f} {units}"

    return ValidityWarning(
        code=code,
        message=(
            f"{quantity} is {value:,.0f} {units}, {comparison}. "
            "The correlation is a regression over historical aircraft and is "
            "being extrapolated here."
        ),
        severity=severity,
        source=source,
    )
