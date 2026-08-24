"""First-cut geometry: wing planform, sweep, fuselage, tails and gear placement.

Takes the design point from `core.constraints` and the converged W0 from
`core.weights` and turns them into dimensions a three-view can be drawn from.

Units
-----
SI (CLAUDE.md rule 3). Angles are in RADIANS; use `math.radians` at the
boundary. Weights are FORCES in newtons.

Sweep from the Korn equation, not a lookup
------------------------------------------
The build spec asks for quarter-chord sweep to come from the Korn equation
rather than a table, so the t/c against sweep trade is visible instead of
hidden. `sweep_for_drag_divergence` inverts it numerically -- the equation is
transcendental in sweep, so there is no closed form.

Empirical content
-----------------
Two tables and a set of angles are needed here and are NOT invented:

  * fuselage length constants `a` and `C` (Raymer Table 6.3) -- stubbed in
    `core.database`. These are doubly unit-carrying: `a` depends both on the
    unit W0 is expressed in AND on the unit the resulting length comes out in.
  * tail volume coefficients c_HT and c_VT (Raymer Table 6.4) -- stubbed.
  * tipback and overturn angle limits -- required arguments, no defaults.

The Korn technology factor IS implemented, because it is a published pair of
values rather than a table: 0.87 for a NACA 6-series section, 0.95 for a
supercritical one. Confirmed against two independent sources; see
`tests/TODO_SOURCES.md` item 15.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from core.exceptions import WZeroError

__all__ = [
    "GeometryError",
    "WingPlanform",
    "wing_planform",
    "sweep_at_chord_fraction",
    "KORN_NACA_6_SERIES",
    "KORN_SUPERCRITICAL",
    "drag_divergence_mach",
    "sweep_for_drag_divergence",
    "FuselageGeometry",
    "fuselage_geometry",
    "TailSurface",
    "horizontal_tail",
    "vertical_tail",
    "LandingGearBounds",
    "landing_gear_bounds",
    "overturn_angle",
]


class GeometryError(WZeroError):
    """Geometry inputs are inconsistent or physically impossible."""


KORN_NACA_6_SERIES = 0.87
"""Korn airfoil technology factor for a NACA 6-series section.

Confirmed against two independent secondary sources; flagged in
`tests/TODO_SOURCES.md` item 15 for confirmation against a primary reference.
"""

KORN_SUPERCRITICAL = 0.95
"""Korn airfoil technology factor for a supercritical section.

The 0.08 difference is worth about 5 degrees of sweep at transport conditions,
which is the whole reason the spec asks for the Korn equation instead of a
lookup: the airfoil choice and the sweep are one trade, not two decisions.
"""


# --- wing planform -----------------------------------------------------------


@dataclass(frozen=True)
class WingPlanform:
    """A straight-tapered wing planform.

    All lengths in metres, angles in radians, areas in square metres.

    Attributes
    ----------
    area, aspect_ratio, taper_ratio:
        The three inputs. taper_ratio is c_tip/c_root.
    span, root_chord, tip_chord:
        Derived planform dimensions.
    mean_aerodynamic_chord:
        MAC, the chord length the aerodynamic coefficients are referenced to.
    y_mac:
        Spanwise station of the MAC, measured from the centreline.
    sweep_quarter_chord, sweep_leading_edge, sweep_trailing_edge:
        The same sweep expressed at three chord fractions. Which one is meant
        matters: the Oswald correlation in `core.aero` wants leading edge, the
        Korn equation wants quarter chord, and mixing them is a several-degree
        error.
    x_leading_edge_mac:
        Streamwise position of the MAC leading edge, measured aft of the wing
        root leading edge. This is the datum the tail arms and the centre of
        gravity are referenced to.

    """

    area: float
    aspect_ratio: float
    taper_ratio: float
    span: float
    root_chord: float
    tip_chord: float
    mean_aerodynamic_chord: float
    y_mac: float
    sweep_quarter_chord: float
    sweep_leading_edge: float
    sweep_trailing_edge: float
    x_leading_edge_mac: float

    @property
    def semi_span(self) -> float:
        """Half the span, m."""
        return 0.5 * self.span

    @property
    def mac(self) -> float:
        """Short alias for `mean_aerodynamic_chord`, m."""
        return self.mean_aerodynamic_chord


def sweep_at_chord_fraction(
    sweep_quarter_chord: float,
    aspect_ratio: float,
    taper_ratio: float,
    chord_fraction: float,
) -> float:
    """Convert quarter-chord sweep to sweep at another chord fraction, rad.

        tan(L_n) = tan(L_m) - (4/AR) * (n - m) * (1 - lambda)/(1 + lambda)

    A standard planform identity, not an empirical fit -- it follows from the
    geometry of a straight-tapered wing.

    Parameters
    ----------
    sweep_quarter_chord:
        Lambda at 25% chord, radians.
    aspect_ratio, taper_ratio:
        AR and lambda = c_tip/c_root.
    chord_fraction:
        Where to report the sweep: 0.0 for the leading edge, 1.0 for the
        trailing edge.

    """
    if aspect_ratio <= 0.0:
        raise GeometryError(f"Aspect ratio is {aspect_ratio}, which must be positive.")
    if not 0.0 < taper_ratio <= 1.0:
        raise GeometryError(
            f"Taper ratio is {taper_ratio}, which must be in (0, 1]. It is "
            "c_tip/c_root; a value above 1 means an inverse-taper wing, which "
            "this planform model does not cover."
        )
    shape = (1.0 - taper_ratio) / (1.0 + taper_ratio)
    return math.atan(
        math.tan(sweep_quarter_chord)
        - (4.0 / aspect_ratio) * (chord_fraction - 0.25) * shape
    )


def wing_planform(
    *,
    area: float,
    aspect_ratio: float,
    taper_ratio: float,
    sweep_quarter_chord: float = 0.0,
) -> WingPlanform:
    """Derive a straight-tapered wing planform.

        b       = sqrt(AR * S)
        c_root  = 2S / (b * (1 + lambda))
        c_tip   = lambda * c_root
        MAC     = (2/3) * c_root * (1 + lambda + lambda^2)/(1 + lambda)
        Y_MAC   = (b/6) * (1 + 2*lambda)/(1 + lambda)

    All exact for a straight-tapered wing -- geometry, not correlation.

    Parameters
    ----------
    area:
        Reference wing area S, m^2. Usually W0 divided by the design wing
        loading.
    aspect_ratio:
        AR = b^2/S.
    taper_ratio:
        lambda = c_tip/c_root, in (0, 1].
    sweep_quarter_chord:
        Lambda at 25% chord, RADIANS. From `sweep_for_drag_divergence` for a
        transonic design, or zero for a low-speed one.

    Returns
    -------
    WingPlanform

    """
    if area <= 0.0:
        raise GeometryError(
            f"Wing area is {area} m^2, which must be positive. It comes from "
            "W0 divided by the design wing loading."
        )
    if aspect_ratio <= 0.0:
        raise GeometryError(f"Aspect ratio is {aspect_ratio}, which must be positive.")
    if not 0.0 < taper_ratio <= 1.0:
        raise GeometryError(f"Taper ratio is {taper_ratio}, which must be in (0, 1].")
    if not -math.pi / 2 < sweep_quarter_chord < math.pi / 2:
        raise GeometryError(
            f"Quarter-chord sweep is {math.degrees(sweep_quarter_chord):.1f} "
            "degrees, which must be in (-90, 90). Angles are in RADIANS here."
        )

    span = math.sqrt(aspect_ratio * area)
    root_chord = 2.0 * area / (span * (1.0 + taper_ratio))
    tip_chord = taper_ratio * root_chord

    mac = (
        (2.0 / 3.0)
        * root_chord
        * (1.0 + taper_ratio + taper_ratio**2)
        / (1.0 + taper_ratio)
    )
    y_mac = (span / 6.0) * (1.0 + 2.0 * taper_ratio) / (1.0 + taper_ratio)

    sweep_le = sweep_at_chord_fraction(
        sweep_quarter_chord, aspect_ratio, taper_ratio, 0.0
    )
    sweep_te = sweep_at_chord_fraction(
        sweep_quarter_chord, aspect_ratio, taper_ratio, 1.0
    )

    return WingPlanform(
        area=area,
        aspect_ratio=aspect_ratio,
        taper_ratio=taper_ratio,
        span=span,
        root_chord=root_chord,
        tip_chord=tip_chord,
        mean_aerodynamic_chord=mac,
        y_mac=y_mac,
        sweep_quarter_chord=sweep_quarter_chord,
        sweep_leading_edge=sweep_le,
        sweep_trailing_edge=sweep_te,
        x_leading_edge_mac=y_mac * math.tan(sweep_le),
    )


# --- transonic sweep, via Korn -----------------------------------------------


def drag_divergence_mach(
    *,
    sweep_quarter_chord: float,
    thickness_ratio: float,
    lift_coefficient: float,
    technology_factor: float = KORN_NACA_6_SERIES,
) -> float:
    """Drag-divergence Mach number from the Korn equation.

        M_dd = kappa_A/cos(L) - (t/c)/cos^2(L) - C_L/(10*cos^3(L))

    Parameters
    ----------
    sweep_quarter_chord:
        Lambda at 25% chord, RADIANS.
    thickness_ratio:
        t/c, dimensionless.
    lift_coefficient:
        Cruise C_L, dimensionless.
    technology_factor:
        kappa_A. `KORN_NACA_6_SERIES` (0.87) or `KORN_SUPERCRITICAL` (0.95).

    Returns
    -------
    float
        M_dd, dimensionless.

    """
    if not 0.0 <= sweep_quarter_chord < math.pi / 2:
        raise GeometryError(
            f"Quarter-chord sweep is {math.degrees(sweep_quarter_chord):.1f} "
            "degrees, which must be in [0, 90). Angles are in RADIANS here."
        )
    if not 0.0 < thickness_ratio < 1.0:
        raise GeometryError(
            f"Thickness ratio t/c is {thickness_ratio}, which must be in (0, 1). "
            "Transport wings are around 0.10 to 0.14."
        )
    if lift_coefficient < 0.0:
        raise GeometryError(
            f"Cruise lift coefficient is {lift_coefficient}, which must not be "
            "negative."
        )
    if technology_factor <= 0.0:
        raise GeometryError(
            f"Korn technology factor is {technology_factor}, which must be "
            "positive. Use KORN_NACA_6_SERIES (0.87) or KORN_SUPERCRITICAL "
            "(0.95)."
        )

    cosine = math.cos(sweep_quarter_chord)
    return (
        technology_factor / cosine
        - thickness_ratio / cosine**2
        - lift_coefficient / (10.0 * cosine**3)
    )


def sweep_for_drag_divergence(
    *,
    target_mach: float,
    thickness_ratio: float,
    lift_coefficient: float,
    technology_factor: float = KORN_NACA_6_SERIES,
    tolerance: float = 1.0e-10,
    max_sweep: float = math.radians(70.0),
) -> float:
    """Least quarter-chord sweep achieving a target drag-divergence Mach, rad.

    Inverts `drag_divergence_mach` numerically. The Korn equation is
    transcendental in sweep, so there is no closed form -- and linearising one
    is exactly the sort of hidden approximation the build spec asks to avoid.

    M_dd is NOT monotonic in sweep
    ------------------------------
    It rises, peaks, and then falls away steeply. The kappa/cos term grows as
    sweep increases, but the (t/c)/cos^2 and C_L/(10 cos^3) penalties grow
    faster, and past the peak they win. For t/c = 0.11 and C_L = 0.5 with a
    6-series section, M_dd peaks around 0.90 at about 58 degrees and is back
    down to 0.35 by 70 degrees.

    So a plain bisection over [0, max_sweep] is WRONG: it tests the far end,
    finds it short of the target, and reports an achievable design as
    impossible. This routine locates the peak first by ternary search (the
    function is unimodal over [0, 90)), then bisects over the rising side only.
    That also returns the LEAST sweep achieving the target, which is the one
    worth having -- the far-side root would meet the same M_dd with far more
    sweep and far more structural weight.

    Parameters
    ----------
    target_mach:
        The M_dd wanted. For a cruise Mach M, designers usually target M_dd a
        little above it; that margin is the caller's choice, not baked in here.
    thickness_ratio, lift_coefficient, technology_factor:
        As for `drag_divergence_mach`.
    tolerance:
        Convergence tolerance on sweep, radians.
    max_sweep:
        Upper bound on the search. Past about 70 degrees the equation stops
        meaning much, and a design needing that much sweep needs a different
        wing.

    Returns
    -------
    float
        Quarter-chord sweep in radians, in [0, max_sweep].

    Raises
    ------
    GeometryError
        If the target is beyond the peak of the curve. The message reports the
        best achievable M_dd AND the sweep it occurs at, so the user can see how
        far short they are and trade t/c or airfoil technology instead.

    """
    if target_mach <= 0.0:
        raise GeometryError(
            f"Target drag-divergence Mach is {target_mach}, which must be positive."
        )
    if max_sweep <= 0.0:
        raise GeometryError(
            f"max_sweep is {math.degrees(max_sweep):.1f} degrees, which must be "
            "positive. Angles are in RADIANS here."
        )

    def mdd(sweep: float) -> float:
        return drag_divergence_mach(
            sweep_quarter_chord=sweep,
            thickness_ratio=thickness_ratio,
            lift_coefficient=lift_coefficient,
            technology_factor=technology_factor,
        )

    if mdd(0.0) >= target_mach:
        return 0.0

    # Locate the peak by ternary search. M_dd is unimodal on [0, 90): the
    # kappa/cos term is concave-up and finite, the cos^-2 and cos^-3 penalties
    # diverge, so there is exactly one interior maximum.
    low, high = 0.0, max_sweep
    while high - low > tolerance:
        third = (high - low) / 3.0
        left, right = low + third, high - third
        if mdd(left) < mdd(right):
            low = left
        else:
            high = right
    peak_sweep = 0.5 * (low + high)
    peak_mach = mdd(peak_sweep)

    if peak_mach < target_mach:
        raise GeometryError(
            f"M_dd = {target_mach:.3f} is unreachable at t/c = "
            f"{thickness_ratio:.3f} and C_L = {lift_coefficient:.2f} with "
            f"technology factor {technology_factor}. The best any sweep "
            f"achieves is {peak_mach:.3f}, at "
            f"{math.degrees(peak_sweep):.1f} degrees -- past that, the "
            "thickness and lift penalties outgrow the sweep benefit and M_dd "
            "falls again.\n"
            "Thin the wing, reduce cruise C_L (a bigger wing or a higher "
            "cruise altitude), or move to a supercritical section "
            f"(technology factor {KORN_SUPERCRITICAL})."
        )

    # Bisect the rising side only, so the least sweep is returned.
    low, high = 0.0, peak_sweep
    while high - low > tolerance:
        middle = 0.5 * (low + high)
        if mdd(middle) < target_mach:
            low = middle
        else:
            high = middle
    return 0.5 * (low + high)


# --- fuselage ----------------------------------------------------------------


@dataclass(frozen=True)
class FuselageGeometry:
    """Fuselage dimensions, m."""

    length: float
    diameter: float
    fineness_ratio: float

    @property
    def wetted_area_estimate(self) -> float:
        """Rough wetted area, m^2, treating the fuselage as a cylinder.

        Deliberately crude and named so. It is here to feed a sanity check on
        S_wet/S_ref, not to replace a proper wetted-area buildup.
        """
        return math.pi * self.diameter * self.length


def fuselage_geometry(
    *,
    length: float,
    fineness_ratio: float,
) -> FuselageGeometry:
    """Fuselage geometry from a length and a fineness ratio.

    Parameters
    ----------
    length:
        Overall fuselage length, m. From the class correlation
        ``L = a * W0^C`` -- see `core.database`, where the Table 6.3 constants
        are stubbed. Passed in rather than computed here so that an unsourced
        correlation cannot slip in through the back door.
    fineness_ratio:
        L/D. Around 8 to 10 for a jet transport, lower for a light aircraft.

    """
    if length <= 0.0:
        raise GeometryError(f"Fuselage length is {length} m, which must be positive.")
    if fineness_ratio <= 0.0:
        raise GeometryError(
            f"Fineness ratio is {fineness_ratio}, which must be positive. It is "
            "length over diameter, typically 8 to 10 for a jet transport."
        )
    return FuselageGeometry(
        length=length,
        diameter=length / fineness_ratio,
        fineness_ratio=fineness_ratio,
    )


# --- tail surfaces -----------------------------------------------------------


@dataclass(frozen=True)
class TailSurface:
    """A sized tail surface.

    Attributes
    ----------
    area:
        Surface area, m^2.
    arm:
        Moment arm from the wing MAC quarter chord to the tail MAC quarter
        chord, m.
    volume_coefficient:
        The coefficient used, dimensionless.
    span, root_chord, tip_chord, mean_aerodynamic_chord:
        Planform dimensions, from the supplied aspect and taper ratios.

    """

    area: float
    arm: float
    volume_coefficient: float
    span: float
    root_chord: float
    tip_chord: float
    mean_aerodynamic_chord: float


def _tail_planform(
    area: float, aspect_ratio: float, taper_ratio: float
) -> tuple[float, float, float, float]:
    """Span, root chord, tip chord and MAC for a tail surface."""
    planform = wing_planform(
        area=area, aspect_ratio=aspect_ratio, taper_ratio=taper_ratio
    )
    return (
        planform.span,
        planform.root_chord,
        planform.tip_chord,
        planform.mean_aerodynamic_chord,
    )


def horizontal_tail(
    *,
    wing: WingPlanform,
    volume_coefficient: float,
    arm: float,
    aspect_ratio: float = 4.0,
    taper_ratio: float = 0.4,
) -> TailSurface:
    """Size the horizontal tail from its volume coefficient.

        S_HT = c_HT * MAC * S / L_HT

    Note the wing MAC in the numerator: the horizontal tail balances a PITCHING
    moment, whose lever arm scales with chord. The vertical tail uses span
    instead, because yaw scales with span. Swapping them is a silent and
    substantial error, and is why the two are separate functions rather than one
    with a flag.

    Parameters
    ----------
    wing:
        The sized wing planform.
    volume_coefficient:
        c_HT, dimensionless. From Raymer Table 6.4 -- stubbed in
        `core.database`, so it is a required argument here.
    arm:
        L_HT, m: wing MAC quarter chord to tail MAC quarter chord. Commonly
        estimated as a fraction of fuselage length, but that fraction is itself
        a rule of thumb, so it is supplied rather than assumed.
    aspect_ratio, taper_ratio:
        Tail planform shape. The defaults are conventional starting points, not
        sourced values, and only affect the drawn shape rather than the area.

    """
    if volume_coefficient <= 0.0:
        raise GeometryError(
            f"Horizontal tail volume coefficient is {volume_coefficient}, which "
            "must be positive. It comes from Raymer Table 6.4 -- see "
            "core.database, where the table is stubbed."
        )
    if arm <= 0.0:
        raise GeometryError(f"Horizontal tail arm is {arm} m, which must be positive.")

    area = volume_coefficient * wing.mean_aerodynamic_chord * wing.area / arm
    span, root, tip, mac = _tail_planform(area, aspect_ratio, taper_ratio)
    return TailSurface(
        area=area,
        arm=arm,
        volume_coefficient=volume_coefficient,
        span=span,
        root_chord=root,
        tip_chord=tip,
        mean_aerodynamic_chord=mac,
    )


def vertical_tail(
    *,
    wing: WingPlanform,
    volume_coefficient: float,
    arm: float,
    aspect_ratio: float = 1.5,
    taper_ratio: float = 0.4,
) -> TailSurface:
    """Size the vertical tail from its volume coefficient.

        S_VT = c_VT * b * S / L_VT

    Wing SPAN in the numerator, not MAC -- see the note in `horizontal_tail`.

    `aspect_ratio` here is the geometric aspect ratio of the fin as drawn
    (height squared over area), typically 1.2 to 1.9 for a transport. It is much
    lower than a horizontal tail because the fuselage acts as an end plate.
    """
    if volume_coefficient <= 0.0:
        raise GeometryError(
            f"Vertical tail volume coefficient is {volume_coefficient}, which "
            "must be positive. It comes from Raymer Table 6.4 -- see "
            "core.database, where the table is stubbed."
        )
    if arm <= 0.0:
        raise GeometryError(f"Vertical tail arm is {arm} m, which must be positive.")

    area = volume_coefficient * wing.span * wing.area / arm
    span, root, tip, mac = _tail_planform(area, aspect_ratio, taper_ratio)
    return TailSurface(
        area=area,
        arm=arm,
        volume_coefficient=volume_coefficient,
        span=span,
        root_chord=root,
        tip_chord=tip,
        mean_aerodynamic_chord=mac,
    )


# --- landing gear ------------------------------------------------------------


@dataclass(frozen=True)
class LandingGearBounds:
    """Placement bounds for a tricycle landing gear.

    All positions are streamwise, measured aft from the same datum as
    `centre_of_gravity`, in metres.

    Attributes
    ----------
    main_gear_aft_of_cg_minimum:
        How far aft of the aft CG the main gear must sit to satisfy the tipback
        criterion, m.
    main_gear_position_minimum:
        The resulting earliest main gear position, m aft of datum.
    tipback_angle_limit:
        The limit used, radians.
    overturn_angle_limit:
        The limit used, radians.

    """

    main_gear_aft_of_cg_minimum: float
    main_gear_position_minimum: float
    tipback_angle_limit: float
    overturn_angle_limit: float


def landing_gear_bounds(
    *,
    centre_of_gravity: float,
    centre_of_gravity_height: float,
    tipback_angle_limit: float,
    overturn_angle_limit: float,
) -> LandingGearBounds:
    """Tipback bound on main gear placement.

    The aircraft tips onto its tail if the aft CG falls behind the main gear
    contact point. The tipback criterion demands a margin: the line from the
    main gear contact patch up to the CG must be at least `tipback_angle_limit`
    behind vertical, so

        x_main - x_cg  >=  h_cg * tan(tipback_limit)

    Parameters
    ----------
    centre_of_gravity:
        Aftmost CG position, m aft of datum. Use the AFT limit of the CG range:
        that is the case that tips.
    centre_of_gravity_height:
        CG height above the ground line, m.
    tipback_angle_limit, overturn_angle_limit:
        Required, with no defaults. Both are empirical design guidelines
        (commonly quoted as about 15 and 63 degrees respectively) and are not
        sourced here -- see `tests/TODO_SOURCES.md` item 17. RADIANS.

    Returns
    -------
    LandingGearBounds

    """
    if centre_of_gravity_height <= 0.0:
        raise GeometryError(
            f"CG height is {centre_of_gravity_height} m, which must be positive."
        )
    if not 0.0 < tipback_angle_limit < math.pi / 2:
        raise GeometryError(
            f"Tipback angle limit is {math.degrees(tipback_angle_limit):.1f} "
            "degrees, which must be in (0, 90). Angles are in RADIANS here."
        )
    if not 0.0 < overturn_angle_limit < math.pi / 2:
        raise GeometryError(
            f"Overturn angle limit is {math.degrees(overturn_angle_limit):.1f} "
            "degrees, which must be in (0, 90). Angles are in RADIANS here."
        )

    margin = centre_of_gravity_height * math.tan(tipback_angle_limit)
    return LandingGearBounds(
        main_gear_aft_of_cg_minimum=margin,
        main_gear_position_minimum=centre_of_gravity + margin,
        tipback_angle_limit=tipback_angle_limit,
        overturn_angle_limit=overturn_angle_limit,
    )


def overturn_angle(
    *,
    centre_of_gravity: float,
    centre_of_gravity_height: float,
    nose_gear_position: float,
    main_gear_position: float,
    track: float,
) -> float:
    """Overturn angle for a tricycle gear, radians. Smaller is more stable.

    The aircraft tips sideways about the line joining the nose wheel to one
    main wheel. With `d` the horizontal distance from the CG to that line:

        d = (x_cg - x_nose) * (track/2) / sqrt(wheelbase^2 + (track/2)^2)
        psi = atan(h_cg / d)

    A wider track or a longer wheelbase increases `d` and so REDUCES psi, which
    is the direction that matters: the criterion is that psi must not exceed the
    limit, so a narrow track is what fails it.

    CONVENTION WARNING. The overturn angle is drawn differently in different
    references, and `atan(d/h)` is equally defensible as a definition -- it just
    runs the other way, so the criterion would become a lower bound instead. The
    form above is used here because it makes a narrow track fail, which is the
    physically meaningful direction. Verify against the figure in your reference
    before trusting the number; see `tests/TODO_SOURCES.md` item 17.

    Parameters
    ----------
    centre_of_gravity, centre_of_gravity_height:
        CG position aft of datum and height above the ground line, m.
    nose_gear_position, main_gear_position:
        Contact points, m aft of datum.
    track:
        Lateral distance between the main wheels, m.

    """
    if main_gear_position <= nose_gear_position:
        raise GeometryError(
            f"Main gear at {main_gear_position:.2f} m is not aft of the nose "
            f"gear at {nose_gear_position:.2f} m."
        )
    if not nose_gear_position < centre_of_gravity < main_gear_position:
        raise GeometryError(
            f"The CG at {centre_of_gravity:.2f} m is not between the nose gear "
            f"({nose_gear_position:.2f} m) and the main gear "
            f"({main_gear_position:.2f} m). A tricycle aircraft outside that "
            "range sits on its tail or its nose."
        )
    if track <= 0.0:
        raise GeometryError(f"Track is {track} m, which must be positive.")
    if centre_of_gravity_height <= 0.0:
        raise GeometryError(
            f"CG height is {centre_of_gravity_height} m, which must be positive."
        )

    wheelbase = main_gear_position - nose_gear_position
    half_track = 0.5 * track
    distance_to_tipping_line = (
        (centre_of_gravity - nose_gear_position)
        * half_track
        / math.hypot(wheelbase, half_track)
    )
    return math.atan(centre_of_gravity_height / distance_to_tipping_line)
