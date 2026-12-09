from typing import Any, Dict, List, TYPE_CHECKING

import numpy as np
import pandas as pd
from src.core.plot_data_optimizer import (
    MAX_INTERACTIVE_SCATTER_POINTS,
    SCATTER_DECIMATION_THRESHOLD,
    allocate_group_budgets,
    decimate_scatter_indices,
    should_enable_mpl_picker,
    should_rasterize,
)

from src.core.plot_engine import PlotEngine
from src.core.plot_strategies.base_strategy import BasePlotStrategy
from src.ui.plot_tab import PlotTab
from src.ui.status_bar import LogLevel

if TYPE_CHECKING:
    from src.core.plot_engine import PlotEngine
    from src.ui.plot_tab import PlotTab

class ScatterPlotStrategy(BasePlotStrategy):

    @staticmethod
    def _compute_marker_sizes(
            size_series: pd.Series,
            s_min_global: float,
            s_max_global: float,
            size_min: float,
            size_max: float,
    ) -> float | np.ndarray:
        """Normalize size column values into Matplotlib scatter marker areas."""
        if s_min_global == s_max_global or pd.isna(s_min_global):
            return size_min
        return size_min + (size_max - size_min) * (size_series.to_numpy() - s_min_global) / (
                s_max_global - s_min_global
        )

    def _scatter_subset(
            self,
            engine: "PlotEngine",
            sub_df: pd.DataFrame,
            cols: tuple[str, str, str | None],
            size_bounds: tuple[float, float, float, float],
            max_points: int,
            scatter_kwargs: Dict[str, Any],
    ) -> tuple[int, int]:
        """Render a scatter subset with optional spatial thinning and rasterization."""
        real_x, real_y, size_col = cols
        s_min_global, s_max_global, size_min, size_max = size_bounds
        total_count: int = len(sub_df)
        if total_count == 0:
            return 0, 0

        x_arr: np.ndarray = sub_df[real_x].to_numpy()
        y_arr: np.ndarray = sub_df[real_y].to_numpy()

        if total_count > max_points or total_count > SCATTER_DECIMATION_THRESHOLD:
            keep_idx: np.ndarray = decimate_scatter_indices(x_arr, y_arr, max_points=max_points)
            x_plot: np.ndarray = x_arr[keep_idx]
            y_plot: np.ndarray = y_arr[keep_idx]
            plot_df: pd.DataFrame = sub_df.iloc[keep_idx]
        else:
            x_plot = x_arr
            y_plot = y_arr
            plot_df = sub_df

        rendered_count: int = len(x_plot)
        call_kwargs: Dict[str, Any] = scatter_kwargs.copy()
        if size_col and size_col in plot_df.columns:
            call_kwargs["s"] = self._compute_marker_sizes(
                plot_df[size_col], s_min_global, s_max_global, size_min, size_max
            )

        if should_rasterize(rendered_count):
            call_kwargs["rasterized"] = True
        if should_enable_mpl_picker(rendered_count):
            call_kwargs["picker"] = 5

        engine.current_ax.scatter(x_plot, y_plot, **call_kwargs)
        return rendered_count, total_count

    def execute(self, engine: PlotEngine, plot_tab: PlotTab, x_col: str, y_cols: List[str], axes_flipped: bool,
                font_family: str, plot_kwargs: Dict[str, Any], general_kwargs: Dict[str, Any]) -> str | None:
        df = plot_tab.data_handler.df
        engine._clear_axes()

        if len(y_cols) > 1:
            plot_tab.status_bar.log(f"Scatter only supports one y column. Using: {y_cols[0]}", LogLevel.WARNING)

        y_col = y_cols[0]

        title = general_kwargs.pop('title', None)
        xlabel = general_kwargs.pop('xlabel', None)
        ylabel = general_kwargs.pop('ylabel', None)
        legend = general_kwargs.pop('legend', True)
        hue = general_kwargs.pop('hue', None)
        cmap_name = general_kwargs.pop("cmap", None)
        secondary_y = general_kwargs.pop("secondary_y", None)
        secondary_plot_type = general_kwargs.pop("secondary_plot_type", "Line")

        size_col = plot_kwargs.pop("size", general_kwargs.pop("size", None))
        size_min = plot_kwargs.pop("size_min", general_kwargs.pop("size_min", 30))
        size_max = plot_kwargs.pop("size_max", general_kwargs.pop("size_max", 500))

        s_min_global, s_max_global = 0.0, 0.0
        if size_col and size_col in df.columns:
            s_min_global, s_max_global = df[size_col].min(), df[size_col].max()

        kwargs = plot_kwargs.copy()

        real_x = y_col if axes_flipped else x_col
        real_y = x_col if axes_flipped else y_col
        size_bounds: tuple[float, float, float, float] = (s_min_global, s_max_global, size_min, size_max)
        cols: tuple[str, str, str | None] = (real_x, real_y, size_col)

        rendered_total: int = 0
        raw_total: int = 0

        if hue:
            valid_df = df.loc[df[real_x].notna() & df[real_y].notna()]
            groups = valid_df[hue].unique()
            colors = engine._get_colors_from_cmap(cmap_name, len(groups))
            group_frames: list[pd.DataFrame] = [valid_df.loc[valid_df[hue] == grp] for grp in groups]
            budgets: list[int] = allocate_group_budgets(
                [len(frame) for frame in group_frames], MAX_INTERACTIVE_SCATTER_POINTS
            )

            for i, (group, grp_df, budget) in enumerate(zip(groups, group_frames, budgets)):
                grp_kwargs = kwargs.copy()
                if colors:
                    grp_kwargs["color"] = colors[i]
                grp_kwargs["label"] = str(group)
                rendered_n, total_n = self._scatter_subset(
                    engine, grp_df, cols, size_bounds, budget, grp_kwargs
                )
                rendered_total += rendered_n
                raw_total += total_n
        else:
            if cmap_name:
                kwargs["cmap"] = cmap_name
            valid_df = df.loc[df[real_x].notna() & df[real_y].notna()]
            rendered_total, raw_total = self._scatter_subset(
                engine, valid_df, cols, size_bounds, MAX_INTERACTIVE_SCATTER_POINTS, kwargs
            )

        if rendered_total < raw_total:
            plot_tab.status_bar.log(
                f"Display optimized: rendering {rendered_total:,} representative points from {raw_total:,} rows (outliers preserved)",
                LogLevel.INFO,
            )

        ax2 = None
        if not axes_flipped and secondary_y:
            ax2 = engine._handle_secondary_axis(df, x_col, secondary_y, secondary_plot_type, **general_kwargs)

        if axes_flipped:
            engine._helper_apply_flipped_labels(plot_tab, x_col, [y_col], font_family)
        else:
            engine._set_labels(title, xlabel, ylabel, False, **general_kwargs)

        if legend:
            if ax2:
                engine._consolidate_legends(engine.current_ax, ax2)
            else:
                handles, labels = engine.current_ax.get_legend_handles_labels()

                if size_col and size_col in df.columns and s_min_global != s_max_global:
                    if not labels:
                        labels = []

                    labels.append(f"{size_col} (Size)")
                    handles.append(engine.current_ax.scatter([], [], s=0, color='none'))

                    for val in np.linspace(s_min_global, s_max_global, 4):
                        marker_size = size_min + (size_max - size_min) * (val - s_min_global) / (
                                s_max_global - s_min_global)
                        dummy = engine.current_ax.scatter([], [], s=marker_size, color='gray', alpha=0.5)

                        handles.append(dummy)
                        labels.append(f"{int(val)}" if float(val).is_integer() else f"{val:.2f}")

                if handles:
                    engine.current_ax.legend(handles, labels)
                elif hue:
                    engine.current_ax.legend()

        try:
            if axes_flipped:
                engine._helper_format_datetime_axis(plot_tab, engine.current_ax, df[y_col], df[x_col])
            else:
                engine._helper_format_datetime_axis(plot_tab, engine.current_ax, df[x_col], df[y_col])
        except Exception:
            pass

        error_bar_type_str = plot_tab.error_bars_combo.currentText() if hasattr(plot_tab,
                                                                                "error_bars_combo") else "None"
        if error_bar_type_str != "None":
            engine.add_error_bars(df, x_col, [y_col], error_bar_type_str, axes_flipped, plot_tab=plot_tab)

        view = plot_tab.view
        if (view.regression_line_check.isChecked() or view.show_r2_check.isChecked() or
                view.show_rmse_check.isChecked() or view.show_equation_check.isChecked()):

            if axes_flipped:
                engine._helper_add_regression_analysis(plot_tab, y_col, x_col, flipped=True)
            else:
                engine._helper_add_regression_analysis(plot_tab, x_col, y_col, flipped=False)

        return None
