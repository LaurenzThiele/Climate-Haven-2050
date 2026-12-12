"""Housing helpers: name normalisation, growth, and placement of source units on Niva units."""

from __future__ import annotations

import numpy as np
import pandas as pd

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
