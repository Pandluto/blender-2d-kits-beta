#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep existing MCP client configurations working after the agent/ move."""
from pathlib import Path
import runpy


if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).resolve().parents[1] / 'agent/mcp/server.py'), run_name='__main__')
