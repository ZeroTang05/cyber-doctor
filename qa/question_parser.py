"""问答类型判断函数：优先匹配明确指令关键词，其余交由大模型分类并统一映射到意图枚举。"""

from icecream import ic

from client.clientfactory import Clientfactory
from qa.prompt_templates import get_question_parser_prompt
from qa.purpose_type import purpose_map, userPurposeType


# 这些类别允许由大模型分类结果直接映射；未包含的类别（如问候语）统一按普通文本问答处理。
_MODEL_ROUTABLE_LABELS = frozenset({
    "图片生成",
    "视频生成",
    "PPT生成",
    "Word生成",
    "音频生成",
    "深度研究",
    "文本生成",
    "网络搜索",
    "基于知识库",
    "基于知识图谱",
})


def parse_question(question: str, image_url=None) -> userPurposeType:
    """结合明确关键词规则与大模型分类结果返回问题意图类型。"""
    q = (question or "").strip()
    q_lower = q.lower()

    if "根据知识库" in q:
        return purpose_map["基于知识库"]

    if "根据知识图谱" in q:
        return purpose_map["基于知识图谱"]

    if "深度研究" in q:
        return purpose_map["深度研究"]

    if "搜索" in q:
        return purpose_map["网络搜索"]

    if "word" in q_lower and ("生成" in q or "制作" in q):
        return purpose_map["Word生成"]

    if "ppt" in q_lower and ("生成" in q or "制作" in q):
        return purpose_map["PPT生成"]

    if image_url is not None:
        return purpose_map["图片描述"]

    if any(keyword in q for keyword in ("生成图片", "生成一张图片", "生成图像", "画一张", "画一幅")):
        return purpose_map["图片生成"]

    # 其余自然语言表述交由大模型分类
    prompt = get_question_parser_prompt(q)
    response = (Clientfactory().get_client().chat_with_ai(prompt) or "").strip(" \t\r\n。，.,：:")
    ic("大模型分类结果：" + response)

    if q and response in _MODEL_ROUTABLE_LABELS:
        return purpose_map[response]

    return purpose_map["其他"]
