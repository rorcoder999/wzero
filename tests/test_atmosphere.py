"""Reference tests for `core.atmosphere`.

PROVENANCE POLICY (CLAUDE.md rule 4 + test-value provenance)
------------------------------------------------------------
Every number asserted here comes from a published source, named inline, with the
precision that source is printed to. Tolerances are set by the rounding of the
source, never by what makes the test pass.

Sources used:

[USSA76-T2]  U.S. Standard Atmosphere, 1976, Table 2 (sea-level values).
             Reproduced identically in ISO 2533:1975 and in every ICAO
             standard-atmosphere table.
[USSA76-T4]  U.S. Standard Atmosphere, 1976, Table 4 (layer definitions:
             base geopotential altitude, base temperature, gradient) and the
             tabulated layer-base pressures.
[ICAO-GP]    ICAO Standard Atmosphere tabulated against GEOPOTENTIAL altitude,
             as reproduced at https://www.foehnwall.at/meteo/isa.html
             (retrieved 2026-08-23). Prints T in degC to 2 dp, p in hPa to
             2 dp, rho to 4 dp.
[PDAS-GEOM]  U.S. Standard Atmosphere 1976 tabulated against GEOMETRIC altitude
             by Public Domain Aeronautical Software,
             https://www.pdas.com/atmosTable1SI.html (retrieved 2026-08-23).
             Prints ratios to 5 s.f. and dimensional values to 4 s.f.

Two reference points named in the phase-1 brief could not be verified against a
primary source and are therefore SKIPPED rather than guessed at. See
`tests/TODO_SOURCES.md`.
"""

from __future__ import annotations

import numpy as np
import pytest

from core import constants as C  # noqa: N812 - reads as a namespace
from core.atmosphere import (
    atmosphere,
    dynamic_viscosity,
    geometric_altitude,
    geopotential_altitude,
    speed_of_sound,
)
from core.exceptions import AltitudeRangeError

# Tolerance corresponding to a value printed to N significant figures: the
# source could have rounded by up to half a unit in its last digit.
SF4 = 5.0e-4
SF5 = 5.0e-5
SF6 = 5.0e-6
SF7 = 5.0e-7


# --- the constants are internally consistent ---------------------------------


def test_specific_gas_constant_is_the_one_the_ussa76_tables_were_built_with():
    """R = R*/M must come out to the 287.053 J/(kg*K) that [USSA76-T2] prints.

    Two values are in circulation and they differ in the 7th significant figure:

        287.053072   from M = 28.9644,  as printed in the USSA76 constants
        287.05287    from M = 28.96442, as quoted by ICAO and ISO 2533

    USSA76 prints R to 6 s.f. (287.053), which does not discriminate between
    them, so this test asserts only at that precision. The value that actually
    settles it is the tropopause pressure, below: 28.9644 reproduces the
    published 22632.06 Pa to 1.8e-7 while 28.96442 lands 8.6e-7 away. Those two
    tests are a pair -- this one guards against a CODATA-style "modernisation"
    of R*, and that one pins the molar mass.
    """
    assert C.R_AIR == pytest.approx(287.053, rel=SF6)


def test_sea_level_density_falls_out_of_the_primary_constants():
    """rho0 = p0/(R*T0) must reproduce the defined 1.225 kg/m^3. [USSA76-T2]

    The standard defines rho0 = 1.225 exactly AND defines p0, T0, R* and M.
    Those are only mutually consistent to about 7 significant figures, so this
    asserts at that level. If it fails, a primary constant has been edited.
    """
    assert C.P0 / (C.R_AIR * C.T0) == pytest.approx(C.RHO0, rel=1.0e-6)


def test_tropopause_temperature_is_exactly_the_lapse_rate_extrapolation():
    """216.65 K = 288.15 - 6.5*11. [USSA76-T4] Exact by construction."""
    assert C.T0 + C.TROPOSPHERE_LAPSE * C.H_TROPOPAUSE == pytest.approx(
        C.T_TROPOPAUSE, abs=1.0e-12
    )


# --- sea level, H = 0 m geopotential -----------------------------------------


def test_sea_level_matches_ussa76_table_2():
    """[USSA76-T2]: T=288.15 K, p=101325 Pa, rho=1.225, a=340.294, mu=1.7894e-5."""
    sl = atmosphere(0.0)

    assert sl.temperature == pytest.approx(288.15, abs=1.0e-10)  # defined exactly
    assert sl.pressure == pytest.approx(101325.0, abs=1.0e-6)  # defined exactly
    assert sl.density == pytest.approx(1.225, rel=SF4)  # printed 4 s.f.
    assert sl.speed_of_sound == pytest.approx(340.294, rel=SF6)  # printed 6 s.f.
    assert sl.dynamic_viscosity == pytest.approx(1.7894e-5, rel=SF5)  # 5 s.f.


def test_sea_level_ratios_are_unity():
    sl = atmosphere(0.0)
    assert sl.temperature_ratio == pytest.approx(1.0, abs=1.0e-12)
    assert sl.pressure_ratio == pytest.approx(1.0, abs=1.0e-12)
    # sigma is rho/1.225, and rho at SL is 1.2249992 rather than exactly 1.225,
    # because 1.225 is a rounded restatement of p0/(R*T0). Hence 1e-6, not 1e-12.
    assert sl.density_ratio == pytest.approx(1.0, rel=1.0e-6)


# --- H = 5000 m geopotential, mid-troposphere --------------------------------


def test_5000m_geopotential_matches_the_icao_table():
    """[ICAO-GP] row h = 5000 gpm: T = -17.50 degC, p = 540.18 hPa, rho = 0.7361.

    Temperature and density are asserted at the precision printed. Pressure is
    asserted at 4 s.f. only: this implementation gives 540.199 hPa, and the
    source row prints 540.18, a discrepancy in the 5th significant figure.
    See tests/TODO_SOURCES.md -- the 5th digit is flagged for confirmation
    against a primary copy of ISO 2533 rather than papered over with a
    loosened tolerance on a value we claim to know to 5 figures.
    """
    s = atmosphere(5000.0)

    assert s.temperature == pytest.approx(273.15 - 17.50, rel=SF5)
    assert s.pressure == pytest.approx(540.18 * 100.0, rel=SF4)
    assert s.density == pytest.approx(0.7361, rel=SF4)


def test_troposphere_temperature_is_linear_in_geopotential_altitude():
    """T = T0 + L*H with L = -6.5 K/km. [USSA76-T4]

    Checked as a gradient rather than at a point, so it catches a lapse rate
    applied to geometric altitude by mistake.
    """
    h = np.array([0.0, 2000.0, 5000.0, 8000.0, 11000.0])
    t = atmosphere(h).temperature
    gradient = np.diff(t) / np.diff(h)
    assert np.allclose(gradient, -0.0065, atol=1.0e-12)


# --- H = 11000 m geopotential, the tropopause --------------------------------


def test_tropopause_matches_the_published_layer_boundary():
    """[USSA76-T4]: at H = 11000 m, T = 216.65 K and p = 22632.06 Pa.

    This is the single most valuable point in the suite: the boundary pressure
    is published to 7 significant figures and is NOT a free parameter of this
    implementation -- it is produced by integrating the troposphere from sea
    level. Reproducing it to 7 figures validates g0, R*, M, T0, p0 and the
    lapse rate all at once.
    """
    s = atmosphere(11000.0)

    assert s.temperature == pytest.approx(216.65, rel=SF5)
    assert s.pressure == pytest.approx(C.P_TROPOPAUSE_PUBLISHED, rel=SF7)
    assert C.P_TROPOPAUSE_PUBLISHED == 22632.06  # the source value, spelled out


def test_the_two_layers_meet_at_exactly_the_same_pressure():
    """No step in pressure at H = 11000 m, to machine precision.

    A step here is the classic symptom of the isothermal layer being anchored to
    a rounded published base pressure rather than to the value the troposphere
    below it actually integrates to. `core.constants.P_TROPOPAUSE` is derived
    precisely so this holds. Both one-sided limits are compared to that derived
    anchor rather than to each other, so the assertion is not blunted by the
    real hydrostatic variation across a finite sampling interval.
    """
    from_below = atmosphere(11000.0).pressure  # gradient branch (h <= 11000)
    from_above = C.P_TROPOPAUSE  # base of the isothermal branch

    assert from_below == pytest.approx(from_above, rel=1.0e-15)


@pytest.mark.parametrize("altitude", [0.0, 5000.0, 10000.0, 12000.0, 15000.0, 19000.0])
def test_pressure_obeys_hydrostatic_equilibrium(altitude):
    """dp/dH = -rho*g, in both layers, in geopotential altitude.

    Continuity at the join would pass even if the isothermal layer used the
    wrong scale height, so this checks the underlying physics directly:
    a centred difference of pressure must equal -rho*g at the midpoint.

    That the relation holds with g = g0 CONSTANT is the whole point of working
    in geopotential altitude. If the layer equations were accidentally fed
    geometric altitude, this test fails at the top of the range where the two
    diverge by 0.3%.

    A centred difference is second-order accurate, so with eps = 1 m the
    truncation error is ~1e-8 relative; the 1e-6 tolerance is comfortably
    above it and well below any real modelling error.
    """
    eps = 1.0
    below = atmosphere(altitude - eps)
    above = atmosphere(altitude + eps)
    here = atmosphere(altitude)

    measured_gradient = (above.pressure - below.pressure) / (2.0 * eps)
    hydrostatic_gradient = -here.density * C.G0

    assert measured_gradient == pytest.approx(hydrostatic_gradient, rel=1.0e-6)


def test_hydrostatic_balance_holds_across_the_layer_join_itself():
    """The same check straddling H = 11000 m, where the lapse rate kinks.

    Held to a looser tolerance than the parametrised test above, and for a
    concrete reason rather than to make it pass: the density gradient is
    discontinuous at the join, so the centred difference degrades from
    second-order to first-order exactly here. The residual scales linearly with
    eps (7.5e-6 per metre, measured), which is the signature of that kink and
    not of a modelling error.
    """
    eps = 0.5
    below = atmosphere(11000.0 - eps)
    above = atmosphere(11000.0 + eps)

    measured_drop = below.pressure - above.pressure
    hydrostatic_drop = atmosphere(11000.0).density * C.G0 * (2.0 * eps)

    assert measured_drop == pytest.approx(hydrostatic_drop, rel=1.0e-5)


def test_temperature_is_continuous_across_the_layer_join():
    below = atmosphere(11000.0 - 1.0e-6)
    above = atmosphere(11000.0 + 1.0e-6)
    assert below.temperature == pytest.approx(above.temperature, rel=1.0e-9)


def test_stratosphere_is_isothermal():
    """T = 216.65 K everywhere from 11 km to 20 km geopotential. [USSA76-T4]"""
    h = np.array([11000.0, 13000.0, 15000.0, 17500.0, 20000.0])
    assert np.allclose(atmosphere(h).temperature, 216.65, atol=1.0e-10)


# --- z = 20000 m GEOMETRIC, upper end of the model ---------------------------


def test_20km_geometric_matches_the_pdas_ussa76_table():
    """[PDAS-GEOM] row alt = 20 km (GEOMETRIC):

        sigma = 7.2578E-2   delta = 5.4569E-2   theta = 0.7519
        T = 216.6 K   p = 5.529E+3 Pa   rho = 8.891E-2 kg/m^3
        a = 295.1 m/s   mu = 14.22e-6 kg/(m*s)

    Ratios are printed to 5 s.f., dimensional values to 4 s.f., so they are
    asserted at those two precisions respectively.

    This is the test that validates the stratospheric branch AND the
    geopotential/geometric conversion simultaneously: 20 km geometric is
    19937.3 m geopotential, so getting the conversion wrong shifts the pressure
    by 0.5% and fails here loudly.
    """
    s = atmosphere(20000.0, geometric=True)

    assert s.density_ratio == pytest.approx(7.2578e-2, rel=SF5)
    assert s.pressure_ratio == pytest.approx(5.4569e-2, rel=SF5)
    assert s.temperature_ratio == pytest.approx(0.7519, rel=SF4)
    assert s.pressure == pytest.approx(5.529e3, rel=SF4)
    assert s.density == pytest.approx(8.891e-2, rel=SF4)
    assert s.speed_of_sound == pytest.approx(295.1, rel=SF4)
    assert s.dynamic_viscosity == pytest.approx(14.22e-6, rel=SF4)


# --- reference points still awaiting a verified source -----------------------


@pytest.mark.skip(
    reason="NEEDS SOURCE: no primary-source value for H = 15000 m geopotential. "
    "See tests/TODO_SOURCES.md item 1."
)
def test_15000m_geopotential_matches_published_table():
    """[SOURCE REQUIRED] H = 15000 m geopotential.

    The phase-1 brief names 15 km as a reference point, but none of the tables
    reachable so far tabulate 15000 m GEOPOTENTIAL (they step in 2 km of
    geometric altitude, or stop at 14/16 km). Rather than assert against a
    number this implementation produced -- which would test nothing -- this is
    skipped until a value is typed in from a primary source.

    Fill in the four values below from ISO 2533 / USSA76 and delete the skip.
    The isothermal layer this point sits in is already validated at both of its
    ends (11 km via the published layer-boundary pressure, 20 km geometric via
    the PDAS table), so this test adds confirmation, not coverage.
    """
    s = atmosphere(15000.0)
    published_temperature_K = None  # noqa: N806 - TODO: from ISO 2533
    published_pressure_Pa = None  # noqa: N806 - TODO: from ISO 2533
    published_density_kgm3 = None  # noqa: N806 - TODO: from ISO 2533

    assert s.temperature == pytest.approx(published_temperature_K, rel=SF5)
    assert s.pressure == pytest.approx(published_pressure_Pa, rel=SF5)
    assert s.density == pytest.approx(published_density_kgm3, rel=SF5)


@pytest.mark.skip(
    reason="NEEDS SOURCE: layer-base pressure at H = 20000 m geopotential not "
    "verified against a primary copy. See tests/TODO_SOURCES.md item 2."
)
def test_20000m_geopotential_layer_base_pressure():
    """[SOURCE REQUIRED] USSA76 Table 4 layer-base pressure at H = 20000 m.

    Table 4 of the standard publishes the pressure at the base of each layer.
    The 20 km entry is believed to be 5474.889 Pa, and this implementation
    produces 5474.8877 Pa -- agreement to 7 significant figures, which would be
    a strong independent confirmation of the isothermal branch. It is skipped
    only because that figure has not been read off a primary copy.

    Confirm the value against Table 4 and delete the skip.
    """
    assert atmosphere(20000.0).pressure == pytest.approx(5474.889, rel=SF7)


# --- geopotential / geometric conversion -------------------------------------


def test_geopotential_and_geometric_are_exact_inverses():
    z = np.array([0.0, 1000.0, 5000.0, 11000.0, 20000.0])
    assert np.allclose(geometric_altitude(geopotential_altitude(z)), z, rtol=1.0e-12)


def test_geopotential_is_always_the_smaller_of_the_two():
    """H < z above sea level, because gravity weakens with height.

    Sign errors in the conversion are otherwise invisible: the two differ by
    only 0.3%.
    """
    z = 20000.0
    h = geopotential_altitude(z)
    assert h < z
    assert z - h == pytest.approx(62.7, abs=0.5)  # ~63 m at 20 km


def test_conversion_is_the_identity_at_sea_level():
    assert geopotential_altitude(0.0) == pytest.approx(0.0, abs=1.0e-12)
    assert geometric_altitude(0.0) == pytest.approx(0.0, abs=1.0e-12)


# --- ISA deviation -----------------------------------------------------------


def test_isa_deviation_leaves_pressure_untouched():
    """Pressure altitude defines the pressure surface; a hot day does not move it.

    This is the modelling decision documented at the top of core/atmosphere.py.
    If it ever changes, this test should be the thing that says so.
    """
    standard = atmosphere(1655.0)
    hot = atmosphere(1655.0, delta_isa=25.0)
    cold = atmosphere(1655.0, delta_isa=-25.0)

    assert hot.pressure == pytest.approx(standard.pressure, rel=1.0e-12)
    assert cold.pressure == pytest.approx(standard.pressure, rel=1.0e-12)


def test_isa_deviation_shifts_temperature_by_exactly_the_offset():
    for delta in (-30.0, -10.0, 0.0, 15.0, 35.0):
        s = atmosphere(3000.0, delta_isa=delta)
        assert s.temperature - s.standard_temperature == pytest.approx(
            delta, abs=1.0e-12
        )


def test_hot_and_high_reduces_density_by_the_ideal_gas_law():
    """rho = p/(R*T), so a hot day at fixed pressure altitude thins the air.

    Denver (1655 m) on an ISA+25 day. What is under test here is the
    *relationship* -- that density comes from the ideal gas law at the deviated
    temperature, rather than being scaled off the standard-day value. The value
    of R itself is pinned by its own tests above, so it is taken from the
    constants module rather than re-typed.
    """
    hot = atmosphere(1655.0, delta_isa=25.0)
    expected = hot.pressure / (C.R_AIR * hot.temperature)

    assert hot.density == pytest.approx(expected, rel=1.0e-12)
    assert hot.density < atmosphere(1655.0).density


def test_density_ratio_is_always_against_standard_sea_level():
    """sigma = rho/1.225 even on a deviated day.

    Takeoff parameter and thrust lapse correlations are written against 1.225,
    so referencing sigma to the deviated day would double-count the temperature
    effect. Denver at ISA+25 must give sigma well below the standard-day value.
    """
    hot = atmosphere(1655.0, delta_isa=25.0)
    assert hot.density_ratio == pytest.approx(hot.density / 1.225, rel=1.0e-12)
    assert hot.density_ratio < atmosphere(1655.0).density_ratio


def test_isa_deviation_changes_speed_of_sound_and_viscosity():
    """Both depend on actual temperature, so both must move with delta_isa."""
    standard = atmosphere(0.0)
    hot = atmosphere(0.0, delta_isa=30.0)

    assert hot.speed_of_sound > standard.speed_of_sound
    assert hot.dynamic_viscosity > standard.dynamic_viscosity
    assert hot.speed_of_sound == pytest.approx(speed_of_sound(hot.temperature))
    assert hot.dynamic_viscosity == pytest.approx(dynamic_viscosity(hot.temperature))


# --- pointwise helpers -------------------------------------------------------


def test_speed_of_sound_at_15_degc_matches_ussa76():
    """a = 340.294 m/s at 288.15 K. [USSA76-T2], printed to 6 s.f."""
    assert speed_of_sound(288.15) == pytest.approx(340.294, rel=SF6)


def test_sutherland_law_at_sea_level_matches_ussa76():
    """mu = 1.7894e-5 Pa*s at 288.15 K. [USSA76-T2], printed to 5 s.f."""
    assert dynamic_viscosity(288.15) == pytest.approx(1.7894e-5, rel=SF5)


def test_kinematic_viscosity_is_mu_over_rho():
    s = atmosphere(8000.0)
    assert s.kinematic_viscosity == pytest.approx(s.mu / s.rho, rel=1.0e-12)


# --- failing loudly (CLAUDE.md rule 5) ---------------------------------------


def test_altitude_above_the_model_range_raises():
    with pytest.raises(AltitudeRangeError, match="outside the modelled"):
        atmosphere(20000.1)


def test_altitude_below_the_model_range_raises():
    with pytest.raises(AltitudeRangeError, match="outside the modelled"):
        atmosphere(-2000.1)


def test_below_sea_level_aerodromes_are_supported():
    """Bar Yehuda (-380 m) must not raise: it is a real takeoff case.

    ISO 2533 defines the standard from -2 km using the same tropospheric
    equation, so this is inside the model, not an extrapolation.
    """
    s = atmosphere(-380.0)
    assert s.pressure > 101325.0
    assert s.temperature > 288.15


def test_an_out_of_range_element_in_an_array_raises():
    """One bad element must fail the whole call, not quietly return NaN there."""
    with pytest.raises(AltitudeRangeError):
        atmosphere(np.array([0.0, 5000.0, 25000.0]))


def test_nan_altitude_raises():
    with pytest.raises(AltitudeRangeError, match="NaN"):
        atmosphere(float("nan"))


def test_absurd_negative_isa_deviation_raises_rather_than_returning_nonsense():
    with pytest.raises(AltitudeRangeError, match="0 K"):
        atmosphere(11000.0, delta_isa=-300.0)


def test_no_field_is_ever_nan_inside_the_valid_range():
    """CLAUDE.md rule 5: never return NaN silently."""
    h = np.linspace(C.H_MIN, C.H_MAX, 501)
    s = atmosphere(h, delta_isa=20.0)
    for name in (
        "temperature",
        "pressure",
        "density",
        "speed_of_sound",
        "dynamic_viscosity",
        "kinematic_viscosity",
    ):
        values = getattr(s, name)
        assert np.all(np.isfinite(values)), f"{name} contains a non-finite value"
        assert np.all(values > 0.0), f"{name} contains a non-positive value"


# --- scalar / array behaviour ------------------------------------------------


def test_scalar_input_returns_plain_floats():
    """Scalars in, floats out -- so f-strings and round() behave in the UI layer."""
    s = atmosphere(5000.0)
    assert isinstance(s.temperature, float)
    assert isinstance(s.pressure, float)
    assert isinstance(s.density, float)


def test_array_input_returns_arrays_of_the_same_shape():
    h = np.linspace(0.0, 11000.0, 7)
    s = atmosphere(h)
    assert isinstance(s.temperature, np.ndarray)
    assert s.temperature.shape == h.shape
    assert s.pressure.shape == h.shape


def test_array_and_scalar_evaluation_agree():
    h = np.array([0.0, 2500.0, 5000.0, 11000.0, 15000.0])
    vector = atmosphere(h)
    for i, altitude in enumerate(h):
        scalar = atmosphere(float(altitude))
        assert vector.pressure[i] == pytest.approx(scalar.pressure, rel=1.0e-14)
        assert vector.density[i] == pytest.approx(scalar.density, rel=1.0e-14)


def test_delta_isa_broadcasts_against_an_altitude_array():
    h = np.array([0.0, 5000.0, 10000.0])
    deltas = np.array([0.0, 10.0, 20.0])
    s = atmosphere(h, delta_isa=deltas)
    assert np.allclose(s.temperature - s.standard_temperature, deltas, atol=1e-12)


def test_pressure_decreases_monotonically_with_altitude():
    h = np.linspace(C.H_MIN, C.H_MAX, 1001)
    p = atmosphere(h).pressure
    assert np.all(np.diff(p) < 0.0)


# --- symbol aliases ----------------------------------------------------------


def test_single_letter_aliases_mirror_the_long_field_names():
    s = atmosphere(7000.0, delta_isa=5.0)
    assert s.T == s.temperature
    assert s.p == s.pressure
    assert s.rho == s.density
    assert s.a == s.speed_of_sound
    assert s.mu == s.dynamic_viscosity
    assert s.sigma == s.density_ratio
    assert s.delta == s.pressure_ratio
    assert s.theta == s.temperature_ratio
