"""统一的 OpenAI SDK 客户端和模型配置解析。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from openai import OpenAI, Stream
from openai.types.chat import ChatCompletion, ChatCompletionChunk

from env import get_env_value


ModelCapability = Literal["llm", "img_gen", "img_describe", "video_gen"]
DEFAULT_MAX_OUTPUT_TOKENS = 20480


@dataclass(frozen=True)
class ModelConfig:
    """一个 OpenAI 兼容模型所需的最小配置。"""

    base_url: str
    model_name: str
    api_key: str


_MAIN_ENV = {
    "base_url": ("LLM_BASE_URL",),
    "model_name": ("LLM_MODEL_NAME",),
    "api_key": ("LLM_API_KEY",),
}

_SPECIAL_ENV = {
    "img_gen": {
        "base_url": ("IMG_GEN_BASE_URL",),
        "model_name": ("IMG_GEN_MODEL_NAME",),
        "api_key": ("IMG_GEN_API_KEY",),
    },
    "img_describe": {
        "base_url": ("IMG_DESCRIBE_BASE_URL",),
        "model_name": ("IMG_DESCRIBE_MODEL_NAME",),
        "api_key": ("IMG_DESCRIBE_API_KEY",),
    },
    "video_gen": {
        "base_url": ("VIDEO_GEN_BASE_URL",),
        "model_name": ("VIDEO_GEN_MODEL_NAME",),
        "api_key": ("VIDEO_GEN_API_KEY",),
    },
}


def _first_configured(names: tuple[str, ...]) -> str:
    for name in names:
        value = (get_env_value(name) or "").strip()
        if value:
            return value
    return ""


def resolve_model_config(capability: ModelCapability = "llm") -> ModelConfig:
    """按专用配置优先、主模型配置兜底的顺序解析模型配置。"""
    if capability not in ("llm", "img_gen", "img_describe", "video_gen"):
        raise ValueError(f"不支持的模型能力：{capability}")

    overrides = _SPECIAL_ENV.get(capability, {})
    values = {
        field: _first_configured(overrides.get(field, ()) + _MAIN_ENV[field])
        for field in ("base_url", "model_name", "api_key")
    }
    missing = {
        "base_url": "LLM_BASE_URL",
        "model_name": "LLM_MODEL_NAME",
        "api_key": "LLM_API_KEY",
    }
    for field, value in values.items():
        if not value:
            raise ValueError(f"请在 .env 中配置 {missing[field]}，或对应能力的专用配置")
    return ModelConfig(**values)


def get_openai_client(capability: ModelCapability = "llm") -> OpenAI:
    """创建指定能力使用的 OpenAI SDK 客户端。"""
    config = resolve_model_config(capability)
    return OpenAI(api_key=config.api_key, base_url=config.base_url, max_retries=0)


class OpenAIChatClient:
    """对现有问答调用提供统一的 OpenAI SDK 封装。"""

    def __init__(self) -> None:
        self.config = resolve_model_config("llm")
        self.client = OpenAI(
            api_key=self.config.api_key,
            base_url=self.config.base_url,
            max_retries=0,
        )

    @property
    def model_name(self) -> str:
        return self.config.model_name

    def chat_with_ai(self, prompt: str) -> str:
        response = self.client.with_options(timeout=180.0).chat.completions.create(
            model=self.model_name,
            messages=[{"role": "user", "content": prompt}],
            top_p=0.7,
            temperature=0.95,
            max_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
        )
        content = response.choices[0].message.content
        if not content:
            raise ValueError("主模型未返回可用正文")
        return content

    def chat_with_ai_stream(
        self, prompt: str, history: list[list[str]] | None = None
    ) -> ChatCompletion | Stream[ChatCompletionChunk]:
        response = self.client.with_options(timeout=180.0).chat.completions.create(
            model=self.model_name,
            messages=self.construct_message(prompt, history or []),
            top_p=0.7,
            temperature=0.95,
            max_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
            stream=True,
        )
        return response

    @staticmethod
    def construct_message(
        prompt: str, history: list[list[str]] | None = None
    ) -> list[dict[str, str]]:
        messages = [
            {
                "role": "system",
                "content": "你是一个乐于解答各种问题的助手，你的任务是为用户提供专业、准确、有见地的回答。",
            }
        ]
        for user_input, ai_response in history or []:
            messages.append({"role": "user", "content": user_input})
            messages.append({"role": "assistant", "content": repr(ai_response)})
        messages.append({"role": "user", "content": prompt})
        return messages

    def chat_using_messages(self, messages: list[dict]) -> str:
        response = self.client.with_options(timeout=120.0).chat.completions.create(
            model=self.model_name,
            messages=messages,
            top_p=0.7,
            temperature=0.2,
            max_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
        )
        content = response.choices[0].message.content
        if not content:
            raise ValueError("主模型未返回可用正文")
        return content

    def chat_using_messages_stream(
        self, messages: list[dict]
    ) -> Stream[ChatCompletionChunk]:
        """流式生成文档与语音文案，供界面逐步显示思考过程。"""
        return self.client.with_options(timeout=180.0).chat.completions.create(
            model=self.model_name,
            messages=messages,
            top_p=0.7,
            temperature=0.2,
            max_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
            stream=True,
        )
