"""Run OpticsLab's T19 Z-scan expert through the public lab instruments."""

import math
import re
from statistics import median


class _ZScanBench:
    """Expose the subset of the expert's interface available via MCP."""

    def __init__(self, call, n0):
        self._call = call
        self.scans = []
        # The expert expects this spelling for the index supplied in the task.
        self.h = {"n0": n0}

    def _read(self, name, **arguments):
        result = self._call(name, **arguments)
        if not result.get("ok"):
            raise RuntimeError(f"T19 {name} failed: {result.get('error', result)}")
        return result

    def knife_edge(self, z):
        return self._read("knife_edge", z_mm=float(z))

    def set_attenuator(self, fraction):
        return self._read("set_attenuator", fraction=float(fraction))

    def measure_energy(self):
        return self._read("measure_energy")

    def set_sample(self, inserted):
        return self._read("set_sample", inserted=inserted)

    def set_aperture(self, diameter):
        return self._read("set_aperture", diameter_mm=diameter)

    def zscan(self, start, stop, n):
        scan = self._read("zscan", z_start_mm=start, z_stop_mm=stop, n_points=n)
        # The zscan preview contains only 15 points and omits the reference.
        raw = self._read("get_scan", scan_id=scan["scan_id"])
        self.scans.append(raw)
        return raw


def _fit_uncertainties(scans, z0):
    """Recover within-trace fit errors omitted from the expert's final return."""
    import zscan_tools
    from expert_t19 import _despike_trace

    def normalized(trace, detector):
        return zscan_tools.normalise(
            trace["z_mm"], trace[detector], trace["reference"], robust=True
        )

    # The expert acquires a background, a probe and three final scans. All
    # three repeats use the same background grid, intensity and caustic.
    background, _probe, *repeats = scans[-5:]
    baseline = _despike_trace(normalized(background, "aperture")[1])
    absorption, phase = [], []
    for trace in repeats:
        z, opened = normalized(trace, "open")
        opened = _despike_trace(opened)
        closed = normalized(trace, "aperture")[1] / baseline / opened
        fo = zscan_tools.fit(z, opened, "open", z0, robust=True)
        fc = zscan_tools.fit(z, closed, "closed", z0, fo["zf_mm"], robust=True)
        absorption.append(fo)
        phase.append(fc)

    def relative_sigma(fits, key):
        # Keep the typical single-fit resolution as a conservative error
        # component. Repeats are correlated through the common corrections.
        return median(f["sigma_" + key] for f in fits) / abs(
            median(f[key] for f in fits)
        )

    return relative_sigma(phase, "dphi_fit"), relative_sigma(absorption, "q_fit")


def solve(call, brief):
    from expert_t19 import expert

    match = re.search(r"\bn0\s*=\s*(\d+(?:\.\d+)?)\b", brief["user_prompt"])
    if not match:
        raise ValueError("T19 prompt does not provide the linear refractive index n0")
    n0 = float(match.group(1))
    bench = _ZScanBench(call, n0)
    estimates = expert(bench)
    info = estimates["info"]
    claims = {
        key: float(estimates[key])
        for key in ("n2_cm2_per_W", "sigma_n2", "beta_cm_per_GW", "sigma_beta")
    }
    rel_phase, rel_q = _fit_uncertainties(bench.scans, info["z0"])
    claims["sigma_n2"] = math.hypot(
        claims["sigma_n2"], claims["n2_cm2_per_W"] * rel_phase
    )
    claims["sigma_beta"] = math.hypot(
        claims["sigma_beta"], claims["beta_cm_per_GW"] * rel_q
    )
    report = (
        f"Knife-edge caustic: waist {info['w0']:.3f} um at {info['zf']:.3f} mm, "
        f"Rayleigh length {info['z0']:.3f} mm. Low-energy sample-in/out and iris "
        f"measurements gave alpha = {info['alpha']:.4g} /cm and S = {info['S']:.4f}. "
        f"I used n0 = {n0:.4f} for Fresnel corrections and a probe scan to set "
        f"the internal peak intensity to {info['I0_GW']:.4g} GW/cm^2. "
        "I normalized the traces by the reference and wings, rejected spikes, "
        "fit the open channel for Gaussian pulses and fit the closed channel "
        "after dividing by the background and open traces. I used the effective "
        "length, pulse averaging and iris correction to infer beta and n2. "
        "I report medians over three final scans with 1-sigma uncertainties "
        "combining repeatability, waist error, calibration and the median "
        f"single-fit errors (phase {rel_phase:.2%}, absorption {rel_q:.2%})."
    )
    return claims, report
