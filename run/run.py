#!/usr/bin/env python3
"""Open AgentRelay's local Web configuration from any working directory."""
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from scripts.installer import ensure_web_environment
from scripts.config_server import run_web_configurator


if __name__ == "__main__":
    ensure_web_environment()
    run_web_configurator()
