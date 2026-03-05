"""API routes for pandas-mcp-web service."""
import os
import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, UploadFile, File, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from web.paths import UPLOAD_DIR

from web.upload import (
    save_uploaded_file,
    delete_file,
    list_uploaded_files,
    get_file_size,
)
from web.azure_llm import (
    generate_suggestions,
    get_azure_client,
    plan_question,
    build_pandas_code_from_plan,
    decide_chart_axes,
    summarize_chat_history_to_html,
    classify_question,
    generate_chat_response,
)
from web.report_generator import generate_report, generate_chat_report

from web import mcp_client  # MCP protocol client – calls pandas-mcp-server tools

logger = logging.getLogger(__name__)


def _is_number_type(type_name: Any) -> bool:
    if type_name is None:
        return False
    t = str(type_name).lower()
    return any(k in t for k in ["int", "float", "double", "number", "numeric", "decimal"])


def _metadata_to_chart_input(
    metadata: Dict[str, Any],
    *,
    sheet_name: Optional[str] = None,
    sheet_index: Optional[int] = None,
) -> Dict[str, Any]:
    """Convert read_metadata() output into generate_chartjs() input.

    generate_chartjs expects: {"columns": [{"name": str, "type": "string"|"number", "examples": [...]}, ...]}
    """
    if not isinstance(metadata, dict):
        return {"columns": []}

    file_info = metadata.get("file_info") or {}
    data = metadata.get("data") or {}
    file_type = (file_info.get("type") or "").lower()

    columns_meta: List[Dict[str, Any]] = []

    if file_type == "excel":
        sheets = data.get("sheets") or []
        selected_sheet = None
        if sheet_name is not None:
            for s in sheets:
                if s.get("name") == sheet_name:
                    selected_sheet = s
                    break
        elif sheet_index is not None:
            try:
                selected_sheet = sheets[int(sheet_index)]
            except Exception:
                selected_sheet = None
        if selected_sheet is None and sheets:
            selected_sheet = sheets[0]

        if selected_sheet:
            columns_meta = selected_sheet.get("columns") or []
    else:
        # csv
        columns_meta = data.get("columns") or []

    columns: List[Dict[str, Any]] = []
    for c in columns_meta:
        name = c.get("name")
        if not name:
            continue
        examples = c.get("examples") or []
        if not isinstance(examples, list):
            examples = [examples]
        examples = [e for e in examples if e is not None]

        col_type = "number" if _is_number_type(c.get("type")) else "string"
        if col_type == "string":
            examples = [str(e) for e in examples]
        else:
            # Best-effort numeric coercion; keep original if cannot parse
            coerced: List[Any] = []
            for e in examples:
                try:
                    coerced.append(float(e))
                except Exception:
                    coerced.append(e)
            examples = coerced

        columns.append({
            "name": str(name),
            "type": col_type,
            "examples": examples,
        })

    return {"columns": columns}


def _normalize_chart_request_params(params: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """core.visualization expects parse_qs-like dict values (lists)."""
    if not params:
        return None
    normalized: Dict[str, Any] = {}
    for k, v in params.items():
        if isinstance(v, list):
            normalized[k] = v
        else:
            normalized[k] = [str(v)]
    return normalized


def _build_read_all_code(file_path: str, is_excel: bool,
                         sheet_name: Optional[str], sheet_index: Optional[int]) -> str:
    """Generate pandas code that reads the full file and returns df.to_dict(orient='list')."""
    fp = file_path.replace('"', '\\"')
    if is_excel:
        if sheet_name is not None:
            sheet_arg = f'sheet_name="{sheet_name}"'
        elif sheet_index is not None:
            sheet_arg = f'sheet_name={int(sheet_index)}'
        else:
            sheet_arg = 'sheet_name=0'
        read_stmt = f'pd.read_excel(file_path, {sheet_arg})'
    else:
        read_stmt = 'pd.read_csv(file_path)'
    return f'file_path = r"{fp}"\nimport pandas as pd\ndf = {read_stmt}\nresult = df.to_dict(orient="list")'


def _list_data_to_chart_input(result: Any, columns_meta: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Convert df.to_dict(orient='list') result to generate_chartjs column format.

    result  : {col_name: [v1, v2, ...], ...}
    columns_meta: list of column dicts from metadata (provides type info)
    """
    if not result or not isinstance(result, dict):
        return {"columns": []}
    type_map = {c.get("name", ""): c.get("type", "") for c in (columns_meta or [])}
    columns: List[Dict[str, Any]] = []
    for col_name, values in result.items():
        if not isinstance(values, list):
            continue
        col_type = "number" if _is_number_type(type_map.get(col_name)) else "string"
        if col_type == "number":
            coerced: List[Any] = []
            for v in values:
                try:
                    coerced.append(float(v))
                except (TypeError, ValueError):
                    coerced.append(0.0)
            columns.append({"name": str(col_name), "type": "number", "examples": coerced})
        else:
            columns.append({"name": str(col_name), "type": "string",
                            "examples": [str(v) if v is not None else "" for v in values]})
    return {"columns": columns}


def _metadata_to_report_metadata(
    metadata: Dict[str, Any],
    *,
    sheet_name: Optional[str] = None,
    sheet_index: Optional[int] = None,
) -> Dict[str, Any]:
    """Convert Excel metadata to a single-sheet shape expected by report_generator.

    report_generator expects metadata['data']['columns'], while Excel metadata is under metadata['data']['sheets'].
    """
    if not isinstance(metadata, dict):
        return {}

    file_info = metadata.get("file_info") or {}
    data = metadata.get("data") or {}
    file_type = (file_info.get("type") or "").lower()
    if file_type != "excel":
        return metadata

    sheets = data.get("sheets") or []
    selected_sheet = None

    if sheet_name is not None:
        for s in sheets:
            if s.get("name") == sheet_name:
                selected_sheet = s
                break
    elif sheet_index is not None:
        try:
            selected_sheet = sheets[int(sheet_index)]
        except Exception:
            selected_sheet = None

    if selected_sheet is None and sheets:
        selected_sheet = sheets[0]

    if not selected_sheet:
        return metadata

    new_file_info = dict(file_info)
    new_file_info["selected_sheet"] = selected_sheet.get("name")

    return {
        **metadata,
        "file_info": new_file_info,
        "data": {
            "rows": selected_sheet.get("rows"),
            "columns": selected_sheet.get("columns") or [],
        },
    }


def _query_result_to_chart_input(result: Any) -> Optional[Dict[str, Any]]:
    """Convert a query result dict to the column format expected by generate_chartjs().

    Handles two shapes produced by build_pandas_code_from_plan:
      - Flat   {label: scalar}            → (string labels col) + (number values col)
      - Nested {col_name: {row: value}}   → (string row-index col) + (number data cols)
    """
    if not result or not isinstance(result, dict):
        return None

    keys = list(result.keys())
    if not keys:
        return None

    # Flat {label: scalar}  (value_counts, groupby agg, ratio stats …)
    is_flat = all(
        result[k] is None or not isinstance(result[k], dict)
        for k in keys
    )
    if is_flat:
        labels = [str(k) for k in keys]
        values: List[Any] = []
        for k in keys:
            v = result[k]
            try:
                values.append(float(v) if v is not None else 0.0)
            except (TypeError, ValueError):
                values.append(0.0)
        return {
            "columns": [
                {"name": "Category", "type": "string", "examples": labels},
                {"name": "Value",    "type": "number", "examples": values},
            ]
        }

    # Nested {col: {row: value}}  (DataFrame.to_dict(), correlation …)
    col_names = [str(k) for k in keys]
    row_order: List[Any] = []
    seen: set = set()
    for k in keys:
        if isinstance(result[k], dict):
            for r in result[k].keys():
                if r not in seen:
                    seen.add(r)
                    row_order.append(r)

    columns: List[Dict[str, Any]] = [
        {"name": "Category", "type": "string", "examples": [str(r) for r in row_order]}
    ]
    for k, col_name in zip(keys, col_names):
        col_data = result[k]
        col_values: List[Any] = []
        if isinstance(col_data, dict):
            for r in row_order:
                v = col_data.get(r)
                try:
                    col_values.append(float(v) if v is not None else 0.0)
                except (TypeError, ValueError):
                    col_values.append(0.0)
        else:
            col_values = [0.0] * len(row_order)
        columns.append({"name": col_name, "type": "number", "examples": col_values})

    return {"columns": columns}


def _chart_html_iframe_from_path(html_path: str, *, title: str = "Chart") -> str:
    filename = os.path.basename(html_path) if html_path else ""
    if not filename:
        return ""
    src = f"/charts/{filename}"
    safe_title = (title or "Chart").replace('"', "&quot;")
    return (
        f'<iframe src="{src}" title="{safe_title}" '
        'style="width:100%;height:420px;border:0;border-radius:8px;background:#fff;" '
        'loading="lazy"></iframe>'
    )

# Router for API endpoints
api_router = APIRouter(prefix="/api", tags=["API"])

# In-memory file registry (in production, use a database)
file_registry: Dict[str, Dict[str, Any]] = {}


def _should_auto_visualize(plan: Dict[str, Any], chart_input: Optional[Dict[str, Any]]) -> bool:
    """Return True when the orchestrator should auto-generate a PNG chart."""
    if not chart_input:
        return False
    intent = (plan or {}).get("intent") or ""
    chart_axes = (plan or {}).get("chart_axes") or {}
    # Intents that naturally map to a chart
    if intent in ("xy_data", "groupby_agg", "value_counts"):
        return True
    # LLM explicitly chose x/y axes → user asked for a visualisation
    if chart_axes.get("x") and chart_axes.get("y"):
        return True
    return False


def _chart_type_and_params(
    plan: Dict[str, Any],
    chart_input: Dict[str, Any],
) -> tuple:
    """Return (chart_type_str, request_params_dict) for auto-visualisation."""
    intent = (plan or {}).get("intent") or ""
    chart_axes = (plan or {}).get("chart_axes") or {}

    cols = chart_input.get("columns") or []
    str_cols = [c["name"] for c in cols if c.get("type") == "string" and c.get("name")]
    num_cols = [c["name"] for c in cols if c.get("type") == "number" and c.get("name")]

    if intent == "xy_data" or (chart_axes.get("x") and chart_axes.get("y")):
        x = str_cols[0] if str_cols else (num_cols[0] if len(num_cols) >= 2 else None)
        y = num_cols[-1] if num_cols else None
        params: Dict[str, Any] = {}
        if x:
            params["x_column"] = x
        if y:
            params["y_column"] = y
        return ("line", params)

    return ("bar", {})


def _format_chat_answer(output_data: Any) -> str:
    if output_data is None:
        return "(no result)"
    if isinstance(output_data, (str, int, float, bool)):
        return str(output_data)
    try:
        import json
        return json.dumps(output_data, ensure_ascii=False, indent=2)
    except Exception:
        return str(output_data)


def _public_chat_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    """Return a frontend-friendly chat message without bulky internals."""
    charts = entry.get("charts") or []
    public_charts: List[Dict[str, Any]] = []
    for c in charts:
        if not isinstance(c, dict):
            continue
        public_charts.append({
            "type": c.get("type"),
            "title": c.get("title"),
            "png_url": c.get("png_url"),
        })

    return {
        "message_id": entry.get("message_id"),
        "user": entry.get("user"),
        "answer": entry.get("answer"),
        "ts": entry.get("ts"),
        "can_visualize": bool(entry.get("chart_input")),
        "charts": public_charts,
    }


def _get_public_chat_history(file_info: Dict[str, Any]) -> List[Dict[str, Any]]:
    history = file_info.get("chat_history") or []
    public: List[Dict[str, Any]] = []
    for entry in history:
        if isinstance(entry, dict):
            public.append(_public_chat_entry(entry))
    return public


# Request/Response models
class QueryRequest(BaseModel):
    """Request model for query endpoint."""
    question: str
    # Optional Excel sheet selection (only relevant for .xlsx/.xls)
    sheet_name: Optional[str] = None
    sheet_index: Optional[int] = None


class ChartRequest(BaseModel):
    """Request model for chart generation."""
    chart_types: List[str]
    title: str = "Data Visualization"
    request_params: Optional[Dict[str, Any]] = None
    sheet_name: Optional[str] = None
    sheet_index: Optional[int] = None


class ChartQueryRequest(BaseModel):
    """Request model for natural-language chart generation."""
    question: str
    chart_types: List[str] = ["bar"]
    title: str = "Data Visualization"
    sheet_name: Optional[str] = None
    sheet_index: Optional[int] = None


class ReportRequest(BaseModel):
    """Request model for report generation."""
    title: str = "Data Analysis Report"
    include_charts: bool = True
    analysis_questions: Optional[List[str]] = None
    sheet_name: Optional[str] = None
    sheet_index: Optional[int] = None


class ChatMessageRequest(BaseModel):
    """Chat request model."""
    message: str
    sheet_name: Optional[str] = None
    sheet_index: Optional[int] = None


class ChatChartRequest(BaseModel):
    """Request model for generating a chart from a previous chat result."""
    message_id: str
    chart_types: List[str] = ["bar"]
    title: str = "Data Visualization"
    request_params: Optional[Dict[str, Any]] = None


class ChatReportRequest(BaseModel):
    """Request model for generating a report from chat history."""
    title: str = "Data Analysis Report"


class AnalysisResult(BaseModel):
    """Model for analysis result."""
    question: str
    code: str
    output: Any
    error: Optional[str] = None


# File registry management
def register_file(file_id: str, file_path: str, filename: str, file_type: str) -> None:
    """Register an uploaded file in the registry."""
    file_registry[file_id] = {
        "file_path": file_path,
        "filename": filename,
        "file_type": file_type,
        "metadata": None,
        "chat_history": [],
    }
    logger.info(f"File registered: {file_id} -> {filename}")


def get_file_info(file_id: str) -> Optional[Dict[str, Any]]:
    """Get file info from registry."""
    return file_registry.get(file_id)


def update_file_metadata(file_id: str, metadata: Dict[str, Any]) -> None:
    """Update file metadata in registry."""
    if file_id in file_registry:
        file_registry[file_id]["metadata"] = metadata


# API Endpoints

@api_router.get("/files")
async def list_files():
    """List all uploaded files."""
    files = list_uploaded_files(UPLOAD_DIR)

    # Add registry info
    for file_info in files:
        file_id = file_info["file_id"]
        registry_info = get_file_info(file_id)
        if registry_info:
            file_info["filename"] = registry_info.get("filename", file_info["filename"])
            file_info["file_type"] = registry_info.get("file_type", file_info["extension"])

    return JSONResponse(content={"files": files})


@api_router.get("/chat-history/{file_id}")
async def get_chat_history(file_id: str):
    """Return the chat history for a file."""
    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    return JSONResponse(content={
        "history": _get_public_chat_history(file_info),
        "success": True,
    })


@api_router.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    """
    Upload a CSV or Excel file.

    Returns:
        file_id: Unique identifier for the uploaded file
        filename: Original filename
        size: File size in bytes
    """
    try:
        logger.info(f"Received file upload: {file.filename}")

        original_filename = file.filename or "uploaded_file"

        # Save file
        file_id, saved_path = save_uploaded_file(file, UPLOAD_DIR)

        # Register file
        extension = os.path.splitext(original_filename)[1].lower()
        register_file(file_id, saved_path, original_filename, extension)

        return JSONResponse(content={
            "file_id": file_id,
            "filename": original_filename,
            "size": get_file_size(saved_path),
            "message": "File uploaded successfully"
        })

    except HTTPException as e:
        logger.error(f"File upload failed: {e.detail}")
        raise
    except Exception as e:
        logger.error(f"Unexpected error during file upload: {e}")
        raise HTTPException(status_code=500, detail=f"File upload failed: {str(e)}")


@api_router.get("/metadata/{file_id}")
async def get_metadata(file_id: str):
    """
    Get metadata for an uploaded file.

    Returns:
        File metadata including columns, types, and statistics
    """
    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    file_path = file_info["file_path"]

    try:
        # Check if metadata is cached
        if file_info.get("metadata"):
            return JSONResponse(content=file_info["metadata"])

        # Read metadata via MCP server
        metadata = await mcp_client.read_metadata(file_path)

        if metadata.get("status") == "ERROR":
            raise HTTPException(
                status_code=400,
                detail=metadata.get("message", "Failed to read file metadata")
            )

        # Cache metadata
        update_file_metadata(file_id, metadata)

        # Generate suggestions if LLM is available
        azure_client = get_azure_client()
        suggestions = []
        if azure_client.is_available():
            try:
                file_type = "excel" if file_info["file_type"] in ['.xlsx', '.xls'] else "csv"
                suggestions = generate_suggestions(metadata, file_type)
            except Exception as e:
                logger.warning(f"Failed to generate suggestions: {e}")

        response: Dict[str, Any] = {"metadata": metadata}
        if suggestions:
            response["suggestions"] = suggestions

        return JSONResponse(content=response)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Failed to read metadata: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to read metadata: {str(e)}")


@api_router.post("/query/{file_id}")
async def query_file(file_id: str, request: QueryRequest):
    """
    Query a file using natural language.

    The question is converted to pandas code using Azure OpenAI (if configured)
    or using default heuristics, then executed.

    Returns:
        Analysis result with code and output
    """
    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    file_path = file_info["file_path"]
    file_type = file_info["file_type"]

    try:
        # Get metadata for context
        metadata = file_info.get("metadata")
        if not metadata:
            metadata = await mcp_client.read_metadata(file_path)
            update_file_metadata(file_id, metadata)

        is_excel = file_type in ['.xlsx', '.xls']
        llm_file_type = "excel" if is_excel else "csv"

        # LLM: generate a plan (JSON), not pandas code
        plan = plan_question(request.question, metadata, file_type=llm_file_type)

        # Allow explicit sheet override from user request
        if is_excel and (request.sheet_name is not None or request.sheet_index is not None):
            plan = dict(plan or {})
            if request.sheet_name is not None:
                plan["sheet"] = {"name": request.sheet_name}
            else:
                plan["sheet"] = {"index": request.sheet_index}

        pandas_code = build_pandas_code_from_plan(plan, llm_file_type)

        # Backend: deterministically generate pandas code from plan
        pandas_code = build_pandas_code_from_plan(plan, llm_file_type)

        # Prepare code with file_path variable
        full_code = f"""file_path = r"{file_path}"
{pandas_code}"""

        logger.info(f"Calling MCP run_pandas_code_tool for query: {request.question}")
        logger.debug(f"Generated code: {full_code}")

        # Execute pandas code via MCP server
        result = await mcp_client.run_pandas_code(full_code)

        if result.get("isError"):
            return JSONResponse(content={
                "question": request.question,
                "code": pandas_code,
                "plan": plan,
                "error": result.get("message", "Unknown error"),
                "traceback": result.get("traceback")
            })

        # Extract result content
        output = result.get("content", [])
        output_data = output[0] if output else None

        return JSONResponse(content={
            "question": request.question,
            "code": pandas_code,
            "plan": plan,
            "output": output_data,
            "success": True
        })

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Query execution failed: {e}")
        raise HTTPException(status_code=500, detail=f"Query execution failed: {str(e)}")


@api_router.post("/chat/{file_id}")
async def chat(file_id: str, request: ChatMessageRequest):
    """Orchestrated chat endpoint.

    Flow:
      1. Classify whether the question needs data from the uploaded file.
      2a. [no data needed] → LLM answers directly, no MCP calls.
      2b. [data needed]   → Plan → generate pandas code → execute via MCP.
      3. If the result is chartable and the question suggests visualisation,
         auto-generate a PNG via MCP.
      4. LLM formulates a natural-language Chinese reply from data + chart.
      5. Return answer + optional chart + updated history.
    """
    import time

    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    file_path = file_info["file_path"]
    file_type = file_info["file_type"]
    message_id = str(int(time.time() * 1000))
    pub_history = _get_public_chat_history(file_info)

    try:
        # ------------------------------------------------------------------ #
        # Step 1 – classify: does this question need data?                    #
        # ------------------------------------------------------------------ #
        classification = classify_question(request.message, pub_history)
        needs_data: bool = classification.get("needs_data", True)
        logger.info(f"classify_question → needs_data={needs_data}, reason={classification.get('reason','')}")

        # ------------------------------------------------------------------ #
        # Step 2a – no data needed: LLM answers directly                     #
        # ------------------------------------------------------------------ #
        if not needs_data:
            answer = generate_chat_response(
                request.message,
                data_result=None,
                chart_generated=False,
                chat_history=pub_history,
            )
            entry: Dict[str, Any] = {
                "message_id": message_id,
                "user": request.message,
                "plan": None,
                "code": None,
                "output": None,
                "answer": answer,
                "chart_input": None,
                "charts": [],
                "ts": int(time.time()),
            }
            file_info.setdefault("chat_history", []).append(entry)
            return JSONResponse(content={
                "message_id": message_id,
                "answer": answer,
                "output": None,
                "can_visualize": False,
                "chart": None,
                "chart_suggestion": None,
                "history": _get_public_chat_history(file_info),
                "success": True,
            })

        # ------------------------------------------------------------------ #
        # Step 2b – load metadata, plan, build code, execute via MCP         #
        # ------------------------------------------------------------------ #
        metadata = file_info.get("metadata")
        if not metadata:
            metadata = await mcp_client.read_metadata(file_path)
            update_file_metadata(file_id, metadata)

        is_excel = file_type in ['.xlsx', '.xls']
        llm_file_type = "excel" if is_excel else "csv"

        plan = plan_question(
            request.message,
            metadata,
            file_type=llm_file_type,
            chat_history=pub_history,
        )
        logger.info(f"plan intent={plan.get('intent')} sheet={plan.get('sheet')}")

        # Allow explicit sheet override from the request body
        if is_excel and (request.sheet_name is not None or request.sheet_index is not None):
            plan = dict(plan or {})
            if request.sheet_name is not None:
                plan["sheet"] = {"name": request.sheet_name}
            else:
                plan["sheet"] = {"index": request.sheet_index}

        pandas_code = build_pandas_code_from_plan(plan, llm_file_type)
        full_code = f'file_path = r"{file_path}"\n{pandas_code}'
        logger.debug(f"Generated code:\n{full_code}")

        mcp_result = await mcp_client.run_pandas_code(full_code)
        if mcp_result.get("isError"):
            raise HTTPException(status_code=400, detail=mcp_result.get("message", "Query failed"))

        raw_output = mcp_result.get("content", [])
        output_data = raw_output[0] if raw_output else None
        chart_input = _query_result_to_chart_input(output_data)

        # ------------------------------------------------------------------ #
        # Step 3 – auto-visualise when appropriate                            #
        # ------------------------------------------------------------------ #
        chart_entry: Optional[Dict[str, Any]] = None
        chart_suggestion: Optional[Dict[str, Any]] = None

        if chart_input:
            # Build chart_suggestion for the frontend (manual re-chart button)
            cols = chart_input.get("columns") or []
            num_cols = [c["name"] for c in cols if c.get("type") == "number" and c.get("name")]
            str_cols_names = [c["name"] for c in cols if c.get("type") == "string" and c.get("name")]
            if len(num_cols) >= 2:
                chart_suggestion = {
                    "chart_types": ["line"],
                    "request_params": {"x_column": num_cols[0], "y_column": num_cols[1]},
                }
            elif num_cols and str_cols_names:
                chart_suggestion = {"chart_types": ["bar"]}
            elif num_cols:
                chart_suggestion = {"chart_types": ["bar"]}

            # Auto-generate PNG if the question/intent warrants it
            if _should_auto_visualize(plan, chart_input):
                chart_type, req_params = _chart_type_and_params(plan, chart_input)
                chart_title = request.message[:60] or "Data Visualization"
                png_result = await mcp_client.generate_chart_png(
                    data=chart_input,
                    chart_types=[chart_type],
                    title=chart_title,
                    request_params=req_params or None,
                )
                if png_result.get("status") == "ERROR":
                    logger.warning(f"Auto-chart PNG error: {png_result.get('message')}")
                else:
                    charts_list = png_result.get("charts") or []
                    if charts_list:
                        first = charts_list[0]
                        png_path = first.get("png_path") or ""
                        png_filename = os.path.basename(png_path) if png_path else ""
                        png_url = f"/charts/{png_filename}" if png_filename else ""
                        chart_entry = {
                            "type": first.get("type"),
                            "title": chart_title,
                            "png_path": png_path,
                            "png_url": png_url,
                            "png_base64": first.get("png_base64"),
                        }
                        logger.info(f"Auto-chart generated: {png_url}")

        # ------------------------------------------------------------------ #
        # Step 4 – LLM generates a natural-language answer                   #
        # ------------------------------------------------------------------ #
        answer = generate_chat_response(
            request.message,
            data_result=output_data,
            chart_generated=chart_entry is not None,
            chat_history=pub_history,
        )

        # ------------------------------------------------------------------ #
        # Step 5 – persist and return                                         #
        # ------------------------------------------------------------------ #
        entry = {
            "message_id": message_id,
            "user": request.message,
            "plan": plan,
            "code": pandas_code,
            "output": output_data,
            "answer": answer,
            "chart_input": chart_input,
            "charts": [chart_entry] if chart_entry else [],
            "ts": int(time.time()),
        }
        file_info.setdefault("chat_history", []).append(entry)

        return JSONResponse(content={
            "message_id": message_id,
            "answer": answer,
            "output": output_data,
            "can_visualize": chart_input is not None,
            "chart": {
                "type": chart_entry["type"],
                "title": chart_entry["title"],
                "png_url": chart_entry["png_url"],
                "png_base64": chart_entry["png_base64"],
            } if chart_entry else None,
            "chart_suggestion": chart_suggestion,
            "history": _get_public_chat_history(file_info),
            "success": True,
        })

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Chat orchestration failed: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Chat failed: {str(e)}")


@api_router.post("/chat-chart/{file_id}")
async def chat_chart(file_id: str, request: ChatChartRequest):
    """Generate a PNG chart from stored chat result data (no re-query)."""

    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    history = file_info.get("chat_history") or []
    entry = next((m for m in history if str(m.get("message_id")) == str(request.message_id)), None)
    if not entry:
        raise HTTPException(status_code=404, detail=f"Chat message not found: {request.message_id}")

    chart_input = entry.get("chart_input")
    if not chart_input:
        raise HTTPException(status_code=400, detail="This message has no chartable data")

    # PNG tool expects plain scalar params (not parse_qs-style lists)
    png_params = request.request_params or {}

    chart_result = await mcp_client.generate_chart_png(
        data=chart_input,
        chart_types=request.chart_types,
        title=request.title,
        request_params=png_params,
    )

    if chart_result.get("status") == "ERROR":
        logger.error(f"/chat-chart PNG generation error: {chart_result}")
        raise HTTPException(status_code=400, detail=chart_result.get("message", "Failed to generate chart"))

    charts = chart_result.get("charts") or []
    if not charts:
        raise HTTPException(status_code=400, detail="Chart generation returned no charts")

    chart = charts[0]
    png_path = chart.get("png_path") or ""
    png_filename = os.path.basename(png_path) if png_path else ""
    png_url = f"/charts/{png_filename}" if png_filename else ""

    chart_entry = {
        "type": chart.get("type"),
        "title": request.title,
        "png_path": png_path,
        "png_url": png_url,
        "png_base64": chart.get("png_base64"),
    }
    entry.setdefault("charts", []).append(chart_entry)

    return JSONResponse(content={
        "chart": {
            "type": chart_entry["type"],
            "title": chart_entry["title"],
            "png_url": chart_entry["png_url"],
            "png_base64": chart_entry["png_base64"],
        },
        "history": _get_public_chat_history(file_info),
        "success": True,
    })


@api_router.post("/chart/{file_id}")
async def generate_chart(file_id: str, request: ChartRequest):
    """
    Generate a chart from file data.

    Returns:
        Chart HTML and file path
    """
    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    file_path = file_info["file_path"]
    file_type = file_info["file_type"]
    metadata = file_info.get("metadata")

    if not metadata:
        metadata = await mcp_client.read_metadata(file_path)
        update_file_metadata(file_id, metadata)

    try:
        is_excel = file_type in [".xlsx", ".xls"]

        # Read the FULL file data (not just the 3-sample metadata examples)
        read_code = _build_read_all_code(
            file_path, is_excel,
            request.sheet_name, request.sheet_index,
        )
        run_result = await mcp_client.run_pandas_code(read_code)
        if run_result.get("isError"):
            raise HTTPException(status_code=400, detail=run_result.get("message", "Failed to read file"))

        raw_data = (run_result.get("content") or [None])[0]

        # Determine column type-map from metadata for proper numeric detection
        meta_data = (metadata.get("data") or {})
        if is_excel:
            sheets = meta_data.get("sheets") or []
            selected: Optional[Dict] = None
            if request.sheet_name:
                selected = next((s for s in sheets if s.get("name") == request.sheet_name), None)
            elif request.sheet_index is not None:
                try:
                    selected = sheets[int(request.sheet_index)]
                except Exception:
                    pass
            columns_meta = (selected or (sheets[0] if sheets else {})).get("columns") or []
        else:
            columns_meta = meta_data.get("columns") or []

        chart_input = _list_data_to_chart_input(raw_data, columns_meta)

        normalized_params = _normalize_chart_request_params(request.request_params) or {}

        # Generate chart via MCP server
        chart_result = await mcp_client.generate_chartjs(
            data=chart_input,
            chart_types=request.chart_types,
            title=request.title,
            request_params=normalized_params,
        )

        if chart_result.get("status") == "ERROR":
            raise HTTPException(
                status_code=400,
                detail=chart_result.get("message", "Failed to generate chart")
            )

        html_path = chart_result.get("html_path", "")
        chart_type = chart_result.get("type", "")
        chart_html = _chart_html_iframe_from_path(html_path, title=request.title)

        return JSONResponse(content={
            "chart_html": chart_html,
            "chart_type": chart_type,
            "html_path": html_path,
            "success": True
        })

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Chart generation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Chart generation failed: {str(e)}")


@api_router.post("/chart-query/{file_id}")
async def generate_chart_from_query(file_id: str, request: ChartQueryRequest):
    """
    Generate a chart from a natural-language question.

    Workflow:
      1. Plan the question with LLM → intent JSON
      2. Build pandas code → run via MCP server to get real data
      3. Convert result to chartjs column format
      4. Generate chart via MCP server
    """
    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    file_path = file_info["file_path"]
    file_type = file_info["file_type"]

    metadata = file_info.get("metadata")
    if not metadata:
        metadata = await mcp_client.read_metadata(file_path)
        update_file_metadata(file_id, metadata)

    try:
        is_excel = file_type in [".xlsx", ".xls"]
        llm_file_type = "excel" if is_excel else "csv"

        plan = plan_question(request.question, metadata, file_type=llm_file_type)
        logger.info(f"[chart-query] plan={plan}")

        if is_excel and (request.sheet_name is not None or request.sheet_index is not None):
            plan = dict(plan or {})
            if request.sheet_name is not None:
                plan["sheet"] = {"name": request.sheet_name}
            else:
                plan["sheet"] = {"index": request.sheet_index}

        pandas_code = build_pandas_code_from_plan(plan, llm_file_type)

        chart_axes = plan.get("chart_axes") or {}
        xy_cols_from_plan = (plan.get("columns") or {}).get("corr")

        # For xy_data intent: columns.corr is the authoritative 2-column list;
        # chart_axes may have been polluted by LLM domain reasoning (e.g. picking
        # the study's outcome variable instead of the column the user named).
        if plan.get("intent") == "xy_data" and isinstance(xy_cols_from_plan, list) and len(xy_cols_from_plan) >= 2:
            x_col = xy_cols_from_plan[0]
            y_col = xy_cols_from_plan[1]
            logger.info(f"[chart-query] xy_data intent overrides chart_axes: x={x_col!r} y={y_col!r}")
        else:
            x_col = chart_axes.get("x")
            y_col = chart_axes.get("y")
        logger.info(f"[chart-query] chart_axes={chart_axes}  final x={x_col!r}  y={y_col!r}")

        chart_request_params: Dict[str, Any] = {}

        if x_col and y_col:
            # ── Fast path ───────────────────────────────────────────────────────────
            logger.info(f"[chart-query] FAST PATH: fetching only [{x_col!r}, {y_col!r}]")
            sheet = plan.get("sheet")
            sheet_name_for_read = None
            sheet_index_for_read = None
            if is_excel and isinstance(sheet, dict):
                sheet_name_for_read = sheet.get("name")
                sheet_index_for_read = sheet.get("index")

            # Build a targeted 2-column fetch (no need for full-read helper)
            fp_escaped = file_path.replace('"', '\\"')
            if is_excel:
                if sheet_name_for_read is not None:
                    sheet_arg = f'sheet_name="{sheet_name_for_read}"'
                elif sheet_index_for_read is not None:
                    sheet_arg = f'sheet_name={int(sheet_index_for_read)}'
                else:
                    sheet_arg = 'sheet_name=0'
                read_stmt = f'pd.read_excel(file_path, {sheet_arg})'
            else:
                read_stmt = 'pd.read_csv(file_path)'

            xy_code = (
                f'file_path = r"{fp_escaped}"\n'
                f'import pandas as pd\n'
                f'df = {read_stmt}\n'
                f'result = df[{repr([x_col, y_col])}].dropna().to_dict(orient="list")'
            )
            run_result = await mcp_client.run_pandas_code(xy_code)
            if run_result.get("isError"):
                raise HTTPException(
                    status_code=400,
                    detail=run_result.get("message", "Column fetch failed"),
                )
            raw = (run_result.get("content") or [None])[0]
            # Build chart_input with correct types (both treated as number for numeric cols)
            chart_input = _list_data_to_chart_input(
                raw,
                [{"name": x_col, "type": "number"}, {"name": y_col, "type": "number"}],
            )
            if not chart_input or not chart_input.get("columns"):
                raise HTTPException(status_code=400, detail="Failed to fetch chart columns.")
            chart_request_params["x_column"] = [x_col]
            chart_request_params["y_column"] = [y_col]

        else:
            # ── Normal intent-based path ────────────────────────────────────────────
            logger.info(f"[chart-query] INTENT PATH: intent={plan.get('intent')} (chart_axes not fully set)")
            full_code = f'file_path = r"{file_path}"\n{pandas_code}'

            run_result = await mcp_client.run_pandas_code(full_code)
            if run_result.get("isError"):
                raise HTTPException(
                    status_code=400,
                    detail=run_result.get("message", "Query execution failed"),
                )

            output = run_result.get("content", [])
            output_data = output[0] if output else None

            chart_input = _query_result_to_chart_input(output_data)
            if not chart_input:
                raise HTTPException(
                    status_code=400,
                    detail="Query result could not be converted to a chart. "
                           "Try a grouped, counted, or aggregated question.",
                )

            # Fallback axis selection when plan didn't specify axes
            is_line_query = any("line" in (ct or "").lower() for ct in (request.chart_types or []))
            if is_line_query:
                col_list = chart_input.get("columns") or []
                if len(col_list) >= 2:
                    axes = decide_chart_axes(
                        [{"name": c.get("name"), "type": c.get("type")} for c in col_list],
                        chart_type="line",
                        question=request.question,
                    )
                    if axes.get("x"):
                        chart_request_params["x_column"] = [axes["x"]]
                    if axes.get("y"):
                        chart_request_params["y_column"] = [axes["y"]]

        chart_result = await mcp_client.generate_chartjs(
            data=chart_input,
            chart_types=request.chart_types,
            title=request.title,
            request_params=chart_request_params if chart_request_params else None,
        )

        if chart_result.get("status") == "ERROR":
            raise HTTPException(
                status_code=400,
                detail=chart_result.get("message", "Failed to generate chart"),
            )

        html_path = chart_result.get("html_path", "")
        chart_html = _chart_html_iframe_from_path(html_path, title=request.title)

        return JSONResponse(content={
            "chart_html": chart_html,
            "chart_type": chart_result.get("type", ""),
            "html_path": html_path,
            "plan": plan,
            "success": True,
        })

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Chart-from-query failed: {e}")
        raise HTTPException(status_code=500, detail=f"Chart generation failed: {str(e)}")


@api_router.post("/report/{file_id}")
async def generate_file_report(file_id: str, request: ReportRequest):
    """
    Generate a complete analysis report for a file.

    Returns:
        Report path and URL
    """
    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    file_path = file_info["file_path"]
    metadata = file_info.get("metadata")

    if not metadata:
        metadata = await mcp_client.read_metadata(file_path)
        update_file_metadata(file_id, metadata)

    try:
        metadata_for_report = _metadata_to_report_metadata(
            metadata,
            sheet_name=request.sheet_name,
            sheet_index=request.sheet_index,
        )

        analysis_results = []
        charts = []

        # Run analysis questions if provided
        if request.analysis_questions:
            for question in request.analysis_questions:
                try:
                    file_type = "excel" if file_info["file_type"] in [".xlsx", ".xls"] else "csv"
                    plan = plan_question(question, metadata, file_type=file_type)
                    if file_type == "excel" and (request.sheet_name is not None or request.sheet_index is not None):
                        if request.sheet_name is not None:
                            plan["sheet"] = {"name": request.sheet_name}
                        else:
                            plan["sheet"] = {"index": request.sheet_index}
                    pandas_code = build_pandas_code_from_plan(plan, file_type=file_type)

                    full_code = f"""file_path = r"{file_path}"
{pandas_code}"""

                    result = await mcp_client.run_pandas_code(full_code)

                    if not result.get("isError"):
                        output = result.get("content", [])
                        analysis_results.append({
                            "question": question,
                            "code": pandas_code,
                            "output": output[0] if output else None
                        })
                except Exception as e:
                    logger.warning(f"Analysis question failed: {question} - {e}")
                    analysis_results.append({
                        "question": question,
                        "code": "N/A",
                        "output": None,
                        "error": str(e)
                    })

        # Generate charts if requested
        if request.include_charts:
            try:
                chart_input = _metadata_to_chart_input(
                    metadata,
                    sheet_name=request.sheet_name,
                    sheet_index=request.sheet_index,
                )
                chart_result = await mcp_client.generate_chartjs(
                    data=chart_input,
                    chart_types=["bar", "line", "pie"],
                    title=f"{request.title} - Overview",
                )
                if chart_result.get("status") != "ERROR":
                    html_path = chart_result.get("html_path", "")
                    chart_type = chart_result.get("type", "")
                    charts.append({
                        "chart_html": _chart_html_iframe_from_path(html_path, title=f"{request.title} - Overview"),
                        "chart_type": chart_type,
                        "title": "Data Overview"
                    })
            except Exception as e:
                logger.warning(f"Chart generation failed: {e}")

        # Generate report
        file_type_info = metadata.get("file_info", {})
        report_result = generate_report(
            file_info={
                "filename": file_info.get("filename", "Unknown"),
                "type": file_type_info.get("type", "Unknown"),
                "size": file_type_info.get("size", "Unknown"),
                "encoding": file_type_info.get("encoding", "Unknown")
            },
            metadata=metadata_for_report,
            analysis_results=analysis_results,
            charts=charts,
            title=request.title
        )

        return JSONResponse(content={
            "report_id": report_result["report_id"],
            "report_path": report_result["report_path"],
            "report_url": report_result["report_url"],
            "title": report_result["title"],
            "success": True
        })

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Report generation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Report generation failed: {str(e)}")


@api_router.post("/report-from-chat/{file_id}")
async def generate_report_from_chat(file_id: str, request: ChatReportRequest):
    """Generate a report from the stored chat history.

    The report embeds any previously-generated PNG charts directly as base64.
    """
    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    file_path = file_info["file_path"]
    metadata = file_info.get("metadata")
    if not metadata:
        metadata = await mcp_client.read_metadata(file_path)
        update_file_metadata(file_id, metadata)

    try:
        metadata_for_report = _metadata_to_report_metadata(metadata)
        chat_history = file_info.get("chat_history") or []
        summary_html = summarize_chat_history_to_html(
            title=request.title,
            chat_history=chat_history,
            file_name=file_info.get("filename"),
        )

        report_result = generate_chat_report(
            file_info={
                "filename": file_info.get("filename", "Unknown"),
                "file_type": file_info.get("file_type", "Unknown"),
            },
            metadata=metadata_for_report,
            chat_history=chat_history,
            title=request.title,
            summary_html=summary_html or None,
        )

        return JSONResponse(content={
            "report_id": report_result["report_id"],
            "report_path": report_result["report_path"],
            "report_url": report_result["report_url"],
            "title": report_result["title"],
            "success": True,
        })

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Report-from-chat failed: {e}")
        raise HTTPException(status_code=500, detail=f"Report generation failed: {str(e)}")


@api_router.delete("/file/{file_id}")
async def delete_uploaded_file(file_id: str):
    """Delete an uploaded file."""
    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    try:
        file_path = file_info["file_path"]
        if delete_file(file_path):
            del file_registry[file_id]
            return JSONResponse(content={"message": f"File {file_id} deleted successfully"})
        else:
            raise HTTPException(status_code=500, detail="Failed to delete file")
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"File deletion failed: {e}")
        raise HTTPException(status_code=500, detail=f"File deletion failed: {str(e)}")


@api_router.get("/suggestions/{file_id}")
async def get_query_suggestions(file_id: str):
    """Get suggested analysis questions for a file."""
    file_info = get_file_info(file_id)
    if not file_info:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")

    metadata = file_info.get("metadata")
    if not metadata:
        metadata = await mcp_client.read_metadata(file_info["file_path"])
        update_file_metadata(file_id, metadata)

    try:
        file_type = "excel" if file_info["file_type"] in ['.xlsx', '.xls'] else "csv"
        suggestions = generate_suggestions(metadata, file_type)

        return JSONResponse(content={
            "suggestions": suggestions,
            "success": True
        })
    except Exception as e:
        logger.error(f"Failed to generate suggestions: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to generate suggestions: {str(e)}")
