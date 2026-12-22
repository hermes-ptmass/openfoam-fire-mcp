"""Post-processing and fire consequence analysis for OpenFOAM fire cases.

Supports both OpenFOAM functionObjects (`postProcessing/`) and direct
extraction from written OpenFOAM ASCII time directories + solver logs.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .fuels import API_521_RADIATION_THRESHOLDS


def parse_solver_log(log_path: Path, end_time: float | None = None) -> dict[str, Any]:
    """Parse OpenFOAM solver log for progress, Courant number, peak T, combustion progress, and health."""
    if not log_path.is_file():
        return {"exists": False, "error": f"Log file not found: {log_path}"}

    text = log_path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()

    times = [float(m.group(1)) for m in re.finditer(r"^Time\s*=\s*([0-9eE.+-]+)", text, re.M)]
    courants = [float(m.group(1)) for m in re.finditer(r"Courant Number mean:\s*[0-9eE.+-]+\s+max:\s*([0-9eE.+-]+)", text)]
    exec_times = [float(m.group(1)) for m in re.finditer(r"ExecutionTime\s*=\s*([0-9eE.+-]+)\s*s", text)]
    t_minmax = [
        (float(m.group(1)), float(m.group(2)))
        for m in re.finditer(r"min/max\(T\)\s*=\s*([0-9eE.+-]+),\s*([0-9eE.+-]+)", text)
    ]
    if not t_minmax:
        t_max_matches = [float(m.group(1)) for m in re.finditer(r"max\(T\)\s*=\s*([0-9eE.+-]+)", text)]
        if t_max_matches:
            t_minmax = [(300.0, v) for v in t_max_matches]

    min_b_vals = [float(m.group(1)) for m in re.finditer(r"min\(b\)\s*=\s*([0-9eE.+-]+)", text)]
    comb_prog = [float(m.group(1)) for m in re.finditer(r"Combustion progress\s*=\s*([0-9eE.+-]+)%", text)]

    fatal_errors = [
        ln
        for ln in lines
        if "trapFpe:" not in ln
        and ("FOAM FATAL" in ln or "Floating point exception" in ln or "SIGFPE" in ln)
    ]
    has_nan = any("nan" in ln.lower() and ("time" in ln.lower() or "solving" in ln.lower() or "min/max" in ln.lower()) for ln in lines[-200:])
    finished_cleanly = bool(re.search(r"^\s*End\s*$", text[-1500:], re.M))

    current_time = times[-1] if times else 0.0
    progress_pct = None
    if end_time and end_time > 0:
        progress_pct = round(min(100.0, (current_time / end_time) * 100.0), 1)

    return {
        "exists": True,
        "steps_completed": len(times),
        "current_time_s": current_time,
        "progress_pct": progress_pct,
        "latest_max_courant": courants[-1] if courants else None,
        "peak_courant": max(courants) if courants else None,
        "latest_execution_time_s": exec_times[-1] if exec_times else None,
        "latest_t_max_k": t_minmax[-1][1] if t_minmax else None,
        "peak_t_max_k": max(v[1] for v in t_minmax) if t_minmax else None,
        "latest_min_b": min_b_vals[-1] if min_b_vals else None,
        "latest_combustion_progress_pct": comb_prog[-1] if comb_prog else None,
        "finished_cleanly": finished_cleanly,
        "has_fatal_error": bool(fatal_errors),
        "has_nan_warning": has_nan,
        "fatal_error_lines": fatal_errors[:5],
        "log_tail": "\n".join(lines[-25:]),
    }


def _find_latest_dat(post_dir: Path, func_name: str, filename_pattern: str) -> Path | None:
    func_dir = post_dir / func_name
    if not func_dir.is_dir():
        return None
    matches = sorted(func_dir.rglob(filename_pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    return matches[0] if matches else None


def _read_table_rows(path: Path) -> list[list[str]]:
    rows: list[list[str]] = []
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        rows.append(line.split())
    return rows


def _read_ascii_scalar_field(field_path: Path) -> list[float]:
    """Read internalField values from an OpenFOAM ASCII volScalarField file."""
    if not field_path.is_file():
        return []
    text = field_path.read_text(encoding="utf-8", errors="ignore")
    m_uni = re.search(r"internalField\s+uniform\s+([0-9eE.+-]+)\s*;", text)
    if m_uni:
        return [float(m_uni.group(1))]
    m_non = re.search(r"internalField\s+nonuniform\s+List<scalar>\s*\n\s*\d+\s*\n\s*\((.*?)\)\s*;", text, re.S)
    if m_non:
        return [float(x) for x in m_non.group(1).split()]
    return []


def classify_radiation_flux(flux_kw_m2: float) -> str:
    """Classify incident radiant heat flux against API 521 / SFPE thresholds."""
    if flux_kw_m2 >= 37.5:
        return "EXTREME (>= 37.5 kW/m2: equipment & structural damage)"
    if flux_kw_m2 >= 12.5:
        return "HIGH (>= 12.5 kW/m2: piloted ignition / severe burns)"
    if flux_kw_m2 >= 6.3:
        return "ELEVATED (>= 6.3 kW/m2: escape limit)"
    if flux_kw_m2 >= 4.7:
        return "MODERATE (>= 4.7 kW/m2: API 521 emergency action limit)"
    if flux_kw_m2 >= 1.6:
        return "LOW (>= 1.6 kW/m2: above continuous safe threshold)"
    return "SAFE (< 1.6 kW/m2: continuous exposure safe)"


def extract_fire_metrics(case_dir: Path) -> dict[str, Any]:
    """Extract engineering fire safety metrics from postProcessing/ and written OpenFOAM fields."""
    meta_path = case_dir / "fire_case_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    scenario = meta.get("scenario", "unknown")
    post_dir = case_dir / "postProcessing"

    time_dirs = sorted(
        [p.name for p in case_dir.iterdir() if p.is_dir() and re.match(r"^\d+(\.\d+)?$", p.name)],
        key=lambda s: float(s),
    )

    result: dict[str, Any] = {
        "case_dir": str(case_dir),
        "scenario": scenario,
        "solver": meta.get("solver", "unknown"),
        "fuel": meta.get("fuel", "unknown"),
        "written_time_dirs": time_dirs,
        "latest_written_time_s": float(time_dirs[-1]) if time_dirs else 0.0,
        "metrics": {},
        "probe_summary": [],
        "api_521_reference": API_521_RADIATION_THRESHOLDS,
    }

    # --- A. Direct field extraction across written time directories (always works!) ---
    non_zero_times = [t for t in time_dirs if float(t) > 0.0]
    if non_zero_times:
        peak_t_all = 0.0
        latest_t_max = 0.0
        peak_g_all = 0.0
        peak_p_all = 0.0
        min_b_all = 1.0
        latest_b_avg = None
        has_b = False
        has_g = False
        has_p = False

        for td in non_zero_times:
            tpath = case_dir / td
            t_vals = _read_ascii_scalar_field(tpath / "T")
            if t_vals:
                tmax = max(t_vals)
                peak_t_all = max(peak_t_all, tmax)
                latest_t_max = tmax
            g_vals = _read_ascii_scalar_field(tpath / "G")
            if g_vals:
                has_g = True
                peak_g_all = max(peak_g_all, max(g_vals))
            p_vals = _read_ascii_scalar_field(tpath / "p")
            if p_vals:
                has_p = True
                peak_p_all = max(peak_p_all, max(p_vals))
            b_vals = _read_ascii_scalar_field(tpath / "b")
            if b_vals:
                has_b = True
                min_b_all = min(min_b_all, min(b_vals))
                latest_b_avg = sum(b_vals) / len(b_vals)

        if peak_t_all > 0:
            result["metrics"]["peak_temperature_k"] = round(peak_t_all, 1)
            result["metrics"]["peak_temperature_c"] = round(peak_t_all - 273.15, 1)
            result["metrics"]["latest_max_temperature_k"] = round(latest_t_max, 1)
            result["metrics"]["flame_detected"] = peak_t_all > 800.0
        if has_g:
            q_inc_kw = (peak_g_all / 4.0) / 1000.0
            result["metrics"]["peak_incident_radiation_G_w_m2"] = round(peak_g_all, 1)
            result["metrics"]["peak_radiant_heat_flux_kw_m2"] = round(q_inc_kw, 3)
            result["metrics"]["peak_api_521_risk"] = classify_radiation_flux(q_inc_kw)
        if has_p:
            overp_kpa = (peak_p_all - 101325.0) / 1000.0
            result["metrics"]["peak_pressure_pa"] = round(peak_p_all, 1)
            result["metrics"]["peak_overpressure_kpa"] = round(overp_kpa, 3)
            result["metrics"]["peak_overpressure_mbar"] = round(overp_kpa * 10.0, 2)
        if has_b:
            result["metrics"]["min_regress_b"] = round(min_b_all, 4)
            result["metrics"]["ignition_propagated"] = min_b_all < 0.95
            if latest_b_avg is not None:
                result["metrics"]["burnt_cloud_fraction_pct"] = round(max(0.0, min(100.0, (1.0 - latest_b_avg) * 100.0)), 2)

        # Estimate HRR from Qdot if present in latest time dir
        latest_dir = case_dir / non_zero_times[-1]
        qdot_vals = _read_ascii_scalar_field(latest_dir / "Qdot")
        if qdot_vals and meta.get("domain_m") and meta.get("mesh_cells"):
            dom = meta["domain_m"]
            cells = meta["mesh_cells"]
            vol_dom = float(dom["Lx"]) * float(dom["Ly"]) * float(dom["Lz"])
            cell_vol = vol_dom / max(1, int(cells["total"]))
            est_hrr_mw = (sum(qdot_vals) * cell_vol) / 1e6
            result["metrics"]["estimated_latest_hrr_mw"] = round(est_hrr_mw, 4)
            result["metrics"]["design_hrr_mw"] = meta.get("heat_release_rate_mw")

    # --- B. Enrich from postProcessing/ when functionObjects are active ---
    if post_dir.is_dir():
        fmm = _find_latest_dat(post_dir, "fieldMinMax", "fieldMinMax*.dat")
        if fmm:
            rows = _read_table_rows(fmm)
            by_field: dict[str, list[tuple[float, float, float]]] = {}
            for parts in rows:
                if len(parts) < 6:
                    continue
                try:
                    t_val = float(parts[0])
                    fname = parts[1]
                    rest = " ".join(parts[2:])
                    stripped = re.sub(r"\([^)]*\)", "", rest)
                    nums = [float(x) for x in stripped.split()]
                    if len(nums) >= 2:
                        by_field.setdefault(fname, []).append((t_val, nums[0], nums[1]))
                except ValueError:
                    continue

            if "T" in by_field:
                peak_t_k = max(r[2] for r in by_field["T"])
                result["metrics"]["peak_temperature_k"] = round(max(peak_t_k, result["metrics"].get("peak_temperature_k", 0.0)), 1)
                result["metrics"]["peak_temperature_c"] = round(result["metrics"]["peak_temperature_k"] - 273.15, 1)
                result["metrics"]["flame_detected"] = result["metrics"]["peak_temperature_k"] > 800.0

        hrr_file = _find_latest_dat(post_dir, "totalHRR", "volFieldValue*.dat")
        if hrr_file:
            hrr_vals = []
            for parts in _read_table_rows(hrr_file):
                if len(parts) >= 2:
                    try:
                        hrr_vals.append((float(parts[0]), float(parts[1])))
                    except ValueError:
                        continue
            if hrr_vals:
                result["metrics"]["peak_hrr_mw"] = round(max(v for _, v in hrr_vals) / 1e6, 4)
                result["metrics"]["latest_hrr_mw"] = round(hrr_vals[-1][1] / 1e6, 4)
                result["metrics"]["design_hrr_mw"] = meta.get("heat_release_rate_mw")

        probe_func = "fireProbes" if (post_dir / "fireProbes").is_dir() else "flashProbes"
        probe_coords: list[list[float]] = meta.get("probes", [])

        def _parse_probe_scalar(path: Path | None) -> list[tuple[float, list[float]]]:
            if not path:
                return []
            series: list[tuple[float, list[float]]] = []
            for parts in _read_table_rows(path):
                try:
                    series.append((float(parts[0]), [float(x) for x in parts[1:]]))
                except ValueError:
                    continue
            return series

        t_probes = _parse_probe_scalar(_find_latest_dat(post_dir, probe_func, "T"))
        g_probes = _parse_probe_scalar(_find_latest_dat(post_dir, probe_func, "G"))
        b_probes = _parse_probe_scalar(_find_latest_dat(post_dir, probe_func, "b"))
        p_probes = _parse_probe_scalar(_find_latest_dat(post_dir, probe_func, "p"))

        n_probes = max(
            len(probe_coords) if (t_probes or g_probes or b_probes) else 0,
            len(t_probes[0][1]) if t_probes else 0,
            len(g_probes[0][1]) if g_probes else 0,
        )
        for idx in range(n_probes):
            entry: dict[str, Any] = {
                "probe_index": idx,
                "location_m": probe_coords[idx] if idx < len(probe_coords) else None,
            }
            if t_probes and idx < len(t_probes[-1][1]):
                entry["peak_T_k"] = round(max(row[1][idx] for row in t_probes if idx < len(row[1])), 1)
                entry["latest_T_k"] = round(t_probes[-1][1][idx], 1)
            if g_probes and idx < len(g_probes[-1][1]):
                peak_g = max(row[1][idx] for row in g_probes if idx < len(row[1]))
                q_inc_kw = (peak_g / 4.0) / 1000.0
                entry["peak_incident_radiation_G_w_m2"] = round(peak_g, 1)
                entry["peak_radiant_heat_flux_kw_m2"] = round(q_inc_kw, 3)
                entry["api_521_risk"] = classify_radiation_flux(q_inc_kw)
            if b_probes and idx < len(b_probes[-1][1]):
                arrival = next((t for t, vals in b_probes if idx < len(vals) and vals[idx] < 0.5), None)
                entry["flame_arrival_time_s"] = round(arrival, 4) if arrival is not None else None
                entry["latest_regress_b"] = round(b_probes[-1][1][idx], 4)
            if p_probes and idx < len(p_probes[-1][1]):
                peak_p = max(row[1][idx] for row in p_probes if idx < len(row[1]))
                entry["peak_overpressure_kpa"] = round((peak_p - 101325.0) / 1000.0, 3)
            result["probe_summary"].append(entry)

    return result


def generate_summary_plot(case_dir: Path, output_png: Path | None = None) -> dict[str, Any]:
    """Generate a quick-look engineering PNG plot from postProcessing or written time directories."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return {
            "ok": False,
            "error": "matplotlib is not installed. Install optional viz extras (`pip install 'openfoam-fire-mcp[viz]'`) or open the .foam file in ParaView.",
        }

    out_path = output_png or (case_dir / "fire_summary_plot.png")
    post_dir = case_dir / "postProcessing"
    fig, axes = plt.subplots(2, 1, figsize=(9, 7), sharex=False)
    fig.suptitle(f"OpenFOAM Fire Simulation Summary — {case_dir.name}", fontsize=13, fontweight="bold")
    plotted_any = False

    # 1. Prefer postProcessing probes if present
    probe_func = "fireProbes" if (post_dir / "fireProbes").is_dir() else "flashProbes"
    t_file = _find_latest_dat(post_dir, probe_func, "T") if post_dir.is_dir() else None
    if t_file:
        times, cols = [], []
        for parts in _read_table_rows(t_file):
            try:
                times.append(float(parts[0]))
                cols.append([float(x) for x in parts[1:]])
            except ValueError:
                continue
        if times and cols:
            for i in range(len(cols[0])):
                axes[0].plot(times, [row[i] for row in cols if len(row) > i], label=f"Probe {i}")
            axes[0].axhline(800.0, color="red", linestyle="--", linewidth=1, alpha=0.6, label="Flame threshold (800 K)")
            axes[0].set_ylabel("Temperature (K)")
            axes[0].set_xlabel("Time (s)")
            axes[0].set_title("Probe Temperature History")
            axes[0].legend(loc="best", fontsize=8)
            axes[0].grid(True, alpha=0.3)
            plotted_any = True
    else:
        # Fallback: plot domain max(T) across written time directories
        time_dirs = sorted(
            [p.name for p in case_dir.iterdir() if p.is_dir() and re.match(r"^\d+(\.\d+)?$", p.name)],
            key=lambda s: float(s),
        )
        t_axis, tmax_axis, rad_or_burnt = [], [], []
        is_flash = False
        for td in time_dirs:
            t_vals = _read_ascii_scalar_field(case_dir / td / "T")
            if t_vals:
                t_axis.append(float(td))
                tmax_axis.append(max(t_vals))
                b_vals = _read_ascii_scalar_field(case_dir / td / "b")
                g_vals = _read_ascii_scalar_field(case_dir / td / "G")
                if b_vals:
                    is_flash = True
                    rad_or_burnt.append(max(0.0, (1.0 - sum(b_vals) / len(b_vals)) * 100.0))
                elif g_vals:
                    rad_or_burnt.append((max(g_vals) / 4.0) / 1000.0)
                else:
                    rad_or_burnt.append(0.0)
        if t_axis:
            axes[0].plot(t_axis, tmax_axis, marker="o", color="firebrick", linewidth=2, label="Domain Peak T (K)")
            axes[0].axhline(800.0, color="orange", linestyle="--", linewidth=1, alpha=0.7, label="Flame threshold (800 K)")
            axes[0].set_ylabel("Peak Temperature (K)")
            axes[0].set_xlabel("Time (s)")
            axes[0].set_title("Peak Flame Temperature Evolution")
            axes[0].legend(loc="best")
            axes[0].grid(True, alpha=0.3)

            if is_flash:
                axes[1].plot(t_axis, rad_or_burnt, marker="s", color="crimson", linewidth=2, label="Burnt Cloud (%)")
                axes[1].set_ylabel("Burnt Cloud Fraction (%)")
                axes[1].set_title("Flash Fire Flame Propagation")
            else:
                axes[1].plot(t_axis, rad_or_burnt, marker="s", color="darkorange", linewidth=2, label="Peak Radiant Flux (kW/m²)")
                axes[1].set_ylabel("Peak Radiant Heat Flux (kW/m²)")
                axes[1].set_title("Thermal Radiation Evolution (G / 4)")
            axes[1].set_xlabel("Time (s)")
            axes[1].legend(loc="best")
            axes[1].grid(True, alpha=0.3)
            plotted_any = True

    # Bottom subplot override if postProcessing HRR/burntVolume exist
    if post_dir.is_dir():
        hrr_file = _find_latest_dat(post_dir, "totalHRR", "volFieldValue*.dat")
        bv_file = _find_latest_dat(post_dir, "burntVolume", "volFieldValue*.dat")
        if hrr_file:
            t_h, q_mw = [], []
            for parts in _read_table_rows(hrr_file):
                if len(parts) >= 2:
                    try:
                        t_h.append(float(parts[0]))
                        q_mw.append(float(parts[1]) / 1e6)
                    except ValueError:
                        continue
            if t_h:
                axes[1].clear()
                axes[1].plot(t_h, q_mw, color="darkorange", linewidth=2, label="Total HRR (MW)")
                axes[1].set_ylabel("Heat Release Rate (MW)")
                axes[1].set_xlabel("Time (s)")
                axes[1].set_title("Total Heat Release Rate (HRR)")
                axes[1].legend(loc="best")
                axes[1].grid(True, alpha=0.3)
                plotted_any = True
        elif bv_file:
            t_b, burnt_pct = [], []
            for parts in _read_table_rows(bv_file):
                if len(parts) >= 2:
                    try:
                        t_b.append(float(parts[0]))
                        burnt_pct.append(max(0.0, min(100.0, (1.0 - float(parts[1])) * 100.0)))
                    except ValueError:
                        continue
            if t_b:
                axes[1].clear()
                axes[1].plot(t_b, burnt_pct, color="crimson", linewidth=2, label="Burnt Cloud Fraction (%)")
                axes[1].set_ylabel("Burnt Cloud (%)")
                axes[1].set_xlabel("Time (s)")
                axes[1].set_title("Flash Fire Flame Front Progression")
                axes[1].legend(loc="best")
                axes[1].grid(True, alpha=0.3)
                plotted_any = True

    if not plotted_any:
        plt.close(fig)
        return {"ok": False, "error": "No numeric probe or written time-step field data found yet."}

    plt.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return {"ok": True, "plot_path": str(out_path)}
