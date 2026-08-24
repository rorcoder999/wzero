"""Tests for `core.database`, the coefficient tables.

Every value in that module is currently a stub, so there is nothing numeric to
assert. What CAN be tested, and matters just as much, is the stub contract:

  - a missing coefficient raises rather than returning a plausible default
  - the error names the exact table the value must be read from
  - `missing_coefficients()` reports the truth, so the phase-6 UI can tell the
    user why a feature is unavailable instead of failing mysteriously
  - the assembly path works, so entering the values is all that is needed

The last one is tested by injecting a clearly-labelled synthetic row. That
proves the wiring without putting an unsourced number anywhere near the module
under test.
"""

from __future__ import annotations

import pytest

from core.database import (
    AircraftClass,
    AircraftClassSpec,
    AirframeType,
    EngineType,
    FuselageLengthSpec,
    MissionFractionKind,
    SfcSpec,
    TailVolumeSpec,
    empty_weight_correlation,
    equivalent_skin_friction,
    fuselage_length,
    historical_fraction,
    missing_coefficients,
    tail_volume_coefficients,
    typical_sfc,
)
from core.exceptions import MissingCoefficientError
from core.mission import Propulsion
from core.weights import COMPOSITE_STRUCTURE_FACTOR, K_VARIABLE_SWEEP

# --- the stub contract -------------------------------------------------------


@pytest.mark.parametrize("aircraft_class", list(AircraftClass))
def test_every_empty_weight_row_is_stubbed_and_says_so(aircraft_class):
    """CLAUDE.md rule 2: no invented coefficients, and no silent defaults."""
    with pytest.raises(MissingCoefficientError) as excinfo:
        empty_weight_correlation(aircraft_class)

    message = str(excinfo.value)
    assert "Table 3.1" in message
    assert aircraft_class.value in message


@pytest.mark.parametrize("kind", list(MissionFractionKind))
def test_every_historical_fraction_is_stubbed_and_says_so(kind):
    with pytest.raises(MissingCoefficientError) as excinfo:
        historical_fraction(kind)

    assert "Table 3.2" in str(excinfo.value)


@pytest.mark.parametrize("engine", list(EngineType))
def test_every_sfc_entry_is_stubbed_and_says_so(engine):
    with pytest.raises(MissingCoefficientError) as excinfo:
        typical_sfc(engine)

    assert "Table 3.3" in str(excinfo.value)


def test_the_empty_weight_error_names_the_unit_ambiguity():
    """The book prints metric and English columns and they are not interchangeable.

    Whoever types these in has to be told, at the moment they need to know, that
    picking the wrong column is a silent 20% error.
    """
    with pytest.raises(MissingCoefficientError) as excinfo:
        empty_weight_correlation(AircraftClass.JET_TRANSPORT)

    message = str(excinfo.value)
    assert "lbf" in message and "N" in message
    assert "TODO_SOURCES" in message


def test_the_historical_fraction_error_offers_the_way_forward():
    """A blocked user should be told how to proceed, not just that they cannot."""
    with pytest.raises(MissingCoefficientError) as excinfo:
        historical_fraction(MissionFractionKind.CLIMB)

    message = str(excinfo.value)
    assert "pass the fraction explicitly" in message
    assert "Climb(fraction=" in message


def test_the_sfc_error_points_at_the_unit_conversion():
    """The book prints lb/(lbf*hr) and lb/(hp*hr); hand-converting is the trap."""
    with pytest.raises(MissingCoefficientError) as excinfo:
        typical_sfc(EngineType.TURBOPROP)

    message = str(excinfo.value)
    assert "lbm/(hp.hr)" in message or "lbm/(lbf.hr)" in message
    assert "core.units" in message


def test_missing_coefficient_error_is_catchable_as_not_implemented():
    """Dual inheritance, so either contract works for a caller."""
    with pytest.raises(NotImplementedError):
        empty_weight_correlation(AircraftClass.GA_SINGLE_ENGINE)


# --- the outstanding-work report ---------------------------------------------


def test_missing_coefficients_reports_all_three_tables():
    outstanding = missing_coefficients()

    keys = " ".join(outstanding)
    assert "Table 3.1" in keys
    assert "Table 3.2" in keys
    assert "Table 3.3" in keys


def test_missing_coefficients_lists_every_class_while_the_table_is_empty():
    outstanding = missing_coefficients()
    rows = next(v for k, v in outstanding.items() if "3.1" in k)

    assert set(rows) == {member.value for member in AircraftClass}


def test_missing_coefficients_lists_every_mission_phase():
    outstanding = missing_coefficients()
    rows = next(v for k, v in outstanding.items() if "3.2" in k)

    assert set(rows) == {kind.value for kind in MissionFractionKind}


# --- the assembly path, exercised with an injected synthetic row -------------


def test_a_populated_row_builds_a_usable_correlation(monkeypatch):
    """Prove the wiring, so that entering the real values is all that is left.

    The injected row is SYNTHETIC and is labelled as such. It never touches
    core/database.py itself -- monkeypatch reverts it after the test.
    """
    from core import database

    synthetic = AircraftClassSpec(
        a=1.0,
        c=-0.1,
        reference_unit="lbf",
        valid_w0_range=(1.0e5, 1.0e7),
        source="SYNTHETIC -- injected by tests/test_database.py, not a real row.",
    )
    monkeypatch.setitem(
        database._EMPTY_WEIGHT_TABLE, AircraftClass.JET_TRANSPORT, synthetic
    )

    correlation = empty_weight_correlation(AircraftClass.JET_TRANSPORT)

    assert correlation.a == 1.0
    assert correlation.c == -0.1
    assert correlation.reference_unit == "lbf"
    assert correlation.valid_w0_range == (1.0e5, 1.0e7)
    assert correlation.label == AircraftClass.JET_TRANSPORT.value
    assert "SYNTHETIC" in correlation.source
    assert correlation.fraction(1.0e6) > 0.0


def test_the_variable_sweep_and_composite_flags_reach_the_correlation(monkeypatch):
    from core import database

    monkeypatch.setitem(
        database._EMPTY_WEIGHT_TABLE,
        AircraftClass.JET_FIGHTER,
        AircraftClassSpec(a=1.0, c=-0.1, reference_unit="lbf", source="SYNTHETIC"),
    )

    swing_wing = empty_weight_correlation(
        AircraftClass.JET_FIGHTER, variable_sweep=True, composite_structure=True
    )

    assert swing_wing.k_vs == K_VARIABLE_SWEEP
    assert swing_wing.material_factor == COMPOSITE_STRUCTURE_FACTOR


def test_missing_coefficients_shrinks_as_rows_are_entered(monkeypatch):
    """The report must reflect reality, or the UI will lie to the user."""
    from core import database

    before = next(v for k, v in missing_coefficients().items() if "3.1" in k)

    monkeypatch.setitem(
        database._EMPTY_WEIGHT_TABLE,
        AircraftClass.JET_TRANSPORT,
        AircraftClassSpec(a=1.0, c=-0.1, reference_unit="lbf", source="SYNTHETIC"),
    )

    after = next(v for k, v in missing_coefficients().items() if "3.1" in k)

    assert len(after) == len(before) - 1
    assert AircraftClass.JET_TRANSPORT.value not in after


def test_a_row_missing_only_its_unit_is_still_treated_as_incomplete():
    """`reference_unit` is not optional. A row without it is not usable.

    Guards the most dangerous possible half-entry: coefficients typed in, unit
    forgotten, correlation silently applying a pounds-fitted `a` to newtons.
    """
    assert not AircraftClassSpec(a=1.0, c=-0.1).is_populated
    assert not AircraftClassSpec(a=1.0, reference_unit="lbf").is_populated
    assert not AircraftClassSpec(c=-0.1, reference_unit="lbf").is_populated
    assert AircraftClassSpec(a=1.0, c=-0.1, reference_unit="lbf").is_populated


def test_an_sfc_row_needs_both_cruise_and_loiter():
    assert not SfcSpec(cruise=1.0e-4).is_populated
    assert not SfcSpec(loiter=1.0e-4).is_populated
    assert SfcSpec(cruise=1.0e-4, loiter=0.8e-4).is_populated


# --- structural, non-empirical content ---------------------------------------


def test_prop_classes_map_to_the_prop_breguet_form():
    """Structural, not empirical: which equation a class normally uses."""
    assert AircraftClass.GA_SINGLE_ENGINE.propulsion is Propulsion.PROP
    assert AircraftClass.TWIN_TURBOPROP.propulsion is Propulsion.PROP
    assert AircraftClass.AGRICULTURAL.propulsion is Propulsion.PROP


def test_jet_classes_map_to_the_jet_breguet_form():
    assert AircraftClass.JET_TRANSPORT.propulsion is Propulsion.JET
    assert AircraftClass.JET_FIGHTER.propulsion is Propulsion.JET
    assert AircraftClass.MILITARY_CARGO_BOMBER.propulsion is Propulsion.JET


def test_every_class_maps_to_exactly_one_propulsion_type():
    for member in AircraftClass:
        assert member.propulsion in (Propulsion.JET, Propulsion.PROP)


def test_class_labels_are_unique():
    labels = [member.value for member in AircraftClass]
    assert len(labels) == len(set(labels))


def test_a_populated_historical_fraction_is_returned(monkeypatch):
    """The other half of the wiring proof: entering a value makes it available."""
    from core import database

    monkeypatch.setitem(database._HISTORICAL_FRACTIONS, MissionFractionKind.CLIMB, 0.98)
    assert historical_fraction(MissionFractionKind.CLIMB) == 0.98

    # The other phases are untouched and still refuse.
    with pytest.raises(MissingCoefficientError):
        historical_fraction(MissionFractionKind.LANDING)


def test_a_populated_sfc_row_is_returned(monkeypatch):
    from core import database

    synthetic = SfcSpec(
        cruise=1.5e-4,
        loiter=1.2e-4,
        source="SYNTHETIC -- injected by tests/test_database.py.",
    )
    monkeypatch.setitem(database._SFC_TABLE, EngineType.HIGH_BYPASS_TURBOFAN, synthetic)

    assert typical_sfc(EngineType.HIGH_BYPASS_TURBOFAN) is synthetic
    with pytest.raises(MissingCoefficientError):
        typical_sfc(EngineType.PURE_TURBOJET)


# --- Table 12.3: equivalent skin friction ------------------------------------


@pytest.mark.parametrize("airframe", list(AirframeType))
def test_every_skin_friction_row_is_stubbed_and_says_so(airframe):
    with pytest.raises(MissingCoefficientError) as excinfo:
        equivalent_skin_friction(airframe)

    message = str(excinfo.value)
    assert "Table 12.3" in message
    assert airframe.value in message


def test_the_skin_friction_error_offers_the_cd0_override_as_a_way_forward():
    """C_fe being missing must not block a drag polar -- cd0 can be passed direct."""
    with pytest.raises(MissingCoefficientError) as excinfo:
        equivalent_skin_friction(AirframeType.BOMBER_CIVIL_TRANSPORT)
    assert "cd0=" in str(excinfo.value)


def test_a_populated_skin_friction_row_is_returned(monkeypatch):
    from core import database

    monkeypatch.setitem(
        database._SKIN_FRICTION_TABLE, AirframeType.LIGHT_AIRCRAFT_TWIN, 0.0045
    )
    assert equivalent_skin_friction(AirframeType.LIGHT_AIRCRAFT_TWIN) == 0.0045

    with pytest.raises(MissingCoefficientError):
        equivalent_skin_friction(AirframeType.NAVY_FIGHTER)


def test_missing_coefficients_reports_the_skin_friction_table():
    outstanding = missing_coefficients()
    rows = next(v for k, v in outstanding.items() if "12.3" in k)
    assert set(rows) == {member.value for member in AirframeType}


# --- Tables 6.3 and 6.4: phase-4 geometry coefficients -----------------------


@pytest.mark.parametrize("aircraft_class", list(AircraftClass))
def test_every_fuselage_length_row_is_stubbed_and_says_so(aircraft_class):
    with pytest.raises(MissingCoefficientError) as excinfo:
        fuselage_length(aircraft_class, 7.7e5)

    message = str(excinfo.value)
    assert "Table 6.3" in message
    assert aircraft_class.value in message


def test_the_fuselage_length_error_names_the_double_unit_trap():
    """`a` depends on BOTH the weight unit and the length unit, because C is
    fractional. Worse than Table 3.1, and the message has to say so.
    """
    with pytest.raises(MissingCoefficientError) as excinfo:
        fuselage_length(AircraftClass.JET_TRANSPORT, 7.7e5)

    message = str(excinfo.value)
    assert "weight unit" in message and "length unit" in message
    assert "depends on both" in message
    assert "fuselage_geometry(length=" in message


@pytest.mark.parametrize("aircraft_class", list(AircraftClass))
def test_every_tail_volume_row_is_stubbed_and_says_so(aircraft_class):
    with pytest.raises(MissingCoefficientError) as excinfo:
        tail_volume_coefficients(aircraft_class)

    message = str(excinfo.value)
    assert "Table 6.4" in message
    assert aircraft_class.value in message


def test_a_populated_fuselage_row_converts_through_both_units(monkeypatch):
    """The wiring proof, and the unit round trip that makes it dangerous.

    A synthetic row fitted in POUNDS giving FEET must come back in metres.
    Computed here from first principles rather than from the module.
    """
    from core import database
    from core.units import convert

    monkeypatch.setitem(
        database._FUSELAGE_LENGTH_TABLE,
        AircraftClass.JET_TRANSPORT,
        FuselageLengthSpec(
            a=0.67,
            c=0.43,
            weight_unit="lbf",
            length_unit="ft",
            source="SYNTHETIC -- injected by tests, not a real row.",
        ),
    )

    w0_newtons = 7.7e5
    w0_pounds = convert(w0_newtons, "N", "lbf")
    expected_metres = convert(0.67 * w0_pounds**0.43, "ft", "m")

    assert fuselage_length(AircraftClass.JET_TRANSPORT, w0_newtons) == pytest.approx(
        expected_metres, rel=1e-12
    )


def test_a_fuselage_row_fitted_in_different_units_gives_a_different_answer():
    """The trap itself: same a and C, different columns, different aircraft."""
    from core.units import convert

    w0 = 7.7e5
    in_pounds_feet = convert(0.67 * convert(w0, "N", "lbf") ** 0.43, "ft", "m")
    in_newtons_metres = 0.67 * w0**0.43

    assert in_pounds_feet != pytest.approx(in_newtons_metres, rel=0.05)


def test_a_fuselage_row_missing_either_unit_is_incomplete():
    assert not FuselageLengthSpec(a=0.67, c=0.43, weight_unit="lbf").is_populated
    assert not FuselageLengthSpec(a=0.67, c=0.43, length_unit="ft").is_populated
    assert FuselageLengthSpec(
        a=0.67, c=0.43, weight_unit="lbf", length_unit="ft"
    ).is_populated


def test_a_populated_tail_volume_row_is_returned(monkeypatch):
    from core import database

    synthetic = TailVolumeSpec(horizontal=1.0, vertical=0.09, source="SYNTHETIC")
    monkeypatch.setitem(
        database._TAIL_VOLUME_TABLE, AircraftClass.JET_TRANSPORT, synthetic
    )

    assert tail_volume_coefficients(AircraftClass.JET_TRANSPORT) is synthetic
    with pytest.raises(MissingCoefficientError):
        tail_volume_coefficients(AircraftClass.JET_FIGHTER)


def test_a_tail_volume_row_needs_both_coefficients():
    assert not TailVolumeSpec(horizontal=1.0).is_populated
    assert not TailVolumeSpec(vertical=0.09).is_populated
    assert TailVolumeSpec(horizontal=1.0, vertical=0.09).is_populated


def test_missing_coefficients_reports_all_six_tables():
    keys = " ".join(missing_coefficients())
    for table in ("3.1", "3.2", "3.3", "6.3", "6.4", "12.3"):
        assert f"Table {table}" in keys
