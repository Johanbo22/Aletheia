import traceback
from pathlib import Path
from typing import TypedDict

import pandas as pd

from src.core.resource_loader import get_resource_path

class StatisticsDataInfo(TypedDict):
    """Structured metadata required to build the HTML statistics report"""
    shape: tuple[int, int]
    columns: list[str]
    dtypes: dict[str, str]
    missing_values: dict[str, int]
    memory_usage: dict[str, int]

class StatisticsGenerator:
    """Generates HTML statistics reports for DataFrames for the statistics tab"""

    @staticmethod
    def build_data_info(df: pd.DataFrame) -> StatisticsDataInfo:
        """Build dataset metadata required for report generation"""
        return {
            "shape"         : (int(df.shape[0]), int(df.shape[1])),
            "columns"       : [str(col) for col in df.columns],
            "dtypes"        : {str(col): str(dtype) for col, dtype in df.dtypes.items()},
            "missing_values": {str(col): int(count) for col, count in df.isnull().sum().items()},
            "memory_usage"  : {str(col): int(mem) for col, mem in df.memory_usage(deep=False).items()},
        }

    def generate_html(self, df: pd.DataFrame, info: StatisticsDataInfo) -> str:
        """
        Generate a complete HTML report for the given DataFrame and metadata.

        :param df: The DataFrame to analyse.
        :param info: Metadata dictionary describing the DataFrame.
        :returns: The formatted HTML document string.
        """
        try:
            css_content, js_content = self._load_assets()
        except Exception as LoadHTMLError:
            error_msg = f"Failed t load CSS/HTML templates: {str(LoadHTMLError)}"
            traceback.print_exc()
            return f"<p style='color: red;'>{error_msg}</p>"

        body_html = ""

        # Dataset Overview
        body_html += self._generate_overview_section(df, info)

        # Column information
        body_html += self._generate_column_info_section(info)

        # Numeric statistics
        body_html += self._generate_numeric_statistics(df)

        # Correlation matrix
        body_html += self._generate_correlation_matrix(df)

        # Categorical statistics
        body_html += self._generate_categorical_statistics(df)

        html_template = f"""<!DOCTYPE html>
                <html>
                <head>
                    <meta charset="UTF-8">
                    <style>
                        {css_content}
                    </style>
                    <script>{js_content}</script>
                </head>
                <body>
                    {body_html}
                </body>
                </html>
                """
        return html_template

    def _load_assets(self) -> tuple[str, str]:
        """Loads CSS and JavaScript template from the resource module"""
        css_file_path = Path(get_resource_path("../resources/statistics_style.css"))
        js_file_path = Path(get_resource_path("../resources/statistics_script.js"))

        if not css_file_path.exists():
            raise FileNotFoundError(f"Missing CSS resource file: {css_file_path.resolve()}")

        if not js_file_path.exists():
            raise FileNotFoundError(f"Missing JavaScript resource file: {js_file_path.resolve()}")

        css_content = css_file_path.read_text(encoding="UTF-8")
        js_content = js_file_path.read_text(encoding="UTF-8")

        return css_content, js_content

    def _generate_overview_section(self, df: pd.DataFrame, info: dict) -> str:
        """Generates the general overview section of the statistics"""
        html = "<h2>Dataset Overview</h2>"
        html += "<div class='overview-grid'>"

        # Total Rows Card
        html += "<div class='stat-card'>"
        html += "<div class='stat-label'>Total Rows</div>"
        html += f"<div class='stat-value'>{info.get('shape', [0])[0]:,}</div>"
        html += "</div>"

        # Total Columns Card
        html += "<div class='stat-card'>"
        html += "<div class='stat-label'>Total Columns</div>"
        html += f"<div class='stat-value'>{len(info.get('columns', []))}</div>"
        html += "</div>"

        # Memory usage information Card
        try:
            memory_dict = info.get("memory_usage", {})
            total_memory_bytes = sum(memory_dict.values()) if memory_dict else df.memory_usage(deep=False).sum()
            total_memory = total_memory_bytes / 1024
            if total_memory > 1024:
                memory_str = f"{total_memory / 1024:.2f} MB"
            else:
                memory_str = f"{total_memory:.2f} KB"
        except Exception:
            memory_str = "N/A"

        html += "<div class='stat-card'>"
        html += "<div class='stat-label'>Memory Usage</div>"
        html += f"<div class='stat-value'>{memory_str}</div>"
        html += "</div>"

        # Missing Values Card
        try:
            total_missing = sum(info.get("missing_values", {}).values())
        except Exception:
            total_missing = 0

        html += "<div class='stat-card' style='border-left-color: " + ("#ef4444" if total_missing > 0 else "#22c55e") + "'>"
        html += "<div class='stat-label'>Missing Values</div>"
        html += f"<div class='stat-value'>{total_missing:,}</div>"
        html += "</div>"

        html += "</div>"
        return html

    def _generate_column_info_section(self, info: dict) -> str:
        """Generates the information table of the columns"""
        html = "<h2>Column Information</h2>"
        html += "<div style='display: flex; gap: 15px; margin-bottom: 15px; align-items: center;'>"
        html += "<input type='text' id='columnSearch' class='search-box' placeholder='Search columns by name...' style='margin-bottom: 0; flex-grow: 1;'>"
        html += "<label style='font-size: 14px; cursor: pointer; user-select: none;'><input type='checkbox' id='missingDataToggle'> Show only missing data</label>"
        html += "</div>"
        html += "<div class='table-container'>"
        html += "<table id='columnInfoTable'>"
        html += "<tr><th>Column Name</th><th>Data Type</th><th class='numeric-col'>Non-Null Count</th><th class='numeric-col'>Missing Values</th><th class='numeric-col'>Missing %</th></tr>"

        total_rows = info.get("shape", [0])[0]
        total_missing_check = 0

        for col in info.get("columns", []):
            try:
                dtype = str(info.get("dtypes", {}).get(col, "Unknown"))
                missing = info.get("missing_values", {}).get(col, 0)
                total_missing_check += missing
                non_null = total_rows - missing
                missing_pct = (missing / total_rows * 100) if total_rows > 0 else 0

                # Assign modern badges for missing percentages
                if missing_pct > 50:
                    badge_html = f"<span class='badge badge-danger'>{missing_pct:.1f}%</span>"
                elif missing_pct > 20:
                    badge_html = f"<span class='badge badge-warning'>{missing_pct:.1f}%</span>"
                elif missing_pct > 0:
                    badge_html = f"<span class='badge badge-info'>{missing_pct:.1f}%</span>"
                else:
                    badge_html = f"<span class='badge badge-success'>0.0%</span>"

                html += "<tr>"
                html += f"<td><strong>{col}</strong></td>"
                html += f"<td>{dtype}</td>"
                html += f"<td class='numeric-col'>{non_null:,}</td>"
                html += f"<td class='numeric-col'>{missing:,}</td>"
                html += f"<td class='numeric-col'>{badge_html}</td>"
                html += "</tr>"
            except Exception:
                continue

        html += "</table>"
        html += "</div>"

        # Warning for missing values
        if total_missing_check > 0:
            high_missing_cols = [col for col, missing in info.get("missing_values", {}).items() if missing > 0]

            if high_missing_cols:
                html += "<div class='warning-box'>"
                html += f"<strong>Data Quality Alert:</strong> {len(high_missing_cols)} column(s) contain missing values. "
                html += "Consider applying data cleaning operations."
                html += "</div>"

        return html

    def _generate_numeric_statistics(self, df: pd.DataFrame) -> str:
        """Generates the descriptive statistics for numerical columns"""
        html = ""
        try:
            numeric_df = df.select_dtypes(include=["int64", "int32", "float64", "float32"])

            if len(numeric_df.columns) > 0:
                html += "<h2>Descriptive Statistics for Numerical Columns </h2>"
                html += "<div class='table-container'>"
                df_describe = numeric_df.describe()

                html += "<table>"
                html += "<tr><th>Statistics</th>"
                for col in df_describe.columns:
                    html += f"<th class='numeric-col'>{col}</th>"
                html += "</tr>"

                stats_labels = {
                    "count": "Count", "mean": "Mean", "std": "Standard Deviation",
                    "min"  : "Minimum", "25%": "25th Percentile", "50%": "Median",
                    "75%"  : "75th Percentile", "max": "Maximum",
                }

                for stat in df_describe.index:
                    html += f"<tr><td><strong>{stats_labels.get(stat, stat)}</strong></td>"
                    for col in df_describe.columns:
                        value = df_describe.loc[stat, col]
                        if stat == "count":
                            html += f"<td class='numeric-col'>{int(value):,}</td>"
                        else:
                            html += f"<td class='numeric-col'>{value:.4f}</td>"
                    html += "</tr>"

                html += "</table></div>"
        except Exception as UpdateNumericalStatisticsError:
            html += f"<div class='warning-box'>Unable to calculate numeric statistics: {str(UpdateNumericalStatisticsError)}</div>"

        return html

    def _generate_correlation_matrix(self, df: pd.DataFrame) -> str:
        """Generates the correlation matrix table"""
        html = ""
        try:
            numeric_df = df.select_dtypes(include=["int64", "int32", "float64", "float32"])

            if len(numeric_df.columns) > 1:
                html += "<div style='margin-bottom: 15px; display: flex; align-items: center; gap: 10px; font-size: 14px;'>"
                html += "<label for='corrThreshold'><strong>Highlight Threshold (Absolute ≥):</strong></label>"
                html += "<input type='range' id='corrThreshold' min='0' max='1' step='0.05' value='0' style='width: 200px; cursor: pointer;'>"
                html += "<span id='corrThresholdLabel' style='min-width: 40px; font-weight: bold;'>0.00</span>"
                html += "</div>"

                html += "<div class='table-container'>"
                corr = numeric_df.corr()

                html += "<table id='correlationTable'>"
                html += "<tr><th></th>"
                for col in corr.columns:
                    html += f"<th class='numeric-col'>{col}</th>"
                html += "</tr>"

                for idx in corr.index:
                    html += f"<tr><td><strong>{idx}</strong></td>"
                    for col in corr.columns:
                        value = corr.loc[idx, col]

                        # Color coding
                        cell_style = ""
                        if abs(value) >= 0.8 and idx != col:
                            cell_style = "background-color: #bbf7d0; border-radius: 4px;"
                        elif abs(value) >= 0.5 and idx != col:
                            cell_style = "background-color: #fef08a; border-radius: 4px;"
                        elif idx == col:
                            cell_style = "background-color: #e2e8f0; color: #94a3b8;"

                        html += f"<td class='numeric-col' style='{cell_style}'>{value:.3f}</td>"
                    html += "</tr>"

                html += "</table></div>"

                html += "<div class='legend-box'>"
                html += "<strong>Legend:</strong>"
                html += "<div class='legend-item'><div class='legend-color' style='background: #bbf7d0;'></div> Strong (≥0.8)</div>"
                html += "<div class='legend-item'><div class='legend-color' style='background: #fef08a;'></div> Moderate (≥0.5)</div>"
                html += "</div>"
        except Exception as UpdateCorrelationMatrixError:
            html += f"<div class='warning-box'>Unable to calculate correlation matrix: {str(UpdateCorrelationMatrixError)}</div>"

        return html

    def _generate_categorical_statistics(self, df: pd.DataFrame) -> str:
        """Generates statistics for categorical columns."""
        html = ""
        try:
            categorical_df = df.select_dtypes(include=["object", "category"])

            if len(categorical_df.columns) > 0:
                html += "<h2>Categorical Column Statistics</h2>"
                html += "<div class='table-container'>"
                html += "<table id='categoricalStatsTable'>"
                html += "<tr><th>Column</th><th class='numeric-col'>Unique Values</th><th>Most Common</th><th class='numeric-col'>Frequency</th></tr>"

                for col in categorical_df.columns:
                    try:
                        unique_count = df[col].nunique()
                        value_counts = df[col].value_counts()

                        if len(value_counts) > 0:
                            most_common = str(value_counts.index[0])
                            most_common_freq = value_counts.iloc[0]

                            html += "<tr>"
                            html += f"<td><strong>{col}</strong></td>"
                            html += f"<td class='numeric-col'>{unique_count:,}</td>"
                            html += f"<td>{most_common}</td>"
                            html += f"<td class='numeric-col'>{most_common_freq:,}</td>"
                            html += "</tr>"
                    except Exception:
                        continue

                html += "</table></div>"
        except Exception as UpdateCategoricalStatisticsError:
            html += f"<div class='warning-box'>Unable to calculate categorical statistics: {str(UpdateCategoricalStatisticsError)}</div>"

        return html
