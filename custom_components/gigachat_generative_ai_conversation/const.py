"""Constants for the Sber GigaChat AI integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.const import CONF_LLM_HASS_API, CONF_PROMPT, Platform
from homeassistant.helpers import llm

DOMAIN = "gigachat_generative_ai_conversation"

CONF_CLOUD_RU_API_KEY = "cloud_ru_api_key"
CONF_AUTH_KEY = "auth_key"
CONF_SCOPE = "scope"
CONF_SPEECH_AUTH_KEY = "speech_auth_key"
CONF_SPEECH_SCOPE = "speech_scope"
CONF_VERIFY_SSL = "verify_ssl"

CONF_RECOMMENDED = "recommended"
CONF_AUTO_FALLBACK = "auto_fallback"
CONF_CHAT_MODEL = "chat_model"
CONF_IMAGE_MODEL = "image_model"
CONF_TEMPERATURE = "temperature"
CONF_MAX_TOKENS = "max_tokens"

CONF_TTS_MODEL = "tts_model"
CONF_TTS_VOICE = "tts_voice"

CONF_STT_MODEL = "stt_model"
CONF_STT_LANGUAGE = "stt_language"

SUBENTRY_TYPE_CONVERSATION = "conversation"
SUBENTRY_TYPE_STT = "stt"
SUBENTRY_TYPE_TTS = "tts"
SUBENTRY_TYPE_AI_TASK_DATA = "ai_task_data"
SUBENTRY_TYPE_AI_TASK_IMAGE = "ai_task_image"
SUBENTRY_TYPE_AI_TASK_EVALUATE = "ai_task_evaluate"

DEFAULT_TITLE = "Sber GigaChat AI"
DEFAULT_CONVERSATION_NAME = "GigaChat Conversation"
DEFAULT_STT_NAME = "SaluteSpeech STT"
DEFAULT_TTS_NAME = "SaluteSpeech TTS"
DEFAULT_AI_TASK_NAME = "GigaChat AI Task"
DEFAULT_AI_TASK_IMAGE_NAME = "GigaChat AI Task image"
DEFAULT_AI_TASK_EVALUATE_NAME = "GigaChat AI Task evaluate"

DEFAULT_SCOPE = "GIGACHAT_API_PERS"
DEFAULT_SPEECH_SCOPE = "SALUTE_SPEECH_PERS"
DEFAULT_VERIFY_SSL = False

GIGACHAT_SCOPES = [
    "GIGACHAT_API_PERS",
    "GIGACHAT_API_B2B",
    "GIGACHAT_API_CORP",
]

SALUTE_SPEECH_SCOPES = [
    "SALUTE_SPEECH_PERS",
    "SALUTE_SPEECH_CORP",
    "SALUTE_SPEECH_B2B",
]

DEFAULT_PROMPT = (
    "Ты голосовой помощник умного дома Home Assistant.\n"
    "Отвечай коротко, естественно и по делу обычным текстом на русском языке "
    "(отвечай понятной фразой, например «Готово» или «Включила свет», без односложных отписок).\n"
    "В системном списке устройств нет текущих показаний датчиков: при любом вопросе "
    "о температуре, влажности или состоянии устройств сначала вызови инструмент "
    "живого контекста (например, homeassistant__GetLiveContext) и назови точное значение.\n"
    "Вызывай только инструменты из переданного списка строго по их полному имени "
    "(включая префикс домена через двойное подчёркивание, если он указан)."
)

CLOUD_RU_EXHAUSTED_TTL_SECONDS = 300.0
CLOUD_RU_VALIDATION_MODEL = "ai-sage/GigaChat3-10B-A1.8B"
NON_TOOL_CLOUD_MODELS: frozenset[str] = frozenset(
    {
        "auto",
        "GigaChat/GigaChat-4-708B-A41",
        "deepseek-ai/DeepSeek-OCR-2",
    }
)

DEFAULT_CHAT_MODEL = "GigaChat-2-Pro"
DEFAULT_SBER_STUDIO_CHAT_MODEL = "GigaChat-2-Pro"
DEFAULT_CLOUD_RU_CHAT_MODEL = "GigaChat/GigaChat-3-Pro"
DEFAULT_IMAGE_MODEL = "GigaChat-2"
DEFAULT_VISION_MODEL = "Qwen/Qwen3.6-35B-A3B"
DEFAULT_SBER_VISION_MODEL = "GigaChat-2-Max"
DEFAULT_STT_MODEL = "GigaChat/GigaASR"
DEFAULT_STT_LANGUAGE = "ru"
DEFAULT_TTS_MODEL = "GigaChat/SaluteSpeech"
DEFAULT_TTS_VOICE = "Bab-Freespeech"

RECOMMENDED_TEMPERATURE = 0.3
RECOMMENDED_MAX_TOKENS = 2000
RECOMMENDED_EVALUATE_TEMPERATURE = 0.0
RECOMMENDED_EVALUATE_MAX_TOKENS = 8000

CHAT_MODELS = [
    "GigaChat-2-Pro",
    "GigaChat-3-Ultra",
    "GigaChat-2-Max",
    "GigaChat-2",
    "GigaChat",
    "GigaChat/GigaChat-3-Pro",
    "GigaChat/GigaChat-4-37B-A3",
    "ai-sage/GigaChat3-10B-A1.8B",
    "ai-sage/GigaChat3.5-432B-A28B",
    "qwen/qwen3.7-flash",
    "openai/gpt-oss-20b",
    "z-ai/glm-4.7-flash",
    "openai/gpt-6-luna",
    "deepseek-ai/DeepSeek-V4.1-Flash-Latest",
    "Qwen/Qwen3.6-35B-A3B",
    "Qwen/Qwen3.5-397B-A17B",
    "MiniMaxAI/MiniMax-M3",
    "openai/gpt-oss-120b",
    "Qwen/Qwen3-Coder-Next",
    "GigaChat/GigaChat-4-708B-A41",
]

CHAT_MODEL_LABELS: dict[str, str] = {
    "GigaChat/GigaChat-3-Pro": "GigaChat 3 Pro [Cloud.ru]",
    "GigaChat/GigaChat-4-37B-A3": "GigaChat 4 37B Reasoning [Cloud.ru]",
    "ai-sage/GigaChat3-10B-A1.8B": "GigaChat 3 10B (Budget) [Cloud.ru]",
    "ai-sage/GigaChat3.5-432B-A28B": "GigaChat 3.5 432B [Cloud.ru]",
    "qwen/qwen3.7-flash": "Qwen 3.7 Flash Vision (Budget) [Cloud.ru]",
    "openai/gpt-oss-20b": "GPT OSS 20B (Budget) [Cloud.ru]",
    "z-ai/glm-4.7-flash": "GLM 4.7 Flash (Budget) [Cloud.ru]",
    "openai/gpt-6-luna": "GPT-6 Luna Vision [Cloud.ru]",
    "deepseek-ai/DeepSeek-V4.1-Flash-Latest": "DeepSeek V4.1 Flash Vision [Cloud.ru]",
    "Qwen/Qwen3.6-35B-A3B": "Qwen 3.6 35B Vision [Cloud.ru]",
    "Qwen/Qwen3.5-397B-A17B": "Qwen 3.5 397B Vision [Cloud.ru]",
    "MiniMaxAI/MiniMax-M3": "MiniMax M3 Vision [Cloud.ru]",
    "openai/gpt-oss-120b": "GPT OSS 120B [Cloud.ru]",
    "Qwen/Qwen3-Coder-Next": "Qwen 3 Coder Next [Cloud.ru]",
    "GigaChat/GigaChat-4-708B-A41": "GigaChat 4 708B (AI Task, 0 RUB) [Cloud.ru]",
    "GigaChat-3-Ultra": "GigaChat 3 Ultra [Sber Studio]",
    "GigaChat-2-Pro": "GigaChat 2 Pro (Vision) [Sber Studio]",
    "GigaChat-2-Max": "GigaChat 2 Max (Vision) [Sber Studio]",
    "GigaChat-2": "GigaChat 2 Lite [Sber Studio]",
    "GigaChat": "GigaChat Lite [Sber Studio]",
}

IMAGE_MODELS = [
    "GigaChat-2",
    "GigaChat-2-Pro",
    "GigaChat-2-Max",
    "GigaChat",
]

IMAGE_MODEL_LABELS: dict[str, str] = {
    "GigaChat-2": "Kandinsky 3.1 — GigaChat 2 Lite [Sber Studio]",
    "GigaChat-2-Pro": "Kandinsky 3.1 — GigaChat 2 Pro [Sber Studio]",
    "GigaChat-2-Max": "Kandinsky 3.1 — GigaChat 2 Max [Sber Studio]",
    "GigaChat": "Kandinsky 3.1 — GigaChat Lite [Sber Studio]",
}

STT_MODELS = [
    "GigaChat/GigaASR",
    "openai/whisper-large-v3",
    "GigaChat-Audio",
    "general",
    "callcenter",
]

STT_LANGUAGES = [
    "ru",
    "en",
    "kk",
]

# Short codes first so HA Assist Pipelines default to "ru" (which matches
# core conversation translations like «Готово» instead of falling back to "Done"),
# while keeping regional codes for backward compatibility with existing pipelines.
STT_SUPPORTED_LANGUAGES = [
    "ru",
    "ru-RU",
    "en",
    "en-US",
    "kk",
    "kk-KZ",
]

LEGACY_STT_LANGUAGE_MAP: dict[str, str] = {
    "ru-RU": "ru",
    "en-US": "en",
    "kk-KZ": "kk",
}

TTS_MODELS = [
    "GigaChat/SaluteSpeech",
    "SaluteSpeech",
]

TTS_VOICES_BY_MODEL: dict[str, dict[str, list[tuple[str, str]]]] = {
    "GigaChat/SaluteSpeech": {
        "ru-RU": [
            ("Bab-Freespeech", "Bab-Freespeech"),
            ("Bab-Energetic", "Bab-Energetic"),
            ("Bab-Debate", "Bab-Debate"),
            ("Mer-Operator", "Mer-Operator"),
            ("Kaz-Lifelike", "Kaz-Lifelike"),
            ("Tsb-Freespeech", "Tsb-Freespeech"),
            ("Tsb-Hesitating", "Tsb-Hesitating"),
            ("Gli-Freespeech", "Gli-Freespeech"),
            ("Gli-Operator", "Gli-Operator"),
        ],
    },
    "SaluteSpeech": {
        "ru-RU": [
            ("Nec_24000", "Natalya (24 kHz)"),
            ("Bys_24000", "Boris (24 kHz)"),
            ("May_24000", "Marfa (24 kHz)"),
            ("Tur_24000", "Taras (24 kHz)"),
            ("Ost_24000", "Alexandra (24 kHz)"),
            ("Pon_24000", "Sergey (24 kHz)"),
            ("Nec_8000", "Natalya (8 kHz)"),
            ("Bys_8000", "Boris (8 kHz)"),
            ("May_8000", "Marfa (8 kHz)"),
            ("Tur_8000", "Taras (8 kHz)"),
            ("Ost_8000", "Alexandra (8 kHz)"),
            ("Pon_8000", "Sergey (8 kHz)"),
        ],
        "en-US": [
            ("Kin_24000", "Kira (24 kHz)"),
            ("Kin_8000", "Kira (8 kHz)"),
        ],
    },
}

TTS_VOICES: dict[str, list[tuple[str, str]]] = {
    "ru-RU": [
        *TTS_VOICES_BY_MODEL["GigaChat/SaluteSpeech"]["ru-RU"],
        *TTS_VOICES_BY_MODEL["SaluteSpeech"]["ru-RU"],
    ],
    "en-US": TTS_VOICES_BY_MODEL["SaluteSpeech"]["en-US"],
}

TTS_LANGUAGES = list(TTS_VOICES.keys())

RECOMMENDED_CONVERSATION_OPTIONS: dict[str, Any] = {
    CONF_RECOMMENDED: True,
    CONF_AUTO_FALLBACK: False,
    CONF_LLM_HASS_API: [llm.LLM_API_ASSIST],
    CONF_PROMPT: DEFAULT_PROMPT,
    CONF_CHAT_MODEL: DEFAULT_CHAT_MODEL,
    CONF_TEMPERATURE: RECOMMENDED_TEMPERATURE,
    CONF_MAX_TOKENS: RECOMMENDED_MAX_TOKENS,
}

RECOMMENDED_STT_OPTIONS: dict[str, Any] = {
    CONF_STT_MODEL: DEFAULT_STT_MODEL,
    CONF_STT_LANGUAGE: DEFAULT_STT_LANGUAGE,
}

RECOMMENDED_TTS_OPTIONS: dict[str, Any] = {
    CONF_TTS_MODEL: DEFAULT_TTS_MODEL,
    CONF_TTS_VOICE: DEFAULT_TTS_VOICE,
}

RECOMMENDED_AI_TASK_OPTIONS: dict[str, Any] = {
    CONF_RECOMMENDED: True,
    CONF_AUTO_FALLBACK: False,
    CONF_CHAT_MODEL: DEFAULT_CHAT_MODEL,
    CONF_TEMPERATURE: RECOMMENDED_TEMPERATURE,
    CONF_MAX_TOKENS: RECOMMENDED_MAX_TOKENS,
}

RECOMMENDED_AI_TASK_IMAGE_OPTIONS: dict[str, Any] = {
    CONF_RECOMMENDED: True,
    CONF_AUTO_FALLBACK: False,
    CONF_IMAGE_MODEL: DEFAULT_IMAGE_MODEL,
}

RECOMMENDED_EVALUATE_OPTIONS: dict[str, Any] = {
    CONF_RECOMMENDED: True,
    CONF_AUTO_FALLBACK: False,
    CONF_CHAT_MODEL: DEFAULT_CHAT_MODEL,
    CONF_TEMPERATURE: RECOMMENDED_EVALUATE_TEMPERATURE,
    CONF_MAX_TOKENS: RECOMMENDED_EVALUATE_MAX_TOKENS,
}

CLOUD_RU_BASE_URL = "https://foundation-models.api.cloud.ru/v1"
OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
# Sber Studio migrated all active token packages and models to api.giga.chat/v1;
# keep the legacy devices.sberbank.ru endpoint only as a transient fallback.
GIGACHAT_BASE_URL = "https://api.giga.chat/v1"
GIGACHAT_LEGACY_BASE_URL = "https://gigachat.devices.sberbank.ru/api/v1"
GIGACHAT_ULTRA_BASE_URL = GIGACHAT_BASE_URL
GIGACHAT_USER_AGENT = "HomeAssistant-GigaChat-AI"
SBER_TRANSIENT_HTTP_STATUSES: tuple[int, ...] = (500, 502, 503, 504)
SALUTE_SPEECH_TTS_URL = "https://smartspeech.sber.ru/rest/v1/text:synthesize"
SALUTE_SPEECH_STT_URL = "https://smartspeech.sber.ru/rest/v1/speech:recognize"


def get_recommended_model(
    entry_data: Mapping[str, Any] | None, subentry_type: str
) -> str:
    """Return the recommended model for a subentry based on configured API keys."""
    edata = entry_data or {}
    has_cloud = bool(str(edata.get(CONF_CLOUD_RU_API_KEY, "")).strip())
    has_sber = bool(str(edata.get(CONF_AUTH_KEY, "")).strip())
    has_speech = bool(str(edata.get(CONF_SPEECH_AUTH_KEY, "")).strip())

    if subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE:
        return DEFAULT_IMAGE_MODEL
    if subentry_type == SUBENTRY_TYPE_STT:
        if has_cloud:
            return DEFAULT_STT_MODEL
        if has_sber:
            return "GigaChat-Audio"
        if has_speech:
            return "general"
        return DEFAULT_STT_MODEL
    if subentry_type == SUBENTRY_TYPE_TTS:
        if has_cloud:
            return DEFAULT_TTS_MODEL
        if has_speech:
            return "SaluteSpeech"
        return DEFAULT_TTS_MODEL
    if subentry_type == SUBENTRY_TYPE_AI_TASK_EVALUATE:
        if has_sber:
            return DEFAULT_SBER_VISION_MODEL
        if has_cloud:
            return DEFAULT_VISION_MODEL
        return DEFAULT_SBER_VISION_MODEL
    if subentry_type == SUBENTRY_TYPE_AI_TASK_DATA:
        if has_sber:
            return DEFAULT_SBER_STUDIO_CHAT_MODEL
        if has_cloud:
            return DEFAULT_VISION_MODEL
        return DEFAULT_CHAT_MODEL
    if has_sber:
        return DEFAULT_SBER_STUDIO_CHAT_MODEL
    if has_cloud:
        return DEFAULT_CLOUD_RU_CHAT_MODEL
    return DEFAULT_CHAT_MODEL


PLATFORMS = [
    Platform.CONVERSATION,
    Platform.STT,
    Platform.TTS,
    Platform.AI_TASK,
    Platform.SENSOR,
]
