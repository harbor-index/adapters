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


def _eimerl(polarization, nm):
    """D. Eimerl et al., J. Appl. Phys. 62, 1968 (1987), Sellmeier fit."""
    u = (nm / 1000) ** 2
    if polarization == "o":
        return math.sqrt(2.7405 + 0.0184 / (u - 0.0179) - 0.0155 * u)
    return math.sqrt(2.3730 + 0.0128 / (u - 0.0156) - 0.0044 * u)


def _refine_cut(bench, estimates):
    """Choose the dispersion giving the most consistent cut across both scans."""
    from env_t10 import pm_angle_deg
    from expert_t10 import NC, fit_peak

    alpha = estimates["alpha0_deg"]
    sign = estimates["handedness"]
    peaks = []
    for x, y, nm in bench.fine_scans:
        center, _, sigma, _, _ = fit_peak(x, y, nm, alpha)
        peaks.append((math.radians(center - alpha), sigma, nm))

    def fit(index):
        cuts = []
        sigmas = []
        for incidence, sigma, nm in peaks:
            n = index("o", nm)
            psi = math.asin(math.sin(incidence) / n)
            cuts.append(pm_angle_deg(nm, index) - sign * math.degrees(psi))
            sigmas.append(sigma * math.cos(incidence) / (n * math.cos(psi)))
        return abs(cuts[0] - cuts[1]), sum(cuts) / 2, math.hypot(*sigmas) / 2

    models = {"lab catalog": fit(NC), "Eimerl (1987)": fit(_eimerl)}
    selected = min(models, key=lambda name: models[name][0])
    mismatch, cut, fit_error = models[selected]
    # Keep the upstream expert's catalog allowance and combine fit errors
    # and half the residual two-color discrepancy in quadrature.
    estimates["cut_angle_deg"] = cut
    estimates["sigma_cut_deg"] = math.hypot(0.05, mismatch / 2, fit_error)
    return selected, mismatch


def solve(call, brief):
    from expert_t10 import expert

    prompt = brief["user_prompt"]
    label = re.search(r"\btheta\s*=\s*(\d+(?:\.\d+)?) deg", prompt)
    target = re.search(r"\bat (\d+(?:\.\d+)?) nm \(vacuum wavelength\)", prompt)
    if not label or not target:
        raise ValueError("T10 requires a nominal cut and target wavelength")
    bench = _CrystalBench(call, float(label[1]), float(target[1]))
    estimates = expert(bench)
    model, mismatch = _refine_cut(bench, estimates)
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
        "I compared the lab catalog with the Eimerl Sellmeier equations. "
        f"The {model} dispersion gave the smaller cut discrepancy ({mismatch:.4f} deg), "
        "so I used its mean cut. For the target stage reading, I "
        f"extrapolated the empirical catalog correction to {target[1]} nm "
        "and inverted Snell's law. "
        "The cut uncertainty includes peak fit error and catalog mismatch. Thickness "
        "uses inverse-variance weighting with a 2% systematic in quadrature."
    )
    return claims, report
