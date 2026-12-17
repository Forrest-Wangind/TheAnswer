# -*- coding: utf-8 -*-
"""启动入口：python3 run.py [--port 8849]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from server.app import main  # noqa: E402

if __name__ == "__main__":
    main()
