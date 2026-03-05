"""Shared filesystem paths for the web service.

This module is intentionally imported early so it can:
- ensure required directories exist
- set env vars that pandas-mcp-server reads at import time (e.g. charts output dir)
"""

import os

BASE_DIR = os.path.dirname(__file__)

UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
REPORTS_DIR = os.path.join(BASE_DIR, "reports")
CHARTS_DIR = os.path.join(BASE_DIR, "charts")

os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(REPORTS_DIR, exist_ok=True)
os.makedirs(CHARTS_DIR, exist_ok=True)

# Make sure pandas-mcp-server writes chart outputs into web/charts (served by FastAPI /charts mount).
# Must be set before importing core.config/core.visualization.
os.environ.setdefault("PANDAS_MCP_CHARTS_DIR", CHARTS_DIR)
