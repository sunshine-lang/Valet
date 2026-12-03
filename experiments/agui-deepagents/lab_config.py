"""Model settings for the experiment. The chat page already speaks this shape."""

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


def normalize_api_base(value: str) -> str:
    text = value.strip().rstrip("/")
    suffix = "/chat/completions"
    if text.endswith(suffix):
        text = text[: -len(suffix)].rstrip("/")
    return text


PROVIDERS = (
    {
        "id": "siliconflow",
        "name": "硅基流动",
        "base_url": "https://api.siliconflow.cn/v1",
        "docs_url": "https://cloud.siliconflow.cn/account/ak",
        "env_key": "SILICONFLOW_API_KEY",
        "models": (
            {
                "id": "Qwen/Qwen3.8-27B",
                "label": "Qwen3.8 27B",
                "description": "支持工具调用",
                "tools": True,
                "image": False,
            },
            {
                "id": "deepseek-ai/DeepSeek-V4.1-Flash",
                "label": "DeepSeek V4.1 Flash",
                "description": "支持工具调用",
                "tools": True,
                "image": False,
            },
        ),
    },
    {
        "id": "custom",
        "name": "自定义",
        "base_url": "",
        "docs_url": "",
        "env_key": "",
        "models": (),
    },
)


def provider_row(provider_id: str):
    return next((row for row in PROVIDERS if row["id"] == provider_id), None)


class LabSettings(BaseModel):
    provider: str = "siliconflow"
    api_base: str = Field("", max_length=500)
    api_key: str = Field("", max_length=500)
    model: str = Field(default="Qwen/Qwen3.8-27B", min_length=1, max_length=128)
    tool_calling: bool = True
    image_input: bool = False
    thinking: bool = False
    thinking_effort: Literal["off", "low", "medium", "high", "max"] = "off"
    custom_protocol: bool = False
    max_input_tokens: int | None = Field(None, ge=1, le=2_000_000)
    max_output_tokens: int | None = Field(None, ge=1, le=2_000_000)
    system_prompt: str = Field("", max_length=8000)
    temperature: float = Field(0.3, ge=0, le=2)
    max_steps: int = Field(8, ge=1, le=20)
    run_timeout_s: int = Field(900, ge=1, le=3600)
    stream_idle_s: int = Field(90, ge=1, le=300)
    max_consecutive_failures: int = Field(3, ge=1, le=10)
    enabled_tools: list[str] = Field(default_factory=list)
    installed_skills: list[str] | None = None

    @model_validator(mode="before")
    @classmethod
    def default_effort_from_thinking_flag(cls, data: Any) -> Any:
        if (
            isinstance(data, dict)
            and "thinking_effort" not in data
            and data.get("thinking") is False
        ):
            return {**data, "thinking_effort": "off"}
        return data

    @model_validator(mode="after")
    def sync_capabilities(self) -> "LabSettings":
        self.thinking = self.thinking_effort != "off"
        if self.provider == "custom":
            return self
        row = provider_row(self.provider)
        if row is None:
            return self
        model = next((item for item in row["models"] if item["id"] == self.model), None)
        if model is None:
            return self
        self.tool_calling = model["tools"]
        self.image_input = model["image"]
        self.custom_protocol = False
        return self

    @field_validator("provider")
    @classmethod
    def known_provider(cls, value: str) -> str:
        provider_id = value.strip() or "siliconflow"
        if provider_row(provider_id) is None:
            raise ValueError("未知的模型供应商")
        return provider_id

    @field_validator("model")
    @classmethod
    def strip_model(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("请填写模型名称")
        return stripped

    @field_validator("api_base")
    @classmethod
    def strip_api_base(cls, value: str) -> str:
        return normalize_api_base(value)

    @field_validator("api_key")
    @classmethod
    def strip_api_key(cls, value: str) -> str:
        return value.strip()

    def public_dict(self) -> dict[str, Any]:
        data = self.model_dump()
        key = data.pop("api_key")
        data["api_key_set"] = bool(key)
        return data

    def snapshot_dict(self) -> dict[str, Any]:
        data = self.model_dump()
        data.pop("api_key", None)
        return data
