"""Housing helpers: name normalisation, growth, and placement of source units on Niva units."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from haven.housing import Units, annual_growth, norm, place_on_niva


def test_norm_strips_generic_words_and_accents() -> None:
    assert norm("Québec") == norm("Quebec")
    assert norm("Maricopa County") == norm("Maricopa")
    assert norm("City of Edinburgh") == norm("Edinburgh")
    assert norm("St. Louis") == norm("Saint Louis")


def test_annual_growth_is_log_annualised() -> None:
    g = annual_growth(np.array([100.0]), np.array([200.0]), 10)
    assert np.isclose(g[0], 100 * np.log(2) / 10)
    assert np.isnan(annual_growth(np.array([np.nan]), np.array([1.0]), 1)[0])


def test_place_on_niva_matches_pairs_then_unique_names() -> None:
    niva = pd.DataFrame(
        {
            "iso3": ["USA", "USA", "USA", "CAN"],
            "NAME_1": ["Alabama", "Georgia", "Ohio", "Ontario"],
            "NAME_2": ["Washington", "Washington", "Franklin", "Toronto"],
        }
    )
    t = pd.DataFrame(
        {
            "name1": ["Georgia", "Ohio", "Texas", "Texas"],
            "name2": ["Washington County", "Franklin", "Washington", "Toronto"],
            "growth": 1.0,
            "level": np.nan,
            "weight": 1.0,
        }
    )
    u = Units("x", "USA", 2015, 2024, "index", t, "niva")
    idx = place_on_niva(u, niva).tolist()
    # Pair match, pair match, ambiguous name alone → no match, other country → no match.
    assert idx == [1, 2, -1, -1]


def test_place_on_niva_uses_admin1_where_admin2_is_missing_and_alt_names() -> None:
    niva = pd.DataFrame(
        {
            "iso3": ["IRL", "IRL", "NOR"],
            "NAME_1": ["Laoighis", "Dublin", "Finnmark"],
            "NAME_2": [np.nan, np.nan, "Tana"],
        }
    )
    ie = Units("x", "IRL", 2015, 2024, "", pd.DataFrame({"name2": ["Dublin", "Laoighis"]}), "niva")
    assert place_on_niva(ie, niva).tolist() == [1, 0]
    no = pd.DataFrame({"name1": ["Finnmark"], "name2": ["Deatnu"], "alt2": ["Tana"]})
    assert place_on_niva(Units("x", "NOR", 2015, 2024, "", no, "niva"), niva).tolist() == [2]


def _niva(rows: list[tuple[str, str, str]]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=["iso3", "NAME_1", "NAME_2"])


def test_polish_powiats_match_seats_by_adjective(monkeypatch: pytest.MonkeyPatch) -> None:
    import haven.housing as hm

    niva = _niva(
        [
            ("POL", "Dolnośląskie", "Bolesławiec"),
            ("POL", "Dolnośląskie", "Wrocław"),
            ("POL", "Dolnośląskie", "Wrocław (City)"),
            ("POL", "Dolnośląskie", "Środa Śląska"),
            ("POL", "Dolnośląskie", "Lubań"),
            ("POL", "Dolnośląskie", "Lubiń"),
            ("POL", "Małopolskie", "Wrocław"),
        ]
    )
    monkeypatch.setattr(hm, "niva_regions_units", lambda: niva)
    bdl = pd.DataFrame(
        {
            "id": ["010202001000", "010202064000", "010202023000", "010202018000",
                   "010202011000", "010202019000"],
            "name": ["Powiat bolesławiecki", "City with powiat status Wrocław",
                     "Powiat wrocławski", "Powiat średzki", "Powiat lubański",
                     "Powiat lubiński"],
        }
    )  # fmt: skip
    assert hm._pl_match(bdl) == [0, 2, 1, 3, 4, 5]


def test_china_chains_month_on_month_indices(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import haven.housing as hm

    rows = [
        {"city": c, "year": y, "month": m, "existing_home_price_index": 101.0}
        for c in ("Wuhan", "Dali")
        for y in range(hm.Y0 - 1, hm.Y1 + 2)
        for m in range(1, 13)
    ]
    rows = [r for r in rows if not (r["city"] == "Dali" and r["year"] == 2018 and r["month"] == 5)]
    f = tmp_path / "cn.csv"
    pd.DataFrame(rows).to_csv(f, index=False)
    monkeypatch.setattr(hm, "raw_file", lambda *a, **k: f)
    u = hm.nbs_china()
    # Dali misses a month and is dropped; Wuhan rises 1 % a month.
    assert u.table["name2"].tolist() == ["Wuhan"]
    assert np.isclose(u.table["growth"].iloc[0], 100 * 12 * np.log(1.01))


def test_norway_merged_municipalities_share_growth(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import json

    import haven.housing as hm

    prices = pd.DataFrame(
        {
            "Region": ["0", "0701", "0702", "3801", "0301"],
            "Boligtype": "01",
            f"KvPris {hm.Y0}": [".", "10000", "20000", ".", "50000"],
            f"KvPris {hm.Y1}": ["1", ".", ".", "30000", "100000"],
            f"Omsetninger {hm.Y0}": [0, 100, 300, 0, 10],
            f"Omsetninger {hm.Y1}": [0, 0, 0, 500, 20],
        }
    )
    files = {
        "prices": tmp_path / "p.csv",
        "codes_2015": tmp_path / "c.json",
        "changes": tmp_path / "ch.json",
    }
    prices.to_csv(files["prices"], index=False)
    codes = [{"code": "0701", "name": "Horten"}, {"code": "0702", "name": "Holmestrand"},
             {"code": "0301", "name": "Oslo"}]  # fmt: skip
    files["codes_2015"].write_text(json.dumps({"codes": codes}))
    ch = [{"oldCode": "0701", "newCode": "0715", "changeOccurred": "2018-01-01"},
          {"oldCode": "0702", "newCode": "0715", "changeOccurred": "2018-01-01"},
          {"oldCode": "0715", "newCode": "3801", "changeOccurred": "2020-01-01"}]  # fmt: skip
    files["changes"].write_text(json.dumps({"codeChanges": ch}))
    monkeypatch.setattr(hm, "raw_file", lambda src, key, *a, **k: files[key])
    t = hm.ssb_norway().table.set_index("name2")
    v15 = (10000 * 100 + 20000 * 300) / 400  # sales-weighted predecessors
    g = 100 * np.log(30000 / v15) / (hm.Y1 - hm.Y0)
    assert np.isclose(t.loc["Horten", "growth"], g)
    assert np.isclose(t.loc["Holmestrand", "growth"], g)
    assert t.loc["Horten", "name1"] == "Vestfold"
    assert np.isclose(t.loc["Oslo", "growth"], 100 * np.log(2) / (hm.Y1 - hm.Y0))
