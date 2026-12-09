from typing import Dict, Any, List, Optional, TYPE_CHECKING
import pandas as pd
import numpy as np
from src.core.plot_data_optimizer import (
    LINE_DECIMATION_THRESHOLD,
    MAX_INTERACTIVE_3D_POINTS,
    MAX_INTERACTIVE_LINE_POINTS,
    SCATTER_3D_DECIMATION_THRESHOLD,
    allocate_group_budgets,
    decimate_line_indices,
    decimate_scatter_3d_indices,
    should_enable_mpl_picker,
    should_rasterize,
)
from src.core.plot_strategies.base_strategy import BasePlotStrategy
from src.ui.status_bar import LogLevel

if TYPE_CHECKING:
    from src.core.plot_engine import PlotEngine
    from src.ui.plot_tab import PlotTab


def _validate_3d_columns(df: pd.DataFrame, x_col: str, y_col: str, z_col: str) -> Optional[str]:
    """Ensures that the selected columns are strictly numeric to prevent mplot3d projection crashes."""
    for col, axis in [(x_col, 'X'), (y_col, 'Y'), (z_col, 'Z')]:
        if not pd.api.types.is_numeric_dtype(df[col]):
            return f"3D Plotting Error: The {axis} Column '{col}' is not numeric. 3D plots strictly require numerical data."
    return None


class Scatter3DStrategy(BasePlotStrategy):
    """Strategy for executing 3D Scatter plots with voxel decimation for large datasets."""

    @staticmethod
    def _scatter3d_subset(
            engine: "PlotEngine",
            x_vals: np.ndarray,
            y_vals: np.ndarray,
            z_vals: np.ndarray,
            max_points: int,
            base_kwargs: Dict[str, Any],
    ) -> tuple[int, int]:
        """Plot a 3D scatter subset with optional voxel thinning and rasterization."""
        total_count: int = min(len(x_vals), len(y_vals), len(z_vals))
        if total_count == 0:
            return 0, 0

        if total_count > max_points or total_count > SCATTER_3D_DECIMATION_THRESHOLD:
            keep_idx: np.ndarray = decimate_scatter_3d_indices(x_vals, y_vals, z_vals, max_points=max_points)
            x_plot, y_plot, z_plot = x_vals[keep_idx], y_vals[keep_idx], z_vals[keep_idx]
        else:
            x_plot, y_plot, z_plot = x_vals[:total_count], y_vals[:total_count], z_vals[:total_count]

        rendered_count: int = len(x_plot)
        call_kwargs: Dict[str, Any] = base_kwargs.copy()
        if should_rasterize(rendered_count):
            call_kwargs["rasterized"] = True
        if should_enable_mpl_picker(rendered_count):
            call_kwargs["picker"] = 5

        engine.current_ax.scatter3D(x_plot, y_plot, z_plot, **call_kwargs)
        return rendered_count, total_count

    def execute(self, engine: 'PlotEngine', plot_tab: 'PlotTab', x_col: str, y_cols: List[str], axes_flipped: bool,
                font_family: str, plot_kwargs: Dict[str, Any], general_kwargs: Dict[str, Any]) -> Optional[str]:
        z_col = general_kwargs.pop("z_column", None)
        if not z_col or z_col == "None":
            return "3D Scatter plot requires a valid Z Column mapped from General Settings."
        if not y_cols:
            return "3D Scatter plot requires at least one Y Column."

        y_col = y_cols[0]
        df = engine.get_cached_data() if engine.get_cached_data() is not None else plot_tab.data_handler.df

        err = _validate_3d_columns(df, x_col, y_col, z_col)
        if err:
            return err

        engine._clear_axes()

        title = general_kwargs.pop("title", None)
        xlabel = general_kwargs.pop("xlabel", None)
        ylabel = general_kwargs.pop("ylabel", None)
        zlabel = general_kwargs.pop("zlabel", None)
        legend = general_kwargs.pop("legend", True)
        hue = general_kwargs.pop("hue", None)
        cmap_name = general_kwargs.pop("cmap", general_kwargs.pop("palette", None))

        kwargs = plot_kwargs.copy()
        kwargs.pop("secondary_y", None)
        kwargs.pop("secondary_plot_type", None)

        elevation = kwargs.pop("elevation", general_kwargs.pop("elevation", None))
        azimuth = kwargs.pop("azimuth", general_kwargs.pop("azimuth", None))

        if elevation is not None or azimuth is not None:
            engine.current_ax.view_init(elev=elevation, azim=azimuth)

        mask = df[x_col].notna() & df[y_col].notna() & df[z_col].notna()
        rendered_total: int = 0
        raw_total: int = 0

        if hue and hue in df.columns:
            valid_df = df.loc[mask]
            groups = valid_df[hue].dropna().unique()
            colors = engine._get_colors_from_cmap(cmap_name, len(groups))
            group_frames: list[pd.DataFrame] = [valid_df.loc[valid_df[hue] == grp] for grp in groups]
            budgets: list[int] = allocate_group_budgets(
                [len(frame) for frame in group_frames], MAX_INTERACTIVE_3D_POINTS
            )

            for i, (group, grp_df, budget) in enumerate(zip(groups, group_frames, budgets)):
                grp_kwargs = kwargs.copy()
                grp_kwargs["label"] = str(group)
                if colors:
                    grp_kwargs["color"] = colors[i]
                rn, tn = self._scatter3d_subset(
                    engine,
                    grp_df[x_col].to_numpy(),
                    grp_df[y_col].to_numpy(),
                    grp_df[z_col].to_numpy(),
                    budget,
                    grp_kwargs
                )
                rendered_total += rn
                raw_total += tn
        else:
            if cmap_name:
                kwargs["cmap"] = cmap_name
            valid_df = df.loc[mask]
            rendered_total, raw_total = self._scatter3d_subset(
                engine,
                valid_df[x_col].to_numpy(),
                valid_df[y_col].to_numpy(),
                valid_df[z_col].to_numpy(),
                MAX_INTERACTIVE_3D_POINTS,
                kwargs,
            )

        if rendered_total < raw_total:
            plot_tab.status_bar.log(
                f"Display optimized: rendering {rendered_total:,} representative 3D points from {raw_total:,} rows",
                LogLevel.INFO,
            )

        engine._set_labels(title, xlabel, ylabel, legend, zlabel=zlabel, **general_kwargs)
        return None


class Line3DStrategy(BasePlotStrategy):
    """Strategy for executing 3D Line plots with decimation for large datasets."""

    @staticmethod
    def _plot3d_series(
            engine: "PlotEngine",
            x_vals: np.ndarray,
            y_vals: np.ndarray,
            z_vals: np.ndarray,
            base_kwargs: Dict[str, Any],
    ) -> None:
        """Plot a 3D line series with optional envelope decimation and rasterization."""
        total_count: int = min(len(x_vals), len(y_vals), len(z_vals))
        if total_count == 0:
            return

        if total_count > LINE_DECIMATION_THRESHOLD:
            keep_idx: np.ndarray = decimate_line_indices(z_vals[:total_count], max_points=MAX_INTERACTIVE_LINE_POINTS)
            x_plot, y_plot, z_plot = x_vals[keep_idx], y_vals[keep_idx], z_vals[keep_idx]
        else:
            x_plot, y_plot, z_plot = x_vals[:total_count], y_vals[:total_count], z_vals[:total_count]

        call_kwargs: Dict[str, Any] = base_kwargs.copy()
        if should_rasterize(len(x_plot)):
            call_kwargs["rasterized"] = True
        if should_enable_mpl_picker(len(x_plot)):
            call_kwargs["picker"] = 5

        engine.current_ax.plot3D(x_plot, y_plot, z_plot, **call_kwargs)

    def execute(self, engine: 'PlotEngine', plot_tab: 'PlotTab', x_col: str, y_cols: List[str], axes_flipped: bool,
                font_family: str, plot_kwargs: Dict[str, Any], general_kwargs: Dict[str, Any]) -> Optional[str]:
        z_col = general_kwargs.pop("z_column", None)
        if not z_col or z_col == "None":
            return "3D Line plot requires a valid Z Column mapped from General Settings."
        if not y_cols:
            return "3D Line plot requires at least one Y Column."

        y_col = y_cols[0]
        df = engine.get_cached_data() if engine.get_cached_data() is not None else plot_tab.data_handler.df

        err = _validate_3d_columns(df, x_col, y_col, z_col)
        if err:
            return err

        engine._clear_axes()

        title = general_kwargs.pop('title', None)
        xlabel = general_kwargs.pop('xlabel', None)
        ylabel = general_kwargs.pop('ylabel', None)
        zlabel = general_kwargs.pop('zlabel', None)
        legend = general_kwargs.pop('legend', True)
        hue = general_kwargs.pop('hue', None)
        cmap_name = general_kwargs.pop("cmap", general_kwargs.pop("palette", None))

        kwargs = plot_kwargs.copy()
        kwargs.pop("secondary_y", None)
        kwargs.pop("secondary_plot_type", None)

        elevation = kwargs.pop("elevation", general_kwargs.pop("elevation", None))
        azimuth = kwargs.pop("azimuth", general_kwargs.pop("azimuth", None))

        if elevation is not None or azimuth is not None:
            engine.current_ax.view_init(elev=elevation, azim=azimuth)

        mask = df[x_col].notna() & df[y_col].notna() & df[z_col].notna()

        if hue and hue in df.columns:
            groups = df[hue].dropna().unique()
            colors = engine._get_colors_from_cmap(cmap_name, len(groups))

            for i, group in enumerate(groups):
                group_mask = mask & (df[hue] == group)
                grp_kwargs = kwargs.copy()
                grp_kwargs["label"] = str(group)
                if colors:
                    grp_kwargs["color"] = colors[i]
                self._plot3d_series(
                    engine,
                    df.loc[group_mask, x_col].to_numpy(),
                    df.loc[group_mask, y_col].to_numpy(),
                    df.loc[group_mask, z_col].to_numpy(),
                    grp_kwargs
                )
        else:
            colors = engine._get_colors_from_cmap(cmap_name, 1)
            c = colors[0] if colors else None
            if c:
                kwargs["color"] = c
            kwargs["label"] = f"{y_col} vs {z_col}"
            self._plot3d_series(
                engine,
                df.loc[mask, x_col].to_numpy(),
                df.loc[mask, y_col].to_numpy(),
                df.loc[mask, z_col].to_numpy(),
                kwargs
            )

        engine._set_labels(title, xlabel, ylabel, legend, zlabel=zlabel, **general_kwargs)
        return None


class Surface3DStrategy(BasePlotStrategy):
    """Strategy for executing 3D Surface plots."""

    def _prepare_gridded_data(self, df: pd.DataFrame, x: str, y: str, z: str):
        if df[[x, y]].duplicated().any():
            df_agg = df.groupby([x, y])[z].mean().reset_index()
        else:
            df_agg = df

        pivot_df = df_agg.pivot(index=y, columns=x, values=z)
        pivot_df = pivot_df.sort_index(axis=0).sort_index(axis=1)

        X = pivot_df.columns.values
        Y = pivot_df.index.values
        Z = pivot_df.values
        return X, Y, Z

    def execute(self, engine: 'PlotEngine', plot_tab: 'PlotTab', x_col: str, y_cols: List[str], axes_flipped: bool,
                font_family: str, plot_kwargs: Dict[str, Any], general_kwargs: Dict[str, Any]) -> Optional[str]:
        z_col = general_kwargs.pop("z_column", None)
        if not z_col or z_col == "None":
            return "3D Surface plot requires a valid Z Column mapped from General Settings."
        if not y_cols:
            return "3D Surface plot requires at least one Y Column."

        y_col = y_cols[0]
        df = engine.get_cached_data() if engine.get_cached_data() is not None else plot_tab.data_handler.df

        err = _validate_3d_columns(df, x_col, y_col, z_col)
        if err:
            return err

        engine._clear_axes()

        title = general_kwargs.pop('title', None)
        xlabel = general_kwargs.pop('xlabel', None)
        ylabel = general_kwargs.pop('ylabel', None)
        zlabel = general_kwargs.pop('zlabel', None)
        _ = general_kwargs.pop("legend", None)
        cmap_name = general_kwargs.pop("cmap", general_kwargs.pop("palette", "viridis"))

        kwargs = plot_kwargs.copy()
        kwargs.pop("secondary_y", None)
        kwargs.pop("secondary_plot_type", None)

        elevation = kwargs.pop("elevation", general_kwargs.pop("elevation", None))
        azimuth = kwargs.pop("azimuth", general_kwargs.pop("azimuth", None))

        if elevation is not None or azimuth is not None:
            engine.current_ax.view_init(elev=elevation, azim=azimuth)

        try:
            X, Y, Z = self._prepare_gridded_data(df, x_col, y_col, z_col)
            X_grid, Y_grid = np.meshgrid(X, Y)

            surf = engine.current_ax.plot_surface(X_grid, Y_grid, Z, cmap=cmap_name, **kwargs)
            engine.current_figure.colorbar(surf, ax=engine.current_ax, label=zlabel if zlabel else z_col)

            engine._set_labels(title, xlabel, ylabel, False, zlabel=zlabel, **general_kwargs)
            return None
        except Exception as err:
            return f"Surface plot failed to prepare gridded data: {str(err)}"