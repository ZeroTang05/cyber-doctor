'''创建主模型和专用能力使用的 OpenAI SDK 客户端。'''

from client.openai_client import (
    OpenAIChatClient,
    get_openai_client,
    resolve_model_config,
)
from qa.purpose_type import userPurposeType


class Clientfactory:
    def get_client(self):
        """获取主模型的通用聊天客户端。"""
        return OpenAIChatClient()

    @staticmethod
    def get_special_client(client_type: str):
        """按功能返回专用配置覆盖后的 OpenAI SDK 客户端。"""
        capability = {
            userPurposeType.ImageGeneration: "img_gen",
            userPurposeType.ImageDescribe: "img_describe",
            userPurposeType.Video: "video_gen",
        }.get(client_type, "llm")
        return get_openai_client(capability)

    @staticmethod
    def get_special_model(client_type: str) -> str:
        """返回功能对应的模型名称。"""
        capability = {
            userPurposeType.ImageGeneration: "img_gen",
            userPurposeType.ImageDescribe: "img_describe",
            userPurposeType.Video: "video_gen",
        }.get(client_type, "llm")
        return resolve_model_config(capability).model_name
