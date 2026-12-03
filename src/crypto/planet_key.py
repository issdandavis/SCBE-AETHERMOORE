"""
@file planet_key.py
@module crypto/planet_key
@layer Layer 1, Layer 4
@component Planet key: drift-checked binding of a context vector into an ML-KEM key

Cross a context vector with an ML-KEM shared secret to make a key, re-expand it, and check that
floating-point drift between the two parties does not change it.

Planet coordinates (nested regions)
    After the Layer 4 projection a vector v sits at hyperbolic radius d = 2|v|
    (formal/lean/SCBE/Geodesic.lean: tanhProject_radius). A float64 ball point cannot hold that place
    far out: tanh rounds to 1.0 near |v| = 19, and project_to_poincare_with_realm caps the radius at
    1 - 1e-9 (|v| about 10.7), so every farther vector in one direction is the same float64 point.
    The planet form never goes through the ball point. It records, outermost first:

        octave = round(log2 |v|)                         which float64 binade: the outer region
        steps  = |v| snapped to the octave's radial step (unbounded integer)
        shell, depth = divmod(steps, steps_per_shell)    core = 0, then outward
        direction = v/|v| snapped to cells of size 1/steps

    The radial step is GRID_STEP until float64 itself is coarser than that (|v| past about 2^28):
    from there it is 16 float64 ulps of the octave, so a one-ulp drift never changes the key at any
    scale. The angular cell shrinks as the shell grows (a map grid with constant ground resolution),
    so one cell spans about one radial step of v on every shell.

Drift (code-offset helper)
    Enrollment records, per coordinate, the offset of the true value from its grid point.
    Rederivation subtracts that offset before rounding, so a drift below half a step lands on the
    same grid point (formal/lean/SCBE/PlanetKey.lean: snap_tolerates_drift), and a drift of one full
    step lands elsewhere (snap_detects_step). Octave first, then radius, then direction: each level's
    step comes from the agreed level above it, so the helper never carries a step.
    The helper reveals where each coordinate sits inside its cell, not which cell. It is public;
    sign it (ML-DSA-65) so it cannot be swapped in transit.

Key
    PRK     = HKDF-Extract(salt = ML-KEM shared secret, IKM = canonical planet bytes)   (RFC 5869)
    subkeys = HKDF-Expand(PRK, info = label, 32)
    Secrecy comes from the ML-KEM shared secret. The planet bytes bind the key to the context.
"""

from __future__ import annotations

import hashlib
import hmac
import math
import struct
from dataclasses import dataclass
from typing import Dict, Iterable, Sequence, Tuple

GRID_STEP = 2.0**-20
STEPS_PER_SHELL = 2**20  # at the default grid, one unit of |v| (two of hyperbolic radius) per shell
OCTAVE_FLOOR = -64  # |v| below 2^-64 counts as the centre
GUARD_BITS = 48  # outer radial step = 2^(octave - 48) = 16 float64 ulps of the octave
_DOMAIN = b"scbe/planet-key/v2"


def snap(x: float, g: float) -> int:
    """Round half up, the same rounding as Lean's `round` (PlanetKey.lean)."""
    return math.floor(x / g + 0.5)


@dataclass(frozen=True)
class PlanetCoords:
    octave: int
    shell: int
    depth: int
    direction: Tuple[int, ...]

    @property
    def steps(self) -> int:
        return self.shell * STEPS_PER_SHELL + self.depth

    def to_bytes(self) -> bytes:
        parts = [_DOMAIN, _int_bytes(self.octave), _int_bytes(self.shell), _int_bytes(self.depth)]
        parts.append(struct.pack(">I", len(self.direction)))
        parts.extend(_int_bytes(k) for k in self.direction)
        return b"".join(parts)


@dataclass(frozen=True)
class PlanetHelper:
    octave_offset: float
    radius_offset: float
    direction_offsets: Tuple[float, ...]
    grid_step: float = GRID_STEP

    def to_bytes(self) -> bytes:
        n = len(self.direction_offsets)
        return struct.pack(
            f">ddId{n}d", self.octave_offset, self.radius_offset, n, self.grid_step, *self.direction_offsets
        )


def _int_bytes(k: int) -> bytes:
    """Length-prefixed two's-complement bytes: any integer, so shells have no ceiling."""
    raw = k.to_bytes((k.bit_length() + 8) // 8, "big", signed=True)
    return struct.pack(">I", len(raw)) + raw


def radius_and_direction(v: Sequence[float]) -> Tuple[float, Tuple[float, ...]]:
    """Radius |v| (half the hyperbolic radius of the projected point) and the unit direction."""
    n = math.hypot(*v)
    if n == 0.0:
        return 0.0, tuple(0.0 for _ in v)
    return n, tuple(float(x) / n for x in v)


def octave_of(r: float) -> float:
    return math.log2(max(r, 2.0**OCTAVE_FLOOR))


def radial_step(octave: int, grid_step: float = GRID_STEP) -> float:
    """GRID_STEP near the core; 16 float64 ulps of the octave once float64 is coarser than that."""
    return max(grid_step, 2.0 ** (octave - GUARD_BITS))


def direction_step(radius_steps: int) -> float:
    """Angular cell for a shell `radius_steps` radial steps out: one step of arc, 1 at the core."""
    return 1.0 / max(radius_steps, 1)


def _coords(octave: int, steps: int, direction: Iterable[int]) -> PlanetCoords:
    shell, depth = divmod(steps, STEPS_PER_SHELL)
    return PlanetCoords(octave=octave, shell=shell, depth=depth, direction=tuple(direction))


def enroll(v: Sequence[float], grid_step: float = GRID_STEP) -> Tuple[PlanetCoords, PlanetHelper]:
    """Planet coordinates of `v` and the public helper that makes rederivation drift-tolerant."""
    r, u = radius_and_direction(v)
    lv = octave_of(r)
    e = snap(lv, 1.0)
    gr = radial_step(e, grid_step)
    k = snap(r, gr)
    gu = direction_step(k)
    ks = [snap(c, gu) for c in u]
    helper = PlanetHelper(
        octave_offset=lv - e,
        radius_offset=r - k * gr,
        direction_offsets=tuple(c - kc * gu for c, kc in zip(u, ks)),
        grid_step=grid_step,
    )
    return _coords(e, k, ks), helper


def rederive(v: Sequence[float], helper: PlanetHelper) -> PlanetCoords:
    """Planet coordinates of a drifted copy of the enrolled vector, using the enrollment helper."""
    if len(v) != len(helper.direction_offsets):
        raise ValueError("vector length does not match the helper")
    r, u = radius_and_direction(v)
    e = snap(octave_of(r) - helper.octave_offset, 1.0)
    gr = radial_step(e, helper.grid_step)
    k = snap(r - helper.radius_offset, gr)
    gu = direction_step(k)
    ks = [snap(c - o, gu) for c, o in zip(u, helper.direction_offsets)]
    return _coords(e, k, ks)


def reexpand(coords: PlanetCoords, grid_step: float = GRID_STEP):
    """Decode planet coordinates back to a context vector (to within about one radial step)."""
    k = coords.steps
    gu = direction_step(k)
    u = [kc * gu for kc in coords.direction]
    norm_u = math.hypot(*u)
    if norm_u == 0.0:
        return [0.0 for _ in u]
    r = k * radial_step(coords.octave, grid_step)
    return [r * c / norm_u for c in u]


def hkdf_extract(salt: bytes, ikm: bytes) -> bytes:
    """RFC 5869 HKDF-Extract with SHA-256."""
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def hkdf_expand(prk: bytes, info: bytes, length: int) -> bytes:
    """RFC 5869 HKDF-Expand with SHA-256."""
    if length > 255 * 32:
        raise ValueError("HKDF-Expand length too large")
    out, block, counter = b"", b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        out += block
        counter += 1
    return out[:length]


def cross_keys(
    shared_secret: bytes, coords: PlanetCoords, labels: Sequence[bytes] = (b"enc", b"mac")
) -> Dict[bytes, bytes]:
    """Cross the ML-KEM shared secret with the planet coordinates, then re-expand into subkeys."""
    prk = hkdf_extract(shared_secret, coords.to_bytes())
    return {label: hkdf_expand(prk, _DOMAIN + b"/" + label, 32) for label in labels}
