# Pandas MCP Web Service

A web-based interface for the Pandas MCP Server that enables users to:
- Upload CSV and Excel files
- Ask questions in natural language
- Generate interactive charts
- Create comprehensive analysis reports

## Features

- **File Upload**: Drag-and-drop interface for uploading CSV and Excel files (max 100MB)
- **Natural Language Queries**: Ask questions about your data using everyday language
- **Interactive Charts**: Generate bar, line, and pie charts with Chart.js
- **Analysis Reports**: Create comprehensive HTML reports with statistics and visualizations
- **Azure OpenAI Integration**: Optional LLM-powered planning (intent + sheet + column mapping)

## Quick Start

### Installation

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. (Optional) Configure Azure OpenAI for natural language processing:
```bash
# Set environment variables
export AZURE_OPENAI_ENDPOINT="https://your-resource.openai.azure.com/"
export AZURE_OPENAI_API_KEY="your-api-key"
export AZURE_OPENAI_DEPLOYMENT="your-deployment"
```

### Running the Web Service

```bash
# Using the start script
python web/start.py

# Or using uvicorn directly
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload
```

Then open http://localhost:8000 in your browser.

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/files` | GET | List all uploaded files |
| `/api/upload` | POST | Upload a CSV or Excel file |
| `/api/metadata/{file_id}` | GET | Get file metadata |
| `/api/query/{file_id}` | POST | Query file using natural language |
| `/api/chart/{file_id}` | POST | Generate chart from file data |
| `/api/report/{file_id}` | POST | Generate analysis report |
| `/api/file/{file_id}` | DELETE | Delete uploaded file |
| `/api/suggestions/{file_id}` | GET | Get suggested analysis questions |
| `/health` | GET | Health check endpoint |

## Configuration

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `AZURE_OPENAI_ENDPOINT` | Azure OpenAI endpoint URL | - |
| `AZURE_OPENAI_API_KEY` | Azure OpenAI API key | - |
| `AZURE_OPENAI_API_VERSION` | API version | `2024-02-15-preview` |
| `AZURE_OPENAI_DEPLOYMENT` | Deployment name | - |
| `AZURE_OPENAI_DEPLOYMENT_NAME` | Deployment name (legacy, still supported) | - |
| `PANDAS_MCP_MAX_FILE_SIZE` | Maximum file size in bytes | `104857600` (100MB) |
| `PANDAS_MCP_ENABLE_CODE_EXECUTION` | Enable code execution | `true` |
| `PANDAS_MCP_ENABLE_CHART_GENERATION` | Enable chart generation | `true` |

### File Storage

Uploaded files are stored in:
- `web/uploads/` - Uploaded data files
- `web/reports/` - Generated analysis reports
- `web/charts/` - Generated chart HTML files

## Project Structure

```
web/
├── __init__.py           # Package initialization
├── main.py               # FastAPI application entry point
├── api.py                # API route definitions
├── upload.py             # File upload handling
├── azure_llm.py          # Azure OpenAI integration
├── report_generator.py   # Report generation
├── start.py              # Startup script
├── frontend/
│   ├── index.html        # Main HTML page
│   ├── css/
│   │   └── style.css     # Styles
│   └── js/
│       └── app.js        # Frontend application logic
├── uploads/              # Uploaded files (created at runtime)
├── reports/              # Generated reports (created at runtime)
└── charts/               # Generated charts (created at runtime)
```

## Usage Examples

### 1. Upload a File

```bash
curl -X POST http://localhost:8000/api/upload \
  -F "file=@your_data.csv"
```

Response:
```json
{
  "file_id": "uuid-here",
  "filename": "your_data.csv",
  "size": 12345,
  "message": "File uploaded successfully"
}
```

### 2. Get File Metadata

```bash
curl http://localhost:8000/api/metadata/{file_id}
```

### 3. Query Your Data

```bash
curl -X POST http://localhost:8000/api/query/{file_id} \
  -H "Content-Type: application/json" \
  -d '{"question": "Show me the average sales by region"}'
```

### 4. Generate a Chart

```bash
curl -X POST http://localhost:8000/api/chart/{file_id} \
  -H "Content-Type: application/json" \
  -d '{"chart_types": ["bar"], "title": "Sales by Region"}'
```

### 5. Generate a Report

```bash
curl -X POST http://localhost:8000/api/report/{file_id} \
  -H "Content-Type: application/json" \
  -d '{"title": "Quarterly Analysis", "include_charts": true}'
```

## Security Considerations

- File uploads are validated for type and size
- Code execution uses a security blacklist to prevent dangerous operations
- CORS is enabled for all origins in development - restrict in production
- Consider adding authentication for production deployments

## Development

### Running Tests

```bash
pytest
```

### Hot Reload

```bash
uvicorn web.main:app --host 0.0.0.0 --port 8000 --reload
```

## Troubleshooting

### Azure OpenAI Not Working

1. Verify environment variables are set correctly
2. Check that your Azure OpenAI resource is deployed
3. Verify the deployment name matches your model deployment

## How LLM Is Used (Important)

The LLM is used to **plan** how to analyze the data using pandas-mcp-server capabilities:

- Select the most relevant sheet (for Excel)
- Map user terms to the closest matching column names from metadata
- Choose an analysis intent (preview / describe / groupby+agg / correlation / etc)

The backend then generates **deterministic pandas code from the plan** and executes it through the server's safe execution layer.
This means the LLM does **not** directly output executable pandas code.

## Multi-Sheet Excel

- Metadata includes `sheet_names` and per-sheet columns.
- Query endpoint supports optional sheet selection fields:
  - `sheet_name`: string
  - `sheet_index`: integer (0-based)

### File Upload Fails

1. Check file size is under 100MB
2. Verify file extension is .csv, .xlsx, or .xls
3. Check write permissions on web/uploads/ directory

### Charts Not Displaying

1. Ensure Chart.js CDN is accessible
2. Check that data has the correct format
3. Verify the chart type is supported (bar, line, pie)

## License

MIT License
