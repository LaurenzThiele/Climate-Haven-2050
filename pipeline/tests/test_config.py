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


def test_indicator_registry_is_valid() -> None:
    from haven.config import load_indicators
    from haven.sources.registry import load_sources

    reg = load_indicators()
    ids = [i.id for i in reg.indicators]
    assert len(ids) == len(set(ids)), "indicator ids must be unique"
    sources = load_sources()
    for ind in reg.indicators:
        assert ind.source in sources, f"{ind.id}: unknown source {ind.source}"
        if ind.bounds is not None:
            assert ind.bounds[0] < ind.bounds[1]
    assert {i.theme for i in reg.scored} >= {"heat", "water", "coast", "food"}
