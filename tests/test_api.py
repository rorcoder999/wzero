"""Tests for `core.api`, the facade the web layer calls.

Two things matter here and nothing else does.

**The contract.** The UI is written against this dict shape, so the shape is
the API. A silently renamed key breaks the interface at runtime with no
traceback worth reading, so the keys are asserted explicitly.

**The error boundary.** Everywhere else in `core/` a bad input raises; here it
must come back as `{"ok": False, ...}` instead, because the caller is a person
typing into a form rather than a caller that can fix its own bug. These tests
pin that inversion down, including that nothing is swallowed -- the message
carried by the exception has to survive into the record.
"""

from __future__ import annotations

import copy
import json
import math

import pytest

from core.api import (
    SPEC_VERSION,
    STORAGE_UNITS,
    default_spec,
    missing_tables,
    self_check,
    size,
    to_display,
    unit_table,
)


@pytest.fixture
def spec():
    """A fresh default spec per test, so mutation cannot leak between them."""
    return default_spec()


@pytest.fixture(scope="module")
def result():
    """One successful run, shared by the read-only shape tests."""
    out = size(default_spec())
    assert out["ok"], out.get("error")
    return out


# --- the default runs --------------------------------------------------------


def test_the_default_spec_produces_a_result(result):
    assert result["ok"] is True


def test_the_default_spec_is_json_round_trippable(spec):
    """It is exported and imported as JSON, so it must survive the trip."""
    assert json.loads(json.dumps(spec)) == spec


def test_the_result_is_json_serialisable(result):
    """No numpy scalars, no dataclasses -- the bridge does json.dumps on this.

    A stray numpy float64 raises at `json.dumps` and takes the whole UI down,
    so it is worth an explicit test rather than trusting the flattening.
    """
    assert json.loads(json.dumps(result))["ok"] is True


def test_the_default_design_is_internally_coherent(result):
    """A demonstration design that draws as nonsense is worse than none.

    The three-view is generated from these numbers, so a fuselage twice the
    span or a wing running off the tail shows up immediately as a bad drawing.
    """
    geometry = result["geometry"]
    ratio = geometry["span_m"] / geometry["fuselage_length_m"]
    assert 0.7 < ratio < 1.5, f"span/fuselage = {ratio:.2f} is not an aircraft"
    assert geometry["wing_area_m2"] > 0.0
    assert geometry["root_chord_m"] > geometry["tip_chord_m"]


# --- the contract the UI is written against ----------------------------------


@pytest.mark.parametrize(
    "key",
    [
        "ok",
        "name",
        "weights",
        "mission",
        "diagram",
        "design_point",
        "geometry",
        "warnings",
        "provenance",
        "missing_tables",
    ],
)
def test_the_top_level_keys_are_present(result, key):
    assert key in result


@pytest.mark.parametrize(
    "key",
    [
        "w0_n",
        "empty_n",
        "fuel_n",
        "fixed_n",
        "empty_fraction",
        "fuel_fraction",
        "iterations",
        "closure_residual",
        "tolerance",
    ],
)
def test_the_weight_keys_are_present(result, key):
    assert key in result["weights"]


@pytest.mark.parametrize(
    "key",
    [
        "wing_area_m2",
        "span_m",
        "mac_m",
        "y_mac_m",
        "sweep_quarter_chord_deg",
        "fuselage_length_m",
        "horizontal_tail_area_m2",
        "vertical_tail_area_m2",
        "threeview_svg",
    ],
)
def test_the_geometry_keys_are_present(result, key):
    assert key in result["geometry"]


def test_the_diagram_arrays_are_all_the_same_length(result):
    """The plot zips these together; a mismatch draws a silently wrong curve."""
    diagram = result["diagram"]
    n = len(diagram["wing_loadings_pa"])
    assert n > 100
    assert len(diagram["boundary"]) == n
    assert len(diagram["binding"]) == n
    for curve in diagram["curves"]:
        assert len(curve["values"]) == n, curve["name"]


def test_every_constraint_appears_as_a_curve(spec):
    out = size(spec)
    names = [curve["name"] for curve in out["diagram"]["curves"]]
    assert names == [entry["name"] for entry in spec["constraints"]]


def test_the_boundary_is_the_maximum_of_the_curves(result):
    """Recomputed here from the flattened arrays, not taken on trust."""
    diagram = result["diagram"]
    for i in range(0, len(diagram["boundary"]), 37):
        highest = max(curve["values"][i] for curve in diagram["curves"])
        assert diagram["boundary"][i] == pytest.approx(highest, rel=1e-9)


def test_the_three_view_is_an_svg_document(result):
    svg = result["geometry"]["threeview_svg"]
    assert svg.startswith("<svg ")
    assert svg.endswith("</svg>")


# --- the design point --------------------------------------------------------


def test_the_design_point_defaults_to_the_wing_loading_limit(result):
    """The approved default: `max_wing_loading`, which reproduced the A320.

    See TODO_SOURCES item 14 for the evidence behind that choice.
    """
    assert result["design_point"]["placement"] == "max_wing_loading"
    assert result["design_point"]["strategy"] == "max_wing_loading"


def test_the_design_point_sits_on_the_boundary(result):
    diagram = result["diagram"]
    point = result["design_point"]
    index = min(
        range(len(diagram["wing_loadings_pa"])),
        key=lambda i: abs(diagram["wing_loadings_pa"][i] - point["wing_loading_pa"]),
    )
    assert point["thrust_loading"] == pytest.approx(
        diagram["boundary"][index], rel=1e-6
    )


def test_the_min_thrust_strategy_gives_a_different_point(spec):
    spec["design_point"]["strategy"] = "min_thrust"
    other = size(spec)
    assert other["ok"]
    assert (
        other["design_point"]["thrust_loading"]
        <= size(default_spec())["design_point"]["thrust_loading"] + 1e-9
    )


def test_a_manual_wing_loading_is_honoured_and_reported_as_manual(spec):
    baseline = size(spec)
    target = 0.7 * baseline["design_point"]["wing_loading_pa"]
    spec["design_point"]["wing_loading_pa"] = target

    moved = size(spec)
    assert moved["ok"]
    assert moved["design_point"]["placement"] == "manual"
    assert moved["design_point"]["wing_loading_pa"] == pytest.approx(target, rel=0.01)


def test_a_manual_wing_loading_past_the_limit_is_clamped_not_rejected(spec):
    """The user is dragging a handle. A drag past the stall limit stops at the
    limit; it does not throw an error into their face mid-gesture.
    """
    spec["design_point"]["wing_loading_pa"] = 1.0e9
    out = size(spec)

    assert out["ok"]
    assert out["design_point"]["wing_loading_pa"] <= (
        out["diagram"]["feasible_high_pa"] + 1.0
    )


def test_moving_the_design_point_changes_the_geometry_but_not_w0(spec):
    """W0 depends on the mission and the class, not on the wing loading.

    This is what lets the drag re-run only the last three pipeline steps, and
    it is worth pinning: if W0 ever starts moving with W/S, the interface has
    quietly become a nested loop.
    """
    baseline = size(spec)
    spec["design_point"]["wing_loading_pa"] = (
        0.6 * baseline["design_point"]["wing_loading_pa"]
    )
    moved = size(spec)

    assert moved["weights"]["w0_n"] == pytest.approx(
        baseline["weights"]["w0_n"], rel=1e-12
    )
    assert moved["geometry"]["wing_area_m2"] > baseline["geometry"]["wing_area_m2"]


# --- the error boundary ------------------------------------------------------


def test_an_infeasible_design_returns_a_record_rather_than_raising(spec):
    """A payload no aircraft of this class can lift."""
    spec["crew_and_payload_n"] = 1.0e12
    out = size(spec)

    assert out["ok"] is False
    assert out["error"]["kind"] in ("DesignInfeasibleError", "ConvergenceError")
    assert out["error"]["message"]


def test_the_error_message_survives_from_the_exception(spec):
    """Nothing is swallowed: the record carries what the exception said."""
    spec["mission"] = [{"kind": "climb", "fraction": 1.5}]
    out = size(spec)

    assert out["ok"] is False
    assert "not in (0, 1]" in out["error"]["message"]


def test_an_unknown_segment_type_names_the_ones_that_exist(spec):
    spec["mission"].append({"kind": "teleport"})
    out = size(spec)

    assert out["ok"] is False
    assert "teleport" in out["error"]["message"]
    assert "cruise" in out["error"]["message"]


def test_an_unknown_constraint_type_names_the_ones_that_exist(spec):
    spec["constraints"].append({"kind": "hover", "name": "hover"})
    out = size(spec)

    assert out["ok"] is False
    assert "hover" in out["error"]["message"]
    assert "level_flight" in out["error"]["message"]


def test_an_unknown_limit_type_is_reported(spec):
    spec["limits"].append({"kind": "vibes", "name": "vibes"})
    out = size(spec)

    assert out["ok"] is False
    assert "vibes" in out["error"]["message"]


def test_a_malformed_spec_is_reported_as_a_spec_error(spec):
    """A missing key is an interface bug, and the message says so.

    Distinguished from a design problem because the two need different
    responses: one is the user's to fix, the other is not.
    """
    del spec["aero"]["cd0"]
    out = size(spec)

    assert out["ok"] is False
    assert out["error"]["kind"] == "SpecError"
    assert "interface" in out["error"]["message"]


def test_a_spec_from_a_newer_version_is_refused(spec):
    """Better to stop than to silently drop fields it does not understand."""
    spec["version"] = SPEC_VERSION + 1
    out = size(spec)

    assert out["ok"] is False
    assert "newer version" in out["error"]["message"]


def test_a_spec_from_the_current_version_is_accepted(spec):
    spec["version"] = SPEC_VERSION
    assert size(spec)["ok"] is True


def test_an_unreachable_sweep_degrades_to_a_warning_rather_than_failing(spec):
    """Geometry should not take the whole run down.

    A drag-divergence Mach the Korn equation cannot reach is a real design
    problem, but W0 and the constraint diagram are still valid and worth
    showing. The run continues with a fallback sweep and a SEVERE warning.
    """
    spec["geometry"]["target_drag_divergence_mach"] = 1.4
    spec["geometry"]["thickness_ratio"] = 0.16
    out = size(spec)

    assert out["ok"] is True
    codes = {w["code"] for w in out["warnings"]}
    assert "sweep_unreachable" in codes


# --- warnings ----------------------------------------------------------------


def test_the_placeholder_correlation_is_flagged_as_severe(result):
    """CLAUDE.md rule 2, carried through to the screen.

    The default coefficients are not from Table 3.1, and the interface has to
    say so rather than presenting an unsourced W0 as a result.
    """
    severe = [w for w in result["warnings"] if w["severity"] == "severe"]
    assert any(w["code"] == "empty_weight_unsourced" for w in severe)


def test_marking_the_correlation_sourced_removes_the_warning(spec):
    spec["empty_weight"]["sourced"] = True
    codes = {w["code"] for w in size(spec)["warnings"]}
    assert "empty_weight_unsourced" not in codes


def test_an_unsourced_constraint_input_is_flagged(result):
    codes = {w["code"] for w in result["warnings"]}
    assert "constraint_input_unsourced" in codes


@pytest.mark.parametrize("key", ["code", "message", "severity", "source"])
def test_every_warning_carries_the_full_record(result, key):
    assert result["warnings"]
    for warning in result["warnings"]:
        assert key in warning


def test_warning_severities_are_the_stable_strings_the_ui_keys_off(result):
    for warning in result["warnings"]:
        assert warning["severity"] in ("info", "caution", "severe")


# --- provenance --------------------------------------------------------------


def test_every_headline_result_can_be_traced(result):
    """The build spec's non-negotiable: every result traceable to its equation."""
    for key in (
        "w0_n",
        "empty_n",
        "fuel_n",
        "wing_loading_pa",
        "thrust_loading",
        "span_m",
        "mac_m",
        "sweep_quarter_chord_deg",
    ):
        assert key in result["provenance"], key


@pytest.mark.parametrize("field", ["equation", "substitution", "source"])
def test_every_provenance_entry_is_complete(result, field):
    for key, entry in result["provenance"].items():
        assert entry.get(field), f"{key} is missing {field}"


def test_the_provenance_substitution_quotes_the_actual_numbers(result):
    """A generic formula is not traceability. The numbers have to be in it."""
    w0 = round(result["weights"]["w0_n"])
    assert f"{w0:,}" in result["provenance"]["w0_n"]["substitution"]


def test_the_unsourced_correlation_says_so_in_its_provenance(result):
    assert "PLACEHOLDER" in result["provenance"]["empty_n"]["source"]


def test_the_equations_come_from_python_not_javascript(result):
    """Rendering an equation is engineering; it belongs on this side.

    If the displayed formula could drift from the executed one, the
    traceability panel would be worse than nothing.
    """
    assert "W0 = (W_crew + W_payload)" in result["provenance"]["w0_n"]["equation"]
    assert "M_dd" in result["provenance"]["sweep_quarter_chord_deg"]["equation"]


# --- units -------------------------------------------------------------------


def test_both_unit_systems_cover_every_stored_quantity():
    """The UI asks for a display unit per quantity; a gap is a crash."""
    table = unit_table()
    for system in ("SI", "Imperial"):
        assert set(table[system]) == set(STORAGE_UNITS)


def test_range_is_stored_in_metres_but_displayed_in_kilometres():
    """The regression that made a 2000 km cruise render as "2,000,000 km".

    Storage and SI display units are not the same thing for every quantity,
    and conflating them made the SI conversion an identity.
    """
    assert STORAGE_UNITS["range"] == "m"
    assert unit_table()["SI"]["range"] == "km"
    assert to_display(2.0e6, "range", "SI") == pytest.approx(2000.0, rel=1e-12)


def test_imperial_range_is_nautical_miles_not_statute():
    assert to_display(1852.0, "range", "Imperial") == pytest.approx(1.0, rel=1e-12)


@pytest.mark.parametrize("quantity", list(STORAGE_UNITS))
def test_si_display_is_the_identity_except_for_range(quantity):
    value = 12.5
    converted = to_display(value, quantity, "SI")
    if quantity == "range":
        assert converted != pytest.approx(value)
    else:
        assert converted == pytest.approx(value, rel=1e-12)


def test_imperial_conversions_go_through_core_units():
    """Spot-checked against the exact defining factors, not against itself."""
    assert to_display(1.0, "length", "Imperial") == pytest.approx(
        1.0 / 0.3048, rel=1e-12
    )
    assert to_display(1.0, "force", "Imperial") == pytest.approx(
        1.0 / (0.45359237 * 9.80665), rel=1e-12
    )


def test_an_unknown_display_quantity_is_rejected():
    with pytest.raises(Exception, match="Unknown display quantity"):
        to_display(1.0, "luminosity", "SI")


# --- table reporting ---------------------------------------------------------


def test_missing_tables_is_reported_for_the_sources_panel(result):
    """The interface shows what is unentered rather than failing mysteriously."""
    assert result["missing_tables"] == missing_tables()
    assert result["missing_tables"], "every table entered -- update this test"


def test_the_mission_breakdown_reconciles_with_the_fuel_weight(result):
    """Per-segment fuel, summed and grossed up, must be the fuel carried."""
    burned = sum(s["fuel_burned_n"] for s in result["mission"]["segments"])
    allowance = result["mission"]["trapped_allowance"]

    assert burned == pytest.approx(
        result["mission"]["trip_fuel_n"] + result["mission"]["reserve_fuel_n"],
        rel=1e-9,
    )
    assert result["weights"]["fuel_n"] == pytest.approx(allowance * burned, rel=1e-9)


def test_the_weight_budget_closes_in_the_flattened_result(result):
    weights = result["weights"]
    total = weights["empty_n"] + weights["fuel_n"] + weights["fixed_n"]
    assert total == pytest.approx(weights["w0_n"], rel=weights["tolerance"])


# --- mission editing, as the UI does it --------------------------------------


def test_segments_can_be_reordered_and_the_answer_changes(spec):
    """The mission list is reorderable, so order has to matter."""
    spec["mission"] = [
        {
            "kind": "cruise",
            "range_m": 1.5e6,
            "mach": 0.7,
            "altitude_m": 10000.0,
            "lift_to_drag": 15.0,
        },
        {"kind": "payload_drop", "weight_n": 8000.0},
        {
            "kind": "cruise",
            "range_m": 1.5e6,
            "mach": 0.7,
            "altitude_m": 10000.0,
            "lift_to_drag": 15.0,
        },
    ]
    dropped_late = size(spec)

    spec["mission"] = [spec["mission"][1], spec["mission"][0], spec["mission"][2]]
    dropped_early = size(spec)

    assert dropped_late["ok"] and dropped_early["ok"]
    assert dropped_late["weights"]["w0_n"] != pytest.approx(
        dropped_early["weights"]["w0_n"], rel=1e-6
    )


@pytest.mark.parametrize(
    "segment",
    [
        {"kind": "loiter", "endurance_s": 1800.0, "lift_to_drag": 17.0},
        {"kind": "dash", "range_m": 3.0e5, "speed_mps": 250.0, "lift_to_drag": 9.0},
        {"kind": "payload_drop", "weight_n": 2000.0},
    ],
)
def test_every_segment_type_the_ui_offers_can_be_added(spec, segment):
    spec["mission"].insert(3, segment)
    out = size(spec)
    assert out["ok"], out.get("error")


def test_a_prop_aircraft_sizes_through_the_prop_branch(spec):
    """The UI offers a propulsion switch, so the other branch must work."""
    spec["propulsion"] = "prop"
    spec["mission"] = [
        {"kind": "climb", "fraction": 0.98},
        {"kind": "cruise", "range_m": 1.0e6, "speed_mps": 120.0, "lift_to_drag": 14.0},
        {"kind": "land", "fraction": 0.995},
    ]
    out = size(spec)

    assert out["ok"], out.get("error")
    assert out["weights"]["fuel_fraction"] > 0.0


def test_deleting_every_segment_is_reported_readably(spec):
    spec["mission"] = []
    out = size(spec)

    assert out["ok"] is False
    assert "no segments" in out["error"]["message"]


# --- the geometry the drawing is built from ----------------------------------


def test_the_sweep_comes_from_the_korn_equation(spec):
    """A thicker wing at the same target Mach needs more sweep.

    Checked through the API rather than only in `core.geometry`, because the
    UI exposes t/c as an input and this is the path it takes.
    """
    spec["geometry"]["thickness_ratio"] = 0.10
    thin = size(spec)["geometry"]["sweep_quarter_chord_deg"]
    spec["geometry"]["thickness_ratio"] = 0.15
    thick = size(spec)["geometry"]["sweep_quarter_chord_deg"]

    assert thick > thin


def test_the_supercritical_switch_reduces_the_sweep_needed(spec):
    spec["geometry"]["supercritical"] = False
    conventional = size(spec)["geometry"]["sweep_quarter_chord_deg"]
    spec["geometry"]["supercritical"] = True
    supercritical = size(spec)["geometry"]["sweep_quarter_chord_deg"]

    assert supercritical < conventional


def test_the_wing_is_kept_on_the_fuselage(spec):
    """A wing running off the tail raises in `core.threeview`.

    The API clamps the root position instead, because the wing position is a
    derived layout choice rather than something the user typed, and a short
    fuselage should not make the whole run fail.
    """
    spec["geometry"]["fuselage_length_m"] = 9.0
    spec["geometry"]["wing_position_fraction"] = 0.95
    out = size(spec)

    assert out["ok"], out.get("error")


def test_the_three_view_scales_with_the_design(spec):
    """Different design, different drawing -- not a cached or static SVG."""
    first = size(spec)["geometry"]["threeview_svg"]
    spec["aero"]["aspect_ratio"] = 14.0
    second = size(spec)["geometry"]["threeview_svg"]

    assert first != second
    assert 'data-span="' in second


def test_a_deeply_copied_spec_gives_an_identical_result(spec):
    """`size()` must not mutate what it is handed; the UI reuses the object."""
    before = copy.deepcopy(spec)
    size(spec)
    assert spec == before


def test_repeated_runs_are_deterministic(spec):
    """The interface re-runs on every keystroke and every drag frame."""
    first = size(spec)
    second = size(spec)
    assert first["weights"]["w0_n"] == second["weights"]["w0_n"]
    assert first["geometry"]["threeview_svg"] == second["geometry"]["threeview_svg"]


def test_the_geometry_angles_are_reported_in_degrees(result):
    """Core works in radians; the interface shows degrees. Converted once, here."""
    sweep = result["geometry"]["sweep_quarter_chord_deg"]
    assert 0.0 <= sweep < 90.0
    assert sweep > math.degrees(0.05), "suspiciously small -- radians leaked out"


# --- boot self-check ---------------------------------------------------------


def test_the_self_check_passes_on_a_healthy_install():
    out = self_check()
    assert out["ok"] is True
    assert out["checks"]
    assert "verified" in out["detail"]


def test_the_self_check_uses_published_isa_values():
    """The two reference points validated in tests/test_atmosphere.py.

    They live in Python rather than in app.js because a physical constant in
    the UI layer is what CLAUDE.md rule 1 forbids -- and because a check that
    can drift from the thing it checks is not a check.
    """
    names = {check["name"] for check in self_check()["checks"]}
    assert "ISA sea-level density" in names
    assert "tropopause pressure" in names


def test_the_self_check_reports_rather_than_raising(monkeypatch):
    """A failed self-check must be displayable, not fatal.

    The web layer runs this before the interface exists; an exception there
    leaves the user with a blank screen and no explanation.
    """
    from core import api

    def broken(*args, **kwargs):
        raise RuntimeError("simulated broken runtime")

    monkeypatch.setattr(api, "atmosphere", broken)
    out = api.self_check()

    assert out["ok"] is False
    assert "did not import cleanly" in out["detail"]
    assert "simulated broken runtime" in out["detail"]


def test_a_wrong_value_fails_the_self_check_with_both_numbers(monkeypatch):
    """The message has to say what came out and what was expected."""
    from core import api

    monkeypatch.setattr(api, "RHO0", 2.0)
    out = api.self_check()

    assert out["ok"] is False
    assert "ISA sea-level density" in out["detail"]
    assert "not be trustworthy" in out["detail"]
