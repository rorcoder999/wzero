"""Generate constraint diagrams to `dev_plots/` for eyeballing curve shapes.

Development tool, not part of `core/`. matplotlib is a dev-only dependency and
nothing in `core/` imports it (CLAUDE.md rule 1) -- this script is a consumer of
`core/` exactly as the web UI will be.

    python dev_plots/make_constraint_diagram.py

Writes:
    dev_plots/constraint_diagram_jet.png    an A320-class turbofan
    dev_plots/constraint_diagram_prop.png   a light twin, on power loading

The point is to catch shape errors that a numeric test will not: a takeoff line
that is not straight, a cruise bucket in the wrong place, a curve that crosses
where it should not. Read them, do not just glance.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.aero import DragPolar  # noqa: E402
from core.constraints import (  # noqa: E402
    ApproachSpeed,
    ClimbGradient,
    FlightCondition,
    LevelFlight,
    RateOfClimb,
    SustainedTurn,
    TakeoffDistance,
    ThrustLapse,
    feasible_region,
    select_design_point,
)
from core.units import from_si, to_si  # noqa: E402

OUTPUT = Path(__file__).resolve().parent

# Drafting palette, as in the build spec: blueprint linework, one saturated
# accent reserved for the design point.
INK = "#1b2a3a"
GRID = "#c8d4de"
PAPER = "#f4f1e8"
ACCENT = "#d1495b"
CURVES = ["#2d6a8e", "#3f7d5c", "#8a6d3b", "#5b5296", "#87613a", "#2f6f6f"]


def _style(ax, title: str, ylabel: str) -> None:
    ax.set_facecolor(PAPER)
    ax.set_title(title, color=INK, fontsize=11, family="monospace", pad=12)
    ax.set_xlabel("W/S at takeoff  [lbf/ft^2]", color=INK, family="monospace", size=9)
    ax.set_ylabel(ylabel, color=INK, family="monospace", size=9)
    ax.grid(True, color=GRID, linewidth=0.6, alpha=0.9)
    ax.tick_params(colors=INK, labelsize=8)
    for spine in ax.spines.values():
        spine.set_color(INK)
        spine.set_linewidth(0.8)


def jet_diagram() -> Path:
    """An A320-class turbofan on a thrust-loading axis."""
    polar = DragPolar.from_geometry(aspect_ratio=9.4, cd0=0.020, oswald=0.80)
    dirty = DragPolar(cd0=0.045, k=polar.k)

    constraints = [
        LevelFlight(
            polar=polar,
            condition=FlightCondition(
                altitude=11000.0, mach=0.78, weight_fraction=0.95
            ),
            name="cruise M0.78 FL360",
        ),
        RateOfClimb(
            polar=polar,
            condition=FlightCondition(altitude=0.0, speed=90.0),
            rate_of_climb=to_si(2500.0, "ft/min"),
            name="climb 2500 ft/min",
        ),
        ClimbGradient(
            polar=dirty,
            condition=FlightCondition(altitude=0.0, speed=80.0),
            gradient=0.024,
            engine_count=2,
            name="OEI 2nd segment",
        ),
        ClimbGradient(
            polar=dirty,
            condition=FlightCondition(altitude=2400.0, speed=80.0, delta_isa=25.0),
            gradient=0.024,
            engine_count=2,
            name="OEI hot and high",
        ),
        TakeoffDistance(
            polar=polar,
            condition=FlightCondition(altitude=0.0),
            takeoff_parameter=to_si(180.0, "lbf/ft2"),
            lift_coefficient_takeoff=2.0,
            name="takeoff (TOP=180, ASSUMED)",
        ),
    ]
    limits = [
        ApproachSpeed(
            condition=FlightCondition(altitude=0.0, weight_fraction=0.85),
            approach_speed=to_si(140.0, "kt"),
            lift_coefficient_max=2.8,
            name="approach 140 kt",
        )
    ]

    ws = np.linspace(to_si(40.0, "lbf/ft2"), to_si(200.0, "lbf/ft2"), 1601)
    region = feasible_region(constraints, ws, limits)
    point = select_design_point(region, strategy="max_wing_loading")

    fig, ax = plt.subplots(figsize=(9.0, 6.0), facecolor=PAPER)
    ws_plot = from_si(ws, "lbf/ft2")

    for colour, constraint in zip(CURVES, constraints, strict=False):
        ax.plot(
            ws_plot,
            constraint.thrust_loading(ws),
            color=colour,
            linewidth=1.3,
            label=constraint.name,
        )

    for limit in limits:
        value = from_si(limit.wing_loading_limit(), "lbf/ft2")
        ax.axvline(value, color=INK, linewidth=1.3, linestyle="--", label=limit.name)

    infeasible = np.where(region.feasible, region.boundary, np.nan)
    ax.fill_between(
        ws_plot, infeasible, 1.0, color=INK, alpha=0.07, label="feasible region"
    )
    ax.plot(ws_plot, region.boundary, color=INK, linewidth=2.0, alpha=0.55)

    ax.plot(
        from_si(point.wing_loading, "lbf/ft2"),
        point.thrust_loading,
        marker="o",
        markersize=9,
        color=ACCENT,
        zorder=10,
        label="design point",
    )
    ax.annotate(
        f"W/S = {from_si(point.wing_loading, 'lbf/ft2'):.0f} lbf/ft^2\n"
        f"T/W = {point.thrust_loading:.3f}\n"
        f"binding: {', '.join(point.binding_constraints)}",
        xy=(from_si(point.wing_loading, "lbf/ft2"), point.thrust_loading),
        xytext=(-12, -70),
        textcoords="offset points",
        family="monospace",
        fontsize=8,
        color=INK,
        ha="right",
        bbox={"boxstyle": "round,pad=0.4", "fc": PAPER, "ec": ACCENT, "lw": 0.8},
    )

    _style(
        ax,
        "W-ZERO  constraint diagram  |  A320-class turbofan",
        "sea-level static T/W at W0  [-]",
    )
    ax.set_ylim(0.0, 0.6)
    ax.set_xlim(ws_plot.min(), ws_plot.max())
    ax.legend(
        loc="upper left",
        fontsize=7.5,
        framealpha=0.95,
        facecolor=PAPER,
        edgecolor=GRID,
        prop={"family": "monospace", "size": 7.5},
    )

    path = OUTPUT / "constraint_diagram_jet.png"
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor=PAPER)
    plt.close(fig)
    return path


def prop_diagram() -> Path:
    """A light twin on a power-loading axis, to check the flipped sense."""
    polar = DragPolar.from_geometry(
        aspect_ratio=7.5, equivalent_skin_friction=0.0045, wetted_area_ratio=4.5
    )
    propeller_efficiency = 0.82

    constraints = [
        LevelFlight(
            polar=polar,
            condition=FlightCondition(
                altitude=3000.0, speed=95.0, weight_fraction=0.95
            ),
            lapse=ThrustLapse(exponent=1.0),
            name="cruise 95 m/s at 3 km",
        ),
        RateOfClimb(
            polar=polar,
            condition=FlightCondition(altitude=0.0, speed=55.0),
            rate_of_climb=to_si(1200.0, "ft/min"),
            lapse=ThrustLapse(exponent=1.0),
            name="climb 1200 ft/min",
        ),
        SustainedTurn(
            polar=polar,
            condition=FlightCondition(altitude=0.0, speed=70.0),
            bank_angle=math.radians(45.0),
            lapse=ThrustLapse(exponent=1.0),
            name="sustained 45 deg turn",
        ),
    ]
    limits = [
        ApproachSpeed(
            condition=FlightCondition(altitude=0.0, weight_fraction=0.95),
            approach_speed=to_si(70.0, "kt"),
            lift_coefficient_max=2.1,
            name="approach 70 kt",
        )
    ]

    ws = np.linspace(to_si(10.0, "lbf/ft2"), to_si(40.0, "lbf/ft2"), 1201)
    region = feasible_region(
        constraints, ws, limits, propeller_efficiency=propeller_efficiency
    )
    point = select_design_point(region)

    fig, ax = plt.subplots(figsize=(9.0, 6.0), facecolor=PAPER)
    ws_plot = from_si(ws, "lbf/ft2")

    for colour, constraint in zip(CURVES, constraints, strict=False):
        ax.plot(
            ws_plot,
            constraint.power_loading(ws, propeller_efficiency),
            color=colour,
            linewidth=1.3,
            label=constraint.name,
        )

    for limit in limits:
        value = from_si(limit.wing_loading_limit(), "lbf/ft2")
        ax.axvline(value, color=INK, linewidth=1.3, linestyle="--", label=limit.name)

    feasible_boundary = np.where(region.feasible, region.boundary, np.nan)
    ax.fill_between(
        ws_plot, 0.0, feasible_boundary, color=INK, alpha=0.07, label="feasible region"
    )
    ax.plot(ws_plot, region.boundary, color=INK, linewidth=2.0, alpha=0.55)

    ax.plot(
        from_si(point.wing_loading, "lbf/ft2"),
        point.thrust_loading,
        marker="o",
        markersize=9,
        color=ACCENT,
        zorder=10,
        label="design point",
    )

    _style(
        ax,
        "W-ZERO  constraint diagram  |  light twin, POWER loading (feasible is BELOW)",
        "sea-level static W/P at W0  [N/W]",
    )
    ax.set_xlim(ws_plot.min(), ws_plot.max())
    ax.set_ylim(0.0, float(np.nanmax(region.boundary)) * 1.2)
    ax.legend(
        loc="upper right",
        fontsize=7.5,
        framealpha=0.95,
        facecolor=PAPER,
        edgecolor=GRID,
        prop={"family": "monospace", "size": 7.5},
    )

    path = OUTPUT / "constraint_diagram_prop.png"
    fig.tight_layout()
    fig.savefig(path, dpi=150, facecolor=PAPER)
    plt.close(fig)
    return path


if __name__ == "__main__":
    for produced in (jet_diagram(), prop_diagram()):
        print(f"wrote {produced}")
