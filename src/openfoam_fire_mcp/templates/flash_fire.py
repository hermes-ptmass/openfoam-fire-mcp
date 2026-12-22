"""Flash Fire (premixed vapor cloud ignition & flame propagation) generator for OpenFOAM (XiFoam)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..fuels import resolve_fuel
from .common import (
    foam_header,
    make_executable,
    render_decompose_par_dict,
    write_foam_file,
)


# Validated reactant/product JANAF properties for homogeneous stoichiometric-range mixtures
_XIFOAM_THERMO: dict[str, dict[str, Any]] = {
    "CH4": {
        "stoich_afr": 17.16,
        "reactants_mw": 27.63,
        "reactants_hi": "( 3.214 0.00192 -6.58e-07 1.04e-10 -6.15e-15 -1480.2 4.71 )",
        "reactants_lo": "( 3.556 -0.00051 4.12e-06 -3.52e-09 1.01e-12 -1472.5 3.31 )",
        "products_mw": 27.63,
        "products_hi": "( 3.065 0.00178 -5.89e-07 8.92e-11 -5.01e-15 -10912.4 5.24 )",
        "products_lo": "( 3.442 0.00062 -1.75e-07 1.18e-09 -7.42e-13 -10988.1 3.28 )",
    },
    "C3H8": {
        "stoich_afr": 15.675,
        "reactants_mw": 29.4649,
        "reactants_hi": "( 3.24515 0.00202212 -6.98806e-07 1.11477e-10 -6.60444e-15 -1601.58 4.60831 )",
        "reactants_lo": "( 3.60909 -0.000628822 4.45105e-06 -3.81328e-09 1.0553e-12 -1587.86 3.21309 )",
        "products_mw": 28.3233,
        "products_hi": "( 3.10561 0.00179748 -5.94701e-07 9.05612e-11 -5.08447e-15 -11003.6 5.12109 )",
        "products_lo": "( 3.498 0.000638554 -1.83885e-07 1.20991e-09 -7.68702e-13 -11080.6 3.1819 )",
    },
    "C7H16": {
        "stoich_afr": 15.17,
        "reactants_mw": 30.15,
        "reactants_hi": "( 3.31 0.00211 -7.12e-07 1.14e-10 -6.72e-15 -1640.0 4.55 )",
        "reactants_lo": "( 3.65 -0.00068 4.62e-06 -3.95e-09 1.09e-12 -1625.0 3.15 )",
        "products_mw": 28.55,
        "products_hi": "( 3.12 0.00181 -6.01e-07 9.15e-11 -5.12e-15 -11050.0 5.08 )",
        "products_lo": "( 3.51 0.00065 -1.88e-07 1.22e-09 -7.75e-13 -11120.0 3.14 )",
    },
}


def create_flash_fire_case(
    case_dir: Path,
    fuel: str = "CH4",
    cloud_length_m: float = 8.0,
    cloud_width_m: float = 6.0,
    cloud_height_m: float = 3.0,
    equivalence_ratio: float = 1.0,
    ignition_location: tuple[float, float, float] | None = None,
    ignition_diameter_m: float = 0.25,
    ignition_duration_s: float = 0.02,
    confinement: str = "unconfined",
    mesh_resolution: str = "medium",
    end_time_s: float = 0.5,
    write_interval_s: float = 0.02,
    n_procs: int = 4,
) -> dict[str, Any]:
    """Generate a 3D OpenFOAM XiFoam Flash Fire (premixed vapor cloud) case."""
    fuel_spec = resolve_fuel(fuel)
    phi = max(0.55, min(1.6, float(equivalence_ratio)))
    lx = max(1.0, float(cloud_length_m))
    ly = max(1.0, float(cloud_width_m))
    lz = max(0.5, float(cloud_height_m))

    conf = confinement.strip().lower()
    if conf not in {"unconfined", "semi_confined", "confined"}:
        raise ValueError("confinement must be 'unconfined', 'semi_confined', or 'confined'")

    res_map = {"coarse": (20, 14, 10), "medium": (32, 24, 14), "fine": (48, 36, 20)}
    nx, ny, nz = res_map.get(mesh_resolution.lower(), res_map["medium"])

    x_min, x_max = -lx / 2.0, lx / 2.0
    y_min, y_max = -ly / 2.0, ly / 2.0
    z_min, z_max = 0.0, lz

    if ignition_location is None:
        ign = (0.0, 0.0, round(min(0.5, 0.25 * lz), 3))
    else:
        ign = (float(ignition_location[0]), float(ignition_location[1]), float(ignition_location[2]))

    dx = lx / nx
    dy = ly / ny
    dz = lz / nz
    ign_diam = max(float(ignition_diameter_m), 1.5 * max(dx, dy, dz))

    thermo = _XIFOAM_THERMO[fuel_spec.formula]
    ft_val = round(phi / (phi + thermo["stoich_afr"]), 5)

    case_dir.mkdir(parents=True, exist_ok=True)

    # 1. blockMeshDict
    side_type = "wall" if conf == "confined" else "patch"
    top_type = "wall" if conf in {"confined", "semi_confined"} else "patch"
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
    hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1)
);

edges
(
);

boundary
(
    ground
    {{
        type wall;
        faces
        (
            (0 3 2 1)
        );
    }}
    top
    {{
        type {top_type};
        faces
        (
            (4 5 6 7)
        );
    }}
    sides
    {{
        type {side_type};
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

    # Probes along X to track flame arrival (b dropping from 1->0, T spiking, p wave)
    probes = [
        (round(ign[0], 3), round(ign[1], 3), round(ign[2], 3)),
        (round(min(x_max - dx, ign[0] + 0.15 * lx), 3), round(ign[1], 3), round(ign[2], 3)),
        (round(min(x_max - dx, ign[0] + 0.30 * lx), 3), round(ign[1], 3), round(ign[2], 3)),
        (round(min(x_max - dx, ign[0] + 0.42 * lx), 3), round(ign[1], 3), round(ign[2], 3)),
    ]
    probes_str = "\n".join(f"            ({px:.3f} {py:.3f} {pz:.3f})" for px, py, pz in probes)

    # 2. system/controlDict
    control_dict = (
        foam_header("dictionary", "controlDict", "system")
        + f"""application     XiFoam;

startFrom       latestTime;

startTime       0;

stopAt          endTime;

endTime         {end_time_s:g};

deltaT          0.0005;

writeControl    adjustableRunTime;

writeInterval   {write_interval_s:g};

purgeWrite      0;

writeFormat     ascii;

writePrecision  6;

writeCompression off;

timeFormat      general;

timePrecision   6;

runTimeModifiable true;

adjustTimeStep  yes;

maxCo           0.5;

maxDeltaT       0.005;

functions
{{
    fieldMinMax
    {{
        type            fieldMinMax;
        libs            ("libfieldFunctionObjects.so");
        writeControl    timeStep;
        writeInterval   5;
        log             true;
        fields          (T p b Xi U);
    }}

    burntVolume
    {{
        type            volFieldValue;
        libs            ("libfieldFunctionObjects.so");
        writeControl    timeStep;
        writeInterval   5;
        log             true;
        writeFields     false;
        regionType      all;
        operation       volAverage;
        fields          (b T p);
    }}

    flashProbes
    {{
        type            probes;
        libs            ("libsampling.so");
        writeControl    timeStep;
        writeInterval   5;
        fields          (T p b U);
        probeLocations
        (
{probes_str}
        );
    }}
}}
"""
    )
    write_foam_file(case_dir / "system" / "controlDict", control_dict)

    # 3. system/fvSchemes & fvSolution
    write_foam_file(
        case_dir / "system" / "fvSchemes",
        foam_header("dictionary", "fvSchemes", "system")
        + """ddtSchemes
{
    default         Euler;
}

gradSchemes
{
    default         Gauss linear;
}

divSchemes
{
    default         none;
    div(phi,U)      Gauss limitedLinearV 1;
    div(phid,p)     Gauss limitedLinear 1;
    div(phi,K)      Gauss limitedLinear 1;
    div(phi,k)      Gauss limitedLinear 1;
    div(phi,epsilon) Gauss limitedLinear 1;
    div(phi,R)      Gauss limitedLinear 1;
    div(R)          Gauss linear;
    div(phiXi,Xi)   Gauss limitedLinear 1;
    div(phiXi,Su)   Gauss limitedLinear 1;
    div(phiSt,b)    Gauss limitedLinear01 1;
    div(phi,ft_b_ha_hau) Gauss multivariateSelection
    {
        fu  limitedLinear01 1;
        ft  limitedLinear01 1;
        b   limitedLinear01 1;
        ha  limitedLinear 1;
        hau limitedLinear 1;
    };
    div(U)          Gauss linear;
    div((Su*n))     Gauss linear;
    div((U+((Su*Xi)*n))) Gauss linear;
    div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear;
}

laplacianSchemes
{
    default         Gauss linear corrected;
}

interpolationSchemes
{
    default         linear;
}

snGradSchemes
{
    default         corrected;
}
""",
    )

    write_foam_file(
        case_dir / "system" / "fvSolution",
        foam_header("dictionary", "fvSolution", "system")
        + """solvers
{
    "(p|rho)"
    {
        solver          PCG;
        preconditioner  DIC;
        tolerance       1e-06;
        relTol          0.1;
    }

    "(p|rho)Final"
    {
        $p;
        tolerance       1e-06;
        relTol          0;
    }

    "(U|b|Su|Xi|ha|hau|k|epsilon)"
    {
        solver          PBiCGStab;
        preconditioner  DILU;
        tolerance       1e-05;
        relTol          0.1;
    }

    "(U|b|Su|Xi|ha|hau|k|epsilon)Final"
    {
        solver          PBiCGStab;
        preconditioner  DILU;
        tolerance       1e-05;
        relTol          0;
    }
}

PIMPLE
{
    nOuterCorrectors 2;
    nCorrectors     2;
    nNonOrthogonalCorrectors 0;
}
""",
    )
    write_foam_file(case_dir / "system" / "decomposeParDict", render_decompose_par_dict(n_procs))

    # 4. constant/*
    write_foam_file(
        case_dir / "constant" / "thermophysicalProperties",
        foam_header("dictionary", "thermophysicalProperties", "constant")
        + f"""thermoType
{{
    type            heheuPsiThermo;
    mixture         homogeneousMixture;
    transport       const;
    thermo          janaf;
    equationOfState perfectGas;
    specie          specie;
    energy          absoluteEnthalpy;
}}

stoichiometricAirFuelMassRatio
    stoichiometricAirFuelMassRatio [0 0 0 0 0 0 0] {thermo['stoich_afr']};

reactants
{{
    specie
    {{
        molWeight       {thermo['reactants_mw']};
    }}
    thermodynamics
    {{
        Tlow            200;
        Thigh           6000;
        Tcommon         1000;
        highCpCoeffs    {thermo['reactants_hi']};
        lowCpCoeffs     {thermo['reactants_lo']};
    }}
    transport
    {{
        mu              1.8e-5;
        Pr              0.71;
    }}
}}

products
{{
    specie
    {{
        molWeight       {thermo['products_mw']};
    }}
    thermodynamics
    {{
        Tlow            200;
        Thigh           6000;
        Tcommon         1000;
        highCpCoeffs    {thermo['products_hi']};
        lowCpCoeffs     {thermo['products_lo']};
    }}
    transport
    {{
        mu              3.5e-5;
        Pr              0.71;
    }}
}}
""",
    )

    write_foam_file(
        case_dir / "constant" / "combustionProperties",
        foam_header("dictionary", "combustionProperties", "constant")
        + f"""laminarFlameSpeedCorrelation Gulders;

fuel            {fuel_spec.xifoam_fuel_name};

Su              Su [0 1 -1 0 0 0 0] {fuel_spec.laminar_su_stoich};

SuModel         unstrained;

equivalenceRatio equivalenceRatio [0 0 0 0 0 0 0] {phi:g};

sigmaExt        sigmaExt [0 0 -1 0 0 0 0] 100000;

XiModel         transport;

XiCoef          XiCoef [0 0 0 0 0 0 0] 0.62;

XiShapeCoef     XiShapeCoef [0 0 0 0 0 0 0] 1;

uPrimeCoef      uPrimeCoef [0 0 0 0 0 0 0] 1;

GuldersCoeffs
{{
    Methane
    {{
        W               0.422;
        eta             0.15;
        xi              5.18;
        alpha           2;
        beta            -0.5;
        f               2.3;
    }}

    Propane
    {{
        W               0.446;
        eta             0.12;
        xi              4.95;
        alpha           1.77;
        beta            -0.2;
        f               2.3;
    }}

    IsoOctane
    {{
        W               0.4658;
        eta             -0.326;
        xi              4.48;
        alpha           1.56;
        beta            -0.22;
        f               2.3;
    }}
}}

ignite          yes;

ignitionSites
(
    {{
        location        ({ign[0]:g} {ign[1]:g} {ign[2]:g});
        diameter        {ign_diam:.4f};
        start           0;
        duration        {ignition_duration_s:g};
        strength        2;
    }}
);

ignitionSphereFraction 1;

ignitionThickness ignitionThickness [0 1 0 0 0 0 0] {max(0.02, 0.25 * ign_diam):.4f};

ignitionCircleFraction 0.5;

ignitionKernelArea ignitionKernelArea [0 2 0 0 0 0 0] {max(0.01, ign_diam * ign_diam):.4f};
""",
    )

    write_foam_file(
        case_dir / "constant" / "turbulenceProperties",
        foam_header("dictionary", "turbulenceProperties", "constant")
        + """simulationType  RAS;

RAS
{
    RASModel        kEpsilon;
    turbulence      on;
    printCoeffs     on;
}
""",
    )

    # 5. 0/* boundary conditions
    def _open_or_wall(is_wall: bool, open_block: str, wall_block: str) -> str:
        return wall_block if is_wall else open_block

    sides_wall = conf == "confined"
    top_wall = conf in {"confined", "semi_confined"}

    write_foam_file(
        case_dir / "0" / "U",
        foam_header("volVectorField", "U", "0")
        + f"""dimensions      [0 1 -1 0 0 0 0];
internalField   uniform (0 0 0);
boundaryField
{{
    ground
    {{
        type            noSlip;
    }}
    top
    {{
{_open_or_wall(top_wall, "        type            pressureInletOutletVelocity;\n        value           uniform (0 0 0);", "        type            noSlip;")}
    }}
    sides
    {{
{_open_or_wall(sides_wall, "        type            pressureInletOutletVelocity;\n        value           uniform (0 0 0);", "        type            noSlip;")}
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
    ground
    {{
        type            zeroGradient;
    }}
    top
    {{
{_open_or_wall(top_wall, "        type            totalPressure;\n        p0              uniform 101325;\n        value           uniform 101325;", "        type            zeroGradient;")}
    }}
    sides
    {{
{_open_or_wall(sides_wall, "        type            totalPressure;\n        p0              uniform 101325;\n        value           uniform 101325;", "        type            zeroGradient;")}
    }}
}}
""",
    )

    for fname, dims, init_val in [
        ("T", "[0 0 0 1 0 0 0]", "300"),
        ("Tu", "[0 0 0 1 0 0 0]", "300"),
        ("b", "[0 0 0 0 0 0 0]", "1"),
        ("ft", "[0 0 0 0 0 0 0]", f"{ft_val:g}"),
        ("fu", "[0 0 0 0 0 0 0]", "0"),
        ("Su", "[0 1 -1 0 0 0 0]", f"{fuel_spec.laminar_su_stoich:g}"),
        ("Xi", "[0 0 0 0 0 0 0]", "1"),
        ("k", "[0 2 -2 0 0 0 0]", "0.15"),
        ("epsilon", "[0 2 -3 0 0 0 0]", "0.1"),
    ]:
        wall_bc = (
            "        type            epsilonWallFunction;\n        value           $internalField;"
            if fname == "epsilon"
            else (
                "        type            kqRWallFunction;\n        value           $internalField;"
                if fname == "k"
                else "        type            zeroGradient;"
            )
        )
        open_bc = (
            "        type            inletOutlet;\n        inletValue      $internalField;\n        value           $internalField;"
        )
        write_foam_file(
            case_dir / "0" / fname,
            foam_header("volScalarField", fname, "0")
            + f"""dimensions      {dims};
internalField   uniform {init_val};
boundaryField
{{
    ground
    {{
{wall_bc}
    }}
    top
    {{
{_open_or_wall(top_wall, open_bc, wall_bc)}
    }}
    sides
    {{
{_open_or_wall(sides_wall, open_bc, wall_bc)}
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
    ground
    {{
        type            nutkWallFunction;
        value           uniform 0;
    }}
    top
    {{
{_open_or_wall(top_wall, "        type            calculated;\n        value           uniform 0;", "        type            nutkWallFunction;\n        value           uniform 0;")}
    }}
    sides
    {{
{_open_or_wall(sides_wall, "        type            calculated;\n        value           uniform 0;", "        type            nutkWallFunction;\n        value           uniform 0;")}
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
    ground
    {{
        type            compressible::alphatWallFunction;
        value           uniform 0;
    }}
    top
    {{
{_open_or_wall(top_wall, "        type            calculated;\n        value           uniform 0;", "        type            compressible::alphatWallFunction;\n        value           uniform 0;")}
    }}
    sides
    {{
{_open_or_wall(sides_wall, "        type            calculated;\n        value           uniform 0;", "        type            compressible::alphatWallFunction;\n        value           uniform 0;")}
    }}
}}
""",
    )

    allrun = case_dir / "Allrun"
    write_foam_file(
        allrun,
        """#!/usr/bin/env bash
set -e
blockMesh
checkMesh
XiFoam
""",
    )
    make_executable(allrun)

    allclean = case_dir / "Allclean"
    write_foam_file(allclean, "#!/usr/bin/env bash\nrm -rf constant/polyMesh postProcessing processor* log.* [1-9]* 0.*\n")
    make_executable(allclean)

    (case_dir / f"{case_dir.name}.foam").touch()

    metadata = {
        "scenario": "flash_fire",
        "solver": "XiFoam",
        "fuel": fuel_spec.formula,
        "fuel_name": fuel_spec.name,
        "lfl_vol_pct": fuel_spec.lfl_vol_pct,
        "ufl_vol_pct": fuel_spec.ufl_vol_pct,
        "equivalence_ratio": phi,
        "mixture_fraction_ft": ft_val,
        "laminar_flame_speed_m_s": fuel_spec.laminar_su_stoich,
        "confinement": conf,
        "ignition_location_m": list(ign),
        "ignition_diameter_m": round(ign_diam, 3),
        "ignition_duration_s": ignition_duration_s,
        "domain_m": {"Lx": lx, "Ly": ly, "Lz": lz},
        "mesh_cells": {"nx": nx, "ny": ny, "nz": nz, "total": nx * ny * nz},
        "end_time_s": end_time_s,
        "probes": probes,
        "mesh_commands": ["blockMesh"],
    }
    (case_dir / "fire_case_meta.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata
