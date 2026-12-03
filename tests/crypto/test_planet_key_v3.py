import itertools
import math

import numpy as np
import pytest

from src.crypto import planet_key as v2
from src.crypto.planet_key_v3 import (
    cell_size,
    cross_keys_v3,
    dn_decode,
    enroll_v3,
    reexpand_v3,
    rederive_v3,
    to_float64,
)


def _unit(rng, n):
    x = rng.standard_normal(n)
    return x / math.hypot(*x)


def test_dn_decode_is_the_nearest_even_sum_point():
    rng = np.random.default_rng(1)
    for n in (2, 3, 4, 5):
        for _ in range(300):
            x = rng.uniform(-5, 5, n)
            lam = dn_decode(list(x))
            assert sum(lam) % 2 == 0
            base = np.floor(x).astype(int)
            best = min(
                float(np.sum((x - (base + np.array(d))) ** 2))
                for d in itertools.product(range(-1, 3), repeat=n)
                if (sum(base) + sum(d)) % 2 == 0
            )
            assert float(np.sum((x - np.array(lam)) ** 2)) == pytest.approx(best, abs=1e-12)


@pytest.mark.parametrize("dim", [1, 2, 6, 12])
def test_enroll_then_rederive_is_stable_at_every_scale(dim):
    rng = np.random.default_rng(dim)
    for norm in (1e-30, 1e-3, 0.5, 1.0, 7.0, 1e9, 1e12, 1e100, 1e300):
        for _ in range(20):
            v = norm * _unit(rng, dim)
            coords, helper = enroll_v3(v)
            assert rederive_v3(v, helper) == coords
            assert rederive_v3(np.nextafter(v, np.inf), helper) == coords


def test_sheet_form_equals_the_float64_vector_wherever_both_exist():
    rng = np.random.default_rng(2)
    checked = 0
    for sheet in range(-60, 1000, 7):
        m = _unit(rng, 6) * rng.uniform(0.5, 4)
        f = np.ldexp(m, sheet)
        if not np.all(np.isfinite(f)) or math.hypot(*f) in (0.0, math.inf):
            continue
        assert enroll_v3(m, sheet=sheet)[0] == enroll_v3(f)[0]
        checked += 1
    assert checked > 100


def test_sheets_past_float64_keep_distinct_keys_and_tolerate_drift():
    rng = np.random.default_rng(3)
    for sheet in (1100, 10**6, 10**18, 2**80):
        m = _unit(rng, 6)
        coords, helper = enroll_v3(m, sheet=sheet)
        assert len({enroll_v3(m, sheet=sheet + d)[0] for d in (-1, 0, 1)}) == 3
        assert rederive_v3(m * (1 + 2.0**-50), helper, sheet=sheet) == coords
        assert coords.octave == sheet + round(math.log2(math.hypot(*m)))


def test_scaling_drift_that_breaks_v2_mostly_keeps_v3():
    """v2 snaps the radius on a cube wall: a scaling past half its radial step always changes the key."""
    rng = np.random.default_rng(4)
    kept2 = kept3 = 0
    trials = 400
    for _ in range(trials):
        r = math.exp(rng.uniform(math.log(0.05), math.log(1e300)))
        v = r * _unit(rng, 6)
        c2, h2 = v2.enroll(v)
        c3, h3 = enroll_v3(v)
        eps = 0.6 * v2.radial_step(c2.octave) / r
        kept2 += v2.rederive(v * (1 + eps), h2) == c2
        kept3 += rederive_v3(v * (1 + eps), h3) == c3
    assert kept2 == 0
    assert kept3 >= 0.85 * trials


def test_reexpand_returns_the_vector_within_a_cell():
    rng = np.random.default_rng(5)
    for _ in range(200):
        v = math.exp(rng.uniform(math.log(0.05), math.log(1e300))) * _unit(rng, 6)
        coords, _ = enroll_v3(v)
        back = np.array(to_float64(*reexpand_v3(coords)))
        r = math.hypot(*v)
        assert math.hypot(*(back / r - v / r)) < 4 * cell_size(coords.octave)


def test_v3_keys_are_domain_separated_from_v2():
    v = np.array([0.3, -1.2, 0.8, 2.0, 0.1, -0.5])
    ss = bytes(range(32))
    assert cross_keys_v3(ss, enroll_v3(v)[0])[b"enc"] != v2.cross_keys(ss, v2.enroll(v)[0])[b"enc"]


def test_ml_kem_ml_dsa_round_trip_with_drift_v3():
    oqs = pytest.importorskip("oqs")
    bob = oqs.KeyEncapsulation("ML-KEM-768")
    bob_pk = bob.generate_keypair()
    signer = oqs.Signature("ML-DSA-65")
    signer_pk = signer.generate_keypair()
    rng = np.random.default_rng(6)
    for _ in range(20):
        v = math.exp(rng.uniform(math.log(0.05), math.log(5.0))) * _unit(rng, 6)
        ct, ss_alice = oqs.KeyEncapsulation("ML-KEM-768").encap_secret(bob_pk)
        coords, helper = enroll_v3(v)
        signature = signer.sign(ct + helper.to_bytes())
        assert oqs.Signature("ML-DSA-65").verify(ct + helper.to_bytes(), signature, signer_pk)
        ss_bob = bob.decap_secret(ct)
        drifted = v + rng.uniform(-1e-9, 1e-9, v.size)
        assert cross_keys_v3(ss_bob, rederive_v3(drifted, helper)) == cross_keys_v3(ss_alice, coords)
        tampered = bytearray(helper.to_bytes())
        tampered[-1] ^= 1
        assert not oqs.Signature("ML-DSA-65").verify(ct + bytes(tampered), signature, signer_pk)
