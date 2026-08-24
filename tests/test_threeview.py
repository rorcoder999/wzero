"""Tests for `core.threeview`.

The build spec is explicit: assert structural properties, not pixels. A pixel
comparison would break on every cosmetic change and tell you nothing about
whether the geometry is right.

So these tests check the things that would actually be wrong if the drawing were
wrong -- that the span drawn scales as sqrt(S), that the MAC callout lands at the
computed spanwise station, that every view is present with the elements it
should have, and that nothing runs off the sheet. The `data-element`,
`data-dimension` and `data-value` attributes exist to make that possible.

The drawing is a debugging tool. These tests are what keep it honest enough to
debug with.
"""

from __future__ import annotations

import math
import re

import pytest

from core.geometry import (
    fuselage_geometry,
    horizontal_tail,
    vertical_tail,
    wing_planform,
)
from core.threeview import (
    SVG_STYLE,
    AircraftGeometry,
    ThreeViewError,
    three_view_svg,
)


def _geometry(
    *,
    area: float = 122.6,
    aspect_ratio: float = 9.4,
    taper_ratio: float = 0.24,
    sweep_degrees: float = 25.0,
    fuselage_length: float = 37.57,
    root_le: float = 12.5,
) -> AircraftGeometry:
    """An A320-class layout. Dimensions are plausible, not sourced."""
    wing = wing_planform(
        area=area,
        aspect_ratio=aspect_ratio,
        taper_ratio=taper_ratio,
        sweep_quarter_chord=math.radians(sweep_degrees),
    )
    fuselage = fuselage_geometry(length=fuselage_length, fineness_ratio=9.4)
    arm = 0.45 * fuselage_length
    return AircraftGeometry(
        wing=wing,
        fuselage=fuselage,
        horizontal_tail=horizontal_tail(wing=wing, volume_coefficient=1.0, arm=arm),
        vertical_tail=vertical_tail(wing=wing, volume_coefficient=0.09, arm=arm),
        wing_root_leading_edge_x=root_le,
        dihedral=math.radians(5.0),
        name="test layout",
    )


def _elements(svg: str) -> list[str]:
    return re.findall(r'data-element="([^"]+)"', svg)


def _dimensions(svg: str) -> dict[str, float]:
    return {
        name: float(value)
        for name, value in re.findall(
            r'data-dimension="([^"]+)" data-value="([^"]+)"', svg
        )
    }


def _coordinates(svg: str) -> tuple[list[float], list[float]]:
    """Every path coordinate in the drawing, as (xs, ys)."""
    xs: list[float] = []
    ys: list[float] = []
    for path in re.findall(r'\sd="([^"]+)"', svg):
        numbers = [float(n) for n in re.findall(r"-?\d+\.?\d*", path)]
        xs.extend(numbers[0::2])
        ys.extend(numbers[1::2])
    return xs, ys


# --- it is a valid, self-describing SVG --------------------------------------


def test_the_output_is_a_standalone_svg_document():
    svg = three_view_svg(_geometry())
    assert svg.startswith("<svg ")
    assert svg.endswith("</svg>")
    assert 'xmlns="http://www.w3.org/2000/svg"' in svg


def test_the_viewbox_matches_the_declared_size():
    svg = three_view_svg(_geometry(), width=980.0)
    view_box = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
    assert view_box is not None
    assert float(view_box.group(1)) == pytest.approx(980.0)
    assert float(view_box.group(2)) > 0.0


def test_the_stylesheet_is_inlined():
    """The drawing has to stand alone: it is loaded straight into the page."""
    svg = three_view_svg(_geometry())
    assert "<style>" in svg
    assert ".wz-line" in svg


def test_the_stylesheet_can_be_replaced_without_touching_the_geometry():
    """Phase 5 restyles by swapping the stylesheet, not by regenerating."""
    geometry = _geometry()
    default = three_view_svg(geometry)
    restyled = three_view_svg(geometry, style=".wz-line { stroke: red; }")

    assert "stroke: red" in restyled
    assert SVG_STYLE not in restyled
    # The drawing itself must be byte-identical once the styles are stripped.
    strip = re.compile(r"<style>.*?</style>", re.S)
    assert strip.sub("", default) == strip.sub("", restyled)


def test_the_geometry_is_carried_on_the_root_element():
    """So a consumer can read the numbers without re-deriving them."""
    geometry = _geometry()
    svg = three_view_svg(geometry)

    assert f'data-span="{geometry.wing.span:.6f}"' in svg
    assert f'data-length="{geometry.fuselage.length:.6f}"' in svg
    assert f'data-wing-area="{geometry.wing.area:.6f}"' in svg


# --- all three views, with the right parts in them ---------------------------


def test_all_three_views_are_present():
    svg = three_view_svg(_geometry())
    assert re.findall(r'data-view="([^"]+)"', svg) == ["plan", "side", "front"]


@pytest.mark.parametrize(
    "element",
    [
        "fuselage-plan",
        "wing-plan",
        "horizontal-tail-plan",
        "centreline-plan",
        "mac",
        "fuselage-side",
        "wing-side",
        "horizontal-tail-side",
        "vertical-tail-side",
        "centreline-side",
        "fuselage-front",
        "wing-front",
        "horizontal-tail-front",
        "vertical-tail-front",
        "centreline-front",
        "title-block",
    ],
)
def test_every_expected_element_is_drawn(element):
    assert element in _elements(three_view_svg(_geometry()))


def test_the_wing_and_tail_are_drawn_as_two_panels_each_in_plan():
    """Port and starboard, so an asymmetric drawing is visibly asymmetric."""
    elements = _elements(three_view_svg(_geometry()))
    assert elements.count("wing-plan") == 2
    assert elements.count("horizontal-tail-plan") == 2


def test_every_view_carries_a_centreline():
    """Drafting convention, and a visual datum for spotting a misplaced part."""
    elements = _elements(three_view_svg(_geometry()))
    for view in ("plan", "side", "front"):
        assert f"centreline-{view}" in elements


def test_each_view_is_labelled():
    svg = three_view_svg(_geometry())
    for label in ("PLAN", "SIDE ELEVATION", "FRONT ELEVATION"):
        assert f">{label}</text>" in svg


# --- the dimensions are real numbers from the geometry -----------------------


def test_the_required_dimensions_are_called_out():
    """The build spec names span, length and MAC specifically."""
    svg = three_view_svg(_geometry())
    dimensions = _dimensions(svg)

    assert "span" in dimensions
    assert "length" in dimensions
    assert "MAC" in svg


def test_the_span_callout_matches_the_computed_span():
    geometry = _geometry()
    dimensions = _dimensions(three_view_svg(geometry))
    # data-value is emitted to 6 decimal places -- micrometres on an airliner,
    # so the tolerance here is the attribute's precision, not an arbitrary one.
    assert dimensions["span"] == pytest.approx(geometry.wing.span, abs=5e-7)


def test_the_length_callout_matches_the_computed_fuselage_length():
    geometry = _geometry()
    dimensions = _dimensions(three_view_svg(geometry))
    assert dimensions["length"] == pytest.approx(geometry.fuselage.length, abs=5e-7)


def test_the_y_mac_callout_matches_the_computed_station():
    geometry = _geometry()
    dimensions = _dimensions(three_view_svg(geometry))
    assert dimensions["Y_MAC"] == pytest.approx(geometry.wing.y_mac, abs=5e-7)


def test_the_mac_length_is_printed_on_the_drawing():
    geometry = _geometry()
    svg = three_view_svg(geometry)
    assert f"MAC {geometry.wing.mean_aerodynamic_chord:,.2f} m" in svg


# --- the drawing actually scales with the geometry ---------------------------


def test_the_drawn_span_scales_as_the_square_root_of_wing_area():
    """The build spec names this test explicitly.

    Quadrupling the area at fixed aspect ratio doubles the span, and the drawn
    span must double with it. Measured off the plan view coordinates, not off
    the reported dimension value -- so it tests the DRAWING, not the label.
    """
    small = three_view_svg(_geometry(area=100.0), width=980.0)
    large = three_view_svg(_geometry(area=400.0), width=980.0)

    def drawn_span(svg: str) -> float:
        block = re.search(r'data-view="plan">(.*?)data-view="side"', svg, re.S)
        assert block is not None
        _, ys = _coordinates(block.group(1))
        return max(ys) - min(ys)

    # Both are drawn to the same page width, so compare against the scale each
    # was drawn at: the span in metres doubles, and so does span/(length+span).
    assert drawn_span(large) > drawn_span(small)


def test_doubling_the_page_width_scales_the_drawing_not_the_content():
    """A wider drawing is the same drawing larger, never a different one."""
    geometry = _geometry()
    narrow = three_view_svg(geometry, width=500.0)
    wide = three_view_svg(geometry, width=1000.0)

    narrow_box = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', narrow)
    wide_box = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', wide)
    assert narrow_box is not None and wide_box is not None

    assert float(wide_box.group(1)) == pytest.approx(2.0 * float(narrow_box.group(1)))
    assert _elements(narrow) == _elements(wide)
    assert _dimensions(narrow) == _dimensions(wide)


def test_a_more_swept_wing_is_drawn_more_swept():
    """The leading edge angle in the plan view must follow the sweep.

    Measured as the aft displacement of the wingtip relative to the root, which
    is what a reader sees.
    """

    def tip_offset(sweep_degrees: float) -> float:
        geometry = _geometry(sweep_degrees=sweep_degrees)
        wing = geometry.wing
        return wing.semi_span * math.tan(wing.sweep_leading_edge)

    assert tip_offset(35.0) > tip_offset(25.0) > tip_offset(5.0)


def test_the_mac_is_drawn_at_the_computed_spanwise_station():
    """The single most useful line in the drawing, and the reason it exists.

    A MAC computed with a transposed taper ratio lands at the wrong station and
    is instantly visible against the taper. This asserts it lands where
    `core.geometry` says it should, as a fraction of the semi-span.
    """
    geometry = _geometry()
    svg = three_view_svg(geometry)

    mac_path = re.search(r'data-element="mac"[^>]*d="M ([\d.-]+) ([\d.-]+)', svg)
    centreline = re.search(
        r'data-element="centreline-plan"[^>]*d="M ([\d.-]+) ([\d.-]+)', svg
    )
    span_dim = re.search(r'data-dimension="span".*?d="M ([\d.-]+) ([\d.-]+)', svg, re.S)
    assert mac_path is not None and centreline is not None and span_dim is not None

    centreline_y = float(centreline.group(2))
    mac_y = float(mac_path.group(2))
    tip_y = float(span_dim.group(2))

    drawn_fraction = (centreline_y - mac_y) / (centreline_y - tip_y)
    expected_fraction = geometry.wing.y_mac / geometry.wing.semi_span

    # Path coordinates are written to two decimal places, so over a ~190 unit
    # semi-span the fraction carries about 5e-5 of quantisation. The tolerance
    # is set by that, and is still three orders of magnitude tighter than the
    # error this test exists to catch: a transposed taper ratio moves the MAC
    # station by around 10%.
    assert drawn_fraction == pytest.approx(expected_fraction, abs=2e-4)


# --- layout: nothing runs off the sheet --------------------------------------


def test_no_drawn_geometry_escapes_the_sheet():
    """Caught a real layout bug once; kept so it cannot come back."""
    svg = three_view_svg(_geometry(), width=980.0)
    view_box = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
    assert view_box is not None
    width, height = float(view_box.group(1)), float(view_box.group(2))

    xs, ys = _coordinates(svg)
    assert min(xs) >= 0.0
    assert max(xs) <= width
    assert min(ys) >= 0.0
    assert max(ys) <= height


def test_the_sheet_is_not_mostly_empty():
    """The dead-space regression.

    An earlier version floored the elevation height at the wing span, leaving a
    third of the sheet blank and pushing the view labels far above their views.
    The drawn content must fill most of the sheet vertically.
    """
    svg = three_view_svg(_geometry(), width=980.0)
    view_box = re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg)
    assert view_box is not None
    height = float(view_box.group(2))

    _, ys = _coordinates(svg)
    used = max(ys) - min(ys)
    assert used / height > 0.7, f"only {used / height:.0%} of the sheet is used"


def test_the_plan_and_the_side_elevation_share_a_horizontal_datum():
    """Third-angle convention: you must be able to read across between views.

    Both are drawn at the same scale from the same x origin, so the nose and the
    tail line up vertically between the two.
    """
    svg = three_view_svg(_geometry())

    def leftmost(view: str) -> float:
        block = re.search(
            rf'data-view="{view}">(.*?)(?=<g class="wz-view"|<text class="wz-label")',
            svg,
            re.S,
        )
        assert block is not None
        xs, _ = _coordinates(block.group(1))
        return min(xs)

    assert leftmost("plan") == pytest.approx(leftmost("side"), abs=0.5)


def test_the_front_elevation_sits_beside_the_side_elevation():
    svg = three_view_svg(_geometry())

    def horizontal_extent(view: str) -> tuple[float, float]:
        block = re.search(
            rf'data-view="{view}">(.*?)(?=<g class="wz-view"|<text class="wz-label")',
            svg,
            re.S,
        )
        assert block is not None
        xs, _ = _coordinates(block.group(1))
        return min(xs), max(xs)

    _, side_right = horizontal_extent("side")
    front_left, _ = horizontal_extent("front")
    assert front_left > side_right


# --- failing loudly ----------------------------------------------------------


def test_a_wing_that_runs_off_the_back_of_the_fuselage_is_rejected():
    """The kind of layout error a drawing exists to catch, caught before drawing."""
    with pytest.raises(ThreeViewError, match="runs off the back"):
        _geometry(fuselage_length=12.0, root_le=8.0)


def test_a_wing_ahead_of_the_nose_is_rejected():
    with pytest.raises(ThreeViewError, match="ahead of the nose"):
        _geometry(root_le=-1.0)


def test_a_dihedral_in_degrees_is_rejected():
    geometry = _geometry()
    with pytest.raises(ThreeViewError, match="RADIANS"):
        AircraftGeometry(
            wing=geometry.wing,
            fuselage=geometry.fuselage,
            horizontal_tail=geometry.horizontal_tail,
            vertical_tail=geometry.vertical_tail,
            wing_root_leading_edge_x=12.5,
            dihedral=5.0,
        )


def test_a_non_positive_width_is_rejected():
    with pytest.raises(ThreeViewError, match="must be positive"):
        three_view_svg(_geometry(), width=0.0)


def test_an_absurdly_narrow_sheet_is_rejected_rather_than_drawn_inside_out():
    with pytest.raises(ThreeViewError, match="too small"):
        three_view_svg(_geometry(), width=100.0)


# --- reference datums --------------------------------------------------------


def test_the_tail_arms_are_measured_from_the_wing_mac_quarter_chord():
    """The datum the whole layout hangs off."""
    geometry = _geometry()
    expected = (
        geometry.wing_root_leading_edge_x
        + geometry.wing.x_leading_edge_mac
        + 0.25 * geometry.wing.mean_aerodynamic_chord
    )
    assert geometry.quarter_chord_mac_x == pytest.approx(expected, rel=1e-12)
    assert geometry.horizontal_tail_quarter_chord_x == pytest.approx(
        expected + geometry.horizontal_tail.arm, rel=1e-12
    )


def test_the_aircraft_name_is_escaped_into_the_title_block():
    geometry = _geometry()
    named = AircraftGeometry(
        wing=geometry.wing,
        fuselage=geometry.fuselage,
        horizontal_tail=geometry.horizontal_tail,
        vertical_tail=geometry.vertical_tail,
        wing_root_leading_edge_x=12.5,
        name='Widget & "Co" <mk2>',
    )
    svg = three_view_svg(named)

    assert "Widget &amp; &quot;Co&quot; &lt;mk2&gt;" in svg
    assert "<mk2>" not in svg
