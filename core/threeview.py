"""Dimensioned SVG three-view, driven entirely by the computed geometry.

This is a debugging tool first and a presentation output second. Its job is to
be **obviously wrong-looking when the geometry is wrong**: a MAC computed with a
transposed taper ratio is invisible in a table of numbers and glaring in a
drawing, because the MAC callout lands in the wrong place on the wing.

So nothing here is drawn to look nice independently of the numbers. Every line
is placed from `core.geometry` output. If the span is wrong the wing is the
wrong width; if the sweep is wrong the leading edge is at the wrong angle;
if the tail arm is wrong the tail is in the wrong place.

Units and conventions
---------------------
Aircraft axes, SI, matching `core.geometry`:
    x   aft from the nose, m
    y   to starboard, m
    z   up from the fuselage centreline, m
SVG y runs downward, so every view flips it on the way out. That flip is done in
exactly one place (`_project`) rather than scattered through the drawing code.

No dependencies
---------------
Plain string generation. No matplotlib, no XML library -- the output is loaded
directly into the phase-5 page, and `core/` stays importable under Pyodide with
nothing but the standard library and numpy (CLAUDE.md rule 1).

Machine-readable structure
--------------------------
Every drawn element carries `data-element`, and every dimension callout carries
`data-dimension` and `data-value`. That lets `tests/test_threeview.py` assert
structural properties -- element counts, that the drawn span scales as sqrt(S) --
instead of comparing pixels, and it gives the phase-5 UI something to hang
interaction on.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from core.exceptions import WZeroError
from core.geometry import FuselageGeometry, TailSurface, WingPlanform

__all__ = [
    "ThreeViewError",
    "AircraftGeometry",
    "three_view_svg",
    "SVG_STYLE",
]


class ThreeViewError(WZeroError):
    """The geometry cannot be drawn as a three-view."""


SVG_STYLE = """
.wz-line      { fill: none; stroke: #1b2a3a; stroke-width: 1.1; }
.wz-thin      { fill: none; stroke: #1b2a3a; stroke-width: 0.6; }
.wz-fill      { fill: #ffffff; fill-opacity: 0.55; stroke: #1b2a3a;
                stroke-width: 1.1; }
.wz-centre    { fill: none; stroke: #6a7c8c; stroke-width: 0.5;
                stroke-dasharray: 14 3 2 3; }
.wz-dim       { fill: none; stroke: #2d6a8e; stroke-width: 0.5; }
.wz-dim-text  { fill: #2d6a8e; font-family: ui-monospace, monospace;
                font-size: 9px; }
.wz-label     { fill: #1b2a3a; font-family: ui-monospace, monospace;
                font-size: 10px; letter-spacing: 0.08em; }
.wz-accent    { fill: none; stroke: #d1495b; stroke-width: 1.4; }
.wz-accent-t  { fill: #d1495b; font-family: ui-monospace, monospace;
                font-size: 9px; }
.wz-paper     { fill: #f4f1e8; }
""".strip()
"""Default stylesheet, inlined into the SVG.

Kept as a module constant so phase 5 can replace it wholesale without
regenerating the geometry -- the drawing carries semantic classes, not colours.
"""


@dataclass(frozen=True)
class AircraftGeometry:
    """Everything the three-view needs, assembled from `core.geometry`.

    Attributes
    ----------
    wing:
        Sized wing planform.
    fuselage:
        Sized fuselage.
    horizontal_tail, vertical_tail:
        Sized tail surfaces.
    wing_root_leading_edge_x:
        Position of the wing root leading edge, m aft of the nose. Sets where
        the wing sits on the fuselage, and therefore where the tails land.
    dihedral:
        Wing dihedral angle, RADIANS. Drawn in the front view only.
    name:
        Shown in the title block.

    """

    wing: WingPlanform
    fuselage: FuselageGeometry
    horizontal_tail: TailSurface
    vertical_tail: TailSurface
    wing_root_leading_edge_x: float
    dihedral: float = 0.0
    name: str = "W-ZERO concept"

    def __post_init__(self) -> None:
        """Reject a layout that cannot be drawn."""
        if self.wing_root_leading_edge_x < 0.0:
            raise ThreeViewError(
                f"The wing root leading edge is at "
                f"{self.wing_root_leading_edge_x:.2f} m, which is ahead of the "
                "nose."
            )
        if self.wing_root_leading_edge_x + self.wing.root_chord > self.fuselage.length:
            raise ThreeViewError(
                f"The wing root trailing edge is at "
                f"{self.wing_root_leading_edge_x + self.wing.root_chord:.2f} m "
                f"on a {self.fuselage.length:.2f} m fuselage -- the wing runs "
                "off the back. Check the wing area and the root leading edge "
                "position."
            )
        if not -math.pi / 4 < self.dihedral < math.pi / 4:
            raise ThreeViewError(
                f"Dihedral is {math.degrees(self.dihedral):.1f} degrees, which "
                "is outside +/-45. Angles are in RADIANS here."
            )

    @property
    def quarter_chord_mac_x(self) -> float:
        """Streamwise position of the wing MAC quarter chord, m aft of nose.

        The datum tail arms are measured from.
        """
        return (
            self.wing_root_leading_edge_x
            + self.wing.x_leading_edge_mac
            + 0.25 * self.wing.mean_aerodynamic_chord
        )

    @property
    def horizontal_tail_quarter_chord_x(self) -> float:
        """Where the horizontal tail MAC quarter chord sits, m aft of nose."""
        return self.quarter_chord_mac_x + self.horizontal_tail.arm

    @property
    def vertical_tail_quarter_chord_x(self) -> float:
        """Where the vertical tail MAC quarter chord sits, m aft of nose."""
        return self.quarter_chord_mac_x + self.vertical_tail.arm


# --- fuselage outline --------------------------------------------------------


def _fuselage_half_height(geometry: AircraftGeometry, x: float) -> float:
    """Half-height of the fuselage at station x, m.

    Ellipsoidal nose over the first 1.5 diameters, constant centre section, and
    a tail cone closing to 20% of the maximum over the last 2.5 diameters. Crude
    but recognisable, and -- importantly -- driven by the computed length and
    diameter, so a wrong fuselage is a wrong-shaped drawing.
    """
    length = geometry.fuselage.length
    radius = 0.5 * geometry.fuselage.diameter
    nose = min(1.5 * geometry.fuselage.diameter, 0.25 * length)
    tail = min(2.5 * geometry.fuselage.diameter, 0.35 * length)

    if x <= nose:
        fraction = (nose - x) / nose
        return radius * math.sqrt(max(0.0, 1.0 - fraction**2))
    if x >= length - tail:
        fraction = (x - (length - tail)) / tail
        return radius * (1.0 - 0.8 * fraction**2)
    return radius


def _fuselage_upsweep(geometry: AircraftGeometry, x: float) -> float:
    """Centreline rise in the tail cone, m. Zero forward of the tail."""
    length = geometry.fuselage.length
    radius = 0.5 * geometry.fuselage.diameter
    tail = min(2.5 * geometry.fuselage.diameter, 0.35 * length)
    if x <= length - tail:
        return 0.0
    fraction = (x - (length - tail)) / tail
    return 0.45 * radius * fraction**2


# --- projection --------------------------------------------------------------


@dataclass(frozen=True)
class _Frame:
    """Maps aircraft metres to SVG user units for one view."""

    scale: float
    origin_x: float
    origin_y: float

    def at(self, horizontal: float, vertical: float) -> tuple[float, float]:
        """Project (horizontal, vertical) metres into SVG coordinates.

        `vertical` is in aircraft sense (up positive); SVG y runs down, so the
        sign flips here and nowhere else.
        """
        return (
            self.origin_x + horizontal * self.scale,
            self.origin_y - vertical * self.scale,
        )


def _path(points: list[tuple[float, float]], *, close: bool = False) -> str:
    """Build an SVG path `d` attribute from projected points."""
    if not points:
        raise ThreeViewError("Cannot build a path from no points.")
    parts = [f"M {points[0][0]:.2f} {points[0][1]:.2f}"]
    parts.extend(f"L {x:.2f} {y:.2f}" for x, y in points[1:])
    if close:
        parts.append("Z")
    return " ".join(parts)


def _element(tag: str, *, kind: str, css: str, extra: str = "", body: str = "") -> str:
    """One drawn element, tagged with `data-element` for structural testing."""
    opening = f'<{tag} class="{css}" data-element="{kind}"{extra}'
    if body:
        return f"{opening}>{body}</{tag}>"
    return f"{opening} />"


# --- dimension callouts ------------------------------------------------------


def _dimension(
    frame: _Frame,
    *,
    name: str,
    value: float,
    start: tuple[float, float],
    end: tuple[float, float],
    offset: float,
    vertical: bool = False,
) -> str:
    """A drafting dimension: extension lines, arrowed dimension line, text.

    `data-dimension` and `data-value` make it assertable without pixel
    comparison, and give phase 5 something to hook a tooltip onto.
    """
    x1, y1 = frame.at(*start)
    x2, y2 = frame.at(*end)

    if vertical:
        line_x = max(x1, x2) + offset
        parts = [
            f'<path class="wz-dim" d="M {x1:.2f} {y1:.2f} L {line_x + 4:.2f} '
            f'{y1:.2f}" />',
            f'<path class="wz-dim" d="M {x2:.2f} {y2:.2f} L {line_x + 4:.2f} '
            f'{y2:.2f}" />',
            f'<path class="wz-dim" d="M {line_x:.2f} {y1:.2f} L {line_x:.2f} '
            f'{y2:.2f}" />',
            f'<text class="wz-dim-text" x="{line_x + 7:.2f}" '
            f'y="{(y1 + y2) / 2:.2f}" dominant-baseline="middle">'
            f"{name} {value:,.2f} m</text>",
        ]
    else:
        line_y = max(y1, y2) + offset
        parts = [
            f'<path class="wz-dim" d="M {x1:.2f} {y1:.2f} L {x1:.2f} '
            f'{line_y + 4:.2f}" />',
            f'<path class="wz-dim" d="M {x2:.2f} {y2:.2f} L {x2:.2f} '
            f'{line_y + 4:.2f}" />',
            f'<path class="wz-dim" d="M {x1:.2f} {line_y:.2f} L {x2:.2f} '
            f'{line_y:.2f}" />',
            f'<text class="wz-dim-text" x="{(x1 + x2) / 2:.2f}" '
            f'y="{line_y + 12:.2f}" text-anchor="middle">'
            f"{name} {value:,.2f} m</text>",
        ]

    return (
        f'<g data-dimension="{name}" data-value="{value:.6f}">'
        + "".join(parts)
        + "</g>"
    )


# --- the three views ---------------------------------------------------------


def _plan_view(geometry: AircraftGeometry, frame: _Frame) -> str:
    """Top view: wing and horizontal tail planforms, fuselage outline."""
    wing = geometry.wing
    parts: list[str] = []

    stations = [i * geometry.fuselage.length / 60.0 for i in range(61)]
    half_widths = [_fuselage_half_height(geometry, x) for x in stations]
    outline = [frame.at(x, w) for x, w in zip(stations, half_widths, strict=True)]
    outline += [
        frame.at(x, -w)
        for x, w in zip(reversed(stations), reversed(half_widths), strict=True)
    ]
    parts.append(
        _element(
            "path",
            kind="fuselage-plan",
            css="wz-fill",
            extra=f' d="{_path(outline, close=True)}"',
        )
    )

    root_le = geometry.wing_root_leading_edge_x
    for side in (1.0, -1.0):
        tip_le = root_le + wing.semi_span * math.tan(wing.sweep_leading_edge)
        panel = [
            frame.at(root_le, 0.0),
            frame.at(tip_le, side * wing.semi_span),
            frame.at(tip_le + wing.tip_chord, side * wing.semi_span),
            frame.at(root_le + wing.root_chord, 0.0),
        ]
        parts.append(
            _element(
                "path",
                kind="wing-plan",
                css="wz-fill",
                extra=f' d="{_path(panel, close=True)}"',
            )
        )

    tail = geometry.horizontal_tail
    tail_root_le = geometry.horizontal_tail_quarter_chord_x - 0.25 * tail.root_chord
    for side in (1.0, -1.0):
        panel = [
            frame.at(tail_root_le, 0.0),
            frame.at(tail_root_le + 0.4 * tail.root_chord, side * 0.5 * tail.span),
            frame.at(
                tail_root_le + 0.4 * tail.root_chord + tail.tip_chord,
                side * 0.5 * tail.span,
            ),
            frame.at(tail_root_le + tail.root_chord, 0.0),
        ]
        parts.append(
            _element(
                "path",
                kind="horizontal-tail-plan",
                css="wz-fill",
                extra=f' d="{_path(panel, close=True)}"',
            )
        )

    parts.append(
        _element(
            "path",
            kind="centreline-plan",
            css="wz-centre",
            extra=(
                ' d="'
                + _path(
                    [
                        frame.at(-0.05 * geometry.fuselage.length, 0.0),
                        frame.at(1.05 * geometry.fuselage.length, 0.0),
                    ]
                )
                + '"'
            ),
        )
    )

    # The MAC, drawn where it actually is. This is the single most useful line
    # in the drawing: a MAC computed wrongly lands at the wrong spanwise station
    # and is immediately visible against the taper.
    mac_le = root_le + wing.x_leading_edge_mac
    parts.append(
        _element(
            "path",
            kind="mac",
            css="wz-accent",
            extra=(
                ' d="'
                + _path(
                    [
                        frame.at(mac_le, wing.y_mac),
                        frame.at(mac_le + wing.mean_aerodynamic_chord, wing.y_mac),
                    ]
                )
                + '"'
            ),
        )
    )
    mac_x, mac_y = frame.at(mac_le + wing.mean_aerodynamic_chord, wing.y_mac)
    parts.append(
        f'<text class="wz-accent-t" x="{mac_x + 5:.2f}" y="{mac_y + 3:.2f}">'
        f"MAC {wing.mean_aerodynamic_chord:,.2f} m</text>"
    )

    parts.append(
        _dimension(
            frame,
            name="span",
            value=wing.span,
            start=(root_le + wing.root_chord, wing.semi_span),
            end=(root_le + wing.root_chord, -wing.semi_span),
            offset=0.0,
            vertical=True,
        )
    )
    parts.append(
        _dimension(
            frame,
            name="Y_MAC",
            value=wing.y_mac,
            start=(mac_le, 0.0),
            end=(mac_le, wing.y_mac),
            offset=28.0,
            vertical=True,
        )
    )

    return '<g class="wz-view" data-view="plan">' + "".join(parts) + "</g>"


def _side_view(geometry: AircraftGeometry, frame: _Frame) -> str:
    """Side elevation: fuselage profile, fin, wing and tailplane edge-on."""
    parts: list[str] = []
    length = geometry.fuselage.length

    stations = [i * length / 60.0 for i in range(61)]
    upper = [
        frame.at(x, _fuselage_upsweep(geometry, x) + _fuselage_half_height(geometry, x))
        for x in stations
    ]
    lower = [
        frame.at(x, _fuselage_upsweep(geometry, x) - _fuselage_half_height(geometry, x))
        for x in reversed(stations)
    ]
    parts.append(
        _element(
            "path",
            kind="fuselage-side",
            css="wz-fill",
            extra=f' d="{_path(upper + lower, close=True)}"',
        )
    )

    fin = geometry.vertical_tail
    fin_root_le = geometry.vertical_tail_quarter_chord_x - 0.25 * fin.root_chord
    fin_base = _fuselage_upsweep(geometry, fin_root_le) + _fuselage_half_height(
        geometry, fin_root_le
    )
    fin_shape = [
        frame.at(fin_root_le, fin_base),
        frame.at(fin_root_le + 0.55 * fin.root_chord, fin_base + fin.span),
        frame.at(
            fin_root_le + 0.55 * fin.root_chord + fin.tip_chord, fin_base + fin.span
        ),
        frame.at(fin_root_le + fin.root_chord, fin_base),
    ]
    parts.append(
        _element(
            "path",
            kind="vertical-tail-side",
            css="wz-fill",
            extra=f' d="{_path(fin_shape, close=True)}"',
        )
    )

    wing = geometry.wing
    root_le = geometry.wing_root_leading_edge_x
    parts.append(
        _element(
            "path",
            kind="wing-side",
            css="wz-line",
            extra=(
                ' d="'
                + _path(
                    [frame.at(root_le, 0.0), frame.at(root_le + wing.root_chord, 0.0)]
                )
                + '"'
            ),
        )
    )

    tail = geometry.horizontal_tail
    tail_root_le = geometry.horizontal_tail_quarter_chord_x - 0.25 * tail.root_chord
    tail_height = _fuselage_upsweep(geometry, tail_root_le)
    parts.append(
        _element(
            "path",
            kind="horizontal-tail-side",
            css="wz-line",
            extra=(
                ' d="'
                + _path(
                    [
                        frame.at(tail_root_le, tail_height),
                        frame.at(tail_root_le + tail.root_chord, tail_height),
                    ]
                )
                + '"'
            ),
        )
    )

    parts.append(
        _element(
            "path",
            kind="centreline-side",
            css="wz-centre",
            extra=(
                ' d="'
                + _path([frame.at(-0.05 * length, 0.0), frame.at(1.05 * length, 0.0)])
                + '"'
            ),
        )
    )
    parts.append(
        _dimension(
            frame,
            name="length",
            value=length,
            start=(0.0, -0.5 * geometry.fuselage.diameter),
            end=(length, -0.5 * geometry.fuselage.diameter),
            offset=26.0,
        )
    )

    return '<g class="wz-view" data-view="side">' + "".join(parts) + "</g>"


def _front_view(geometry: AircraftGeometry, frame: _Frame) -> str:
    """Front elevation: fuselage section, wing with dihedral, fin, tailplane."""
    parts: list[str] = []
    wing = geometry.wing
    radius = 0.5 * geometry.fuselage.diameter

    centre_x, centre_y = frame.at(0.0, 0.0)
    parts.append(
        _element(
            "circle",
            kind="fuselage-front",
            css="wz-fill",
            extra=(
                f' cx="{centre_x:.2f}" cy="{centre_y:.2f}"'
                f' r="{radius * frame.scale:.2f}"'
            ),
        )
    )

    rise = wing.semi_span * math.tan(geometry.dihedral)
    parts.append(
        _element(
            "path",
            kind="wing-front",
            css="wz-line",
            extra=(
                ' d="'
                + _path(
                    [
                        frame.at(-wing.semi_span, rise),
                        frame.at(0.0, 0.0),
                        frame.at(wing.semi_span, rise),
                    ]
                )
                + '"'
            ),
        )
    )

    fin = geometry.vertical_tail
    parts.append(
        _element(
            "path",
            kind="vertical-tail-front",
            css="wz-line",
            extra=(
                ' d="'
                + _path([frame.at(0.0, radius), frame.at(0.0, radius + fin.span)])
                + '"'
            ),
        )
    )

    tail = geometry.horizontal_tail
    parts.append(
        _element(
            "path",
            kind="horizontal-tail-front",
            css="wz-line",
            extra=(
                ' d="'
                + _path(
                    [
                        frame.at(-0.5 * tail.span, 0.6 * radius),
                        frame.at(0.5 * tail.span, 0.6 * radius),
                    ]
                )
                + '"'
            ),
        )
    )

    parts.append(
        _element(
            "path",
            kind="centreline-front",
            css="wz-centre",
            extra=(
                ' d="'
                + _path(
                    [
                        frame.at(0.0, -1.6 * radius),
                        frame.at(0.0, radius + fin.span + 0.5 * radius),
                    ]
                )
                + '"'
            ),
        )
    )

    return '<g class="wz-view" data-view="front">' + "".join(parts) + "</g>"


# --- assembly ----------------------------------------------------------------


def three_view_svg(
    geometry: AircraftGeometry,
    *,
    width: float = 980.0,
    style: str = SVG_STYLE,
) -> str:
    """Render a dimensioned three-view as an SVG string.

    Layout is the conventional arrangement: plan above, side elevation below,
    front elevation to the right of the side.

    Parameters
    ----------
    geometry:
        Assembled from `core.geometry` output.
    width:
        Drawing width in SVG user units. The scale is derived from it, so a
        wider drawing is the same drawing larger, never a different one.
    style:
        Stylesheet inlined into the SVG. Replace wholesale to restyle without
        regenerating.

    Returns
    -------
    str
        A complete standalone `<svg>` document.

    """
    if width <= 0.0:
        raise ThreeViewError(f"Width is {width}, which must be positive.")

    length = geometry.fuselage.length
    span = geometry.wing.span
    fin_top = 0.5 * geometry.fuselage.diameter + geometry.vertical_tail.span

    # Layout. The plan sits on the top row; the side and front elevations share
    # the row below, sharing the plan's horizontal scale and origin so the two
    # can be read across against each other, as on a real drawing.
    #
    # Every extent below is the ACTUAL extent of what is drawn. An earlier
    # version floored the elevation height at the span, which left a third of
    # the sheet blank and pushed the view labels far above their views.
    margin = 56.0
    gap = 44.0
    label_height = 18.0
    dimension_height = 46.0
    title_block_height = 46.0

    radius = 0.5 * geometry.fuselage.diameter
    scale = (width - 2.0 * margin - gap) / (length + span)
    if scale <= 0.0:
        raise ThreeViewError(
            "The drawing width is too small for this geometry once margins are "
            "taken off. Increase `width`."
        )

    plan_height = span * scale
    elevation_above = fin_top * scale  # z = 0 up to the top of the fin
    elevation_below = radius * scale  # z = 0 down to the fuselage underside

    plan_top = margin + label_height
    elevation_label_y = plan_top + plan_height + gap
    elevation_datum_y = elevation_label_y + 10.0 + elevation_above
    height = (
        elevation_datum_y
        + elevation_below
        + dimension_height
        + title_block_height
        + margin
    )

    plan = _Frame(scale=scale, origin_x=margin, origin_y=plan_top + 0.5 * plan_height)
    side = _Frame(scale=scale, origin_x=margin, origin_y=elevation_datum_y)
    front_centre_x = margin + length * scale + gap + 0.5 * span * scale
    front = _Frame(scale=scale, origin_x=front_centre_x, origin_y=elevation_datum_y)

    label_markup = "".join(
        f'<text class="wz-label" data-element="view-label" '
        f'x="{x:.2f}" y="{y:.2f}">{text}</text>'
        for x, y, text in (
            (margin, plan_top - 6.0, "PLAN"),
            (margin, elevation_label_y, "SIDE ELEVATION"),
            (
                front_centre_x - 0.5 * span * scale,
                elevation_label_y,
                "FRONT ELEVATION",
            ),
        )
    )

    title_block = (
        f'<g data-element="title-block">'
        f'<path class="wz-thin" d="M {margin:.2f} {height - margin - 30:.2f} '
        f'L {width - margin:.2f} {height - margin - 30:.2f}" />'
        f'<text class="wz-label" x="{margin:.2f}" y="{height - margin - 12:.2f}">'
        f"{_escape(geometry.name)}</text>"
        f'<text class="wz-dim-text" x="{width - margin:.2f}" '
        f'y="{height - margin - 12:.2f}" text-anchor="end">'
        f"S {geometry.wing.area:,.1f} m^2 | AR {geometry.wing.aspect_ratio:,.2f} | "
        f"sweep c/4 {math.degrees(geometry.wing.sweep_quarter_chord):,.1f} deg | "
        f"S_HT {geometry.horizontal_tail.area:,.1f} | "
        f"S_VT {geometry.vertical_tail.area:,.1f} m^2"
        f"</text></g>"
    )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {width:.2f} {height:.2f}" '
        f'width="{width:.2f}" height="{height:.2f}" '
        f'data-span="{span:.6f}" data-length="{length:.6f}" '
        f'data-wing-area="{geometry.wing.area:.6f}">'
        f"<style>{style}</style>"
        f'<rect class="wz-paper" data-element="paper" x="0" y="0" '
        f'width="{width:.2f}" height="{height:.2f}" />'
        + _plan_view(geometry, plan)
        + _side_view(geometry, side)
        + _front_view(geometry, front)
        + label_markup
        + title_block
        + "</svg>"
    )


def _escape(text: str) -> str:
    """Escape the five XML special characters."""
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )
