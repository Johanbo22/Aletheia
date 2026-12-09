from typing import Any, Dict, List, Optional, TYPE_CHECKING

import numpy as np
from src.core.plot_data_optimizer import (
    LINE_DECIMATION_THRESHOLD,
    MAX_INTERACTIVE_LINE_POINTS,
    decimate_line_indices,
    should_enable_mpl_picker,
    should_rasterize,
)
from src.core.plot_strategies.base_strategy import BasePlotStrategy
from src.ui.status_bar import LogLevel

if TYPE_CHECKING:
    from src.core.plot_engine import PlotEngine
    from src.ui.plot_tab import PlotTab

class LinePlotStrategy(BasePlotStrategy):
    """Strategy for generating Line plots."""

    @staticmethod
    def _plot_series(
            engine: "PlotEngine",
            x_vals: np.ndarray,
            y_vals: np.ndarray,
            label: str,
            base_kwargs: Dict[str, Any],
    ) -> tuple[int, int]:
        """Plot a single line series with optional min-max envelope decimation."""
        total_count: int = min(len(x_vals), len(y_vals))
        if total_count == 0:
            return 0, 0

        if total_count > LINE_DECIMATION_THRESHOLD:
            keep_idx: np.ndarray = decimate_line_indices(y_vals[:total_count], max_points=MAX_INTERACTIVE_LINE_POINTS)
            x_plot: np.ndarray = x_vals[keep_idx]
            y_plot: np.ndarray = y_vals[keep_idx]
        else:
            x_plot = x_vals[:total_count]
            y_plot = y_vals[:total_count]

        rendered_count: int = len(x_plot)
        call_kwargs: Dict[str, Any] = base_kwargs.copy()
        call_kwargs["label"] = label
        if should_rasterize(rendered_count):
            call_kwargs["rasterized"] = True
        if should_enable_mpl_picker(rendered_count):
            call_kwargs["picker"] = 5

        engine.current_ax.plot(x_plot, y_plot, **call_kwargs)
        return rendered_count, total_count

    def execute(
        self,
        engine: 'PlotEngine',
        plot_tab: 'PlotTab',
        x_col: str,
        y_cols: List[str],
        axes_flipped: bool,
        font_family: str,
        plot_kwargs: Dict[str, Any],
        general_kwargs: Dict[str, Any]
    ) -> Optional[str]:

        df = plot_tab.data_handler.df
        engine._clear_axes()

        title = general_kwargs.pop("title", None)
        xlabel = general_kwargs.pop("xlabel", None)
        ylabel = general_kwargs.pop("ylabel", None)
        legend = general_kwargs.pop("legend", True)
        hue = general_kwargs.pop("hue", None)
        cmap_name = general_kwargs.pop("cmap", None)
        secondary_y = general_kwargs.pop("secondary_y", None)
        secondary_plot_type = general_kwargs.pop("secondary_plot_type", "Line")

        # Merge properties and filter invalid empty markers
        kwargs = plot_kwargs.copy()
        marker = kwargs.get("marker", None)
        if marker in (None, ""):
            kwargs.pop("marker", None)

        rendered_total: int = 0
        raw_total: int = 0

        if axes_flipped:
            if hue:
                groups = df[hue].unique()
                colors = engine._get_colors_from_cmap(cmap_name, len(groups))

                for i, group in enumerate(groups):
                    mask = (df[hue] == group) & df[x_col].notna()
                    grp_kwargs = kwargs.copy()
                    if colors:
                        grp_kwargs["color"] = colors[i]
                    for col in y_cols:
                        rn, tn = self._plot_series(
                            engine, df.loc[mask, col].to_numpy(), df.loc[mask, x_col].to_numpy(),
                            f"{col} - {group}", grp_kwargs
                        )
                        rendered_total += rn
                        raw_total += tn
            else:
                colors = engine._get_colors_from_cmap(cmap_name, len(y_cols))
                mask = df[x_col].notna()
                for i, col in enumerate(y_cols):
                    col_kwargs = kwargs.copy()
                    if colors:
                        col_kwargs["color"] = colors[i]
                    rn, tn = self._plot_series(
                        engine, df.loc[mask, col].to_numpy(), df.loc[mask, x_col].to_numpy(),
                        col, col_kwargs
                    )
                    rendered_total += rn
                    raw_total += tn

            engine._helper_apply_flipped_labels(plot_tab, x_col, y_cols, font_family)
            if len(y_cols) > 1 or hue:
                engine.current_ax.legend()

            try:
                y_data = df[y_cols[0]] if len(y_cols) == 1 else None
                engine._helper_format_datetime_axis(
                    plot_tab, engine.current_ax, y_data, df[x_col]
                )
            except Exception:
                pass
        else:
            if hue:
                groups = df[hue].unique()
                colors = engine._get_colors_from_cmap(cmap_name, len(groups))

                for i, group in enumerate(groups):
                    mask = (df[hue] == group) & df[x_col].notna()
                    grp_kwargs = kwargs.copy()
                    if colors:
                        grp_kwargs["color"] = colors[i]
                    for col in y_cols:
                        rn, tn = self._plot_series(
                            engine, df.loc[mask, x_col].to_numpy(), df.loc[mask, col].to_numpy(),
                            f"{col} - {group}", grp_kwargs
                        )
                        rendered_total += rn
                        raw_total += tn
            else:
                colors = engine._get_colors_from_cmap(cmap_name, len(y_cols))
                mask = df[x_col].notna()
                for i, col in enumerate(y_cols):
                    col_kwargs = kwargs.copy()
                    if colors:
                        col_kwargs["color"] = colors[i]
                    rn, tn = self._plot_series(
                        engine, df.loc[mask, x_col].to_numpy(), df.loc[mask, col].to_numpy(),
                        col, col_kwargs
                    )
                    rendered_total += rn
                    raw_total += tn

            if rendered_total < raw_total:
                plot_tab.status_bar.log(
                    f"Display optimized: rendering {rendered_total:,} envelope points from {raw_total:,} rows",
                    LogLevel.INFO
                )

            ax2 = None
            if secondary_y:
                ax2 = engine._handle_secondary_axis(
                    df, x_col, secondary_y, secondary_plot_type, **general_kwargs
                )

            engine._set_labels(title, xlabel, ylabel, False, **general_kwargs)

            if legend:
                if ax2:
                    engine._consolidate_legends(engine.current_ax, ax2)
                else:
                    engine.current_ax.legend()

            try:
                y_data = df[y_cols[0]] if len(y_cols) == 1 else None
                engine._helper_format_datetime_axis(
                    plot_tab, engine.current_ax, df[x_col], y_data
                )
            except Exception:
                pass

        error_bar_type_str = plot_tab.error_bars_combo.currentText() if hasattr(plot_tab, "error_bars_combo") else "None"
        if error_bar_type_str != "None":
            engine.add_error_bars(df, x_col, y_cols, error_bar_type_str, axes_flipped, plot_tab=plot_tab)

        return None