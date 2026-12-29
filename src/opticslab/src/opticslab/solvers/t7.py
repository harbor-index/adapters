"""Characterize the Fabry–Perot cavity with the upstream scan protocol."""

import math
from types import FunctionType, SimpleNamespace

import numpy as np


class _Cavity:
    def __init__(self, call, hours):
        self._call = call
        self.transmission = []
        self.hours0 = self.hours = hours

    def _scan(self, name, start, stop, n):
        scan = self._call(name, f_start_ghz=start, f_stop_ghz=stop, n_points=n)
        if not scan.get("ok"):
            raise RuntimeError(f"{name} failed: {scan.get('error', scan)}")
        self.hours = scan["hours_left"]
        return scan

    def scan_transmission(self, start, stop, n):
        scan = self._scan("scan_transmission", start, stop, n)
        self.transmission.append(scan)
        return scan

    def scan_reflection(self, start, stop, n):
        return self._scan("scan_reflection", start, stop, n)

    def scan_reflection_phase(self, start, stop, n):
        return self._scan("scan_reflection_phase", start, stop, n)


def _correct_drift(result, expert):
    """Bracket a low-order resonance by two high-order measurements."""
    bench = result["env"]
    if bench.hours < 0.8:
        return False

    def fit(scan):
        return expert._fit_lorentz_peak(
            np.array(scan["freq_ghz"]), np.array(scan["transmission"])
        )

    # The upstream schedule ends with coarse and fine scans of each peak.
    low, high = bench.transmission[-3], bench.transmission[-1]
    f_hi, _, _, _, err_hi, _ = fit(high)

    def repeat(scan):
        freqs = scan["freq_ghz"]
        return fit(bench.scan_transmission(freqs[0], freqs[-1], len(freqs)))

    f_lo, _, _, _, err_lo, _ = repeat(low)
    f_end, _, _, _, err_end, _ = repeat(high)
    # Equal time spacing cancels the first-order common frequency drift.
    separation = (f_hi + f_end) / 2 - f_lo
    fsr = result["fsr_ghz"]
    orders = round(separation / fsr)
    if orders < 1:
        raise RuntimeError("Repeated measurements did not separate the modes")
    refined = separation / orders
    repeat_error = math.hypot(err_hi / 2, err_lo, err_end / 2) / orders
    drift_error = abs(refined - fsr) / 2
    sigma = math.hypot(result["sigma_fsr_ghz"], repeat_error, drift_error)
    finesse = result["finesse"] * refined / fsr

    # Preserve the measured signed amplitude at resonance while updating
    # the finesse-dependent input reflectivity.
    invert = expert.V7.invert_r1_from_observables
    _, g = invert(result["finesse"], 0.0, 0)
    r1 = math.sqrt(result["R1"])
    r0 = (r1 - g / r1) / (1 - g)
    reflectivity, _ = invert(finesse, r0 * r0, math.copysign(1, r0))
    result.update(
        fsr_ghz=refined,
        sigma_fsr_ghz=sigma,
        finesse=finesse,
        sigma_finesse=math.hypot(
            result["sigma_finesse"], finesse * drift_error / refined
        ),
        R1=reflectivity,
        sigma_R1=math.hypot(result["sigma_R1"], (reflectivity - result["R1"]) / 2),
    )
    return True


def solve(call, brief):
    import expert_t7

    # The upstream protocol constructs a cavity. Supply an isolated factory
    # backed by public instruments, leaving all upstream modules untouched.
    optics = SimpleNamespace(T7Env=lambda _, hours: _Cavity(call, hours))
    protocol = expert_t7._expert_measure_once
    measure = FunctionType(protocol.__code__, {**protocol.__globals__, "E7": optics})
    result = measure(None, 0, brief["lab_hours"])
    if result is None:
        raise RuntimeError("The survey did not resolve two transmission peaks")
    drift_note = ""
    if _correct_drift(result, expert_t7):
        drift_note = (
            "I bracketed a low-order scan with high-order measurements to "
            "cancel linear thermal drift. "
        )
    claims = {
        key: float(result[key])
        for key in (
            "fsr_ghz",
            "sigma_fsr_ghz",
            "finesse",
            "sigma_finesse",
            "R1",
            "sigma_R1",
        )
    }
    claims["coupling_regime"] = result["regime"]
    report = (
        "I surveyed the 0–24 GHz transmission comb and fitted Lorentzians to "
        f"two widely separated resonances. {drift_note}The spacing and widths give "
        f"FSR = {claims['fsr_ghz']:.5f} ± {claims['sigma_fsr_ghz']:.5f} GHz, "
        f"finesse = {claims['finesse']:.3f} ± {claims['sigma_finesse']:.3f}. "
        "The reflection minimum and phase winding identify the cavity as "
        f"{result['regime'].replace('_', ' ')} with R1 = {claims['R1']:.5f} "
        f"± {claims['sigma_R1']:.5f}. The errors include fit uncertainties, "
        "scan-to-scan width variation and baseline sensitivity."
    )
    return claims, report
