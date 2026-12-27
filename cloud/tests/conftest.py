"""测试环境的最小会话密钥与临时目录。"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

os.environ.setdefault("SESSION_SECRET", "unit-test-session-secret-key")
# 每次会话使用独立目录，避免沙箱环境下系统临时目录或旧 pytest 目录触发 mkdir 冲突
_test_tmp = Path(__file__).resolve().parents[1] / ".pytest_tmp" / f"run-{int(time.time() * 1000)}"
_test_tmp.mkdir(parents=True, exist_ok=True)
tempfile.tempdir = str(_test_tmp)
