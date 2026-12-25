#!/usr/bin/env python
"""
Launcher for the MCP server. Hosts (Claude Desktop, MCP Inspector, our agent) run this file.

  python run_mcp.py                                  # start the server over stdio
  python run_mcp.py --print-config you@example.com   # print the Claude Desktop config block
"""
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))  # so `import app` works no matter which directory the host starts us in


def print_config(email: str) -> None:
    block = {
        "mcpServers": {
            "job-hunt-agent": {
                "command": sys.executable,  # this venv's Python, absolute path
                "args": [str(BACKEND / "run_mcp.py")],
                "env": {"JOBAGENT_USER_EMAIL": email},
            }
        }
    }
    print(json.dumps(block, indent=2))


if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "--print-config":
        if len(sys.argv) < 3:
            sys.exit("usage: python run_mcp.py --print-config you@example.com")
        print_config(sys.argv[2])
    else:
        from app.mcp_server import main

        main()
