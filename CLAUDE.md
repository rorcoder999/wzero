# W-ZERO — project context

## What this is
A preliminary (conceptual-phase) aircraft sizing suite. Given a mission spec and an
aircraft class, it converges takeoff gross weight W0, runs a T/W–W/S constraint
analysis, selects a design point, and produces first-cut geometry with a three-view.

## Non-negotiable rules
1. **All engineering lives in `core/` as pure Python.** No UI imports, no I/O, no
   globals. Every public function takes explicit arguments and returns values.
   The UI is a consumer of `core/`, never a place where an equation lives.
2. **Every empirical constant carries its source in a docstring**: textbook,
   edition, table number, page. Format:
   `# Raymer, Aircraft Design 6th ed., Table 3.1, p.XX`
   If you do not have a verified source for a constant, DO NOT invent a plausible
   value. Insert `raise NotImplementedError` with a TODO naming exactly which
   table is needed, and tell me so I can type it in from my copy.
3. **Units are explicit.** Core works internally in SI. Every function signature
   documents units. Conversion happens only at the boundary. Any function mixing
   unit systems internally is a bug.
4. **Every equation gets a test before it gets a caller.** Tests assert against
   hand-worked values or textbook examples, not against the implementation's own
   output.
5. **Fail loudly.** Non-convergence, out-of-range correlations, negative
   denominators -> raise a domain-specific exception with a readable message.
   Never return NaN silently.

## Validity guards
The empty-weight and fuselage correlations are regressions over historical
aircraft. When inputs fall outside the fitted range (AR > 25, W0 outside the
class's historical band, unconventional configuration), the result must carry a
warning that propagates to the UI.

## Stack
Python 3.11+ · numpy · pytest · matplotlib (dev plots only) · Pyodide + vanilla
JS/SVG for the web layer. No heavy frontend framework.

## Testing
`pytest -q` must pass before any phase is considered done. Coverage of `core/`
should stay above 90%.

## Test-value provenance (extension of rule 4)
A test that asserts against a number this codebase produced is worthless. Every
reference value in `tests/` must carry, in a comment on or above the assertion:
  - the source (standard / textbook / published table), and
  - the precision that source is printed to.
Tolerances are set by the *source's* rounding, not by what makes the test pass.
If a reference value cannot be verified, the test is marked
`@pytest.mark.skip(reason="NEEDS SOURCE: ...")` and listed in `tests/TODO_SOURCES.md`.
Never soften a tolerance to make a failing assertion pass.

## Stubbed-table pattern (established in phase 2)

When an empirical table cannot be sourced yet, do not block the work around it.
Split the module so the *machinery* is complete and tested and only the numbers
are missing:

1. The computation takes the coefficient as an explicit argument. It never
   reaches for a default. `core/mission.py` has no historical fractions in it at
   all -- `Climb(fraction=...)` is required -- precisely so an unsourced value
   cannot become the path of least resistance.
2. `core/database.py` holds the table, stubbed, and its accessor raises
   `MissingCoefficientError` naming the table, the edition and what to do next.
3. Tests cover the machinery with SYNTHETIC coefficients, chosen for legibility
   (round numbers, closed-form fixed points) and labelled as synthetic in the
   module docstring so they can never be mistaken for real values.
4. The assembly path is tested by monkeypatching one synthetic row in, proving
   that entering the real values is the only remaining step.
5. `tests/TODO_SOURCES.md` carries a worksheet: the exact table, a blank grid,
   and the specific trap to avoid when reading it.

## Build phase status
- [x] Phase 1 — scaffold, ISA atmosphere, units, pytest
- [x] Phase 2 — weights + mission fuel + convergence loop (machinery complete; Raymer tables outstanding, see tests/TODO_SOURCES.md)
- [x] Phase 3 — drag polar + constraint curves (Oswald correlations verified; TOP and C_fe outstanding)
- [x] Phase 4 — geometry + SVG three-view (Korn factors verified; Tables 6.3/6.4 and the gear angle limits outstanding)
- [x] Phase 5 — Pyodide bridge + web UI (core/api.py facade; web/ runs core/ unmodified)
- [x] Phase 6 — Tier-2 validation, warnings, export, deploy (W0 validation BLOCKED on Table 3.1; see validation/README.md)

Do not start work on a phase before the previous one is green.

## Validation discipline (established in phase 6)

`validation/` checks the method against real aircraft. Three rules hold there,
and they are the difference between evidence and decoration:

1. **Never tune a coefficient, a band, or a tolerance after seeing a result.**
   Adjusting the pass criterion is the same failure as adjusting the input, even
   when the physical reasoning for the adjustment is sound. Write it up instead.
   `validation/README.md` does exactly this for the G650 C_Lmax band.
2. **Reference data carries its own provenance.** Every figure in
   `validation/aircraft.py` is a `Reference` with a source and a `verified`
   flag, and the report counts unverified fields per row. A validation suite is
   only as good as what it validates against -- agreement to 3% with a
   half-remembered number is not evidence.
3. **Prefer a physically-bounded check on a derived quantity to a percentage
   error.** The wing-loading check is framed as "what C_Lmax must this aircraft
   have?" rather than "how close is our W/S?", because C_Lmax has hard physical
   bounds and a percentage error does not. That framing is what caught a
   reference wing area that was wrong by a factor of 1.7 -- a conventional
   delta table would have reported it as "40% off" and invited a shrug.

## Web layer (phase 5)

`web/` is a consumer of `core/`, exactly as rule 1 requires. The chain is:

    web/app.js  ->  core/api.py  ->  the rest of core/

`core/api.py` is a facade: plain dict in, plain dict out, no JSON and no I/O.
Two things about it are deliberate and should not be "tidied":

1. **It converts exceptions to records.** Everywhere else a bad input raises;
   at this boundary the caller is a person typing into a form, so `size()`
   returns `{"ok": False, "error": {...}}` carrying the same message. Raising
   here would take the whole interface down.
2. **It builds the traceability strings.** Equations shown to the user are
   engineering, so they are assembled in `_provenance_block()` rather than in
   JavaScript. If the displayed formula could drift from the executed one, the
   traceability panel would be worse than nothing.

`web/app.js` contains no physical constants and no equations. It asks
`core.api.to_display` for conversion factors rather than writing any down.
Keep it that way.

To run it: double-click `start.bat`, or serve the repo root yourself and open
`/web/index.html`. `.claude/launch.json` does the same for the dev preview.
Pyodide needs a real HTTP origin, so `file://` will not work.
`start.bat` needs no dependencies -- it only serves static files, and picks a
free port from 8123 upwards by probing with netstat.
Phase 6 must copy `core/` next to `index.html` for the Pages deploy -- `app.js`
probes both layouts.

## Environment notes (this machine)
- Windows, Python 3.14, no `make` on PATH. `Makefile` is the canonical task list;
  `tasks.ps1` mirrors it for PowerShell. Both call the same commands.
- Project venv lives at `.venv/`. Tests run via `.venv/Scripts/python -m pytest`.
- `pythonpath = ["."]` is set in `pyproject.toml`, so `core` imports without an
  editable install. Keep it that way — Pyodide will load `core/` as a plain
  package too.
