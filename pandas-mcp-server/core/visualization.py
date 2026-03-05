from .chart_generators import BarChartGenerator, PieChartGenerator, LineChartGenerator
from .chart_generators.matplotlib_png import MatplotlibPNGGenerator
import os
import traceback
from .config import CHARTS_DIR, ENABLE_CHART_GENERATION
from urllib.parse import parse_qs
from .error_handling import ErrorType, handle_exception, log_and_return_error

def generate_chartjs(
    data: dict,
    chart_types: list = None,
    title: str = "Data Visualization",
    request_params: dict = None,
) -> dict:
    """Generate interactive Chart.js visualizations from structured data."""
    try:
        # Check if chart generation is enabled
        if not ENABLE_CHART_GENERATION:
            return log_and_return_error(
                ErrorType.FEATURE_DISABLED,
                "Chart generation is disabled. Set PANDAS_MCP_ENABLE_CHART_GENERATION=true to enable."
            )
        
        if not isinstance(data, dict) or 'columns' not in data:
            return log_and_return_error(
                ErrorType.INVALID_INPUT,
                "Invalid data format: expected dict with 'columns' key"
            )

        if not chart_types:
            return log_and_return_error(
                ErrorType.INVALID_INPUT,
                "Must specify chart types"
            )

        # Parse request parameters if provided
        options = {}
        if request_params:
            if 'yaxis_min' in request_params:
                options['yaxis_min'] = float(request_params['yaxis_min'][0])
            if 'bar_width' in request_params:
                options['bar_width'] = f"{request_params['bar_width'][0]}%"
            if 'disabled_categories' in request_params:
                options['disabled_categories'] = request_params['disabled_categories']
            if 'x_column' in request_params:
                options['x_column'] = request_params['x_column'][0]
            if 'y_column' in request_params:
                options['y_column'] = request_params['y_column'][0]

        chart_type = chart_types[0]
        if chart_type == "bar":
            generator = BarChartGenerator()
        elif chart_type == "pie":
            generator = PieChartGenerator()
        elif chart_type == "line":
            generator = LineChartGenerator()
        else:
            return log_and_return_error(
                ErrorType.INVALID_INPUT,
                f"Invalid chart type '{chart_type}'. Must be one of: bar, pie, line"
            )

        # Ensure title is passed properly
        options['title'] = str(title) if title else "Chart"

        result = generator.generate(data, **options)
        return result
    except Exception as e:
        return handle_exception(
            e,
            ErrorType.TOOL_EXECUTION_ERROR,
            "Failed to generate chart visualization"
        )


def generate_chart_png(data, chart_types, title="Chart", request_params=None):
    """Generate PNG charts using matplotlib.

    Mirrors generate_chartjs() behavior but returns PNG paths and base64.
    Supports explicit x/y via request_params for line charts.
    """

    if not chart_types:
        chart_types = ["bar"]

    if request_params is None:
        request_params = {}

    x_column = request_params.get("x_column")
    y_column = request_params.get("y_column")
    if isinstance(x_column, list):
        x_column = x_column[0] if x_column else None
    if isinstance(y_column, list):
        y_column = y_column[0] if y_column else None

    charts = []
    generator = MatplotlibPNGGenerator()

    for chart_type in chart_types:
        if chart_type == "line":
            result = generator.generate(data, chart_type, title, x_column=x_column, y_column=y_column)
        else:
            result = generator.generate(data, chart_type, title)

        if result.get("status") == "ERROR":
            return result
        charts.append(result)

    return {"status": "SUCCESS", "charts": charts}