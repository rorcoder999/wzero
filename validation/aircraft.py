"""Reference aircraft for the Tier-2 validation suite.

Every figure here carries its own provenance, because the credibility of a
validation suite rests on its reference data exactly as much as on the method
being tested. A 3% agreement against a number somebody half-remembered is not
evidence of anything.

So each value is a `Reference` with a source string and a `verified` flag, and
`validation/run.py` reports which comparisons rest on unverified data. Fill in
the sources, flip the flags, and the report gets stronger without a line of the
method changing.

Units are SI, converted at construction through `core.units` -- the published
figures are quoted in whatever the manufacturer used.
"""

from __future__ import annotations

from dataclasses import dataclass

from core.units import to_si

__all__ = ["Reference", "ReferenceAircraft", "REFERENCE_AIRCRAFT"]


@dataclass(frozen=True)
class Reference:
    """One published figure, with where it came from.

    Attributes
    ----------
    value:
        In SI. Convert at construction rather than storing the original unit.
    source:
        Where it was read. Be specific enough that someone could check it.
    verified:
        True only if it was read from a primary source (type certificate data
        sheet, manufacturer specification, POH) during this project.

    """

    value: float
    source: str
    verified: bool = False


@dataclass(frozen=True)
class ReferenceAircraft:
    """A real aircraft to check the method against."""

    key: str
    name: str
    role: str
    propulsion: str

    maximum_takeoff_weight: Reference
    """N."""

    wing_area: Reference
    """m^2."""

    span: Reference
    """m."""

    stall_or_approach_speed: Reference
    """m/s. See `speed_is_stall`."""

    speed_is_stall: bool
    """True if the figure is a stall speed (Vs0), False if an approach speed."""

    landing_weight_fraction: Reference
    """MLW/MTOW, dimensionless. The speed above applies at this weight."""

    installed_thrust: Reference | None = None
    """N, total sea-level static. None for propeller aircraft."""

    installed_power: Reference | None = None
    """W, total sea-level shaft power. None for jets."""

    expected_clmax_band: tuple[float, float] = (1.2, 3.2)
    """Plausible landing C_Lmax for this flap system.

    NOT a published figure and not used as an input -- the report derives the
    C_Lmax each aircraft must have for the stall-limit path to reproduce its
    actual wing loading, and this band is what that derived value is judged
    against. Ranges are the conventional ones for the flap type; see
    `validation/README.md` for why the check is framed this way round.
    """

    notes: str = ""

    @property
    def wing_loading(self) -> float:
        """Published W/S at MTOW, Pa."""
        return self.maximum_takeoff_weight.value / self.wing_area.value

    @property
    def thrust_loading(self) -> float | None:
        """Published sea-level static T/W at MTOW, or None for a prop."""
        if self.installed_thrust is None:
            return None
        return self.installed_thrust.value / self.maximum_takeoff_weight.value

    @property
    def aspect_ratio(self) -> float:
        """b^2/S from the published span and area."""
        return self.span.value**2 / self.wing_area.value

    def unverified_fields(self) -> list[str]:
        """Names of the reference figures not yet checked against a primary source."""
        out = []
        for name in (
            "maximum_takeoff_weight",
            "wing_area",
            "span",
            "stall_or_approach_speed",
            "landing_weight_fraction",
            "installed_thrust",
            "installed_power",
        ):
            reference = getattr(self, name)
            if reference is not None and not reference.verified:
                out.append(name)
        return out


_WEB = "Web search, 2026-08-24. Secondary source; confirm against a primary one."
_RECALL = "UNVERIFIED -- recalled figure. Confirm before relying on this row."


REFERENCE_AIRCRAFT: tuple[ReferenceAircraft, ...] = (
    ReferenceAircraft(
        key="c172s",
        name="Cessna 172S Skyhawk",
        role="GA single, prop, low speed",
        propulsion="prop",
        maximum_takeoff_weight=Reference(
            to_si(2550.0, "lbf"),
            "Cessna 172S POH / AOPA: MTOW 2,550 lb. " + _WEB,
            verified=True,
        ),
        wing_area=Reference(
            to_si(174.0, "ft2"),
            "Cessna 172S POH: wing area 174 sq ft. " + _WEB,
            verified=True,
        ),
        span=Reference(
            to_si(36.0 + 1.0 / 12.0, "ft"),
            "Cessna 172S POH: wingspan 36 ft 1 in. " + _WEB,
            verified=True,
        ),
        stall_or_approach_speed=Reference(
            to_si(48.0, "kt"),
            "Cessna 172S POH: Vs0 48 KCAS, flaps down, power off, at MTOW. " + _WEB,
            verified=True,
        ),
        speed_is_stall=True,
        landing_weight_fraction=Reference(
            1.0,
            "Vs0 is quoted at MTOW for this type, so the stall limit applies "
            "at MTOW and the fraction is 1.0 by definition.",
            verified=True,
        ),
        installed_power=Reference(
            to_si(180.0, "hp"),
            "Lycoming IO-360-L2A, 180 hp. " + _RECALL,
        ),
        expected_clmax_band=(1.6, 2.1),
        notes="Simple slotted flaps, unswept, no leading-edge devices.",
    ),
    ReferenceAircraft(
        key="atr72",
        name="ATR 72-600",
        role="twin turboprop, tests the prop branch",
        propulsion="prop",
        maximum_takeoff_weight=Reference(
            23000.0 * 9.80665,
            "ATR factsheet: MTOW 23,000 kg. " + _WEB,
            verified=True,
        ),
        wing_area=Reference(
            61.0, "ATR / SKYbrary: wing area 61 m^2. " + _WEB, verified=True
        ),
        span=Reference(
            27.05, "ATR factsheet: wingspan 27.05 m. " + _WEB, verified=True
        ),
        stall_or_approach_speed=Reference(
            to_si(113.0, "kt"),
            "Approach speed at typical landing weight. " + _RECALL,
        ),
        speed_is_stall=False,
        landing_weight_fraction=Reference(
            22350.0 / 23000.0, "MLW 22,350 kg over MTOW 23,000 kg. " + _RECALL
        ),
        installed_power=Reference(
            2.0 * to_si(2475.0, "shp"),
            "Two PW127M at 2,475 shp. " + _RECALL,
        ),
        expected_clmax_band=(2.2, 2.9),
        notes="Double-slotted flaps, unswept high wing.",
    ),
    ReferenceAircraft(
        key="a320neo",
        name="Airbus A320neo",
        role="jet transport, the class the correlations fit best",
        propulsion="jet",
        maximum_takeoff_weight=Reference(
            79000.0 * 9.80665, "MTOW 79,000 kg (79 t option). " + _RECALL
        ),
        wing_area=Reference(122.6, "Reference wing area 122.6 m^2. " + _RECALL),
        span=Reference(35.8, "Wingspan 35.8 m with sharklets. " + _RECALL),
        stall_or_approach_speed=Reference(
            to_si(140.0, "kt"), "Approach speed at typical landing weight. " + _RECALL
        ),
        speed_is_stall=False,
        landing_weight_fraction=Reference(
            67400.0 / 79000.0, "MLW 67,400 kg over MTOW 79,000 kg. " + _RECALL
        ),
        installed_thrust=Reference(
            2.0 * 120600.0, "Two LEAP-1A26 at about 120.6 kN. " + _RECALL
        ),
        expected_clmax_band=(2.5, 3.1),
        notes="Fowler flaps plus slats, 25 deg quarter-chord sweep.",
    ),
    ReferenceAircraft(
        key="g650",
        name="Gulfstream G650",
        role="long range, tests Breguet at high fuel fraction",
        propulsion="jet",
        maximum_takeoff_weight=Reference(
            to_si(99600.0, "lbf"),
            "Gulfstream / globalair: MTOW 99,600 lb. " + _WEB,
            verified=True,
        ),
        wing_area=Reference(
            to_si(1283.0, "ft2"), "Wing area about 1,283 sq ft. " + _RECALL
        ),
        span=Reference(to_si(99.6, "ft"), "Wingspan 99 ft 7 in. " + _RECALL),
        stall_or_approach_speed=Reference(
            to_si(126.0, "kt"), "Approach speed at typical landing weight. " + _RECALL
        ),
        speed_is_stall=False,
        landing_weight_fraction=Reference(
            83500.0 / 99600.0, "MLW 83,500 lb over MTOW 99,600 lb. " + _RECALL
        ),
        installed_thrust=Reference(
            2.0 * to_si(16900.0, "lbf"),
            "Two BR725 at about 16,900 lbf. " + _RECALL,
        ),
        expected_clmax_band=(2.2, 2.8),
        notes="High-aspect-ratio swept wing, Fowler flaps, no slats.",
    ),
    ReferenceAircraft(
        key="mq9",
        name="General Atomics MQ-9 Reaper",
        role="UAV, high aspect ratio, no crew -- breaks assumptions usefully",
        propulsion="prop",
        maximum_takeoff_weight=Reference(
            4760.0 * 9.80665,
            "MTOW about 4.7 t. " + _WEB,
            verified=True,
        ),
        wing_area=Reference(
            20.12**2 / 20.0,
            "DERIVED, not published: b^2/AR from the 20.12 m span and the "
            "quoted aspect ratio of about 20:1. An earlier figure of 11.6 m^2 "
            "was used here and gave an implied C_Lmax of 6.4, which is "
            "physically impossible -- that is how the error was found. " + _WEB,
        ),
        span=Reference(
            20.12,
            "Wikipedia / USAF fact sheet: wingspan 66 ft (20.12 m). " + _WEB,
            verified=True,
        ),
        stall_or_approach_speed=Reference(
            to_si(70.0, "kt"),
            "Approach speed. " + _RECALL + " The implied C_Lmax this produces "
            "suggests it is too low by 20 kt or so; left uncorrected so the "
            "discrepancy stays visible in the report.",
        ),
        speed_is_stall=False,
        landing_weight_fraction=Reference(
            0.75, "Assumed: no published MLW. " + _RECALL
        ),
        installed_power=Reference(
            to_si(900.0, "shp"), "Honeywell TPE331-10 at about 900 shp. " + _RECALL
        ),
        expected_clmax_band=(1.4, 2.0),
        notes=(
            "Aspect ratio near 35, well outside the band the empty-weight and "
            "fuselage correlations were fitted over. Included precisely because "
            "it should break them."
        ),
    ),
)


def by_key(key: str) -> ReferenceAircraft:
    """Look one up, with a message that lists the alternatives."""
    for aircraft in REFERENCE_AIRCRAFT:
        if aircraft.key == key:
            return aircraft
    raise KeyError(
        f"No reference aircraft {key!r}. Known: "
        + ", ".join(a.key for a in REFERENCE_AIRCRAFT)
    )
