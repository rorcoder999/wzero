"""Tier-1 regression: the worked ASW example from Raymer, end to end.

STATUS: BLOCKED, awaiting values from a physical copy of the book.

This is the test that says the sizing loop is right. Reproducing a fully worked
textbook example -- not just the final W0, but every intermediate the book
prints -- is worth more than any amount of internal consistency checking,
because the book was worked by hand by someone who was not looking at this code.

How this file activates itself
------------------------------
Everything below is driven by the `EXAMPLE` worksheet. While any required field
is `None`, the whole module skips with a message naming what is missing. Fill
the worksheet in from the book and the tests run -- no decorators to remove, no
skips to delete, nothing to remember.

Fill in ONLY what the book prints. If the book does not state an intermediate,
leave it `None` and its assertion is skipped individually; do not back-fill it
from this implementation, which would make the test assert that the code agrees
with itself.

Tolerances
----------
`RELATIVE_TOLERANCE` is set to the rounding the book's own printed precision
allows, not to whatever makes the test pass. Raymer works the example to about
three significant figures and rounds intermediates as he goes, so the
accumulated slack by the end is a couple of percent. The build spec calls for
W0 within 2%.
"""

from __future__ import annotations

from dataclasses import dataclass, fields

import pytest

from core.mission import Mission, SizingContext
from core.weights import EmptyWeightCorrelation, converge_takeoff_weight

RELATIVE_TOLERANCE = 0.02
"""2% on W0, per the build spec. The book rounds intermediates as it goes."""

INTERMEDIATE_TOLERANCE = 0.03
"""3% on intermediates, which absorb more of the book's rounding than W0 does."""


@dataclass(frozen=True)
class RaymerASWExample:
    """The worked example, transcribed from the book.

    EVERY field must come from the printed page. Record the edition and page in
    `citation` so a future reader can check the transcription.

    Fields marked REQUIRED gate the whole module; fields marked OPTIONAL gate
    only their own assertion, so a partial transcription still buys you
    something.
    """

    citation: str = ""
    """REQUIRED. e.g. "Raymer, Aircraft Design 6th ed., Sec. 3.5, pp.XX-XX"."""

    # --- mission definition, as the book states it ---------------------------

    crew_and_payload_weight_n: float | None = None
    """REQUIRED. W_crew + W_payload, converted to newtons via core.units."""

    mission: Mission | None = None
    """REQUIRED. Build this from core.mission segments matching the book profile.

    The ASW profile in the book runs roughly: warmup and takeoff, climb, cruise
    out, loiter on station, cruise back, loiter, land -- but TRANSCRIBE IT, do
    not assume it. Ranges, loiter times, L/D and SFC for each leg all come from
    the worked example. Use the historical fractions the book gives for the
    short phases, passed explicitly:  Climb(fraction=<from Table 3.2>).
    """

    context: SizingContext | None = None
    """REQUIRED. Propulsion type and the SFC values the example uses, in SI.

    Convert with core.units rather than by hand:
        to_si(<book value>, "lbm/(lbf.hr)")  for a jet
        to_si(<book value>, "lbm/(hp.hr)")   for a prop
    """

    correlation: EmptyWeightCorrelation | None = None
    """REQUIRED. The Table 3.1 row the example uses.

    Be explicit about `reference_unit`: the example is worked in pounds, so if
    you read `a` from the English column, `reference_unit="lbf"`.
    """

    # --- printed intermediates, for assertion --------------------------------

    expected_w0_n: float | None = None
    """REQUIRED. The converged takeoff gross weight, in newtons."""

    expected_empty_weight_fraction: float | None = None
    """OPTIONAL. We/W0 at the converged W0."""

    expected_fuel_fraction: float | None = None
    """OPTIONAL. Wf/W0, including the 1.06 trapped-fuel allowance."""

    expected_mission_weight_fraction: float | None = None
    """OPTIONAL. Wx/W0, the product of the segment fractions."""

    expected_segment_fractions: tuple[tuple[str, float], ...] = ()
    """OPTIONAL. (label, W_out/W_in) per segment, in flight order.

    Labels must match the `label` on the segments in `mission`. The most
    valuable rows are the cruise and loiter legs: those are the Breguet forms,
    and a units error in the prop branch shows up here and nowhere else.
    """

    @property
    def missing_required(self) -> list[str]:
        """Names of the REQUIRED fields still unset."""
        required = (
            "citation",
            "crew_and_payload_weight_n",
            "mission",
            "context",
            "correlation",
            "expected_w0_n",
        )
        missing = []
        for name in required:
            value = getattr(self, name)
            if value is None or value == "":
                missing.append(name)
        return missing

    @property
    def is_populated(self) -> bool:
        """True once every REQUIRED field has been transcribed."""
        return not self.missing_required


# =============================================================================
#  TRANSCRIBE THE WORKED EXAMPLE HERE.
#
#  Example of what a filled-in worksheet looks like (values are placeholders,
#  NOT the real ones -- delete this comment block once the real one is entered):
#
#      EXAMPLE = RaymerASWExample(
#          citation="Raymer, Aircraft Design 6th ed., Sec. 3.5, pp.XX-XX",
#          crew_and_payload_weight_n=to_si(<lb from book>, "lbf"),
#          mission=Mission(segments=(
#              Warmup(fraction=<Table 3.2>),
#              Takeoff(fraction=<Table 3.2>),
#              Climb(fraction=<Table 3.2>),
#              Cruise(range=to_si(<nmi>, "nmi"), speed=..., lift_to_drag=...),
#              Loiter(endurance=<s>, lift_to_drag=...),
#              ...
#          )),
#          context=SizingContext(
#              propulsion=Propulsion.JET,
#              tsfc=to_si(<lb/lbf/hr from book>, "lbm/(lbf.hr)"),
#          ),
#          correlation=EmptyWeightCorrelation(
#              a=<Table 3.1>, c=<Table 3.1>, reference_unit="lbf",
#              source="Raymer, Aircraft Design 6th ed., Table 3.1, p.XX",
#          ),
#          expected_w0_n=to_si(<lb from book>, "lbf"),
#      )
# =============================================================================

EXAMPLE = RaymerASWExample()


pytestmark = pytest.mark.skipif(
    not EXAMPLE.is_populated,
    reason=(
        "NEEDS SOURCE: the Raymer worked example has not been transcribed. "
        "Missing: " + ", ".join(EXAMPLE.missing_required) + ". "
        "Fill in EXAMPLE in tests/test_raymer_example.py from a physical copy "
        "of the book -- see tests/TODO_SOURCES.md item 7."
    ),
)


def _converge():
    """Run the example through the full pipeline."""
    assert EXAMPLE.mission is not None
    assert EXAMPLE.context is not None
    assert EXAMPLE.correlation is not None
    assert EXAMPLE.crew_and_payload_weight_n is not None

    return converge_takeoff_weight(
        fixed_weight=EXAMPLE.crew_and_payload_weight_n,
        mission=EXAMPLE.mission,
        correlation=EXAMPLE.correlation,
        state=EXAMPLE.context,
        tolerance=1.0e-9,
        max_iterations=200,
    )


# --- the headline result -----------------------------------------------------


def test_converged_takeoff_weight_matches_the_book():
    """W0 within 2% of the printed value. The build spec calls this the gate."""
    result = _converge()
    assert result.takeoff_weight == pytest.approx(
        EXAMPLE.expected_w0_n, rel=RELATIVE_TOLERANCE
    )


# --- the intermediates -------------------------------------------------------


def test_empty_weight_fraction_matches_the_book():
    if EXAMPLE.expected_empty_weight_fraction is None:
        pytest.skip("book value not transcribed for We/W0")
    result = _converge()
    assert result.empty_weight_fraction == pytest.approx(
        EXAMPLE.expected_empty_weight_fraction, rel=INTERMEDIATE_TOLERANCE
    )


def test_fuel_fraction_matches_the_book():
    if EXAMPLE.expected_fuel_fraction is None:
        pytest.skip("book value not transcribed for Wf/W0")
    result = _converge()
    assert result.fuel_weight_fraction == pytest.approx(
        EXAMPLE.expected_fuel_fraction, rel=INTERMEDIATE_TOLERANCE
    )


def test_mission_weight_fraction_matches_the_book():
    if EXAMPLE.expected_mission_weight_fraction is None:
        pytest.skip("book value not transcribed for Wx/W0")
    result = _converge()
    assert result.mission.mission_weight_fraction == pytest.approx(
        EXAMPLE.expected_mission_weight_fraction, rel=INTERMEDIATE_TOLERANCE
    )


def test_every_transcribed_segment_fraction_matches_the_book():
    """Per-segment, which is where a Breguet units error actually shows up.

    A wrong prop cruise form can still land W0 in the right place if the error
    is small; it cannot get every leg right.
    """
    if not EXAMPLE.expected_segment_fractions:
        pytest.skip("no per-segment book values transcribed")

    result = _converge()
    computed = {
        record.label: record.weight_fraction for record in result.mission.segments
    }

    for label, expected in EXAMPLE.expected_segment_fractions:
        assert label in computed, (
            f"No segment labelled {label!r} in the mission. Segment labels "
            f"present: {sorted(computed)}"
        )
        assert computed[label] == pytest.approx(expected, rel=INTERMEDIATE_TOLERANCE), (
            f"segment {label!r}"
        )


# --- sanity on the transcription itself --------------------------------------


def test_the_worksheet_records_its_citation():
    """A transcribed number with no page reference is not a source."""
    assert EXAMPLE.citation
    assert "Raymer" in EXAMPLE.citation


def test_the_correlation_records_where_its_coefficients_came_from():
    assert EXAMPLE.correlation is not None
    assert EXAMPLE.correlation.source, (
        "EmptyWeightCorrelation.source is empty. CLAUDE.md rule 2: every "
        "empirical constant carries its table, edition and page."
    )


def test_the_result_closes():
    """Empty + fuel + payload = W0, on the real example as well as synthetic ones."""
    assert _converge().check_closure()


def test_the_worksheet_has_no_unset_optional_fields_silently_ignored():
    """Report what is still untranscribed, so a partial fill-in is visible."""
    unset = [
        f.name
        for f in fields(EXAMPLE)
        if f.name.startswith("expected_") and getattr(EXAMPLE, f.name) in (None, ())
    ]
    if unset:
        pytest.skip("intermediates not yet transcribed: " + ", ".join(unset))
