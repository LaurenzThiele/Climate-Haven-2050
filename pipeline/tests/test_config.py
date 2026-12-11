"""The YAML configuration loads, validates and expands into the expected job list."""

from __future__ import annotations

from haven.config import load_climate


def test_climate_config_jobs() -> None:
    cfg = load_climate()
    assert len(cfg.models) >= 5
    assert all(m.ecs <= 5.0 for m in cfg.models), "hot models (ECS > 5) must be screened out"
    base = cfg.periods["baseline"]
    fut = cfg.periods["future"]
    assert base.years[0] == 1995 and base.years[-1] <= 2014
    assert fut.years[0] == 2041 and fut.years[-1] <= 2060
    expected = len(cfg.models) * (len(base.years) + len(fut.years) * len(fut.scenarios))
    assert len(cfg.jobs()) == expected
