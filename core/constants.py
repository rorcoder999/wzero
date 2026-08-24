"""Physical and standard-atmosphere constants.

All values are the *defining* constants of the standard named in each docstring.
They are definitions, not measurements or regressions, so they are exact as
written. Per CLAUDE.md rule 2, each carries its source.

Sources
-------
[USSA76]  U.S. Standard Atmosphere, 1976. NOAA/NASA/USAF, NOAA-S/T 76-1562.
          Part 1, Section 1.2.4 "Primary Constants" and Table 2.
[ISO2533] ISO 2533:1975, Standard Atmosphere. Identical to the ICAO Standard
          Atmosphere (ICAO Doc 7488) over -2 km to 32 km geopotential.

USSA76 and ISO 2533 share identical defining constants and identical layer
definitions over 0-32 km, so the two are interchangeable for this model's range.
"""

from __future__ import annotations

# --- Primary constants -------------------------------------------------------

G0 = 9.80665
"""Standard acceleration of free fall, m/s^2. [USSA76 Part 1 Sec 1.2.4]

Also the conversion factor between geopotential metres and m^2/s^2.
"""

R_STAR = 8314.32
"""Universal gas constant, J/(kmol*K). [USSA76 Part 1 Sec 1.2.4]

NOTE: this is the 1976 value, NOT the current CODATA value (8314.462...).
The standard is *defined* with 8314.32; using CODATA here would shift every
tabulated pressure in the 5th significant figure and break the reference tests.
"""

M_AIR = 28.9644
"""Mean molar mass of dry air at sea level, kg/kmol. [USSA76 Part 1 Sec 1.2.4]

CAREFUL. There are two molar masses in circulation and they differ in the 7th
significant figure:

    28.9644    as printed in the USSA76 primary constants  -> R = 287.053072
    28.96442   implied by the R = 287.05287 that ICAO and ISO 2533 quote

Which one is used shifts every tabulated pressure by about 9e-7 relative. This
model uses 28.9644, the value the standard actually prints, because it is the
one consistent with the standard's own tables: it reproduces the published
tropopause pressure of 22632.06 Pa to 1.8e-7, whereas 28.96442 lands 8.6e-7
away. See `tests/test_atmosphere.py::test_specific_gas_constant_is_the_one_the_
ussa76_tables_were_built_with`, which is the assertion protecting this choice.
"""

R_AIR = R_STAR / M_AIR
"""Specific gas constant for dry air, J/(kg*K). Works out to 287.053072...

[USSA76 Part 1 Sec 1.2.4] prints 287.053 (6 s.f.). ICAO and ISO 2533 quote
287.05287, which corresponds to the slightly different molar mass discussed in
the `M_AIR` docstring above.
"""

GAMMA = 1.4
"""Ratio of specific heats for dry air, dimensionless. [USSA76 Part 1 Sec 1.3.10]"""

R_EARTH = 6356766.0
"""Effective Earth radius for the geopotential/geometric conversion, m.
[USSA76 Part 1 Sec 1.2.4]

This is not the physical mean radius; it is the value that makes geopotential
altitude consistent with G0 at 45 degrees 32' 33" latitude.
"""

# --- Sutherland's law for dynamic viscosity ----------------------------------

BETA_S = 1.458e-6
"""Sutherland's law coefficient, kg/(s*m*K^0.5). [USSA76 Part 1 Eq. 51]"""

S_SUTHERLAND = 110.4
"""Sutherland's law constant, K. [USSA76 Part 1 Eq. 51]"""

# --- Sea-level reference values ----------------------------------------------

T0 = 288.15
"""Sea-level standard temperature, K. [USSA76 Table 2] (= 15 degC)"""

P0 = 101325.0
"""Sea-level standard pressure, Pa. [USSA76 Table 2]"""

RHO0 = 1.225
"""Sea-level standard density, kg/m^3. [USSA76 Table 2]

The standard defines this value; it also falls out of P0/(R_AIR*T0) to 7
significant figures, which `tests/test_atmosphere.py` asserts as a consistency
check on the constants above.
"""

A0 = 340.294
"""Sea-level standard speed of sound, m/s. [USSA76 Table 2] Quoted to 6 s.f."""

MU0 = 1.7894e-5
"""Sea-level standard dynamic viscosity, Pa*s. [USSA76 Table 2] Quoted to 5 s.f."""

# --- Atmospheric layers (geopotential altitude) ------------------------------
# (base geopotential altitude H_b [m], base temperature T_b [K],
#  temperature gradient dT/dH [K/m])
#
# [USSA76 Part 1 Table 4] / [ISO2533 Table 4]. Only the layers this model
# covers are listed; extending past 20 km means adding the next row AND
# widening H_MAX, AND adding a reference test for the new layer.

TROPOSPHERE_LAPSE = -0.0065
"""Tropospheric temperature gradient, K/m. [USSA76 Table 4] (= -6.5 K/km)"""

H_TROPOPAUSE = 11000.0
"""Geopotential altitude of the tropopause, m. [USSA76 Table 4]"""

T_TROPOPAUSE = 216.65
"""Temperature at and above the tropopause (to 20 km geopotential), K.

[USSA76 Table 4]. Exact by definition: T0 + TROPOSPHERE_LAPSE * H_TROPOPAUSE
= 288.15 - 71.50 = 216.65 K.
"""

P_TROPOPAUSE = P0 * (T_TROPOPAUSE / T0) ** (-G0 / (TROPOSPHERE_LAPSE * R_AIR))
"""Pressure at the tropopause (H = 11000 m geopotential), Pa. Works out to
22632.0640.

DERIVED, not tabulated -- deliberately. Integrating the troposphere up from sea
level and using the result as the base of the isothermal layer makes the model
exactly continuous at the join. Anchoring the upper layer to the *rounded*
published figure (22632.06) instead would put a 4e-3 Pa step at 11 km: harmless
numerically, but it means the two layers no longer describe one atmosphere, and
a discontinuity in dp/dh propagates into any climb-segment integration built on
top of it later.

Deriving it also promotes the published figure from an input to a check. See
`P_TROPOPAUSE_PUBLISHED` below.
"""

P_TROPOPAUSE_PUBLISHED = 22632.06
"""Published tropopause pressure, Pa. [USSA76 Part 1 Table 1] / [ISO2533]

Reference value only -- nothing in `core/` computes with it. It exists so the
test suite can check that integrating from the primary constants lands on the
number the standard prints. That single assertion validates g0, R*, M, T0, p0
and the lapse rate simultaneously, to 7 significant figures.
"""

# --- Model validity range ----------------------------------------------------

H_MIN = -2000.0
"""Lower bound of the model, m geopotential.

[ISO2533] defines the standard from -2 km, using the same tropospheric equation.
Kept below zero deliberately: below-sea-level aerodromes (e.g. Bar Yehuda,
-380 m) are real takeoff cases and must not raise.
"""

H_MAX = 20000.0
"""Upper bound of the model, m geopotential.

The next layer boundary in the standard is 20 km, above which the gradient
becomes +1.0 K/km. Requests above this raise rather than silently extrapolating
the isothermal layer.
"""
