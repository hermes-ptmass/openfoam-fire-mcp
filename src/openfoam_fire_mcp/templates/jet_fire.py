"""Jet Fire CFD case generator for OpenFOAM (fireFoam)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from ..fuels import resolve_fuel
from .common import (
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


def create_jet_fire_case(
    case_dir: Path,
    fuel: str = "CH4",
    nozzle_diameter_m: float = 0.1,
    mass_flow_rate_kg_s: float = 0.25,
    orientation: str = "horizontal",
    release_height_m: float = 1.5,
    wind_speed_m_s: float = 0.0,
    domain_length_m: float | None = None,
    domain_width_m: float | None = None,
    domain_height_m: float | None = None,
    mesh_resolution: str = "medium",
    turbulence_mode: str = "LES",
    radiation: bool = True,
    end_time_s: float = 5.0,
    write_interval_s: float = 0.25,
    n_procs: int = 4,
) -> dict[str, Any]:
    """Generate a 3D OpenFOAM fireFoam Jet Fire case (horizontal leak or vertical flare)."""
    fuel_spec = resolve_fuel(fuel)
    orient = orientation.strip().lower()
    if orient not in {"horizontal", "vertical"}:
        raise ValueError("orientation must be 'horizontal' or 'vertical'")

    nozzle_d = max(0.01, float(nozzle_diameter_m))
    m_dot = max(0.005, float(mass_flow_rate_kg_s))
    hrr_mw = m_dot * fuel_spec.lhv_mj_kg

    # Empirical API 521 / Chamberlain jet flame length correlation: L_f ~ 2.88 * (HRR_MW)^0.4
    est_flame_len = max(3.0, 2.88 * (hrr_mw ** 0.4) * 1.4)

    rho_fuel = ideal_gas_density(fuel_spec.mol_weight, temperature_k=300.0)
    nozzle_area = math.pi * (nozzle_d / 2.0) ** 2
    nominal_vel = m_dot / (rho_fuel * nozzle_area)

    if orient == "horizontal":
        lx = float(domain_length_m) if domain_length_m else round(max(12.0, 2.0 * est_flame_len), 1)
        ly = float(domain_width_m) if domain_width_m else round(max(6.0, 0.9 * est_flame_len), 1)
        lz = float(domain_height_m) if domain_height_m else round(max(6.0, release_height_m + 0.8 * est_flame_len), 1)
        res_map = {"coarse": (24, 16, 16), "medium": (40, 24, 24), "fine": (60, 34, 34)}
        nx, ny, nz = res_map.get(mesh_resolution.lower(), res_map["medium"])
        x_min, x_max = 0.0, lx
        y_min, y_max = -ly / 2.0, ly / 2.0
        z_min, z_max = 0.0, lz
        # Place jet release axis at z = 0.5*lz (or requested height clamped inside middle core)
        z_rel = round(min(max(release_height_m, 0.25 * lz), 0.65 * lz), 3)
        z_frac = z_rel / lz
        # Multi-grading concentrates cells tightly around y=0 and z=z_rel for sharp nozzle resolution
        core_y_frac = 0.12
        core_z_frac = 0.12
        z_lo = max(0.15, z_frac - core_z_frac / 2.0)
        z_hi = max(0.15, 1.0 - z_lo - core_z_frac)
        core_dy = (ly * core_y_frac) / max(2, int(round(ny * 0.34)))
        core_dz = (lz * core_z_frac) / max(2, int(round(nz * 0.34)))
        half_n = max(math.sqrt(nozzle_area) / 2.0, 0.75 * max(core_dy, core_dz))
        patch_area = (2.0 * half_n) ** 2
        eff_vel = min(120.0, max(1.0, m_dot / (rho_fuel * patch_area)))
        u_inlet = (eff_vel, 0.0, 0.0)
        box_min = (-0.01, -half_n, z_rel - half_n)
        box_max = (0.01, half_n, z_rel + half_n)
        grading_spec = (
            f"simpleGrading (\n"
            f"        2.5\n"
            f"        ((0.44 0.33 0.25) ({core_y_frac:.3f} 0.34 1) (0.44 0.33 4))\n"
            f"        (({z_lo:.3f} 0.33 0.25) ({core_z_frac:.3f} 0.34 1) ({z_hi:.3f} 0.33 4))\n"
            f"    )"
        )
        probes = [
            (round(0.15 * lx, 3), 0.0, round(z_rel, 3)),
            (round(0.35 * lx, 3), 0.0, round(z_rel, 3)),
            (round(0.55 * lx, 3), 0.0, round(z_rel, 3)),
            (round(0.75 * lx, 3), 0.0, round(z_rel, 3)),
            (round(0.35 * lx, 3), round(0.25 * ly, 3), round(z_rel, 3)),
            (round(0.35 * lx, 3), round(0.40 * ly, 3), round(z_rel, 3)),
        ]
    else:
        # Vertical jet / industrial gas flare
        lx = float(domain_length_m) if domain_length_m else round(max(8.0, 1.0 * est_flame_len), 1)
        ly = float(domain_width_m) if domain_width_m else lx
        lz = float(domain_height_m) if domain_height_m else round(max(12.0, 2.0 * est_flame_len), 1)
        res_map = {"coarse": (16, 16, 24), "medium": (24, 24, 40), "fine": (36, 36, 60)}
        nx, ny, nz = res_map.get(mesh_resolution.lower(), res_map["medium"])
        x_min, x_max = -lx / 2.0, lx / 2.0
        y_min, y_max = -ly / 2.0, ly / 2.0
        z_min, z_max = 0.0, lz
        z_rel = 0.0
        core_frac = 0.12
        core_dx = (lx * core_frac) / max(2, int(round(nx * 0.34)))
        core_dy = (ly * core_frac) / max(2, int(round(ny * 0.34)))
        half_n = max(math.sqrt(nozzle_area) / 2.0, 0.75 * max(core_dx, core_dy))
        patch_area = (2.0 * half_n) ** 2
        eff_vel = min(120.0, max(1.0, m_dot / (rho_fuel * patch_area)))
        u_inlet = (0.0, 0.0, eff_vel)
        box_min = (-half_n, -half_n, -0.01)
        box_max = (half_n, half_n, 0.01)
        grading_spec = (
            f"simpleGrading (\n"
            f"        ((0.44 0.33 0.25) ({core_frac:.3f} 0.34 1) (0.44 0.33 4))\n"
            f"        ((0.44 0.33 0.25) ({core_frac:.3f} 0.34 1) (0.44 0.33 4))\n"
            f"        2.5\n"
            f"    )"
        )
        probes = [
            (0.0, 0.0, round(0.15 * lz, 3)),
            (0.0, 0.0, round(0.35 * lz, 3)),
            (0.0, 0.0, round(0.55 * lz, 3)),
            (round(0.22 * lx, 3), 0.0, 1.5),
            (round(0.38 * lx, 3), 0.0, 1.5),
        ]

    case_dir.mkdir(parents=True, exist_ok=True)

    # 1. blockMeshDict
    block_mesh = (
        foam_header("dictionary", "blockMeshDict", "system")
        + f"""scale   1;

vertices
(
    ({x_min:g} {y_min:g} {z_min:g})
    ({x_max:g} {y_min:g} {z_min:g})
    ({x_max:g} {y_max:g} {z_min:g})
    ({x_min:g} {y_max:g} {z_min:g})
    ({x_min:g} {y_min:g} {z_max:g})
    ({x_max:g} {y_min:g} {z_max:g})
    ({x_max:g} {y_max:g} {z_max:g})
    ({x_min:g} {y_max:g} {z_max:g})
);

blocks
(
    hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) {grading_spec}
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
            (1 2 6 5)
        );
    }}
    sides
    {{
        type patch;
        faces
        (
            (0 4 7 3)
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

    # 2. topoSetDict & createPatchDict for nozzle `inlet`
    write_foam_file(
        case_dir / "system" / "topoSetDict",
        foam_header("dictionary", "topoSetDict", "system")
        + f"""actions
(
    {{
        name    nozzleFaces;
        type    faceSet;
        action  new;
        source  boxToFace;
        sourceInfo
        {{
            box ({box_min[0]:.4f} {box_min[1]:.4f} {box_min[2]:.4f}) ({box_max[0]:.4f} {box_max[1]:.4f} {box_max[2]:.4f});
        }}
    }}
);
""",
    )
    write_foam_file(
        case_dir / "system" / "createPatchDict",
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
        set nozzleFaces;
    }
);
""",
    )

    # 3. system/*
    write_foam_file(
        case_dir / "system" / "controlDict",
        render_firefoam_control_dict(
            end_time=end_time_s,
            delta_t=0.0005,
            write_interval=write_interval_s,
            max_co=0.45,
            probe_locations=probes,
            fuel_formula=fuel_spec.formula,
        ),
    )
    write_foam_file(case_dir / "system" / "fvSchemes", render_firefoam_fv_schemes(fuel_spec, turbulence_mode))
    write_foam_file(case_dir / "system" / "fvSolution", render_firefoam_fv_solution(fuel_spec, turbulence_mode))
    write_foam_file(case_dir / "system" / "decomposeParDict", render_decompose_par_dict(n_procs))

    # 4. constant/*
    write_foam_file(case_dir / "constant" / "thermophysicalProperties", render_firefoam_thermophysical_properties(fuel_spec))
    write_foam_file(case_dir / "constant" / "reactions", render_reactions(fuel_spec))
    write_foam_file(case_dir / "constant" / "thermo.compressibleGas", render_thermo_compressible_gas(fuel_spec))
    write_foam_file(case_dir / "constant" / "combustionProperties", render_firefoam_combustion_properties(cd=1.0, cedc=4.0))
    write_foam_file(case_dir / "constant" / "radiationProperties", render_radiation_properties(fuel_spec, radiation_on=radiation))
    write_foam_file(case_dir / "constant" / "turbulenceProperties", render_turbulence_properties(turbulence_mode))
    write_firefoam_aux_constants(case_dir, z_ref=z_max)

    # 5. 0/*
    # Set inlet turbulence energy from physical jet release velocity so EDM mixing reflects true jet shear
    k_jet = max(0.5, 1.5 * (0.08 * min(max(nominal_vel, eff_vel), 80.0)) ** 2)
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
    base
    {{
        type            noSlip;
    }}
    inlet
    {{
        type            fixedValue;
        value           uniform ({u_inlet[0]:.4f} {u_inlet[1]:.4f} {u_inlet[2]:.4f});
    }}
}}
""",
    )
    write_foam_file(
        case_dir / "0" / "T",
        foam_header("volScalarField", "T", "0")
        + """dimensions      [0 0 0 1 0 0 0];
internalField   uniform 300;
boundaryField
{
    "(outlet|sides)"
    {
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }
    base
    {
        type            zeroGradient;
    }
    inlet
    {
        type            fixedValue;
        value           uniform 300;
    }
}
""",
    )
    write_foam_file(
        case_dir / "0" / "p",
        foam_header("volScalarField", "p", "0")
        + """dimensions      [1 -1 -2 0 0 0 0];
internalField   uniform 101325;
boundaryField
{
    ".*"
    {
        type            calculated;
        value           $internalField;
    }
}
""",
    )
    write_foam_file(
        case_dir / "0" / "p_rgh",
        foam_header("volScalarField", "p_rgh", "0")
        + """dimensions      [1 -1 -2 0 0 0 0];
internalField   uniform 0;
boundaryField
{
    "(outlet|sides)"
    {
        type            prghTotalPressure;
        p0              $internalField;
        value           $internalField;
    }
    base
    {
        type            fixedFluxPressure;
        value           $internalField;
    }
    inlet
    {
        type            fixedFluxPressure;
        value           $internalField;
    }
}
""",
    )
    write_foam_file(
        case_dir / "0" / fuel_spec.formula,
        foam_header("volScalarField", fuel_spec.formula, "0")
        + """dimensions      [0 0 0 0 0 0 0];
internalField   uniform 0;
boundaryField
{
    "(outlet|sides)"
    {
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }
    base
    {
        type            zeroGradient;
    }
    inlet
    {
        type            fixedValue;
        value           uniform 1.0;
    }
}
""",
    )
    write_foam_file(
        case_dir / "0" / "O2",
        foam_header("volScalarField", "O2", "0")
        + """dimensions      [0 0 0 0 0 0 0];
internalField   uniform 0.23301;
boundaryField
{
    "(outlet|sides)"
    {
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }
    base
    {
        type            zeroGradient;
    }
    inlet
    {
        type            fixedValue;
        value           uniform 0;
    }
}
""",
    )
    write_foam_file(
        case_dir / "0" / "N2",
        foam_header("volScalarField", "N2", "0")
        + """dimensions      [0 0 0 0 0 0 0];
internalField   uniform 0.76699;
boundaryField
{
    ".*"
    {
        type            calculated;
        value           $internalField;
    }
}
""",
    )
    write_foam_file(
        case_dir / "0" / "Ydefault",
        foam_header("volScalarField", "Ydefault", "0")
        + """dimensions      [0 0 0 0 0 0 0];
internalField   uniform 0;
boundaryField
{
    "(outlet|sides)"
    {
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }
    base
    {
        type            zeroGradient;
    }
    inlet
    {
        type            fixedValue;
        value           uniform 0;
    }
}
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
    base
    {{
        type            zeroGradient;
    }}
    inlet
    {{
        type            fixedValue;
        value           uniform {k_jet:.5g};
    }}
}}
""",
    )
    if turbulence_mode.upper() == "RAS":
        write_foam_file(
            case_dir / "0" / "epsilon",
            foam_header("volScalarField", "epsilon", "0")
            + """dimensions      [0 2 -3 0 0 0 0];
internalField   uniform 1e-3;
boundaryField
{
    "(outlet|sides)"
    {
        type            inletOutlet;
        inletValue      $internalField;
        value           $internalField;
    }
    base
    {
        type            epsilonWallFunction;
        value           $internalField;
    }
    inlet
    {
        type            fixedValue;
        value           uniform 1.0;
    }
}
""",
        )
    for field_name, dims in (("nut", "[0 2 -1 0 0 0 0]"), ("alphat", "[1 -1 -1 0 0 0 0]")):
        write_foam_file(
            case_dir / "0" / field_name,
            foam_header("volScalarField", field_name, "0")
            + f"""dimensions      {dims};
internalField   uniform 0;
boundaryField
{{
    ".*"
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
    write_foam_file(allclean, "#!/usr/bin/env bash\nrm -rf constant/polyMesh postProcessing processor* log.* [1-9]* 0.*\n")
    make_executable(allclean)

    (case_dir / f"{case_dir.name}.foam").touch()

    metadata = {
        "scenario": "jet_fire",
        "solver": "fireFoam",
        "orientation": orient,
        "fuel": fuel_spec.formula,
        "fuel_name": fuel_spec.name,
        "nozzle_diameter_m": nozzle_d,
        "mass_flow_rate_kg_s": m_dot,
        "heat_release_rate_mw": round(hrr_mw, 3),
        "nominal_jet_velocity_m_s": round(nominal_vel, 2),
        "effective_patch_velocity_m_s": round(eff_vel, 2),
        "release_height_m": z_rel,
        "wind_speed_m_s": wind_speed_m_s,
        "api521_estimated_flame_length_m": round(est_flame_len, 2),
        "domain_m": {"Lx": lx, "Ly": ly, "Lz": lz},
        "mesh_cells": {"nx": nx, "ny": ny, "nz": nz, "total": nx * ny * nz},
        "turbulence_mode": turbulence_mode.upper(),
        "radiation": radiation,
        "end_time_s": end_time_s,
        "probes": probes,
        "mesh_commands": ["blockMesh", "topoSet", "createPatch -overwrite"],
    }
    (case_dir / "fire_case_meta.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata
