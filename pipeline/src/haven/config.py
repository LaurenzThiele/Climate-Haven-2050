"""Typed loaders for the YAML configuration in ``config/``.

The registry-driven design means that indicators, the climate ensemble and the scoring model
are all declared in YAML and validated here with pydantic, so a typo fails loudly at start-up
rather than producing a silently wrong map.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from haven.paths import CONFIG_DIR


class StrictModel(BaseModel):
    """Base for config files: an unknown key is an error, so every field in config/ is used."""

    model_config = ConfigDict(extra="forbid")


class ModelSpec(StrictModel):
    """One CMIP6 model in the ensemble."""

    name: str
    member: str
    grid: str
    ecs: float


class PeriodSpec(StrictModel):
    """A climatological window sampled every ``step`` years."""

    scenario: str | list[str]
    start: int
    end: int
    step: int = 1

    @property
    def years(self) -> list[int]:
        """The sampled calendar years (inclusive window)."""
        return list(range(self.start, self.end + 1, self.step))

    @property
    def scenarios(self) -> list[str]:
        """Scenario names as a list."""
        return [self.scenario] if isinstance(self.scenario, str) else list(self.scenario)


class ScenarioSpec(StrictModel):
    """Human-facing scenario metadata."""

    label: str
    description: str


class ClimateConfig(StrictModel):
    """The climate-model ensemble (``config/climate.yaml``)."""

    base_url: str
    md5_index: str
    version_suffix: str
    models: list[ModelSpec]
    variables: list[str]
    periods: dict[Literal["baseline", "future"], PeriodSpec]
    scenarios: dict[str, ScenarioSpec]

    @property
    def model_names(self) -> list[str]:
        """Names of the ensemble members."""
        return [m.name for m in self.models]

    def jobs(self) -> list[tuple[str, str, int]]:
        """All (model, scenario, year) combinations to process."""
        out: list[tuple[str, str, int]] = []
        for m in self.models:
            for p in self.periods.values():
                for s in p.scenarios:
                    out.extend((m.name, s, y) for y in p.years)
        return out


Direction = Literal["higher_is_better", "lower_is_better"]
Theme = Literal[
    "heat", "comfort", "cold", "water", "extremes", "coast", "fire", "food", "hazard", "pressure"
]


class IndicatorSpec(StrictModel):
    """One indicator in ``config/indicators.yaml``."""

    id: str
    name: str
    theme: Theme
    units: str
    direction: Direction
    source: str
    method: Literal["nex_ensemble", "aqueduct", "coastal", "gaez", "isimip_fire", "ssp_population"]
    variable: str
    future: bool = True
    description: str = ""
    optimum: float | None = Field(
        default=None,
        description="Comfort-type indicators score the distance from this optimum.",
    )
    bounds: tuple[float, float] | None = None
    in_score: bool = True

    @field_validator("id")
    @classmethod
    def _id_is_identifier(cls, v: str) -> str:
        if not v.isidentifier():
            raise ValueError(f"indicator id must be a valid identifier: {v!r}")
        return v


class IndicatorRegistry(StrictModel):
    """The full indicator registry."""

    indicators: list[IndicatorSpec]

    def by_id(self, ident: str) -> IndicatorSpec:
        """Look up an indicator by id."""
        for ind in self.indicators:
            if ind.id == ident:
                return ind
        raise KeyError(ident)

    @property
    def scored(self) -> list[IndicatorSpec]:
        """Indicators that enter the scoring model."""
        return [i for i in self.indicators if i.in_score]


def _read_yaml(path: Path) -> dict[str, object]:
    with path.open() as fh:
        data: dict[str, object] = yaml.safe_load(fh)
    return data


@lru_cache(maxsize=4)
def load_climate(path: Path = CONFIG_DIR / "climate.yaml") -> ClimateConfig:
    """Load and validate the ensemble configuration."""
    return ClimateConfig.model_validate(_read_yaml(path))


@lru_cache(maxsize=4)
def load_indicators(path: Path = CONFIG_DIR / "indicators.yaml") -> IndicatorRegistry:
    """Load and validate the indicator registry."""
    return IndicatorRegistry.model_validate(_read_yaml(path))
