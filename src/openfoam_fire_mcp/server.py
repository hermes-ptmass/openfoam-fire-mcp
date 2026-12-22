"""OpenFOAM Fire CFD MCP Server.

Connects Antigravity to local or Docker OpenFOAM for industrial
Jet Fire, Flash Fire, and Pool Fire simulations over stdio MCP transport.
"""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import asdict
from pathlib import Path
from typing import Any

# Support both mcp>=2.0 (MCPServer) and mcp 1.x (FastMCP)
try:
    from mcp.server.mcpserver import MCPServer as _BaseMCPServer  # type: ignore[import-not-found]
except ImportError:
    from mcp.server.fastmcp import FastMCP as _BaseMCPServer  # type: ignore[import-not-found,no-redef]

from .fuels import API_521_RADIATION_THRESHOLDS, FUELS
from .postprocess import extract_fire_metrics, generate_summary_plot, parse_solver_log
from .runner import OpenFOAMRunner
from .templates import create_flash_fire_case, create_jet_fire_case, create_pool_fire_case


mcp = _BaseMCPServer(
    name="openfoam-fire-mcp",
    instructions=(
        "OpenFOAM Fire CFD server for industrial Jet Fire, Flash Fire, and Pool Fire simulations. "
        "Always run check_openfoam_environment first, create a case with create_fire_case, build/verify "
        "the mesh with generate_mesh, run the solver with run_simulation, monitor via get_simulation_status, "
        "and extract engineering fire safety metrics with extract_fire_metrics."
    ),
)

runner = OpenFOAMRunner()


def _json(data: Any) -> str:
    return json.dumps(data, indent=2, default=str)


def _read_end_time(case_dir: Path) -> float | None:
    cd = case_dir / "system" / "controlDict"
    if not cd.is_file():
        return None
    m = re.search(r"\bendTime\s+([0-9eE.+-]+)\s*;", cd.read_text(encoding="utf-8", errors="ignore"))
    return float(m.group(1)) if m else None


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------


@mcp.tool()
def check_openfoam_environment() -> str:
    """Inspect local OpenFOAM installation (native Linux/WSL or Docker), available fire solvers, CPU cores, and workspace path."""
    env = runner.detect_environment()
    return _json(asdict(env))


@mcp.tool()
def create_fire_case(
    scenario: str,
    case_name: str,
    fuel: str = "CH4",
    mesh_resolution: str = "medium",
    end_time_s: float | None = None,
    write_interval_s: float | None = None,
    turbulence_mode: str = "LES",
    radiation: bool = True,
    wind_speed_m_s: float = 0.0,
    n_procs: int = 4,
    # Pool fire parameters
    pool_diameter_m: float = 1.0,
    heat_release_rate_mw: float | None = None,
    burning_rate_kg_m2_s: float = 0.055,
    # Jet fire parameters
    nozzle_diameter_m: float = 0.1,
    mass_flow_rate_kg_s: float = 0.25,
    orientation: str = "horizontal",
    release_height_m: float = 1.5,
    # Flash fire parameters
    cloud_length_m: float = 8.0,
    cloud_width_m: float = 6.0,
    cloud_height_m: float = 3.0,
    equivalence_ratio: float = 1.0,
    ignition_x_m: float | None = None,
    ignition_y_m: float | None = None,
    ignition_z_m: float | None = None,
    confinement: str = "unconfined",
) -> str:
    """Create a ready-to-run OpenFOAM CFD case for Pool Fire, Jet Fire, or Flash Fire.

    Args:
        scenario: One of 'pool_fire', 'jet_fire', or 'flash_fire'.
        case_name: Folder name inside the OpenFOAM workspace (e.g. 'methane_jet_01').
        fuel: Hydrocarbon fuel ('CH4'/methane, 'C3H8'/propane/lpg, 'C7H16'/heptane/crude/diesel).
        mesh_resolution: 'coarse' (fast screening), 'medium' (balanced), or 'fine'.
        end_time_s: Simulation end time in seconds (scenario default used if omitted).
        write_interval_s: Output write interval in seconds.
        turbulence_mode: 'LES' (kEqn, recommended for fireFoam) or 'RAS' (kEpsilon).
        radiation: Enable fvDOM thermal radiation (Pool Fire & Jet Fire).
        wind_speed_m_s: Ambient crosswind velocity in +X direction [m/s].
        n_procs: Number of MPI subdomains for parallel decomposition.
        pool_diameter_m: Pool diameter [m] (pool_fire).
        heat_release_rate_mw: Target Heat Release Rate [MW] (pool_fire; overrides burning_rate_kg_m2_s).
        burning_rate_kg_m2_s: Fuel mass burning flux [kg/(m2*s)] (pool_fire).
        nozzle_diameter_m: Leak/flare nozzle diameter [m] (jet_fire).
        mass_flow_rate_kg_s: Fuel release mass flow rate [kg/s] (jet_fire).
        orientation: 'horizontal' (pipe/flange leak) or 'vertical' (flare) (jet_fire).
        release_height_m: Release elevation above ground [m] (horizontal jet_fire).
        cloud_length_m: Flammable vapor cloud length [m] (flash_fire).
        cloud_width_m: Flammable vapor cloud width [m] (flash_fire).
        cloud_height_m: Flammable vapor cloud height [m] (flash_fire).
        equivalence_ratio: Premixed fuel-air equivalence ratio phi (0.6-1.5; flash_fire).
        ignition_x_m: Ignition site X coordinate [m] (flash_fire).
        ignition_y_m: Ignition site Y coordinate [m] (flash_fire).
        ignition_z_m: Ignition site Z coordinate [m] (flash_fire).
        confinement: 'unconfined', 'semi_confined', or 'confined' (flash_fire).
    """
    sc = scenario.strip().lower().replace("-", "_").replace(" ", "_")
    case_dir = runner.resolve_case_dir(case_name)

    if sc == "pool_fire":
        meta = create_pool_fire_case(
            case_dir=case_dir,
            fuel=fuel,
            pool_diameter_m=pool_diameter_m,
            heat_release_rate_mw=heat_release_rate_mw,
            burning_rate_kg_m2_s=burning_rate_kg_m2_s,
            wind_speed_m_s=wind_speed_m_s,
            mesh_resolution=mesh_resolution,
            turbulence_mode=turbulence_mode,
            radiation=radiation,
            end_time_s=end_time_s if end_time_s is not None else 10.0,
            write_interval_s=write_interval_s if write_interval_s is not None else 0.5,
            n_procs=n_procs,
        )
    elif sc == "jet_fire":
        meta = create_jet_fire_case(
            case_dir=case_dir,
            fuel=fuel,
            nozzle_diameter_m=nozzle_diameter_m,
            mass_flow_rate_kg_s=mass_flow_rate_kg_s,
            orientation=orientation,
            release_height_m=release_height_m,
            wind_speed_m_s=wind_speed_m_s,
            mesh_resolution=mesh_resolution,
            turbulence_mode=turbulence_mode,
            radiation=radiation,
            end_time_s=end_time_s if end_time_s is not None else 5.0,
            write_interval_s=write_interval_s if write_interval_s is not None else 0.25,
            n_procs=n_procs,
        )
    elif sc == "flash_fire":
        ign_loc = None
        if ignition_x_m is not None or ignition_y_m is not None or ignition_z_m is not None:
            ign_loc = (
                ignition_x_m if ignition_x_m is not None else 0.0,
                ignition_y_m if ignition_y_m is not None else 0.0,
                ignition_z_m if ignition_z_m is not None else 0.5,
            )
        meta = create_flash_fire_case(
            case_dir=case_dir,
            fuel=fuel,
            cloud_length_m=cloud_length_m,
            cloud_width_m=cloud_width_m,
            cloud_height_m=cloud_height_m,
            equivalence_ratio=equivalence_ratio,
            ignition_location=ign_loc,
            confinement=confinement,
            mesh_resolution=mesh_resolution,
            end_time_s=end_time_s if end_time_s is not None else 0.5,
            write_interval_s=write_interval_s if write_interval_s is not None else 0.02,
            n_procs=n_procs,
        )
    else:
        return _json({"ok": False, "error": f"Unknown scenario '{scenario}'. Choose 'pool_fire', 'jet_fire', or 'flash_fire'."})

    return _json(
        {
            "ok": True,
            "case_dir": str(case_dir),
            "paraview_file": str(case_dir / f"{case_dir.name}.foam"),
            "metadata": meta,
            "next_step": f"Call generate_mesh(case_name='{case_name}') to build and verify the mesh.",
        }
    )


@mcp.tool()
def inspect_case(case_name: str, dict_file: str | None = None) -> str:
    """Inspect an OpenFOAM case directory, metadata, written time steps, or read a specific dictionary file.

    Args:
        case_name: Case folder name or path inside workspace.
        dict_file: Optional relative file path inside the case (e.g. 'system/controlDict' or 'constant/radiationProperties').
    """
    case_dir = runner.resolve_case_dir(case_name)
    if not case_dir.is_dir():
        return _json({"ok": False, "error": f"Case directory does not exist: {case_dir}"})

    if dict_file:
        target = (case_dir / dict_file).resolve()
        try:
            target.relative_to(case_dir)
        except ValueError:
            return _json({"ok": False, "error": "dict_file must stay inside the case directory."})
        if not target.is_file():
            return _json({"ok": False, "error": f"File not found: {dict_file}"})
        return target.read_text(encoding="utf-8", errors="ignore")

    meta_path = case_dir / "fire_case_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    entries = sorted(p.name for p in case_dir.iterdir())
    zero_fields = sorted(p.name for p in (case_dir / "0").iterdir()) if (case_dir / "0").is_dir() else []
    const_files = sorted(p.name for p in (case_dir / "constant").iterdir()) if (case_dir / "constant").is_dir() else []
    sys_files = sorted(p.name for p in (case_dir / "system").iterdir()) if (case_dir / "system").is_dir() else []
    has_mesh = (case_dir / "constant" / "polyMesh" / "points").is_file()

    return _json(
        {
            "ok": True,
            "case_dir": str(case_dir),
            "has_mesh": has_mesh,
            "metadata": meta,
            "top_level": entries,
            "zero_fields": zero_fields,
            "constant_files": const_files,
            "system_files": sys_files,
        }
    )


@mcp.tool()
def update_case_parameter(
    case_name: str,
    dict_file: str,
    entry: str,
    value: str,
) -> str:
    """Update an entry inside an OpenFOAM dictionary using foamDictionary (with regex fallback).

    Args:
        case_name: Case folder name inside workspace.
        dict_file: Relative path to dictionary (e.g. 'system/controlDict', 'constant/radiationProperties', '0/U').
        entry: OpenFOAM dictionary entry path (e.g. 'endTime', 'maxCo', 'radiation', 'boundaryField.inlet.value').
        value: New OpenFOAM value string (e.g. '2.0', 'off', 'uniform (0 0 0.5)').
    """
    case_dir = runner.resolve_case_dir(case_name)
    target = (case_dir / dict_file).resolve()
    try:
        target.relative_to(case_dir)
    except ValueError:
        return _json({"ok": False, "error": "dict_file must remain inside case_dir."})
    if not target.is_file():
        return _json({"ok": False, "error": f"Dictionary not found: {dict_file}"})

    # Try native/Docker foamDictionary first (handles nested OpenFOAM syntax cleanly)
    cmd = f"foamDictionary -entry {shlex.quote(entry)} -set {shlex.quote(value)} {shlex.quote(dict_file)}"
    res = runner.run_command(cmd, case_dir=case_dir, timeout=30)
    if res["ok"]:
        return _json({"ok": True, "method": "foamDictionary", "dict_file": dict_file, "entry": entry, "value": value})

    # Fallback for simple top-level scalar entries when OpenFOAM isn't installed yet
    if "." not in entry:
        text = target.read_text(encoding="utf-8")
        pattern = re.compile(rf"^(\s*{re.escape(entry)}\s+)([^;\n]+)(;)", re.M)
        new_text, count = pattern.subn(rf"\g<1>{value}\g<3>", text, count=1)
        if count > 0:
            target.write_text(new_text, encoding="utf-8")
            return _json({"ok": True, "method": "regex_fallback", "dict_file": dict_file, "entry": entry, "value": value})

    return _json(
        {
            "ok": False,
            "error": "Failed to update dictionary entry.",
            "foamDictionary_stderr": res.get("stderr", ""),
        }
    )


@mcp.tool()
def generate_mesh(case_name: str, run_check_mesh: bool = True) -> str:
    """Build the computational mesh (blockMesh, plus topoSet/createPatch if present) and run checkMesh quality diagnostics.

    Args:
        case_name: Case folder name inside workspace.
        run_check_mesh: Run checkMesh after mesh creation and report cell count & mesh quality.
    """
    case_dir = runner.resolve_case_dir(case_name)
    if not (case_dir / "system" / "blockMeshDict").is_file():
        return _json({"ok": False, "error": f"No system/blockMeshDict found in {case_dir}"})

    steps: list[dict[str, Any]] = []
    cmds = ["blockMesh"]
    if (case_dir / "system" / "topoSetDict").is_file():
        cmds.append("topoSet")
    if (case_dir / "system" / "createPatchDict").is_file():
        cmds.append("createPatch -overwrite")
    if (case_dir / "system" / "setFieldsDict").is_file():
        cmds.append("setFields")

    for cmd in cmds:
        res = runner.run_command(cmd, case_dir=case_dir, timeout=180)
        steps.append(
            {
                "command": cmd,
                "ok": res["ok"],
                "elapsed_sec": res.get("elapsed_sec"),
                "tail": "\n".join((res.get("stdout", "") + "\n" + res.get("stderr", "")).splitlines()[-15:]),
            }
        )
        if not res["ok"]:
            return _json({"ok": False, "failed_step": cmd, "steps": steps})

    mesh_quality: dict[str, Any] = {}
    if run_check_mesh:
        chk = runner.run_command("checkMesh", case_dir=case_dir, timeout=120)
        out = chk.get("stdout", "")
        m_cells = re.search(r"cells:\s+(\d+)", out)
        m_pts = re.search(r"points:\s+(\d+)", out)
        m_nonorth = re.search(r"Mesh non-orthogonality Max:\s*([0-9eE.+-]+)", out)
        m_skew = re.search(r"Max skewness\s*=\s*([0-9eE.+-]+)", out)
        mesh_ok = "Mesh OK." in out
        mesh_quality = {
            "ok": chk["ok"] and mesh_ok,
            "mesh_ok_flag": mesh_ok,
            "cells": int(m_cells.group(1)) if m_cells else None,
            "points": int(m_pts.group(1)) if m_pts else None,
            "max_non_orthogonality_deg": float(m_nonorth.group(1)) if m_nonorth else None,
            "max_skewness": float(m_skew.group(1)) if m_skew else None,
        }

    return _json({"ok": True, "case_dir": str(case_dir), "steps": steps, "mesh_quality": mesh_quality})


@mcp.tool()
def run_simulation(
    case_name: str,
    solver: str | None = None,
    parallel: bool = False,
    n_procs: int = 4,
    background: bool = True,
    timeout_s: int = 600,
) -> str:
    """Run the OpenFOAM fire solver (fireFoam, XiFoam, or reactingFoam) in background or synchronously.

    Args:
        case_name: Case folder name inside workspace.
        solver: Optional solver override (defaults to application in system/controlDict or case metadata).
        parallel: Run with decomposePar + mpirun + reconstructPar.
        n_procs: Number of MPI ranks when parallel=True.
        background: If True (recommended for real CFD runs), returns job_id immediately so you can poll with get_simulation_status.
        timeout_s: Maximum runtime in seconds when background=False.
    """
    case_dir = runner.resolve_case_dir(case_name)
    if not (case_dir / "constant" / "polyMesh" / "points").is_file():
        return _json({"ok": False, "error": "Mesh not generated yet. Run generate_mesh first."})

    resolved_solver = solver
    if not resolved_solver:
        cd = case_dir / "system" / "controlDict"
        if cd.is_file():
            m = re.search(r"\bapplication\s+(\w+)\s*;", cd.read_text(encoding="utf-8", errors="ignore"))
            if m:
                resolved_solver = m.group(1)
    if not resolved_solver:
        resolved_solver = "fireFoam"

    # Keep decomposeParDict aligned with requested n_procs
    if parallel and n_procs > 1:
        dp = case_dir / "system" / "decomposeParDict"
        if dp.is_file():
            txt = dp.read_text(encoding="utf-8")
            dp.write_text(re.sub(r"numberOfSubdomains\s+\d+;", f"numberOfSubdomains {n_procs};", txt), encoding="utf-8")

    res = runner.start_simulation(
        case_dir=case_dir,
        solver=resolved_solver,
        parallel=parallel,
        n_procs=n_procs,
        background=background,
        timeout=timeout_s,
    )
    return _json(res)


@mcp.tool()
def get_simulation_status(job_id: str | None = None) -> str:
    """Check progress, Courant number, peak temperature, and convergence health of a simulation job (or list recent jobs if job_id omitted).

    Args:
        job_id: Job identifier returned by run_simulation. Omit to list recent jobs.
    """
    if not job_id:
        jobs = [asdict(runner.refresh_job_status(j.job_id) or j) for j in runner.list_jobs()[:15]]
        return _json({"ok": True, "jobs": jobs})

    job = runner.refresh_job_status(job_id)
    if job is None:
        return _json({"ok": False, "error": f"Unknown job_id '{job_id}'"})

    end_time = _read_end_time(Path(job.case_dir))
    log_stats = parse_solver_log(Path(job.log_file), end_time=end_time)
    return _json({"ok": True, "job": asdict(job), "solver_progress": log_stats})


@mcp.tool()
def stop_simulation(job_id: str, graceful: bool = True) -> str:
    """Stop a running simulation job, optionally using OpenFOAM stopAt writeNow to cleanly save the latest timestep.

    Args:
        job_id: Job identifier returned by run_simulation.
        graceful: If True, requests clean writeNow checkpoint before stopping.
    """
    return _json(runner.stop_simulation(job_id=job_id, graceful=graceful))


@mcp.tool()
def extract_fire_metrics_tool(case_name: str) -> str:
    """Extract engineering fire safety & QRA metrics from simulation results (peak T, HRR in MW, API 521 radiant heat flux at probes, flash fire burnt % & overpressure).

    Args:
        case_name: Case folder name inside workspace.
    """
    case_dir = runner.resolve_case_dir(case_name)
    if not case_dir.is_dir():
        return _json({"ok": False, "error": f"Case directory does not exist: {case_dir}"})
    return _json({"ok": True, **extract_fire_metrics(case_dir)})


@mcp.tool()
def export_visualization(case_name: str, export_vtk: bool = False, generate_plot: bool = True) -> str:
    """Export ParaView visualization files (.foam and optional VTK) and generate a quick-look PNG summary chart.

    Args:
        case_name: Case folder name inside workspace.
        export_vtk: Run foamToVTK -latestTime to export VTK files into VTK/.
        generate_plot: Generate a PNG summary chart (probe temperature & HRR/burnt fraction) using matplotlib.
    """
    case_dir = runner.resolve_case_dir(case_name)
    if not case_dir.is_dir():
        return _json({"ok": False, "error": f"Case directory does not exist: {case_dir}"})

    foam_marker = case_dir / f"{case_dir.name}.foam"
    foam_marker.touch()
    out: dict[str, Any] = {
        "ok": True,
        "paraview_file": str(foam_marker),
        "paraview_command": f"paraview {shlex.quote(str(foam_marker))}",
    }

    if export_vtk:
        vtk_res = runner.run_command("foamToVTK -latestTime", case_dir=case_dir, timeout=180)
        out["vtk_export"] = {
            "ok": vtk_res["ok"],
            "vtk_dir": str(case_dir / "VTK"),
            "elapsed_sec": vtk_res.get("elapsed_sec"),
            "stderr": vtk_res.get("stderr", "")[-500:] if not vtk_res["ok"] else "",
        }

    if generate_plot:
        out["summary_plot"] = generate_summary_plot(case_dir)

    return _json(out)


# ---------------------------------------------------------------------------
# MCP Resources (Reference Knowledge)
# ---------------------------------------------------------------------------


@mcp.resource("openfoam://scenarios")
def resource_fire_scenarios() -> str:
    """Reference guide mapping Jet Fire, Flash Fire, and Pool Fire physics to OpenFOAM solvers and best practices."""
    return _json(
        {
            "scenarios": {
                "pool_fire": {
                    "solver": "fireFoam",
                    "physics": "Buoyancy-driven hydrocarbon diffusion flame, LES (kEqn) turbulence, EDM combustion, fvDOM thermal radiation (greyMeanAbsorptionEmission).",
                    "mesh_guideline": "Target characteristic fire diameter ratio D*/dx >= 10 for quantitative LES (D*/dx ~ 4-6 for coarse screening).",
                    "typical_outputs": ["Flame height vs Heskestad correlation", "Total HRR (MW)", "Incident radiant heat flux (kW/m2)"],
                },
                "jet_fire": {
                    "solver": "fireFoam",
                    "physics": "Momentum-dominated horizontal pipe leak or vertical gas flare diffusion flame, EDM combustion, fvDOM radiation, optional crosswind.",
                    "mesh_guideline": "Ensure nozzle patch resolves jet exit momentum and downwind domain >= 1.8x API 521 estimated flame length.",
                    "typical_outputs": ["Flame length & lift-off", "Thermal radiation contours (4.7, 12.5, 37.5 kW/m2)", "Downwind plume temperature"],
                },
                "flash_fire": {
                    "solver": "XiFoam",
                    "physics": "Premixed flammable vapor cloud ignition & turbulent flame front propagation using regress variable b (1=unburnt, 0=burnt), Gulders laminar flame speed Su, and Xi flame-wrinkling transport.",
                    "mesh_guideline": "Use unconfined open atmospheric boundaries for pure flash fire (low overpressure) or semi-confined/confined boundaries to study VCE overpressure buildup.",
                    "typical_outputs": ["Flame arrival time at probes", "Burnt cloud fraction (%)", "Peak flame temperature & overpressure (kPa/mbar)"],
                },
            },
            "supported_fuels": {k: asdict(v) for k, v in FUELS.items()},
        }
    )


@mcp.resource("openfoam://safety-thresholds")
def resource_safety_thresholds() -> str:
    """API 521 / SFPE thermal radiation thresholds and hydrocarbon flammability limits."""
    return _json(
        {
            "api_521_thermal_radiation_thresholds": API_521_RADIATION_THRESHOLDS,
            "flammability_limits_vol_pct": {
                k: {
                    "name": v.name,
                    "LFL_vol_pct": v.lfl_vol_pct,
                    "UFL_vol_pct": v.ufl_vol_pct,
                    "stoich_vol_pct": v.stoich_vol_pct,
                    "LHV_MJ_kg": v.lhv_mj_kg,
                }
                for k, v in FUELS.items()
            },
        }
    )


# ---------------------------------------------------------------------------
# MCP Prompts
# ---------------------------------------------------------------------------


@mcp.prompt()
def simulate_pool_fire(
    fuel: str = "C7H16",
    pool_diameter_m: float = 2.0,
    wind_speed_m_s: float = 2.0,
) -> str:
    """Structured workflow prompt for setting up and running an industrial Pool Fire simulation."""
    return (
        f"Run an OpenFOAM Pool Fire simulation for {fuel} with a {pool_diameter_m} m pool diameter "
        f"and {wind_speed_m_s} m/s crosswind:\n"
        "1. Call check_openfoam_environment to verify the local OpenFOAM runtime.\n"
        "2. Call create_fire_case(scenario='pool_fire', ...) and report the estimated Heskestad flame height, HRR (MW), and D*/dx mesh ratio.\n"
        "3. Call generate_mesh and verify checkMesh reports Mesh OK.\n"
        "4. Start run_simulation and monitor progress with get_simulation_status.\n"
        "5. Call extract_fire_metrics_tool and export_visualization, summarizing peak temperature, HRR, and API 521 radiant heat flux zones."
    )


@mcp.prompt()
def simulate_jet_fire(
    fuel: str = "CH4",
    mass_flow_rate_kg_s: float = 0.5,
    orientation: str = "horizontal",
) -> str:
    """Structured workflow prompt for setting up and running an industrial Jet Fire simulation."""
    return (
        f"Run an OpenFOAM {orientation} Jet Fire simulation for {fuel} at {mass_flow_rate_kg_s} kg/s:\n"
        "1. Call check_openfoam_environment to verify the local OpenFOAM runtime.\n"
        "2. Call create_fire_case(scenario='jet_fire', ...) and report the theoretical HRR (MW) and API 521 estimated flame length.\n"
        "3. Call generate_mesh and verify checkMesh quality.\n"
        "4. Run fireFoam via run_simulation and monitor Courant number and convergence via get_simulation_status.\n"
        "5. Extract API 521 thermal radiation levels (4.7, 12.5, 37.5 kW/m2) using extract_fire_metrics_tool and export_visualization."
    )


@mcp.prompt()
def simulate_flash_fire(
    fuel: str = "C3H8",
    cloud_length_m: float = 10.0,
    equivalence_ratio: float = 1.0,
    confinement: str = "unconfined",
) -> str:
    """Structured workflow prompt for setting up and running an industrial Flash Fire (premixed vapor cloud) simulation."""
    return (
        f"Run an OpenFOAM XiFoam Flash Fire simulation for a {cloud_length_m} m {fuel} vapor cloud "
        f"(phi={equivalence_ratio}, {confinement}):\n"
        "1. Call check_openfoam_environment.\n"
        "2. Call create_fire_case(scenario='flash_fire', ...) and confirm LFL/UFL flammability bounds.\n"
        "3. Call generate_mesh and verify checkMesh.\n"
        "4. Run XiFoam via run_simulation and monitor flame propagation via get_simulation_status.\n"
        "5. Call extract_fire_metrics_tool and export_visualization to report flame arrival times, burnt cloud %, peak temperature, and overpressure."
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
