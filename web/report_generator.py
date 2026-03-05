"""Report generator for creating HTML analysis reports."""
import os
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class ReportGenerator:
    """Generate HTML analysis reports from data and charts."""

    def __init__(self, output_dir: str = None):
        """
        Initialize report generator.

        Args:
            output_dir: Directory to save generated reports
        """
        self.output_dir = output_dir or os.path.join(
            os.path.dirname(__file__), 'reports'
        )
        os.makedirs(self.output_dir, exist_ok=True)

    def generate_report(
        self,
        file_info: Dict[str, Any],
        metadata: Dict[str, Any],
        analysis_results: List[Dict[str, Any]] = None,
        charts: List[Dict[str, Any]] = None,
        title: str = "Data Analysis Report"
    ) -> Dict[str, Any]:
        """
        Generate a complete HTML analysis report.

        Args:
            file_info: Information about the uploaded file
            metadata: File metadata (columns, types, etc.)
            analysis_results: List of analysis results to include
            charts: List of chart HTML/paths to include
            title: Report title

        Returns:
            Dict with report path and content
        """
        # Generate report ID
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_id = f"report_{timestamp}"
        report_filename = f"{report_id}.html"
        report_path = os.path.join(self.output_dir, report_filename)

        # Build HTML content
        html_content = self._build_html(
            file_info=file_info,
            metadata=metadata,
            analysis_results=analysis_results or [],
            charts=charts or [],
            title=title
        )

        # Save report
        with open(report_path, 'w', encoding='utf-8') as f:
            f.write(html_content)

        logger.info(f"Report generated: {report_path}")

        return {
            "report_id": report_id,
            "report_path": report_path,
            "report_url": f"/reports/{report_filename}",
            "title": title
        }


    def generate_chat_report(
        self,
        file_info: Dict[str, Any],
        metadata: Dict[str, Any],
        chat_history: List[Dict[str, Any]],
        title: str = "Data Analysis Report",
        summary_html: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Generate an HTML report from chat history.

        Expects chat_history entries shaped like web/api.py stores:
          {message_id, user, answer, output, charts: [{png_base64, title, type, ...}], ...}
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_id = f"report_{timestamp}"
        report_filename = f"{report_id}.html"
        report_path = os.path.join(self.output_dir, report_filename)

        html_content = self._build_chat_html(
            file_info=file_info,
            metadata=metadata,
            chat_history=chat_history or [],
            title=title,
            summary_html=summary_html,
        )

        with open(report_path, 'w', encoding='utf-8') as f:
            f.write(html_content)

        logger.info(f"Chat report generated: {report_path}")

        return {
            "report_id": report_id,
            "report_path": report_path,
            "report_url": f"/reports/{report_filename}",
            "title": title,
        }


    def _build_chat_html(
        self,
        file_info: Dict[str, Any],
        metadata: Dict[str, Any],
        chat_history: List[Dict[str, Any]],
        title: str,
        summary_html: Optional[str],
    ) -> str:
        def esc(s: Any) -> str:
            try:
                import html
                return html.escape(str(s))
            except Exception:
                return str(s)

        html_out = f"""<!DOCTYPE html>
<html lang=\"en\">
<head>
  <meta charset=\"UTF-8\" />
  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\" />
  <title>{esc(title)}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #f5f5f5; color: #222; }}
    .container {{ max-width: 1100px; margin: 24px auto; background: #fff; border-radius: 12px; padding: 24px; }}
    h1 {{ margin: 0 0 16px; }}
    h2 {{ margin: 24px 0 12px; }}
    .msg {{ border: 1px solid #e5e5e5; border-radius: 10px; padding: 16px; margin: 12px 0; }}
    .role {{ font-weight: 600; margin-bottom: 8px; }}
    pre {{ background: #111; color: #eee; padding: 12px; border-radius: 8px; overflow-x: auto; }}
    img {{ max-width: 100%; border-radius: 8px; border: 1px solid #e5e5e5; }}
    .meta {{ color: #666; font-size: 12px; }}
  </style>
</head>
<body>
  <div class=\"container\">
    <h1>{esc(title)}</h1>
"""

        # File info (minimal)
        if file_info:
            html_out += "<div class=\"meta\">"
            if file_info.get('filename'):
                html_out += f"<div><b>File</b>: {esc(file_info.get('filename'))}</div>"
            if file_info.get('file_type'):
                html_out += f"<div><b>Type</b>: {esc(file_info.get('file_type'))}</div>"
            html_out += "</div>"

        if summary_html:
            html_out += "<h2>Summary</h2>"
            html_out += f"<div class=\"msg\">{summary_html}</div>"

        html_out += "<h2>Conversation</h2>"

        for entry in chat_history:
            user_text = entry.get('user', '')
            answer_text = entry.get('answer', '')
            html_out += "<div class=\"msg\">"
            html_out += f"<div class=\"role\">User</div><div>{esc(user_text)}</div>"
            html_out += f"<div class=\"role\" style=\"margin-top:12px\">Assistant</div><pre>{esc(answer_text)}</pre>"

            charts = entry.get('charts') or []
            for c in charts:
                b64 = c.get('png_base64')
                if not b64:
                    continue
                caption = c.get('title') or c.get('type') or 'Chart'
                html_out += f"<div class=\"role\" style=\"margin-top:12px\">{esc(caption)}</div>"
                html_out += f"<img alt=\"{esc(caption)}\" src=\"data:image/png;base64,{b64}\" />"

            html_out += "</div>"

        html_out += """
  </div>
</body>
</html>
"""
        return html_out

    def _build_html(
        self,
        file_info: Dict[str, Any],
        metadata: Dict[str, Any],
        analysis_results: List[Dict[str, Any]],
        charts: List[Dict[str, Any]],
        title: str
    ) -> str:
        """Build complete HTML report content."""

        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title}</title>
    <style>
        * {{
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Oxygen, Ubuntu, sans-serif;
            line-height: 1.6;
            color: #333;
            background: #f5f5f5;
            padding: 20px;
        }}
        .container {{
            max-width: 1200px;
            margin: 0 auto;
            background: white;
            border-radius: 12px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            padding: 30px;
        }}
        h1 {{
            color: #2c3e50;
            border-bottom: 3px solid #3498db;
            padding-bottom: 15px;
            margin-bottom: 25px;
        }}
        h2 {{
            color: #34495e;
            margin: 30px 0 15px;
            padding-bottom: 10px;
            border-bottom: 2px solid #ecf0f1;
        }}
        h3 {{
            color: #7f8c8d;
            margin: 20px 0 10px;
        }}
        .section {{
            margin-bottom: 30px;
        }}
        .info-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
            gap: 15px;
            margin: 15px 0;
        }}
        .info-card {{
            background: #f8f9fa;
            padding: 15px;
            border-radius: 8px;
            border-left: 4px solid #3498db;
        }}
        .info-card strong {{
            color: #2c3e50;
        }}
        table {{
            width: 100%;
            border-collapse: collapse;
            margin: 15px 0;
            font-size: 14px;
        }}
        th, td {{
            padding: 12px;
            text-align: left;
            border-bottom: 1px solid #ddd;
        }}
        th {{
            background: #3498db;
            color: white;
            font-weight: 600;
        }}
        tr:hover {{
            background: #f5f5f5;
        }}
        .chart-container {{
            margin: 20px 0;
            padding: 20px;
            background: #fafafa;
            border-radius: 8px;
            border: 1px solid #e0e0e0;
        }}
        .chart-wrapper {{
            position: relative;
            height: 400px;
            margin: 15px 0;
        }}
        .analysis-item {{
            background: #fff;
            border: 1px solid #e0e0e0;
            border-radius: 8px;
            padding: 20px;
            margin: 15px 0;
        }}
        .analysis-item h4 {{
            color: #2980b9;
            margin-bottom: 10px;
        }}
        .tag {{
            display: inline-block;
            padding: 3px 10px;
            border-radius: 20px;
            font-size: 12px;
            margin: 2px;
        }}
        .tag-numeric {{
            background: #e8f4fd;
            color: #2980b9;
        }}
        .tag-categorical {{
            background: #e8f8e8;
            color: #27ae60;
        }}
        .tag-datetime {{
            background: #fdf2e8;
            color: #e67e22;
        }}
        .warning {{
            background: #fff3cd;
            border: 1px solid #ffc107;
            color: #856404;
            padding: 10px 15px;
            border-radius: 5px;
            margin: 10px 0;
        }}
        .stat-box {{
            display: inline-block;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 15px 25px;
            border-radius: 10px;
            margin: 10px;
            text-align: center;
        }}
        .stat-box .value {{
            font-size: 24px;
            font-weight: bold;
        }}
        .stat-box .label {{
            font-size: 12px;
            opacity: 0.9;
        }}
        .timestamp {{
            color: #95a5a6;
            font-size: 14px;
            text-align: right;
            margin-top: 30px;
        }}
        pre {{
            background: #2c3e50;
            color: #ecf0f1;
            padding: 15px;
            border-radius: 5px;
            overflow-x: auto;
            font-size: 13px;
        }}
        code {{
            font-family: 'Consolas', 'Monaco', monospace;
        }}
    </style>
</head>
<body>
    <div class="container">
        <h1>{title}</h1>
"""

        # File Information Section
        html += self._render_file_info(file_info)

        # Metadata Section
        html += self._render_metadata(metadata)

        # Analysis Results Section
        if analysis_results:
            html += self._render_analysis_results(analysis_results)

        # Charts Section
        if charts:
            html += self._render_charts(charts)

        # Footer
        html += f"""
        <p class="timestamp">
            Generated on {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        </p>
    </div>
</body>
</html>
"""
        return html

    def _render_file_info(self, file_info: Dict[str, Any]) -> str:
        """Render file information section."""
        html = """
        <div class="section">
            <h2>File Information</h2>
            <div class="info-grid">
"""
        for key, value in file_info.items():
            display_key = key.replace('_', ' ').title()
            html += f"""
                <div class="info-card">
                    <strong>{display_key}:</strong> {value}
                </div>
"""
        html += """
            </div>
        </div>
"""
        return html

    def _render_metadata(self, metadata: Dict[str, Any]) -> str:
        """Render metadata/columns section."""
        html = """
        <div class="section">
            <h2>Data Structure</h2>
"""
        # Get columns info
        columns = metadata.get('data', {}).get('columns', [])

        if columns:
            html += """
            <h3>Columns Overview</h3>
            <table>
                <thead>
                    <tr>
                        <th>Column Name</th>
                        <th>Data Type</th>
                        <th>Null Count</th>
                        <th>Unique Count</th>
                        <th>Examples</th>
                    </tr>
                </thead>
                <tbody>
"""
            for col in columns:
                col_type = col.get('type', 'unknown')
                tag_class = 'tag-numeric' if col.get('stats', {}).get('is_numeric') else (
                    'tag-datetime' if col.get('stats', {}).get('is_temporal') else 'tag-categorical'
                )

                examples = col.get('examples', [])
                examples_str = ', '.join(str(e) for e in examples[:3]) if examples else 'N/A'

                stats = col.get('stats', {})

                html += f"""
                    <tr>
                        <td>{col.get('name', 'N/A')}</td>
                        <td><span class="tag {tag_class}">{col_type}</span></td>
                        <td>{stats.get('null_count', 'N/A')}</td>
                        <td>{stats.get('unique_count', 'N/A')}</td>
                        <td style="font-size: 12px;">{examples_str}</td>
                    </tr>
"""
            html += """
                </tbody>
            </table>
"""

        # Add summary statistics if available
        numeric_cols = [c for c in columns if c.get('stats', {}).get('is_numeric')]
        if numeric_cols:
            html += """
            <h3>Numeric Column Statistics</h3>
            <div class="info-grid">
"""
            for col in numeric_cols[:6]:  # Limit to 6 columns for readability
                stats = col.get('stats', {})
                if 'mean' in stats:
                    html += f"""
                <div class="stat-box">
                    <div class="value">{stats.get('mean', 0):.2f}</div>
                    <div class="label">{col.get('name', 'Column')} (mean)</div>
                </div>
"""
            html += """
            </div>
"""

        html += """
        </div>
"""
        return html

    def _render_analysis_results(self, analysis_results: List[Dict[str, Any]]) -> str:
        """Render analysis results section."""
        html = """
        <div class="section">
            <h2>Analysis Results</h2>
"""
        for i, result in enumerate(analysis_results, 1):
            question = result.get('question', 'Analysis')
            code = result.get('code', '')
            output = result.get('output', '')

            html += f"""
            <div class="analysis-item">
                <h4>Analysis {i}: {question}</h4>
"""
            if code:
                html += f"""
                <h5>Code:</h5>
                <pre><code>{code}</code></pre>
"""
            if output:
                html += f"""
                <h5>Result:</h5>
                <pre><code>{output}</code></pre>
"""
            html += """
            </div>
"""
        html += """
        </div>
"""
        return html

    def _render_charts(self, charts: List[Dict[str, Any]]) -> str:
        """Render charts section."""
        html = """
        <div class="section">
            <h2>Visualizations</h2>
"""
        for i, chart in enumerate(charts, 1):
            chart_html = chart.get('chart_html', '')
            chart_type = chart.get('chart_type', 'chart')
            title = chart.get('title', f'Chart {i}')

            html += f"""
            <div class="chart-container">
                <h3>{title} ({chart_type})</h3>
                <div class="chart-wrapper">
                    {chart_html}
                </div>
            </div>
"""
        html += """
        </div>
"""
        return html


# Global report generator instance
_report_generator: Optional[ReportGenerator] = None


def get_report_generator(output_dir: str = None) -> ReportGenerator:
    """Get or create the global report generator instance."""
    global _report_generator
    if _report_generator is None:
        _report_generator = ReportGenerator(output_dir)
    return _report_generator


def generate_report(
    file_info: Dict[str, Any],
    metadata: Dict[str, Any],
    analysis_results: List[Dict[str, Any]] = None,
    charts: List[Dict[str, Any]] = None,
    title: str = "Data Analysis Report"
) -> Dict[str, Any]:
    """
    Generate an HTML analysis report.

    Args:
        file_info: Information about the uploaded file
        metadata: File metadata
        analysis_results: List of analysis results
        charts: List of charts to include
        title: Report title

    Returns:
        Dict with report information
    """
    generator = get_report_generator()
    return generator.generate_report(
        file_info=file_info,
        metadata=metadata,
        analysis_results=analysis_results,
        charts=charts,
        title=title
    )


def generate_chat_report(
    file_info: Dict[str, Any],
    metadata: Dict[str, Any],
    chat_history: List[Dict[str, Any]],
    title: str = "Data Analysis Report",
    summary_html: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate an HTML report from chat history (with embedded base64 images)."""
    generator = get_report_generator()
    return generator.generate_chat_report(
        file_info=file_info,
        metadata=metadata,
        chat_history=chat_history,
        title=title,
        summary_html=summary_html,
    )
