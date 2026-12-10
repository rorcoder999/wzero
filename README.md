# W-ZERO

Preliminary (conceptual-phase) aircraft sizing suite.

The name is the deliverable: **W₀**, takeoff gross weight, is what the whole
sizing loop converges on. The constraint diagram, the matching plot and the
geometry all exist to pin that number down.

Given a mission specification and an aircraft class, W-ZERO converges W₀, runs a
T/W–W/S constraint analysis, selects a design point, and produces first-cut
geometry with a dimensioned three-view.

## Architecture

```
core/         pure Python engineering. No UI imports, no I/O, no globals.
tests/        pytest, including textbook-worked-example regressions.
web/          UI, calling core/ through Pyodide.
validation/   notebooks and scripts reproducing real aircraft.
```

The UI runs **the same Python as the tests**, via Pyodide. No duplicated
equations in JavaScript, so no drift between what the tests validate and what
the user sees — and the whole thing deploys as static files.

The rules that keep it honest (sourced constants, SI-only core, tests before
callers, loud failures) are in [CLAUDE.md](CLAUDE.md).

## Status

| Phase | Scope | State |
|---|---|---|
| 1 | Scaffold, ISA atmosphere, units, pytest | **done** |
| 2 | Weights, mission fuel, convergence loop | **machinery done**, tables outstanding |
| 3 | Drag polar, constraint curves | **done** |
| 4 | Geometry, SVG three-view | **done** |
| 5 | Pyodide bridge, web UI | **done** |
| 6 | Tier-2 validation, warnings, export, deploy | **done** |

The phase-2 machinery is complete and tested. What is outstanding is the
*numbers*: the Raymer Table 3.1/3.2/3.3 coefficients, which must be typed in
from a physical copy rather than guessed. Worksheets for each are in
[tests/TODO_SOURCES.md](tests/TODO_SOURCES.md) items 4-7.

## What phase 1 provides

**`core/atmosphere.py`** — ISA 1976 / ISO 2533 over its first two layers,
−2 km to 20 km geopotential, with an ISA temperature deviation (ΔISA) so
hot-and-high cases size correctly. Returns temperature, pressure, density,
σ/δ/θ ratios, speed of sound, and dynamic and kinematic viscosity. Scalars in,
floats out; arrays in, arrays out.

```python
from core.atmosphere import atmosphere

sl = atmosphere(0.0)  # standard sea level
denver = atmosphere(1655.0, delta_isa=25.0)  # hot and high
cruise = atmosphere(35000.0 * 0.3048)  # FL350
```

ΔISA leaves pressure alone and recomputes density from the ideal gas law, which
is the standard performance convention — pressure altitude defines the pressure
surface, and a hot day does not move it. σ stays referenced to standard
sea-level density (1.225), because that is what every takeoff and thrust-lapse
correlation assumes.

**`core/mission.py`** — an editable, reorderable list of segment objects, not a
hardcoded profile. Warmup, takeoff, climb, cruise, dash, loiter, reserve,
payload drop, descent, landing. Cruise and loiter implement the Breguet forms
for both jet (TSFC) and prop (BSFC + η_p); the prop branch is where these
usually break, so the four forms are cross-checked against each other — a cruise
of range R at speed V must burn exactly what a loiter of R/V burns, and only the
correct four satisfy that simultaneously.

```python
mission = Mission(
    segments=(
        Warmup(fraction=0.98),
        Takeoff(fraction=0.99),
        Climb(fraction=0.98),
        Cruise(range=2.0e6, mach=0.78, altitude=11000.0, lift_to_drag=16.0),
        PayloadDrop(weight=1.0e4),
        Cruise(range=2.0e6, mach=0.78, altitude=11000.0, lift_to_drag=16.0),
        Reserve(endurance=2700.0, lift_to_drag=18.0),
    )
)
```

`PayloadDrop` is why the chain walks absolute weights rather than multiplying
fractions: a profile that drops its stores at the far end sizes very differently
from one that carries them home, and a pure-fraction model cannot express the
difference at all.

**`core/weights.py`** — the W₀ fixed-point loop, with the empty-weight
correlation, a 0.5% convergence tolerance, and an iteration cap. Failures are
split by cause: `DesignInfeasibleError` when no positive W₀ exists (the payload
is too heavy for the class) versus `ConvergenceError` when the iteration is
merely struggling, which carries the full iterate history.

The correlation records **which unit its `a` was fitted in**. `We/W0 = a·W0^C`
with fractional C means `a` carries units, so applying a pounds-fitted
coefficient to newtons is a silent ~20% error. A table row with coefficients but
no unit is treated as incomplete and refused.

**`core/validity.py`** — extrapolation warnings as *records*, not exceptions. An
extrapolated result is still the best answer available; it should be shown,
labelled. Raising would hide the number, and returning it silently would launder
a guess as a result.

**`core/aero.py`** — the drag polar. C_D0 by the equivalent skin friction
method, Oswald efficiency from the Raymer straight/swept correlations, with
override hooks at both ends so a component drag buildup can replace the C_fe
estimate later without touching the constraint module.

The Oswald correlations come with a documented health warning: they are two
separate regressions that disagree by 35% where they meet at 30° of sweep, and
in the moderate-sweep high-AR corner where jet transports actually sit the swept
form returns ~0.50 against a real figure nearer 0.80. The module attaches a
SEVERE validity warning outside the 0.70–0.85 band and tells the user to
override. See [tests/TODO_SOURCES.md](tests/TODO_SOURCES.md) item 9.

**`core/constraints.py`** — the matching diagram. One class per constraint:
level flight, rate of climb, service ceiling, OEI climb gradient, sustained
turn, takeoff distance, stall and approach speed, landing field length. Plus
`feasible_region` and `select_design_point`, which names what is binding.

Every curve returns **sea-level static T/W referenced to W0**, applying both
corrections that usually get fudged — the mission weight fraction and the thrust
lapse — in one place rather than per constraint. Prop aircraft get
`power_loading` instead, on a W/P axis whose feasible side is *below* the
boundary rather than above.

```python
region = feasible_region([cruise, climb, oei, takeoff], wing_loadings, [approach])
point = select_design_point(region, strategy="max_wing_loading")
```

Run `python dev_plots/make_constraint_diagram.py` to render both a jet and a
prop diagram for eyeballing.

**`core/geometry.py`** — wing planform from S and AR (chords, MAC, Y_MAC,
span, sweep at three chord fractions), quarter-chord sweep from the cruise Mach
via the Korn equation, fuselage, tail areas from volume coefficients, and
landing gear placement bounds from tipback and overturn angle.

Sweep comes from Korn rather than a lookup so the t/c-against-sweep trade is
visible. The inversion is numerical and non-trivial: **M_dd is not monotonic in
sweep**. It peaks near 58° and falls away steeply after, so a plain bisection
reports achievable designs as impossible. The solver locates the peak first,
then bisects the rising side — which also returns the *least* sweep that works,
the one worth having.

**`core/threeview.py`** — a dimensioned SVG three-view driven entirely by the
computed geometry, in an engineering-drawing idiom: thin linework, centrelines,
dimension callouts for span, length, MAC and Y_MAC. No dependencies, plain
string generation, so it loads straight into the phase-5 page.

It is a debugging tool first. A MAC computed with a transposed taper ratio is
invisible in a table and glaring in a drawing, because the MAC callout lands at
the wrong spanwise station. Every element carries `data-element`, and every
dimension carries `data-value`, so the tests assert structural properties —
element counts, that the drawn MAC sits at the computed station, that nothing
runs off the sheet — rather than comparing pixels.

**`core/api.py`** — one call that runs the whole pipeline: converge W₀, build
the polar, run the constraint diagram, place the design point, derive geometry,
render the three-view. Plain dict in, plain dict out.

**`web/`** — the interface. Pyodide loads `core/` and calls it directly; the
JavaScript marshals inputs and renders outputs and contains no engineering at
all. Editable mission list, draggable design point, live three-view, every
result expandable to its equation and source, SI/Imperial toggle, JSON
export/import, and a warnings panel fed from `core.validity`.

On Windows, **double-click [`start.bat`](start.bat)**. It finds an
interpreter, picks a free port, serves the folder and opens the interface;
pressing a key shuts the server down again. Or, on any platform:

```bash
python -m http.server 8123 --directory .
```

then open `http://localhost:8123/web/index.html`.

Pyodide needs a real HTTP origin, so opening `index.html` directly gives a
permanently stuck loading screen. Nothing needs installing to *run* the
application — the server only hands over static files, and `core/` is executed
by Pyodide inside the browser. The first load fetches about 10 MB of runtime
from a CDN and so needs an internet connection; everything after that is local.

Design language is documented in [web/design-plan.html](web/design-plan.html).

**`core/units.py`** — the SI ↔ Imperial boundary. One flat registry, unit names
globally unique, so cross-quantity conversions raise instead of silently
producing a plausible wrong number. `lb` is deliberately unregistered: it is
ambiguous between mass and force, and guessing is how a factor of 9.8 gets into
a sizing loop. TSFC and BSFC carry the g₀ factor between mass-specific and
weight-specific forms in exactly one place.

## Running it

`make` is not installed on the current Windows dev machine; `tasks.ps1` mirrors
every Makefile target.

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"
.venv/Scripts/python.exe -m pytest
```

```powershell
.\tasks.ps1 install
.\tasks.ps1 test
```

| Target | Does |
|---|---|
| `test` | run the suite |
| `testv` | verbose, shows skip reasons |
| `doctest` | run the doctests embedded in `core/` |
| `cov` | coverage, enforcing the 90% gate |
| `lint` | ruff check and format check |

## Test provenance

Every reference value in `tests/` names its published source and the precision
that source prints to; tolerances follow the source's rounding, not whatever
makes the test pass. Values that could not be verified against a primary source
are **skipped, not guessed** — they are listed with instructions in
[tests/TODO_SOURCES.md](tests/TODO_SOURCES.md).

Sources currently used: U.S. Standard Atmosphere 1976 (Tables 2 and 4), the ICAO
standard atmosphere tabulated against geopotential altitude, the PDAS
tabulation against geometric altitude, and NIST SP 811 Appendix B for unit
conversion factors.

The strongest single assertion in the suite is the tropopause pressure:
integrating the troposphere up from sea level using only the primary constants
must land on the published 22632.06 Pa. It does, to 1.8 × 10⁻⁷ — which
validates g₀, R\*, M, T₀, p₀ and the lapse rate simultaneously.
