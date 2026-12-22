---
name: openfoam-fire-cfd
description: Run and analyze real industrial hydrocarbon fire CFD simulations (Jet Fire, Flash Fire, and Pool Fire) in OpenFOAM via the openfoam-fire MCP server, including mesh quality verification, Courant stability monitoring, API 521 thermal radiation assessment, and ParaView export.
---

# OpenFOAM Industrial Fire CFD Workflow

Use this skill whenever the user wants to model real flames or industrial hydrocarbon fire consequences (**Jet Fire**, **Flash Fire**, or **Pool Fire**) with OpenFOAM via the `openfoam-fire` MCP server.

## 1. Solver & Scenario Mapping

| Scenario | OpenFOAM Solver | Core Physics | Key Consequence Outputs |
| :--- | :--- | :--- | :--- |
| **Pool Fire** | `fireFoam` | Buoyancy-driven diffusion flame, LES (`kEqn`), `EDM` combustion, `fvDOM` thermal radiation (`greyMeanAbsorptionEmission`), crosswind tilt | Flame height (vs. Heskestad), Total HRR (MW), radiant heat flux at receptors (kW/m²) |
| **Jet Fire** | `fireFoam` | High-momentum pressurized horizontal leak or vertical gas flare, LES/RAS, `EDM` combustion, `fvDOM` radiation | Flame length (vs. API 521), downwind plume `T`, API 521 radiation zones (4.7 / 12.5 / 37.5 kW/m²) |
| **Flash Fire** | `XiFoam` | Premixed vapor cloud ignition & turbulent flame front sweep (`b` regress variable, `Gulders` laminar speed `Su`, `Xi` wrinkling) | Flame arrival time, burnt cloud fraction (%), peak temperature, overpressure (kPa/mbar) by confinement |

## 2. Standard Execution Procedure

1. **Verify Runtime**: Call `check_openfoam_environment` first. Confirm whether `native` OpenFOAM or `docker` (`opencfd/openfoam-default`) is active and that `fireFoam` / `XiFoam` / `blockMesh` are available.
2. **Create Case**: Call `create_fire_case` with the user's scenario (`pool_fire`, `jet_fire`, or `flash_fire`), fuel (`CH4`, `C3H8`, or `C7H16`), and physical parameters.
   - Start with `mesh_resolution="coarse"` and short `end_time_s` for quick physics/stability validation, then refine to `"medium"` or `"fine"` for quantitative results.
   - For Pool Fires, check the reported `d_star_over_dx` ratio ($D^*/\Delta x$): target `>= 5` for screening and `>= 10` for quantitative LES.
3. **Generate & Verify Mesh**: Call `generate_mesh(case_name=..., run_check_mesh=True)`. Confirm `mesh_ok_flag: true` before running the solver.
4. **Run Solver**: Call `run_simulation` (`background=True` for real runs, `parallel=True` if > 50,000 cells and multi-core host).
5. **Monitor Convergence**: Poll `get_simulation_status(job_id=...)` to check:
   - `latest_max_courant` (keep `<= 0.5–0.7`; if diverging or `has_nan_warning`, lower `maxCo` via `update_case_parameter` on `system/controlDict` and restart).
   - `latest_t_max_k` (confirm flame ignition `> 1200 K`).
6. **Extract Engineering Metrics & Visualize**:
   - Call `extract_fire_metrics_tool` to evaluate peak temperature, HRR (MW), flash-fire burnt % & overpressure, and probe radiant heat flux against **API 521 thresholds**:
     - `1.6 kW/m²`: Continuous safe exposure
     - `4.7 kW/m²`: Emergency action limit (15–20 s pain threshold)
     - `6.3 kW/m²`: Personnel escape limit
     - `12.5 kW/m²`: Piloted wood ignition / severe injury
     - `37.5 kW/m²`: Process equipment & structural damage
   - Call `export_visualization(case_name=..., export_vtk=False, generate_plot=True)` to generate the summary PNG chart and `.foam` marker for 3D rendering in ParaView.

## 3. Tuning & Troubleshooting Tips

- **High Courant / instability in Jet Fire**: Reduce `maxCo` to `0.3` and `deltaT` to `1e-4` in `system/controlDict`.
- **Slow radiation solve**: Increase `solverFreq` from `5` to `10` in `constant/radiationProperties`, or set `radiation off;` during initial flow check before turning it back on.
- **Unconfined vs. Confined Flash Fire**: Use `confinement="unconfined"` for an open-air flash fire (low overpressure, thermal hazard), or `"semi_confined"` / `"confined"` to study vapor cloud explosion (VCE) pressure buildup.
