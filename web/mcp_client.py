"""Async MCP client – wraps pandas-mcp-server tool calls via MCP protocol.

The web backend should NOT import core.* directly; instead it calls these
async helpers, which delegate to the MCP server running as a subprocess.
"""
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# Absolute path to the server entry-point
_SERVER_SCRIPT = Path(__file__).parent.parent / "pandas-mcp-server" / "server.py"

# Singleton client / context – lifecycle is managed by FastAPI lifespan
_client = None
_client_ctx = None


async def startup(charts_dir: str) -> None:
    """Start the MCP server subprocess and open a persistent connection.

    Called once during FastAPI application startup (lifespan).

    Args:
        charts_dir: Absolute path where chart HTML files should be saved.
                    Passed to the server via PANDAS_MCP_CHARTS_DIR env var so
                    FastAPI's /charts static-file mount can serve them.
    """
    global _client, _client_ctx

    from fastmcp import Client
    from fastmcp.client.transports import PythonStdioTransport

    # Forward the full current environment + override the charts directory
    env: Dict[str, str] = {k: v for k, v in os.environ.items()}
    env["PANDAS_MCP_CHARTS_DIR"] = charts_dir

    transport = PythonStdioTransport(
        script_path=_SERVER_SCRIPT,
        python_cmd=sys.executable,
        env=env,
        cwd=str(_SERVER_SCRIPT.parent),
    )

    _client_ctx = Client(transport)
    _client = await _client_ctx.__aenter__()
    logger.info(
        "MCP client connected to pandas-mcp-server "
        f"(script={_SERVER_SCRIPT}, charts_dir={charts_dir}, python_cmd={sys.executable})"
    )


async def shutdown() -> None:
    """Close the MCP client connection and stop the server subprocess.

    Called once during FastAPI application shutdown (lifespan).
    """
    global _client, _client_ctx
    if _client_ctx is not None:
        try:
            await _client_ctx.__aexit__(None, None, None)
        except Exception as exc:
            logger.warning(f"MCP client shutdown error (ignored): {exc}")
        finally:
            _client = None
            _client_ctx = None
            logger.info("MCP client disconnected")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _require_client():
    if _client is None:
        raise RuntimeError(
            "MCP client is not initialised. "
            "Ensure startup() is called during FastAPI lifespan."
        )
    return _client


async def _call(tool: str, args: Dict[str, Any]) -> Any:
    """Call a tool on the MCP server and return its native Python value."""
    result = await _require_client().call_tool(tool, args)

    # fastmcp 3.x: result.data holds the already-deserialized return value
    if result.data is not None:
        return result.data

    # Fallback: parse JSON from the first text content block
    if result.content:
        text = getattr(result.content[0], "text", None)
        if text:
            try:
                return json.loads(text)
            except Exception:
                return text

    return {}


# ---------------------------------------------------------------------------
# Public API – mirrors the three core tools exposed by the MCP server
# ---------------------------------------------------------------------------

async def read_metadata(file_path: str) -> Dict[str, Any]:
    """Call read_metadata_tool on the MCP server."""
    return await _call("read_metadata_tool", {"file_path": file_path})


async def run_pandas_code(code: str) -> Dict[str, Any]:
    """Call run_pandas_code_tool on the MCP server."""
    return await _call("run_pandas_code_tool", {"code": code})


async def generate_chartjs(
    data: Dict[str, Any],
    chart_types: Optional[List[str]] = None,
    title: str = "Data Visualization",
    request_params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Call generate_chartjs_tool on the MCP server."""
    args: Dict[str, Any] = {"data": data, "title": title}
    if chart_types is not None:
        args["chart_types"] = chart_types
    if request_params is not None:
        args["request_params"] = request_params
    return await _call("generate_chartjs_tool", args)


async def generate_chart_png(
    data: Dict[str, Any],
    chart_types: Optional[List[str]] = None,
    title: str = "Data Visualization",
    request_params: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Call generate_chart_png_tool on the MCP server."""
    args: Dict[str, Any] = {"data": data, "title": title}
    if chart_types is not None:
        args["chart_types"] = chart_types
    if request_params is not None:
        args["request_params"] = request_params
    return await _call("generate_chart_png_tool", args)
