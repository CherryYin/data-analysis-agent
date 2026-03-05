import base64
import io
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from ..config import CHARTS_DIR


def _safe_import_matplotlib():
    try:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        return plt
    except Exception:
        return None


def _coerce_float_list(values: List[Any]) -> List[float]:
    out: List[float] = []
    for v in values:
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            out.append(0.0)
    return out


def _get_column(data: Dict[str, Any], name: str) -> Optional[Dict[str, Any]]:
    for c in data.get('columns', []) or []:
        if c.get('name') == name:
            return c
    return None


def _sort_by_x(xs: List[Any], ys: List[float]) -> Tuple[List[Any], List[float]]:
    if not xs or not ys:
        return xs, ys
    n = min(len(xs), len(ys))
    xs = xs[:n]
    ys = ys[:n]
    try:
        order = sorted(range(n), key=lambda i: float(xs[i]))
    except (TypeError, ValueError):
        order = sorted(range(n), key=lambda i: str(xs[i]))
    return [xs[i] for i in order], [ys[i] for i in order]


class MatplotlibPNGGenerator:
    """Generate static PNG charts using matplotlib.

    Input data shape matches generate_chartjs:
      {"columns": [{"name": str, "type": "string"|"number", "examples": [...]}, ...]}

    Output:
      {"status": "SUCCESS"|"ERROR", "png_path": str, "png_base64": str, "type": str}
    """

    def generate(self, data: Dict[str, Any], chart_type: str, title: str, *, x_column: Optional[str] = None, y_column: Optional[str] = None) -> Dict[str, Any]:
        plt = _safe_import_matplotlib()
        if plt is None:
            return {
                'status': 'ERROR',
                'message': 'matplotlib is not available. Install matplotlib to enable PNG generation.',
                'type': chart_type,
            }

        chart_type = (chart_type or '').lower()
        title = title or 'Chart'

        try:
            fig, ax = plt.subplots(figsize=(10, 4.5), dpi=150)

            if chart_type == 'line':
                self._plot_line(ax, data, x_column=x_column, y_column=y_column)
            elif chart_type == 'bar':
                self._plot_bar(ax, data)
            elif chart_type == 'pie':
                self._plot_pie(ax, data)
            else:
                plt.close(fig)
                return {
                    'status': 'ERROR',
                    'message': f"Invalid chart type '{chart_type}'. Must be one of: bar, pie, line",
                    'type': chart_type,
                }

            ax.set_title(title)
            fig.tight_layout()

            ts = int(datetime.utcnow().timestamp() * 1000)
            filename = f"chart_{chart_type}_{ts}.png"
            png_path = os.path.join(CHARTS_DIR, filename)

            buf = io.BytesIO()
            fig.savefig(buf, format='png')
            fig.savefig(png_path, format='png')
            plt.close(fig)

            png_b64 = base64.b64encode(buf.getvalue()).decode('ascii')
            return {
                'status': 'SUCCESS',
                'png_path': png_path,
                'png_base64': png_b64,
                'type': chart_type,
            }

        except Exception as e:
            try:
                plt.close('all')
            except Exception:
                pass
            return {
                'status': 'ERROR',
                'message': f'Failed to generate PNG chart: {e}',
                'type': chart_type,
            }

    def _plot_line(self, ax, data: Dict[str, Any], *, x_column: Optional[str], y_column: Optional[str]) -> None:
        columns = data.get('columns', []) or []

        if x_column or y_column:
            # Explicit axis mode
            xs: List[Any] = []
            if x_column:
                x_col = _get_column(data, x_column)
                if x_col:
                    xs = x_col.get('examples', []) or []

            if y_column:
                y_col = _get_column(data, y_column)
                if y_col:
                    ys = _coerce_float_list(y_col.get('examples', []) or [])
                    if xs:
                        xs_sorted, ys_sorted = _sort_by_x(xs, ys)
                        ax.plot(xs_sorted, ys_sorted, marker='o')
                        ax.set_xlabel(x_column)
                    else:
                        ax.plot(list(range(1, len(ys) + 1)), ys, marker='o')
                    ax.set_ylabel(y_column)
                    return

            # x specified but y not: plot all numeric columns except x
            if x_column and xs:
                for col in columns:
                    if col.get('name') == x_column:
                        continue
                    if col.get('type') != 'number':
                        continue
                    ys = _coerce_float_list(col.get('examples', []) or [])
                    xs_sorted, ys_sorted = _sort_by_x(xs, ys)
                    ax.plot(xs_sorted, ys_sorted, marker='o', label=str(col.get('name')))
                ax.set_xlabel(x_column)
                ax.legend()
                return

        # Auto mode: x = index; y = all numeric columns
        for col in columns:
            if col.get('type') == 'number':
                ys = _coerce_float_list(col.get('examples', []) or [])
                xs = list(range(1, len(ys) + 1))
                ax.plot(xs, ys, marker='o', label=str(col.get('name')))
        ax.set_xlabel('Index')
        if any(c.get('type') == 'number' for c in columns):
            ax.legend()

    def _plot_bar(self, ax, data: Dict[str, Any]) -> None:
        columns = data.get('columns', []) or []
        label_col = next((c for c in columns if c.get('type') == 'string'), None)
        num_cols = [c for c in columns if c.get('type') == 'number']
        if not num_cols:
            return

        labels = (label_col.get('examples', []) if label_col else []) or []
        if not labels:
            n = len(num_cols[0].get('examples', []) or [])
            labels = [str(i) for i in range(1, n + 1)]

        x = list(range(len(labels)))
        width = 0.8 / max(1, len(num_cols))

        for i, col in enumerate(num_cols):
            ys = _coerce_float_list(col.get('examples', []) or [])
            n = min(len(labels), len(ys))
            ax.bar([xi + i * width for xi in x[:n]], ys[:n], width=width, label=str(col.get('name')))

        ax.set_xticks([xi + (len(num_cols) - 1) * width / 2 for xi in x])
        ax.set_xticklabels([str(v) for v in labels], rotation=45, ha='right')
        ax.legend()

    def _plot_pie(self, ax, data: Dict[str, Any]) -> None:
        columns = data.get('columns', []) or []
        label_col = next((c for c in columns if c.get('type') == 'string'), None)
        value_col = next((c for c in columns if c.get('type') == 'number'), None)
        if not label_col or not value_col:
            return
        labels = [str(v) for v in (label_col.get('examples', []) or [])]
        values = _coerce_float_list(value_col.get('examples', []) or [])
        n = min(len(labels), len(values))
        ax.pie(values[:n], labels=labels[:n], autopct='%1.1f%%')
        ax.axis('equal')
