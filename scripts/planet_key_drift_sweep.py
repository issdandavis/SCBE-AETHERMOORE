"""Drift sweep for src/crypto/planet_key.py with real ML-KEM-768 and ML-DSA-65 (liboqs).

Alice binds context vector v into a key; Bob recomputes the context with drift (v' = v + noise) and
must reach the same key. Three bindings are compared:

    raw    : HKDF over the float64 bytes of the projected ball point (project_to_poincare_with_realm)
    grid   : HKDF over the ball point snapped to the grid, no helper
    planet : HKDF over planet coordinates rederived with the signed code-offset helper

Usage: PYTHONPATH=. python scripts/planet_key_drift_sweep.py [--n 2000] [--out receipt.json]
"""

from __future__ import annotations

import argparse
import json
import math
import struct

import numpy as np
import oqs

from src.crypto.dual_lattice_integration import project_to_poincare_with_realm
from src.crypto.planet_key import (
    GRID_STEP,
    cross_keys,
    enroll,
    hkdf_extract,
    reexpand,
    rederive,
    snap,
)


def key_raw(ss: bytes, v: np.ndarray) -> bytes:
    u, _ = project_to_poincare_with_realm(v)
    return hkdf_extract(ss, np.asarray(u, dtype=">f8").tobytes())


def key_grid(ss: bytes, v: np.ndarray) -> bytes:
    u, _ = project_to_poincare_with_realm(v)
    return hkdf_extract(ss, b"".join(struct.pack(">q", snap(float(c), GRID_STEP)) for c in u))


def drifted(v: np.ndarray, delta: float, rng: np.random.Generator) -> np.ndarray:
    if delta == 0.0:  # one-ulp drift: step each component to a neighbouring float
        return np.nextafter(v, np.where(rng.random(v.size) < 0.5, -np.inf, np.inf))
    return v + rng.uniform(-delta, delta, size=v.size)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=20261203)
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)

    kem_name, sig_name = "ML-KEM-768", "ML-DSA-65"
    bob = oqs.KeyEncapsulation(kem_name)
    bob_pk = bob.generate_keypair()
    alice_sig = oqs.Signature(sig_name)
    alice_sig_pk = alice_sig.generate_keypair()
    verifier = oqs.Signature(sig_name)

    dim = 6
    norms = np.exp(rng.uniform(math.log(0.05), math.log(5.0), size=args.n))
    dirs = rng.standard_normal((args.n, dim))
    vecs = dirs / np.linalg.norm(dirs, axis=1, keepdims=True) * norms[:, None]

    deltas = [0.0, 1e-12, 1e-9, 1e-8, 3e-8, 1e-7, 1e-6, 1e-5]
    match = {name: {str(d): 0 for d in deltas} for name in ("raw", "grid", "planet")}
    kem_ok = sig_ok = tamper_rejected = 0
    reexpand_err = []

    for v in vecs:
        ct, ss_alice = oqs.KeyEncapsulation(kem_name).encap_secret(bob_pk)
        ss_bob = bob.decap_secret(ct)
        kem_ok += ss_alice == ss_bob
        coords, helper = enroll(v)
        signed = ct + helper.to_bytes()
        signature = alice_sig.sign(signed)
        sig_ok += verifier.verify(signed, signature, alice_sig_pk)
        bad = helper.to_bytes()
        bad = bad[:4] + bytes([bad[4] ^ 1]) + bad[5:]
        tamper_rejected += not verifier.verify(ct + bad, signature, alice_sig_pk)

        k_raw, k_grid = key_raw(ss_alice, v), key_grid(ss_alice, v)
        k_planet = cross_keys(ss_alice, coords)[b"enc"]
        reexpand_err.append(float(np.linalg.norm(np.array(reexpand(coords)) - v)))
        for d in deltas:
            v2 = drifted(v, d, rng)
            match["raw"][str(d)] += key_raw(ss_bob, v2) == k_raw
            match["grid"][str(d)] += key_grid(ss_bob, v2) == k_grid
            match["planet"][str(d)] += cross_keys(ss_bob, rederive(v2, helper))[b"enc"] == k_planet

    # Past the float64 ball edge: one direction, growing norms.
    far_norms = [11.0, 12.0, 15.0, 20.0, 50.0, 100.0, 1e3, 1e6, 1e12, 1e100, 1e300]
    u0 = rng.standard_normal(dim)
    u0 /= np.linalg.norm(u0)
    ss_far = bytes(32)
    far = {
        "raw": len({key_raw(ss_far, n * u0) for n in far_norms}),
        "grid": len({key_grid(ss_far, n * u0) for n in far_norms}),
        "planet": len({cross_keys(ss_far, enroll(n * u0)[0])[b"enc"] for n in far_norms}),
        "planet_octave_shell": [(enroll(n * u0)[0].octave, enroll(n * u0)[0].shell) for n in far_norms],
    }

    # Drift on far points: does the planet key still hold where the ball point has collapsed?
    far_drift = {}
    for n in (1e3, 1e6, 1e9, 1e12, 1e15, 1e100, 1e300):
        row = {}
        for d in (0.0, 1e-9, 1e-7):
            ok = 0
            for _ in range(200):
                u = rng.standard_normal(dim)
                v = n * u / np.linalg.norm(u)
                coords, helper = enroll(v)
                ok += rederive(drifted(v, d, rng), helper) == coords
            row["1ulp" if d == 0.0 else str(d)] = ok / 200
        far_drift[f"{n:g}"] = row

    receipt = {
        "schema": "scbe-planet-key-drift-sweep/v1",
        "n": args.n,
        "seed": args.seed,
        "grid_step": GRID_STEP,
        "kem": kem_name,
        "sig": sig_name,
        "kem_shared_secret_equal": f"{kem_ok}/{args.n}",
        "helper_signature_verified": f"{sig_ok}/{args.n}",
        "tampered_helper_rejected": f"{tamper_rejected}/{args.n}",
        "drift_key_match_fraction": {
            name: {("1ulp" if d == "0.0" else d): round(c / args.n, 4) for d, c in row.items()}
            for name, row in match.items()
        },
        "far_points_distinct_keys_of_11": far,
        "far_points_planet_match_fraction_200_each": far_drift,
        "reexpand_max_error": max(reexpand_err),
        "reexpand_max_error_over_norm": max(e / float(np.linalg.norm(v)) for e, v in zip(reexpand_err, vecs)),
    }
    print(json.dumps(receipt, indent=2))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(receipt, fh, indent=2)


if __name__ == "__main__":
    main()
