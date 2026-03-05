"""Azure OpenAI integration for natural language to pandas code conversion."""
import os
import json
import logging
from typing import Optional, Dict, Any, List
from openai import AzureOpenAI
import httpx

logger = logging.getLogger(__name__)


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and ((value[0] == value[-1] == '"') or (value[0] == value[-1] == "'")):
        return value[1:-1]
    return value


def _load_env_file(path: str) -> None:
    """Load simple KEY=VALUE pairs into process env (no external deps).

    - Does not override existing environment variables
    - Ignores blank lines and comments
    - Strips surrounding quotes
    """
    if not os.path.isfile(path):
        return

    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue

                key, value = line.split("=", 1)
                key = key.strip()
                value = _strip_quotes(value.strip())

                if not key or key in os.environ:
                    continue

                os.environ[key] = value
    except OSError as e:
        logger.debug(f"Failed to read env file {path}: {e}")


# Auto-load web/.env for local development (safe no-op in production)
_load_env_file(os.path.join(os.path.dirname(__file__), ".env"))

# System prompt for converting natural language to pandas code
SYSTEM_PROMPT = """
You are an assistant that plans how to analyze a dataset using pandas-mcp-server capabilities.

You may be given an optional `chat_history` field containing recent user questions and assistant answers.
Use it as conversational context (e.g., pronouns like "它/这个", follow-ups like "再按产品A") but do NOT invent columns.

Important constraints:
- Do NOT write any pandas or Python code.
- Output MUST be a single JSON object and nothing else.
- Map every user term to the EXACT column name as it appears in the schema below.
- Never invent column names. Only use names from the schema.

Allowed intents (pick one):
- preview         : show the first N rows
- describe_numeric: summary statistics for numeric columns
- value_counts    : frequency table for one categorical column
- agg             : aggregate one column (mean/sum/count/min/max/median), optionally after filters
- groupby_agg     : group by one column, aggregate another
- correlation     : Pearson correlation matrix between 2+ numeric columns
- ratio           : compute element-wise ratio (numerator / denominator) and return descriptive stats
- ratio_agg       : compute sum(numerator) / sum(denominator) (useful for averages like revenue per month)
- xy_data         : return raw row-by-row values of exactly 2 columns for scatter / line visualization
- custom_expr     : any other calculation – provide a safe single-line pandas expression in result_expr

JSON schema you must output:
{
    "intent": "preview" | "describe_numeric" | "value_counts" | "agg" | "groupby_agg" | "correlation" | "ratio" | "ratio_agg" | "xy_data" | "custom_expr",
    "sheet": {"name": string} | {"index": number} | null,
    "columns": {
         "target"     : string | null,
         "group_by"   : string | null,
         "metric"     : string | null,
         "corr"       : [string, ...] | null,
         "numerator"  : string | null,
         "denominator": string | null
    },
    "filters": [
        {"column": string, "op": "=="|"!="|">"|"<"|">="|"<="|"in", "value": string|number|[string|number, ...]},
        ...
    ],
    "parameters": {
         "n"          : number | null,
         "agg"        : "mean"|"sum"|"count"|"min"|"max"|"median" | null,
         "result_expr": string | null
    },
    "chart_axes": {
         "x": string | null,
         "y": string | null
    },
    "used_columns": [string, ...],
    "notes": string
}

Field rules:

`sheet`:
  - For Excel: MUST be set to the sheet whose columns best answer the question.
    Use {"name": <exact sheet name from schema>}.
  - For CSV: set to null.

`columns`:
  - Only populate the fields relevant to the chosen intent.
  - All values must be EXACT column names from the schema of the selected sheet.
  - Set irrelevant fields to null.

`used_columns`:
  - List every column name you are using in this analysis (all fields from `columns` combined).
    - Include any filter columns from `filters[*].column`.
  - This is required even if there is only one column.

`filters`:
    - Use filters when the user asks for a subset, e.g. "产品A", "地区=华东", "年龄>30".
    - `column` MUST be an exact column name from the schema.
    - `op` MUST be one of: ==, !=, >, <, >=, <=, in
    - `value` MUST be a literal value (string/number) or a list for `in`.

`ratio_agg` intent:
    - Use this for questions asking for an average defined as TOTAL numerator divided by TOTAL denominator.
        Example: "产品A的平均收入" where average income = sum(月销售收入) / sum(月数).
    - Set `columns.numerator` and `columns.denominator` to the exact column names.
    - Apply any relevant `filters` first.

`agg` intent:
    - Use this for questions like "产品A的平均收入是多少" when it means `mean(收入列)` after filtering.
    - Set `columns.target` to the metric column, and `parameters.agg` to mean/sum/count/min/max/median.
    - Apply any relevant `filters` first.

`chart_axes`:
  - Set x and y whenever the question targets a visualization or a relationship / correlation
    between two specific columns — regardless of whether the user says "line chart" explicitly.
    Examples that MUST produce x/y:
      "分析年龄和体重的关系", "plot age vs weight", "show trend of sales over time",
      "scatter age and income", "draw a line of temperature by date".
  - x and y MUST be the EXACT two columns the user mentioned in the question.
    Do NOT substitute another column that you think is "more interesting" or "the target variable".
    Example: if question says "年龄和体重", x/y must be "年龄" and "体重" — never "是否购买".
  - x = the column that should go on the horizontal axis (the one named first, or the more
    categorical / time-like of the two).
  - y = the other column named in the question.
  - If the question is purely statistical (describe, count, group-by without naming
    two specific columns to visualize), set both to null.
  - Column names must exactly match names from the schema.

`xy_data` intent:
  - Use this intent (instead of `correlation`) whenever the user wants to VISUALIZE the
    relationship between two specific columns as a chart (line, scatter, trend).
  - Put the two column names in `columns.corr` (a 2-element list) — ONLY those two columns
    the user mentioned, not any other columns in the dataset.
  - Also set `chart_axes.x` and `chart_axes.y` to the same two columns in the same order.
  - `correlation` is only for when the user wants the numeric correlation coefficient, not a chart.

`result_expr` (custom_expr only):
  - Single pandas expression. Use `df` as the DataFrame variable.
  - No imports, no assignments, no file I/O.
  - Examples:
      (df['A'] / df['B']).mean()
      df.groupby('Region')['Sales'].sum()
      df[['A','B','C']].describe()

`notes`:
  - Briefly explain: selected sheet (if Excel), which columns you chose and why.
  - If any column is ambiguous, ask for clarification here.
"""


class AzureLLMClient:
    """Client for Azure OpenAI API interactions."""

    def __init__(
        self,
        azure_endpoint: Optional[str] = None,
        api_key: Optional[str] = None,
        api_version: str = "2024-02-15-preview",
        deployment_name: Optional[str] = None,
        model: str = "gpt-4"
    ):
        """
        Initialize Azure OpenAI client.

        Args:
            azure_endpoint: Azure OpenAI endpoint URL
            api_key: Azure OpenAI API key
            api_version: API version to use
            deployment_name: Deployment name (overrides model if provided)
            model: Model name to use (default: gpt-4)
        """
        self.azure_endpoint = azure_endpoint or os.getenv("AZURE_OPENAI_ENDPOINT")
        self.api_key = api_key or os.getenv("AZURE_OPENAI_API_KEY")
        self.api_version = api_version or os.getenv("AZURE_OPENAI_API_VERSION", "2024-02-15-preview")
        # New preferred env var: AZURE_OPENAI_DEPLOYMENT (matches web/.env)
        # Backward compatible: AZURE_OPENAI_DEPLOYMENT_NAME
        self.deployment_name = deployment_name or os.getenv("AZURE_OPENAI_DEPLOYMENT") or os.getenv("AZURE_OPENAI_DEPLOYMENT_NAME")
        self.model = model

        # Use deployment_name if available, otherwise use model
        self._model_to_use = self.deployment_name if self.deployment_name else self.model

        # Initialize client if credentials are provided
        self.client = None
        if self.azure_endpoint and self.api_key:
            try:
                self.client = AzureOpenAI(
                    azure_endpoint=self.azure_endpoint,
                    api_key=self.api_key,
                    api_version=self.api_version,
                    azure_deployment=self._model_to_use,
                    http_client=httpx.Client() if httpx else None
                )
                logger.info("Azure OpenAI client initialized successfully")
            except Exception as e:
                logger.error(f"Failed to initialize Azure OpenAI client: {e}")
        else:
            logger.warning("Azure OpenAI credentials not configured. LLM features will be limited.")

    def is_available(self) -> bool:
        """Check if Azure OpenAI client is available."""
        return self.client is not None

    def convert_nl_to_pandas_code(
        self,
        question: str,
        file_metadata: Optional[Dict[str, Any]] = None,
        file_type: str = "csv"
    ) -> str:
        """
        Convert natural language question to pandas code.

        Args:
            question: Natural language question from user
            file_metadata: Optional metadata about the file (columns, types, etc.)
            file_type: Type of file ('csv' or 'excel')

        Returns:
            Generated pandas code string
        """
        if not self.client:
            # Return a default response if client is not available
            logger.warning("Azure OpenAI client not available, returning default code")
            plan = self._get_default_plan(file_metadata, file_type)
            return build_pandas_code_from_plan(plan, file_type)

        planner_input = {
            "file_type": file_type,
            "question": question,
            "metadata": _minimize_metadata_for_planning(file_metadata, file_type)
        }
        user_prompt = json.dumps(planner_input, ensure_ascii=False)

        try:
            response = self.client.chat.completions.create(
                model=self._model_to_use,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt}
                ],
                temperature=0.1,
                max_tokens=800
            )

            raw = (response.choices[0].message.content or "").strip()
            plan = _safe_parse_plan(raw)
            print(f"LLM plan: {json.dumps(plan, ensure_ascii=False)}")  # For debugging purposes
            code = build_pandas_code_from_plan(plan, file_type)
            print(code)  # For debugging purposes

            logger.info(f"Planned intent: {plan.get('intent')} sheet: {plan.get('sheet')}")
            return code

        except Exception as e:
            logger.error(f"Failed to generate pandas code: {e}")
            plan = self._get_default_plan(file_metadata, file_type)
            return build_pandas_code_from_plan(plan, file_type)

    def _get_default_code(self, file_type: str) -> str:
        """Return a default pandas code snippet when LLM is unavailable."""
        read_func = "pd.read_csv" if file_type == "csv" else "pd.read_excel"
        return f"""import pandas as pd
df = {read_func}(file_path)
result = df.head(10).to_dict()"""

    def _get_default_plan(self, file_metadata: Optional[Dict[str, Any]], file_type: str) -> Dict[str, Any]:
        return {
            "intent": "preview",
            "sheet": None,
            "columns": {"target": None, "group_by": None, "metric": None, "corr": None,
                        "numerator": None, "denominator": None},
            "filters": [],
            "parameters": {"n": 10, "agg": None, "result_expr": None},
            "chart_axes": {"x": None, "y": None},
            "used_columns": [],
            "notes": "LLM not available; default preview"
        }

    def generate_analysis_suggestions(
        self,
        file_metadata: Dict[str, Any],
        file_type: str = "csv"
    ) -> list:
        """
        Generate suggested analysis questions based on file metadata.

        Args:
            file_metadata: Metadata about the uploaded file
            file_type: Type of file ('csv' or 'excel')

        Returns:
            List of suggested analysis questions
        """
        if not self.client:
            return self._get_default_suggestions(file_metadata)

        # Build context from file metadata
        columns_info = []
        if 'data' in file_metadata:
            if 'columns' in file_metadata['data']:
                for col in file_metadata['data']['columns']:
                    col_info = f"- {col['name']} ({col['type']})"
                    columns_info.append(col_info)

        context = "Available columns:\n" + "\n".join(columns_info)

        try:
            response = self.client.chat.completions.create(
                model=self._model_to_use,
                messages=[
                    {"role": "system", "content": "You are a data analyst. Generate 5 insightful analysis questions based on the available data columns."},
                    {"role": "user", "content": context}
                ],
                temperature=0.3,
                max_tokens=500
            )

            suggestions_text = (response.choices[0].message.content or "").strip()
            # Parse suggestions (assuming one per line or numbered list)
            suggestions = []
            for line in suggestions_text.split('\n'):
                line = line.strip()
                if line and not line.startswith('Available columns'):
                    # Remove numbering
                    line = line.lstrip('0123456789. ')
                    if line:
                        suggestions.append(line)

            return suggestions[:5]

        except Exception as e:
            logger.error(f"Failed to generate suggestions: {e}")
            return self._get_default_suggestions(file_metadata)

    def _get_default_suggestions(self, file_metadata: Dict[str, Any]) -> list:
        """Return default suggestions when LLM is unavailable."""
        suggestions = [
            "Show me the first 10 rows of data",
            "Display summary statistics for numeric columns",
            "Show the distribution of categorical columns",
            "Calculate correlations between numeric columns",
            "Group data and show aggregations"
        ]

        # Try to personalize based on available columns
        if 'data' in file_metadata and 'columns' in file_metadata['data']:
            columns = file_metadata['data']['columns']
            numeric_cols = [c['name'] for c in columns if c.get('type') in ['int64', 'float64', 'float32', 'int32']]
            categorical_cols = [c['name'] for c in columns if c.get('type') in ['object', 'category', 'string']]

            if numeric_cols:
                suggestions.append(f"Show statistics for {numeric_cols[0]}")
            if categorical_cols:
                suggestions.append(f"Show value counts for {categorical_cols[0]}")

        return suggestions[:5]


# Global client instance (lazy initialization)
_azure_client: Optional[AzureLLMClient] = None


def get_azure_client() -> AzureLLMClient:
    """Get or create the global Azure OpenAI client instance."""
    global _azure_client
    if _azure_client is None:
        _azure_client = AzureLLMClient()
    return _azure_client


def convert_question_to_code(
    question: str,
    file_metadata: Optional[Dict[str, Any]] = None,
    file_type: str = "csv"
) -> str:
    """
    Convert a natural language question to pandas code.

    Args:
        question: Natural language question
        file_metadata: Optional file metadata
        file_type: Type of file ('csv' or 'excel')

    Returns:
        Generated pandas code
    """
    client = get_azure_client()
    return client.convert_nl_to_pandas_code(question, file_metadata, file_type)


def plan_question(
    question: str,
    file_metadata: Optional[Dict[str, Any]] = None,
    file_type: str = "csv",
    chat_history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Return the LLM planning JSON (no code)."""
    client = get_azure_client()
    if not client.client:
        return client._get_default_plan(file_metadata, file_type)

    planner_input: Dict[str, Any] = {
        "file_type": file_type,
        "question": question,
        "metadata": _minimize_metadata_for_planning(file_metadata, file_type)
    }

    if chat_history:
        # Keep the payload small and avoid including images/base64 or raw data.
        recent = chat_history[-8:]
        compact: List[Dict[str, Any]] = []
        for m in recent:
            if not isinstance(m, dict):
                continue
            user_msg = m.get("user")
            answer = m.get("answer")
            if user_msg is None and answer is None:
                continue
            compact.append({
                "user": str(user_msg)[:500] if user_msg is not None else "",
                "answer": str(answer)[:800] if answer is not None else "",
            })
        if compact:
            planner_input["chat_history"] = compact

    try:
        response = client.client.chat.completions.create(
            model=client._model_to_use,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(planner_input, ensure_ascii=False)}
            ],
            temperature=0.1,
            max_tokens=800
        )
        raw = (response.choices[0].message.content or "").strip()
        return _safe_parse_plan(raw)
    except Exception as e:
        logger.error(f"Failed to plan analysis: {e}")
        return client._get_default_plan(file_metadata, file_type)


def classify_question(
    question: str,
    chat_history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Decide whether a question requires querying / analysing the uploaded data.

    Returns {"needs_data": bool, "reason": str}.
    Defaults to needs_data=True so we never silently skip a data query.
    """
    client = get_azure_client()
    if not client.client:
        return {"needs_data": True, "reason": "LLM unavailable – defaulting to data query"}

    system = (
        "You are a router for a data-analysis assistant that has access to an uploaded file "
        "(CSV / Excel).\n"
        "Decide whether answering the user's question requires querying or analysing that file.\n"
        "Return ONLY valid JSON: {\"needs_data\": true/false, \"reason\": \"one sentence\"}\n\n"
        "needs_data = true  examples: statistical questions, visualisation requests, column values, "
        "比较/趋势/分布/相关性, anything referencing the data or columns.\n"
        "needs_data = false examples: greetings, meta questions about methodology, "
        "general statistics theory, 谢谢, 你好, 什么叫p值."
    )

    messages: List[Any] = [{"role": "system", "content": system}]
    # Provide compact recent context so follow-up questions are classified correctly
    for m in (chat_history or [])[-4:]:
        if m.get("user"):
            messages.append({"role": "user", "content": str(m["user"])[:300]})
        if m.get("answer"):
            messages.append({"role": "assistant", "content": str(m["answer"])[:300]})
    messages.append({"role": "user", "content": question})

    try:
        response = client.client.chat.completions.create(
            model=client._model_to_use,
            messages=messages,
            temperature=0,
            max_tokens=80,
        )
        raw = (response.choices[0].message.content or "").strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1].strip()
            if raw.lower().startswith("json"):
                raw = raw[4:].strip()
        result = json.loads(raw)
        return {
            "needs_data": bool(result.get("needs_data", True)),
            "reason": result.get("reason", ""),
        }
    except Exception as e:
        logger.warning(f"classify_question failed ({e}); defaulting to needs_data=True")
        return {"needs_data": True, "reason": f"classification error: {e}"}


def generate_chat_response(
    question: str,
    data_result: Any = None,
    chart_generated: bool = False,
    chat_history: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Generate a natural-language (Chinese) reply from the question + data result.

    Falls back to a compact formatted answer when LLM is unavailable.
    """
    client = get_azure_client()

    def _fallback() -> str:
        if data_result is None:
            return "好的，请问有什么我可以帮您的？"
        if isinstance(data_result, dict):
            lines = [f"- {k}: {v}" for k, v in list(data_result.items())[:20]]
            suffix = "\n\n（已生成图表）" if chart_generated else ""
            return "查询结果：\n" + "\n".join(lines) + suffix
        return str(data_result)[:600]

    if not client.client:
        return _fallback()

    # Compact history (no base64 / raw data blobs)
    history_lines: List[str] = []
    for m in (chat_history or [])[-6:]:
        if m.get("user"):
            history_lines.append(f"用户：{str(m['user'])[:300]}")
        if m.get("answer"):
            history_lines.append(f"助手：{str(m['answer'])[:400]}")
    history_text = "\n".join(history_lines)

    # Compact data summary – keep payloads small
    data_summary: Any = None
    if data_result is not None:
        if isinstance(data_result, dict):
            data_summary = {str(k): v for k, v in list(data_result.items())[:30]}
        else:
            data_summary = str(data_result)[:800]

    parts: List[str] = []
    if history_text:
        parts.append(f"对话历史：\n{history_text}\n")
    parts.append(f"用户问题：{question}")
    if data_summary is not None:
        parts.append(
            f"\n从数据文件中查询到的结果：\n"
            f"{json.dumps(data_summary, ensure_ascii=False, indent=2)}"
        )
    if chart_generated:
        parts.append("\n（已根据数据自动生成了图表，可在回复中提及图表）")
    parts.append(
        "\n请根据上述信息，用中文给用户一个简洁、有见解的回复。"
        "直接回答问题，指出关键数值或趋势，不要重复原始数据表格，不要使用Markdown标题符号。"
    )

    try:
        response = client.client.chat.completions.create(
            model=client._model_to_use,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "你是一个数据分析助手。用清晰友好的中文回答用户关于数据的问题。"
                        "如果有图表，在回复中自然地提及。不要使用Markdown标题。"
                    ),
                },
                {"role": "user", "content": "\n".join(parts)},
            ],
            temperature=0.3,
            max_tokens=600,
        )
        return (response.choices[0].message.content or "").strip() or _fallback()
    except Exception as e:
        logger.error(f"generate_chat_response failed: {e}")
        return _fallback()


# Patterns that must never appear in a custom_expr to prevent code injection
_EXPR_BLACKLIST = [
    "import ", "exec(", "eval(", "open(", "os.", "sys.",
    "subprocess", "__", "write(", "compile(",
]


def _validate_custom_expr(expr: str) -> bool:
    """Return True if the expression looks safe to wrap in `result = <expr>`."""
    if not expr or not isinstance(expr, str):
        return False
    expr_lower = expr.lower()
    for bad in _EXPR_BLACKLIST:
        if bad in expr_lower:
            return False
    return True


def build_pandas_code_from_plan(plan: Dict[str, Any], file_type: str) -> str:
    """Generate pandas code from a plan deterministically (LLM does not write code)."""
    intent = (plan or {}).get("intent") or "preview"
    sheet = (plan or {}).get("sheet")
    columns = (plan or {}).get("columns") or {}
    filters = (plan or {}).get("filters") or []
    params = (plan or {}).get("parameters") or {}

    n = int(params.get("n") or 10)
    agg = params.get("agg") or "mean"

    read_stmt = "df = pd.read_csv(file_path)"
    if file_type == "excel":
        sheet_expr = None
        if isinstance(sheet, dict):
            if "name" in sheet and sheet["name"] is not None:
                sheet_expr = repr(sheet["name"])
            elif "index" in sheet and sheet["index"] is not None:
                sheet_expr = str(int(sheet["index"]))
        if sheet_expr is None:
            read_stmt = "df = pd.read_excel(file_path)"
        else:
            read_stmt = f"df = pd.read_excel(file_path, sheet_name={sheet_expr})"

    lines: List[str] = [
        "import pandas as pd",
        read_stmt,
    ]

    # Apply structured filters (if any)
    if isinstance(filters, list) and filters:
        for f in filters:
            if not isinstance(f, dict):
                continue
            col = f.get("column")
            op = f.get("op")
            val = f.get("value")
            if not col or not op:
                continue

            col_expr = f"df[{repr(col)}]"

            if op == "in" and isinstance(val, list):
                lines.append(f"df = df[{col_expr}.isin({repr(val)})]")
            elif op in ("==", "!=", ">", "<", ">=", "<="):
                lines.append(f"df = df[{col_expr} {op} {repr(val)}]")
            else:
                # Unknown/unsafe op; ignore it
                continue

    if intent == "preview":
        lines.append(f"result = df.head({n}).to_dict()")

    elif intent == "describe_numeric":
        lines.append("result = df.describe(include='number').to_dict()")

    elif intent == "value_counts":
        target = columns.get("target")
        if not target:
            lines.append("result = {'error': 'value_counts requires a target column; please specify which column to count.'}")
        else:
            lines.append(f"result = df[{repr(target)}].value_counts().to_dict()")

    elif intent == "agg":
        target = columns.get("target")
        if not target:
            lines.append("result = {'error': 'agg requires a target column name.'}")
        else:
            if agg == "count":
                lines.append(f"result = float(df[{repr(target)}].count())")
            else:
                lines.extend([
                    f"_s = pd.to_numeric(df[{repr(target)}], errors='coerce')",
                    f"result = float(_s.agg({repr(agg)}))",
                ])

    elif intent == "groupby_agg":
        group_by = columns.get("group_by")
        metric = columns.get("metric")
        if not group_by or not metric:
            lines.append("result = {'error': 'groupby_agg requires group_by and metric columns; please specify both column names.'}")
        else:
            lines.append(f"result = df.groupby({repr(group_by)})[{repr(metric)}].agg({repr(agg)}).to_dict()")

    elif intent == "xy_data":
        xy_cols = columns.get("corr")
        if not isinstance(xy_cols, list) or len(xy_cols) < 2:
            lines.append("result = {'error': 'xy_data requires exactly 2 column names in columns.corr.'}")
        else:
            # Return raw row-by-row data for both columns so the chart can plot them directly
            lines.append(f"result = df[{repr(xy_cols[:2])}].dropna().to_dict()")

    elif intent == "correlation":
        corr_cols = columns.get("corr")
        if not isinstance(corr_cols, list) or len(corr_cols) < 2:
            lines.append("result = {'error': 'correlation requires at least 2 numeric column names.'}")
        else:
            lines.append(f"result = df[{repr(corr_cols)}].corr().to_dict()")

    elif intent == "ratio":
        numerator = columns.get("numerator")
        denominator = columns.get("denominator")
        if not numerator or not denominator:
            lines.append("result = {'error': 'ratio requires numerator and denominator column names.'}")
        else:
            lines.extend([
                f"_ratio = df[{repr(numerator)}] / df[{repr(denominator)}]",
                "result = {"
                "'mean': float(_ratio.mean()), "
                "'median': float(_ratio.median()), "
                "'min': float(_ratio.min()), "
                "'max': float(_ratio.max()), "
                "'std': float(_ratio.std())"
                "}",
            ])

    elif intent == "ratio_agg":
        numerator = columns.get("numerator")
        denominator = columns.get("denominator")
        if not numerator or not denominator:
            lines.append("result = {'error': 'ratio_agg requires numerator and denominator column names.'}")
        else:
            lines.extend([
                f"_num_sum = pd.to_numeric(df[{repr(numerator)}], errors='coerce').sum()",
                f"_den_sum = pd.to_numeric(df[{repr(denominator)}], errors='coerce').sum()",
                "if _den_sum in (0, 0.0) or pd.isna(_den_sum):",
                "    result = {'error': 'Denominator sum is zero; cannot divide.'}",
                "else:",
                "    result = {'value': float(_num_sum / _den_sum), 'numerator_sum': float(_num_sum), 'denominator_sum': float(_den_sum)}",
            ])

    elif intent == "custom_expr":
        expr = (params.get("result_expr") or "").strip()
        if _validate_custom_expr(expr):
            lines.append(
                f"_custom = {expr}\n"
                "if isinstance(_custom, (pd.DataFrame, pd.Series)):\n"
                "    result = _custom.to_dict()\n"
                "else:\n"
                "    result = _custom"
            )
        else:
            logger.warning(f"custom_expr failed validation, falling back to error. expr={expr!r}")
            lines.append("result = {'error': 'Could not generate a safe expression for this question. Please rephrase.'}")

    else:
        lines.append(f"result = {{'error': 'Unknown analysis intent: {intent!r}. Please rephrase your question.'}}")

    return "\n".join(lines)


def _safe_parse_plan(raw: str) -> Dict[str, Any]:
    """Parse JSON plan; tolerate minor formatting issues."""
    try:
        return json.loads(raw)
    except Exception:
        # Try to extract first JSON object
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except Exception:
                pass
    return {
        "intent": "preview",
        "sheet": None,
        "columns": {"target": None, "group_by": None, "metric": None, "corr": None,
                    "numerator": None, "denominator": None},
        "filters": [],
        "parameters": {"n": 10, "agg": None, "result_expr": None},
        "chart_axes": {"x": None, "y": None},
        "used_columns": [],
        "notes": "Failed to parse plan; default preview"
    }


def _minimize_metadata_for_planning(file_metadata: Optional[Dict[str, Any]], file_type: str) -> Dict[str, Any]:
    """Build a compact but COMPLETE schema for LLM planning.

    Sends every column (name + type) for every sheet so the LLM can choose
    the right sheet and map user terms to exact column names.
    Sample values are omitted – they add noise and consume tokens.
    """
    if not file_metadata or not isinstance(file_metadata, dict):
        return {}

    info = file_metadata.get("file_info") or {}
    data = file_metadata.get("data") or {}

    if file_type == "excel":
        sheets = data.get("sheets") or []
        schema_sheets = []
        for s in sheets:
            cols = s.get("columns") or []
            schema_sheets.append({
                "name": s.get("name"),
                "rows": s.get("rows"),
                "columns": [
                    {"name": c.get("name"), "type": c.get("type")}
                    for c in cols
                    if c.get("name")
                ]
            })
        return {
            "file_type": "excel",
            "sheet_count": info.get("sheet_count"),
            "sheets": schema_sheets,
        }

    # csv
    cols = data.get("columns") or []
    return {
        "file_type": "csv",
        "rows": data.get("rows"),
        "columns": [
            {"name": c.get("name"), "type": c.get("type")}
            for c in cols
            if c.get("name")
        ],
    }


def decide_chart_axes(
    columns: List[Dict[str, Any]],
    chart_type: str = "line",
    question: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Ask LLM to decide which column should be the X axis and which should be the Y axis.

    Args:
        columns: list of {"name": str, "type": str}  (name + data type)
        chart_type: the chart type, e.g. "line"
        question: original user question (optional, improves axis selection)

    Returns:
        {"x": col_name_or_null, "y": col_name_or_null}
    """
    client = get_azure_client()
    fallback = {"x": None, "y": None}
    if not client.client or not columns:
        return fallback

    col_desc = ", ".join(f"{c['name']} ({c.get('type', '?')})" for c in columns)
    question_line = f"The user's question is: \"{question}\".\n" if question else ""
    prompt = (
        f"{question_line}"
        f"I have a {chart_type} chart with these columns: {col_desc}.\n"
        "Decide which column should be the X axis (independent / explanatory variable) "
        "and which should be the Y axis (dependent / measured value).\n"
        "Return ONLY valid JSON with keys \"x\" and \"y\", each being a column name string or null.\n"
        "Example: {\"x\": \"date\", \"y\": \"revenue\"}"
    )

    try:
        response = client.client.chat.completions.create(
            model=client._model_to_use,
            messages=[
                {"role": "system", "content": "You are a data visualization expert. Respond with JSON only."},
                {"role": "user", "content": prompt}
            ],
            temperature=0,
            max_tokens=60
        )
        raw = (response.choices[0].message.content or "").strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1].strip()
            if raw.lower().startswith("json"):
                raw = raw[4:].strip()
        result = json.loads(raw)
        return {
            "x": result.get("x") or None,
            "y": result.get("y") or None,
        }
    except Exception as e:
        logger.warning(f"decide_chart_axes failed: {e}")
        return fallback


def generate_suggestions(file_metadata: Dict[str, Any], file_type: str = "csv") -> list:
    """
    Generate analysis suggestions based on file metadata.

    Args:
        file_metadata: File metadata
        file_type: Type of file

    Returns:
        List of suggested questions
    """
    client = get_azure_client()
    return client.generate_analysis_suggestions(file_metadata, file_type)


def summarize_chat_history_to_html(
    *,
    title: str,
    chat_history: List[Dict[str, Any]],
    file_name: Optional[str] = None,
    file_type: str = "csv",
    max_turns: int = 30,
) -> str:
    """Summarize chat history into an HTML fragment using the Azure LLM.

    Notes:
    - Intentionally excludes any base64 image payloads; caller embeds charts separately.
    - Returns a small deterministic HTML fragment when Azure OpenAI is not configured or fails.
    """
    client = get_azure_client()

    def _fallback_html() -> str:
        parts: List[str] = [f"<h2>{title}</h2>"]
        if file_name:
            parts.append(f"<p><strong>File:</strong> {file_name}</p>")
        parts.append("<h3>Chat History</h3>")
        for turn in (chat_history or [])[-max_turns:]:
            if not isinstance(turn, dict):
                continue
            q = (turn.get("user") or "").strip()
            a = (turn.get("answer") or "").strip()
            if not q and not a:
                continue
            parts.append(f"<div><p><strong>Q:</strong> {q}</p><pre>{a}</pre></div>")
        return "\n".join(parts)

    if not client.client:
        return _fallback_html()

    turns = (chat_history or [])[-max_turns:]
    compact: List[Dict[str, Any]] = []
    for t in turns:
        compact.append({
            "user": t.get("user"),
            "answer": t.get("answer"),
            "has_charts": bool(t.get("charts")),
            "chart_count": len(t.get("charts") or []),
        })

    prompt = {
        "title": title,
        "file_name": file_name,
        "file_type": file_type,
        "turns": compact,
        "instructions": (
            "Write a concise but complete report summary in HTML (no <html>/<head>/<body> wrapper). "
            "Use <h3> and <p> / <ul><li>. "
            "Include sections: Key Findings, Supporting Evidence, Caveats, Suggested Next Questions. "
            "If charts exist, mention them in the narrative (but do not invent numbers). "
            "Language: Chinese."
        ),
    }

    try:
        response = client.client.chat.completions.create(
            model=client._model_to_use,
            messages=[
                {"role": "system", "content": "You write data analysis summaries for business users."},
                {"role": "user", "content": json.dumps(prompt, ensure_ascii=False)},
            ],
            temperature=0.2,
            max_tokens=900,
        )
        return (response.choices[0].message.content or "").strip()
    except Exception as e:
        logger.error(f"Failed to summarize chat history: {e}")
        return _fallback_html()
