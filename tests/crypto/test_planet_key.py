"""Planet key: drift tolerance, nested shells past float64, re-expansion, and the ML-KEM/ML-DSA round trip."""

import math

import numpy as np
import pytest

from src.crypto.planet_key import (
    GRID_STEP,
    cross_keys,
    enroll,
    hkdf_expand,
    hkdf_extract,
    radial_step,
    reexpand,
    rederive,
)


def test_hkdf_rfc5869_case_1():
    prk = hkdf_extract(bytes(range(13)), b"\x0b" * 22)
    assert prk.hex() == "077709362c2e32df0ddc3f0dc47bba6390b6c73bb50f9c3122ec844ad7c2b3e5"
    okm = hkdf_expand(prk, bytes(range(0xF0, 0xFA)), 42)
    assert okm.hex() == ("3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865")


def _vectors(n, seed, lo=0.05, hi=5.0, dim=6):
    rng = np.random.default_rng(seed)
    norms = np.exp(rng.uniform(math.log(lo), math.log(hi), size=n))
    dirs = rng.standard_normal((n, dim))
    return rng, dirs / np.linalg.norm(dirs, axis=1, keepdims=True) * norms[:, None]


def test_drift_below_tolerance_keeps_coords():
    rng, vecs = _vectors(500, 1)
    for v in vecs:
        coords, helper = enroll(v)
        assert rederive(v + rng.uniform(-1e-7, 1e-7, v.size), helper) == coords


def test_one_ulp_drift_keeps_coords_at_every_scale():
    rng = np.random.default_rng(2)
    for scale in (1e-3, 1.0, 1e3, 1e9, 1e12, 1e100, 1e300):
        for _ in range(50):
            u = rng.standard_normal(6)
            v = scale * u / np.linalg.norm(u)
            coords, helper = enroll(v)
            nudged = np.nextafter(v, np.where(rng.random(6) < 0.5, -np.inf, np.inf))
            assert rederive(nudged, helper) == coords


def test_drift_of_several_steps_changes_coords():
    """The check can fail: a radial move of 3 steps is a different context."""
    _, vecs = _vectors(200, 3)
    changed = 0
    for v in vecs:
        coords, helper = enroll(v)
        r = np.linalg.norm(v)
        moved = v * (1 + 3 * radial_step(coords.octave) / r)
        changed += rederive(moved, helper) != coords
    assert changed == 200


def test_far_points_stay_distinct_where_the_ball_point_collapses():
    u = np.array([0.6, -0.8, 0.0, 0.0, 0.0, 0.0])
    norms = [11.0, 12.0, 15.0, 20.0, 50.0, 100.0, 1e3, 1e6, 1e12, 1e100, 1e300]
    keys = {cross_keys(bytes(32), enroll(n * u)[0])[b"enc"] for n in norms}
    assert len(keys) == len(norms)
    octaves = [enroll(n * u)[0].octave for n in norms]
    assert octaves == sorted(octaves)


def test_reexpand_returns_the_vector_within_a_step():
    _, vecs = _vectors(500, 4)
    for v in vecs:
        coords, _ = enroll(v)
        back = np.array(reexpand(coords))
        assert np.linalg.norm(back - v) <= 4 * GRID_STEP * math.sqrt(v.size)


def test_different_shared_secret_gives_different_key():
    coords, _ = enroll(np.array([0.3, 0.1, -0.2, 0.5, 0.0, 0.9]))
    assert cross_keys(bytes(32), coords) != cross_keys(b"\x01" + bytes(31), coords)


def test_ml_kem_ml_dsa_round_trip_with_drift():
    oqs = pytest.importorskip("oqs")
    bob = oqs.KeyEncapsulation("ML-KEM-768")
    bob_pk = bob.generate_keypair()
    signer = oqs.Signature("ML-DSA-65")
    signer_pk = signer.generate_keypair()
    rng, vecs = _vectors(50, 5)
    for v in vecs:
        ct, ss_alice = oqs.KeyEncapsulation("ML-KEM-768").encap_secret(bob_pk)
        coords, helper = enroll(v)
        signature = signer.sign(ct + helper.to_bytes())
        assert oqs.Signature("ML-DSA-65").verify(ct + helper.to_bytes(), signature, signer_pk)
        ss_bob = bob.decap_secret(ct)
        v_bob = v + rng.uniform(-1e-8, 1e-8, v.size)
        assert cross_keys(ss_bob, rederive(v_bob, helper)) == cross_keys(ss_alice, coords)
        tampered = bytearray(helper.to_bytes())
        tampered[0] ^= 1
        assert not oqs.Signature("ML-DSA-65").verify(ct + bytes(tampered), signature, signer_pk)
