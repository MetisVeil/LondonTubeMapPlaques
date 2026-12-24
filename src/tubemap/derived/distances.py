"""Great-circle distances, computed for every pair of points at once."""

import numpy as np
import polars as pl

EARTH_RADIUS_M = 6_371_000.0


def distance_matrix(stations: pl.DataFrame, plaques: pl.DataFrame) -> np.ndarray:
    """Metres from every station to every plaque, as (n_stations, n_plaques).

    Both frames carry `latitude` and `longitude` in degrees.
    """
    a_lat, a_lon = (np.radians(stations[c].to_numpy())[:, None] for c in ("latitude", "longitude"))
    b_lat, b_lon = (np.radians(plaques[c].to_numpy())[None, :] for c in ("latitude", "longitude"))

    a = (np.sin((b_lat - a_lat) / 2.0) ** 2
         + np.cos(a_lat) * np.cos(b_lat) * np.sin((b_lon - a_lon) / 2.0) ** 2)
    return EARTH_RADIUS_M * 2.0 * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a))
