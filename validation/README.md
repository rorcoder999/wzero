# Tier-2 validation — five real aircraft

Run it:

```bash
python validation/run.py
```

`--markdown` emits the table below in markdown.

---

## The headline: W₀ cannot be validated yet, and this suite says so

Raymer Table 3.1 is not entered, so `core.database.empty_weight_correlation`
raises for every aircraft class and **no reference aircraft can have its W₀
converged**. Every W₀ row below reads `BLOCKED: Table 3.1`.

That is deliberate. It would take five minutes to drop plausible-looking
coefficients in, get five numbers within 15%, and call it validated. It would
also be worthless, because the coefficients would have been chosen — directly or
by iteration — to produce that agreement. The whole point of a Tier-2 suite is
to be evidence, and evidence you tuned is not evidence.

So the suite validates the parts of the method that need no unsourced table, and
reports the rest as blocked. Entering Table 3.1 turns those rows on with no
change to `validation/run.py`.

## Results

| aircraft | W/S [lbf/ft²] | AR | implied C_Lmax | verdict | T/W pub | T/W floor | margin | W₀ | unverified |
|---|---|---|---|---|---|---|---|---|---|
| Cessna 172S Skyhawk | 14.7 | 7.5 | 1.88 | plausible | — | — | — | BLOCKED: Table 3.1 | 1 |
| ATR 72-600 | 77.2 | 12.0 | 2.93 | ABOVE BAND | — | — | — | BLOCKED: Table 3.1 | 3 |
| Airbus A320neo | 132.0 | 10.5 | 2.87 | plausible | 0.311 | 0.214 | +31% | BLOCKED: Table 3.1 | 6 |
| Gulfstream G650 | 77.6 | 7.7 | 2.05 | below band | 0.339 | 0.240 | +29% | BLOCKED: Table 3.1 | 5 |
| General Atomics MQ-9 Reaper | 48.2 | 20.0 | 3.68 | ABOVE BAND | — | — | — | BLOCKED: Table 3.1 | 4 |

---

## Why the wing-loading check runs backwards

The stall-limit path is

```
W/S = ½ ρ Vs² C_Lmax
```

Every term in it is published **except C_Lmax**, which no manufacturer quotes.
So "predicting" W/S would mean choosing a C_Lmax, computing W/S, and reporting
how well the choice worked — a test of the guess, dressed up as a test of the
method.

Instead the suite solves for the C_Lmax each aircraft **must** have for the
relation to reproduce its actual wing loading, and judges that against the band
its flap system can physically reach. Same equation, same evidence, but the
unknown sits where the unknown actually is. A value outside the band means
either the method is wrong or a reference figure is wrong, and both are worth
knowing.

`implied_clmax()` inverts `core.constraints.ApproachSpeed` rather than
re-deriving it — it evaluates the limit at C_Lmax = 1 and takes the ratio, since
W/S is linear in C_Lmax. The equation stays in `core/`, where it is tested.

### Cessna 172S — 1.88, plausible. The strongest row.

Band 1.6–2.1 for simple slotted flaps on an unswept wing. This is also the
aircraft with the most verified reference data: MTOW, wing area, span and Vs0
all come from the POH, and Vs0 is quoted at MTOW so the landing weight fraction
is 1.0 by definition rather than an assumption.

Nothing in this row is estimated except the band itself. It is the cleanest
evidence in the suite that the stall-limit path is right.

### A320neo — 2.87, plausible.

Band 2.5–3.1 for Fowler flaps plus slats. Consistent with the phase-3 finding
that the approach limit reproduces the published A320 wing loading to about 2%.

Six of its reference figures are unverified, so this row is weaker evidence than
the 172 despite agreeing just as well.

### Gulfstream G650 — 2.05, below the 2.2–2.8 band.

This one is a band problem, not a method problem. **The G650 has no
leading-edge slats.** A slatless swept wing with Fowler flaps sits nearer 2.0
than 2.4, so 2.05 is entirely reasonable and the band was set too generously for
this configuration.

The band has deliberately **not** been widened to make the row pass. Adjusting
the pass criterion after seeing the result is the same failure as tuning a
coefficient, even when the physical reasoning is sound. It is recorded here
instead, and `notes` on the aircraft already flagged the missing slats before
the run.

### ATR 72-600 — 2.93, marginally above the 2.2–2.9 band.

Six hundredths outside, on a row whose approach speed is unverified. A 113 kt
approach is at the low end for the type; a few knots more drops the implied
value inside the band immediately, because C_Lmax goes as 1/V².

This is not evidence of a problem with the method. It is evidence that an
unverified approach speed cannot support a conclusion at the two-decimal level —
which is itself the useful finding.

### MQ-9 Reaper — 3.68, well above the 1.4–2.0 band. **The check earned its keep here.**

The first run of this suite reported an implied C_Lmax of **6.42**, which is
physically impossible: no wing reaches it, with any flap system. That is not a
15% error to be explained; it is a signal that an input is wrong.

Working backwards found it. The wing area had been recorded as 11.6 m², which
against the published 20.12 m span implies an aspect ratio of 34.9. The
published figure is about **20:1**, giving a wing area near 20.2 m² — the
reference data was wrong by nearly a factor of two, and it was wrong in a way no
amount of staring at the number would have revealed.

With the area corrected the implied value drops to 3.68. Still above the band,
and the remaining discrepancy points the same way: at a 70 kt approach the
Reaper would need C_Lmax = 3.7, so the 70 kt figure is probably 20 kt low.
That figure has been **left uncorrected**, flagged in its source string, so the
discrepancy stays visible rather than being quietly tidied away.

**This is the most valuable row in the suite**, and it validates nothing about
the aerodynamics. What it demonstrates is that a physically-bounded check on a
derived quantity catches bad input data that a percentage-error comparison
would have swallowed. A 40% error in wing area would have shown up as "MQ-9:
40% off" in a conventional table, been shrugged at as a UAV outlier, and stayed
wrong.

---

## Installed thrust: both jets carry about 30% more than sea-level sizing demands

`thrust_floor()` evaluates cruise and the OEI second segment at the published
wing loading and takes the larger. It deliberately **omits the takeoff
constraint**, because the takeoff parameter comes off a balanced-field-length
chart that has not been entered — so the result is a floor, not a prediction.

| | published T/W | floor | margin |
|---|---|---|---|
| A320neo | 0.311 | 0.214 | +31% |
| G650 | 0.339 | 0.240 | +29% |

Both real aircraft sit about 30% above the floor, and consistently so. That
matches the phase-3 finding almost exactly (a 28% shortfall on the A320 from
the same two constraints), and the explanation is the same: **airline thrust is
not set at sea level on a standard day.** It is set by takeoff field length and
OEI climb at hot, high, heavy airfields, plus commercial margin for dispatch.
Phase 3 showed that moving the same OEI segment to 2,400 m and ISA+25 closes
most of the gap.

So this is not a 30% error in the method. It is the method being evaluated at
the wrong condition, and the consistency across two very different aircraft is
what makes that interpretation credible rather than convenient.

---

## The reference data is as much a source problem as the coefficients

**19 of the reference figures are still unverified.** Each carries its own
provenance in `validation/aircraft.py`, and the report counts them per row.

This matters more than it looks. A validation suite's credibility rests on its
reference data exactly as much as on the method being tested — agreement to 3%
against a half-remembered number is not evidence of anything, and the MQ-9 row
shows what happens when reference data goes unchecked. The rows with the most
verified data (the 172) are the ones worth quoting.

The verified figures came from web sources during this project and are marked as
secondary; the ones to chase from primary sources are type certificate data
sheets and manufacturer specifications, particularly the approach speeds and
maximum landing weights, which drive the C_Lmax check directly.

---

## What would strengthen this suite most, in order

1. **Raymer Table 3.1.** Unblocks W₀ for all five, which is the check the whole
   suite is named for. Everything else here is a substitute for it.
2. **Approach speeds and MLW from primary sources.** They drive the C_Lmax
   check, and two of the five rows currently turn on figures that are not solid.
3. **The takeoff parameter chart.** Turns the thrust floor into a real
   prediction instead of a lower bound.
4. **A hot-and-high sizing condition per aircraft.** Phase 3 showed this is
   where the thrust discrepancy lives; making it explicit per aircraft would
   turn the +30% observation into a proper comparison.

## What this suite does not test

- **W₀ convergence** — blocked, as above.
- **The prop branch of Breguet**, which is exercised by hand-worked values in
  `tests/test_mission.py` but not against a real aircraft here, because
  published fuel-fraction data for a specific mission is hard to come by.
- **Geometry against published dimensions.** Span from area and aspect ratio is
  circular (aspect ratio is *defined* as b²/S), and published MAC figures are
  not available for most of these types. `tests/test_geometry.py` checks MAC
  against its defining integral instead, which is a stronger check anyway.
