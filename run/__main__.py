"""允许在 AgentRelay-Hub 根目录直接运行 `python3 run`。"""
from __future__ import annotations

from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().parent / "run.py"), run_name="__main__")
