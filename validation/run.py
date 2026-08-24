"""Run the reference aircraft through the pipeline and report the deltas.

    python validation/run.py            # console table
    python validation/run.py --markdown # markdown, for pasting into README.md

What this can and cannot check today
------------------------------------
Raymer Table 3.1 is not entered, so `core.database.empty_weight_correlation`
raises for every class and **W0 cannot be converged for any reference
aircraft**. That is the honest state of the project, and this script reports it
as BLOCKED rather than substituting a placeholder coefficient and presenting the
result as validation. Entering the table turns those rows on with no change
here.

What it does check is the part of the method that needs no unsourced table:

* **Wing loading, run backwards.** The stall-limit path is
  ``W/S = 0.5*rho*Vs^2*C_Lmax``. Every term is published EXCEPT C_Lmax, which no
  manufacturer quotes -- so predicting W/S would really be predicting C_Lmax and
  then reporting the input back. Instead this solves for the C_Lmax each
  aircraft must have for the relation to reproduce its actual wing loading, and
  judges that against the band its flap system can plausibly reach. Same
  equation, same evidence, but the unknown is where it belongs.

* **Installed thrust, as a lower bound.** For the jets, the cruise and OEI
  constraints are evaluated at the published wing loading. The takeoff
  constraint is left out because the takeoff parameter is unsourced, so the
  result is a floor rather than a prediction: real installed thrust must exceed
  it, and by how much is informative.

Do not tune anything here to improve a match. If a number is off, the answer is
in `validation/README.md`, not in a coefficient.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.aero import DragPolar  # noqa: E402
from core.constraints import (  # noqa: E402
    ApproachSpeed,
    ClimbGradient,
    FlightCondition,
    LevelFlight,
)
from core.database import AircraftClass, empty_weight_correlation  # noqa: E402
from core.exceptions import WZeroError  # noqa: E402
from core.units import from_si  # noqa: E402
from validation.aircraft import REFERENCE_AIRCRAFT, ReferenceAircraft  # noqa: E402

STALL_MARGIN = 1.3
"""V_approach / V_stall under FAR 25. Applied only where the published figure is
an approach speed rather than a stall speed."""


@dataclass(frozen=True)
class Row:
    """One aircraft's results."""

    aircraft: ReferenceAircraft
    wing_loading_pa: float
    implied_clmax: float
    clmax_verdict: str
    thrust_loading_published: float | None
    thrust_loading_floor: float | None
    thrust_margin: float | None
    w0_status: str
    unverified: int


def implied_clmax(aircraft: ReferenceAircraft) -> float:
    """The C_Lmax needed for the stall limit to reproduce the published W/S.

    Inverts `core.constraints.ApproachSpeed` rather than reimplementing it: the
    limit is evaluated at C_Lmax = 1, and since W/S scales linearly with C_Lmax
    the ratio to the published wing loading IS the implied value. That keeps the
    equation in `core/` where it is tested.
    """
    condition = FlightCondition(
        altitude=0.0, weight_fraction=aircraft.landing_weight_fraction.value
    )
    speed = aircraft.stall_or_approach_speed.value
    limit = ApproachSpeed(
        condition=condition,
        approach_speed=speed,
        lift_coefficient_max=1.0,
        stall_margin=1.0 if aircraft.speed_is_stall else STALL_MARGIN,
    )
    return aircraft.wing_loading / limit.wing_loading_limit()


def thrust_floor(aircraft: ReferenceAircraft) -> float | None:
    """Sea-level static T/W demanded by cruise and OEI at the published W/S.

    A floor, not a prediction: the takeoff constraint is omitted because its
    parameter is unsourced. Returns None for propeller aircraft, which are sized
    on power and are not comparable on this axis.
    """
    if aircraft.propulsion != "jet":
        return None

    polar = DragPolar.from_geometry(
        aspect_ratio=aircraft.aspect_ratio, cd0=0.020, oswald=0.80
    )
    dirty = DragPolar(cd0=0.045, k=polar.k)
    constraints = [
        LevelFlight(
            polar=polar,
            condition=FlightCondition(
                altitude=11000.0, mach=0.80, weight_fraction=0.95
            ),
            name="cruise",
        ),
        ClimbGradient(
            polar=dirty,
            condition=FlightCondition(altitude=0.0, speed=80.0),
            gradient=0.024,
            engine_count=2,
            name="OEI",
        ),
    ]
    return max(
        float(constraint.thrust_loading(aircraft.wing_loading))
        for constraint in constraints
    )


def w0_status(aircraft: ReferenceAircraft) -> str:
    """Whether W0 can be converged for this class yet."""
    try:
        empty_weight_correlation(AircraftClass.JET_TRANSPORT)
    except WZeroError:
        return "BLOCKED: Table 3.1"
    return "available"


def evaluate(aircraft: ReferenceAircraft) -> Row:
    """Everything checkable for one aircraft."""
    clmax = implied_clmax(aircraft)
    low, high = aircraft.expected_clmax_band
    if clmax < low:
        verdict = "below band"
    elif clmax > high:
        verdict = "ABOVE BAND"
    else:
        verdict = "plausible"

    floor = thrust_floor(aircraft)
    published = aircraft.thrust_loading
    margin = (
        (published - floor) / published if (floor is not None and published) else None
    )

    return Row(
        aircraft=aircraft,
        wing_loading_pa=aircraft.wing_loading,
        implied_clmax=clmax,
        clmax_verdict=verdict,
        thrust_loading_published=published,
        thrust_loading_floor=floor,
        thrust_margin=margin,
        w0_status=w0_status(aircraft),
        unverified=len(aircraft.unverified_fields()),
    )


def _fmt(value: float | None, digits: int = 2) -> str:
    return "--" if value is None else f"{value:.{digits}f}"


def report(rows: list[Row], markdown: bool = False) -> str:
    """Render the comparison table."""
    header = [
        "aircraft",
        "W/S [lbf/ft2]",
        "AR",
        "implied C_Lmax",
        "verdict",
        "T/W pub",
        "T/W floor",
        "margin",
        "W0",
        "unverified",
    ]
    body = [
        [
            row.aircraft.name,
            f"{from_si(row.wing_loading_pa, 'lbf/ft2'):.1f}",
            f"{row.aircraft.aspect_ratio:.1f}",
            _fmt(row.implied_clmax),
            row.clmax_verdict,
            _fmt(row.thrust_loading_published, 3),
            _fmt(row.thrust_loading_floor, 3),
            "--" if row.thrust_margin is None else f"{row.thrust_margin:+.0%}",
            row.w0_status,
            str(row.unverified),
        ]
        for row in rows
    ]

    if markdown:
        lines = ["| " + " | ".join(header) + " |"]
        lines.append("|" + "---|" * len(header))
        lines += ["| " + " | ".join(cells) + " |" for cells in body]
        return "\n".join(lines)

    widths = [
        max(len(header[i]), *(len(cells[i]) for cells in body))
        for i in range(len(header))
    ]
    lines = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(header))]
    lines.append("  ".join("-" * w for w in widths))
    lines += [
        "  ".join(cells[i].ljust(widths[i]) for i in range(len(header)))
        for cells in body
    ]
    return "\n".join(lines)


def main() -> int:
    """Run every reference aircraft and print the report."""
    markdown = "--markdown" in sys.argv
    rows = [evaluate(aircraft) for aircraft in REFERENCE_AIRCRAFT]

    print(report(rows, markdown=markdown))
    print()

    blocked = sum(1 for row in rows if row.w0_status.startswith("BLOCKED"))
    unverified = sum(row.unverified for row in rows)
    outside = [row for row in rows if row.clmax_verdict != "plausible"]

    print(f"{len(rows)} reference aircraft; W0 blocked for {blocked}.")
    print(f"{unverified} reference figures are still unverified.")
    if outside:
        print(
            "Implied C_Lmax outside its band for: "
            + ", ".join(row.aircraft.name for row in outside)
        )
    else:
        print("Implied C_Lmax is plausible for every aircraft.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
