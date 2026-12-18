"""MVP 的全部配置：一个模型、一个地址、一个数据库。"""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[4]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env", ".env"), extra="ignore")

    api_key: str = ""
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    model: str = "qwen-plus"
    database_url: str = f"sqlite+aiosqlite:///{ROOT / 'data' / 'mvp.db'}"
    web_origin: str = "http://localhost:5173"
    max_steps: int = 8


@lru_cache
def get_settings() -> Settings:
    return Settings()
