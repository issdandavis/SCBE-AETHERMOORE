"""Recompute the claims on three Notion pages: Theorem 2, Theorem 4, Chapter 4 (Formal Security Proofs)."""

import math
import statistics
import time
import timeit
import tracemalloc
from itertools import combinations

import numpy as np

PHI = (1 + 5**0.5) / 2
rng = np.random.default_rng(20261203)
out = {}


def H(d, R):
    return R ** (d * d)


def d_hyp(u, v):
    a = 1 + 2 * np.dot(u - v, u - v) / ((1 - np.dot(u, u)) * (1 - np.dot(v, v)))
    return float(np.arccosh(max(a, 1.0)))


def mobius_add(a, u):
    au, aa, uu = np.dot(a, u), np.dot(a, a), np.dot(u, u)
    return ((1 + 2 * au + uu) * a + (1 - aa) * u) / (1 + 2 * au + aa * uu)


# ---------------- Theorem 2: realification ----------------
def realify(c):
    return np.concatenate([np.real(c), np.imag(c)])


errs = []
for _ in range(1000):
    D = int(rng.integers(1, 64))
    c = rng.standard_normal(D) + 1j * rng.standard_normal(D)
    c2 = rng.standard_normal(D) + 1j * rng.standard_normal(D)
    a, b = rng.standard_normal(2)
    errs.append(abs(np.linalg.norm(realify(c)) - np.linalg.norm(c)) / np.linalg.norm(c))
    errs.append(np.max(np.abs(realify(a * c + b * c2) - (a * realify(c) + b * realify(c2)))))
out["thm2_isometry_linearity_max_err"] = max(errs)
c = rng.standard_normal(64) + 1j * rng.standard_normal(64)
x = realify(c)
tracemalloc.start()
realify(c)
_, peak = tracemalloc.get_traced_memory()
tracemalloc.stop()
out["thm2_shares_memory_with_input"] = bool(np.shares_memory(x, c))
out["thm2_peak_alloc_bytes_D64"] = peak
for D in (64, 256):
    cc = rng.standard_normal(D) + 1j * rng.standard_normal(D)
    t = min(timeit.repeat(lambda: realify(cc), number=20000, repeat=5)) / 20000
    out[f"thm2_realify_ns_D{D}"] = round(t * 1e9)

# ---------------- Theorem 4: harmonic wall ----------------
out["thm4_table_R2"] = {d: (round(2**d, 3), round(H(d, 2), 3), round(H(d, 2) / 2**d, 3)) for d in (0.5, 1, 2, 3, 4, 5)}
out["thm4_exponent_ratio_d3_d4"] = (9 / 3, 16 / 4)
out["thm4_H(0.2,phi)"] = H(0.2, PHI)
out["thm4_H(3,phi)"] = H(3, PHI)
out["thm4_tiers_at_d1_phi"] = {"R^(d^2)": PHI, "R^(3d^2)": PHI**3, "R^(6d^2)": PHI**6}
out["thm4_R_needed_for_518400_at_tier6"] = 518400 ** (1 / 6)
out["thm4_overflow_d"] = {
    name: math.sqrt(math.log(np.finfo(float).max) / math.log(R))
    for name, R in (("phi", PHI), ("2", 2.0), ("2.5", 2.5), ("10", 10.0))
}
out["float64_dH_cap"] = d_hyp(np.array([np.nextafter(1.0, 0.0)]), np.array([0.0]))
out["thm4_disk_area_over_pi_d2"] = {d: 2 * math.pi * (math.cosh(d) - 1) / (math.pi * d * d) for d in (0.1, 1, 3, 5, 10)}


def descend(mu, u, R=PHI, iters=10000):
    """Gradient descent on H(d_H(u, mu), R) itself, Armijo backtracking, kept inside the ball."""

    def f(p):
        return H(d_hyp(p, mu), R) if np.dot(p, p) < 1 else math.inf

    def grad(p):
        uu, mm = np.dot(p, p), np.dot(mu, mu)
        diff = p - mu
        A = 1 + 2 * np.dot(diff, diff) / ((1 - uu) * (1 - mm))
        if A <= 1 + 1e-15:
            return np.zeros_like(p)
        d = math.acosh(A)
        gA = 2 / (1 - mm) * (2 * diff / (1 - uu) + 2 * np.dot(diff, diff) * p / (1 - uu) ** 2)
        return H(d, R) * math.log(R) * 2 * d / math.sqrt(A * A - 1) * gA

    for k in range(iters):
        if d_hyp(u, mu) < 1e-3:
            return k
        g = grad(u)
        t, fu = 1.0, f(u)
        while f(u - t * g) > fu - 1e-4 * t * np.dot(g, g):
            t /= 2
        u = u - t * g
    return None


steps = []
for _ in range(50):
    mu = rng.standard_normal(12)
    mu *= 0.5 * rng.random() / np.linalg.norm(mu)
    e = rng.standard_normal(12)
    e /= np.linalg.norm(e)
    u0 = mobius_add(mu, math.tanh(5 / 2) * e)  # start at d_H = 5
    steps.append(descend(mu, u0))
out["thm4_gd_from_d5_converged_of_50"] = sum(s is not None for s in steps)
out["thm4_gd_steps_median_max"] = (
    statistics.median(s for s in steps if s is not None),
    max(s for s in steps if s is not None),
)

# ---------------- Chapter 4 ----------------
out["ch4_R^(0.5^2)_R10"] = H(0.5, 10)
out["ch4_R^0.5_R10"] = 10**0.5
out["ch4_total_cost"] = 1e4 * 3.16 * 2**128
planck_t, age_s = 5.391247e-44, 13.787e9 * 365.25 * 86400
out["ch4_planck_times_in_universe_age"] = age_s / planck_t
out["ch4_budget_over_needed"] = (age_s / planck_t) / (1e4 * 3.16 * 2**128)
omega_11 = 2 * math.pi**6 / math.gamma(6)  # area of the unit sphere S^11 in R^12
out["ch4_sphere_area_d0.5_n12"] = omega_11 * math.sinh(0.5) ** 11
out["ch4_2^128_over_2e3_log2"] = math.log2(2**128 / 2e3)
out["ch4_H(0.9,10)"] = H(0.9, 10)
out["ch4_grover_sqrt_H(0.9,10)"] = math.sqrt(H(0.9, 10))


def bft_faults_tolerated(K):
    k = math.ceil(2 * K / 3)
    # safety: any two quorums share more than f members; liveness: K - f honest members still form a quorum
    min_overlap = min(len(set(a) & set(b)) for a in combinations(range(K), k) for b in combinations(range(K), k))
    return k, max(f for f in range(K) if min_overlap > f and K - f >= k) if min_overlap > 0 else 0


out["ch4_bft_K_kappa_f"] = {K: bft_faults_tolerated(K) for K in range(3, 8)}

errs, times = [], []
for _ in range(10000):
    mu = rng.standard_normal(12)
    mu *= 0.99 * rng.random() / np.linalg.norm(mu)
    e = rng.standard_normal(12)
    e /= np.linalg.norm(e)
    dstar = float(rng.uniform(0.01, 8))
    t0 = time.perf_counter()
    u = mobius_add(mu, math.tanh(dstar / 2) * e)
    times.append(time.perf_counter() - t0)
    errs.append(abs(d_hyp(mu, u) - dstar) / dstar)
out["ch4_point_at_distance_rel_err_max"] = max(errs)
out["ch4_point_at_distance_us_median"] = statistics.median(times) * 1e6

col = []
for _ in range(10000):
    mu = rng.standard_normal(12)
    mu *= 0.9 * rng.random() / np.linalg.norm(mu)
    e1, e2 = rng.standard_normal(12), rng.standard_normal(12)
    e1, e2 = e1 / np.linalg.norm(e1), e2 / np.linalg.norm(e2)
    s = math.tanh(float(rng.uniform(0.05, 4)))
    u1, u2 = mobius_add(mu, s * e1), mobius_add(mu, s * e2)
    col.append(abs(d_hyp(mu, u1) - d_hyp(mu, u2)) / d_hyp(mu, u1))
out["ch4_distance_collision_pairs_rel_diff_max"] = max(col)

try:
    import oqs

    sig = oqs.Signature("ML-DSA-65")
    pk = sig.generate_keypair()
    msg = b"u|action|timestamp|nonce" * 4
    s = sig.sign(msg)
    v = oqs.Signature("ML-DSA-65")
    vt = [timeit.timeit(lambda: v.verify(msg, s, pk), number=1) for _ in range(3000)]
    st = [timeit.timeit(lambda: sig.sign(msg), number=1) for _ in range(1000)]
    out["ch4_mldsa65_verify_us_median"] = statistics.median(vt) * 1e6
    out["ch4_mldsa65_sign_us_median"] = statistics.median(st) * 1e6
    out["ch4_verifies_per_s_per_core"] = 1 / statistics.median(vt)
    out["ch4_mldsa65_claimed_nist_level"] = sig.details["claimed_nist_level"]
    out["ch4_mlkem768_claimed_nist_level"] = oqs.KeyEncapsulation("ML-KEM-768").details["claimed_nist_level"]
except ImportError:
    out["oqs"] = "missing"

for k, val in out.items():
    print(f"{k}: {val}")
