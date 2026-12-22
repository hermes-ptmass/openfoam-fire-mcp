"""OpenFOAM fire case templates for Pool Fire, Jet Fire, and Flash Fire."""

from .flash_fire import create_flash_fire_case
from .jet_fire import create_jet_fire_case
from .pool_fire import create_pool_fire_case

__all__ = [
    "create_pool_fire_case",
    "create_jet_fire_case",
    "create_flash_fire_case",
]
