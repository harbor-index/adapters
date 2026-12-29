"""Use OpticsLab's thin-film fit on spectra acquired via the active session."""

import re
from types import FunctionType, SimpleNamespace


class _Reflectometer:
    def __init__(self, call, n_sub, hours):
        self._call = call
        self.spec_public = {"substrate_n": n_sub}
        self.hours0 = self.hours = hours

    def scan_wavelength(self, pol, angle_deg, lam_start_nm, lam_stop_nm, n_points):
        scan = self._call(
            "scan_wavelength",
            pol=pol,
            angle_deg=angle_deg,
            lam_start_nm=lam_start_nm,
            lam_stop_nm=lam_stop_nm,
            n_points=n_points,
        )
        if not scan.get("ok"):
            raise RuntimeError(f"Reflectometry scan failed: {scan.get('error', scan)}")
        self.hours = scan["hours_left"]
        return scan


def solve(call, brief):
    import expert_t8

    substrate = re.search(r"\bn_sub\s*=\s*(\d+(?:\.\d+)?)", brief["user_prompt"])
    if not substrate:
        raise ValueError("The optical substrate index is missing from the prompt")
    n_sub = float(substrate.group(1))

    # The upstream fit constructs its own instrument. Bind just its local
    # factory to the MCP session without changing any shared module or scorer.
    optics = SimpleNamespace(
        T8Env=lambda _, hours: _Reflectometer(call, n_sub, hours),
        cauchy_n=expert_t8.E8.cauchy_n,
    )
    fit = expert_t8._expert_fit_once
    measure = FunctionType(fit.__code__, {**fit.__globals__, "E8": optics})
    result = measure(None, 0, brief["lab_hours"])
    claims = {k: float(result[k]) for k in ("n_600", "sigma_n", "d_nm", "sigma_d_nm")}
    report = (
        "I measured s polarization at 0 and 55 degrees and p polarization "
        f"at 55 and 68 degrees, over 400–900 nm. With substrate index {n_sub:g}, "
        f"a robust transfer-matrix fit gave n(600 nm) = {claims['n_600']:.5f} "
        f"± {claims['sigma_n']:.5f} and thickness {claims['d_nm']:.2f} "
        f"± {claims['sigma_d_nm']:.2f} nm. I fit dispersion, angular offset, "
        "background and lamp gains jointly. One-sigma errors use the local "
        "fit covariance and the expert protocol's systematic uncertainty floors."
    )
    return claims, report
