from .base import ChartGenerator


def _sort_by_x(labels, datasets):
    """Return (sorted_labels, sorted_datasets) sorted on the X-axis values.

    Tries numeric sort first; falls back to plain string sort.
    Each dataset's 'data' list is reordered to match the sorted label order.
    """
    if not labels:
        return labels, datasets

    # Build (sort_key, original_index) pairs
    try:
        order = sorted(range(len(labels)), key=lambda i: float(labels[i]))
    except (TypeError, ValueError):
        order = sorted(range(len(labels)), key=lambda i: str(labels[i]))

    sorted_labels = [labels[i] for i in order]
    sorted_datasets = []
    for ds in datasets:
        d = ds.get('data', [])
        sorted_ds = dict(ds)
        sorted_ds['data'] = [d[i] if i < len(d) else None for i in order]
        sorted_datasets.append(sorted_ds)

    return sorted_labels, sorted_datasets


class LineChartGenerator(ChartGenerator):
    def __init__(self):
        super().__init__()
        self.chart_type = "line"

    def _get_type_specific_controls(self):
        return """
        <div class="control-group">
            <label for="lineTension">Line Smoothness:</label>
            <input type="range" id="lineTension" min="0" max="1" step="0.1" value="0.4">
        </div>
        <div class="control-group">
            <label for="steppedLine">Stepped Line:</label>
            <input type="checkbox" id="steppedLine">
        </div>
        <div class="control-group">
            <label for="beginAtZero">Start Y at Zero:</label>
            <input type="checkbox" id="beginAtZero" checked>
        </div>
        """

    def _get_type_specific_js(self):
        return """
            newConfig.options.scales.y.beginAtZero = document.getElementById('beginAtZero').checked;
            newConfig.options.elements.line.tension = parseFloat(document.getElementById('lineTension').value);
            newConfig.options.elements.line.stepped = document.getElementById('steppedLine').checked;
        """

    def generate(self, data, **options):
        labels = []
        datasets = []

        x_column = options.get('x_column')  # explicit X-axis column name
        y_column = options.get('y_column')  # explicit Y-axis column name

        if x_column or y_column:
            # --- Explicit axis mode ---
            # X axis: use the named column (any type), convert values to strings for labels
            if x_column:
                x_col = next((c for c in data['columns'] if c['name'] == x_column), None)
                if x_col:
                    labels = [str(v) if v is not None else '' for v in x_col['examples']]

            # Y axis: use the named column (must be numeric)
            if y_column:
                y_col = next((c for c in data['columns'] if c['name'] == y_column), None)
                if y_col:
                    coerced = []
                    for v in y_col['examples']:
                        try:
                            coerced.append(float(v))
                        except (TypeError, ValueError):
                            coerced.append(0.0)
                    datasets.append({
                        'label': y_col['name'],
                        'data': coerced,
                        'backgroundColor': self.default_colors[0],
                        'borderColor': self.default_colors[0].replace('0.7', '1'),
                        'borderWidth': 2,
                        'pointRadius': 5,
                        'tension': 0.4,
                        'fill': False
                    })
            elif x_column:
                # X specified but Y not — use all numeric columns except the X one as Y
                for i, col in enumerate(data['columns']):
                    if col['name'] != x_column and col['type'] == 'number':
                        coerced = []
                        for v in col['examples']:
                            try:
                                coerced.append(float(v))
                            except (TypeError, ValueError):
                                coerced.append(0.0)
                        datasets.append({
                            'label': col['name'],
                            'data': coerced,
                            'backgroundColor': self.default_colors[i % len(self.default_colors)],
                            'borderColor': self.default_colors[i % len(self.default_colors)].replace('0.7', '1'),
                            'borderWidth': 2,
                            'pointRadius': 5,
                            'tension': 0.4,
                            'fill': False
                        })
        else:
            # --- Auto mode (original behaviour) ---
            # First string column → X labels; all numeric columns → Y datasets
            for col in data['columns']:
                if col['type'] == 'string':
                    labels = col['examples']
                    break

            for i, col in enumerate(data['columns']):
                if col['type'] == 'number':
                    datasets.append({
                        'label': col['name'],
                        'data': col['examples'],
                        'backgroundColor': self.default_colors[i % len(self.default_colors)],
                        'borderColor': self.default_colors[i % len(self.default_colors)].replace('0.7', '1'),
                        'borderWidth': 2,
                        'pointRadius': 5,
                        'tension': 0.4,
                        'fill': False
                    })

        # Fallback labels if none provided: use 1..N based on first dataset length
        if not labels and datasets:
            n = len(datasets[0].get('data', []))
            labels = list(range(1, n + 1))

        # Sort by X axis value before rendering
        if labels and datasets:
            labels, datasets = _sort_by_x(labels, datasets)

        # Ensure consistent lengths between labels and all datasets
        if labels and datasets:
            lengths = [len(labels)]
            for ds in datasets:
                lengths.append(len(ds.get('data', [])))
            n = min(lengths)
            labels = labels[:n]
            for ds in datasets:
                ds['data'] = (ds.get('data', []) or [])[:n]
        
        config = {
            'type': 'line',
            'data': {
                'labels': labels,
                'datasets': datasets
            },
            'options': {
                'responsive': True,
                'maintainAspectRatio': False,
                'scales': {
                    'y': {
                        'beginAtZero': True
                    }
                },
                'plugins': {
                    'title': {
                        'display': True,
                        'text': options.get('title', 'Line Chart')
                    },
                    'datalabels': {
                        'display': False,
                        'anchor': 'end',
                        'align': 'top'
                    }
                },
                'elements': {
                    'line': {
                        'tension': 0.4,
                        'stepped': False
                    }
                },
                'interaction': {
                    'intersect': False,
                    'mode': 'index'
                }
            }
        }
        
        return self._save_chart(config, options.get('title', 'Line Chart'))