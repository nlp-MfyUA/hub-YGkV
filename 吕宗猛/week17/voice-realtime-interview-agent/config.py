"""读取运行配置，并集中维护服务端使用的环境变量与默认值。"""
import hmac
import logging
import os
from pathlib import Path


def load_env_file(path=".env"):
    """解析简化版 .env；进程环境变量会在 _setting 中拥有更高优先级。"""
    values = {}
    env_path = Path(path)
    if not env_path.exists():
        return values
    for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


ENV = load_env_file(Path(__file__).resolve().parent / ".env")


def _setting(name, default=""):
    """按“进程环境变量、.env、默认值”的顺序读取单项配置。"""
    return os.getenv(name) or ENV.get(name, default)


def access_sign():
    return _setting("ACCESS_SIGN").strip()


def valid_sign(value):
    required = access_sign()
    return not required or hmac.compare_digest(required.encode(), (value or "").encode())


def _int_setting(name, default, min_value=1):
    try:
        return max(min_value, int(_setting(name) or default))
    except (TypeError, ValueError):
        logging.getLogger(__name__).warning("%s 无效，采用默认值 %s", name, default)
        return default


UPSTREAM_HOST = _setting("UPSTREAM_HOST")
UPSTREAM_PATH = _setting("UPSTREAM_PATH")
UPSTREAM_MODEL = _setting("UPSTREAM_MODEL")
DEFAULT_VOICE = _setting("DEFAULT_VOICE")
JEV_URL = _setting("JEV_URL")
JEV_MODEL = _setting("JEV_MODEL")
DATA_DIR = _setting("DATA_DIR")
ENV_KEY_NAMES = ("DOUBAO_API_KEY", "SEEDUPLEX_API_KEY", "ARK_API_KEY", "VOLC_API_KEY")

# 浏览器异常退出或未正常结束通话时，由服务端超时规则兜底释放上游会话。
MAX_CALL_SECONDS = _int_setting("MAX_CALL_SECONDS", 1200)
MAX_CALL_GRACE_SECONDS = _int_setting("MAX_CALL_GRACE_SECONDS", 30, 0)
AUDIO_IDLE_SECONDS = _int_setting("AUDIO_IDLE_SECONDS", 10)
JEV_RETRIES = min(5, _int_setting("JEV_RETRIES", 2, 0))

OPENAI_BASE_URL_KEY = "OPENAI_BASE_URL"
OPENAI_MODEL_KEY = "OPENAI_MODEL"


def env_api_key():
    """读取语音服务密钥，兼容项目支持的多个环境变量名称。"""
    for name in ENV_KEY_NAMES:
        value = os.getenv(name) or ENV.get(name, "")
        if value:
            return value
    return ""


def openai_env():
    """返回面试准备阶段调用题目生成模型所需的配置。"""
    api_key = _setting("OPENAI_API_KEY")
    base_url = _setting(OPENAI_BASE_URL_KEY)
    model = _setting(OPENAI_MODEL_KEY, "gpt-4o")
    return api_key, base_url, model


def jev_api_key():
    """返回面试结束后 JEV 评估使用的 DashScope 密钥。"""
    return _setting("DASHSCOPE_API_KEY")


def validate_runtime_config():
    values = {"DOUBAO_API_KEY": env_api_key(), "OPENAI_API_KEY": openai_env()[0],
              "DASHSCOPE_API_KEY": jev_api_key(), "JEV_URL": JEV_URL, "JEV_MODEL": JEV_MODEL,
              "UPSTREAM_HOST": UPSTREAM_HOST, "UPSTREAM_PATH": UPSTREAM_PATH,
              "UPSTREAM_MODEL": UPSTREAM_MODEL, "DEFAULT_VOICE": DEFAULT_VOICE}
    missing = [key for key, value in values.items() if not value]
    if missing:
        logging.getLogger(__name__).warning("部分模型功能缺少配置：%s", ", ".join(missing))
