# Planet key v3: layered log-polar cells on octave sheets

`src/crypto/planet_key_v3.py` adds an alternative to planet key v2 (`src/crypto/planet_key.py`, unchanged). Receipt: [`2026-12-03-planet-key-v3-sweep.json`](2026-12-03-planet-key-v3-sweep.json), from `PYTHONPATH=. python scripts/planet_key_v3_sweep.py --n 2000 --trials 300`.

## Where the idea came from

The design comes from three pictures:

- **A logarithmic curve with a lateral line.** In w = (ln |v|, v/|v|), scaling a vector moves along the radial axis and rotating it moves along the tangent axes. One cell size can serve both directions, which gives a uniform log-spiral grid.
- **Petals layering.** Each radial layer of cells is shifted along the tangent axes so that it sits over the gaps of the layer below. The checkerboard lattice D_{n+1} (integer points with an even sum) does exactly this.
- **Nested regions past float64.** A vector is given as a float64 mantissa times 2^sheet, where the sheet is any integer. The octave is carried as a Python int, so no step overflows.

## Equal key bits

v3 must not gain tolerance by making its cells bigger, so it is calibrated to v2's key count.

- A key surface that slices a cell tessellation meets (cell width along the normal) / (cell volume) cells per unit area.
- v2's cells shrink across each octave, because its radial step is fixed while r doubles.
- v3 uses lattice scale 2^(-1/n) and cell factor `density_match(n)`. Together these give the same keys per octave as v2.
- A direct count checks the calibration: the same random points, spread over one full octave and a small cap of directions, were keyed by both versions.

| Vector length | v2 keys | v3 keys | v3 / v2 | Predicted |
|---|---|---|---|---|
| 3 | 1,313 | 1,443 | 1.099 | 1.000 |
| 3 | 1,218 | 1,385 | 1.137 | 1.086 |
| 3 | 1,222 | 1,417 | 1.160 | 1.132 |
| 6 | 11,691 | 12,007 | 1.027 | 1.000 |
| 6 | 9,975 | 10,135 | 1.016 | 1.000 |

v3 always has at least as many keys as v2, so none of the gains below come from coarser cells.

## Drift tolerance

The table gives the relative drift each version tolerates before its key changes. Each figure is found by bisection on the real `enroll`/`rederive`, over 300 vectors per row. The ratio is v3 / v2; the medians are paired per vector, and the worst case is the minimum over the 300 vectors.

| Region | Drift | Median ratio | v3 better in | v2 worst | v3 worst |
|---|---|---|---|---|---|
| 6 components, \|v\| 0.05–5 | scaling | **1.61** | 300/300 | 1.01e-7 | 1.91e-7 |
| | rotation | 0.93 | 115/300 | 1.10e-7 | 1.39e-7 |
| | random direction | 0.95 | 120/300 | 1.22e-7 | 1.42e-7 |
| 6 components, \|v\| 1e9–1e300 | scaling | **1.67** | 300/300 | 1.22e-15 | 2.33e-15 |
| | rotation | 0.93 | 113/300 | 1.35e-15 | 2.03e-15 |
| | random direction | 0.96 | 126/300 | 1.44e-15 | 1.98e-15 |
| 12 components, \|v\| 0.05–5 | scaling | **1.60** | 300/300 | 9.62e-8 | 1.90e-7 |
| | rotation | 0.91 | 101/300 | 1.34e-7 | 1.59e-7 |
| | random direction | 0.89 | 83/300 | 1.10e-7 | 1.56e-7 |
| 12 components, \|v\| 1e9–1e300 | scaling | **1.67** | 300/300 | 1.22e-15 | 2.55e-15 |
| | rotation | 0.90 | 103/300 | 1.56e-15 | 2.24e-15 |
| | random direction | 0.91 | 101/300 | 1.77e-15 | 2.18e-15 |

v3 is a trade, not a strict win:

- **Scaling is 1.6–1.7× more tolerant.** v3 wins on every vector. v2's radius snaps against a cube wall; in v3 the radial axis points at a cell corner.
- **The worst case improves in every row:**
  - scaling: 1.9–2.1×
  - rotation: 1.18–1.51×
  - random direction: 1.17–1.42×

  v3's cells have a larger inscribed ball, and they do not change size across an octave.
- **Typical sideways drift is 4–11% less tolerant.** At equal key bits, v3's cells are about 0.8 of v2's nominal side. That is the price of evening out v2's denser outer half of each octave.

## Real ML-KEM-768 and ML-DSA-65 (liboqs), 2,000 vectors of 6 components, |v| 0.05–5

- **KEM:** shared secrets were equal in 2000/2000.
- **Signing:** signed v3 helpers verified in 2000/2000, and tampered helpers were rejected in 2000/2000.
- **Absolute uniform drift on each component:**
  - from 1 ulp up to 1e-7, both versions kept the key in 100% of cases;
  - at 1e-6, v2 kept it in 1.3% and v3 in 0.8%.

## Sheets past float64

- **Agreement with ordinary vectors:** wherever the vector fits in float64, the sheet form gives the same coordinates as an ordinary vector in 820/820 cases.
- **Far sheets:** at sheets 1,100, 10^6, 10^18, 2^80 and 10^30 (100 vectors each):
  - adjacent sheets gave distinct keys in 100/100;
  - a scaling of 2^-50 kept the key in 100/100;
  - a rotation of 2^-50 kept the key in 100/100.
- **Reexpansion:** the largest relative error over \|v\| 0.05–1e300 is 1.1e-6.

## Which to use

v2 stays the default; v3 is an alternative with its own key format and domain (`scbe/planet-key/v3`).

- **Choose v3** when the expected drift is mostly scaling (gain, units or normalization), when the worst case matters more than the typical case, or when magnitudes can pass float64.
- **Keep v2** when the drift is mostly isotropic noise and the typical case is what counts.

Planet keys are not one of the four claim-bearing mechanisms.
