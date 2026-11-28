# Audio Field Observable Bridge

Date: 2026-05-31

## Claim Boundary

Audio is a wave-observation lane. This bridge does **not** claim that arbitrary
sound can reveal an arbitrary magnetic field. It extracts acoustic observables
and only emits magnetic or field-coupling proxies when a physical context is
declared.

## Research Basis

- SCBE already has Layer 14 Audio Axis telemetry: frame energy, spectral
  centroid, spectral flux, high-frequency ratio, and audio stability.
- Magnetoelastic research gives a real bridge between strain/acoustic phonons
  and magnetization in magnetic materials.
- Magnetosonic plasma waves give a real bridge between compressibility, sound
  speed, Alfven speed, propagation angle, and magnetic pressure.
- NASA plasma-wave communication is usually sonification of electric/magnetic
  field measurements, not ordinary air sound in vacuum.

## Product Use

The implementation lives in `python/scbe/audio_field_observables.py`.

It extracts:

- `energy_log`
- `spectral_centroid_hz`
- `spectral_bandwidth_hz`
- `high_frequency_ratio`
- `stability`
- `dispersion_proxy`
- `reverberation_decay_s`
- `modal_count`
- `phase_wrap_count`
- `field_coupling_proxy`, only for declared `magnetoelastic` or
  `magnetosonic` models

This can later be inserted into reaction packets as an observable relation lane:

```text
audio frame
-> acoustic observables
-> declared model-bound field proxy
-> quasi-integer recoupling
-> reaction packet receipt
```

## Stellar Modal Regulator

The octave mapping is now connected to a bounded, executable controller in
`src/symphonic_cipher/audio/stellar_modal_regulator.py`:

```text
stellar frequency in Hz
-> nearest octave-derived carrier
-> separately powered actuator command u(t)
-> fixed damped oscillator bank
-> modal energy, selectivity, and energy-ledger measurements
-> registered multi-seed control gate
```

The bank uses the explicit equation

```text
x_i'' + 2*zeta*omega_i*x_i' + omega_i^2*x_i = coupling_i*u(t)
```

and runs four otherwise identical arms:

- resonant drive at the target mode;
- detuned sinusoidal drive with the same command effort;
- seeded broadband drive with the same command effort; and
- no drive.

The driven arms match `integral(u(t)^2 dt)`. Delivered actuator work is not
assumed equal; it is measured along with damping dissipation, initial/final
energy, and the numerical balance residual. A registered PASS requires the
resonant target-mode energy fraction to beat every control by more than twice
the pooled sample standard deviation over at least three distinct seeds.

The reported entropy is exactly
`normalized_modal_energy_shannon_entropy`: Shannon entropy of the normalized,
time-averaged modal energies divided by `log2(mode_count)`. It measures whether
simulated energy is spread across modes or concentrated in a few. It is **not**
thermodynamic entropy, does not claim spacecraft cooling, and is not used alone
as proof of useful control. Target-mode selectivity is the primary endpoint.

The stellar observation supplies only the reference ratio. The simulated
actuator supplies all drive energy. This implementation therefore tests a
stellar-derived control schedule; it does not claim that sound propagates from
the Sun through vacuum or that the star powers the controlled system.

Focused verification:

```powershell
python -m pytest tests/audio/test_stellar_modal_regulator.py -q -p no:cacheprovider
```

## Reference-Origin Ablation (2026-11-28)

The follow-up experiment freezes four oscillator banks without using the
stellar carrier to select their modes. Five seeds then compare stellar-derived,
exact ordinary tuning, seeded random, online adaptive probe-and-lock, and
no-drive arms. Every driven arm receives `0.35` command-effort units.

The preregistered primary result was `ORDINARY_TUNING_ADVANTAGE`:

- exact ordinary tuning: mean target-mode energy fraction `0.924829`;
- stellar-derived carrier: `0.339859`;
- adaptive reference: `0.510001`;
- random reference: `0.271968`; and
- no drive: `0.033360`.

Ordinary tuning won all 20 paired fixture/seed comparisons. The ordinary-minus-
stellar difference was `0.584970`, exceeding the registered `2 * pooled SD`
threshold of `0.521345`. At equal command effort, the stellar arm produced
`0.238228` times the tuned target energy. This supports use of the stellar map
as a reproducible reference convention, but it does not show an intrinsic
control advantage from the reference's stellar origin.

The immutable registration and result are in
`stellar_reference_ablation_preregistration_2026-11-28.json` and
`evidence/stellar_reference_ablation_result_2026-11-28.json`.

## Histogram Bin-Width Rule

Histogram density is not probability mass. For every bin slot `i`, SCBE now
computes

```text
p_i = density_i * (edge_(i+1) - edge_i)
p_i = p_i / sum(p)
H = -sum(p_i * log2(p_i))
```

before Shannon entropy. `src/symphonic_cipher/entropy_utils.py` implements this
for equal or unequal bin widths. The modal regulator does not bin its energy;
it already normalizes the discrete per-mode energies directly.

## Safe Interpretation

- Generic audio: acoustic observation only.
- Magnetoelastic model: bounded proxy for strain-magnetization coupling.
- Magnetosonic model: bounded proxy for compressibility-magnetic-pressure
  coupling using declared sound and Alfven speeds.

## Sources

- Yi Li et al., "Advances in coherent coupling between magnons and acoustic
  phonons," APL Materials 9, 060902 (2021).
  https://pubs.aip.org/aip/apm/article/9/6/060902/123131/Advances-in-coherent-coupling-between-magnons-and
- Y. Chen et al., "Resonance zones for interactions of magnetosonic waves with
  radiation belt electrons and protons," Geoscience Letters (2017).
  https://link.springer.com/article/10.1186/s40562-017-0086-3
- NASA, "Eavesdropping in Space: How NASA records eerie sounds around Earth."
  https://science.nasa.gov/blogs/the-sun-spot/2018/12/11/eavesdropping-in-space-how-nasa-records-eerie-sounds-around-earth/
- NASA, "In Solar System's Symphony, Earth's Magnetic Field Drops the Beat."
  https://www.nasa.gov/solar-system/in-solar-systems-symphony-earths-magnetic-field-drops-the-beat/
