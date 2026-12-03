"""Planet key v3 (layered D_n log-polar cells, octave sheets) against v2, at equal key bits.

1. Key count: v2 and v3 keys over the same random points (one full octave, a small cap of directions); predicted ratio
   2 M(u0) / sum|u0| with M = max(max|u|, sum|u|/2), equal to 1 for generic directions. Checks the calibration.
2. Drift tolerance by bisection on the real enroll/rederive: scaling, rotation and random-direction drift, relative to
   |v|, for 6- and 12-component vectors in the core (|v| 0.05..5) and far out (|v| 1e9..1e300).
3. Real ML-KEM-768 + ML-DSA-65: n vectors, signed helpers, absolute drift as in planet_key_drift_sweep.py.
4. Sheets: v3 on mantissa * 2**sheet equals v3 on the float64 vector wherever it fits; far sheets keep distinct keys
   and tolerate drift.

Usage: PYTHONPATH=. python scripts/planet_key_v3_sweep.py [--n 2000] [--out receipt.json]
"""

from __future__ import annotations

import argparse
import json
import math
import statistics

import numpy as np
import oqs

from src.crypto import planet_key as v2
from src.crypto import planet_key_v3 as v3


def nrm(x) -> float:
    """Overflow-safe Euclidean norm (numpy squares first and overflows past about 1e154)."""
    return math.hypot(*(float(c) for c in np.ravel(x)))


def unit(rng: np.random.Generator, n: int) -> np.ndarray:
    x = rng.standard_normal(n)
    return x / nrm(x)


def perp(rng: np.random.Generator, v: np.ndarray) -> np.ndarray:
    u = v / nrm(v)
    t = rng.standard_normal(v.size)
    t -= t.dot(u) * u
    return t / nrm(t)


def first_break(same, hi: float) -> float:
    """Smallest drift size (bisection in log space) at which `same` turns False."""
    if same(hi):
        return hi
    lo = 1e-300
    for _ in range(200):
        mid = math.sqrt(lo * hi)
        if same(mid):
            lo = mid
        else:
            hi = mid
        if hi / lo < 1 + 1e-4:
            break
    return hi


def key_count(rng: np.random.Generator, n: int, samples: int, grid_step: float, cap_cells: float) -> dict:
    u0 = unit(rng, n)
    h0 = grid_step  # octave 0: v2's cell is grid_step / r, v3's cell_size is grid_step
    basis = np.linalg.svd(np.vstack([u0, rng.standard_normal((n - 1, n))]))[2][1:]  # tangent basis at u0
    k2, k3 = set(), set()
    for _ in range(samples):
        rho = rng.uniform(-math.log(2) / 2, math.log(2) / 2)
        t = rng.standard_normal(n - 1)
        t *= cap_cells * h0 * rng.random() ** (1 / (n - 1)) / nrm(t)
        u = u0 + t @ basis
        v = math.exp(rho) * u / nrm(u)
        k2.add(v2.enroll(v, grid_step)[0])
        k3.add(v3.enroll_v3(v, grid_step=grid_step)[0])
    m = max(np.abs(u0).max(), np.abs(u0).sum() / 2)
    return {
        "n": n,
        "samples": samples,
        "v2_keys": len(k2),
        "v3_keys": len(k3),
        "ratio_v3_over_v2": round(len(k3) / len(k2), 4),
        "predicted": round(2 * m / np.abs(u0).sum(), 4),
    }


def tolerance_table(rng: np.random.Generator, n: int, lo: float, hi: float, trials: int) -> dict:
    out = {}
    for kind in ("scale", "rotate", "random"):
        t2, t3 = [], []
        for _ in range(trials):
            r = math.exp(rng.uniform(math.log(lo), math.log(hi)))
            v = r * unit(rng, n)
            w = perp(rng, v) if kind == "rotate" else unit(rng, n)

            def moved(e, v=v, w=w):
                if kind == "scale":
                    return v * (1 + e)
                if kind == "rotate":
                    return nrm(v) * (math.cos(e) * v / nrm(v) + math.sin(e) * w)
                return v + e * nrm(v) * w

            c2, h2 = v2.enroll(v)
            c3, h3 = v3.enroll_v3(v)
            t2.append(first_break(lambda e: v2.rederive(moved(e), h2) == c2, 0.5))
            t3.append(first_break(lambda e: v3.rederive_v3(moved(e), h3) == c3, 0.5))
        ratio = [b / a for a, b in zip(t2, t3)]
        out[kind] = {
            "v2_median": statistics.median(t2),
            "v3_median": statistics.median(t3),
            "v2_p5": float(np.percentile(t2, 5)),
            "v3_p5": float(np.percentile(t3, 5)),
            "v2_min": min(t2),
            "v3_min": min(t3),
            "median_ratio_v3_over_v2": round(statistics.median(ratio), 4),
            "v3_wins_of": f"{sum(r > 1 for r in ratio)}/{trials}",
        }
    return out


def drifted(v: np.ndarray, delta: float, rng: np.random.Generator) -> np.ndarray:
    if delta == 0.0:
        return np.nextafter(v, np.where(rng.random(v.size) < 0.5, -np.inf, np.inf))
    return v + rng.uniform(-delta, delta, size=v.size)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--trials", type=int, default=300)
    ap.add_argument("--seed", type=int, default=20261203)
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    receipt = {"schema": "scbe-planet-key-v3-sweep/v1", "seed": args.seed}

    receipt["key_count"] = [key_count(rng, 3, 150_000, 2.0**-5, 3.0) for _ in range(3)]
    receipt["key_count"] += [key_count(rng, 6, 400_000, 2.0**-4, 2.0) for _ in range(2)]
    for n in (6, 12):
        mc = [unit(rng, n) for _ in range(20000)]
        receipt[f"generic_direction_share_n{n}"] = sum(np.abs(u).sum() / 2 >= np.abs(u).max() for u in mc) / len(mc)

    receipt["tolerance_relative"] = {
        f"n{n}_{name}": tolerance_table(rng, n, lo, hi, args.trials)
        for n in (6, 12)
        for name, lo, hi in (("core", 0.05, 5.0), ("far", 1e9, 1e300))
    }

    kem_name, sig_name = "ML-KEM-768", "ML-DSA-65"
    bob = oqs.KeyEncapsulation(kem_name)
    bob_pk = bob.generate_keypair()
    alice_sig = oqs.Signature(sig_name)
    alice_sig_pk = alice_sig.generate_keypair()
    verifier = oqs.Signature(sig_name)
    deltas = [0.0, 1e-12, 1e-9, 1e-8, 3e-8, 1e-7, 1e-6]
    match = {name: {d: 0 for d in deltas} for name in ("v2", "v3")}
    kem_ok = sig_ok = tamper_rejected = 0
    norms = np.exp(rng.uniform(math.log(0.05), math.log(5.0), size=args.n))
    for r in norms:
        v = r * unit(rng, 6)
        ct, ss_a = oqs.KeyEncapsulation(kem_name).encap_secret(bob_pk)
        ss_b = bob.decap_secret(ct)
        kem_ok += ss_a == ss_b
        c2, h2 = v2.enroll(v)
        c3, h3 = v3.enroll_v3(v)
        signed = ct + h3.to_bytes()
        sig = alice_sig.sign(signed)
        sig_ok += verifier.verify(signed, sig, alice_sig_pk)
        bad = bytearray(h3.to_bytes())
        bad[-1] ^= 1
        tamper_rejected += not verifier.verify(ct + bytes(bad), sig, alice_sig_pk)
        k2, k3 = v2.cross_keys(ss_a, c2)[b"enc"], v3.cross_keys_v3(ss_a, c3)[b"enc"]
        for d in deltas:
            vd = drifted(v, d, rng)
            match["v2"][d] += v2.cross_keys(ss_b, v2.rederive(vd, h2))[b"enc"] == k2
            match["v3"][d] += v3.cross_keys_v3(ss_b, v3.rederive_v3(vd, h3))[b"enc"] == k3
    receipt["crypto"] = {
        "n": args.n,
        "kem": kem_name,
        "sig": sig_name,
        "kem_shared_secret_equal": f"{kem_ok}/{args.n}",
        "helper_signature_verified": f"{sig_ok}/{args.n}",
        "tampered_helper_rejected": f"{tamper_rejected}/{args.n}",
        "absolute_drift_key_match_fraction": {
            name: {("1ulp" if d == 0.0 else str(d)): round(c / args.n, 4) for d, c in row.items()}
            for name, row in match.items()
        },
    }

    agree = total = 0
    for o in range(-60, 1000, 13):
        for _ in range(10):
            m = unit(rng, 6) * rng.uniform(0.5, 4)
            f = np.ldexp(m, o)
            if not np.all(np.isfinite(f)) or nrm(f) in (0.0, math.inf):
                continue
            total += 1
            agree += v3.enroll_v3(m, sheet=o)[0] == v3.enroll_v3(f)[0]
    far = {}
    for o in (1100, 10**6, 10**18, 2**80, 10**30):
        distinct = ok_scale = ok_rot = 0
        for _ in range(100):
            m = unit(rng, 6)
            c, h = v3.enroll_v3(m, sheet=o)
            distinct += len({v3.enroll_v3(m, sheet=o + d)[0] for d in (-1, 0, 1)}) == 3
            ok_scale += v3.rederive_v3(m * (1 + 2.0**-50), h, sheet=o) == c
            w = perp(rng, m)
            ok_rot += v3.rederive_v3(math.cos(2.0**-50) * m + math.sin(2.0**-50) * w, h, sheet=o) == c
        far[str(o)] = {
            "adjacent_sheets_distinct": f"{distinct}/100",
            "scale_2^-50_kept": f"{ok_scale}/100",
            "rotate_2^-50_kept": f"{ok_rot}/100",
        }
    errs = []
    for _ in range(500):
        v = math.exp(rng.uniform(math.log(0.05), math.log(1e300))) * unit(rng, 6)
        mant, sh = v3.reexpand_v3(v3.enroll_v3(v)[0])
        errs.append(float(nrm(np.ldexp(np.array(mant), sh) / nrm(v) - v / nrm(v))))
    receipt["sheets"] = {
        "equal_to_float64_enroll": f"{agree}/{total}",
        "far": far,
        "reexpand_max_relative_error": max(errs),
    }

    text = json.dumps(receipt, indent=1, default=str)
    print(text)
    if args.out:
        with open(args.out, "x", encoding="utf-8") as fh:  # receipts are never overwritten
            fh.write(text + "\n")


if __name__ == "__main__":
    main()
