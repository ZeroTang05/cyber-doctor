import base64
import json
import traceback
import uuid
from pathlib import Path
from urllib.parse import unquote
from qa.answer import get_answer
from qa.question_parser import parse_question
from qa.purpose_type import userPurposeType
from audio.audio_generate import audio_generate
from session_jobs import SessionJobManager

import mimetypes
import gradio as gr
from icecream import ic
import os
from time import monotonic
from openai import APIError, Stream
from httpx import TransportError


AVATAR = ("resource/user.png", "resource/bot.jpg")
THINKING_TITLE = "思考过程"
THINKING_ACTIVE_TITLE = "思考中…"
THINKING_TITLES = frozenset({THINKING_TITLE, THINKING_ACTIVE_TITLE})
JOB_MANAGER = SessionJobManager()
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

# pip install whisper
# pip install openai-whisper
# pip install soundfile
# pip install pydub
# pip install opencc-python-reimplemented


def convert_to_simplified(text):
    from opencc import OpenCC

    converter = OpenCC("t2s")
    return converter.convert(text)


def convert_audio_to_wav(audio_file_path):
    from pydub import AudioSegment

    audio = AudioSegment.from_file(audio_file_path)  # 自动识别格式
    wav_file_path = audio_file_path.rsplit(".", 1)[0] + ".wav"  # 生成 WAV 文件路径
    audio.export(wav_file_path, format="wav")  # 将音频文件导出为 WAV 格式
    return wav_file_path


def audio_to_text(audio_file_path):
    from speech_recognition import AudioFile, Recognizer

    # 创建识别器对象
    # 如果不是 WAV 格式，先转换为 WAV
    if not audio_file_path.endswith(".wav"):
        audio_file_path = convert_audio_to_wav(audio_file_path)

    recognizer = Recognizer()
    with AudioFile(audio_file_path) as source:
        audio_data = recognizer.record(source)
        # 使用 Google Web Speech API 进行语音识别，不用下载模型但对网络要求高
        # text = recognizer.recognize_google(audio_data, language="zh-CN")
        # 使用 whisper 进行语音识别，自动下载模型到本地
        text = recognizer.recognize_whisper(audio_data, language="zh")
        text_simplified = convert_to_simplified(text)
    return text_simplified


# pip install PyPDF2
def pdf_to_str(pdf_file):
    from PyPDF2 import PdfReader

    reader = PdfReader(pdf_file)
    text = ""
    for page in reader.pages:
        text += page.extract_text()
    return text


def docx_to_str(file_path):
    from docx import Document

    doc = Document(file_path)
    text = []
    for paragraph in doc.paragraphs:
        text.append(paragraph.text)
    return "\n".join(text)


def text_file_to_str(text_file):
    """识别上传文本的编码并解码。"""
    from charset_normalizer import from_bytes

    match = from_bytes(Path(text_file).read_bytes()).best()
    if match is None:
        raise ValueError("无法识别上传文本的编码")
    return str(match)


def image_to_base64(image_path):
    with open(image_path, "rb") as image_file:
        encoded_string = base64.b64encode(image_file.read()).decode("utf-8")
        return encoded_string


STAGE_STATUS_TEXT = {
    userPurposeType.RAG: "正在检索本地知识库…",
    userPurposeType.KnowledgeGraph: "正在查询医学知识图谱…",
    userPurposeType.DeepResearch: "正在执行深度研究…",
    userPurposeType.InternetSearch: "正在联网搜索相关资料…",
    userPurposeType.ImageDescribe: "正在分析图片内容…",
    userPurposeType.ImageGeneration: "正在生成图片，请稍候…",
    userPurposeType.Video: "正在生成视频，请稍候…",
    userPurposeType.PPT: "正在规划 PPT 大纲与内容…",
    userPurposeType.Docx: "正在撰写 Word 文档结构与正文…",
    userPurposeType.Audio: "正在提取语音播报文案…",
}


def _stream_llm_chunks(
    stream,
    chatbot,
    thoughts,
    thinking_turns,
    turn_index,
    log_label,
    stream_started,
    *,
    prefix="",
    emit_content=True,
    status_during_generation=None,
    is_image_answer=False,
    with_composer=True,
    job=None,
):
    """消费流式模型响应，实时更新思考过程与正文，支持按会话精确取消。"""
    last_refresh = 0.0
    previous_chunk = stream_started
    max_chunk_gap = 0.0
    chunk_count = 0
    refresh_count = 0
    finish_reason = None
    stream_error = None
    completion_tokens = None
    bot_response = ""
    cancelled = False

    if job is not None:
        JOB_MANAGER.register_stream(job, stream)

    try:
        for chunk in stream:
            if job is not None and job.cancel_event.is_set():
                cancelled = True
                break
            if is_image_answer and getattr(chunk, "usage", None) is not None:
                completion_tokens = chunk.usage.completion_tokens
            if not getattr(chunk, "choices", None):
                continue
            choice = chunk.choices[0]
            if choice.finish_reason is not None:
                finish_reason = choice.finish_reason
            content = choice.delta.content
            reasoning = getattr(choice.delta, "reasoning_content", None)
            if not reasoning and not content:
                continue

            should_force_refresh = False
            if reasoning:
                if turn_index not in thoughts:
                    should_force_refresh = True
                thoughts[turn_index] = thoughts.get(turn_index, "") + reasoning
                if not bot_response:
                    thinking_turns.add(turn_index)
                    if emit_content and not prefix:
                        chatbot[-1][1] = None
                    elif not emit_content and status_during_generation:
                        chatbot[-1][1] = status_during_generation

            if content:
                if chunk_count == 0:
                    should_force_refresh = True
                    thinking_turns.discard(turn_index)
                chunk_count += 1
                bot_response += content

            now = monotonic()
            gap = now - previous_chunk
            max_chunk_gap = max(max_chunk_gap, gap)
            if gap >= 2:
                print(
                    f"{log_label}: upstream_gap={gap:.2f}s, content_chunks={chunk_count}",
                    flush=True,
                )
            previous_chunk = now
            if not should_force_refresh and last_refresh and now - last_refresh < 0.1:
                continue

            if emit_content:
                if bot_response:
                    chatbot[-1][1] = prefix + bot_response
                elif prefix:
                    chatbot[-1][1] = prefix
            elif status_during_generation:
                chatbot[-1][1] = status_during_generation

            last_refresh = now
            refresh_count += 1
            yield (chatbot, gr.skip()) if with_composer else chatbot
    except (APIError, TransportError) as error:
        if job is not None and job.cancel_event.is_set():
            cancelled = True
        else:
            stream_error = type(error).__name__
            print(f"[{log_label}] 流式请求异常: {type(error).__name__}: {error}", flush=True)
            traceback.print_exc()
    except Exception as error:
        if job is not None and job.cancel_event.is_set():
            cancelled = True
        else:
            raise
    finally:
        thinking_turns.discard(turn_index)
        if job is not None:
            JOB_MANAGER.clear_stream(job, stream)
        if hasattr(stream, "close"):
            try:
                stream.close()
            except Exception:
                pass

    if job is not None and job.cancel_event.is_set():
        cancelled = True
    content_chars = len(bot_response.strip())
    usage_log = ""
    if is_image_answer:
        usage_log = (
            f", content_chars={content_chars}, reasoning_chars={len(thoughts.get(turn_index, ''))}, "
            f"completion_tokens={completion_tokens}"
        )
    print(
        f"{log_label}: chunks={chunk_count}, refreshes={refresh_count}, "
        f"duration={monotonic() - stream_started:.2f}s, max_chunk_gap={max_chunk_gap:.2f}s, "
        f"finish_reason={finish_reason}, error={stream_error}, cancelled={cancelled}, "
        f"chars={len(bot_response)}{usage_log}",
        flush=True,
    )
    return {
        "content": bot_response,
        "finish_reason": finish_reason,
        "error": stream_error,
        "content_chars": content_chars,
        "cancelled": cancelled,
    }


def _format_stream_final_text(result, prefix=""):
    """根据流式结束状态拼装最终展示正文。"""
    bot_response = result["content"]
    content_chars = result["content_chars"]
    stream_error = result["error"]
    finish_reason = result["finish_reason"]

    if result.get("cancelled"):
        return prefix + (bot_response if content_chars else "已停止生成。")

    if stream_error:
        error_message = f"模型连接中断或等待超时（{stream_error}）。"
        if content_chars:
            bot_response += f"\n\n> {error_message} 以上为已收到的内容。"
        else:
            bot_response = error_message
    elif finish_reason == "length":
        bot_response += "\n\n> 模型达到输出长度上限，回答尚未完成。"
    elif finish_reason not in ("stop", None):
        bot_response += f"\n\n> 模型未正常完成回答（结束原因：{finish_reason}）。"
    elif finish_reason is None and not content_chars:
        bot_response = "模型未正常完成回答，请重试。"
    elif not content_chars:
        bot_response = "模型没有返回正文，请重试。"
    return prefix + bot_response


# 核心函数
def grodio_view(chatbot, chat_input, thoughts, thinking_turns, job=None):
    user_message = chat_input["text"] or ""
    bot_response = "正在处理…"
    chatbot.append([user_message, bot_response])
    yield chatbot, gr.update(value={"text": "", "files": []}, submit_btn=False, stop_btn=True)

    # 处理用户上传的文件
    files = chat_input["files"]
    audios = []
    images = []
    pdfs = []
    docxs = []
    texts = []

    for file in files:
        file_type = mimetypes.guess_type(file)[0] or ""
        if file_type.startswith("audio/"):
            audios.append(file)
        elif file_type.startswith("image/"):
            images.append(file)
        elif file_type.startswith("application/pdf"):
            pdfs.append(file)
        elif file_type.startswith(
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ):
            docxs.append(file)
        elif file_type.startswith("text/"):
            texts.append(file)
        else:
            user_message += "请你将下面的句子修饰后输出，不要包含额外的文字，句子:'该文件为不支持的文件类型'"
            print(f"Unknown file type: {file_type}")

    # 图片文件解析
    if images != []:
        image_url = images
        for image in image_url:
            mime_type = mimetypes.guess_type(image)[0]
            image_base64 = image_to_base64(image)
            chatbot[-1][
                0
            ] += f"""
                <div>
                    <img src="data:{mime_type};base64,{image_base64}" alt="上传的图片" style="max-width: 100%; height: auto; cursor: pointer;" />
                </div>
                """
        yield chatbot, gr.skip()
    else:
        image_url = None

    try:
        question_type = parse_question(user_message, image_url)
    except (APIError, ValueError) as error:
        chatbot[-1][1] = model_error_message(error)
        yield chatbot, gr.skip()
        return
    ic(question_type)

    # 音频文件解析
    if audios != []:
        for i, audio in enumerate(audios):
            audio_message = audio_to_text(audio)
            if audio_message == "":
                user_message += "请你将下面的句子修饰后输出，不要包含额外的文字，句子:'音频识别失败，请稍后再试'"
            elif "作曲" in audio_message:
                user_message += "请你将下面的句子修饰后输出，不要包含额外的文字，句子:'不好意思，我无法理解音乐'"
            else:
                user_message += f"音频{i+1}内容：{audio_message}"

    if pdfs != []:
        for i, pdf in enumerate(pdfs):
            pdf_text = pdf_to_str(pdf)
            user_message += f"PDF{i+1}内容：{pdf_text}"

    if docxs != []:
        for i, docx in enumerate(docxs):
            docx_text = docx_to_str(docx)
            user_message += f"DOCX{i+1}内容：{docx_text}"

    if texts != []:
        for i, text in enumerate(texts):
            text_string = text_file_to_str(text)
            user_message += f"文本{i+1}内容：{text_string}"

    if user_message == "":
        user_message = "请你将下面的句子修饰后输出，不要包含额外的文字，句子:'请问您有什么想了解的，我将尽力为您服务'"

    turn_index = len(chatbot) - 1
    history = chatbot[:-1]
    stage_status = STAGE_STATUS_TEXT.get(question_type)
    if stage_status:
        chatbot[-1][1] = stage_status
        yield chatbot, gr.skip()

    # PPT 生成：流式展示大模型构思与思考过程，随后渲染 .pptx 文件
    if question_type == userPurposeType.PPT:
        from ppt_docx import ppt_content, ppt_generation

        stream_started = monotonic()
        try:
            stream = ppt_content.stream_ppt_content(user_message, history)
        except (APIError, ValueError) as error:
            chatbot[-1][1] = model_error_message(error)
            yield chatbot, gr.skip()
            return
        result = yield from _stream_llm_chunks(
            stream,
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            "PPT stream",
            stream_started,
            emit_content=False,
            status_during_generation="正在规划 PPT 大纲与内容…",
            job=job,
        )
        if result.get("cancelled"):
            chatbot[-1][1] = "已停止生成。"
            yield chatbot, gr.skip()
            return
        if result["error"] or not result["content_chars"]:
            chatbot[-1][1] = "抱歉，PPT 生成失败，请稍后再试。"
            yield chatbot, gr.skip()
            return
        chatbot[-1][1] = "正在排版生成 PPT 文件…"
        yield chatbot, gr.skip()
        try:
            content = ppt_content.parse_ppt_json(result["content"])
            ppt_file = ppt_generation.generate(content)
            chatbot[-1][1] = (ppt_file, "ppt")
        except Exception as error:
            print(f"PPT generation failed: {error}", flush=True)
            chatbot[-1][1] = "抱歉，PPT 生成失败，请稍后再试。"
        yield chatbot, gr.skip()
        return

    # Word 文档生成：流式展示大模型构思与思考过程，随后渲染 .docx 文件
    if question_type == userPurposeType.Docx:
        from ppt_docx import docx_content, docx_generation

        stream_started = monotonic()
        try:
            stream = docx_content.stream_docx_content(user_message, history)
        except (APIError, ValueError) as error:
            chatbot[-1][1] = model_error_message(error)
            yield chatbot, gr.skip()
            return
        result = yield from _stream_llm_chunks(
            stream,
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            "Docx stream",
            stream_started,
            emit_content=False,
            status_during_generation="正在撰写 Word 文档结构与正文…",
            job=job,
        )
        if result.get("cancelled"):
            chatbot[-1][1] = "已停止生成。"
            yield chatbot, gr.skip()
            return
        if result["error"] or not result["content_chars"]:
            chatbot[-1][1] = "抱歉，文档生成失败，请稍后再试。"
            yield chatbot, gr.skip()
            return
        chatbot[-1][1] = "正在排版生成 Word 文档…"
        yield chatbot, gr.skip()
        try:
            content = docx_content.parse_docx_json(result["content"])
            docx_file = docx_generation.generate_docx_content(content)
            chatbot[-1][1] = (docx_file, "docx")
        except Exception as error:
            print(f"Docx generation failed: {error}", flush=True)
            chatbot[-1][1] = "抱歉，文档生成失败，请稍后再试。"
        yield chatbot, gr.skip()
        return

    # 音频生成：流式提取待朗读文本并展示思考过程，随后合成语音
    if question_type == userPurposeType.Audio:
        from audio.audio_extract import (
            extract_gender,
            extract_language,
            get_tts_model_name,
            stream_extract_text,
        )

        stream_started = monotonic()
        try:
            stream = stream_extract_text(user_message, history)
        except (APIError, ValueError) as error:
            chatbot[-1][1] = model_error_message(error)
            yield chatbot, gr.skip()
            return
        result = yield from _stream_llm_chunks(
            stream,
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            "Audio stream",
            stream_started,
            emit_content=False,
            status_during_generation="正在提取语音播报文案…",
            job=job,
        )
        if result.get("cancelled"):
            chatbot[-1][1] = "已停止生成。"
            yield chatbot, gr.skip()
            return
        text = result["content"].strip()
        if result["error"] or not text:
            chatbot[-1][1] = "抱歉，音频生成失败，请稍后再试。"
            yield chatbot, gr.skip()
            return
        chatbot[-1][1] = "正在合成语音…"
        yield chatbot, gr.skip()
        lang = (extract_language(user_message) or "无").strip()
        gender = (extract_gender(user_message) or "无").strip()
        model_name, success = get_tts_model_name(lang=lang, gender=gender)
        tts_text = text if success else ("由于目标语言包缺失，我将用普通话回复您。" + text)
        audio_file = audio_generate(tts_text, model_name)
        chatbot[-1][1] = (audio_file, "audio") if audio_file else "抱歉，音频生成失败，请稍后再试。"
        yield chatbot, gr.skip()
        return

    is_image_answer = question_type == userPurposeType.ImageDescribe
    request_started = monotonic()
    if is_image_answer:
        print(f"Image analysis: started, images={len(images)}", flush=True)
    try:
        answer = get_answer(user_message, history, question_type, image_url)
    except (APIError, ValueError) as error:
        if is_image_answer:
            print(
                f"Image analysis: error={type(error).__name__}, "
                f"status={getattr(error, 'status_code', None)}, "
                f"duration={monotonic() - request_started:.2f}s",
                flush=True,
            )
        chatbot[-1][1] = model_error_message(error)
        yield chatbot, gr.skip()
        return

    # 文本、知识库、知识图谱、深度研究和 MiniMax 图片理解共用流式更新，实时展示思考与正文。
    if (
        answer[1] == userPurposeType.text
        or answer[1] == userPurposeType.RAG
        or answer[1] == userPurposeType.KnowledgeGraph
        or answer[1] == userPurposeType.DeepResearch
        or (is_image_answer and isinstance(answer[0], Stream))
    ):
        log_label = "Image stream" if is_image_answer else "Text stream"
        stream_started = request_started if is_image_answer else monotonic()
        result = yield from _stream_llm_chunks(
            answer[0],
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            log_label,
            stream_started,
            is_image_answer=is_image_answer,
            job=job,
        )
        chatbot[-1][1] = _format_stream_final_text(result)
        yield chatbot, gr.skip()
        return

    # 处理联网搜索：先展示参考资料，再实时流式展示模型思考过程与回答正文
    if answer[1] == userPurposeType.InternetSearch:
        if not answer[3]:
            chatbot[-1][1] = (
                "联网搜索未获得可用资料，本次未生成联网回答。请检查网络或搜索配置。"
            )
            yield chatbot, gr.skip()
            return
        links = "\n".join(f"- [{title}]({link})" for link, title in answer[2].items())
        prefix = f"参考资料：\n{links}\n\n"
        chatbot[-1][1] = prefix
        yield chatbot, gr.skip()

        result = yield from _stream_llm_chunks(
            answer[0],
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            "Search stream",
            monotonic(),
            prefix=prefix,
            job=job,
        )
        chatbot[-1][1] = _format_stream_final_text(result, prefix=prefix)
        yield chatbot, gr.skip()
        return

    # 处理图片生成
    if answer[1] == userPurposeType.ImageGeneration:
        image_url = answer[0]
        combined_message = f"""
            **生成的图片:**
            ![Generated Image]({image_url})
            """
        chatbot[-1][1] = combined_message
        yield chatbot, gr.skip()
        return

    # 处理非流式图片描述
    if answer[1] == userPurposeType.ImageDescribe:
        content = (answer[0] or "").strip()
        print(
            f"Image analysis: content_chars={len(content)}, "
            f"duration={monotonic() - request_started:.2f}s",
            flush=True,
        )
        chatbot[-1][1] = content or "模型没有返回正文，请重试。"
        yield chatbot, gr.skip()
        return

    # 处理视频
    if answer[1] == userPurposeType.Video:
        if answer[0] is not None:
            chatbot[-1][1] = answer[0]
        else:
            chatbot[-1][1] = "抱歉，视频生成失败，请稍后再试"
        yield chatbot, gr.skip()
        return


def _speak_or_fallback_text(text: str):
    """将文本转为语音回复；TTS 失败时输出错误日志并直接返回文本。"""
    try:
        return (
            audio_generate(text=text, model_name="zh-CN-YunxiNeural"),
            "audio",
        )
    except Exception as error:
        print(f"音频生成失败，直接返回文本: {type(error).__name__}: {error}", flush=True)
        traceback.print_exc()
        return text


def gradio_audio_view(chatbot, audio_input, thoughts, thinking_turns, job=None):
    """处理语音对话输入：识别语音并复用流式思考过程输出各情景模式结果。"""
    if audio_input is None:
        raise gr.Error("请先录音或上传音频。")

    # 先显示已提交的录音，再将识别结果交给模型。
    chatbot.append([(audio_input, "audio"), "正在识别语音…"])
    yield chatbot

    user_message = audio_to_text(audio_input).strip()
    if not user_message or "作曲 作曲" in user_message:
        chatbot[-1][1] = "没有识别到语音，请重新录音或上传音频。"
        yield chatbot
        return
    chatbot[-1][0] = user_message
    chatbot[-1][1] = "正在理解您的问题…"
    yield chatbot

    try:
        question_type = parse_question(user_message)
    except (APIError, ValueError) as error:
        chatbot[-1][1] = model_error_message(error, context="语音模式意图分类")
        yield chatbot
        return
    ic(question_type)

    turn_index = len(chatbot) - 1
    history = chatbot[:-1]
    stage_status = STAGE_STATUS_TEXT.get(question_type)
    if stage_status:
        chatbot[-1][1] = stage_status
        yield chatbot

    # 语音模式 PPT 生成：流式展示思考过程，避免同步等待超时
    if question_type == userPurposeType.PPT:
        from ppt_docx import ppt_content, ppt_generation

        try:
            stream = ppt_content.stream_ppt_content(user_message, history)
        except (APIError, ValueError) as error:
            chatbot[-1][1] = model_error_message(error, context="语音模式 PPT 生成")
            yield chatbot
            return
        result = yield from _stream_llm_chunks(
            stream,
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            "Voice PPT stream",
            monotonic(),
            emit_content=False,
            status_during_generation="正在规划 PPT 大纲与内容…",
            with_composer=False,
            job=job,
        )
        if result.get("cancelled"):
            chatbot[-1][1] = "已停止生成。"
            yield chatbot
            return
        if result["error"] or not result["content_chars"]:
            chatbot[-1][1] = _speak_or_fallback_text("抱歉，PPT生成失败，请稍后再试")
            yield chatbot
            return
        chatbot[-1][1] = "正在排版生成 PPT 文件…"
        yield chatbot
        try:
            content = ppt_content.parse_ppt_json(result["content"])
            ppt_file = ppt_generation.generate(content)
            chatbot[-1][1] = (ppt_file, "ppt")
        except Exception as error:
            print(f"语音模式 PPT 排版失败: {type(error).__name__}: {error}", flush=True)
            traceback.print_exc()
            chatbot[-1][1] = _speak_or_fallback_text("抱歉，PPT生成失败，请稍后再试")
        yield chatbot
        return

    # 语音模式 Word 文档生成：流式展示思考过程，避免非流式长文档超时
    if question_type == userPurposeType.Docx:
        from ppt_docx import docx_content, docx_generation

        try:
            stream = docx_content.stream_docx_content(user_message, history)
        except (APIError, ValueError) as error:
            chatbot[-1][1] = model_error_message(error, context="语音模式 Word 生成")
            yield chatbot
            return
        result = yield from _stream_llm_chunks(
            stream,
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            "Voice Docx stream",
            monotonic(),
            emit_content=False,
            status_during_generation="正在撰写 Word 文档结构与正文…",
            with_composer=False,
            job=job,
        )
        if result.get("cancelled"):
            chatbot[-1][1] = "已停止生成。"
            yield chatbot
            return
        if result["error"] or not result["content_chars"]:
            chatbot[-1][1] = _speak_or_fallback_text("抱歉，文档生成失败，请稍后再试")
            yield chatbot
            return
        chatbot[-1][1] = "正在排版生成 Word 文档…"
        yield chatbot
        try:
            content = docx_content.parse_docx_json(result["content"])
            docx_file = docx_generation.generate_docx_content(content)
            chatbot[-1][1] = (docx_file, "docx")
        except Exception as error:
            print(f"语音模式 Word 排版失败: {type(error).__name__}: {error}", flush=True)
            traceback.print_exc()
            chatbot[-1][1] = _speak_or_fallback_text("抱歉，文档生成失败，请稍后再试")
        yield chatbot
        return

    # 语音模式音频生成：流式提取文案并展示思考过程，随后合成语音
    if question_type == userPurposeType.Audio:
        from audio.audio_extract import (
            extract_gender,
            extract_language,
            get_tts_model_name,
            stream_extract_text,
        )

        try:
            stream = stream_extract_text(user_message, history)
        except (APIError, ValueError) as error:
            chatbot[-1][1] = model_error_message(error, context="语音模式音频生成")
            yield chatbot
            return
        result = yield from _stream_llm_chunks(
            stream,
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            "Voice Audio stream",
            monotonic(),
            emit_content=False,
            status_during_generation="正在提取语音播报文案…",
            with_composer=False,
            job=job,
        )
        if result.get("cancelled"):
            chatbot[-1][1] = "已停止生成。"
            yield chatbot
            return
        text = result["content"].strip()
        if result["error"] or not text:
            chatbot[-1][1] = _speak_or_fallback_text("抱歉，音频生成失败，请稍后再试")
            yield chatbot
            return
        chatbot[-1][1] = "正在合成语音…"
        yield chatbot
        lang = (extract_language(user_message) or "无").strip()
        gender = (extract_gender(user_message) or "无").strip()
        model_name, success = get_tts_model_name(lang=lang, gender=gender)
        tts_text = text if success else ("由于目标语言包缺失，我将用普通话回复您。" + text)
        audio_file = audio_generate(tts_text, model_name)
        chatbot[-1][1] = (audio_file, "audio") if audio_file else _speak_or_fallback_text("抱歉，音频生成失败，请稍后再试")
        yield chatbot
        return

    try:
        answer = get_answer(user_message, history, question_type)
    except (APIError, ValueError) as error:
        chatbot[-1][1] = model_error_message(error, context=f"语音模式 {question_type.name}")
        yield chatbot
        return

    # 处理文本生成/其他/文档检索/知识图谱检索/深度研究：流式展示思考过程后再转语音
    if (
        answer[1] == userPurposeType.text
        or answer[1] == userPurposeType.RAG
        or answer[1] == userPurposeType.KnowledgeGraph
        or answer[1] == userPurposeType.DeepResearch
    ):
        result = yield from _stream_llm_chunks(
            answer[0],
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            "Voice text stream",
            monotonic(),
            emit_content=False,
            status_during_generation="正在生成回答内容…",
            with_composer=False,
            job=job,
        )
        if result.get("cancelled"):
            chatbot[-1][1] = "已停止生成。"
            yield chatbot
            return
        bot_response = _format_stream_final_text(result)
        chatbot[-1][1] = "正在合成语音回复…"
        yield chatbot
        chatbot[-1][1] = _speak_or_fallback_text(bot_response)
        yield chatbot
        return

    # 处理联网搜索：流式展示思考过程后再转语音
    if answer[1] == userPurposeType.InternetSearch:
        if not answer[3]:
            chatbot[-1][1] = _speak_or_fallback_text(
                "联网搜索未获得可用资料，请检查网络或搜索配置。"
            )
            yield chatbot
            return
        result = yield from _stream_llm_chunks(
            answer[0],
            chatbot,
            thoughts,
            thinking_turns,
            turn_index,
            "Voice search stream",
            monotonic(),
            emit_content=False,
            status_during_generation="已获取参考资料，正在整理回答…",
            with_composer=False,
            job=job,
        )
        if result.get("cancelled"):
            chatbot[-1][1] = "已停止生成。"
            yield chatbot
            return
        bot_response = _format_stream_final_text(result)
        chatbot[-1][1] = "正在合成语音回复…"
        yield chatbot
        chatbot[-1][1] = _speak_or_fallback_text(bot_response)
        yield chatbot
        return

    # 处理图片生成
    if answer[1] == userPurposeType.ImageGeneration:
        image_url = answer[0]
        combined_message = f"""
            **生成的图片:**
            ![Generated Image]({image_url})
            """
        chatbot[-1][1] = combined_message
        yield chatbot
        return

    # 处理视频
    if answer[1] == userPurposeType.Video:
        if answer[0] is not None:
            chatbot[-1][1] = answer[0]
        else:
            chatbot[-1][1] = _speak_or_fallback_text("抱歉，视频生成失败，请稍后再试")
        yield chatbot
        return


def model_error_message(error, context: str = "模型请求"):
    """记录后端详细异常日志并将简洁错误提示呈现在当前回答中。"""
    print(f"[{context}] 请求失败: {type(error).__name__}: {error}", flush=True)
    traceback.print_exc()
    if isinstance(error, APIError) and getattr(error, "status_code", None) == 402:
        return "模型服务返回 402，当前账户额度不足。"
    return f"模型请求失败（{type(error).__name__}），请检查模型配置后重试。"


def chat_turns(messages):
    """从 Gradio 消息恢复问答对，并按轮次保留展示用的思考过程。"""
    turns = []
    thoughts = {}
    for message in messages or []:
        raw_content = message.get("content")
        if isinstance(raw_content, list):
            if not raw_content:
                continue
            item = raw_content[0]
            if isinstance(item, dict) and item.get("type") == "file":
                content = (item["file"]["path"], item.get("alt_text"))
            elif isinstance(item, dict) and "text" in item:
                content = item["text"]
            else:
                content = item
        elif isinstance(raw_content, dict) and "path" in raw_content:
            content = (raw_content["path"], raw_content.get("alt_text"))
        else:
            content = raw_content
        if message["role"] == "user":
            turns.append([content, None])
        elif message["role"] == "assistant":
            if not turns:
                continue
            metadata = message.get("metadata") or {}
            if metadata.get("title") in THINKING_TITLES:
                thoughts[len(turns) - 1] = content
            else:
                turns[-1][1] = content
    return turns, thoughts


def chat_messages(turns, thoughts, thinking_turns=None):
    """将问答对和思考过程转换为 Gradio 消息；思考框始终默认折叠，思考中通过标题提示状态。"""
    active_thinking = thinking_turns or set()
    messages = []
    for index, turn in enumerate(turns):
        for role, content in zip(("user", "assistant"), turn):
            if role == "assistant" and index in thoughts:
                title = THINKING_ACTIVE_TITLE if index in active_thinking else THINKING_TITLE
                messages.append({
                    "role": "assistant",
                    "content": thoughts[index],
                    # Gradio 仅在 status 为 done 时默认折叠思考框。
                    "metadata": {"title": title, "status": "done"},
                })
            if content is None:
                continue
            if isinstance(content, tuple):
                path, alt_text = content
                content = {"path": path, "alt_text": alt_text}
            messages.append({"role": role, "content": content})
    return messages


def _render_state_tuple(rendered_state):
    """读取浏览器标识、当前会话状态和浏览器同步版本。"""
    return rendered_state or ("", -1, False, -1)


def _build_background_sync_output(browser_id: str, prev_bg_version: int):
    """仅同步当前浏览器的后台任务。"""
    sync = JOB_MANAGER.get_browser_sync(browser_id, prev_bg_version)
    if sync is None:
        return prev_bg_version, gr.skip()
    new_bg_version, payload = sync
    return new_bg_version, json.dumps(payload, ensure_ascii=False)


def submit_text_chat(messages, chat_input, active_session_id, rendered_state):
    """提交文字或附件：秒级启动后台会话线程并立即返回，支持随时新开或切换其他会话。"""
    browser_id, _, _, prev_bg_version = _render_state_tuple(rendered_state)
    if chat_input is None or not ((chat_input.get("text") or "").strip() or chat_input.get("files")):
        # 空提交也返回输入框值，避免 Gradio 将组件写成 null。
        return (
            gr.skip(),
            gr.update(value={"text": "", "files": []}, submit_btn=True, stop_btn=False),
            active_session_id,
            rendered_state,
            gr.skip(),
        )

    browser_id = browser_id or uuid.uuid4().hex
    session_id = (active_session_id or "").strip() or uuid.uuid4().hex
    snapshot = JOB_MANAGER.get_snapshot(browser_id, session_id)
    base_messages = snapshot[0] if snapshot is not None else (messages or [])
    turns, thoughts = chat_turns(base_messages)
    chat_input_copy = {
        "text": chat_input.get("text") or "",
        "files": list(chat_input.get("files") or []),
    }

    initial_turns = [list(pair) for pair in turns]
    initial_turns.append([chat_input_copy["text"], "正在处理…"])
    initial_messages = chat_messages(initial_turns, thoughts)

    def _worker(job):
        worker_turns = [list(pair) for pair in turns]
        worker_thoughts = dict(thoughts)
        thinking_turns = set()
        for updated_turns, _ in grodio_view(
            worker_turns, chat_input_copy, worker_thoughts, thinking_turns, job=job
        ):
            if not JOB_MANAGER.update_messages(
                job, chat_messages(updated_turns, worker_thoughts, thinking_turns)
            ):
                break

    job = JOB_MANAGER.start_job(browser_id, session_id, initial_messages, _worker)
    new_bg_version, bg_payload = _build_background_sync_output(browser_id, prev_bg_version)
    return (
        initial_messages,
        gr.update(value={"text": "", "files": []}, submit_btn=False, stop_btn=True),
        session_id,
        (browser_id, job.version, True, new_bg_version),
        bg_payload,
    )


def submit_voice_chat(messages, audio_input, active_session_id, rendered_state):
    """提交录音：秒级启动后台语音识别与回复线程，可随时新开或切换其他会话。"""
    if audio_input is None:
        raise gr.Error("请先录音或上传音频。")

    browser_id, _, _, prev_bg_version = _render_state_tuple(rendered_state)
    browser_id = browser_id or uuid.uuid4().hex
    session_id = (active_session_id or "").strip() or uuid.uuid4().hex
    snapshot = JOB_MANAGER.get_snapshot(browser_id, session_id)
    base_messages = snapshot[0] if snapshot is not None else (messages or [])
    turns, thoughts = chat_turns(base_messages)

    initial_turns = [list(pair) for pair in turns]
    initial_turns.append([(audio_input, "audio"), "正在识别语音…"])
    initial_messages = chat_messages(initial_turns, thoughts)

    def _worker(job):
        worker_turns = [list(pair) for pair in turns]
        worker_thoughts = dict(thoughts)
        thinking_turns = set()
        for updated_turns in gradio_audio_view(
            worker_turns, audio_input, worker_thoughts, thinking_turns, job=job
        ):
            if not JOB_MANAGER.update_messages(
                job, chat_messages(updated_turns, worker_thoughts, thinking_turns)
            ):
                break

    job = JOB_MANAGER.start_job(browser_id, session_id, initial_messages, _worker)
    new_bg_version, bg_payload = _build_background_sync_output(browser_id, prev_bg_version)
    return (
        initial_messages,
        gr.update(submit_btn=False, stop_btn=True),
        session_id,
        (browser_id, job.version, True, new_bg_version),
        bg_payload,
    )


def stop_active_session(active_session_id, rendered_state):
    """点击矩形停止按钮时，仅精确中止当前激活会话的后台任务，不影响其他后台会话。"""
    browser_id, _, _, prev_bg_version = _render_state_tuple(rendered_state)
    job = JOB_MANAGER.cancel_job(browser_id, active_session_id)
    new_bg_version, bg_payload = _build_background_sync_output(browser_id, prev_bg_version)
    if job is None:
        return (
            gr.skip(),
            gr.update(submit_btn=True, stop_btn=False),
            (browser_id, -1, False, new_bg_version),
            bg_payload,
        )
    return (
        list(job.messages),
        gr.update(submit_btn=True, stop_btn=False),
        (browser_id, job.version, False, new_bg_version),
        bg_payload,
    )


def new_session(new_session_id, rendered_state):
    """新开空白会话：切换前端视图到新会话 ID，原有后台会话继续独立运行。"""
    browser_id, _, _, prev_bg_version = _render_state_tuple(rendered_state)
    session_id = (new_session_id or "").strip() or uuid.uuid4().hex
    new_bg_version, bg_payload = _build_background_sync_output(browser_id, prev_bg_version)
    return (
        [],
        gr.update(value={"text": "", "files": []}, submit_btn=True, stop_btn=False),
        None,
        session_id,
        (browser_id, -1, False, new_bg_version),
        bg_payload,
    )


def clear_session(active_session_id, rendered_state):
    """清除当前会话记录并中止当前会话任务，其他后台会话不受影响。"""
    browser_id, _, _, prev_bg_version = _render_state_tuple(rendered_state)
    if active_session_id:
        JOB_MANAGER.remove_job(browser_id, active_session_id)
    new_bg_version, bg_payload = _build_background_sync_output(browser_id, prev_bg_version)
    return (
        [],
        gr.update(value={"text": "", "files": []}, submit_btn=True, stop_btn=False),
        None,
        (browser_id, -1, False, new_bg_version),
        bg_payload,
    )


def sync_active_session(active_session_id, rendered_state):
    """轻量定时同步：仅在当前会话有新输出或后台会话状态变化时才刷新 UI。"""
    browser_id, rendered_version, rendered_running, prev_bg_version = _render_state_tuple(rendered_state)
    new_bg_version, bg_payload = _build_background_sync_output(browser_id, prev_bg_version)

    snapshot = JOB_MANAGER.get_snapshot(browser_id, active_session_id)
    if snapshot is None:
        if rendered_running:
            return (
                gr.skip(),
                gr.update(submit_btn=True, stop_btn=False),
                (browser_id, -1, False, new_bg_version),
                bg_payload,
            )
        if new_bg_version != prev_bg_version:
            return gr.skip(), gr.skip(), (browser_id, rendered_version, False, new_bg_version), bg_payload
        return gr.skip(), gr.skip(), gr.skip(), gr.skip()

    messages, running, version = snapshot
    chat_out = messages if version != rendered_version else gr.skip()
    composer_out = (
        gr.update(submit_btn=not running, stop_btn=running)
        if running != rendered_running
        else gr.skip()
    )
    if (
        version == rendered_version
        and running == rendered_running
        and new_bg_version == prev_bg_version
    ):
        return gr.skip(), gr.skip(), gr.skip(), gr.skip()
    return chat_out, composer_out, (browser_id, version, running, new_bg_version), bg_payload


def _extract_local_file_path(file_info: dict) -> str:
    """从浏览器缓存的文件对象中提取真实本地路径，避免 Gradio 将回环 URL 当作远程资源下载。"""
    raw_path = (file_info.get("path") or "").strip()
    marker = "/gradio_api/file="
    if marker in raw_path:
        raw_path = unquote(raw_path.split(marker, 1)[1])
    if raw_path:
        return raw_path
    raw_url = (file_info.get("url") or "").strip()
    if marker in raw_url:
        return unquote(raw_url.split(marker, 1)[1])
    return ""


def _normalize_restored_messages(messages: list) -> list:
    """清理从浏览器缓存恢复的消息：剥离旧的本地回环 file URL，仅保留存在的本地文件路径。"""
    normalized = []
    for message in messages or []:
        if not isinstance(message, dict):
            continue
        item = dict(message)
        content = item.get("content")
        if isinstance(content, dict) and "path" in content:
            local_path = _extract_local_file_path(content)
            orig_name = content.get("orig_name") or (Path(local_path).name if local_path else "附件")
            if local_path and Path(local_path).is_file():
                item["content"] = {"path": local_path, "alt_text": content.get("alt_text")}
            else:
                item["content"] = f"【历史附件：{orig_name}】"
        elif isinstance(content, list):
            new_parts = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "file" and isinstance(part.get("file"), dict):
                    file_info = part["file"]
                    local_path = _extract_local_file_path(file_info)
                    orig_name = file_info.get("orig_name") or (Path(local_path).name if local_path else "附件")
                    if local_path and Path(local_path).is_file():
                        new_parts.append({
                            "type": "file",
                            "file": {"path": local_path, "orig_name": orig_name},
                            "alt_text": part.get("alt_text"),
                        })
                    else:
                        new_parts.append({"type": "text", "text": f"【历史附件：{orig_name}】"})
                else:
                    new_parts.append(part)
            item["content"] = new_parts
        normalized.append(item)
    return normalized


def restore_history(payload, rendered_state=None):
    """切换或恢复历史会话：优先衔接后台实时状态，否则安全恢复浏览器缓存。"""
    browser_id, _, _, prev_bg_version = _render_state_tuple(rendered_state)
    parsed = json.loads(payload) if payload else {}
    if isinstance(parsed, dict):
        if not browser_id:
            browser_id = (parsed.get("browserId") or "").strip() or uuid.uuid4().hex
            prev_bg_version = -1
        session_id = (parsed.get("id") or "").strip() or uuid.uuid4().hex
        raw_messages = parsed.get("messages") or []
    elif isinstance(parsed, list):
        session_id = uuid.uuid4().hex
        raw_messages = parsed
    else:
        raise ValueError("浏览器缓存的会话格式无效")

    new_bg_version, bg_payload = _build_background_sync_output(browser_id, prev_bg_version)
    snapshot = JOB_MANAGER.get_snapshot(browser_id, session_id)
    if snapshot is not None:
        live_messages, running, version = snapshot
        return (
            live_messages,
            gr.update(value={"text": "", "files": []}, submit_btn=not running, stop_btn=running),
            session_id,
            (browser_id, version, running, new_bg_version),
            bg_payload,
        )

    return (
        _normalize_restored_messages(raw_messages),
        gr.update(value={"text": "", "files": []}, submit_btn=True, stop_btn=False),
        session_id,
        (browser_id, -1, False, new_bg_version),
        bg_payload,
    )


# 切换到语音模式的函数
def toggle_voice_mode():
    return (
        gr.update(visible=False),
        gr.update(visible=True),
        gr.update(variant="primary"),
        gr.update(variant="secondary"),
        gr.update(visible=True),
    )


# 切换回文本模式的函数
def toggle_text_mode():
    return (
        gr.update(visible=True),
        gr.update(visible=False),
        gr.update(variant="secondary"),
        gr.update(variant="primary"),
        gr.update(visible=False),
    )


ASSISTANT_MARK = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M12 7.5C9.5 5.5 6.5 5 3 6v12c3.5-1 6.5-.5 9 1.5 2.5-2 5.5-2.5 9-1.5V6c-3.5-1-6.5-.5-9 1.5v12"/>'
    '<path d="M6 12h3m-1.5-1.5v3m7.5-.5h3"/></svg>'
)
QUICK_PROMPTS = (
    ("常见疾病", "高血压有哪些常见危险因素？", "pulse"),
    ("体检指标", "如何理解体检报告中的异常指标？", "report"),
    ("健康生活", "怎样改善日常睡眠质量？", "moon"),
    ("用药常识", "初次阅读药品说明书时应留意哪些信息？", "pill"),
    ("常见疾病", "普通感冒和流感有什么区别？", "pulse"),
)
SIDEBAR_ICON = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
    'stroke-linejoin="round" aria-hidden="true">'
    '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M9 5v14"/></svg>'
)


# 构建 Gradio 界面
with gr.Blocks(
    title="赛博华佗",
    fill_width=True,
    theme=gr.themes.Default(font=["sans-serif"], font_mono=["monospace"]),
    css=Path(__file__).with_name("interface.css").read_text(encoding="utf-8"),
    js="""
    () => {
        document.documentElement.lang = "zh-CN";
        const viewport = document.querySelector('meta[name="viewport"]');
        viewport.content += ", interactive-widget=resizes-content";

        const app = document.getElementById("cd-app");
        const modes = document.getElementById("cd-modes");
        const composer = document.getElementById("cd-composer");
        const sidebar = document.getElementById("cd-sidebar");
        const sidebarToggle = document.getElementById("cd-sidebar-toggle");
        const historyPanel = document.getElementById("cd-history");
        const historyList = historyPanel?.querySelector(".cd-history-list");
        const historyStorageKey = "cyber-doctor:history:v1";
        const browserStorageKey = "cyber-doctor:browser-id";
        const browserId = localStorage.getItem(browserStorageKey) || crypto.randomUUID();
        localStorage.setItem(browserStorageKey, browserId);
        const compact = matchMedia("(max-width: 640px)");
        let pendingPrompt;

        const newHistoryId = () => {
            if (crypto.randomUUID) {
                return crypto.randomUUID();
            }
            return Date.now() + "-" + Math.random().toString(16).slice(2);
        };

        const readHistoryStore = () => {
            const raw = localStorage.getItem(historyStorageKey);
            if (!raw) {
                return {version: 1, currentId: null, items: []};
            }
            try {
                const store = JSON.parse(raw);
                if (!store || !Array.isArray(store.items)) {
                    throw new Error("Invalid history store");
                }
                return store;
            } catch (error) {
                console.warn("无法读取浏览器中的历史会话缓存", error);
                localStorage.removeItem(historyStorageKey);
                return {version: 1, currentId: null, items: []};
            }
        };

        const writeHistoryStore = (store) => {
            localStorage.setItem(historyStorageKey, JSON.stringify(store));
        };

        const textFromContent = (content) => {
            if (typeof content === "string") {
                return content.replace(/<[^>]*>/g, " ").replace(/\\s+/g, " ").trim();
            }
            if (Array.isArray(content)) {
                return content.map((item) => textFromContent(item)).join(" ").trim();
            }
            if (content && typeof content === "object") {
                return textFromContent(
                    content.text
                    || content.alt_text
                    || content.file?.orig_name
                    || content.file?.path
                    || content.orig_name
                    || content.path
                    || "",
                );
            }
            return "";
        };

        const sanitizeMessages = (messages) => {
            const copied = JSON.parse(JSON.stringify(messages || []));
            const imageTag = /<img\\b[^>]*src=["']data:image\\/[^"']+["'][^>]*>/gi;
            for (const message of copied) {
                if (typeof message.content === "string") {
                    message.content = message.content.replace(imageTag, "【图片附件】");
                } else if (message.content && typeof message.content === "object" && !Array.isArray(message.content)) {
                    const {url, ...restContent} = message.content;
                    message.content = restContent;
                } else if (Array.isArray(message.content)) {
                    message.content = message.content.map((part) => {
                        if (typeof part === "string") {
                            return part.replace(imageTag, "【图片附件】");
                        }
                        if (part && typeof part.text === "string") {
                            return {...part, text: part.text.replace(imageTag, "【图片附件】")};
                        }
                        if (part && part.type === "file" && part.file && typeof part.file === "object") {
                            const {url, ...restFile} = part.file;
                            return {...part, file: restFile};
                        }
                        return part;
                    });
                }
            }
            return copied;
        };

        const historyTitle = (messages) => {
            const firstUserMessage = (messages || []).find((message) => message.role === "user");
            const title = firstUserMessage ? textFromContent(firstUserMessage.content) : "";
            return (title || "新对话").slice(0, 36);
        };

        window.__cdRunningHistoryIds = new Set();

        const renderHistoryList = () => {
            if (!historyList) {
                return;
            }
            const store = readHistoryStore();
            const items = [...store.items].sort((left, right) => right.updatedAt - left.updatedAt);
            historyList.replaceChildren();
            if (!items.length) {
                const empty = document.createElement("p");
                empty.className = "cd-history-empty";
                empty.textContent = "暂无历史会话";
                historyList.append(empty);
                return;
            }
            for (const item of items) {
                const isRunning = window.__cdRunningHistoryIds.has(item.id);
                const button = document.createElement("button");
                button.type = "button";
                button.className = "cd-history-item";
                button.dataset.historyId = item.id;
                button.classList.toggle("active", item.id === window.__cdCurrentHistoryId);
                button.classList.toggle("running", isRunning);
                button.setAttribute("aria-label", "打开历史会话：" + item.title);

                const titleRow = document.createElement("span");
                titleRow.className = "cd-history-item-head";
                const title = document.createElement("span");
                title.className = "cd-history-item-title";
                title.textContent = item.title;
                titleRow.append(title);
                if (isRunning) {
                    const badge = document.createElement("span");
                    badge.className = "cd-history-running-badge";
                    badge.textContent = "回复中";
                    titleRow.append(badge);
                }

                const time = document.createElement("time");
                time.className = "cd-history-item-time";
                time.textContent = new Intl.DateTimeFormat("zh-CN", {
                    month: "numeric",
                    day: "numeric",
                    hour: "2-digit",
                    minute: "2-digit",
                }).format(new Date(item.updatedAt));
                button.append(titleRow, time);
                historyList.append(button);
            }
        };

        const selectHistory = (id) => {
            const store = readHistoryStore();
            const item = store.items.find((entry) => entry.id === id);
            window.__cdCurrentHistoryId = id;
            window.__cdHistoryPayload = JSON.stringify({
                id,
                browserId,
                messages: item?.messages || [],
            });
            store.currentId = id;
            writeHistoryStore(store);
            renderHistoryList();
            document.querySelector("#cd-history-select button, button#cd-history-select")?.click();
            setSidebar(false, false);
        };

        window.__cdCreateNewSession = () => {
            const store = readHistoryStore();
            const newId = newHistoryId();
            window.__cdCurrentHistoryId = newId;
            window.__cdHistoryPayload = JSON.stringify({id: newId, messages: []});
            store.currentId = newId;
            writeHistoryStore(store);
            renderHistoryList();
            return newId;
        };

        window.__cdClearCurrentSession = () => {
            const store = readHistoryStore();
            const currentId = window.__cdCurrentHistoryId;
            store.items = store.items.filter((item) => item.id !== currentId);
            store.currentId = currentId;
            writeHistoryStore(store);
            renderHistoryList();
        };

        window.__cdSyncBackgroundJobs = (rawPayload) => {
            if (!rawPayload) {
                return;
            }
            let data;
            try {
                data = JSON.parse(rawPayload);
            } catch (error) {
                console.warn("无法解析后台会话同步数据", error);
                return;
            }
            window.__cdRunningHistoryIds = new Set(data.runningIds || []);
            const snapshots = Array.isArray(data.snapshots) ? data.snapshots : [];
            if (snapshots.length) {
                const store = readHistoryStore();
                const byId = new Map(store.items.map((entry) => [entry.id, entry]));
                for (const snap of snapshots) {
                    const safeMessages = sanitizeMessages(snap.messages || []);
                    if (!safeMessages.length) {
                        continue;
                    }
                    const existing = byId.get(snap.id);
                    const nextUpdatedAt = Number.isFinite(snap.updatedAt)
                        ? snap.updatedAt
                        : (existing?.updatedAt || Date.now());
                    byId.set(snap.id, {
                        id: snap.id,
                        title: historyTitle(safeMessages),
                        updatedAt: nextUpdatedAt,
                        messages: safeMessages,
                    });
                }
                store.items = [...byId.values()]
                    .sort((left, right) => right.updatedAt - left.updatedAt)
                    .slice(0, 30);
                store.currentId = window.__cdCurrentHistoryId;
                try {
                    writeHistoryStore(store);
                } catch (error) {
                    console.error("无法保存后台会话历史缓存", error);
                }
            }
            renderHistoryList();
        };

        const initialStore = readHistoryStore();
        const initialItem = initialStore.items.find((item) => item.id === initialStore.currentId)
            || [...initialStore.items].sort((left, right) => right.updatedAt - left.updatedAt)[0];
        window.__cdCurrentHistoryId = initialItem?.id || newHistoryId();
        window.__cdHistoryPayload = JSON.stringify({
            id: window.__cdCurrentHistoryId,
            browserId,
            messages: initialItem?.messages || [],
        });
        renderHistoryList();

        const labelControls = () => {
            for (const button of modes.querySelectorAll(".cd-mode")) {
                button.setAttribute("aria-pressed", button.classList.contains("primary"));
            }
            for (const [selector, label] of [
                ["textarea", "消息"],
                [".upload-button", "上传文件"],
                [".submit-button", "发送消息"],
                [".stop-button", "停止回复"],
            ]) {
                const control = composer.querySelector("#cd-message-input " + selector);
                control?.setAttribute("aria-label", label);
            }
            const field = composer.querySelector("#cd-message-input textarea");
            if (pendingPrompt && field?.getClientRects().length) {
                field.value = pendingPrompt;
                pendingPrompt = undefined;
                field.dispatchEvent(new Event("input", {bubbles: true}));
                field.focus();
            }
        };

        const setSidebar = (open, moveFocus = true) => {
            app.toggleAttribute("data-sidebar-open", open);
            sidebarToggle.setAttribute("aria-expanded", open);
            sidebarToggle.setAttribute("aria-label", open ? "收起侧栏" : "展开侧栏");
            if (moveFocus) {
                (open ? document.getElementById("cd-new") : sidebarToggle).focus();
            }
        };
        compact.addEventListener("change", () => setSidebar(false, false));
        sidebarToggle.addEventListener("click", () => setSidebar(!app.hasAttribute("data-sidebar-open")));
        app.addEventListener("click", (event) => {
            const historyButton = event.target.closest("[data-history-id]");
            if (historyButton) {
                selectHistory(historyButton.dataset.historyId);
                return;
            }
            const prompt = event.target.closest("button[data-prompt]");
            if (prompt) {
                pendingPrompt = prompt.dataset.prompt;
                setSidebar(false, false);
                if (document.getElementById("cd-mode-voice").classList.contains("primary")) {
                    document.getElementById("cd-mode-text").click();
                }
                labelControls();
                return;
            }
            if (app.hasAttribute("data-sidebar-open") && !sidebarToggle.contains(event.target)) {
                if (event.target.closest("#cd-new, .cd-mode") || !sidebar.contains(event.target)) {
                    setSidebar(false, sidebar.contains(event.target));
                }
            }
        });
        app.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && app.hasAttribute("data-sidebar-open")) {
                setSidebar(false);
            }
        });

        labelControls();
        const observer = new MutationObserver(labelControls);
        observer.observe(modes, {subtree: true, attributes: true, attributeFilter: ["class"]});
        observer.observe(composer, {subtree: true, childList: true, attributes: true, attributeFilter: ["class"]});
    }
    """,
) as demo:
    with gr.Row(elem_id="cd-app"):
        with gr.Column(elem_id="cd-sidebar", min_width=0):
            gr.HTML(
                f'<div class="cd-brand"><span class="cd-brand-mark">{ASSISTANT_MARK}</span>'
                '<div><h1>赛博华佗</h1><p>AI 健康知识助手</p></div></div>',
                elem_id="cd-brand",
            )
            new_chat = gr.Button(value="新对话", elem_id="cd-new", min_width=0)
            gr.HTML(
                '<section><h2>历史会话</h2><div class="cd-history-list" role="list"></div></section>',
                elem_id="cd-history",
            )
            gr.HTML(
                '<a href="https://github.com/ZeroTang05/cyber-doctor" target="_blank" '
                'rel="noopener noreferrer">项目源码<span aria-hidden="true">↗</span></a>',
                elem_id="cd-source",
            )
            with gr.Column(elem_id="cd-modes", min_width=0, scale=0):
                gr.HTML('<h2>对话模式</h2>', elem_id="cd-mode-label")
                toggle_text_button = gr.Button(
                    "文本对话", variant="primary", elem_id="cd-mode-text",
                    elem_classes=["cd-mode"], min_width=0,
                )
                toggle_voice_button = gr.Button(
                    "语音对话", elem_id="cd-mode-voice", elem_classes=["cd-mode"], min_width=0,
                )
            history_loader = gr.Textbox(value="", visible=False, elem_id="cd-history-loader")
            history_select = gr.Button(value="", elem_id="cd-history-select")
            bg_sync_box = gr.Textbox(value="", elem_id="cd-bg-sync")
            active_session_id = gr.State("")
            rendered_state = gr.State(("", -1, False, -1))
            sync_timer = gr.Timer(value=0.2)

        with gr.Column(elem_id="cd-workspace", min_width=0):
            with gr.Row(elem_id="cd-toolbar"):
                gr.HTML(
                    '<div class="cd-toolbar-title">'
                    '<button id="cd-sidebar-toggle" type="button" aria-label="展开侧栏" '
                    f'aria-controls="cd-sidebar" aria-expanded="false">{SIDEBAR_ICON}</button>'
                    '<div><h2>健康问答</h2><span class="cd-compact-brand">赛博华佗</span></div></div>',
                    elem_id="cd-title",
                )
                clear = gr.Button(value="清除记录", elem_id="cd-clear", min_width=0)

            with gr.Column(elem_id="cd-conversation", min_width=0):
                chatbot = gr.Chatbot(
                    height="100%",
                    elem_id="cd-chat",
                    show_label=False,
                    container=False,
                    buttons=["share", "copy_all"],
                    avatar_images=AVATAR,
                    latex_delimiters=[
                        {"left": "\\(", "right": "\\)", "display": True},
                        {"left": "\\[", "right": "\\]", "display": True},
                        {"left": "$$", "right": "$$", "display": True},
                        {"left": "$", "right": "$", "display": True},
                    ],
                )
                gr.HTML(
                    f'<section class="cd-welcome-inner"><span class="cd-welcome-mark">{ASSISTANT_MARK}</span>'
                    '<h2>今天想了解什么？</h2>'
                    '<p>从健康知识到医学资料解读，开启一次清晰、简单的交流。</p>'
                    '<div class="cd-welcome-prompts" role="group" aria-label="快捷提问">'
                    + "".join(
                        f'<button type="button" class="cd-prompt" data-icon="{icon}" data-prompt="{question}">'
                        f'<span>{question}</span></button>'
                        for _, question, icon in (*QUICK_PROMPTS[:3], QUICK_PROMPTS[4])
                    )
                    + '</div></section>',
                    elem_id="cd-welcome",
                )

            with gr.Column(elem_id="cd-composer", min_width=0, scale=0):
                chat_input = gr.MultimodalTextbox(
                    interactive=True,
                    file_count="multiple",
                    placeholder="输入消息或上传文件…",
                    show_label=False,
                    max_lines=6,
                    min_width=0,
                    submit_btn=True,
                    stop_btn=False,
                    elem_id="cd-message-input",
                )
                audio_input = gr.Audio(
                    sources=["microphone", "upload"],
                    label="录音输入",
                    visible=False,
                    type="filepath",
                    elem_id="cd-audio-input",
                )
                submit_audio_button = gr.Button(
                    "发送", visible=False, interactive=False, variant="primary", elem_id="cd-audio-send",
                )
    new_chat.click(
        fn=new_session,
        inputs=[history_loader, rendered_state],
        outputs=[chatbot, chat_input, audio_input, active_session_id, rendered_state, bg_sync_box],
        js="(loader, state) => [window.__cdCreateNewSession(), state]",
        queue=False,
        api_visibility="private",
    )
    clear.click(
        fn=clear_session,
        inputs=[active_session_id, rendered_state],
        outputs=[chatbot, chat_input, audio_input, rendered_state, bg_sync_box],
        js="(sid, state) => { window.__cdClearCurrentSession(); return [sid, state]; }",
        queue=False,
        api_visibility="private",
    )

    chat_input.submit(
        fn=submit_text_chat,
        inputs=[chatbot, chat_input, active_session_id, rendered_state],
        outputs=[chatbot, chat_input, active_session_id, rendered_state, bg_sync_box],
        queue=False,
        api_name="grodio_view",
    )
    chat_input.stop(
        fn=stop_active_session,
        inputs=[active_session_id, rendered_state],
        outputs=[chatbot, chat_input, rendered_state, bg_sync_box],
        queue=False,
        api_visibility="private",
    )
    bg_sync_box.change(
        fn=None,
        inputs=[bg_sync_box],
        outputs=None,
        js="(payload) => { window.__cdSyncBackgroundJobs(payload); return []; }",
    )
    sync_timer.tick(
        fn=sync_active_session,
        inputs=[active_session_id, rendered_state],
        outputs=[chatbot, chat_input, rendered_state, bg_sync_box],
        queue=False,
        show_progress="hidden",
        api_visibility="private",
    )
    demo.load(
        fn=restore_history,
        inputs=[history_loader, rendered_state],
        outputs=[chatbot, chat_input, active_session_id, rendered_state, bg_sync_box],
        js="(loader, state) => [window.__cdHistoryPayload || '', state]",
        queue=False,
    )
    history_select.click(
        fn=restore_history,
        inputs=[history_loader, rendered_state],
        outputs=[chatbot, chat_input, active_session_id, rendered_state, bg_sync_box],
        js="(loader, state) => [window.__cdHistoryPayload || '', state]",
        queue=False,
    )
    # 切换按钮点击事件
    toggle_voice_button.click(
        fn=toggle_voice_mode,
        inputs=None,
        outputs=[
            chat_input,
            audio_input,
            toggle_voice_button,
            toggle_text_button,
            submit_audio_button,
        ],
    )

    toggle_text_button.click(
        fn=toggle_text_mode,
        inputs=None,
        outputs=[
            chat_input,
            audio_input,
            toggle_voice_button,
            toggle_text_button,
            submit_audio_button,
        ],
    )

    audio_input.change(
        fn=lambda audio: gr.update(interactive=audio is not None),
        inputs=audio_input,
        outputs=submit_audio_button,
        queue=False,
        api_visibility="private",
    )
    submit_audio_button.click(
        fn=submit_voice_chat,
        inputs=[chatbot, audio_input, active_session_id, rendered_state],
        outputs=[chatbot, chat_input, active_session_id, rendered_state, bg_sync_box],
        queue=False,
        api_name="gradio_audio_view",
    )


# 启动应用
def start_gradio():
    demo.launch(server_name="127.0.0.1", server_port=10032, share=False, favicon_path=AVATAR[1])


if __name__ == "__main__":
    start_gradio()
