"""What a model needs from the model-agnostic data stage.

Each model module returns a :class:`Requirements`; the data stage builds its
gistool/datatool/easymore requests from it instead of hard-coding them.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class GisRequest:
    """One gistool extraction (one dataset, zonal statistics per subbasin)."""

    key: str  # short name, also the output sub-folder, e.g. "landcover"
    dataset: str  # gistool --dataset
    data_key: str  # key in the config's `data:` section holding the dataset dir
    variable: str  # gistool --variable
    stats: tuple[str, ...]  # gistool --stat
    use_year: bool = False  # pass data.landcover_year as --start-date/--end-date
    include_na: bool = True
    print_geotiff: bool = True


@dataclass(frozen=True)
class ForcingPreset:
    """A meteorological dataset as datatool and the models see it."""

    dataset: str  # datatool --dataset
    data_key: str  # key in the config's `data:` section holding the dataset dir
    variables: dict[str, str]  # standard name -> dataset variable name
    units: dict[str, str]  # standard name -> units in the dataset
    lat: str = "lat"
    lon: str = "lon"

    @property
    def variable_names(self) -> list[str]:
        return list(self.variables.values())


@dataclass(frozen=True)
class Requirements:
    gis: tuple[GisRequest, ...]
    forcing: ForcingPreset
    remap_target: str = "subbasins"  # geofabric layer easymore averages onto
    extra: dict = field(default_factory=dict)
