"""Run the upstream BBO phase-matching expert using the public T10 tools."""

import math
import re


class _CrystalBench:
    def __init__(self, call, label, target):
        self._call = call
        # These are the two values printed on the label in the public brief.
        self.h = {"label_cut_deg": label, "lam_target_nm": target}
        self.wavelengths = []
        self.fine_scans = []

    def _read(self, name, **arguments):
        result = self._call(name, **arguments)
        if not result.get("ok"):
            raise RuntimeError(f"T10 {name} failed: {result.get('error', result)}")
        return result

    def rotate(self, deg):
        return self._read("rotate", deg=float(deg))

    def retro(self):
        return self._read("retro")

    def set_wavelength(self, nm):
        return self._read("set_wavelength", nm=nm)

    def wavemeter(self):
        reading = self._read("wavemeter")
        self.wavelengths.append(reading["vacuum_wavelength_nm"])
        return reading

    def scan(self, start, stop, step, avg=1):
        scan = self._read("scan", start=start, stop=stop, step=step, avg=avg)
        # The scan returns a decimated preview. Retrieve all measured points.
        angles, powers = [], []
        for offset in range(0, scan["n_points"], 200):
            page = self._read("get_scan", scan_id=scan["scan_id"], start_index=offset)
            angles.extend(page["x"])
            powers.extend(page["y"])
        if len(angles) != scan["n_points"] or len(powers) != scan["n_points"]:
            raise ValueError("Incomplete T10 scan")
        if avg > 1:
            self.fine_scans.append((angles, powers, self.wavelengths[-1]))
        return {"stage_deg": angles, "shg_au": powers}


def _cut_uncertainty(bench, estimates):
    """Propagate the two peak fit errors using the lab catalog alone."""
    from env_t10 import pm_angle_deg
    from expert_t10 import NC, fit_peak

    alpha = estimates["alpha0_deg"]
    sign = estimates["handedness"]
    cuts, sigmas = [], []
    for angles, powers, nm in bench.fine_scans:
        center, _, sigma, _, _ = fit_peak(angles, powers, nm, alpha)
        incidence = math.radians(center - alpha)
        n = NC("o", nm)
        psi = math.asin(math.sin(incidence) / n)
        cuts.append(pm_angle_deg(nm, NC) - sign * math.degrees(psi))
        sigmas.append(sigma * math.cos(incidence) / (n * math.cos(psi)))

    # The expert averages the two cut angles. Independent peak errors shrink
    # in the mean, but a shared catalog bias need not average away.
    first, second = cuts
    mismatch = abs(first - second)
    fit_error = math.hypot(*sigmas) / 2
    return math.hypot(0.05, mismatch, fit_error), mismatch


def solve(call, brief):
    from expert_t10 import expert

    prompt = brief["user_prompt"]
    label = re.search(r"\btheta\s*=\s*(\d+(?:\.\d+)?) deg", prompt)
    target = re.search(r"\bat (\d+(?:\.\d+)?) nm \(vacuum wavelength\)", prompt)
    if not label or not target:
        raise ValueError("T10 requires a nominal cut and target wavelength")
    bench = _CrystalBench(call, float(label[1]), float(target[1]))
    estimates = expert(bench)
    estimates["sigma_cut_deg"], mismatch = _cut_uncertainty(bench, estimates)
    claims = {
        key: float(estimates[key])
        for key in (
            "cut_angle_deg",
            "sigma_cut_deg",
            "length_mm",
            "sigma_length_mm",
            "stage_deg_target",
        )
    }
    first, second = bench.wavelengths
    report = (
        f"Autocollimation set the face normal at {estimates['alpha0_deg']:.4f} deg. "
        "I scanned SHG from lower to higher stage angles at the measured wavelengths "
        f"{first:.4f} and {second:.4f} nm, then fitted the fine scans with robust "
        "sinc-squared phase-mismatch profiles using the BBO catalog. The two peaks "
        f"gave handedness {estimates['handedness']:+.0f} after refraction correction. "
        "I averaged the two catalog-based cut angles. For the cut uncertainty, "
        f"I combined their full difference ({mismatch:.4f} deg), the propagated "
        "peak fit error and a 0.05 deg catalog allowance in quadrature. "
        f"I extrapolated the catalog correction to {target[1]} nm and inverted "
        "Snell's law to predict the target stage reading. Thickness "
        "uses inverse-variance weighting with a 2% systematic in quadrature."
    )
    return claims, report
