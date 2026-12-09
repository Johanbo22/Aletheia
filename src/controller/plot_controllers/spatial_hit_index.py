import logging
import math
from dataclasses import dataclass
from typing import Final

import numpy as np
from matplotlib.axes import Axes
from matplotlib.collections import PathCollection
from matplotlib.lines import Line2D
from scipy.spatial import cKDTree

logger: logging.Logger = logging.getLogger(__name__)

DEFAULT_TOLERANCE_PX: Final[float] = 8.0
MAX_CACHED_ARTISTS: Final[int] = 64
K_NEIGHBORS: Final[int] = 4
SPATIAL_INDEX_MIN_POINTS: Final[int] = 500

@dataclass(frozen=True)
class HitResult:
    """Represents a matched data point from a spatial hit query"""
    index: int
    x_data: float
    y_data: float
    distance_px: float

@dataclass(frozen=True)
class _CachedTreeEntry:
    """Stores a normalised cKDTree and source coordinates for a single artist"""
    point_count: int
    tree: cKDTree
    orig_indices: np.ndarray
    coords: np.ndarray
    x_min: float
    x_span: float
    y_min: float
    y_span: float

class SpatialHitIndex:
    """
    Caches per-artist spatial trees to provider O(logN) hover and click hit
    """

    def __init__(self) -> None:
        self._cache: dict[int, _CachedTreeEntry] = {}

    def clear(self) -> None:
        """Clear all spatial indices that are in cache"""
        self._cache.clear()

    def query_collection(
            self,
            collection: PathCollection,
            ax: Axes,
            event_x_px: float,
            event_y_px: float,
            tolerance_px: float = DEFAULT_TOLERANCE_PX
    ) -> HitResult | None:
        """
        Find the closest point in a PathCollection within display pixel tolerance

        :param collection: Target Matplotlib PathCollection artist
        :param ax: Axes containing the artist
        :param event_x_px: Cursor X coordinate in display pixels
        :param event_y_px: Cursor Y coordinate in display pixels
        :param tolerance_px: Maximum hit radius in display pixels
        :return: HitResult if a point lies within tolerance else None
        """
        offsets = collection.get_offsets()
        if offsets is None or len(offsets) == 0:
            return None

        coords: np.ndarray = np.asarray(offsets, dtype=np.float64)
        if coords.ndim != 2 or coords.shape[1] < 2:
            return None

        return self._query_artist(id(collection), coords[:, :2], ax, event_x_px, event_y_px, tolerance_px)

    def query_line(
            self,
            line: Line2D,
            ax: Axes,
            event_x_px: float,
            event_y_px: float,
            tolerance_px: float = DEFAULT_TOLERANCE_PX
    ) -> HitResult | None:
        """
        Find the closest vertex in a Line2D artist within display pixel tolerance.
        :param line: Target Matplotlib Line2D artist.
        :param ax: Axes containing the line.
        :param event_x_px: Cursor X coordinate in display pixels.
        :param event_y_px: Cursor Y coordinate in display pixels.
        :param tolerance_px: Maximum hit radius in display pixels.
        :return: HitResult if a vertex lies within tolerance, otherwise None.
        """
        xy_data = line.get_xydata()
        if xy_data is None or len(xy_data) == 0:
            return None

        try:
            coords: np.ndarray = np.asarray(xy_data, dtype=np.float64)
        except (TypeError, ValueError):
            return None

        if coords.ndim != 2 or coords.shape[1] < 2:
            return None

        return self._query_artist(id(line), coords[:, :2], ax, event_x_px, event_y_px, tolerance_px)

    def _query_artist(
            self,
            artist_id: int,
            coords: np.ndarray,
            ax: Axes,
            event_x_px: float,
            event_y_px: float,
            tolerance_px: float
    ) -> HitResult | None:
        """Query the cached spatial tree for an artist and validate pixel distance"""
        entry: _CachedTreeEntry | None = self._get_or_build_entry(artist_id, coords)
        if entry is None:
            return None

        try:
            inv_transform = ax.transData.inverted()
            cursor_x, cursor_y = inv_transform.transform((event_x_px, event_y_px))
        except (ValueError, TypeError) as err:
            logger.debug("Inverse transform failed duing spatial query: %s", err)
            return None

        if not (math.isfinite(cursor_x) and math.isfinite(cursor_y)):
            return None

        norm_x: float = (cursor_x - entry.x_min) / entry.x_span
        norm_y: float = (cursor_y - entry.y_min) / entry.y_span
        k_query: int = min(K_NEIGHBORS, entry.coords.shape[0])

        _, neighbor_indices = entry.tree.query([norm_x, norm_y], k=k_query)
        candidates: np.ndarray = np.atleast_1d(np.asarray(neighbor_indices, dtype=np.intp))

        best_hit: HitResult | None = None
        for tree_idx in candidates:
            if tree_idx < 0 or tree_idx >= entry.coords.shape[0]:
                continue
            pt_x: float = float(entry.coords[tree_idx, 0])
            pt_y: float = float(entry.coords[tree_idx, 1])
            disp_x, disp_y = ax.transData.transform((pt_x, pt_y))
            dist_px: float = math.hypot(float(disp_x) - event_x_px, float(disp_y) - event_y_px)
            if dist_px <= tolerance_px and (best_hit is None or dist_px < best_hit.distance_px):
                best_hit = HitResult(
                    index=int(entry.orig_indices[tree_idx]),
                    x_data=pt_x,
                    y_data=pt_y,
                    distance_px=dist_px
                )
        return best_hit

    def _get_or_build_entry(self, artist_id: int, coords: np.ndarray) -> _CachedTreeEntry | None:
        """Retrieve a cached tree entry or construct one if absent or stale"""
        point_count: int = int(coords.shape[0])
        cached: _CachedTreeEntry | None = self._cache.get(artist_id)
        if cached is not None and cached.point_count == point_count:
            return cached

        finite_mask: np.ndarray = np.isfinite(coords[:, 0]) & np.isfinite(coords[:, 1])
        orig_indices: np.ndarray = np.flatnonzero(finite_mask)
        if orig_indices.size == 0:
            return None

        valid_coords: np.ndarray = coords[orig_indices]
        x_min: float = float(np.min(valid_coords[:, 0]))
        x_max: float = float(np.max(valid_coords[:, 0]))
        y_min: float = float(np.min(valid_coords[:, 1]))
        y_max: float = float(np.max(valid_coords[:, 1]))

        x_span: float = (x_max - x_min) if x_max > x_min else 1.0
        y_span: float = (y_max - y_min) if y_max > y_min else 1.0

        normalized: np.ndarray = np.empty_like(valid_coords)
        normalized[:, 0] = (valid_coords[:, 0] - x_min) / x_span
        normalized[:, 1] = (valid_coords[:, 1] - y_min) / y_span

        if len(self._cache) >= MAX_CACHED_ARTISTS:
            self._cache.clear()

        entry = _CachedTreeEntry(
            point_count=point_count,
            tree=cKDTree(normalized),
            orig_indices=orig_indices,
            coords=valid_coords,
            x_min=x_min,
            x_span=x_span,
            y_min=y_min,
            y_span=y_span
        )
        self._cache[artist_id] = entry
        return entry
