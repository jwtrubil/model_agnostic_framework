"""Dataset presets: variable names, units and class tables.

These were previously repeated in `model-agnostic.json` and the MESHFlow
notebook; keeping them here means the data stage and the model stage cannot
drift apart.
"""

from __future__ import annotations

from .requirements import ForcingPreset, GisRequest

# --- meteorological forcing --------------------------------------------------
CASR_V32 = ForcingPreset(
    dataset="CaSRv3.2",
    data_key="casr",
    variables={
        "air_pressure": "CaSR_v3.2_P_P0_SFC",
        "specific_humidity": "CaSR_v3.2_P_HU_09975",
        "air_temperature": "CaSR_v3.2_P_TT_09975",
        "wind_speed": "CaSR_v3.2_P_UVC_09975",
        "precipitation": "CaSR_v3.2_A_PR0_SFC",
        "shortwave_radiation": "CaSR_v3.2_P_FB_SFC",
        "longwave_radiation": "CaSR_v3.2_P_FI_SFC",
    },
    units={
        "air_pressure": "millibar",
        "specific_humidity": "kilogram / kilogram",
        "air_temperature": "celsius",
        "wind_speed": "knot",
        "precipitation": "meter / hour",
        "shortwave_radiation": "watt / meter ** 2",
        "longwave_radiation": "watt / meter ** 2",
    },
)

# --- geospatial layers ---------------------------------------------------------
LANDCOVER_FRACTIONS = GisRequest(
    key="landcover",
    dataset="landsat",
    data_key="landsat",
    variable="land-cover",
    stats=("frac", "coords"),
    use_year=True,
)

SOIL_MAJORITY = GisRequest(
    key="soil",
    dataset="soil_class",
    data_key="soil",
    variable="soil_classes",
    stats=("majority",),
)

# --- NALCMS (Landsat) land cover classes ----------------------------------------
NALCMS_CLASSES = {
    0: "Unknown",
    1: "Temperate or sub-polar needleleaf forest",
    2: "Sub-polar taiga needleleaf forest",
    3: "Tropical or sub-tropical broadleaf evergreen forest",
    4: "Tropical or sub-tropical broadleaf deciduous forest",
    5: "Temperate or sub-polar broadleaf deciduous forest",
    6: "Mixed forest",
    7: "Tropical or sub-tropical shrubland",
    8: "Temperate or sub-polar shrubland",
    9: "Tropical or sub-tropical grassland",
    10: "Temperate or sub-polar grassland",
    11: "Sub-polar or polar shrubland-lichen-moss",
    12: "Sub-polar or polar grassland-lichen-moss",
    13: "Sub-polar or polar barren-lichen-moss",
    14: "Wetland",
    15: "Cropland",
    16: "Barren lands",
    17: "Urban",
    18: "Water",
    19: "Snow and Ice",
}

# NALCMS class -> MESH/CLASS vegetation type (from the original tutorial
# notebook). Override individual classes with `mesh.gru_classes` in the config.
NALCMS_TO_CLASS = {
    0: "barrenland",  # Unknown
    1: "needleleaf",
    2: "needleleaf",
    3: "broadleaf",
    4: "broadleaf",
    5: "broadleaf",
    6: "broadleaf",  # Mixed forest, mapped to the generic non-conifer type
    7: "grass",  # shrublands are mapped to grass
    8: "grass",
    9: "grass",
    10: "grass",
    11: "grass",
    12: "grass",
    13: "barrenland",
    14: "grass",  # Wetland, assumed vegetated/herbaceous
    15: "crops",
    16: "barrenland",
    17: "urban",
    18: "water",
    19: "barrenland",  # Snow and Ice (glacier/perennial snow)
}
