"""Startup script for Pandas MCP Web Service."""
import os
import sys

# Add workspace root and server root to path to enable imports
workspace_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if workspace_root not in sys.path:
    sys.path.insert(0, workspace_root)

server_root = os.path.join(workspace_root, "pandas-mcp-server")
if os.path.isdir(server_root) and server_root not in sys.path:
    sys.path.insert(0, server_root)

from web.main import main

if __name__ == "__main__":
    main()
