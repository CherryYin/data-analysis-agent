"""FastAPI main application for pandas-mcp-web service."""
import os
import logging
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse
import uvicorn

from web.paths import UPLOAD_DIR, REPORTS_DIR, CHARTS_DIR
from web.api import api_router
from web import mcp_client

# Setup logging
def setup_logging():
    """Configure logging for the web service."""
    log_dir = os.path.join(os.path.dirname(__file__), '..', 'logs')
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, 'web_service.log')

    # Create formatter
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    # File handler with rotation
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5 * 1024 * 1024,  # 5MB
        backupCount=3,
        encoding='utf-8'
    )
    file_handler.setFormatter(formatter)

    # Console handler
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    # Configure root logger
    logging.basicConfig(
        level=logging.INFO,
        handlers=[file_handler, console_handler]
    )

    return log_file


# ---------------------------------------------------------------------------
# Application lifespan – start / stop the MCP server subprocess
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage the MCP client connection for the whole app lifetime."""
    logger = logging.getLogger(__name__)
    logger.info("Starting MCP client (pandas-mcp-server subprocess)…")
    await mcp_client.startup(charts_dir=CHARTS_DIR)
    try:
        yield
    finally:
        logger.info("Stopping MCP client…")
        await mcp_client.shutdown()


# Create FastAPI app
app = FastAPI(
    title="Pandas MCP Web Service",
    description="Web interface for pandas data analysis with natural language queries",
    version="1.0.0",
    lifespan=lifespan,
)

# Setup CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify exact origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include API router
app.include_router(api_router)

# Mount static files
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), 'frontend')

# Ensure frontend directory exists
os.makedirs(FRONTEND_DIR, exist_ok=True)
os.makedirs(os.path.join(FRONTEND_DIR, 'css'), exist_ok=True)
os.makedirs(os.path.join(FRONTEND_DIR, 'js'), exist_ok=True)

# Mount static directories
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")
app.mount("/reports", StaticFiles(directory=REPORTS_DIR), name="reports")
app.mount("/charts", StaticFiles(directory=CHARTS_DIR), name="charts")
app.mount("/css", StaticFiles(directory=os.path.join(FRONTEND_DIR, 'css')), name="css")
app.mount("/js", StaticFiles(directory=os.path.join(FRONTEND_DIR, 'js')), name="js")


@app.get("/", response_class=HTMLResponse)
async def root():
    """Serve the main frontend page."""
    index_path = os.path.join(FRONTEND_DIR, 'index.html')
    if os.path.exists(index_path):
        return FileResponse(index_path)
    else:
        return HTMLResponse(content="""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Pandas MCP Web Service</title>
            <style>
                body {
                    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                    max-width: 800px;
                    margin: 50px auto;
                    padding: 20px;
                    background: #f5f5f5;
                }
                .container {
                    background: white;
                    padding: 40px;
                    border-radius: 12px;
                    box-shadow: 0 2px 10px rgba(0,0,0,0.1);
                }
                h1 { color: #2c3e50; }
                .endpoint {
                    background: #f8f9fa;
                    padding: 15px;
                    margin: 10px 0;
                    border-radius: 5px;
                    border-left: 4px solid #3498db;
                }
                code {
                    background: #e8f4fd;
                    padding: 2px 6px;
                    border-radius: 3px;
                    font-family: Consolas, monospace;
                }
            </style>
        </head>
        <body>
            <div class="container">
                <h1>Pandas MCP Web Service</h1>
                <p>Welcome to the Pandas MCP Web Service API.</p>
                <h2>API Endpoints</h2>
                <div class="endpoint">
                    <strong>GET /api/files</strong><br>
                    List all uploaded files
                </div>
                <div class="endpoint">
                    <strong>POST /api/upload</strong><br>
                    Upload a CSV or Excel file
                </div>
                <div class="endpoint">
                    <strong>GET /api/metadata/{file_id}</strong><br>
                    Get file metadata
                </div>
                <div class="endpoint">
                    <strong>POST /api/query/{file_id}</strong><br>
                    Query file using natural language
                </div>
                <div class="endpoint">
                    <strong>POST /api/chart/{file_id}</strong><br>
                    Generate chart from file data
                </div>
                <div class="endpoint">
                    <strong>POST /api/report/{file_id}</strong><br>
                    Generate analysis report
                </div>
                <div class="endpoint">
                    <strong>DELETE /api/file/{file_id}</strong><br>
                    Delete uploaded file
                </div>
                <h2>Documentation</h2>
                <p>Visit <code>/docs</code> for interactive API documentation.</p>
            </div>
        </body>
        </html>
        """, status_code=200)


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "pandas-mcp-web"}


# Error handlers
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler."""
    logger = logging.getLogger(__name__)
    logger.error(f"Unhandled exception: {exc}")

    return {
        "detail": f"Internal server error: {str(exc)}"
    }, 500


def main():
    """Run the FastAPI application."""
    log_file = setup_logging()
    logger = logging.getLogger(__name__)
    logger.info(f"Starting Pandas MCP Web Service...")
    logger.info(f"Log file: {log_file}")

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_level="info"
    )


if __name__ == "__main__":
    main()
