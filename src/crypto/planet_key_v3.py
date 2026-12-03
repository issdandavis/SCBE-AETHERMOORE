"""
@file planet_key_v3.py
@module crypto/planet_key_v3
@layer Layer 1, Layer 4
@component Planet key v3: layered (D_n) log-polar cells on unbounded octave sheets

Planet key v2 (planet_key.py) stays as it is; v3 is an alternative with a different key format.

What changes
    v2 snaps the radius, then each direction component, on square cells: a cube grid. Scaling a
    vector moves it straight into the nearest cube wall, so scaling was v2's weakest drift.

    v3 works in log-polar coordinates  w = (ln |v|, v/|v|).  Scaling moves only the first (radial)
    axis and rotation moves only the tangent axes, and one cell size h serves both (a uniform
    log-spiral grid, conformal). The cells are those of the checkerboard lattice D_{n+1} (integer
    points with an even sum): each radial layer is offset along the tangent axes so it sits over the
    gaps of the layer below, as petals layer. At the same key density as v2 its cells hold a larger
    ball (packing radius a/sqrt(2) against 1/2 for the cube), and the radial axis meets a cell corner
    instead of a wall.

Sheets past float64
    A vector is given as a float64 mantissa times 2**sheet, where sheet is any integer. The octave
    (the integer part of log2 |v|) is carried as a Python int, the in-sheet coordinate
    rho = ln(|v| / 2**octave) stays small, so no step ever overflows float64. sheet = 0 is an
    ordinary float64 vector.

Cell size per octave
    h = radial_step(octave) / 2**octave: 2**-48 once float64 is coarser than GRID_STEP (|v| past
    about 2**28), GRID_STEP / 2**octave nearer the core. As in v2, a cell spans about one radial step
    of v at every scale.

Equal key bits
    v3 must not gain tolerance by making cells bigger, so it is calibrated to v2's key count. A key
    surface slicing a cell tessellation meets (width along the normal) / volume cells per unit area.
    v2's cubes have side h0 * e**-rho inside an octave (fixed radial step, growing radius), so v2
    holds more keys in the outer half of each octave. v3 uses lattice scale a = 2**(-1/n) and cell
    size h0 * density_match(n), which give the same total number of keys per octave as v2 for
    n-component vectors (generic directions; the residual is measured in
    scripts/planet_key_v3_sweep.py).

Drift (code-offset helper), key and signing: as in v2. The helper records the octave offset and the
offset of the scaled point from its lattice point; it is public and should be signed (ML-DSA-65).
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Dict, List, Sequence, Tuple

from src.crypto.planet_key import (
    GRID_STEP,
    GUARD_BITS,
    OCTAVE_FLOOR,
    _int_bytes,
    hkdf_expand,
    hkdf_extract,
    radius_and_direction,
    snap,
)

_DOMAIN_V3 = b"scbe/planet-key/v3"
_RHO_FLOOR = -745.0  # ln of the smallest float64 subnormal: the in-sheet radius of the exact centre


def dn_decode(x: Sequence[float]) -> Tuple[int, ...]:
    """Nearest point of D_n (integer vectors with an even sum) to x (Conway and Sloane, SPLAG ch. 20).

    Round every coordinate; if the sum is odd, round the coordinate that was furthest from its
    integer the other way. Ties go to the lowest index, so the result is deterministic.
    """
    f = [math.floor(c + 0.5) for c in x]
    if sum(f) % 2 == 0:
        return tuple(f)
    i = max(range(len(x)), key=lambda j: abs(x[j] - f[j]))
    f[i] += 1 if x[i] > f[i] else -1
    return tuple(f)


def lattice_scale(n: int) -> float:
    """Scale of D_{n+1} that gives the same key density on the n-dimensional key surface as v2."""
    return 2.0 ** (-1.0 / n)


@dataclass(frozen=True)
class PlanetCoordsV3:
    octave: int
    point: Tuple[int, ...]

    def to_bytes(self) -> bytes:
        parts = [_DOMAIN_V3, _int_bytes(self.octave), struct.pack(">I", len(self.point))]
        parts.extend(_int_bytes(k) for k in self.point)
        return b"".join(parts)


@dataclass(frozen=True)
class PlanetHelperV3:
    octave_offset: float
    lattice_offsets: Tuple[float, ...]
    grid_step: float = GRID_STEP

    def to_bytes(self) -> bytes:
        n = len(self.lattice_offsets)
        return _DOMAIN_V3 + struct.pack(f">dId{n}d", self.octave_offset, n, self.grid_step, *self.lattice_offsets)


def _log2_split(rm: float, sheet: int) -> Tuple[int, float]:
    """log2 |v| = base + frac for v = mantissa * 2**sheet, clamped at OCTAVE_FLOOR as in v2."""
    if rm == 0.0:
        return 0, float(OCTAVE_FLOOR)
    frac = math.log2(rm)
    if sheet < OCTAVE_FLOOR - frac:  # exact int/float comparison, any size of sheet
        return 0, float(OCTAVE_FLOOR)
    return sheet, frac


def density_match(n: int) -> float:
    """Cell-size factor that gives v3 the same keys per octave as v2: (n ln2 / (2**(n/2) - 2**(-n/2)))**(1/n)."""
    return (n * math.log(2.0) / (2.0 ** (n / 2.0) - 2.0 ** (-n / 2.0))) ** (1.0 / n)


def cell_size(octave: int, grid_step: float = GRID_STEP) -> float:
    """Relative cell size h of an octave: radial_step(octave) / 2**octave."""
    if octave - GUARD_BITS >= math.log2(grid_step):
        return 2.0**-GUARD_BITS
    return math.ldexp(grid_step, -octave)


def _scaled_point(rm: float, u: Sequence[float], sheet: int, octave: int, grid_step: float) -> List[float]:
    """w = (rho, direction) / h for the agreed octave, rho = ln(|v| / 2**octave)."""
    h = cell_size(octave, grid_step) * density_match(len(u))
    x = math.ldexp(rm, sheet - octave) if rm > 0.0 else 0.0
    rho = math.log(x) if x > 0.0 else _RHO_FLOOR
    return [rho / h] + [c / h for c in u]


def enroll_v3(
    v: Sequence[float], sheet: int = 0, grid_step: float = GRID_STEP
) -> Tuple[PlanetCoordsV3, PlanetHelperV3]:
    """v3 coordinates of mantissa * 2**sheet, and the public helper for drift-tolerant rederivation."""
    rm, u = radius_and_direction(v)
    base, frac = _log2_split(rm, sheet)
    a_oct = snap(frac, 1.0)
    octave = base + a_oct
    w = _scaled_point(rm, u, sheet, octave, grid_step)
    a = lattice_scale(len(v))
    lam = dn_decode([c / a for c in w])
    helper = PlanetHelperV3(
        octave_offset=frac - a_oct,
        lattice_offsets=tuple(c - a * k for c, k in zip(w, lam)),
        grid_step=grid_step,
    )
    return PlanetCoordsV3(octave=octave, point=lam), helper


def rederive_v3(v: Sequence[float], helper: PlanetHelperV3, sheet: int = 0) -> PlanetCoordsV3:
    """v3 coordinates of a drifted copy of the enrolled vector, using the enrollment helper."""
    if len(v) + 1 != len(helper.lattice_offsets):
        raise ValueError("vector length does not match the helper")
    rm, u = radius_and_direction(v)
    base, frac = _log2_split(rm, sheet)
    octave = base + snap(frac - helper.octave_offset, 1.0)
    w = _scaled_point(rm, u, sheet, octave, helper.grid_step)
    a = lattice_scale(len(v))
    lam = dn_decode([(c - o) / a for c, o in zip(w, helper.lattice_offsets)])
    return PlanetCoordsV3(octave=octave, point=lam)


def reexpand_v3(coords: PlanetCoordsV3, grid_step: float = GRID_STEP) -> Tuple[List[float], int]:
    """Decode to (mantissa, sheet) with v = mantissa * 2**sheet, to within about one cell."""
    n = len(coords.point) - 1
    a = lattice_scale(n)
    h = cell_size(coords.octave, grid_step) * density_match(n)
    w = [a * k * h for k in coords.point]
    u = w[1:]
    norm_u = math.hypot(*u)
    if norm_u == 0.0:
        return [0.0] * n, coords.octave
    scale = math.exp(max(w[0], _RHO_FLOOR))
    return [scale * c / norm_u for c in u], coords.octave


def to_float64(mantissa: Sequence[float], sheet: int) -> List[float]:
    """mantissa * 2**sheet as float64 (inf or 0.0 where the value is out of float64 range)."""
    return [math.ldexp(c, sheet) for c in mantissa]


def cross_keys_v3(
    shared_secret: bytes, coords: PlanetCoordsV3, labels: Sequence[bytes] = (b"enc", b"mac")
) -> Dict[bytes, bytes]:
    """HKDF-Extract(salt = ML-KEM shared secret, IKM = v3 coordinate bytes), then HKDF-Expand per label."""
    prk = hkdf_extract(shared_secret, coords.to_bytes())
    return {label: hkdf_expand(prk, _DOMAIN_V3 + b"/" + label, 32) for label in labels}
