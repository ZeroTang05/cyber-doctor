"""Edge TTS 语音合成接口与语音朗读文本 Unicode 预处理。"""
import asyncio
import hashlib
import os
import re
import unicodedata

from bs4 import BeautifulSoup
import emoji
import markdown

from env import get_app_root

_OUTPUT_DIR = os.path.join(get_app_root(), "data/cache/audio")

# 仅保留对语音停顿和数值表达有意义的标点与常用可读符号；其余符号、装饰符、控制符统一过滤。
_ALLOWED_TTS_SYMBOLS = frozenset("，。！？、；：（）“”‘’—…,.!?;:()'\"-+%/")

# 匹配裸露的 URL 链接，避免 TTS 逐字母朗读网址。
_URL_PATTERN = re.compile(r"https?://[^\s\)\]>）】，。；;]+", re.IGNORECASE)
# 匹配带数字的医学/生活常见比较符号与范围符号，在过滤前转为自然中文读法。
_LE_PATTERN = re.compile(r"≤\s*(?=\d)")
_GE_PATTERN = re.compile(r"≥\s*(?=\d)")
_LT_PATTERN = re.compile(r"[<＜]\s*(?=\d)")
_GT_PATTERN = re.compile(r"[>＞]\s*(?=\d)")
_RANGE_TILDE_PATTERN = re.compile(r"(?<=\d)\s*[~～]\s*(?=\d)")
# 匹配 Markdown 链接中直接展示网址的裸链接文本，避免保留无意义链接字符串。
_MULTI_SPACE_PATTERN = re.compile(r"[ \t\u3000]+")
_MULTI_NEWLINE_PATTERN = re.compile(r"\n{2,}")


def _is_tts_allowed_char(ch: str) -> bool:
    """按 Unicode 通用类别白名单判断单个字符是否允许进入 TTS 朗读。"""
    if ch in ("\n", " "):
        return True
    if ch in _ALLOWED_TTS_SYMBOLS:
        return True
    category = unicodedata.category(ch)
    # 保留所有自然语言字母/汉字（L*）与数字（N*）；
    # 滤除各类符号（So/Sk/Sm/Sc）、不可见格式控制符（Cf/Cc）、私用区图标（Co）及装饰性标点。
    return category[0] in ("L", "N")


def sanitize_tts_text(text: str) -> str:
    """对即将送入 TTS 的文本执行预处理，去除 Markdown 标记、网址、表情及非白名单 Unicode 符号。"""
    if not text:
        return ""

    # 1. 先将医学与日常高频比较/单位/范围符号转为自然读法，避免语义丢失。
    processed = text.replace("\r\n", "\n").replace("\r", "\n")
    processed = _LE_PATTERN.sub("不超过", processed)
    processed = _GE_PATTERN.sub("不少于", processed)
    processed = _LT_PATTERN.sub("小于", processed)
    processed = _GT_PATTERN.sub("大于", processed)
    processed = _RANGE_TILDE_PATTERN.sub("到", processed)
    processed = processed.replace("℃", "摄氏度")

    # 2. 用标准 Markdown + BeautifulSoup 解析去除标记语法，保留可读文本并剥离网址。
    html = markdown.markdown(processed, extensions=["tables", "fenced_code"])
    soup = BeautifulSoup(html, "html.parser")
    for anchor in soup.find_all("a"):
        anchor_text = anchor.get_text(" ", strip=True)
        if _URL_PATTERN.fullmatch(anchor_text):
            anchor.decompose()
    for block in soup.find_all(("p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "blockquote", "div", "pre", "br")):
        block.append("\n")
    plain_text = soup.get_text(separator="")
    plain_text = _URL_PATTERN.sub("", plain_text)

    # 3. 使用 emoji 库移除所有标准及复合表情（含肤色修饰、ZWJ 组合、国旗、键帽数字）。
    plain_text = emoji.replace_emoji(plain_text, replace="")

    # 4. 按 Unicode 类别白名单逐字符筛选，滤除装饰符号、颜文字、零宽字符与非常规标点。
    filtered_chars = []
    for ch in plain_text:
        if ch in ("\t", "\u3000"):
            filtered_chars.append(" ")
        elif _is_tts_allowed_char(ch):
            filtered_chars.append(ch)
    cleaned = "".join(filtered_chars)

    # 5. 规整空白与连续标点，保留自然段落停顿。
    lines = []
    for raw_line in cleaned.split("\n"):
        line = _MULTI_SPACE_PATTERN.sub(" ", raw_line).strip()
        # 剔除过滤后仅剩标点符号的空壳行
        if not any(unicodedata.category(ch)[0] in ("L", "N") for ch in line):
            continue
        lines.append(line)
    cleaned = "\n".join(lines)
    cleaned = _MULTI_NEWLINE_PATTERN.sub("\n", cleaned).strip()
    return cleaned


def get_file_path(text: str, model_name: str = "") -> str:
    """根据音色名称与待朗读文本生成唯一缓存文件路径。"""
    cache_key = f"{model_name}:{text}" if model_name else text
    file_name = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()
    return os.path.join(_OUTPUT_DIR, f"{file_name}.mp3")


def audio_generate(text: str, model_name: str) -> str:
    """将文本预处理后通过 Edge TTS 合成 MP3 音频文件并返回路径。"""
    import edge_tts

    tts_text = sanitize_tts_text(text)
    if not tts_text:
        raise ValueError("清洗后的语音文本为空，无法生成语音")

    os.makedirs(_OUTPUT_DIR, exist_ok=True)
    _output_file = get_file_path(tts_text, model_name)

    # 异步调用 _generating 函数，使得 I/O 时可以进行其他操作
    async def _generating() -> None:
        communicate = edge_tts.Communicate(tts_text, model_name)
        await communicate.save(_output_file)

    asyncio.run(_generating())

    return _output_file
