<h1 align="center">「赛博华佗」🩺 cyber-doctor 你的健康小管家</h1>

<p align="center">
  <img src="README/cover.jpg" alt="赛博华佗 cyber-doctor · 开源健康知识助手" width="100%" />
</p>

<p align="center">
  <strong>基于大模型与 Agent 工具路由的智能健康知识助手，把 RAG、医学知识图谱、联网搜索与多模态理解放进同一个对话入口。</strong>
</p>

<p align="center">
  <a href="https://github.com/ZeroTang05/cyber-doctor/stargazers"><img alt="GitHub Repo stars" src="https://img.shields.io/github/stars/ZeroTang05/cyber-doctor?style=social" /></a>
  <a href="https://github.com/ZeroTang05/cyber-doctor/network/members"><img alt="GitHub forks" src="https://img.shields.io/github/forks/ZeroTang05/cyber-doctor?style=social" /></a>
  <a href="https://github.com/ZeroTang05/cyber-doctor/graphs/contributors"><img alt="GitHub contributors" src="https://img.shields.io/github/contributors/ZeroTang05/cyber-doctor" /></a>
  <a href="https://github.com/ZeroTang05/cyber-doctor/issues"><img alt="GitHub issues" src="https://img.shields.io/github/issues/ZeroTang05/cyber-doctor" /></a>
  <a href="LICENSE"><img alt="License GPL-3.0" src="README/License-GPLv3-blue.svg" /></a>
</p>

<p align="center">
  <a href="#界面展示">界面展示</a> ·
  <a href="#核心功能展示">核心功能</a> ·
  <a href="#技术架构与路线">技术架构</a> ·
  <a href="#快速启动">快速启动</a> ·
  <a href="#项目现状与一点碎碎念">碎碎念</a> ·
  <a href="https://www.bilibili.com/video/BV1CU2aYpEn2">B站初版演示</a> ·
  <a href="./README_en.md">English</a>
</p>

<p align="center">
  <video src="README/v2/demo.mp4" poster="README/v2/home.png" controls width="100%"></video>
</p>

<details>
  <summary>查看 GIF 兼容预览 / 视频链接</summary>

<p align="center">
    <img src="README/v2/demo.gif" alt="赛博华佗实机运行演示动画" width="760" />
  </p>

<p align="center">
    <a href="README/v2/demo.mp4">本地 MP4 演示视频（4.3 MB）</a> ·
    <a href="https://www.bilibili.com/video/BV1CU2aYpEn2">B 站初版完整演示（BV1CU2aYpEn2）</a>
  </p>
</details>

<p align="center">
  <strong>如果赛博华佗的代码结构或踩坑记录对你有帮助，欢迎点一个 Star，让更多做 Agent / RAG / KG-RAG 的同学看到它。</strong>
</p>

> 赛博华佗是一个面向健康知识问答与医学资料解读的开源助手。用户在统一界面内输入文字、上传体检报告图片或切换语音模式，系统通过两级意图路由按需调度本地知识库、Neo4j 医学图谱、联网搜索或多模态理解工具并流式返回结果。

## 项目背景

医疗资源不平衡一直以来是社会关注的重点问题。在相对欠发达地区，想要获得可靠的医疗科普与初步咨询往往费时费力。这个项目最初起步于我们小组的**东南大学暑期实训课程**，当时就想借着多模态大模型的发展，做一个面向普通人的健康小助手，帮忙做一些基础的症状科普、体检报告解读和健康知识答疑。

狭义上，它是一个面向个人日常健康管理的对话工具；广义上，只要把里面的本地知识库和知识图谱替换成其他领域的数据，这套骨架也能直接迁移到别的垂直专业场景。

## 界面展示

<table width="100%">
  <tr>
    <td align="center" valign="middle">
      <img src="README/v2/home.png" width="100%" alt="赛博华佗 v2 主界面" />
      <br />
      <strong>统一对话主界面（Gradio 6）</strong>
      <br />
      <sub>左侧支持历史会话管理与文本/语音双模式切换，右侧集成高频健康快捷提问、思考过程折叠展示与多格式附件上传</sub>
    </td>
  </tr>
</table>

## 核心功能展示

目前 v2 版本主线聚焦在 **RAG**、**Knowledge Graph RAG**、**联网搜索（You.com + 自实现爬虫）** 和 **多模态理解（图片理解 + 语音输入输出）** 四大能力（仓库内亦保留了 PPT/Word 文档生成等历史扩展模块）。

### 功能演示

<table width="100%">
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="README/v2/rag.png" width="100%" alt="本地知识库 RAG 问答" />
      <br />
      <b>01 · 本地知识库 RAG</b>
      <br />
      <sub>LangChain 多格式加载 + CoROM 中文向量 + FAISS Top-6 召回，逐条标明本地来源文件名</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="README/v2/search.png" width="100%" alt="联网搜索 WHO 健康饮食建议" />
      <br />
      <b>02 · 联网搜索（You.com + 自实现爬虫）</b>
      <br />
      <sub>优先调用 You.com API，无密钥或限流自动回退百度 / Bing 爬虫，再经临时 FAISS 精排并附链接</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="README/v2/picture-qa.png" width="100%" alt="血常规五分类体检报告解读" />
      <br />
      <b>03 · 多模态图片理解</b>
      <br />
      <sub>上传血常规等体检报告，Pillow 识别格式转 Base64 交视觉模型分析异常指标与总体判断</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="README/v2/audio.png" width="100%" alt="语音输入与语音播报界面" />
      <br />
      <b>04 · 语音输入与语音输出</b>
      <br />
      <sub>pydub 转码 + 本地 Whisper 离线识别中文，Edge TTS 经医学符号与 Markdown 清洗后自然播报</sub>
    </td>
  </tr>
</table>

### Knowledge Graph RAG · 医学知识图谱对照

相比纯文本段落检索，图谱更擅长呈现疾病、症状、危险因素与健康管理措施之间的结构化关联。系统在 Neo4j 中维护医学实体网络，启动时将实体名载入 AC 自动机（`pyahocorasick`）实现毫秒级匹配，再用参数化 Cypher 语句查出双向关系交由大模型整理输出。

<table width="100%">
  <tr>
    <td width="64%" align="center" valign="middle">
      <img src="README/v2/kg.png" width="100%" alt="Neo4j 糖尿病医学知识图谱" />
      <br />
      <b>Neo4j 糖尿病知识图谱</b>
      <br />
      <sub>16 个医学节点 · 14 条关系边（健康管理 / 可能症状 / 危险因素 / 表现特点）</sub>
    </td>
    <td width="36%" align="center" valign="middle">
      <img src="README/v2/kg-qa.png" width="100%" alt="基于知识图谱生成的糖尿病管理建议" />
      <br />
      <b>图谱驱动问答结果</b>
      <br />
      <sub>按图谱关系逐条生成管理建议与风险提示</sub>
    </td>
  </tr>
</table>

## 技术架构与路线

系统采用 **Single-Agent + Tool Routing** 分层设计：前端采集文字、图片和语音，意图识别层走「规则优先 + 大模型少样本分类兜底」的两级策略，命中显式指令或图片附件时直接路由，其余自然语言提问经模型分类和白名单校验后，由映射表分发至对应工具模块执行。

```mermaid
flowchart LR
    A["Gradio 前端<br/>文字 / 图片 / 语音"] --> B["两级意图识别<br/>规则匹配 + LLM 分类"]
    B --> C["表驱动工具路由"]
    C --> D["RAG<br/>CoROM + FAISS"]
    C --> E["Knowledge Graph RAG<br/>AC 自动机 + Neo4j / Cypher"]
    C --> F["联网搜索<br/>You.com + 自实现爬虫 + 临时 RAG"]
    C --> G["多模态理解<br/>视觉模型 + Whisper / Edge TTS"]
    D --> H["LLM 整合上下文<br/>多会话流式输出"]
    E --> H
    F --> H
    G --> H
```

| 层次         | 技术栈与工程实现                                                                                                                        |
| ------------ | --------------------------------------------------------------------------------------------------------------------------------------- |
| 前端与并发   | Python 3.12、Gradio 6、自定义 CSS；`session_jobs.py` 实现多线程会话任务管理，按会话隔离流式状态与取消句柄                             |
| 模型接入层   | 工厂模式（`Clientfactory`）统一封装 OpenAI 兼容协议、MiniMax、智谱 AI 与 Ollama 本地模型                                              |
| 本地 RAG     | LangChain 多线程多格式加载、`RecursiveCharacterTextSplitter(2000, 100)`、ModelScope 本地 `CoROM` 中文向量模型、FAISS                |
| 知识图谱 RAG | Neo4j 5、`py2neo`、`pyahocorasick`（AC 多模式匹配自动机）、参数化 Cypher 双向关系查询                                               |
| 联网搜索     | You.com Search / Research API、`requests` + `BeautifulSoup4` 自实现百度 & Bing 爬虫（自动探测编码防 GBK 乱码）+ 临时 FAISS 二次精排 |
| 多模态理解   | Pillow + Base64 视觉理解；`pydub` + 本地 OpenAI Whisper（中文离线 ASR）+ `edge-tts` 多方言合成 + 医学符号/Unicode 白名单清洗流水线  |

## 快速启动

> [!NOTE]
> 环境要求 **Python 3.12** 与 **[uv](https://docs.astral.sh/uv/)**（自动管理虚拟环境与依赖锁文件）。使用语音输入和音频转码时，需要确保系统已安装 **FFmpeg** 并加入 `PATH`。

### 1. 拉取代码并同步环境

```bash
git clone https://github.com/ZeroTang05/cyber-doctor.git
cd cyber-doctor
```

**macOS / Linux：**

```bash
uv sync
cp .env.example .env
uv run python app.py
```

**Windows PowerShell：**

```powershell
uv sync
Copy-Item .env.example .env
uv run python app.py
```

启动后浏览器访问 [http://127.0.0.1:10032](http://127.0.0.1:10032)。

### 2. 配置大模型 API

复制 `.env.example` 为 `.env` 后按需配置：

- **OpenAI 兼容接口**（填写 `LLM_BASE_URL`、`LLM_API_KEY`、`MODEL_NAME`）：支持 [智谱 AI](https://open.bigmodel.cn/)、[豆包大模型](https://www.volcengine.com/experience/ark?utm_term=202502dsinvite&ac=DSASUQY5&rc=II9TBGSX)、[硅基流动](https://cloud.siliconflow.cn/i/VWOdVvvM)、[DeepSeek](https://platform.deepseek.com/)、[通义千问 Qwen](https://bailian.console.aliyun.com/)。
- **MiniMax**：配置 `MINIMAX_API_KEY`（或 `api_key_minimax`）并设置 `LLM_PROVIDER=minimax`（图片理解可设置 `IMAGE_DESCRIBE_PROVIDER=minimax`）。
- **Ollama 本地模型**：将 `LLM_BASE_URL` 指向 `http://127.0.0.1:11434/v1`。

> [!TIP]
> 如果还没申请 API，可以通过上面的邀请链接注册获取新人试用额度。团队本身缺少逐个申请和长期测试多家 API 的条件，遇到平台接口格式差异可能会出 bug，**欢迎提 Issue 和 PR 一起补全适配，你的反馈是对开源社区最直接的帮助。**

### 3. 可选模块配置

| 模块           | 配置说明                                                                                                                                                                           |
| -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 本地知识库 RAG | 将 PDF、Word、TXT、Markdown、CSV 或 HTML 资料放入 `konwledge-base/`（仓库自带高血压、糖尿病和健康生活示例）。首次触发自动从 ModelScope 下载 CoROM 并建索引。                     |
| 联网搜索       | 在 `.env` 中填入 `YOUCOM_API_KEY`（[申请地址](https://ydc-index.io/docs)）优先走 You.com API；未填写时自动回退至内置百度 / Bing 爬虫。                                          |
| 医学知识图谱   | 安装并启动 Neo4j 社区版，在 `config/config-web.yaml` 填好连接信息，在 `.env` 设置 `NEO4J_PASSWORD`，运行 `uv run python kg/import_medical_graph.py` 即可一键导入示例图谱。 |

<details>
<summary><strong>进阶：导入 OpenKG 大型医学知识图谱 <code>.dump</code> 文件（含避坑命令）</strong></summary>

推荐 Neo4j 安装教程：[Windows 安装教程](https://blog.csdn.net/jing_zhong/article/details/112557084) · [Docker 部署教程](https://cloud.baidu.com/article/3314714)

开源医学图谱推荐：[OpenKG](http://openkg.cn/datasets-type/) · [面向家庭常见疾病的知识图谱](http://data.openkg.cn/dataset/medicalgraph)（本项目初版使用该图谱，基本无需改动 `config/config-web.yaml`）。

1. 下载 `.dump` 文件并重命名为目标数据库名（如 `neo4j.dump`）
2. 停止 Neo4j 服务（Windows：`neo4j stop`；Linux：`sudo neo4j stop`）
3. 执行导入命令（这一步当年简中互联网上找半天都找不到对的命令😡）：

   ```bash
   neo4j-admin database load <database-name> --from-path=/path/to/dump-folder/ --overwrite-destination=true
   ```

   > [!WARNING]
   > `--overwrite-destination=true` 会覆盖目标数据库中的原有数据，执行前请先做好备份。
   >
4. 若提示版本格式需要迁移（`Use the 'neo4j-admin database migrate' command`），继续执行：

   ```bash
   neo4j-admin database migrate
   ```
5. 重新启动 Neo4j 服务（`neo4j start` / `sudo neo4j start`）。

</details>

<details>
<summary><strong>查看完整项目目录结构</strong></summary>

```text
cyber-doctor/
├── .env / .env.example             # 环境变量与模板
├── app.py                          # 主入口：Gradio 界面、语音识别与多模态交互
├── interface.css                   # 前端自定义样式表
├── session_jobs.py                 # 多线程多会话后台任务管理器（状态隔离与流取消）
├── env.py                          # .env 读取封装
├── pyproject.toml                  # uv 项目元数据与依赖声明
├── uv.lock                         # uv 跨平台依赖锁文件
├── .python-version                 # Python 3.12 版本固定文件
├── konwledge-base/                 # 本地健康科普知识库目录
├── Internet/                       # 联网搜索链（You.com + 自实现百度/Bing 爬虫）
├── audio/                          # 语音播报文本提取、Edge TTS 合成与医学符号清洗
├── client/                         # 客户端工厂（OpenAI 兼容 / MiniMax / 智谱）
├── config/                         # YAML 配置与加载器
├── kg/                             # Neo4j 连接、Cypher 查询与示例图谱导入脚本
├── model/                          # 检索模型层（本地 RAG / AC 自动机实体匹配 / 网页临时 RAG）
├── qa/                             # 两级意图解析、意图枚举与表驱动工具分发
├── rag/                            # RAG 生成链与来源文件名标注
├── ppt_docx/                       # 文档生成扩展模块（历史保留）
├── README/                         # 文档素材与 v2 截图
└── resource/                       # 静态资源
```

</details>

## 项目现状与一点碎碎念

2024.9 这个项目最初是从一套 Django + Vue 前后端分离框架里拆出来的。实训期间我们做的是带登录、注册和个人知识库增删改查的完整前后端页面，只是那部分由队友负责，我自己对里面的技术细节不太清楚，所以开源版直接拆成了纯 Python + Gradio 的轻量形态，尽量让大家拉下来就能跑。

2025.10 没想到这个项目一直有人关注和点 star，虽然现在看来这种 chatbox 让 AI 从零开始做已经可以做的比我更好了，但既然大家关注这个项目，应该都是想从一个基础的RAG demo入手去学习相关知识的，希望大家都能在AI时代下能找到属于自己的知识和价值。我个人还是很感谢在LLM还不那么强的时代能做这么一个人类思考占比大于AI的项目，通过这个项目的练习帮我在后续Agent方面的开发奠定了基础，这个项目的人味是我想要一直保留的。

2026.11 没想到这个项目还能翻出来，作为一个水课的课设😂，在此契机下我对前端界面进行了焕新。

有任何想法和建议，欢迎提 Issue 或 PR 一起交流。

## 贡献者与许可

感谢一路一起折腾这个项目的队友们：[YM](https://github.com/YM556)、[L-MARK](https://github.com/L-MARK)、[Goku-30](https://github.com/Goku-30)、[laobaishui](https://github.com/laobaishui)；[DStevenFelix](https://github.com/DStevenFelix)。项目参考了 [meet-libai](https://github.com/BinNong/meet-libai)，采用 [GPL-3.0](LICENSE) 开源许可。

开源领域大神（除了我）：

<a href="https://github.com/ZeroTang05/cyber-doctor/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=ZeroTang05/cyber-doctor" alt="Contributors" />
</a>

<details>
<summary>Star History</summary>

<a href="https://star-history.dera.page/ZeroTang05/cyber-doctor">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://star-history.dera.page/svg?repos=ZeroTang05/cyber-doctor&theme=dark" />
   <source media="(prefers-color-scheme: light)" srcset="https://star-history.dera.page/svg?repos=ZeroTang05/cyber-doctor&theme=light" />
   <img alt="Star History Chart" src="https://star-history.dera.page/svg?repos=ZeroTang05/cyber-doctor" />
 </picture>
</a>

</details>
