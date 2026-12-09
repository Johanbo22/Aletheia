from typing import Final

import numpy as np

SCATTER_DECIMATION_THRESHOLD: Final[int] = 25_000
MAX_INTERACTIVE_SCATTER_POINTS: Final[int] = 35_000
SCATTER_GRID_RESOLUTION: Final[int] = 1_000

LINE_DECIMATION_THRESHOLD: Final[int] = 50_000
MAX_INTERACTIVE_LINE_POINTS: Final[int] = 40_000

SCATTER_3D_DECIMATION_THRESHOLD: Final[int] = 15_000
MAX_INTERACTIVE_3D_POINTS: Final[int] = 20_000
SCATTER_3D_GRID_RESOLUTION: Final[int] = 200

RASTERIZATION_POINT_THRESHOLD: Final[int] = 10_000
PICKER_DISABLE_THRESHOLD: Final[int] = 5_000

def should_rasterize(point_count: int) -> bool:
    """
    Determine whether an artist should be rasterized for performance

    :param point_count: NUmber of data points rendered by the artist
    :return: True when the point count is greater than raster threshold
    """
    return point_count >= RASTERIZATION_POINT_THRESHOLD

def should_enable_mpl_picker(point_count: int) -> bool:
    """
    Determine whether Matplotlib's built-in picker should be enabled on an artist.

    Matplotlib's default PathCollection and Line2D pickers evaluate every point
    on the main thread during mouse clicks. Large artists instead rely on the
    spatial hit index in CanvasInteractionManager.

    :param point_count: Number of data points rendered by the artist.
    :return: True when built-in picking is fast enough to keep enabled.
    """
    return point_count < PICKER_DISABLE_THRESHOLD

def allocate_group_budgets(group_sizes: list[int], total_budget: int) -> list[int]:
    """
    Allocate an interactive point budget proportionally across hue groups.

    Ensures smaller groups retain visibility while keeping total rendered points
    within the target budget.

    :param group_sizes: Row counts for each group.
    :param total_budget: Maximum combined points across all groups.
    :return: List of per-group point budgets matching ``group_sizes`` order.
    """
    if not group_sizes or total_budget <= 0:
        return [0 for _ in group_sizes]

    total_rows: int = sum(group_sizes)
    if total_rows <= total_budget:
        return list(group_sizes)

    min_per_group: int = max(1, total_budget // (len(group_sizes) * 4))
    budgets: list[int] = []
    for size in group_sizes:
        if size <= 0:
            budgets.append(0)
            continue
        proportional: int = int(round((size / total_rows) * total_budget))
        budgets.append(min(size, max(min_per_group, proportional)))

    return budgets

def _to_numeric_float64(values: np.ndarray) -> np.ndarray | None:
    """Convert numeric or datetime64 1D data to float64"""
    array: np.ndarray = np.asarray(values)

    if np.issubdtype(array.dtype, np.datetime64) or np.issubdtype(array.dtype, np.timedelta64):
        return array.astype(np.int64).astype(np.float64)

    if np.issubdtype(array.dtype, np.number) or np.issubdtype(array.dtype, np.bool_):
        return array.astype(np.float64, copy=False)

    try:
        return array.astype(np.float64)
    except (TypeError, ValueError):
        return None

def _quantize_axis(values: np.ndarray, grid_resolution: int) -> np.ndarray:
    """Map finite1D float64 values into int grids indicies in [0, grid_resolution - 1]"""
    v_min: float = float(np.min(values))
    v_max: float = float(np.max(values))
    span: float = v_max - v_min

    if span <= 0.0 or not np.isfinite(span):
        return np.zeros(values.shape[0], dtype=np.int64)

    scale: float = float(grid_resolution - 1) / span
    quantized: np.ndarray = np.floor((values - v_min) * scale).astype(np.int64)

    return np.clip(quantized, 0, grid_resolution - 1)

def _cap_indices(indices: np.ndarray, max_points: int) -> np.ndarray:
    """Cap sorted index array to max_points using deterministic uniform sampling"""
    if indices.size <= max_points:
        return indices

    positions: np.ndarray = np.linspace(0, indices.size - 1, max_points, dtype=np.intp)
    return indices[positions]

def decimate_scatter_indices(
        x_values: np.ndarray,
        y_values: np.ndarray,
        max_points: int = MAX_INTERACTIVE_SCATTER_POINTS,
        grid_resolution: int = SCATTER_GRID_RESOLUTION,
) -> np.ndarray:
    """
    Select representative row indices for a 2D scatter plot using spatial grid thinning.

    Quantizes points onto a screen-resolution 2D grid and retains one representative
    point per occupied cell so rare outliers and full visual coverage are preserved
    without rendering redundant overlapping markers.

    :param x_values: 1D array of X coordinates.
    :param y_values: 1D array of Y coordinates.
    :param max_points: Upper bound on returned point count.
    :param grid_resolution: Number of grid cells per axis.
    :return: Sorted 1D array of integer indices into the input arrays.
    """
    n_points: int = min(len(x_values), len(y_values))
    if n_points == 0:
        return np.empty(0, dtype=np.intp)
    if n_points <= max_points and n_points <= SCATTER_DECIMATION_THRESHOLD:
        return np.arange(n_points, dtype=np.intp)

    x_num: np.ndarray | None = _to_numeric_float64(x_values[:n_points])
    y_num: np.ndarray | None = _to_numeric_float64(y_values[:n_points])
    if x_num is None or y_num is None:
        return _cap_indices(np.arange(n_points, dtype=np.intp), max_points)

    finite_mask: np.ndarray = np.isfinite(x_num) & np.isfinite(y_num)
    finite_indices: np.ndarray = np.flatnonzero(finite_mask)
    if finite_indices.size == 0:
        return np.empty(0, dtype=np.intp)

    gx: np.ndarray = _quantize_axis(x_num[finite_indices], grid_resolution)
    gy: np.ndarray = _quantize_axis(y_num[finite_indices], grid_resolution)
    cell_ids: np.ndarray = gx * np.int64(grid_resolution) + gy

    _, unique_positions = np.unique(cell_ids, return_index=True)
    kept_indices: np.ndarray = np.sort(finite_indices[unique_positions])

    return _cap_indices(kept_indices, max_points)

def decimate_line_indices(
        y_values: np.ndarray,
        max_points: int = MAX_INTERACTIVE_LINE_POINTS,
) -> np.ndarray:
    """
    Select representative row indices for a line plot using min-max bucket decimation.

    Preserves the exact minimum and maximum value within each bucket along the series
    so visual peaks, dips, and noise envelopes remain faithful at screen resolution.

    :param y_values: 1D array of Y series values.
    :param max_points: Upper bound on returned point count.
    :return: Sorted 1D array of integer indices into ``y_values``.
    """
    n_points: int = len(y_values)
    if n_points == 0:
        return np.empty(0, dtype=np.intp)
    if n_points <= max_points and n_points <= LINE_DECIMATION_THRESHOLD:
        return np.arange(n_points, dtype=np.intp)

    y_num: np.ndarray | None = _to_numeric_float64(y_values)
    if y_num is None:
        return _cap_indices(np.arange(n_points, dtype=np.intp), max_points)

    bucket_count: int = max(1, (max_points - 2) // 2)
    bucket_size: int = n_points // bucket_count
    if bucket_size <= 2:
        return np.arange(n_points, dtype=np.intp)

    usable_len: int = bucket_count * bucket_size
    blocks: np.ndarray = y_num[:usable_len].reshape(bucket_count, bucket_size)
    valid_blocks: np.ndarray = np.any(np.isfinite(blocks), axis=1)

    selected_parts: list[np.ndarray] = [np.array([0, n_points - 1], dtype=np.intp)]
    if np.any(valid_blocks):
        valid_indices: np.ndarray = np.flatnonzero(valid_blocks)
        clean_blocks: np.ndarray = blocks[valid_indices]
        offsets: np.ndarray = valid_indices * bucket_size

        min_filled: np.ndarray = np.where(np.isfinite(clean_blocks), clean_blocks, np.inf)
        max_filled: np.ndarray = np.where(np.isfinite(clean_blocks), clean_blocks, -np.inf)
        selected_parts.append(offsets + np.argmin(min_filled, axis=1))
        selected_parts.append(offsets + np.argmax(max_filled, axis=1))

    if usable_len < n_points:
        tail: np.ndarray = y_num[usable_len:]
        if np.any(np.isfinite(tail)):
            tail_min: np.ndarray = np.where(np.isfinite(tail), tail, np.inf)
            tail_max: np.ndarray = np.where(np.isfinite(tail), tail, -np.inf)
            selected_parts.append(
                np.array([usable_len + int(np.argmin(tail_min)), usable_len + int(np.argmax(tail_max))], dtype=np.intp)
            )

    return np.unique(np.concatenate(selected_parts))

def decimate_scatter_3d_indices(
        x_values: np.ndarray,
        y_values: np.ndarray,
        z_values: np.ndarray,
        max_points: int = MAX_INTERACTIVE_3D_POINTS,
        grid_resolution: int = SCATTER_3D_GRID_RESOLUTION,
) -> np.ndarray:
    """
    Select representative row indices for a 3D scatter plot using voxel grid thinning.

    :param x_values: 1D array of X coordinates.
    :param y_values: 1D array of Y coordinates.
    :param z_values: 1D array of Z coordinates.
    :param max_points: Upper bound on returned point count.
    :param grid_resolution: Number of voxel cells per axis.
    :return: Sorted 1D array of integer indices into the input arrays.
    """
    n_points: int = min(len(x_values), len(y_values), len(z_values))
    if n_points == 0:
        return np.empty(0, dtype=np.intp)
    if n_points <= max_points and n_points <= SCATTER_3D_DECIMATION_THRESHOLD:
        return np.arange(n_points, dtype=np.intp)

    x_num: np.ndarray | None = _to_numeric_float64(x_values[:n_points])
    y_num: np.ndarray | None = _to_numeric_float64(y_values[:n_points])
    z_num: np.ndarray | None = _to_numeric_float64(z_values[:n_points])
    if x_num is None or y_num is None or z_num is None:
        return _cap_indices(np.arange(n_points, dtype=np.intp), max_points)

    finite_mask: np.ndarray = np.isfinite(x_num) & np.isfinite(y_num) & np.isfinite(z_num)
    finite_indices: np.ndarray = np.flatnonzero(finite_mask)
    if finite_indices.size == 0:
        return np.empty(0, dtype=np.intp)

    gx: np.ndarray = _quantize_axis(x_num[finite_indices], grid_resolution)
    gy: np.ndarray = _quantize_axis(y_num[finite_indices], grid_resolution)
    gz: np.ndarray = _quantize_axis(z_num[finite_indices], grid_resolution)
    res: np.int64 = np.int64(grid_resolution)
    voxel_ids: np.ndarray = (gx * res + gy) * res + gz

    _, unique_positions = np.unique(voxel_ids, return_index=True)
    kept_indices: np.ndarray = np.sort(finite_indices[unique_positions])
    return _cap_indices(kept_indices, max_points)
