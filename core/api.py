"""One-call facade over the sizing pipeline, for the web layer.

Takes a plain dict, returns a plain dict. No JSON, no file access, no UI
imports -- CLAUDE.md rule 1 still holds. The Pyodide layer does the
serialisation; this module only assembles `core/` calls and flattens the
results.

Why the errors become data here
-------------------------------
Everywhere else in `core/`, a bad input raises (rule 5). At this boundary that
would take the whole UI down, so `size()` catches `WZeroError` and returns

    {"ok": False, "error": {"kind": ..., "message": ..., "where": ...}}

The distinction is deliberate: raising is right *inside* the engine, where a
caller has made a mistake it can fix; returning a record is right at the edge,
where the "caller" is a person typing into a form. Nothing is swallowed -- the
message is the same one the exception carried, and `kind` is the exception
class name so the UI can style an infeasible design differently from a
mis-specified one.

The pipeline
------------
    1. converge W0            core.weights
    2. build the drag polar   core.aero
    3. constraint diagram     core.constraints
    4. pick the design point  -> W/S, T/W
    5. S = W0/(W/S), geometry core.geometry
    6. three-view             core.threeview

W0 does not depend on W/S in this model -- the empty-weight fraction is a
function of W0 alone -- so this is one pass, not a nested loop. Dragging the
design point re-runs steps 4 to 6 only, which is what makes it feel live.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from core import database
from core.aero import DragPolar
from core.atmosphere import atmosphere
from core.constants import P_TROPOPAUSE_PUBLISHED, RHO0
from core.constraints import (
    ApproachSpeed,
    ClimbGradient,
    Constraint,
    FlightCondition,
    LandingFieldLength,
    LevelFlight,
    RateOfClimb,
    ServiceCeiling,
    StallSpeed,
    SustainedTurn,
    TakeoffDistance,
    ThrustLapse,
    WingLoadingLimit,
    feasible_region,
    select_design_point,
)
from core.exceptions import WZeroError
from core.geometry import (
    fuselage_geometry,
    horizontal_tail,
    landing_gear_bounds,
    overturn_angle,
    sweep_for_drag_divergence,
    vertical_tail,
    wing_planform,
)
from core.mission import (
    Climb,
    Cruise,
    Dash,
    Descent,
    Land,
    Loiter,
    Mission,
    PayloadDrop,
    Propulsion,
    Reserve,
    SizingContext,
    Takeoff,
    Warmup,
)
from core.threeview import AircraftGeometry, three_view_svg
from core.units import convert
from core.validity import Severity, ValidityWarning
from core.weights import EmptyWeightCorrelation, converge_takeoff_weight

__all__ = [
    "SPEC_VERSION",
    "STORAGE_UNITS",
    "default_spec",
    "size",
    "to_display",
    "unit_table",
    "missing_tables",
    "self_check",
]

SPEC_VERSION = 1
"""Bumped whenever the spec dict shape changes incompatibly.

`size()` refuses a spec from a newer version rather than guessing at it, so an
exported design opened in an older build fails loudly instead of silently
dropping the fields it does not recognise.
"""

_SEGMENTS = {
    "warmup": Warmup,
    "takeoff": Takeoff,
    "climb": Climb,
    "descent": Descent,
    "land": Land,
}

_WING_LOADING_SAMPLES = 601
"""Points across the wing-loading axis. Enough for a smooth curve at any
sensible screen width, cheap enough to re-run on every drag.
"""


def default_spec() -> dict[str, Any]:
    """A complete, runnable starting design.

    IMPORTANT: the empty-weight coefficients below are PLACEHOLDERS, not values
    from Raymer Table 3.1, and are marked `"sourced": false`. `size()` attaches
    a SEVERE warning whenever that flag is false, so the interface says so
    rather than presenting an unsourced W0 as a result.

    They exist only so the application does something on first load instead of
    showing an empty screen. See `tests/TODO_SOURCES.md` item 4.
    """
    return {
        "version": SPEC_VERSION,
        "name": "Light jet demonstrator",
        "units": "SI",
        "propulsion": "jet",
        "crew_and_payload_n": 60000.0,
        "tsfc_1_per_s": 1.5e-4,
        "bsfc_1_per_m": 1.6e-6,
        "propeller_efficiency": 0.82,
        "empty_weight": {
            "a": 1.0,
            "c": -0.1,
            "reference_unit": "lbf",
            "label": "placeholder correlation",
            "sourced": False,
        },
        "aero": {
            "aspect_ratio": 8.5,
            "cd0": 0.021,
            "oswald": 0.80,
            "cd0_takeoff_config": 0.045,
        },
        "mission": [
            {"kind": "warmup", "fraction": 0.98},
            {"kind": "takeoff", "fraction": 0.99},
            {"kind": "climb", "fraction": 0.98},
            {
                "kind": "cruise",
                "range_m": 2.0e6,
                "mach": 0.78,
                "altitude_m": 11000.0,
                "lift_to_drag": 16.0,
            },
            {"kind": "reserve", "endurance_s": 2700.0, "lift_to_drag": 18.0},
            {"kind": "descent", "fraction": 0.99},
            {"kind": "land", "fraction": 0.995},
        ],
        "constraints": [
            {
                "kind": "level_flight",
                "name": "cruise M0.78",
                "altitude_m": 11000.0,
                "mach": 0.78,
                "weight_fraction": 0.95,
            },
            {
                "kind": "rate_of_climb",
                "name": "climb 2500 ft/min",
                "altitude_m": 0.0,
                "speed_mps": 90.0,
                "rate_of_climb_mps": 12.7,
            },
            {
                "kind": "climb_gradient",
                "name": "OEI second segment",
                "altitude_m": 0.0,
                "speed_mps": 80.0,
                "gradient": 0.024,
                "engine_count": 2,
                "takeoff_config": True,
            },
            {
                "kind": "takeoff",
                "name": "takeoff (TOP assumed)",
                "altitude_m": 0.0,
                "takeoff_parameter_pa": 8618.0,
                "cl_takeoff": 2.0,
                "sourced": False,
            },
        ],
        "limits": [
            {
                "kind": "approach_speed",
                "name": "approach 120 kt",
                "approach_speed_mps": 61.73,
                "cl_max": 2.4,
                "weight_fraction": 0.85,
                "stall_margin": 1.3,
            }
        ],
        "geometry": {
            "taper_ratio": 0.24,
            "thickness_ratio": 0.11,
            "cruise_lift_coefficient": 0.5,
            "target_drag_divergence_mach": 0.82,
            "supercritical": True,
            "fuselage_length_m": 16.0,
            "fineness_ratio": 8.5,
            "tail_arm_fraction": 0.45,
            "horizontal_tail_volume": 1.0,
            "vertical_tail_volume": 0.09,
            "dihedral_deg": 5.0,
            "wing_position_fraction": 0.40,
        },
        "design_point": {"strategy": "max_wing_loading", "wing_loading_pa": None},
    }


STORAGE_UNITS = {
    "force": "N",
    "length": "m",
    "area": "m2",
    "speed": "m/s",
    "pressure": "Pa",
    "range": "m",
}
"""The unit each quantity is actually carried in inside `core/`.

Deliberately separate from the SI *display* units below. They mostly coincide,
but not always: a range is stored in metres and shown in kilometres even in SI.
Conflating the two made `to_display` an identity conversion for range, so a
2000 km cruise rendered as "2,000,000 km".
"""


def unit_table() -> dict[str, dict[str, str]]:
    """Display units per quantity, for each unit system the UI offers.

    The UI reads this rather than hardcoding unit names, so `core.units` stays
    the single place that knows how to convert. These are DISPLAY units; see
    `STORAGE_UNITS` for what the values are carried in.
    """
    return {
        "SI": {
            "force": "N",
            "length": "m",
            "area": "m2",
            "speed": "m/s",
            "pressure": "Pa",
            "range": "km",
        },
        "Imperial": {
            "force": "lbf",
            "length": "ft",
            "area": "ft2",
            "speed": "kt",
            "pressure": "lbf/ft2",
            "range": "nmi",
        },
    }


def missing_tables() -> dict[str, list[str]]:
    """Which coefficient tables are still unentered. Straight from `core.database`."""
    return database.missing_coefficients()


def self_check() -> dict[str, Any]:
    """Verify a freshly loaded `core/` against two published ISA values.

    The web layer fetches `core/` at runtime and mounts it into a WebAssembly
    filesystem. Plenty can go wrong in that chain -- a truncated download, a
    stale cache, a numpy that did not initialise -- and every failure mode ends
    the same way: a W0 that looks like a number and is not.

    So the boot sequence runs this before showing the interface. The two
    reference values are the ones `tests/test_atmosphere.py` validates against
    published tables, and they live HERE rather than in JavaScript because a
    physical constant in the UI layer is exactly what CLAUDE.md rule 1 forbids.

    Returns
    -------
    dict
        ``{"ok": bool, "checks": [...], "detail": str}``. Never raises: a
        failed self-check has to be reportable, not fatal.

    """
    checks: list[dict[str, Any]] = []
    try:
        sea_level = atmosphere(0.0)
        tropopause = atmosphere(11000.0)

        checks.append(
            {
                "name": "ISA sea-level density",
                "value": sea_level.density,
                "expected": RHO0,
                "tolerance": 5.0e-4,
                "ok": abs(sea_level.density - RHO0) / RHO0 < 5.0e-4,
            }
        )
        checks.append(
            {
                "name": "tropopause pressure",
                "value": tropopause.pressure,
                "expected": P_TROPOPAUSE_PUBLISHED,
                "tolerance": 5.0e-7,
                "ok": (
                    abs(tropopause.pressure - P_TROPOPAUSE_PUBLISHED)
                    / P_TROPOPAUSE_PUBLISHED
                    < 5.0e-7
                ),
            }
        )
    except Exception as error:  # noqa: BLE001 - a failed check must be reportable
        return {
            "ok": False,
            "checks": checks,
            "detail": f"core/ did not import cleanly: {error}",
        }

    failed = [check for check in checks if not check["ok"]]
    if failed:
        detail = "; ".join(
            f"{check['name']} came out {check['value']:.6g}, expected "
            f"{check['expected']:.6g}"
            for check in failed
        )
        return {
            "ok": False,
            "checks": checks,
            "detail": (
                f"{detail}. core/ did not load correctly, so results would not "
                "be trustworthy."
            ),
        }
    return {"ok": True, "checks": checks, "detail": "core/ loaded and verified."}


def size(spec: dict[str, Any]) -> dict[str, Any]:
    """Run the whole pipeline. Never raises for a bad design; returns a record.

    Parameters
    ----------
    spec:
        As produced by `default_spec()`.

    Returns
    -------
    dict
        ``{"ok": True, ...}`` on success, or ``{"ok": False, "error": {...}}``.

    """
    try:
        return _size(spec)
    except WZeroError as error:
        return {
            "ok": False,
            "error": {
                "kind": type(error).__name__,
                "message": str(error),
            },
        }
    except (KeyError, TypeError, ValueError) as error:
        return {
            "ok": False,
            "error": {
                "kind": "SpecError",
                "message": (
                    f"The design specification is malformed: {error}. This is a "
                    "bug in the interface rather than a problem with the design."
                ),
            },
        }


# --- pipeline ----------------------------------------------------------------


def _size(spec: dict[str, Any]) -> dict[str, Any]:
    """The pipeline proper. Raises; `size()` is the catching wrapper."""
    version = spec.get("version", SPEC_VERSION)
    if version > SPEC_VERSION:
        raise WZeroError(
            f"This design was saved by a newer version of W-ZERO (spec "
            f"version {version}, this build understands {SPEC_VERSION}). "
            "Rather than guess at fields it does not recognise, it has "
            "stopped. Update the application, or export again from the "
            "version that wrote it."
        )

    warnings: list[ValidityWarning] = []
    context = _context(spec)
    mission = _mission(spec)
    correlation = _correlation(spec, warnings)

    converged = converge_takeoff_weight(
        fixed_weight=float(spec["crew_and_payload_n"]),
        mission=mission,
        correlation=correlation,
        state=context,
        initial_guess=4.0 * float(spec["crew_and_payload_n"]),
    )
    warnings.extend(converged.warnings)

    polar = _polar(spec)
    warnings.extend(polar.warnings)

    constraints = [_constraint(entry, spec, polar) for entry in spec["constraints"]]
    limits = [_limit(entry) for entry in spec.get("limits", [])]
    _warn_unsourced_constraints(spec, warnings)

    wing_loadings = _wing_loading_axis(limits)
    region = feasible_region(constraints, wing_loadings, limits)

    requested = spec["design_point"].get("wing_loading_pa")
    strategy = spec["design_point"].get("strategy", "max_wing_loading")
    if requested is None:
        point = select_design_point(region, strategy=strategy)
        wing_loading = point.wing_loading
        thrust_loading = point.thrust_loading
        binding = list(point.binding_constraints)
        placement = strategy
    else:
        wing_loading, thrust_loading, binding = _read_off(region, float(requested))
        placement = "manual"

    geometry_block, geometry_warnings = _geometry(
        spec, converged.takeoff_weight, wing_loading
    )
    warnings.extend(geometry_warnings)

    return {
        "ok": True,
        "name": spec.get("name", "Untitled concept"),
        "weights": _weights_block(converged),
        "mission": _mission_block(converged),
        "diagram": _diagram_block(region, constraints, limits),
        "design_point": {
            "wing_loading_pa": wing_loading,
            "thrust_loading": thrust_loading,
            "binding": binding,
            "placement": placement,
            "strategy": strategy,
        },
        "geometry": geometry_block,
        "warnings": [_warning_block(w) for w in warnings],
        "provenance": _provenance_block(
            spec, converged, polar, wing_loading, thrust_loading, geometry_block
        ),
        "missing_tables": missing_tables(),
    }


def _context(spec: dict[str, Any]) -> SizingContext:
    propulsion = Propulsion(spec.get("propulsion", "jet"))
    return SizingContext(
        propulsion=propulsion,
        tsfc=spec.get("tsfc_1_per_s"),
        bsfc=spec.get("bsfc_1_per_m"),
        propeller_efficiency=spec.get("propeller_efficiency"),
    )


def _mission(spec: dict[str, Any]) -> Mission:
    segments = []
    for entry in spec["mission"]:
        kind = entry["kind"]
        if kind in _SEGMENTS:
            segments.append(_SEGMENTS[kind](fraction=float(entry["fraction"])))
        elif kind in ("cruise", "dash"):
            factory = Cruise if kind == "cruise" else Dash
            segments.append(
                factory(
                    range=float(entry["range_m"]),
                    lift_to_drag=float(entry["lift_to_drag"]),
                    **_speed_kwargs(entry),
                )
            )
        elif kind in ("loiter", "reserve"):
            factory = Loiter if kind == "loiter" else Reserve
            segments.append(
                factory(
                    endurance=float(entry["endurance_s"]),
                    lift_to_drag=float(entry["lift_to_drag"]),
                    **_speed_kwargs(entry),
                )
            )
        elif kind == "payload_drop":
            segments.append(PayloadDrop(weight=float(entry["weight_n"])))
        else:
            raise WZeroError(
                f"Unknown mission segment type {kind!r}. Known types: "
                + ", ".join(
                    [*_SEGMENTS, "cruise", "dash", "loiter", "reserve", "payload_drop"]
                )
            )
    return Mission(segments=tuple(segments))


def _speed_kwargs(entry: dict[str, Any]) -> dict[str, Any]:
    """Speed either directly or as Mach at an altitude, never both."""
    if entry.get("mach") is not None:
        return {
            "mach": float(entry["mach"]),
            "altitude": float(entry.get("altitude_m", 0.0)),
        }
    if entry.get("speed_mps") is not None:
        return {"speed": float(entry["speed_mps"])}
    return {}


def _correlation(
    spec: dict[str, Any], warnings: list[ValidityWarning]
) -> EmptyWeightCorrelation:
    block = spec["empty_weight"]
    if not block.get("sourced", False):
        warnings.append(
            ValidityWarning(
                code="empty_weight_unsourced",
                message=(
                    "The empty-weight coefficients are placeholders, not values "
                    "from Raymer Table 3.1. W0 and everything derived from it "
                    "are illustrative only. Enter the real coefficients in "
                    "core/database.py -- see tests/TODO_SOURCES.md item 4."
                ),
                severity=Severity.SEVERE,
                source="Not sourced.",
            )
        )
    return EmptyWeightCorrelation(
        a=float(block["a"]),
        c=float(block["c"]),
        reference_unit=block["reference_unit"],
        label=block.get("label", "user-entered"),
        source=block.get("source", "User-entered, unsourced."),
    )


def _polar(spec: dict[str, Any], takeoff_config: bool = False) -> DragPolar:
    aero = spec["aero"]
    cd0 = float(aero["cd0_takeoff_config"] if takeoff_config else aero["cd0"])
    return DragPolar.from_geometry(
        aspect_ratio=float(aero["aspect_ratio"]),
        cd0=cd0,
        oswald=aero.get("oswald"),
        sweep_leading_edge=math.radians(float(aero.get("sweep_le_deg", 0.0))),
    )


def _condition(entry: dict[str, Any]) -> FlightCondition:
    return FlightCondition(
        altitude=float(entry.get("altitude_m", 0.0)),
        delta_isa=float(entry.get("delta_isa_k", 0.0)),
        speed=entry.get("speed_mps"),
        mach=entry.get("mach"),
        weight_fraction=float(entry.get("weight_fraction", 1.0)),
    )


def _constraint(
    entry: dict[str, Any], spec: dict[str, Any], polar: DragPolar
) -> Constraint:
    kind = entry["kind"]
    name = entry.get("name", kind)
    condition = _condition(entry)
    active = _polar(spec, takeoff_config=True) if entry.get("takeoff_config") else polar
    lapse = ThrustLapse(exponent=float(entry.get("lapse_exponent", 0.7)))

    if kind == "level_flight":
        return LevelFlight(polar=active, condition=condition, lapse=lapse, name=name)
    if kind == "rate_of_climb":
        return RateOfClimb(
            polar=active,
            condition=condition,
            rate_of_climb=float(entry["rate_of_climb_mps"]),
            lapse=lapse,
            name=name,
        )
    if kind == "service_ceiling":
        return ServiceCeiling(
            polar=active,
            condition=condition,
            rate_of_climb=float(entry.get("rate_of_climb_mps", 0.5)),
            lapse=lapse,
            name=name,
        )
    if kind == "climb_gradient":
        return ClimbGradient(
            polar=active,
            condition=condition,
            gradient=float(entry["gradient"]),
            engine_count=int(entry["engine_count"]),
            lapse=lapse,
            name=name,
        )
    if kind == "sustained_turn":
        return SustainedTurn(
            polar=active,
            condition=condition,
            load_factor=entry.get("load_factor"),
            bank_angle=(
                math.radians(float(entry["bank_deg"]))
                if entry.get("bank_deg") is not None
                else None
            ),
            lapse=lapse,
            name=name,
        )
    if kind == "takeoff":
        return TakeoffDistance(
            polar=active,
            condition=condition,
            takeoff_parameter=float(entry["takeoff_parameter_pa"]),
            lift_coefficient_takeoff=float(entry["cl_takeoff"]),
            lapse=lapse,
            name=name,
        )
    raise WZeroError(
        f"Unknown constraint type {kind!r}. Known types: level_flight, "
        "rate_of_climb, service_ceiling, climb_gradient, sustained_turn, takeoff."
    )


def _limit(entry: dict[str, Any]) -> WingLoadingLimit:
    kind = entry["kind"]
    name = entry.get("name", kind)
    condition = _condition(entry)

    if kind == "stall_speed":
        return StallSpeed(
            condition=condition,
            stall_speed=float(entry["stall_speed_mps"]),
            lift_coefficient_max=float(entry["cl_max"]),
            name=name,
        )
    if kind == "approach_speed":
        return ApproachSpeed(
            condition=condition,
            approach_speed=float(entry["approach_speed_mps"]),
            lift_coefficient_max=float(entry["cl_max"]),
            stall_margin=float(entry.get("stall_margin", 1.3)),
            name=name,
        )
    if kind == "landing_field":
        return LandingFieldLength(
            condition=condition,
            landing_field_length=float(entry["field_length_m"]),
            landing_coefficient=float(entry["landing_coefficient"]),
            lift_coefficient_max=float(entry["cl_max"]),
            approach_distance=float(entry.get("approach_distance_m", 0.0)),
            name=name,
        )
    raise WZeroError(
        f"Unknown wing loading limit type {kind!r}. Known types: stall_speed, "
        "approach_speed, landing_field."
    )


def _warn_unsourced_constraints(
    spec: dict[str, Any], warnings: list[ValidityWarning]
) -> None:
    """Flag any constraint carrying an admittedly unsourced empirical input."""
    for entry in spec["constraints"]:
        if entry.get("sourced", True):
            continue
        warnings.append(
            ValidityWarning(
                code="constraint_input_unsourced",
                message=(
                    f"Constraint {entry.get('name', entry['kind'])!r} uses an "
                    "assumed empirical value. The takeoff parameter comes off a "
                    "balanced-field-length chart and has not been entered -- see "
                    "tests/TODO_SOURCES.md item 11."
                ),
                severity=Severity.CAUTION,
                source="Not sourced.",
            )
        )


def _wing_loading_axis(limits: list[WingLoadingLimit]) -> np.ndarray:
    """A wing-loading range wide enough to contain the limits with margin.

    Derived from the limits rather than hardcoded, so an unusual design is not
    silently sampled outside its own feasible band.
    """
    upper = [limit.wing_loading_limit() for limit in limits if limit.sense == "upper"]
    ceiling = min(upper) if upper else 8000.0
    return np.linspace(0.12 * ceiling, 1.6 * ceiling, _WING_LOADING_SAMPLES)


def _read_off(region: Any, wing_loading: float) -> tuple[float, float, list[str]]:
    """Read the boundary at a manually placed wing loading.

    Clamped into the feasible band rather than rejected: the user is dragging a
    handle, and a drag that runs past the stall limit should stop at the limit,
    not throw.
    """
    # Restrict to sampled points that are actually feasible, then take the
    # nearest. Clamping the value and snapping to the nearest sample is not the
    # same thing: the nearest sample to a clamped value can be one grid step
    # OUTSIDE the band, which reports a design point that is marginally
    # infeasible. Two pascals is invisible on screen and still wrong.
    feasible = np.flatnonzero(region.feasible)
    if feasible.size == 0:
        raise WZeroError(
            "No sampled wing loading is feasible, so the design point cannot "
            "be placed. Widen the wing loading range or relax a limit."
        )
    candidates = region.wing_loadings[feasible]
    index = int(feasible[int(np.argmin(np.abs(candidates - wing_loading)))])
    return (
        float(region.wing_loadings[index]),
        float(region.boundary[index]),
        [region.binding[index]],
    )


def _geometry(
    spec: dict[str, Any], takeoff_weight: float, wing_loading: float
) -> tuple[dict[str, Any], list[ValidityWarning]]:
    block = spec["geometry"]
    warnings: list[ValidityWarning] = []

    area = takeoff_weight / wing_loading
    technology = 0.95 if block.get("supercritical", True) else 0.87

    try:
        sweep = sweep_for_drag_divergence(
            target_mach=float(block["target_drag_divergence_mach"]),
            thickness_ratio=float(block["thickness_ratio"]),
            lift_coefficient=float(block["cruise_lift_coefficient"]),
            technology_factor=technology,
        )
    except WZeroError as error:
        sweep = math.radians(35.0)
        warnings.append(
            ValidityWarning(
                code="sweep_unreachable",
                message=str(error).replace("\n", " "),
                severity=Severity.SEVERE,
                source="Korn equation, core.geometry.",
            )
        )

    wing = wing_planform(
        area=area,
        aspect_ratio=float(spec["aero"]["aspect_ratio"]),
        taper_ratio=float(block["taper_ratio"]),
        sweep_quarter_chord=sweep,
    )
    fuselage = fuselage_geometry(
        length=float(block["fuselage_length_m"]),
        fineness_ratio=float(block["fineness_ratio"]),
    )
    arm = float(block["tail_arm_fraction"]) * fuselage.length
    tail = horizontal_tail(
        wing=wing, volume_coefficient=float(block["horizontal_tail_volume"]), arm=arm
    )
    fin = vertical_tail(
        wing=wing, volume_coefficient=float(block["vertical_tail_volume"]), arm=arm
    )

    root_le = float(block["wing_position_fraction"]) * fuselage.length
    root_le = min(root_le, max(0.0, fuselage.length - wing.root_chord - 0.5))

    aircraft = AircraftGeometry(
        wing=wing,
        fuselage=fuselage,
        horizontal_tail=tail,
        vertical_tail=fin,
        wing_root_leading_edge_x=root_le,
        dihedral=math.radians(float(block.get("dihedral_deg", 0.0))),
        name=spec.get("name", "Untitled concept"),
    )

    cg = root_le + wing.x_leading_edge_mac + 0.30 * wing.mean_aerodynamic_chord
    cg_height = 0.55 * fuselage.diameter
    gear = landing_gear_bounds(
        centre_of_gravity=cg,
        centre_of_gravity_height=cg_height,
        tipback_angle_limit=math.radians(15.0),
        overturn_angle_limit=math.radians(63.0),
    )
    nose_gear = 0.15 * fuselage.length
    main_gear = gear.main_gear_position_minimum + 0.4
    track = 0.22 * wing.span
    psi = overturn_angle(
        centre_of_gravity=cg,
        centre_of_gravity_height=cg_height,
        nose_gear_position=nose_gear,
        main_gear_position=main_gear,
        track=track,
    )
    if math.degrees(psi) > 63.0:
        warnings.append(
            ValidityWarning(
                code="overturn_angle_exceeded",
                message=(
                    f"Overturn angle is {math.degrees(psi):.1f} degrees against "
                    "a 63 degree guideline. The main gear track is too narrow "
                    "for this centre of gravity height."
                ),
                severity=Severity.CAUTION,
                source="Guideline value, not sourced -- TODO_SOURCES item 17.",
            )
        )

    return (
        {
            "wing_area_m2": wing.area,
            "span_m": wing.span,
            "aspect_ratio": wing.aspect_ratio,
            "taper_ratio": wing.taper_ratio,
            "root_chord_m": wing.root_chord,
            "tip_chord_m": wing.tip_chord,
            "mac_m": wing.mean_aerodynamic_chord,
            "y_mac_m": wing.y_mac,
            "sweep_quarter_chord_deg": math.degrees(wing.sweep_quarter_chord),
            "sweep_leading_edge_deg": math.degrees(wing.sweep_leading_edge),
            "fuselage_length_m": fuselage.length,
            "fuselage_diameter_m": fuselage.diameter,
            "horizontal_tail_area_m2": tail.area,
            "vertical_tail_area_m2": fin.area,
            "main_gear_minimum_m": gear.main_gear_position_minimum,
            "overturn_angle_deg": math.degrees(psi),
            "technology_factor": technology,
            "threeview_svg": three_view_svg(aircraft),
        },
        warnings,
    )


# --- flattening --------------------------------------------------------------


def _weights_block(converged: Any) -> dict[str, Any]:
    return {
        "w0_n": converged.takeoff_weight,
        "empty_n": converged.empty_weight,
        "fuel_n": converged.fuel_weight,
        "fixed_n": converged.fixed_weight,
        "empty_fraction": converged.empty_weight_fraction,
        "fuel_fraction": converged.fuel_weight_fraction,
        "fixed_fraction": converged.payload_and_crew_fraction,
        "iterations": converged.iterations,
        "history_n": list(converged.history),
        "closure_residual": converged.closure_residual,
        "tolerance": converged.tolerance,
    }


def _mission_block(converged: Any) -> dict[str, Any]:
    result = converged.mission
    return {
        "trip_fuel_n": result.trip_fuel,
        "reserve_fuel_n": result.reserve_fuel,
        "payload_dropped_n": result.payload_dropped,
        "trapped_allowance": result.trapped_fuel_allowance,
        "segments": [
            {
                "label": record.label,
                "weight_in_n": record.weight_in,
                "weight_out_n": record.weight_out,
                "fuel_burned_n": record.fuel_burned,
                "weight_fraction": record.weight_fraction,
                "is_reserve": record.is_reserve,
            }
            for record in result.segments
        ],
    }


def _diagram_block(
    region: Any, constraints: list[Constraint], limits: list[WingLoadingLimit]
) -> dict[str, Any]:
    wing_loadings = [float(v) for v in region.wing_loadings]
    return {
        "wing_loadings_pa": wing_loadings,
        "curves": [
            {
                "name": constraint.name,
                "values": [
                    float(v)
                    for v in np.broadcast_to(
                        np.asarray(
                            constraint.thrust_loading(region.wing_loadings), dtype=float
                        ),
                        region.wing_loadings.shape,
                    )
                ],
            }
            for constraint in constraints
        ],
        "boundary": [float(v) for v in region.boundary],
        "binding": list(region.binding),
        "limits": [
            {"name": limit.name, "wing_loading_pa": limit.wing_loading_limit()}
            for limit in limits
        ],
        "feasible_low_pa": region.lower_wing_loading,
        "feasible_high_pa": (
            region.upper_wing_loading
            if math.isfinite(region.upper_wing_loading)
            else None
        ),
    }


def _provenance_block(
    spec: dict[str, Any],
    converged: Any,
    polar: DragPolar,
    wing_loading: float,
    thrust_loading: float,
    geometry: dict[str, Any],
) -> dict[str, dict[str, str]]:
    """Equation, substitution and source for every headline result.

    Built HERE, in Python, not in the JavaScript layer. The build spec is
    explicit that no engineering lives in JS, and an equation shown to the user
    is engineering: if the displayed formula and the executed one can drift
    apart, the traceability panel is worse than nothing.
    """
    weights = spec["empty_weight"]
    aero = spec["aero"]
    geom = spec["geometry"]
    unit = weights["reference_unit"]
    sourced = weights.get("sourced", False)

    return {
        "w0_n": {
            "equation": "W0 = (W_crew + W_payload) / (1 - Wf/W0 - We/W0)",
            "substitution": (
                f"= {converged.fixed_weight:,.0f} / (1 - "
                f"{converged.fuel_weight_fraction:.4f} - "
                f"{converged.empty_weight_fraction:.4f})\n"
                f"= {converged.takeoff_weight:,.0f} N"
            ),
            "source": (
                f"Fixed point, {converged.iterations} iterations, tolerance "
                f"{converged.tolerance:.3%}; budget closes to "
                f"{converged.closure_residual:.2e}."
            ),
        },
        "empty_n": {
            "equation": "We/W0 = a * W0^C * K_vs",
            "substitution": (
                f"= {weights['a']} * W0[{unit}]^{weights['c']}\n"
                f"= {converged.empty_weight_fraction:.4f}"
                f"  ->  {converged.empty_weight:,.0f} N"
            ),
            "source": (
                "Raymer Table 3.1."
                if sourced
                else "PLACEHOLDER, not from Table 3.1. See TODO_SOURCES item 4."
            ),
        },
        "fuel_n": {
            "equation": "Wf/W0 = 1.06 * (fuel burned) / W0",
            "substitution": (
                f"= {converged.mission.trapped_fuel_allowance} * "
                f"{converged.mission.burned_fuel:,.0f} / "
                f"{converged.takeoff_weight:,.0f}\n"
                f"= {converged.fuel_weight_fraction:.4f}"
                f"  ->  {converged.fuel_weight:,.0f} N"
            ),
            "source": "Breguet per segment; trapped fuel from Raymer Eq. 3.11.",
        },
        "wing_loading_pa": {
            "equation": "S = W0 / (W/S)",
            "substitution": (
                f"W/S = {wing_loading:,.0f} Pa selected on the diagram\n"
                f"S = {converged.takeoff_weight:,.0f} / {wing_loading:,.0f}"
                f" = {geometry['wing_area_m2']:,.2f} m^2"
            ),
            "source": "core.constraints.select_design_point",
        },
        "thrust_loading": {
            "equation": "(T/W0) sea-level static = (T/W)_condition * beta / lapse",
            "substitution": (
                f"= {thrust_loading:.4f}\n"
                f"T installed = "
                f"{thrust_loading * converged.takeoff_weight:,.0f} N static"
            ),
            "source": "Set by the binding constraint named beside the point.",
        },
        "polar": {
            "equation": "C_D = C_D0 + K*C_L^2,   K = 1/(pi*AR*e)",
            "substitution": (
                f"{polar.provenance}\n"
                f"(L/D)_max = {polar.lift_to_drag_max:.2f} at C_L = "
                f"{polar.lift_coefficient_at_max_lift_to_drag:.3f}"
            ),
            "source": (
                "e supplied directly."
                if aero.get("oswald") is not None
                else "Raymer Oswald correlation. See TODO_SOURCES item 9."
            ),
        },
        "span_m": {
            "equation": "b = sqrt(AR * S)",
            "substitution": (
                f"= sqrt({geometry['aspect_ratio']:.2f} * "
                f"{geometry['wing_area_m2']:,.2f})"
                f" = {geometry['span_m']:,.2f} m"
            ),
            "source": "Exact for a straight-tapered wing.",
        },
        "mac_m": {
            "equation": "MAC = (2/3) * c_root * (1 + L + L^2) / (1 + L)",
            "substitution": (
                f"c_root = {geometry['root_chord_m']:.2f} m, taper L = "
                f"{geometry['taper_ratio']:.2f}\n"
                f"MAC = {geometry['mac_m']:.3f} m at y = "
                f"{geometry['y_mac_m']:.2f} m"
            ),
            "source": "Exact; checked against its defining integral in tests.",
        },
        "sweep_quarter_chord_deg": {
            "equation": "M_dd = k/cos(L) - (t/c)/cos^2(L) - C_L/(10 cos^3(L))",
            "substitution": (
                f"solved for L at M_dd = "
                f"{geom['target_drag_divergence_mach']}, t/c = "
                f"{geom['thickness_ratio']}, C_L = "
                f"{geom['cruise_lift_coefficient']}\n"
                f"L(c/4) = {geometry['sweep_quarter_chord_deg']:.2f} deg, "
                f"L(LE) = {geometry['sweep_leading_edge_deg']:.2f} deg"
            ),
            "source": (
                f"Korn equation, technology factor "
                f"{geometry['technology_factor']}. TODO_SOURCES item 15."
            ),
        },
        "horizontal_tail_area_m2": {
            "equation": "S_HT = c_HT * MAC * S / L_HT",
            "substitution": (
                f"= {geom['horizontal_tail_volume']} * {geometry['mac_m']:.2f}"
                f" * {geometry['wing_area_m2']:.2f} / "
                f"({geom['tail_arm_fraction']} * "
                f"{geometry['fuselage_length_m']:.1f})\n"
                f"= {geometry['horizontal_tail_area_m2']:.2f} m^2"
            ),
            "source": "Volume coefficient user-entered; Table 6.4 not entered.",
        },
        "vertical_tail_area_m2": {
            "equation": "S_VT = c_VT * b * S / L_VT",
            "substitution": (
                f"= {geom['vertical_tail_volume']} * {geometry['span_m']:.2f}"
                f" * {geometry['wing_area_m2']:.2f} / "
                f"({geom['tail_arm_fraction']} * "
                f"{geometry['fuselage_length_m']:.1f})\n"
                f"= {geometry['vertical_tail_area_m2']:.2f} m^2"
            ),
            "source": (
                "Wing SPAN, not MAC: yaw scales with span. Table 6.4 not entered."
            ),
        },
    }


def _warning_block(warning: ValidityWarning) -> dict[str, Any]:
    return {
        "code": warning.code,
        "message": warning.message,
        "severity": warning.severity.value,
        "source": warning.source,
    }


def to_display(value: float, quantity: str, system: str) -> float:
    """Convert a stored value into the display unit for a unit system.

    Converts FROM `STORAGE_UNITS[quantity]`, which is what `core/` carries the
    value in, not from the SI display unit -- those differ for range.

    Exposed so the UI never does arithmetic on a physical quantity itself;
    `core.units` remains the only place a conversion factor lives.
    """
    if quantity not in STORAGE_UNITS:
        raise WZeroError(
            f"Unknown display quantity {quantity!r}. Known: "
            + ", ".join(sorted(STORAGE_UNITS))
        )
    return convert(value, STORAGE_UNITS[quantity], unit_table()[system][quantity])
