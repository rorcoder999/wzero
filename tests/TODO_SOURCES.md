# Reference values awaiting a primary source

CLAUDE.md rule 2 forbids inventing a plausible constant, and the test-provenance
rule forbids asserting against a value this codebase produced. Anything that
could not be verified against a published source is listed here and skipped in
the suite, rather than quietly hardcoded.

Each item says exactly what to look up and where the value goes.

---

## 1. ISA properties at H = 15000 m GEOPOTENTIAL

**Test:** `tests/test_atmosphere.py::test_15000m_geopotential_matches_published_table`
(currently `@pytest.mark.skip`)

**Why it is open:** the phase-1 brief names 15 km as a reference point, but the
tables reachable so far either step in 2 km of *geometric* altitude (PDAS) or
skip from 14000 to 16000 gpm (the ICAO geopotential table). No source gives
15000 m geopotential directly.

**What to type in** — from ISO 2533:1975 Table 4 (or the USSA76 tables), the row
for **geopotential** altitude 15000 m:

| quantity | value | units |
|---|---|---|
| temperature | | K |
| pressure | | Pa |
| density | | kg/m^3 |

Then delete the `@pytest.mark.skip` decorator.

**For reference, this implementation currently produces** T = 216.6500 K,
p = 12044.5687 Pa, rho = 0.1936736 kg/m^3. Do **not** paste these into the test —
they are the thing being checked. They are recorded here only so a mismatch is
obvious at a glance when you look the real values up.

**Priority: low.** The isothermal layer containing this point is already
validated at both ends — see `test_tropopause_matches_the_published_layer_boundary`
(11 km, 7 significant figures) and `test_20km_geometric_matches_the_pdas_ussa76_table`
(20 km geometric). This test would add confirmation, not coverage.

---

## 2. USSA76 Table 4 layer-base pressure at H = 20000 m

**Test:** `tests/test_atmosphere.py::test_20000m_geopotential_layer_base_pressure`
(currently `@pytest.mark.skip`)

**Why it is open:** Table 4 of the standard publishes the pressure at the base of
each layer. The 20 km entry is believed to be **5474.889 Pa**, and this
implementation independently produces **5474.8877 Pa** — agreement to 7
significant figures, which would be strong confirmation of the isothermal
branch. It is skipped only because 5474.889 was recalled rather than read off a
primary copy.

**What to do:** confirm the figure against USSA76 Table 4 (or ISO 2533 Table 4),
correct it in the test if it differs, and delete the skip.

**Priority: low**, same reasoning as item 1.

---

## 3. Fifth significant figure of the ICAO pressure at H = 5000 m

**Test:** `tests/test_atmosphere.py::test_5000m_geopotential_matches_the_icao_table`
(passing, but asserted at 4 s.f. rather than the 5 s.f. the source prints)

**Why it is open:** the ICAO geopotential table used as the source prints
**540.18 hPa** at 5000 gpm. This implementation gives **540.1991 hPa**, which
rounds to 540.20 — a disagreement in the 5th significant figure, about
3.5e-5 relative.

Two possibilities, and they are worth distinguishing:

1. The web reproduction of the table has a transcription error in that digit.
   Everything else in the same row (T = -17.50 degC, rho = 0.7361) matches this
   implementation to full printed precision, which points this way.
2. The table was generated with a slightly different value of R (287.053 vs the
   287.05287 that falls out of R\*/M), which would shift pressure in exactly
   this digit.

**What to do:** read the 5000 m geopotential row off a primary copy of ISO 2533.
If it confirms 540.20 hPa, tighten the pressure assertion from `SF4` to `SF5`.
If it confirms 540.18, that is a real 3.5e-5 discrepancy in the model and needs
chasing down to a constant before phase 2 builds on it.

**Priority: medium.** This is the only place where the implementation and a
published source disagree at the precision the source claims. It is a small
number, but it is exactly the kind of thing that should be understood rather
than tolerated.

---

## 4. Raymer Table 3.1 — empty-weight fraction coefficients

**Blocks:** every real sizing run. `core/database.py::_EMPTY_WEIGHT_TABLE` is
stubbed and `empty_weight_correlation()` raises `MissingCoefficientError` for
every class.

**Test:** `tests/test_database.py` asserts the stub contract, so it stays green
while this is outstanding. `tests/test_raymer_example.py` is skipped entirely.

The machinery is finished and tested — only the numbers are missing. Entering a
row is the whole job.

### Worksheet

For each class you need, from *Raymer, Aircraft Design: A Conceptual Approach*,
**Table 3.1**:

| Class (enum member) | a | C | column read | fitted W0 range (if given) |
|---|---|---|---|---|
| `SAILPLANE_UNPOWERED` | | | | |
| `SAILPLANE_POWERED` | | | | |
| `HOMEBUILT_METAL_WOOD` | | | | |
| `HOMEBUILT_COMPOSITE` | | | | |
| `GA_SINGLE_ENGINE` | | | | |
| `GA_TWIN_ENGINE` | | | | |
| `AGRICULTURAL` | | | | |
| `TWIN_TURBOPROP` | | | | |
| `FLYING_BOAT` | | | | |
| `JET_TRAINER` | | | | |
| `JET_FIGHTER` | | | | |
| `MILITARY_CARGO_BOMBER` | | | | |
| `JET_TRANSPORT` | | | | |

Also record: **edition and page number**, and **check the row list itself** —
the enum labels in `core/database.py` are descriptive names I wrote, not sourced
values, and the row set has changed between editions.

### The one thing that must not be got wrong

**"column read" is not optional.** Table 3.1 prints metric and English columns.
Because `We/W0 = a·W0^C` with fractional C, `a` carries units: applying an
English-column `a` to a W0 in newtons is a factor of 4.448^C error — about 20%
at C = −0.1, silent, and entirely plausible-looking in the output.

`AircraftClassSpec` therefore treats a row with `a` and `C` but no
`reference_unit` as **not populated**, and refuses it. Set
`reference_unit="lbf"` if you read the English column, `"N"` if you read a
metric column expressed as a force. There is deliberately no default.

You do not need every row. Enter the classes you actually want to size; the rest
keep raising with a message naming the table.

---

## 5. Raymer Table 3.2 — historical mission weight fractions

**Blocks:** convenient mission presets. Does **not** block sizing: segments take
their fraction explicitly, e.g. `Climb(fraction=0.98)`, which is why
`core/mission.py` ships no defaults at all.

Needed, as W_out/W_in:

| Phase (enum member) | fraction |
|---|---|
| `WARMUP_AND_TAKEOFF` | |
| `CLIMB` | |
| `DESCENT` | |
| `LANDING` | |

Enter in `core/database.py::_HISTORICAL_FRACTIONS`, with edition and page.

If the edition gives the Mach-dependent climb correlation
(`W_i/W_i-1 = 0.991 − 0.007M − 0.01M²` or similar) rather than a flat fraction,
say so — that is a different shape and wants its own segment type rather than
being flattened into a constant.

**Priority: low.** Passing the fraction explicitly works today.

---

## 6. Raymer Table 3.3 — typical specific fuel consumption

**Blocks:** engine presets in the UI. Does not block sizing — SFC is supplied
per-mission through `SizingContext`.

| Engine type | cruise SFC | loiter SFC | eta_p | units as printed |
|---|---|---|---|---|
| `PURE_TURBOJET` | | | — | |
| `LOW_BYPASS_TURBOFAN` | | | — | |
| `HIGH_BYPASS_TURBOFAN` | | | — | |
| `PISTON_PROP_FIXED_PITCH` | | | | |
| `PISTON_PROP_VARIABLE_PITCH` | | | | |
| `TURBOPROP` | | | | |

**Convert with `core.units`, not by hand:**

```python
from core.units import to_si

to_si(0.55, "lbm/(lbf.hr)")  # jet,  -> 1/s
to_si(0.40, "lbm/(hp.hr)")  # prop, -> 1/m
```

The g₀ factor between mass-specific and weight-specific SFC lives in
`core/units.py` and nowhere else. Doing this arithmetic by hand in a table entry
is how it ends up wrong in one row out of six.

**Priority: low.**

---

## 7. The worked ASW example

**Test:** `tests/test_raymer_example.py` — the entire module skips until this is
transcribed.

This is the Tier-1 regression: reproducing a fully worked textbook example end
to end, including intermediates, is the strongest evidence the loop is right,
because the example was worked by hand by someone who was not looking at this
code.

The file is a worksheet. Fill in `EXAMPLE = RaymerASWExample(...)` and the tests
activate themselves — there are no decorators to remove. It gates on required
fields and skips individual assertions for intermediates you leave blank, so a
partial transcription is still worth doing.

Needed:

- **citation** — edition, section, page range
- **crew + payload weight**, converted to newtons
- **the mission profile**: every segment, with range/endurance, L/D and SFC per
  leg. Transcribe it rather than assuming the usual ASW shape.
- **the correlation row** used, with its `reference_unit`
- **the converged W0**

Optional but valuable, in rough order of usefulness:

- **per-segment weight fractions** — the cruise and loiter legs especially. A
  units error in the prop Breguet branch shows up here and nowhere else; a wrong
  form can still land W0 in roughly the right place, but it cannot get every leg
  right.
- We/W0, Wf/W0, Wx/W0 at convergence

**Priority: high.** Everything else in phase 2 is verified against hand-worked
arithmetic and an independent bisection solve. This is the only check against an
outside authority.

---

## 8. Phase 4 tables — now stubbed, see item 16

Fuselage length constants (Table 6.3) and tail volume coefficients (Table 6.4)
were stubbed when phase 4 landed. The worksheet is item 16 below.

---

## 9. The Oswald efficiency correlations — VERIFY, and read the caveat

**Where:** `core/aero.py::oswald_efficiency_straight` and
`oswald_efficiency_swept`. **Tests:** `tests/test_aero.py` (passing).

Unlike the other items here these are **implemented**, because they are published
closed forms rather than table lookups, and both were confirmed against two
independent secondary sources:

    straight  e = 1.78*(1 - 0.045*AR^0.68) - 0.64                 (LE sweep < 30 deg)
    swept     e = 4.61*(1 - 0.045*AR^0.68)*(cos L_LE)^0.15 - 3.1  (LE sweep > 30 deg)

**To verify:** the coefficients, the 30-degree threshold, and that the sweep is
measured at the **leading edge** rather than the quarter chord. Record the
equation numbers and page.

### The caveat, which matters more than the verification

These are two separate regressions over two separate populations, not a
continuous piecewise function, and **they disagree badly where they meet**. At
AR = 9:

| leading-edge sweep | form used | e |
|---|---|---|
| 29.9 deg | straight | 0.783 |
| 30.1 deg | swept | 0.507 |

A 35% step, from a fifth of a degree of sweep. Worse, in the moderate-sweep
high-AR corner where jet transports actually sit (AR ≈ 9.4, LE sweep ≈ 27–32
deg) the swept form returns about 0.50 against a real-aircraft figure nearer
0.80. Induced drag scales as 1/e, so that is a factor of 1.6 on the induced
term — enough to move the whole constraint diagram.

`core/aero.py` therefore attaches a SEVERE validity warning whenever the result
falls outside the 0.70–0.85 band, and the docstring recommends passing
`oswald=` explicitly for any serious transport study. The A320 check in
`tests/test_constraints.py` does exactly that, and says why in its docstring.

**Nothing here is a bug to fix.** The correlations are faithfully implemented.
The action is to decide whether to keep them as the default estimate or replace
them with something better behaved in the transport corner — a decision worth
making explicitly, and worth writing up in `validation/README.md` at phase 6.

**Priority: medium** to verify the coefficients; the caveat is already handled.

---

## 10. Raymer Table 12.3 — equivalent skin friction coefficients

**Blocks:** building a drag polar from geometry. Does **not** block the
constraint diagram: `DragPolar.from_geometry(aspect_ratio=..., cd0=...)` takes
C_D0 directly, which is the override hook the build spec asks for.

C_fe is dimensionless, so unlike Table 3.1 there is no unit trap.

| Airframe type (enum member) | C_fe |
|---|---|
| `BOMBER_CIVIL_TRANSPORT` | |
| `MILITARY_CARGO_HIGH_BYPASS` | |
| `AIR_FORCE_FIGHTER` | |
| `NAVY_FIGHTER` | |
| `CLEAN_SUPERSONIC_CRUISE` | |
| `LIGHT_AIRCRAFT_SINGLE` | |
| `LIGHT_AIRCRAFT_TWIN` | |
| `PROP_SEAPLANE` | |
| `JET_SEAPLANE` | |

Enter in `core/database.py::_SKIN_FRICTION_TABLE`. Verify the row list too.

**Priority: medium.**

---

## 11. The takeoff parameter TOP — a chart, not a table

**Where:** `core/constraints.py::TakeoffDistance.takeoff_parameter`. Required
argument, no default.

TOP is read off a balanced-field-length chart against the required field length,
so it cannot be tabulated the way the others can. Two things to record when you
take a value off the chart:

1. **The field length it corresponds to**, so the constraint stays traceable.
2. **The units.** TOP has the dimensions of a WING LOADING. The chart is in
   lb/ft², `core.constraints` expects Pa. Convert with
   `core.units.to_si(value, "lbf/ft2")`, never by hand.

Every test and dev plot currently uses an ASSUMED value, labelled as such in the
plot legend. The A320 check is sensitive to it — see item 13.

**Priority: high** if you want the takeoff constraint to mean anything.

---

## 12. The landing field-length coefficient

**Where:** `core/constraints.py::LandingFieldLength.landing_coefficient`.
Required argument, no default.

    s_landing = k_L * (W/S)/(sigma*C_Lmax) + s_approach

`k_L` carries units of **length per unit pressure** and is quoted in the
literature in ft/(lb/ft²). Applying an English-fitted value to SI is a factor of
roughly 93. Convert explicitly:

```python
from core.units import to_si

k_L_si = to_si(k_L_english, "ft") / to_si(1.0, "lbf/ft2")
```

Record `s_approach` (the obstacle-clearance distance) from the same source.

**Priority: medium.** The approach-speed limit already bounds W/S well without
it — that is the part of the A320 check that works best.

---

## 13. A320 reference figures used in the phase-3 sanity check

**Where:** `tests/test_constraints.py`, the A320-class section.

These are recalled published numbers, not sourced, and they are asserted
against. Verify before phase 6 builds a validation suite on them:

| quantity | value used | verified? |
|---|---|---|
| A320neo MTOW | 79,000 kg | |
| Reference wing area | 122.6 m² | |
| LEAP-1A26 static thrust | 120.6 kN each | |
| MLW/MTOW | 0.85 | |
| Approach speed | 140 kt | |
| Landing C_Lmax | 2.8 | |
| Cruise | M0.78 at 11,000 m | |

### What the check currently shows

Worth reading before trusting any of it:

* **Wing loading: good.** The approach-speed limit reproduces the published W/S
  to about 2%. That path is nearly pure physics — density, V_app, C_Lmax and the
  landing weight fraction — with no empirical correlation in it, which is why it
  is the strongest part of the check.
* **Thrust loading on a sea-level standard day: 28% low.** Cruise, initial climb
  and the OEI second segment give T/W ≈ 0.22 against a published 0.31. The
  equations are not wrong; the *condition* is. Airline thrust is set by takeoff
  and OEI at hot, high, heavy airfields plus dispatch margin, none of which a
  sea-level ISA constraint sees.
* **Thrust loading at a hot-and-high field: within 15%.** The same OEI segment at
  2,400 m and ISA+25 gives ≈ 0.28. Both results are in the suite, as a pair, so
  the sensitivity is documented rather than hidden.
* **The design point sits at the wing-loading limit, not at minimum thrust.**
  See item 14.

**Priority: high before phase 6**, low before then — this is a sanity check, not
the validation suite.

---

## 14. A design decision for you: which design-point strategy is the default

**Not a source question.** `core/constraints.py::select_design_point` implements
both and currently defaults to `min_thrust`. Flagged here because the choice
changes every answer the tool gives.

The build spec says the optimum is "min T/W at max W/S inside the feasible set",
which reads two ways:

* **`min_thrust`** (current default) — go to the bottom of the T/W envelope,
  breaking ties towards the larger wing loading. For the A320 case this lands at
  about 80 lbf/ft² against a real 132.
* **`max_wing_loading`** — take the largest feasible W/S and accept whatever
  thrust that needs. For the A320 case this lands at 129 lbf/ft² against a real
  132, hard against the approach-speed limit.

The real aircraft sits at its wing-loading limit. That is not a coincidence: for
a transport, wing weight and field length dominate, so the smallest wing that can
still land wins even though it costs thrust. For a fighter, sustained-turn
performance pushes the other way and `min_thrust` may well be right.

`tests/test_constraints.py::test_the_real_a320_sits_at_its_wing_loading_limit_not_at_minimum_thrust`
asserts both behaviours, so whichever way you decide, the evidence is in the
suite.

**Decision needed:** keep `min_thrust` as the default, switch to
`max_wing_loading`, or make the default depend on aircraft class. Phase 5 should
expose the choice in the UI either way, since the spec already asks for a
draggable manual override.

---

## 15. Korn airfoil technology factors — VERIFY

**Where:** `core/geometry.py::KORN_NACA_6_SERIES` (0.87) and
`KORN_SUPERCRITICAL` (0.95). **Tests:** `tests/test_geometry.py` (passing).

Implemented rather than stubbed, because they are a published pair of values
rather than a table, and both were confirmed against two independent secondary
sources. The Korn equation itself:

    M_dd = kappa_A/cos(L) - (t/c)/cos^2(L) - C_L/(10 cos^3(L))

**To verify:** the two factors, and that the sweep is the **quarter chord**
(the Oswald correlation in `core/aero.py` wants the *leading edge* — the two
differ by several degrees on a tapered wing, and W-ZERO keeps them as separate
fields precisely so they cannot be confused).

**Priority: medium.** The 0.08 difference between the two factors is worth about
5 degrees of sweep at transport conditions, so which one applies matters more
than the third decimal place of either.

---

## 16. Raymer Tables 6.3 and 6.4 — fuselage length and tail volumes

**Blocks:** nothing. Both are bypassable — `fuselage_geometry(length=...)` takes
a length directly, and `horizontal_tail(volume_coefficient=...)` takes the
coefficient directly. The tables only remove the need to supply them.

### Table 6.3 — fuselage length, L = a · W₀^C

| Class (enum member) | a | C | W₀ unit read | length unit read |
|---|---|---|---|---|
| `SAILPLANE_UNPOWERED` | | | | |
| `SAILPLANE_POWERED` | | | | |
| `HOMEBUILT_METAL_WOOD` | | | | |
| `HOMEBUILT_COMPOSITE` | | | | |
| `GA_SINGLE_ENGINE` | | | | |
| `GA_TWIN_ENGINE` | | | | |
| `AGRICULTURAL` | | | | |
| `TWIN_TURBOPROP` | | | | |
| `FLYING_BOAT` | | | | |
| `JET_TRAINER` | | | | |
| `JET_FIGHTER` | | | | |
| `MILITARY_CARGO_BOMBER` | | | | |
| `JET_TRANSPORT` | | | | |

Enter in `core/database.py::_FUSELAGE_LENGTH_TABLE`.

**This one is worse than Table 3.1.** Because C is fractional, `a` depends on
**two** units at once: the unit W₀ is expressed in *and* the unit the resulting
length comes out in. Read the English column and assume metres and the answer is
out by a factor of several. `FuselageLengthSpec` therefore treats a row missing
either unit as **not populated** and refuses it — there is no default for either.

### Table 6.4 — tail volume coefficients

Both dimensionless, so no unit trap here.

| Class (enum member) | c_HT | c_VT |
|---|---|---|
| `SAILPLANE_UNPOWERED` | | |
| `SAILPLANE_POWERED` | | |
| `HOMEBUILT_METAL_WOOD` | | |
| `HOMEBUILT_COMPOSITE` | | |
| `GA_SINGLE_ENGINE` | | |
| `GA_TWIN_ENGINE` | | |
| `AGRICULTURAL` | | |
| `TWIN_TURBOPROP` | | |
| `FLYING_BOAT` | | |
| `JET_TRAINER` | | |
| `JET_FIGHTER` | | |
| `MILITARY_CARGO_BOMBER` | | |
| `JET_TRANSPORT` | | |

Enter in `core/database.py::_TAIL_VOLUME_TABLE`.

Note which reference length each coefficient goes with — W-ZERO uses
S_HT = c_HT·MAC·S/L_HT (chord, because pitch scales with chord) and
S_VT = c_VT·b·S/L_VT (span, because yaw scales with span). Swapping them is an
eightfold error on a transport wing, and
`test_the_two_tails_use_genuinely_different_reference_lengths` guards it.

**Priority: medium.**

---

## 17. Landing gear angle limits — and a convention that needs checking

**Where:** `core/geometry.py::landing_gear_bounds` and `overturn_angle`. Both
angle limits are required arguments with no defaults.

### The values

Commonly quoted as about **15 degrees** tipback and **63 degrees** overturn.
Neither is sourced here. Record the values and the reference.

### The convention — read this before trusting the overturn number

The overturn angle is drawn differently in different references, and the
criterion flips with the drawing. W-ZERO computes:

    d   = (x_cg - x_nose)·(track/2) / hypot(wheelbase, track/2)
    psi = atan(h_cg / d)

with the criterion **psi must not exceed the limit**.

`atan(d/h_cg)` is equally defensible as a *definition* — it just runs the other
way, so the criterion would become a lower bound instead. The form above was
chosen because it makes a **narrow track fail**, which is the physically
meaningful direction; two tests pin that behaviour
(`test_a_transport_like_layout_sits_inside_the_usual_limit` and
`test_an_absurdly_narrow_track_fails_the_usual_limit`).

**What to do:** check the figure in your reference. If it defines the angle the
other way, invert the formula *and* flip the criterion — changing one without
the other silently reverses the check.

**Priority: medium.** The tipback bound is straightforward geometry and is
almost certainly right; the overturn convention is the part that needs eyes.

---

## 18. Wing kink, and what the A320 comparison does not model

**Not a source question** — a modelling limitation, recorded so it is not
mistaken for an error later.

`core/geometry.py` models a **straight-tapered** wing: one root chord, one tip
chord, one taper ratio. Real transports have a kinked trailing edge and a
wider-chord inboard panel. Against the published A320 the current model gives:

| quantity | model | published | delta |
|---|---|---|---|
| span | 33.95 m | 34.10 m | −0.4% |
| MAC | 4.06 m | 4.19 m | −3.1% |
| S_HT | 29.5 m² | ~31.0 m² | −5% |
| S_VT | 22.2 m² | ~21.5 m² | +3% |

The span agreement is nearly exact; the MAC is 3% low because a kinked wing
carries more area inboard than a straight taper does, which pushes the real MAC
up. Both tail areas were computed with **assumed** volume coefficients (1.0 and
0.09), so those two rows test the sizing relation, not the coefficients.

A cranked planform is a reasonable later enhancement — the three-view already
draws whatever planform it is given, so it would be a change in
`core/geometry.py` alone. Not needed for conceptual sizing.

**Priority: low.** Documented, not a defect.

---

## 19. Reference aircraft data for the validation suite

**Where:** `validation/aircraft.py`. **Report:** `python validation/run.py`.

19 of the reference figures are unverified. Each carries its own source string
and a `verified` flag, and the report counts them per row, so a conclusion
drawn from a weak row is visibly weak.

| aircraft | verified | still needed |
|---|---|---|
| Cessna 172S | MTOW, wing area, span, Vs0 (POH) | engine power |
| ATR 72-600 | MTOW, wing area, span | approach speed, MLW, shaft power |
| A320neo | none | all six |
| Gulfstream G650 | MTOW | wing area, span, approach speed, MLW, thrust |
| MQ-9 Reaper | MTOW, span | wing area (currently DERIVED), approach speed, MLW, power |

**Priority order.** The approach speeds and maximum landing weights matter most:
they drive the implied-C_Lmax check directly, and two of the five rows currently
turn on figures that are not solid. Type certificate data sheets and
manufacturer specifications are the sources to chase.

### One row is knowingly left wrong

The MQ-9 approach speed of 70 kt produces an implied C_Lmax of 3.68, which no
wing reaches. It has **not** been corrected, because there is no source for a
better figure yet and silently replacing it with a plausible one is exactly the
habit this file exists to prevent. It is flagged in its own source string and
analysed in `validation/README.md`.

The wing area on the same row **was** corrected, from 11.6 m² to a value derived
from the published span and aspect ratio, because there was independent evidence
for it. The distinction is the point: correct what you have evidence for, flag
what you do not.

---

## 20. What unblocks the most, in one place

Everything outstanding, ranked by how much it unlocks:

1. **Raymer Table 3.1** (item 4) — unblocks W₀ for every aircraft, the whole
   Tier-2 suite, and removes the SEVERE placeholder warning that currently sits
   on every result the interface shows. Nothing else comes close.
2. **The worked ASW example** (item 7) — the only check against an outside
   authority. `tests/test_raymer_example.py` activates itself when filled in.
3. **The takeoff parameter** (item 11) — turns the thrust floor into a real
   prediction and makes the takeoff constraint mean something.
4. **Approach speeds and MLW** (item 19) — firms up the two validation rows that
   currently rest on recalled figures.
5. Tables 3.2, 3.3, 6.3, 6.4, 12.3 (items 5, 6, 10, 16) — convenience presets.
   None of them block sizing; all are bypassable by passing values directly.
