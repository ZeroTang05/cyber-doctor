'''大模型特征工程，让大模型输出json格式的数据'''
import json
import re
from typing import List, Dict
from client.clientfactory import Clientfactory

# 模拟一个用于生成 docx 内容的 JSON 模板
__output_format_docx = json.dumps({
    "title": "example title",
    "sections": [
        {
            "heading": "Section 1",
            "paragraphs": [
                {
                    "heading": "Paragraph 1",
                    "content": "Details of paragraph 1"
                },
                {
                    "heading": "Paragraph 2",
                    "content": "Details of paragraph 2"
                }
            ]
        },
        {
            "heading": "Section 2",
            "paragraphs": [
                {
                    "heading": "Paragraph 1",
                    "content": "Details of paragraph 1"
                },
                {
                    "heading": "Paragraph 2",
                    "content": "Details of paragraph 2"
                },
                {
                    "heading": "Paragraph 3",
                    "content": "Details of paragraph 3"
                }
            ]
        }
    ]
}, ensure_ascii=True)

# 定义一个 prompt 用于生成 docx 内容
_GENERATE_DOCX_PROMPT_ = f'''请你根据用户要求生成docx的详细内容，不要省略。按这个JSON格式输出{__output_format_docx}，只能返回JSON，且JSON不要用```包裹，不要返回markdown格式'''

# 构造消息函数，历史记录被包括在内
def __construct_messages_docx(question: str, history: List[List | None]) -> List[Dict[str, str]]:
    messages = [
        {"role": "system",
         "content": "你现在扮演信息抽取的角色，要求根据用户输入和AI的回答，正确提取出信息。"}]

    for user_input, ai_response in history:
        messages.append({"role": "user", "content": user_input})
        messages.append(
            {"role": "assistant", "content": repr(ai_response)})
    messages.append({"role": "system", "content": question})
    messages.append({"role": "user", "content": _GENERATE_DOCX_PROMPT_})

    return messages

def parse_docx_json(raw_text: str) -> Dict:
    """清洗大模型返回的 Word 文档内容并解析为 JSON 字典。"""
    cleaned = re.sub(r"```(?:json)?", "", raw_text or "", flags=re.IGNORECASE).replace("`", "").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidate = cleaned[start : end + 1]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    index_of_last = cleaned.rfind('"')
    if index_of_last != -1:
        repaired = cleaned[start if start != -1 else 0 : index_of_last + 1] + "}]}]}"
        return json.loads(repaired)
    return json.loads(cleaned)


def stream_docx_content(question: str, history: List[List | None] | None = None):
    """流式请求大模型生成 Word 文档结构 JSON，供界面实时展示思考过程。"""
    messages = __construct_messages_docx(question, history or [])
    return Clientfactory().get_client().chat_using_messages_stream(messages)


# 生成 docx 内容的函数
def generate_docx_content(question: str,
                         history: List[List | None] | None = None) -> str:
    messages = __construct_messages_docx(question, history or [])
    result = Clientfactory().get_client().chat_using_messages(messages) or ""
    return json.dumps(parse_docx_json(result), ensure_ascii=False)
