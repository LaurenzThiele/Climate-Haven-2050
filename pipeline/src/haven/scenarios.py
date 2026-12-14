"""Scenario bridging for sources that do not publish SSP2-4.5.

Aqueduct 4.0 and the ISIMIP3b impact simulations cover SSP1-2.6, SSP3-7.0 and SSP5-8.5 but not
SSP2-4.5. We bridge the gap by interpolating between SSP1-2.6 and SSP3-7.0 according to the global
warming each scenario reaches in 2041–2060: the IPCC AR6 WGI best estimates (SPM Table SPM.1)
are 1.7 °C (SSP1-2.6), 2.0 °C (SSP2-4.5), 2.1 °C (SSP3-7.0) and 2.4 °C (SSP5-8.5) above
1850–1900. This is the "pattern scaling by warming level" assumption: impacts in 2050 are taken to
scale with global warming. It ignores the different socio-economic assumptions (water demand,
land use) of SSP2 versus SSP1/SSP3, which is documented as a limitation.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike, NDArray

# IPCC AR6 WGI SPM Table SPM.1, 2041–2060 best estimates (°C above 1850–1900).
GWL_2041_2060: dict[str, float] = {"ssp126": 1.7, "ssp245": 2.0, "ssp370": 2.1, "ssp585": 2.4}


def gwl_weight(target: str, low: str, high: str) -> float:
    """Fraction of the way from ``low`` to ``high`` that ``target`` lies in warming terms."""
    lo, hi, t = GWL_2041_2060[low], GWL_2041_2060[high], GWL_2041_2060[target]
    return (t - lo) / (hi - lo)


def interpolate_by_warming(
    v_low: ArrayLike,
    v_high: ArrayLike,
    target: str = "ssp245",
    low: str = "ssp126",
    high: str = "ssp370",
) -> NDArray[np.float64]:
    """Linear interpolation of a 2050 quantity between two scenarios by global warming level."""
    f = gwl_weight(target, low, high)
    a = np.asarray(v_low, dtype=np.float64)
    b = np.asarray(v_high, dtype=np.float64)
    return a + f * (b - a)
