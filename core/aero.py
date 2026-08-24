"""Drag polar: parasite drag, Oswald efficiency, and the induced-drag factor.

The conceptual-stage drag polar is two numbers:

    C_D = C_D0 + K * C_L^2
    C_D0 = C_fe * S_wet / S_ref          [equivalent skin friction method]
    K    = 1 / (pi * AR * e)

Everything the constraint diagram does rests on those two. A component drag
buildup replacing the C_fe estimate is a legitimate later enhancement, not a v1
requirement -- but the override hooks are here from the start so a better C_D0
can be dropped in without touching `core.constraints`.

Units
-----
SI (CLAUDE.md rule 3). Angles are in RADIANS; use `math.radians` at the boundary.
`C_D0`, `K`, `e`, `AR` and area ratios are dimensionless.

Read this before trusting the Oswald correlations
-------------------------------------------------
The two Raymer correlations implemented here are separate regressions over
separate populations, NOT a continuous piecewise function. At the 30 degree
boundary where they meet they disagree badly -- for AR = 9 the straight form
gives e = 0.78 and the swept form gives e = 0.51.

That is not a bug in this implementation; it is a property of the published
pair, and it means the swept correlation must not be used below the sweep it was
fitted at. Worse, in the moderate-sweep high-AR corner where most jet transports
actually live (AR ~ 9, LE sweep ~ 27 deg), the swept form returns values around
0.5 against a real-aircraft figure nearer 0.80.

So: `oswald_efficiency` applies the straight form below 30 degrees, applies the
swept form above it, and attaches a validity warning whenever the result falls
outside the 0.70-0.85 band that conventional subsonic aircraft occupy. For any
serious transport study, pass `oswald=` explicitly and treat the correlation as
a sanity check rather than a source. `tests/TODO_SOURCES.md` item 9 records this.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from core.exceptions import WZeroError
from core.validity import Severity, ValidityWarning

__all__ = [
    "DragPolar",
    "parasite_drag_coefficient",
    "induced_drag_factor",
    "oswald_efficiency",
    "oswald_efficiency_straight",
    "oswald_efficiency_swept",
    "SWEPT_CORRELATION_THRESHOLD",
    "TYPICAL_OSWALD_BAND",
]


class AeroSpecificationError(WZeroError):
    """A drag polar is under-specified or physically impossible."""


SWEPT_CORRELATION_THRESHOLD = math.radians(30.0)
"""Leading-edge sweep above which the swept Oswald correlation applies, rad.

Raymer, Aircraft Design: A Conceptual Approach -- the swept form is stated as
being for sweeps greater than 30 degrees. Below it, the straight form is the
applicable fit. Confirmed against two independent secondary sources; see
`tests/TODO_SOURCES.md` item 9 for verification against a primary copy.
"""

TYPICAL_OSWALD_BAND = (0.70, 0.85)
"""Range of Oswald efficiency spanned by conventional subsonic aircraft.

Not a source value and not a bound on the physics -- a plausibility band, used
only to decide when the correlations have been pushed somewhere they cannot be
trusted. Outside it, the result carries a warning and the user is told to
override.
"""


def parasite_drag_coefficient(
    equivalent_skin_friction: float,
    wetted_area_ratio: float,
) -> float:
    """C_D0 by the equivalent skin friction method.

        C_D0 = C_fe * S_wet / S_ref

    Parameters
    ----------
    equivalent_skin_friction:
        C_fe, dimensionless. An empirical value per aircraft type -- see
        `core.database`, where the table is stubbed. There is deliberately no
        default here.
    wetted_area_ratio:
        S_wet / S_ref, dimensionless. Typically 4 to 7 for a conventional
        configuration.

    Returns
    -------
    float
        C_D0, dimensionless.

    """
    if equivalent_skin_friction <= 0.0:
        raise AeroSpecificationError(
            f"Equivalent skin friction coefficient is {equivalent_skin_friction}, "
            "which must be positive. Typical values are 0.003 to 0.006."
        )
    if wetted_area_ratio <= 0.0:
        raise AeroSpecificationError(
            f"Wetted area ratio S_wet/S_ref is {wetted_area_ratio}, which must "
            "be positive. Typical values are 4 to 7."
        )
    return equivalent_skin_friction * wetted_area_ratio


def induced_drag_factor(aspect_ratio: float, oswald_efficiency_factor: float) -> float:
    """K in C_D = C_D0 + K*C_L^2.

        K = 1 / (pi * AR * e)

    Parameters
    ----------
    aspect_ratio:
        AR = b^2/S, dimensionless.
    oswald_efficiency_factor:
        e, dimensionless, in (0, 1].

    """
    if aspect_ratio <= 0.0:
        raise AeroSpecificationError(
            f"Aspect ratio is {aspect_ratio}, which must be positive."
        )
    if not 0.0 < oswald_efficiency_factor <= 1.0:
        raise AeroSpecificationError(
            f"Oswald efficiency is {oswald_efficiency_factor}, which must be in "
            "(0, 1]. A value above 1 would mean the wing beats an elliptical "
            "lift distribution; a negative value usually means a correlation "
            "has been evaluated far outside its fitted range."
        )
    return 1.0 / (math.pi * aspect_ratio * oswald_efficiency_factor)


def oswald_efficiency_straight(aspect_ratio: float) -> float:
    """Oswald efficiency for a straight (unswept) wing.

        e = 1.78 * (1 - 0.045 * AR^0.68) - 0.64

    Raymer, Aircraft Design: A Conceptual Approach, Eq. 12.49 (edition-dependent
    numbering). Applicable to leading-edge sweeps below 30 degrees.

    Note e FALLS with aspect ratio in this fit: a high-AR wing carries more of
    its lift near the tips, where the correlation charges it more. That is the
    published behaviour, not a sign error.
    """
    if aspect_ratio <= 0.0:
        raise AeroSpecificationError(
            f"Aspect ratio is {aspect_ratio}, which must be positive."
        )
    return 1.78 * (1.0 - 0.045 * aspect_ratio**0.68) - 0.64


def oswald_efficiency_swept(aspect_ratio: float, sweep_leading_edge: float) -> float:
    """Oswald efficiency for a swept wing.

        e = 4.61 * (1 - 0.045 * AR^0.68) * (cos(Lambda_LE))^0.15 - 3.1

    Raymer, Aircraft Design: A Conceptual Approach, Eq. 12.48 (edition-dependent
    numbering). Fitted for LEADING-EDGE sweeps greater than 30 degrees.

    Parameters
    ----------
    aspect_ratio:
        AR, dimensionless.
    sweep_leading_edge:
        Lambda_LE in RADIANS. Leading edge, not quarter chord -- the two differ
        by several degrees on a tapered wing and the correlation was fitted to
        the former.

    Warnings
    --------
    Read the module docstring before using this below 30 degrees of sweep, or
    at high aspect ratio. The 4.61 multiplier against a -3.1 offset makes it far
    more sensitive to AR than the straight form, and it returns implausibly low
    values in the moderate-sweep high-AR corner where jet transports sit.

    """
    if aspect_ratio <= 0.0:
        raise AeroSpecificationError(
            f"Aspect ratio is {aspect_ratio}, which must be positive."
        )
    if not 0.0 <= sweep_leading_edge < math.pi / 2:
        raise AeroSpecificationError(
            f"Leading-edge sweep is {math.degrees(sweep_leading_edge):.1f} "
            "degrees, which must be in [0, 90). Angles are in RADIANS here; "
            "use math.radians() at the boundary."
        )
    return (
        4.61 * (1.0 - 0.045 * aspect_ratio**0.68) * math.cos(sweep_leading_edge) ** 0.15
        - 3.1
    )


def oswald_efficiency(
    aspect_ratio: float,
    sweep_leading_edge: float = 0.0,
) -> tuple[float, list[ValidityWarning]]:
    """Oswald efficiency from the Raymer correlations, with validity warnings.

    Dispatches on `SWEPT_CORRELATION_THRESHOLD`: the straight form below
    30 degrees of leading-edge sweep, the swept form above it.

    Parameters
    ----------
    aspect_ratio:
        AR, dimensionless.
    sweep_leading_edge:
        Lambda_LE in RADIANS.

    Returns
    -------
    (float, list[ValidityWarning])
        The efficiency, and any reasons to distrust it. The warnings are
        returned rather than raised because an out-of-band value is still the
        best estimate available -- it just should not be used unlabelled.

    Notes
    -----
    The two correlations do not agree where they meet. Near the threshold this
    function says so explicitly, because a 30.1-degree wing and a 29.9-degree
    wing coming out 50% apart in induced drag is otherwise deeply confusing.

    """
    warnings: list[ValidityWarning] = []
    is_swept = sweep_leading_edge > SWEPT_CORRELATION_THRESHOLD

    if is_swept:
        value = oswald_efficiency_swept(aspect_ratio, sweep_leading_edge)
        used = "swept"
    else:
        value = oswald_efficiency_straight(aspect_ratio)
        used = "straight"

    if value <= 0.0:
        warnings.append(
            ValidityWarning(
                code="oswald_correlation_nonphysical",
                message=(
                    f"The {used} Oswald correlation returns {value:.3f} at "
                    f"AR = {aspect_ratio:.1f} and "
                    f"{math.degrees(sweep_leading_edge):.0f} degrees of "
                    "leading-edge sweep, which is not a physical efficiency. "
                    "The correlation is far outside its fitted range. Pass an "
                    "explicit `oswald=` value."
                ),
                severity=Severity.SEVERE,
                source="Raymer, Aircraft Design, Oswald efficiency correlations.",
            )
        )
        return value, warnings

    low, high = TYPICAL_OSWALD_BAND
    if not low <= value <= high:
        warnings.append(
            ValidityWarning(
                code="oswald_outside_typical_band",
                message=(
                    f"The {used} Oswald correlation gives e = {value:.3f} at "
                    f"AR = {aspect_ratio:.1f}, outside the {low:.2f}-{high:.2f} "
                    "band conventional subsonic aircraft occupy. Induced drag "
                    "scales as 1/e, so this moves the whole constraint diagram. "
                    "Pass an explicit `oswald=` value if you have one."
                ),
                severity=Severity.SEVERE,
                source="Raymer, Aircraft Design, Oswald efficiency correlations.",
            )
        )

    near_threshold = abs(
        sweep_leading_edge - SWEPT_CORRELATION_THRESHOLD
    ) < math.radians(5.0)
    if near_threshold:
        other = (
            oswald_efficiency_straight(aspect_ratio)
            if is_swept
            else oswald_efficiency_swept(aspect_ratio, sweep_leading_edge)
        )
        warnings.append(
            ValidityWarning(
                code="oswald_correlation_discontinuity",
                message=(
                    "Leading-edge sweep is within 5 degrees of the 30-degree "
                    f"boundary between the two correlations. The {used} form "
                    f"gives e = {value:.3f}; the other form gives {other:.3f}. "
                    "They are separate regressions over separate populations, "
                    "not a continuous function, so the answer here is sensitive "
                    "to which side of the boundary the wing falls on."
                ),
                severity=Severity.CAUTION,
                source="Raymer, Aircraft Design, Oswald efficiency correlations.",
            )
        )

    return value, warnings


@dataclass(frozen=True)
class DragPolar:
    """A parabolic drag polar, C_D = C_D0 + K*C_L^2.

    Attributes
    ----------
    cd0:
        Zero-lift drag coefficient.
    k:
        Induced drag factor, 1/(pi*AR*e).
    provenance:
        How this polar was arrived at, for the traceability the UI needs.
    warnings:
        Reasons to distrust it, carried through to the warnings panel.

    """

    cd0: float
    k: float
    provenance: str = ""
    warnings: tuple[ValidityWarning, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        """Reject a polar that is not physically meaningful."""
        if self.cd0 <= 0.0:
            raise AeroSpecificationError(
                f"C_D0 is {self.cd0}, which must be positive. A body with no "
                "zero-lift drag has no wetted area."
            )
        if self.k <= 0.0:
            raise AeroSpecificationError(
                f"K is {self.k}, which must be positive. K = 1/(pi*AR*e), so a "
                "non-positive value means AR or e is non-positive."
            )

    @classmethod
    def from_geometry(
        cls,
        *,
        aspect_ratio: float,
        equivalent_skin_friction: float | None = None,
        wetted_area_ratio: float | None = None,
        sweep_leading_edge: float = 0.0,
        cd0: float | None = None,
        oswald: float | None = None,
    ) -> DragPolar:
        """Build a polar from geometry, with override hooks at both ends.

        Parameters
        ----------
        aspect_ratio:
            AR. Always required: it sets K even when `oswald` is overridden.
        equivalent_skin_friction, wetted_area_ratio:
            Inputs to the C_fe method. Required unless `cd0` is given directly.
        sweep_leading_edge:
            Lambda_LE in RADIANS, for the Oswald correlation. Ignored when
            `oswald` is given.
        cd0:
            Override the C_fe estimate with a known or computed C_D0 -- e.g.
            from a component buildup, or from a published figure.
        oswald:
            Override the correlation with a known e. Strongly recommended for
            moderately swept transports; see the module docstring.

        Returns
        -------
        DragPolar

        """
        warnings: list[ValidityWarning] = []
        notes: list[str] = []

        if cd0 is not None:
            if cd0 <= 0.0:
                raise AeroSpecificationError(
                    f"Overridden C_D0 is {cd0}, which must be positive."
                )
            resolved_cd0 = cd0
            notes.append(f"C_D0 = {cd0:.5f} (supplied directly)")
        else:
            if equivalent_skin_friction is None or wetted_area_ratio is None:
                raise AeroSpecificationError(
                    "C_D0 needs either an explicit `cd0`, or both "
                    "`equivalent_skin_friction` (C_fe) and `wetted_area_ratio` "
                    "(S_wet/S_ref). C_fe is an empirical value per aircraft "
                    "type -- see core.database, where the table is stubbed."
                )
            resolved_cd0 = parasite_drag_coefficient(
                equivalent_skin_friction, wetted_area_ratio
            )
            notes.append(
                f"C_D0 = C_fe*S_wet/S_ref = {equivalent_skin_friction:.4f}"
                f"*{wetted_area_ratio:.2f} = {resolved_cd0:.5f}"
            )

        if oswald is not None:
            if not 0.0 < oswald <= 1.0:
                raise AeroSpecificationError(
                    f"Overridden Oswald efficiency is {oswald}, which must be "
                    "in (0, 1]."
                )
            resolved_e = oswald
            notes.append(f"e = {oswald:.3f} (supplied directly)")
        else:
            resolved_e, oswald_warnings = oswald_efficiency(
                aspect_ratio, sweep_leading_edge
            )
            warnings.extend(oswald_warnings)
            form = (
                "swept"
                if sweep_leading_edge > SWEPT_CORRELATION_THRESHOLD
                else "straight"
            )
            notes.append(
                f"e = {resolved_e:.3f} (Raymer {form} correlation, "
                f"AR = {aspect_ratio:.2f}, "
                f"Lambda_LE = {math.degrees(sweep_leading_edge):.1f} deg)"
            )

        k = induced_drag_factor(aspect_ratio, resolved_e)
        notes.append(f"K = 1/(pi*AR*e) = {k:.5f}")

        return cls(
            cd0=resolved_cd0,
            k=k,
            provenance="; ".join(notes),
            warnings=tuple(warnings),
        )

    def drag_coefficient(self, lift_coefficient: float) -> float:
        """C_D at a given C_L."""
        return self.cd0 + self.k * lift_coefficient**2

    def lift_to_drag(self, lift_coefficient: float) -> float:
        """L/D at a given C_L."""
        return lift_coefficient / self.drag_coefficient(lift_coefficient)

    @property
    def lift_to_drag_max(self) -> float:
        """Maximum L/D.

            (L/D)_max = 1 / (2*sqrt(C_D0 * K))

        Occurs where induced drag equals parasite drag.
        """
        return 1.0 / (2.0 * math.sqrt(self.cd0 * self.k))

    @property
    def lift_coefficient_at_max_lift_to_drag(self) -> float:
        """C_L at which L/D is maximised: sqrt(C_D0/K)."""
        return math.sqrt(self.cd0 / self.k)

    @property
    def lift_coefficient_at_max_endurance_prop(self) -> float:
        """C_L maximising C_L^1.5/C_D -- minimum power, so best prop endurance.

        Occurs at C_L = sqrt(3*C_D0/K), a higher lift coefficient (and lower
        speed) than best L/D. This is why a prop patrol aircraft loiters slower
        than it cruises, and it is the C_L a loiter segment should be sized at.
        """
        return math.sqrt(3.0 * self.cd0 / self.k)

    def oswald_efficiency_implied(self, aspect_ratio: float) -> float:
        """Recover e from K and AR: e = 1/(pi*AR*K).

        Useful for reporting, and for checking an overridden polar against the
        band real aircraft occupy.
        """
        if aspect_ratio <= 0.0:
            raise AeroSpecificationError(
                f"Aspect ratio is {aspect_ratio}, which must be positive."
            )
        return 1.0 / (math.pi * aspect_ratio * self.k)
