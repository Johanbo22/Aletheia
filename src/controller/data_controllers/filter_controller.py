from typing import Optional, Union

import pandas as pd
from PyQt6.QtCore import QTimer

from src.controller.data_controllers.base_data_controller import BaseDataController
from src.core.data_mutator import DataMutator
from src.core.global_signals import global_signals
from src.ui.components.data_tabs.filtering_tab import QuickFilterParameters
from src.ui.status_bar import LogLevel
from src.ui.widgets.ToastNotification import ToastLevel

PREVIEW_DEBOUNCE_MS: int = 300
MAX_VALUE_SUGGESTIONS: int = 500

class FilterController(BaseDataController):
    """
    Sub-controller for handling data filters and filter dialogs

    Manages the quick filter operation and the opening of the
    advanced filter dialog window. Also handles the clearing of active filters
    """

    def __init__(self, data_handler, status_bar, view, subset_manager=None) -> None:
        super().__init__(data_handler, status_bar, view, subset_manager)
        self._preview_timer = QTimer(self.view)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(PREVIEW_DEBOUNCE_MS)
        self._preview_timer.timeout.connect(self._execute_filter_preview)

    @staticmethod
    def _extract_unique_suggestions(series: pd.Series) -> list[str]:
        """Extract sorted unique string values from a text or categorical Series"""
        non_null = series.dropna()
        if non_null.empty:
            return []

        unique_values = non_null.unique()
        if len(unique_values) > MAX_VALUE_SUGGESTIONS:
            top_values = non_null.value_counts().head(MAX_VALUE_SUGGESTIONS).index.tolist()
            candidates = [str(item) for item in top_values]
        else:
            candidates = [str(item) for item in unique_values]

        return sorted(set(candidates), key=lambda item: (item.casefold(), item))

    @staticmethod
    def _parse_filter_value(
            df: pd.DataFrame,
            column: str,
            raw_value: str
    ) -> Union[str, int, float]:
        """Convert the value input to a numeric type when the target column is numeric"""
        if column not in df.columns or DataMutator.is_text_or_categorical_dtype(df[column].dtype):
            return raw_value

        try:
            if "." in raw_value:
                return float(raw_value)
            return int(raw_value)
        except ValueError:
            return raw_value

    def update_column_context(self, column_name: Optional[str] = None) -> None:
        """Refresh placeholder hints, automcplete suggestions and case sensitivity"""
        filtering_tab = self.view.operations_panel.filtering_tab
        target_column = column_name if column_name is not None else filtering_tab.filter_column.currentText()
        df: Optional[pd.DataFrame] = self.data_handler.df

        if df is None or not target_column or target_column not in df.columns:
            filtering_tab.set_column_context("Enter evaluation value...", [], False)
            return

        series = df[target_column]
        dtype = series.dtype
        if pd.api.types.is_bool_dtype(dtype):
            filtering_tab.set_column_context("Enter True or False...", [], False)
            return
        if pd.api.types.is_numeric_dtype(dtype):
            filtering_tab.set_column_context("Enter numeric value...", [], False)
            return
        if pd.api.types.is_datetime64_any_dtype(dtype):
            filtering_tab.set_column_context("Enter date...", [], False)
            return

        if DataMutator.is_text_or_categorical_dtype(dtype):
            suggestions = self._extract_unique_suggestions(series)
            placeholder = "Select or enter text value..." if suggestions else "Enter evaluation value..."
            filtering_tab.set_column_context(placeholder, suggestions, True)
            return

        filtering_tab.set_column_context("Enter evaluation value...", [], False)

    def apply_filter(self) -> None:
        """Apply a quick single-condition filter to the data."""
        if self.data_handler.df is None:
            self.no_data_loaded_toast()
            return

        try:
            params: QuickFilterParameters = self.view.operations_panel.get_filter_parameters()

            if not params.column or not params.condition:
                global_signals.request_toast(
                    "Validation Error", "Please specify both a column and a condition",
                    ToastLevel.WARNING
                )
                return

            parsed_value = self._parse_filter_value(self.data_handler.df, params.column, params.value)
            before = len(self.data_handler.df)
            self.data_handler.filter_data(
                params.column,
                params.condition,
                parsed_value,
                case_sensitive=params.case_sensitive,
            )
            after = len(self.data_handler.df)
            removed = before - after

            self.view.refresh_data_view()
            self.view.operations_panel.filtering_tab.clear_filter_preview()

            case_suffix = "" if params.case_sensitive else " (case-insensitive)"
            self.status_bar.log_action(
                f"Filter: {params.column} {params.condition} '{parsed_value}'{case_suffix} -> {removed:,} rows removed",
                details={
                    "column"        : params.column,
                    "condition"     : params.condition,
                    "value"         : parsed_value,
                    "case_sensitive": params.case_sensitive,
                    "rows_before"   : before,
                    "rows_after"    : after,
                    "rows_removed"  : removed,
                    "operation"     : "filter",
                },
                level=LogLevel.SUCCESS,
            )

            self.view.operations_panel.filtering_tab.set_filter_active_state(
                True, f"Active: {params.column} {params.condition} '{parsed_value}'{case_suffix}"
            )
        except (ValueError, TypeError, KeyError) as e:
            self.status_bar.log(f"Failed to execute 'Filter': {str(e)}", LogLevel.ERROR)
            global_signals.request_toast("Filter Error", "Failed to apply filter", ToastLevel.ERROR)

    def clear_filters(self) -> None:
        """Clear active filters by delegating back to the main reset data routine."""
        if self.data_handler.df is None:
            self.no_data_loaded_toast()
            return

        if not self.data_handler.has_active_filters():
            self.view.operations_panel.filtering_tab.clear_filter_preview()
            self.view.operations_panel.filtering_tab.set_filter_active_state(False)
            global_signals.request_toast("Info", "No active filters to clear", ToastLevel.INFO)
            self.status_bar.log("No active filters to clear", LogLevel.INFO)
            return

        try:
            rows_before: int = len(self.data_handler.df)
            self.data_handler.clear_filters()
            rows_after: int = len(self.data_handler.df)
            rows_restored: int = rows_after - rows_before

            self.view.operations_panel.filtering_tab.clear_filter_preview()
            self.view.operations_panel.filtering_tab.set_filter_active_state(False)
            self.view.refresh_data_view()

            self.status_bar.log_action(
                f"Cleared filters: restored {rows_restored:,} rows",
                details={
                    "rows_before"  : rows_before,
                    "rows_after"   : rows_after,
                    "rows_restored": rows_restored,
                    "operation"    : "clear_filters",
                },
                level=LogLevel.SUCCESS,
            )
            global_signals.request_toast(
                "Filters Cleared",
                f"Active filters removed. Restored {rows_restored:,} rows.",
                ToastLevel.SUCCESS
            )
        except Exception as err:
            self.status_bar.log(f"Failed to clear filters: {str(err)}", LogLevel.ERROR)
            global_signals.request_toast("Error", "Failed to clear filters", ToastLevel.ERROR)

    def update_filter_preview_live(self) -> None:
        if self.data_handler.df is None:
            return

        self._preview_timer.start()

    def _execute_filter_preview(self) -> None:
        """Calculate and display the impact of the current filter on the dataset"""
        if self.data_handler.df is None:
            return

        filtering_tab = self.view.operations_panel.filtering_tab
        try:
            params: QuickFilterParameters = filtering_tab.get_filter_parameters()

            if not params.column or not params.condition or params.value == "":
                filtering_tab.clear_filter_preview()
                return

            parsed_value = self._parse_filter_value(self.data_handler.df, params.column, params.value)
            total_count: int = len(self.data_handler.df)
            filtered_df = self.data_handler._mutator.filter_data(
                self.data_handler.df.copy(deep=False),
                column=params.column,
                condition=params.condition,
                value=parsed_value,
                case_sensitive=params.case_sensitive,
            )
            filtered_count: int = len(filtered_df)

            filtering_tab.update_filter_preview(filtered_count, total_count)
        except (ValueError, TypeError, KeyError):
            filtering_tab.clear_filter_preview()

    def open_advanced_filter(self) -> None:
        """Open the advanced filter dialog to apply complex/multiple conditions."""
        if self.data_handler.df is None:
            self.no_data_loaded_toast()
            return

        from src.ui.dialogs.FilterAdvancedDialog import FilterAdvancedDialog

        dialog = FilterAdvancedDialog(self.data_handler, self.view)
        if dialog.exec():
            result = dialog.get_filters()
            filters = result.get("filters", [])

            if not filters:
                return

            try:
                total_count = len(self.data_handler.df)
                filtered_df = self.data_handler._mutator.filter_data(
                    self.data_handler.df.copy(deep=False),
                    advanced_filters=filters
                )
                filtered_count = len(filtered_df)
                self.view.operations_panel.filtering_tab.update_filter_preview(filtered_count, total_count)

                self.data_handler.filter_data(advanced_filters=filters)

                formatted_parts = []
                for i, f_dict in enumerate(filters):
                    col = f_dict.get("column", "")
                    cond = f_dict.get("condition", "")
                    val = f_dict.get("value", "")

                    expr = f"{col} {cond} '{val}'"

                    if i == 0:
                        formatted_parts.append(expr)
                    else:
                        op = f_dict.get("logical_op") or filters[i - 1].get("logical_op") or "AND"
                        formatted_parts.append(f"{op} {expr}")

                formatted_filters = " ".join(formatted_parts)

                self.view.refresh_data_view()
                self.status_bar.log(f"Filters applied to data: {formatted_filters}", LogLevel.SUCCESS)
                global_signals.request_toast(
                    "Filter Applied", f"Filters applied to data:\n{formatted_filters}", ToastLevel.SUCCESS
                )
                self.view.operations_panel.filtering_tab.set_filter_active_state(
                    True, f"Active: {formatted_filters}"
                )
            except (ValueError, TypeError, KeyError) as e:
                self.status_bar.log(f"Error applying filter: {str(e)}", LogLevel.ERROR)
                global_signals.request_toast("Filter Error", "Error applying filter to data", ToastLevel.ERROR)
