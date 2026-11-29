'''联网搜索的RAG检索模型类'''
from model.model_base import Modelbase
from model.model_base import ModelStatus

import os
from env import get_app_root

os.environ["MODELSCOPE_CACHE"] = os.path.join(get_app_root(), ".models", "modelscope")
os.environ["HF_HOME"] = os.path.join(get_app_root(), ".models", "huggingface")

from langchain_huggingface import HuggingFaceEmbeddings
from langchain_core.vectorstores import VectorStoreRetriever
from langchain_community.document_loaders import DirectoryLoader, MHTMLLoader, BSHTMLLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores.faiss import FAISS

from config.config import Config
from modelscope.hub.snapshot_download import snapshot_download

# 检索模型
class InternetModel(Modelbase):
    
    _retriever: VectorStoreRetriever

    def __init__(self,*args,**krgs):
        super().__init__(*args,**krgs)

        config = Config.get_instance()
        revision = config.get_with_nested_params("model", "embedding", "model-version")
        # 演示仅使用已经下载的项目缓存，不发起模型下载。
        self._embedding_model_path = snapshot_download(
            config.get_with_nested_params("model", "embedding", "model-name"),
            revision=revision,
            cache_dir=os.path.join(get_app_root(), config.get_with_nested_params("model", "embedding", "model-path")),
            local_files_only=True,
        )
        self._text_splitter = RecursiveCharacterTextSplitter
        embedding_device = config.get_with_nested_params("model", "embedding", "device")
        self._embedding = HuggingFaceEmbeddings(
            model_name=self._embedding_model_path,
            model_kwargs={"device": embedding_device},
        )
        self._data_path = os.path.join(get_app_root(), "data/cache/internet")
        
        #self._logger: Logger = Logger("rag_retriever")

    # 建立向量库
    def build(self):
        # 加载html文件
        html_loader = DirectoryLoader(self._data_path, glob="**/*.html", loader_cls=BSHTMLLoader, loader_kwargs={"open_encoding": "utf-8"}, silent_errors=True, use_multithreading=True)
        html_docs = html_loader.load()
        
        mhtml_loader = DirectoryLoader(self._data_path, glob="**/*.mhtml", loader_cls=MHTMLLoader, silent_errors=True, use_multithreading=True)
        mhtml_docs = mhtml_loader.load()
        
        
        #合并文档
        docs =  html_docs + mhtml_docs
        
        # 创建一个 RecursiveCharacterTextSplitter 对象，用于将文档分割成块，chunk_size为最大块大小，chunk_overlap块之间可以重叠的大小
        text_splitter = RecursiveCharacterTextSplitter(chunk_size=2000, chunk_overlap=100)
        splits = text_splitter.split_documents(docs)
        
        # 使用 FAISS 创建一个向量数据库，存储分割后的文档及其嵌入向量
        vectorstore = FAISS.from_documents(documents=splits, embedding=self._embedding)
        # 将向量存储转换为检索器，设置检索参数 k 为 6，即返回最相似的 6 个文档
        self._retriever = vectorstore.as_retriever(search_kwargs={"k": 6})
        

        
    @property
    def retriever(self)-> VectorStoreRetriever:
        self.build()
        return self._retriever

INSTANCE = InternetModel()
