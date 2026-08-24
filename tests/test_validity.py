"""Tests for `core.validity`, the extrapolation-warning machinery.

A warning is a record, not an exception, and the distinction is the whole design:
an extrapolated result is still the best answer available and the user should
see it -- labelled. Raising would hide the number; returning it silently would
launder a guess as a result. These tests pin that behaviour down.
"""

from __future__ import annotations

from core.validity import (
    Severity,
    ValidityWarning,
    WarningCollector,
    range_check,
)

SOURCE = "SYNTHETIC bound, for testing the machinery only."


# --- range_check -------------------------------------------------------------


def test_a_value_inside_the_range_produces_no_warning():
    assert (
        range_check(
            500.0,
            (100.0, 1000.0),
            code="test",
            quantity="W0",
            units="N",
            source=SOURCE,
        )
        is None
    )


def test_the_bounds_are_inclusive():
    for value in (100.0, 1000.0):
        assert (
            range_check(value, (100.0, 1000.0), code="test", quantity="W0", units="N")
            is None
        )


def test_an_unknown_range_produces_no_warning():
    """Not knowing a bound is not evidence of being inside it -- or outside it.

    Warning on every value when the range is unknown would train the user to
    ignore the panel, which is worse than saying nothing.
    """
    assert range_check(1.0e9, None, code="test", quantity="W0", units="N") is None


def test_just_above_the_upper_bound_is_a_caution():
    warning = range_check(
        1200.0, (100.0, 1000.0), code="w0_high", quantity="W0", units="N"
    )
    assert warning is not None
    assert warning.severity is Severity.CAUTION
    assert warning.code == "w0_high"
    assert "above the fitted upper bound" in warning.message


def test_far_above_the_upper_bound_is_severe():
    warning = range_check(
        5000.0, (100.0, 1000.0), code="w0_high", quantity="W0", units="N"
    )
    assert warning is not None
    assert warning.severity is Severity.SEVERE


def test_just_below_the_lower_bound_is_a_caution():
    warning = range_check(
        80.0, (100.0, 1000.0), code="w0_low", quantity="W0", units="N"
    )
    assert warning is not None
    assert warning.severity is Severity.CAUTION
    assert "below the fitted lower bound" in warning.message


def test_far_below_the_lower_bound_is_severe():
    warning = range_check(
        10.0, (100.0, 1000.0), code="w0_low", quantity="W0", units="N"
    )
    assert warning is not None
    assert warning.severity is Severity.SEVERE


def test_the_severe_threshold_is_tunable():
    bounds = (100.0, 1000.0)
    lenient = range_check(
        1900.0, bounds, code="c", quantity="W0", units="N", severe_factor=2.0
    )
    strict = range_check(
        1900.0, bounds, code="c", quantity="W0", units="N", severe_factor=1.5
    )

    assert lenient is not None and lenient.severity is Severity.CAUTION
    assert strict is not None and strict.severity is Severity.SEVERE


def test_the_message_quotes_the_value_and_the_bound():
    """A user cannot act on "out of range"; they can act on the two numbers."""
    warning = range_check(
        1200.0,
        (100.0, 1000.0),
        code="w0_high",
        quantity="W0 for the widget class",
        units="N",
        source=SOURCE,
    )
    assert warning is not None
    assert "1,200" in warning.message
    assert "1,000" in warning.message
    assert "W0 for the widget class" in warning.message
    assert warning.source == SOURCE


# --- the collector -----------------------------------------------------------


def test_a_fresh_collector_is_empty_and_has_no_worst_severity():
    collector = WarningCollector()
    assert collector.as_tuple() == ()
    assert collector.worst is None


def test_add_and_extend_accumulate_in_order():
    collector = WarningCollector()
    first = ValidityWarning(code="a", message="first")
    second = ValidityWarning(code="b", message="second")
    third = ValidityWarning(code="c", message="third")

    collector.add(first)
    collector.extend([second, third])

    assert collector.as_tuple() == (first, second, third)


def test_worst_reports_the_highest_severity_present():
    collector = WarningCollector()
    collector.extend(
        [
            ValidityWarning(code="a", message="x", severity=Severity.INFO),
            ValidityWarning(code="b", message="y", severity=Severity.SEVERE),
            ValidityWarning(code="c", message="z", severity=Severity.CAUTION),
        ]
    )
    assert collector.worst is Severity.SEVERE


def test_worst_ranks_caution_above_info():
    collector = WarningCollector()
    collector.extend(
        [
            ValidityWarning(code="a", message="x", severity=Severity.INFO),
            ValidityWarning(code="b", message="y", severity=Severity.CAUTION),
        ]
    )
    assert collector.worst is Severity.CAUTION


def test_as_tuple_freezes_a_snapshot():
    """A result must not change after the fact because the collector was reused."""
    collector = WarningCollector()
    collector.add(ValidityWarning(code="a", message="x"))
    snapshot = collector.as_tuple()

    collector.add(ValidityWarning(code="b", message="y"))

    assert len(snapshot) == 1
    assert len(collector.as_tuple()) == 2


# --- the record itself -------------------------------------------------------


def test_the_default_severity_is_caution():
    assert ValidityWarning(code="a", message="x").severity is Severity.CAUTION


def test_a_warning_renders_with_its_severity_prefixed():
    warning = ValidityWarning(code="a", message="mind the gap", severity=Severity.INFO)
    assert str(warning) == "[info] mind the gap"


def test_severity_values_are_stable_strings():
    """The UI keys off these, so they are part of the contract."""
    assert Severity.INFO.value == "info"
    assert Severity.CAUTION.value == "caution"
    assert Severity.SEVERE.value == "severe"
