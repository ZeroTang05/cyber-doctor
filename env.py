"""读取项目配置。

所有配置值都直接从项目根目录的 ``.env`` 文件解析，避免被宿主进程的
环境变量覆盖。
"""

import os
from pathlib import Path

from dotenv import dotenv_values


_ENV_FILE = Path(__file__).resolve().parent / ".env"


def get_app_root():
    return os.getcwd()


def get_env_value(key):
    """从项目根目录的 ``.env`` 文件读取一个配置值。"""
    value = dotenv_values(_ENV_FILE, interpolate=False).get(key)
    return value.strip() if isinstance(value, str) and value.strip() else None
