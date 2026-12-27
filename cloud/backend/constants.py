"""云端业务常量与枚举。"""

from __future__ import annotations

import re
from decimal import Decimal
from enum import Enum

# 站点与桩编号统一使用大写字母、数字和连字符，便于现场扫码与人工核对
SITE_CODE_PATTERN = re.compile(r"^[A-Z0-9-]{3,24}$")
TRANSFORMER_LIMIT_MIN_KW = Decimal("30.00")
TRANSFORMER_LIMIT_MAX_KW = Decimal("2000.00")
CHARGER_RATED_MIN_KW = Decimal("3.50")
CHARGER_RATED_MAX_KW = Decimal("60.00")
# 功率统一保留2位小数，避免二进制浮点在累计配额时产生漂移
KW_QUANT = Decimal("0.01")
# 电量统一保留3位小数
KWH_QUANT = Decimal("0.001")


class ChargerStatus(str, Enum):
    IDLE = "idle"
    QUEUED = "queued"
    CHARGING = "charging"
    PROTECTED = "protected"
    LOCKED = "locked"


class StageConstraint(str, Enum):
    CC_CV = "cc_cv"


CHARGER_STATUS_VALUES = tuple(item.value for item in ChargerStatus)
STAGE_CONSTRAINT_VALUES = tuple(item.value for item in StageConstraint)
