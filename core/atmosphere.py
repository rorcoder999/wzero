"""International Standard Atmosphere, 0-20 km, with an ISA temperature deviation.

Implements the U.S. Standard Atmosphere 1976 / ISO 2533 model over its first two
layers (troposphere and lower stratosphere), which together span -2 km to 20 km
geopotential altitude. All defining constants live in `core.constants` with their
source; this module contains only the layer equations.

Units
-----
Everything in and out of this module is SI:
    altitude              m (geopotential unless `geometric=True`)
    temperature           K
    delta_isa             K (a temperature *difference*)
    pressure              Pa
    density               kg/m^3
    speed of sound        m/s
    dynamic viscosity     Pa*s  (= kg/(m*s))
    kinematic viscosity   m^2/s
Use `core.units` at the boundary if the caller works in feet or degrees F.

Geopotential vs geometric altitude
----------------------------------
The layer equations of the standard are written in *geopotential* altitude H,
which absorbs the variation of gravity with height. Aircraft altimeters read
pressure altitude, which is a geopotential quantity, so geopotential is the
natural default for sizing work. Pass `geometric=True` when you have a true
geometric height z (e.g. a terrain elevation); the difference is about 0.3% of
altitude (~63 m at 20 km) and is not negligible against 4-significant-figure
tables.

ISA deviation (delta_isa)
-------------------------
The hot-and-high case. The convention used here is the standard aircraft
performance one:

    p(H)  is UNCHANGED by delta_isa.
        Pressure altitude is what the altimeter defines; a hot day does not
        move the pressure surface the aircraft is flying on.
    T(H)  = T_std(H) + delta_isa
    rho   = p / (R * T)               -> falls as the day gets hotter
    a, mu are evaluated at the ACTUAL temperature T.
    sigma = rho / RHO0, always against the sea-level *standard* density 1.225,
        never against the sea-level density of the deviated day. Takeoff and
        thrust-lapse correlations are all written against 1.225.

This is what makes a hot-and-high takeoff constraint come out right, and it is
the piece most student tools get wrong by scaling pressure with temperature.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from core.constants import (
    BETA_S,
    G0,
    GAMMA,
    H_MAX,
    H_MIN,
    H_TROPOPAUSE,
    P0,
    P_TROPOPAUSE,
    R_AIR,
    R_EARTH,
    RHO0,
    S_SUTHERLAND,
    T0,
    T_TROPOPAUSE,
    TROPOSPHERE_LAPSE,
)
from core.exceptions import AltitudeRangeError

__all__ = [
    "AtmosphereState",
    "atmosphere",
    "geopotential_altitude",
    "geometric_altitude",
    "speed_of_sound",
    "dynamic_viscosity",
]


# --- altitude conversions ----------------------------------------------------


def geopotential_altitude(z: Any) -> Any:
    """Geometric altitude z [m] -> geopotential altitude H [m].

    H = r*z / (r + z)   [USSA76 Part 1, Eq. 18]
    """
    z = np.asarray(z, dtype=float)
    return _unwrap(R_EARTH * z / (R_EARTH + z), z)


def geometric_altitude(h: Any) -> Any:
    """Geopotential altitude H [m] -> geometric altitude z [m].

    z = r*H / (r - H)   [USSA76 Part 1, Eq. 19]
    """
    h = np.asarray(h, dtype=float)
    return _unwrap(R_EARTH * h / (R_EARTH - h), h)


# --- pointwise property functions -------------------------------------------


def speed_of_sound(temperature: Any) -> Any:
    """Speed of sound [m/s] from temperature [K].

    a = sqrt(gamma * R * T)   [USSA76 Part 1, Eq. 50]
    """
    t = np.asarray(temperature, dtype=float)
    return _unwrap(np.sqrt(GAMMA * R_AIR * t), t)


def dynamic_viscosity(temperature: Any) -> Any:
    """Dynamic viscosity [Pa*s] from temperature [K], via the Sutherland law.

    mu = beta * T^1.5 / (T + S)   [USSA76 Part 1, Eq. 51]

    Depends on temperature alone, so an ISA-deviated day has a genuinely
    different viscosity and therefore a different Reynolds number.
    """
    t = np.asarray(temperature, dtype=float)
    return _unwrap(BETA_S * t**1.5 / (t + S_SUTHERLAND), t)


# --- the state ---------------------------------------------------------------


@dataclass(frozen=True)
class AtmosphereState:
    """Atmospheric properties at one altitude (field-wise, at an array of them).

    Every field is SI. The `*_ratio` fields are against the sea-level *standard*
    values (T0, P0, RHO0), not against sea level on the deviated day.
    """

    geopotential_altitude: Any
    geometric_altitude: Any
    delta_isa: Any
    temperature: Any
    standard_temperature: Any
    pressure: Any
    density: Any
    temperature_ratio: Any
    pressure_ratio: Any
    density_ratio: Any
    speed_of_sound: Any
    dynamic_viscosity: Any
    kinematic_viscosity: Any

    # Conventional single-letter aliases, so downstream sizing code can read
    # like the textbook equations it implements.
    @property
    def T(self) -> Any:  # noqa: N802 - matches the symbol used in the equations
        """Temperature [K]."""
        return self.temperature

    @property
    def p(self) -> Any:
        """Pressure [Pa]."""
        return self.pressure

    @property
    def rho(self) -> Any:
        """Density [kg/m^3]."""
        return self.density

    @property
    def a(self) -> Any:
        """Speed of sound [m/s]."""
        return self.speed_of_sound

    @property
    def mu(self) -> Any:
        """Dynamic viscosity [Pa*s]."""
        return self.dynamic_viscosity

    @property
    def sigma(self) -> Any:
        """Density ratio rho/1.225 [-]."""
        return self.density_ratio

    @property
    def delta(self) -> Any:
        """Pressure ratio p/101325 [-]."""
        return self.pressure_ratio

    @property
    def theta(self) -> Any:
        """Temperature ratio T/288.15 [-]."""
        return self.temperature_ratio


def atmosphere(
    altitude: Any,
    delta_isa: Any = 0.0,
    *,
    geometric: bool = False,
) -> AtmosphereState:
    """Evaluate the standard atmosphere.

    Parameters
    ----------
    altitude:
        Altitude in metres. Geopotential by default; pass ``geometric=True`` to
        supply a geometric height instead. Scalar or array-like.
    delta_isa:
        Temperature deviation from standard, in kelvin (equivalently degrees
        Celsius, since it is a difference). ``+15`` is "ISA+15", a hot day.
        Scalar or array-like broadcastable against ``altitude``.
    geometric:
        Treat ``altitude`` as geometric rather than geopotential.

    Returns
    -------
    AtmosphereState
        Scalar fields for scalar input, ``numpy`` arrays for array input.

    Raises
    ------
    AltitudeRangeError
        If any altitude falls outside the validity range of the model
        (-2000 m to 20000 m geopotential). The model is not extrapolated past
        its layer definitions.

    """
    alt = np.asarray(altitude, dtype=float)
    d_isa = np.asarray(delta_isa, dtype=float)

    h = np.asarray(geopotential_altitude(alt) if geometric else alt, dtype=float)

    _check_range(h)

    t_std = _standard_temperature(h)
    p = _standard_pressure(h, t_std)

    t = t_std + d_isa
    if np.any(t <= 0.0):
        raise AltitudeRangeError(
            "delta_isa drives absolute temperature to <= 0 K (standard "
            f"temperature here is {float(np.min(t_std)):.2f} K). "
            "Check the sign and magnitude of the ISA deviation."
        )

    rho = p / (R_AIR * t)
    a = np.sqrt(GAMMA * R_AIR * t)
    mu = BETA_S * t**1.5 / (t + S_SUTHERLAND)

    z = alt if geometric else np.asarray(geometric_altitude(h), dtype=float)

    return AtmosphereState(
        geopotential_altitude=_unwrap(h, alt),
        geometric_altitude=_unwrap(z, alt),
        delta_isa=_unwrap(np.broadcast_to(d_isa, np.shape(alt)), alt),
        temperature=_unwrap(t, alt),
        standard_temperature=_unwrap(t_std, alt),
        pressure=_unwrap(p, alt),
        density=_unwrap(rho, alt),
        temperature_ratio=_unwrap(t / T0, alt),
        pressure_ratio=_unwrap(p / P0, alt),
        density_ratio=_unwrap(rho / RHO0, alt),
        speed_of_sound=_unwrap(a, alt),
        dynamic_viscosity=_unwrap(mu, alt),
        kinematic_viscosity=_unwrap(mu / rho, alt),
    )


# --- internals ---------------------------------------------------------------


def _check_range(h: np.ndarray) -> None:
    """Raise if any geopotential altitude is outside the modelled layers."""
    if not np.all(np.isfinite(h)):
        raise AltitudeRangeError("Altitude contains NaN or infinity.")
    lo, hi = float(np.min(h)), float(np.max(h))
    if lo < H_MIN or hi > H_MAX:
        offender = lo if lo < H_MIN else hi
        raise AltitudeRangeError(
            f"Geopotential altitude {offender:.1f} m is outside the modelled "
            f"range [{H_MIN:.0f}, {H_MAX:.0f}] m. This model covers the "
            "troposphere and lower stratosphere only (USSA76 layers 1-2); "
            "extending it means adding the next layer from Table 4 of the "
            "standard, widening H_MAX, and adding a reference test for it."
        )


def _standard_temperature(h: np.ndarray) -> np.ndarray:
    """Standard (undeviated) temperature [K] at geopotential altitude h [m].

    Troposphere:   T = T0 + L*H              [USSA76 Part 1, Eq. 23]
    Stratosphere:  T = 216.65 (isothermal)   [USSA76 Part 1, Table 4]
    """
    return np.where(
        h <= H_TROPOPAUSE,
        T0 + TROPOSPHERE_LAPSE * h,
        T_TROPOPAUSE,
    )


def _standard_pressure(h: np.ndarray, t_std: np.ndarray) -> np.ndarray:
    """Standard pressure [Pa] at geopotential altitude h [m].

    Gradient layer (L != 0):   p = p_b * (T_b / T)^(g0 / (R*L))
                               written here as p0 * (T/T0)^(-g0/(R*L))
                                                     [USSA76 Part 1, Eq. 33a]
    Isothermal layer (L == 0): p = p_b * exp(-g0*(H - H_b) / (R*T_b))
                                                     [USSA76 Part 1, Eq. 33b]

    Both branches are evaluated (numpy `where`) and then selected. Neither is
    singular anywhere in [H_MIN, H_MAX], so this is safe: the troposphere
    expression stays well away from T = 0 (158 K at 20 km), and the exponential
    is bounded.
    """
    exponent = -G0 / (TROPOSPHERE_LAPSE * R_AIR)
    p_gradient = P0 * (t_std / T0) ** exponent
    p_isothermal = P_TROPOPAUSE * np.exp(
        -G0 * (h - H_TROPOPAUSE) / (R_AIR * T_TROPOPAUSE)
    )
    return np.where(h <= H_TROPOPAUSE, p_gradient, p_isothermal)


def _unwrap(value: np.ndarray, reference: np.ndarray) -> Any:
    """Return a plain float when the caller passed a scalar, else an array.

    Keeps `atmosphere(0.0).density` a float (so `round()` and f-strings behave)
    while still letting the constraint module pass in an array of altitudes.
    """
    arr = np.asarray(value, dtype=float)
    if np.ndim(reference) == 0:
        return float(arr)
    return np.broadcast_to(arr, np.shape(reference)).astype(float)
