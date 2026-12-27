"""测试环境的最小会话密钥，避免导入应用时依赖部署侧 .env。"""

from __future__ import annotations

import os

os.environ.setdefault("SESSION_SECRET", "unit-test-session-secret-key")
