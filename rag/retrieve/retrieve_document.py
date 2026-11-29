"""本地知识库文档检索与格式化。"""
from pathlib import Path
from typing import List, Tuple

from langchain_core.documents import Document

from model.RAG.retrieve_service import retrieve


def format_docs(docs: List[Document]) -> str:
    """将检索到的文档片段拼装为模型参考上下文，仅展示文件名。"""
    chunks = []
    for doc in docs:
        source = doc.metadata.get("source") or ""
        filename = Path(source).name if source else "未知文档"
        chunks.append(f"文件：{filename}\n{doc.page_content}")
    return "\n-------------分割线--------------\n".join(chunks)


def retrieve_docs(question: str) -> Tuple[List[Document], str]:
    """根据用户问题检索本地知识库并返回文档列表与拼接上下文。"""
    docs = retrieve(question)
    _context = format_docs(docs)
    print(f"RAG retrieved {len(docs)} chunks:\n{_context}", flush=True)
    return (docs, _context)
