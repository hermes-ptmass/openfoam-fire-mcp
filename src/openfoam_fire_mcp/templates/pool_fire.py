"""Pool Fire CFD case generator for OpenFOAM (fireFoam)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from ..fuels import resolve_fuel
from .common import (
    estimate_characteristic_fire_diameter,
    estimate_pool_flame_height_heskestad,
    foam_header,
    ideal_gas_density,
    make_executable,
    render_decompose_par_dict,
    render_firefoam_combustion_properties,
    render_firefoam_control_dict,
    render_firefoam_fv_schemes,
    render_firefoam_fv_solution,
    render_firefoam_thermophysical_properties,
    render_radiation_properties,
    render_reactions,
    render_thermo_compressible_gas,
    render_turbulence_properties,
    write_firefoam_aux_constants,
    write_foam_file,
)


def create_pool_fire_case(
    case_dir: Path,
    fuel: str = "CH4",
    pool_diameter_m: float = 1.0,
    heat_release_rate_mw: float | None = None,
    burning_rate_kg_m2_s: float = 0.055,
    wind_speed_m_s: float = 0.0,
    domain_width_m: float | None = None,
    domain_height_m: float | None = None,
    mesh_resolution: str = "medium",
    turbulence_mode: str = "LES",
    radiation: bool = True,
    end_time_s: float = 10.0,
    write_interval_s: float = 0.5,
    n_procs: int = 4,
) -> dict[str, Any]:
    """Generate a complete 3D OpenFOAM fireFoam Pool Fire case."""
    fuel_spec = resolve_fuel(fuel)
    pool_diameter_m = max(0.1, float(pool_diameter_m))
    pool_area = math.pi * (pool_diameter_m / 2.0) ** 2

    if heat_release_rate_mw is not None and heat_release_rate_mw > 0:
        hrr_mw = float(heat_release_rate_mw)
        mass_flow_kg_s = hrr_mw / fuel_spec.lhv_mj_kg
        actual_burning_rate = mass_flow_kg_s / pool_area
    else:
        actual_burning_rate = max(0.005, float(burning_rate_kg_m2_s))
        mass_flow_kg_s = actual_burning_rate * pool_area
        hrr_mw = mass_flow_kg_s * fuel_spec.lhv_mj_kg

    hrr_kw = hrr_mw * 1000.0
    rho_fuel = ideal_gas_density(fuel_spec.mol_weight, temperature_k=300.0)
    # Effective square patch side equal in area to circular pool (or cylinderToFace)
    half_side = math.sqrt(pool_area) / 2.0
    inlet_vel_z = mass_flow_kg_s / (rho_fuel * pool_area)

    est_flame_h = estimate_pool_flame_height_heskestad(hrr_kw, pool_diameter_m)
    d_star = estimate_characteristic_fire_diameter(hrr_kw)

    # Auto-size domain to avoid boundary interference
    w_dom = float(domain_width_m) if domain_width_m else max(6.0 * pool_diameter_m, 2.5 * est_flame_h)
    h_dom = float(domain_height_m) if domain_height_m else max(5.0 * pool_diameter_m, 2.2 * est_flame_h)
    w_dom = round(w_dom, 2)
    h_dom = round(h_dom, 2)

    res_map = {"coarse": (16, 16, 20), "medium": (28, 28, 36), "fine": (44, 44, 56)}
    nx, ny, nz = res_map.get(mesh_resolution.lower(), res_map["medium"])

    # Ensure pool patch spans at least 2 cells in X and Y
    dx = w_dom / nx
    dy = w_dom / ny
    dz = h_dom / nz
    patch_half = max(half_side, 1.05 * max(dx, dy))
    actual_patch_area = (2.0 * patch_half) ** 2
    # Adjust velocity if mesh forced a slightly wider square patch so total HRR is conserved!
    inlet_vel_z_adjusted = mass_flow_kg_s / (rho_fuel * actual_patch_area)

    case_dir.mkdir(parents=True, exist_ok=True)
    x_min, x_max = -w_dom / 2.0, w_dom / 2.0
    y_min, y_max = -w_dom / 2.0, w_dom / 2.0

    # 1. system/blockMeshDict
    wind_enabled = wind_speed_m_s > 1e-4
    xmin_patch = "windInlet" if wind_enabled else "sides"
    block_mesh = (
        foam_header("dictionary", "blockMeshDict", "system")
        + f"""scale   1;

vertices
(
    ({x_min:g} {y_min:g} 0)
    ({x_max:g} {y_min:g} 0)
    ({x_max:g} {y_max:g} 0)
    ({x_min:g} {y_max:g} 0)
    ({x_min:g} {y_min:g} {h_dom:g})
    ({x_max:g} {y_min:g} {h_dom:g})
    ({x_max:g} {y_max:g} {h_dom:g})
    ({x_min:g} {y_max:g} {h_dom:g})
);

blocks
(
    hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1.5)
);

edges
(
);

boundary
(
    base
    {{
        type wall;
        faces
        (
            (0 3 2 1)
        );
    }}
    outlet
    {{
        type patch;
        faces
        (
            (4 5 6 7)
        );
    }}
    {xmin_patch}
    {{
        type patch;
        faces
        (
            (0 4 7 3)
        );
    }}
    sides
    {{
        type patch;
        faces
        (
            (1 2 6 5)
            (0 1 5 4)
            (3 7 6 2)
        );
    }}
);

mergePatchPairs
(
);
"""
    )
    if not wind_enabled:
        # Merge x_min face directly into sides so there are no duplicate patch names
        block_mesh = (
            foam_header("dictionary", "blockMeshDict", "system")
            + f"""scale   1;

vertices
(
    ({x_min:g} {y_min:g} 0)
    ({x_max:g} {y_min:g} 0)
    ({x_max:g} {y_max:g} 0)
    ({x_min:g} {y_max:g} 0)
    ({x_min:g} {y_min:g} {h_dom:g})
    ({x_max:g} {y_min:g} {h_dom:g})
    ({x_max:g} {y_max:g} {h_dom:g})
    ({x_min:g} {y_max:g} {h_dom:g})
);

blocks
(
    hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1.5)
);

edges
(
);

boundary
(
    base
    {{
        type wall;
        faces
        (
            (0 3 2 1)
        );
    }}
    outlet
    {{
        type patch;
        faces
        (
            (4 5 6 7)
        );
    }}
    sides
    {{
        type patch;
        faces
        (
            (0 4 7 3)
            (1 2 6 5)
            (0 1 5 4)
            (3 7 6 2)
        );
    }}
);

mergePatchPairs
(
);
"""
        )
    write_foam_file(case_dir / "system" / "blockMeshDict", block_mesh)

    # 2. system/topoSetDict & createPatchDict to carve pool burner patch `inlet` on z=0
    topo_set = (
        foam_header("dictionary", "topoSetDict", "system")
        + f"""actions
(
    {{
        name    poolFaces;
        type    faceSet;
        action  new;
        source  boxToFace;
        sourceInfo
        {{
            box ({-patch_half:.4f} {-patch_half:.4f} -0.01) ({patch_half:.4f} {patch_half:.4f} 0.01);
        }}
    }}
);
"""
    )
    write_foam_file(case_dir / "system" / "topoSetDict", topo_set)

    create_patch = (
        foam_header("dictionary", "createPatchDict", "system")
        + """pointSync false;

patches
(
    {
        name inlet;
        patchInfo
        {
            type patch;
        }
        constructFrom set;
        set poolFaces;
    }
);
"""
    )
    write_foam_file(case_dir / "system" / "createPatchDict", create_patch)

    # 3. Probe locations (flame axis + radial/downwind safety receptors at z=1.5m or 0.25*h_dom)
    z_rec = min(1.5, 0.25 * h_dom)
    probes: list[tuple[float, float, float]] = [
        (0.0, 0.0, round(0.15 * h_dom, 3)),
        (0.0, 0.0, round(0.35 * h_dom, 3)),
        (0.0, 0.0, round(0.60 * h_dom, 3)),
    ]
    for frac in (0.18, 0.30, 0.42):
        rx = round(frac * w_dom, 3)
        if rx < x_max - 0.5 * dx:
            probes.append((rx, 0.0, round(z_rec, 3)))

    # 4. system/controlDict, fvSchemes, fvSolution, decomposeParDict
    write_foam_file(
        case_dir / "system" / "controlDict",
        render_firefoam_control_dict(
            end_time=end_time_s,
            delta_t=0.002,
            write_interval=write_interval_s,
            max_co=0.5,
            probe_locations=probes,
            fuel_formula=fuel_spec.formula,
        ),
    )
    write_foam_file(case_dir / "system" / "fvSchemes", render_firefoam_fv_schemes(fuel_spec, turbulence_mode))
    write_foam_file(case_dir / "system" / "fvSolution", render_firefoam_fv_solution(fuel_spec, turbulence_mode))
    write_foam_file(case_dir / "system" / "decomposeParDict", render_decompose_par_dict(n_procs))

    # 5. constant/*
    write_foam_file(case_dir / "constant" / "thermophysicalProperties", render_firefoam_thermophysical_properties(fuel_spec))
    write_foam_file(case_dir / "constant" / "reactions", render_reactions(fuel_spec))
    write_foam_file(case_dir / "constant" / "thermo.compressibleGas", render_thermo_compressible_gas(fuel_spec))
    write_foam_file(case_dir / "constant" / "combustionProperties", render_firefoam_combustion_properties(cd=1.0, cedc=4.0))
    write_foam_file(case_dir / "constant" / "radiationProperties", render_radiation_properties(fuel_spec, radiation_on=radiation))
    write_foam_file(case_dir / "constant" / "turbulenceProperties", render_turbulence_properties(turbulence_mode))
    write_firefoam_aux_constants(case_dir, z_ref=h_dom)

    # 6. 0/* boundary conditions
    wind_bc_u = (
        f"""    windInlet
    {{
        type            fixedValue;
        value           uniform ({wind_speed_m_s:g} 0 0);
    }}\n"""
        if wind_enabled
        else ""
    )
    wind_bc_open_scalar = (
        """    windInlet
    {
        type            fixedValue;
        value           $internalField;
    }\n"""
        if wind_enabled
        else ""
    )
    wind_bc_prgh = (
        """    windInlet
    {
        type            fixedFluxPressure;
        value           $internalField;
    }\n"""
        if wind_enabled
        else ""
    )
    wind_bc_calc = (
        """    windInlet
    {
        type            calculated;
        value           $internalField;
    }\n"""
        if wind_enabled
        else ""
    )
    wind_bc_zg = (
        """    windInlet
    {
        type            zeroGradient;
    }\n"""
        if wind_enabled
        else ""
    )

    k_inlet = max(1e-3, 1.5 * (0.1 * max(inlet_vel_z_adjusted, 0.2)) ** 2)

    write_foam_file(
        case_dir / "0" / "U",
        foam_header("volVectorField", "U", "0")
        + f"""dimensions      [0 1 -1 0 0 0 0];
internalField   uniform ({wind_speed_m_s:g} 0 0);
boundaryField
{{
    "(outlet|sides)"
    {{
        type            pressureInletOutletVelocity;
        value           uniform ({wind_speed_m_s:g} 0 0);
    }}
{wind_bc_u}    base
    {{
        type            noSlip;
    }}
    inlet
    {{
        type            fixedValue;
        value           uniform (0 0 {inlet_vel_z_adjusted:.5f});
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / "T",
        foam_header("volScalarField", "T", "0")
        + f"""dimensions      [0 0 0 1 0 0 0];
internalField   uniform 300;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }}
{wind_bc_open_scalar}    base
    {{
        type            zeroGradient;
    }}
    inlet
    {{
        type            fixedValue;
        value           uniform 350;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / "p",
        foam_header("volScalarField", "p", "0")
        + f"""dimensions      [1 -1 -2 0 0 0 0];
internalField   uniform 101325;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            calculated;
        value           $internalField;
    }}
{wind_bc_calc}    base
    {{
        type            calculated;
        value           $internalField;
    }}
    inlet
    {{
        type            calculated;
        value           $internalField;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / "p_rgh",
        foam_header("volScalarField", "p_rgh", "0")
        + f"""dimensions      [1 -1 -2 0 0 0 0];
internalField   uniform 0;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            prghTotalPressure;
        p0              $internalField;
        value           $internalField;
    }}
{wind_bc_prgh}    base
    {{
        type            fixedFluxPressure;
        value           $internalField;
    }}
    inlet
    {{
        type            fixedFluxPressure;
        value           $internalField;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / fuel_spec.formula,
        foam_header("volScalarField", fuel_spec.formula, "0")
        + f"""dimensions      [0 0 0 0 0 0 0];
internalField   uniform 0;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }}
{wind_bc_open_scalar}    base
    {{
        type            zeroGradient;
    }}
    inlet
    {{
        type            fixedValue;
        value           uniform 1.0;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / "O2",
        foam_header("volScalarField", "O2", "0")
        + f"""dimensions      [0 0 0 0 0 0 0];
internalField   uniform 0.23301;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }}
{wind_bc_open_scalar}    base
    {{
        type            zeroGradient;
    }}
    inlet
    {{
        type            fixedValue;
        value           uniform 0;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / "N2",
        foam_header("volScalarField", "N2", "0")
        + f"""dimensions      [0 0 0 0 0 0 0];
internalField   uniform 0.76699;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            calculated;
        value           $internalField;
    }}
{wind_bc_calc}    base
    {{
        type            calculated;
        value           $internalField;
    }}
    inlet
    {{
        type            calculated;
        value           $internalField;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / "Ydefault",
        foam_header("volScalarField", "Ydefault", "0")
        + f"""dimensions      [0 0 0 0 0 0 0];
internalField   uniform 0;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }}
{wind_bc_open_scalar}    base
    {{
        type            zeroGradient;
    }}
    inlet
    {{
        type            fixedValue;
        value           uniform 0;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / "k",
        foam_header("volScalarField", "k", "0")
        + f"""dimensions      [0 2 -2 0 0 0 0];
internalField   uniform 1e-3;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }}
{wind_bc_open_scalar}    base
    {{
        type            zeroGradient;
    }}
    inlet
    {{
        type            fixedValue;
        value           uniform {k_inlet:.5g};
    }}
}}
""",
    )

    if turbulence_mode.upper() == "RAS":
        write_foam_file(
            case_dir / "0" / "epsilon",
            foam_header("volScalarField", "epsilon", "0")
            + f"""dimensions      [0 2 -3 0 0 0 0];
internalField   uniform 1e-3;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }}
{wind_bc_open_scalar}    base
    {{
        type            epsilonWallFunction;
        value           $internalField;
    }}
    inlet
    {{
        type            fixedValue;
        value           uniform 0.01;
    }}
}}
""",
        )

    write_foam_file(
        case_dir / "0" / "nut",
        foam_header("volScalarField", "nut", "0")
        + f"""dimensions      [0 2 -1 0 0 0 0];
internalField   uniform 0;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            zeroGradient;
    }}
{wind_bc_zg}    base
    {{
        type            zeroGradient;
    }}
    inlet
    {{
        type            zeroGradient;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / "alphat",
        foam_header("volScalarField", "alphat", "0")
        + f"""dimensions      [1 -1 -1 0 0 0 0];
internalField   uniform 0;
boundaryField
{{
    "(outlet|sides)"
    {{
        type            zeroGradient;
    }}
{wind_bc_zg}    base
    {{
        type            zeroGradient;
    }}
    inlet
    {{
        type            zeroGradient;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "0" / "IDefault",
        foam_header("volScalarField", "IDefault", "0")
        + """dimensions      [1 0 -3 0 0 0 0];
internalField   uniform 0;
boundaryField
{
    ".*"
    {
        type            greyDiffusiveRadiation;
        value           uniform 0;
    }
}
""",
    )

    write_foam_file(
        case_dir / "0" / "G",
        foam_header("volScalarField", "G", "0")
        + """dimensions      [1 0 -3 0 0 0 0];
internalField   uniform 0;
boundaryField
{
    ".*"
    {
        type            MarshakRadiation;
        value           uniform 0;
    }
}
""",
    )

    # 7. Allrun & Allclean + metadata + ParaView .foam marker
    allrun = case_dir / "Allrun"
    write_foam_file(
        allrun,
        """#!/usr/bin/env bash
set -e
blockMesh
topoSet
createPatch -overwrite
checkMesh
fireFoam
""",
    )
    make_executable(allrun)

    allclean = case_dir / "Allclean"
    write_foam_file(
        allclean,
        """#!/usr/bin/env bash
rm -rf constant/polyMesh postProcessing processor* log.* [1-9]* 0.*
""",
    )
    make_executable(allclean)

    (case_dir / f"{case_dir.name}.foam").touch()

    metadata = {
        "scenario": "pool_fire",
        "solver": "fireFoam",
        "fuel": fuel_spec.formula,
        "fuel_name": fuel_spec.name,
        "pool_diameter_m": pool_diameter_m,
        "heat_release_rate_mw": round(hrr_mw, 3),
        "mass_flow_rate_kg_s": round(mass_flow_kg_s, 4),
        "burning_rate_kg_m2_s": round(actual_burning_rate, 4),
        "inlet_velocity_m_s": round(inlet_vel_z_adjusted, 4),
        "wind_speed_m_s": wind_speed_m_s,
        "domain_m": {"Lx": w_dom, "Ly": w_dom, "Lz": h_dom},
        "mesh_cells": {"nx": nx, "ny": ny, "nz": nz, "total": nx * ny * nz},
        "mesh_dx_m": round(dx, 3),
        "characteristic_fire_diameter_d_star_m": round(d_star, 3),
        "d_star_over_dx": round(d_star / dx, 2),
        "heskestad_estimated_flame_height_m": round(est_flame_h, 2),
        "turbulence_mode": turbulence_mode.upper(),
        "radiation": radiation,
        "end_time_s": end_time_s,
        "probes": probes,
        "mesh_commands": ["blockMesh", "topoSet", "createPatch -overwrite"],
    }
    (case_dir / "fire_case_meta.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata
