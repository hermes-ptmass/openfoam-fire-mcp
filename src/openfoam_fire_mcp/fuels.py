"""Validated hydrocarbon fuel thermophysical and combustion properties.

Contains NASA/JANAF 7-coefficient polynomials, stoichiometric single-step
reactions, LFL/UFL limits, Lower Heating Values (LHV), and Gulder laminar
flame speed parameters for industrial oil & gas fire CFD (OpenFOAM).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FuelSpec:
    name: str
    formula: str
    mol_weight: float  # kg/kmol
    lhv_mj_kg: float  # Lower heating value [MJ/kg]
    stoich_o2_mol: float  # moles O2 per mole fuel
    stoich_co2_mol: float  # moles CO2 per mole fuel
    stoich_h2o_mol: float  # moles H2O per mole fuel
    stoich_afr_mass: float  # stoichiometric air-to-fuel mass ratio
    lfl_vol_pct: float  # Lower flammability limit [% vol]
    ufl_vol_pct: float  # Upper flammability limit [% vol]
    stoich_vol_pct: float  # Stoichiometric concentration [% vol]
    t_common: float
    high_cp_coeffs: tuple[float, ...]
    low_cp_coeffs: tuple[float, ...]
    # Absorption coeffs for greyMeanAbsorptionEmission (hiTcoeffs)
    rad_hi_coeffs: tuple[float, ...]
    rad_inv_temp: bool
    # XiFoam Gulder laminar flame speed parameters
    xifoam_fuel_name: str
    laminar_su_stoich: float  # m/s at 300 K, 1 atm, phi=1
    gulder_W: float
    gulder_eta: float
    gulder_xi: float
    gulder_alpha: float
    gulder_beta: float
    gulder_f: float

    @property
    def reaction_equation(self) -> str:
        n2_mol = round(self.stoich_o2_mol * 3.76, 3)
        o2_str = f"{self.stoich_o2_mol:g}O2"
        co2_str = f"{self.stoich_co2_mol:g}CO2" if self.stoich_co2_mol != 1 else "CO2"
        h2o_str = f"{self.stoich_h2o_mol:g}H2O" if self.stoich_h2o_mol != 1 else "H2O"
        return f"{self.formula} + {o2_str} + {n2_mol:g}N2 = {co2_str} + {h2o_str} + {n2_mol:g}N2"


FUELS: dict[str, FuelSpec] = {
    "CH4": FuelSpec(
        name="Methane (Natural Gas)",
        formula="CH4",
        mol_weight=16.0428,
        lhv_mj_kg=50.0,
        stoich_o2_mol=2.0,
        stoich_co2_mol=1.0,
        stoich_h2o_mol=2.0,
        stoich_afr_mass=17.16,
        lfl_vol_pct=5.0,
        ufl_vol_pct=15.0,
        stoich_vol_pct=9.5,
        t_common=1000.0,
        high_cp_coeffs=(1.63543, 0.0100844, -3.36924e-06, 5.34973e-10, -3.15528e-14, -10005.6, 9.9937),
        low_cp_coeffs=(5.14988, -0.013671, 4.91801e-05, -4.84744e-08, 1.66694e-11, -10246.6, -4.64132),
        rad_hi_coeffs=(6.6334, -0.0035686, 1.6682e-8, 2.5611e-10, -2.6558e-14, 0.0),
        rad_inv_temp=False,
        xifoam_fuel_name="Methane",
        laminar_su_stoich=0.38,
        gulder_W=0.422,
        gulder_eta=0.15,
        gulder_xi=5.18,
        gulder_alpha=2.0,
        gulder_beta=-0.5,
        gulder_f=2.3,
    ),
    "C3H8": FuelSpec(
        name="Propane (LPG)",
        formula="C3H8",
        mol_weight=44.0956,
        lhv_mj_kg=46.35,
        stoich_o2_mol=5.0,
        stoich_co2_mol=3.0,
        stoich_h2o_mol=4.0,
        stoich_afr_mass=15.675,
        lfl_vol_pct=2.1,
        ufl_vol_pct=9.5,
        stoich_vol_pct=4.03,
        t_common=1000.0,
        high_cp_coeffs=(7.52522, 0.0188904, -6.28392e-06, 9.17937e-10, -4.81241e-14, -16464.5, -17.8439),
        low_cp_coeffs=(0.933554, 0.0264246, 6.10597e-06, -2.19775e-08, 9.51493e-12, -13958.5, 19.2017),
        rad_hi_coeffs=(6.6334, -0.0035686, 1.6682e-8, 2.5611e-10, -2.6558e-14, 0.0),
        rad_inv_temp=False,
        xifoam_fuel_name="Propane",
        laminar_su_stoich=0.434,
        gulder_W=0.446,
        gulder_eta=0.12,
        gulder_xi=4.95,
        gulder_alpha=1.77,
        gulder_beta=-0.2,
        gulder_f=2.3,
    ),
    "C7H16": FuelSpec(
        name="n-Heptane (Liquid Hydrocarbon / Crude Pool Proxy)",
        formula="C7H16",
        mol_weight=100.2019,
        lhv_mj_kg=44.56,
        stoich_o2_mol=11.0,
        stoich_co2_mol=7.0,
        stoich_h2o_mol=8.0,
        stoich_afr_mass=15.17,
        lfl_vol_pct=1.05,
        ufl_vol_pct=6.7,
        stoich_vol_pct=1.87,
        t_common=1000.0,
        high_cp_coeffs=(21.7418, 0.033245, -1.1636e-05, 1.855e-09, -1.106e-13, -32704.0, -83.14),
        low_cp_coeffs=(-1.2684, 0.08543, -5.253e-05, 1.629e-08, -2.024e-12, -25658.0, 38.31),
        rad_hi_coeffs=(6.6334, -0.0035686, 1.6682e-8, 2.5611e-10, -2.6558e-14, 0.0),
        rad_inv_temp=False,
        xifoam_fuel_name="IsoOctane",
        laminar_su_stoich=0.40,
        gulder_W=0.4658,
        gulder_eta=-0.326,
        gulder_xi=4.48,
        gulder_alpha=1.56,
        gulder_beta=-0.22,
        gulder_f=2.3,
    ),
}

FUEL_ALIASES: dict[str, str] = {
    "ch4": "CH4",
    "methane": "CH4",
    "natural_gas": "CH4",
    "ng": "CH4",
    "c3h8": "C3H8",
    "propane": "C3H8",
    "lpg": "C3H8",
    "c7h16": "C7H16",
    "heptane": "C7H16",
    "n-heptane": "C7H16",
    "crude": "C7H16",
    "diesel": "C7H16",
    "gasoline": "C7H16",
    "condensate": "C7H16",
}


def resolve_fuel(fuel_name: str) -> FuelSpec:
    """Resolve user-provided fuel name or alias to a FuelSpec."""
    key = fuel_name.strip().lower().replace(" ", "_")
    canonical = FUEL_ALIASES.get(key)
    if canonical is None:
        supported = ", ".join(sorted(FUELS.keys()))
        raise ValueError(f"Unsupported fuel '{fuel_name}'. Supported fuels: {supported} (or aliases: methane, propane, lpg, heptane, crude, diesel)")
    return FUELS[canonical]


# API 521 / SFPE / NFPA thermal radiation consequence thresholds [kW/m^2]
API_521_RADIATION_THRESHOLDS = [
    {"flux_kw_m2": 1.6, "label": "Safe continuous exposure", "description": "No discomfort for long exposure (API 521 solar-equivalent limit)"},
    {"flux_kw_m2": 4.7, "label": "Emergency action limit", "description": "Pain after ~15-20s; emergency actions lasting up to 30s with appropriate clothing (API 521)"},
    {"flux_kw_m2": 6.3, "label": "Personnel escape limit", "description": "Emergency areas where personnel have a few seconds to take cover (API 521)"},
    {"flux_kw_m2": 12.5, "label": "Wood/plastic piloting & severe injury", "description": "Minimum energy to ignite wood with pilot flame; severe burns within seconds; plastic melting"},
    {"flux_kw_m2": 37.5, "label": "Process equipment damage", "description": "Sufficient to cause damage to unprotected process equipment and steel structures"},
]
