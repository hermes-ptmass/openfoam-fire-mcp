# OpenFOAM Fire CFD MCP Server for Antigravity

Connect **Antigravity** on your local computer to **OpenFOAM** (`fireFoam` & `XiFoam`) over the Model Context Protocol (MCP) to generate, mesh, run, monitor, and analyze real 3D hydrocarbon fire simulations:

- **Pool Fire** (`fireFoam`): Buoyancy-driven hydrocarbon pool fire (`CH4`, `C3H8`, `C7H16`/crude/diesel proxy), LES (`kEqn`) or RANS (`kEpsilon`), Eddy Dissipation Model (`EDM`), `fvDOM` thermal radiation (`greyMeanAbsorptionEmission`), crosswind tilt, Heskestad flame-height check, and API 521 heat-flux probes.
- **Jet Fire** (`fireFoam`): High-momentum horizontal pipe/flange leak or vertical gas flare (`CH4`, `C3H8`, `C7H16`), `EDM` combustion, `fvDOM` thermal radiation, crosswind option, and downwind/radial API 521 heat-flux probes.
- **Flash Fire** (`XiFoam`): Premixed flammable vapor cloud ignition & turbulent flame front propagation (`Gulders` laminar flame speed `Su`, `Xi` flame-wrinkling transport, `b` regress variable), configurable equivalence ratio $\phi$, ignition site, and confinement (`unconfined`, `semi_confined`, `confined`), tracking flame arrival times, burnt cloud fraction, peak temperature, and overpressure.

Supports both **native OpenFOAM** (Linux / WSL2 — ESI OpenCFD v1912–v2412 or OpenFOAM Foundation) and **Docker OpenFOAM** (`opencfd/openfoam-default` — Windows, macOS, Linux).

---

## Quick Local Setup (2 Minutes)

### Prerequisites

1. **Python 3.10+** (or `uv`)
2. **OpenFOAM** via either:
   - **Native Linux / WSL2**: e.g., `sudo apt-get install openfoam` (or ESI OpenFOAM `openfoam2412-default`), **OR**
   - **Docker** (Windows / macOS / Linux): install Docker Desktop and run:
     ```bash
     docker pull opencfd/openfoam-default
     ```

### Automated Install (Recommended)

**Linux / macOS / WSL2:**
```bash
chmod +x scripts/install_local.sh
./scripts/install_local.sh
```

**Windows (PowerShell):**
```powershell
.\scripts\install_local.ps1
```

The installer:
1. Creates `.venv` and installs `openfoam-fire-mcp` (plus `matplotlib`/`numpy` for quick-look plots).
2. Safely backs up and merges the `"openfoam-fire"` server entry into `~/.gemini/config/mcp_config.json`.
3. Installs the companion Antigravity skill (`openfoam-fire-cfd`) into `~/.gemini/config/skills/openfoam-fire-cfd/SKILL.md`.

### Manual Antigravity Configuration

Add the following to `~/.gemini/config/mcp_config.json` (or `%USERPROFILE%\.gemini\config\mcp_config.json` on Windows):

```json
{
  "mcpServers": {
    "openfoam-fire": {
      "command": "/ABSOLUTE/PATH/TO/openfoam-fire-mcp/.venv/bin/python",
      "args": ["-m", "openfoam_fire_mcp.server"],
      "env": {
        "OPENFOAM_MODE": "auto",
        "OPENFOAM_WORKSPACE": "/ABSOLUTE/PATH/TO/openfoam-fire-cases",
        "OPENFOAM_DOCKER_IMAGE": "opencfd/openfoam-default"
      }
    }
  }
}
```

Then open **Additional Options (...) > MCP Servers** in Antigravity to verify `openfoam-fire` is connected.

### Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `OPENFOAM_MODE` | `auto` | `auto` (native first, Docker fallback), `native`, or `docker` |
| `OPENFOAM_BASHRC` | *(auto-detected)* | Explicit path to OpenFOAM `etc/bashrc` (e.g. `/usr/lib/openfoam/openfoam2412/etc/bashrc`) |
| `OPENFOAM_DOCKER_IMAGE` | `opencfd/openfoam-default` | Docker image used when `OPENFOAM_MODE=docker` |
| `OPENFOAM_WORKSPACE` | `~/openfoam-fire-cases` | Sandboxed directory where CFD cases and logs are stored |

---

## Available MCP Tools

| Tool | Purpose |
| :--- | :--- |
| `check_openfoam_environment` | Detects native/Docker OpenFOAM, solvers (`fireFoam`, `XiFoam`, `reactingFoam`), utilities, and CPU cores |
| `create_fire_case` | Generates a complete OpenFOAM case (`0/`, `constant/`, `system/`, `Allrun`, `.foam`) for `pool_fire`, `jet_fire`, or `flash_fire` |
| `inspect_case` | Lists case files/metadata or reads any OpenFOAM dictionary |
| `update_case_parameter` | Updates OpenFOAM dictionary values cleanly via `foamDictionary` |
| `generate_mesh` | Runs `blockMesh` (+ `topoSet` & `createPatch` for pool/nozzle patches) and reports `checkMesh` quality |
| `run_simulation` | Runs `fireFoam`, `XiFoam`, or `reactingFoam` (serial or MPI parallel, background or foreground) |
| `get_simulation_status` | Monitors progress %, Courant number, peak temperature, and convergence/divergence health |
| `stop_simulation` | Cleanly stops a running simulation (supports OpenFOAM `stopAt writeNow` checkpointing) |
| `extract_fire_metrics_tool` | Extracts peak `T`, total HRR (MW), API 521 radiant heat flux (kW/m²) at probes, and flash-fire burnt % & overpressure |
| `export_visualization` | Exports `.foam` (ParaView), optional VTK (`foamToVTK`), and a quick-look PNG engineering plot |

## Example Prompts in Antigravity

- **Pool Fire**: *"Create a 2 m diameter crude/heptane pool fire with 2 m/s wind, mesh it, run fireFoam, and check API 521 radiation zones."*
- **Jet Fire**: *"Simulate a horizontal 0.5 kg/s natural gas (CH4) jet fire from a 50 mm leak at 1.5 m height and report downwind radiant heat flux."*
- **Flash Fire**: *"Run an unconfined propane (C3H8) flash fire in an 8 m × 6 m × 3 m vapor cloud ignited at the center and report flame arrival times and peak overpressure."*

## Visualization in ParaView

Every generated case includes a `<case_name>.foam` file. Open it directly in ParaView:
```bash
paraview ~/openfoam-fire-cases/<case_name>/<case_name>.foam
```
Color by `T` (Temperature) or create a `T = 800 K` / `Qdot` / `b = 0.5` isosurface / volume render to inspect the 3D flame envelope.
