'''大模型特征工程，让大模型输出json格式的数据'''
import json
from typing import List, Dict
import re

from client.clientfactory import Clientfactory

# 输出格式
__output_format = json.dumps({
    "title": "example title",
    "pages": [
        {
            "title": "title for page 1",
            "content": [
                {
                    "title": "title for paragraph 1",
                    "description": "detail for paragraph 1",
                },
                {
                    "title": "title for paragraph 2",
                    "description": "detail for paragraph 2",
                },
            ],
        },
        {
            "title": "title for page 2",
            "content": [
                {
                    "title": "title for paragraph 1",
                    "description": "detail for paragraph 1",
                },
                {
                    "title": "title for paragraph 2",
                    "description": "detail for paragraph 2",
                },
                {
                    "title": "title for paragraph 3",
                    "description": "detail for paragraph 3",
                },
            ],
        },
    ],
}, ensure_ascii=True)

_GENERATE_PPT_PROMPT_ = f'''请你根据用户要求生成ppt的详细内容，不要省略。按这个JSON格式输出{__output_format}，只能返回JSON，且JSON不要用```包裹，不要返回markdown格式'''

def parse_ppt_json(result: str) -> Dict:
    """清理模型包裹的 Markdown，并校验结构化 JSON。"""
    if not isinstance(result, str) or not result.strip():
        raise ValueError("PPT 内容模型没有返回可用正文")
    cleaned = re.sub(r"\x60{3}(?:json)?", "", result, flags=re.IGNORECASE).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("PPT 内容模型没有返回完整 JSON")
    try:
        parsed = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError as error:
        raise ValueError("PPT 内容模型返回的 JSON 无法解析") from error
    return parsed


def __construct_messages(question: str, history: List[List | None]) -> List[Dict[str, str]]:
    messages = [
        {"role": "system",
         "content": "你现在扮演信息抽取的角色，要求根据用户输入和AI的回答，正确提取出信息。"}]

    for user_input, ai_response in history:
        messages.append({"role": "user", "content": user_input})
        messages.append(
            {"role": "assistant", "content": repr(ai_response)})
    messages.append({"role": "system", "content": question})
    messages.append({"role": "user", "content": _GENERATE_PPT_PROMPT_})

    return messages

def stream_ppt_content(question: str, history: List[List | None] | None = None):
    """流式请求大模型生成 PPT 结构 JSON，供界面实时展示思考过程。"""
    messages = __construct_messages(question, history or [])
    return Clientfactory().get_client().chat_using_messages_stream(messages)


# 生成ppt的文字内容，并对格式进行检查修改
def generate_ppt_content(question: str,
                         history: List[List | None] | None = None) -> str:
    messages = __construct_messages(question, history or [])
    result = Clientfactory().get_client().chat_using_messages(messages)
    return json.dumps(parse_ppt_json(result), ensure_ascii=False)





