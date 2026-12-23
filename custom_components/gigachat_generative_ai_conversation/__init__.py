"""The Sber GigaChat AI integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
from types import MappingProxyType
from typing import Any

from homeassistant.components import ai_task
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
    llm,
)

from .const import (
    CONF_CHAT_MODEL,
    CONF_CLOUD_RU_API_KEY,
    CONF_IMAGE_MODEL,
    CONF_LLM_HASS_API,
    CONF_MAX_TOKENS,
    CONF_PROMPT,
    CONF_RECOMMENDED,
    CONF_SPEECH_AUTH_KEY,
    CONF_STT_MODEL,
    CONF_TEMPERATURE,
    CONF_TTS_MODEL,
    CONF_TTS_VOICE,
    DEFAULT_AI_TASK_EVALUATE_NAME,
    DEFAULT_AI_TASK_IMAGE_NAME,
    DEFAULT_AI_TASK_NAME,
    DEFAULT_CHAT_MODEL,
    DEFAULT_CONVERSATION_NAME,
    DEFAULT_PROMPT,
    DEFAULT_STT_NAME,
    DEFAULT_TTS_MODEL,
    DEFAULT_TTS_NAME,
    DEFAULT_TTS_VOICE,
    DOMAIN,
    PLATFORMS,
    RECOMMENDED_AI_TASK_IMAGE_OPTIONS,
    RECOMMENDED_AI_TASK_OPTIONS,
    RECOMMENDED_EVALUATE_OPTIONS,
    RECOMMENDED_MAX_TOKENS,
    RECOMMENDED_STT_OPTIONS,
    RECOMMENDED_TEMPERATURE,
    SUBENTRY_TYPE_AI_TASK_DATA,
    SUBENTRY_TYPE_AI_TASK_EVALUATE,
    SUBENTRY_TYPE_AI_TASK_IMAGE,
    SUBENTRY_TYPE_CONVERSATION,
    SUBENTRY_TYPE_STT,
    SUBENTRY_TYPE_TTS,
    get_recommended_model,
)

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_SUPPORTS_EVALUATE = bool(
    getattr(ai_task.AITaskEntityFeature, "EVALUATE", 0)
) and hasattr(ai_task, "EvaluationTaskResult")


@dataclass
class GigaChatRuntimeData:
    """Runtime cache for Sber OAuth tokens, quota balances, and Cloud.ru state."""

    tokens: dict[str, dict[str, Any]] = field(default_factory=dict)
    token_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    sber_balance: dict[str, Any] = field(default_factory=dict)
    cloud_ru_exhausted_until: float = 0.0
    cloud_ru_pricing: dict[str, tuple[float, float]] = field(default_factory=dict)


type GigaChatConfigEntry = ConfigEntry[GigaChatRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: GigaChatConfigEntry) -> bool:
    """Set up Sber GigaChat AI from a config entry."""
    entry.runtime_data = GigaChatRuntimeData()

    entity_registry = er.async_get(hass)
    for ent in er.async_entries_for_config_entry(entity_registry, entry.entry_id):
        if (
            ent.config_subentry_id is None
            or ent.config_subentry_id not in entry.subentries
        ):
            _LOGGER.debug(
                "Removing orphaned entity %s (subentry_id=%s)",
                ent.entity_id,
                ent.config_subentry_id,
            )
            entity_registry.async_remove(ent.entity_id)

    existing_types = {sub.subentry_type for sub in entry.subentries.values()}

    if SUBENTRY_TYPE_CONVERSATION not in existing_types:
        raw_api = entry.options.get(CONF_LLM_HASS_API, [llm.LLM_API_ASSIST])
        if isinstance(raw_api, str):
            llm_apis = [raw_api] if raw_api != "none" else [llm.LLM_API_ASSIST]
        elif isinstance(raw_api, list) and raw_api and raw_api != ["none"]:
            llm_apis = raw_api
        else:
            llm_apis = [llm.LLM_API_ASSIST]

        conv_opts = {
            CONF_LLM_HASS_API: llm_apis,
            CONF_CHAT_MODEL: entry.options.get(CONF_CHAT_MODEL, DEFAULT_CHAT_MODEL),
            CONF_PROMPT: entry.options.get(CONF_PROMPT, DEFAULT_PROMPT),
            CONF_TEMPERATURE: entry.options.get(
                CONF_TEMPERATURE, RECOMMENDED_TEMPERATURE
            ),
            CONF_MAX_TOKENS: entry.options.get(CONF_MAX_TOKENS, RECOMMENDED_MAX_TOKENS),
        }
        hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                data=MappingProxyType(conv_opts),
                subentry_type=SUBENTRY_TYPE_CONVERSATION,
                title=DEFAULT_CONVERSATION_NAME,
                unique_id=None,
            ),
        )
    else:
        for sub in list(entry.subentries.values()):
            if sub.subentry_type == SUBENTRY_TYPE_CONVERSATION:
                new_data = dict(sub.data)
                api_val = new_data.get(CONF_LLM_HASS_API)
                if api_val in ("none", ["none"]):
                    new_data[CONF_LLM_HASS_API] = [llm.LLM_API_ASSIST]
                    hass.config_entries.async_update_subentry(
                        entry, sub, data=new_data
                    )
                elif isinstance(api_val, str):
                    new_data[CONF_LLM_HASS_API] = [api_val]
                    hass.config_entries.async_update_subentry(
                        entry, sub, data=new_data
                    )

    if entry.data.get(CONF_CLOUD_RU_API_KEY) or entry.data.get(CONF_SPEECH_AUTH_KEY):
        if SUBENTRY_TYPE_STT not in existing_types:
            hass.config_entries.async_add_subentry(
                entry,
                ConfigSubentry(
                    data=MappingProxyType(RECOMMENDED_STT_OPTIONS),
                    subentry_type=SUBENTRY_TYPE_STT,
                    title=DEFAULT_STT_NAME,
                    unique_id=None,
                ),
            )
        else:
            for sub in list(entry.subentries.values()):
                if sub.subentry_type == SUBENTRY_TYPE_STT and not sub.data:
                    hass.config_entries.async_update_subentry(
                        entry, sub, data=dict(RECOMMENDED_STT_OPTIONS)
                    )

        if SUBENTRY_TYPE_TTS not in existing_types:
            default_tts_model = (
                "SaluteSpeech"
                if (
                    entry.data.get(CONF_SPEECH_AUTH_KEY)
                    and not entry.data.get(CONF_CLOUD_RU_API_KEY)
                )
                else DEFAULT_TTS_MODEL
            )
            tts_opts = {
                CONF_TTS_MODEL: entry.options.get(CONF_TTS_MODEL, default_tts_model),
                CONF_TTS_VOICE: entry.options.get(CONF_TTS_VOICE, DEFAULT_TTS_VOICE),
            }
            hass.config_entries.async_add_subentry(
                entry,
                ConfigSubentry(
                    data=MappingProxyType(tts_opts),
                    subentry_type=SUBENTRY_TYPE_TTS,
                    title=DEFAULT_TTS_NAME,
                    unique_id=None,
                ),
            )
        else:
            for sub in list(entry.subentries.values()):
                if (
                    sub.subentry_type == SUBENTRY_TYPE_TTS
                    and CONF_TTS_MODEL not in sub.data
                ):
                    default_tts_model = (
                        "SaluteSpeech"
                        if (
                            entry.data.get(CONF_SPEECH_AUTH_KEY)
                            and not entry.data.get(CONF_CLOUD_RU_API_KEY)
                        )
                        else DEFAULT_TTS_MODEL
                    )
                    new_tts_data = {
                        CONF_TTS_MODEL: default_tts_model,
                        **dict(sub.data),
                    }
                    hass.config_entries.async_update_subentry(
                        entry, sub, data=new_tts_data
                    )

    if SUBENTRY_TYPE_AI_TASK_DATA not in existing_types:
        hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                data=MappingProxyType(RECOMMENDED_AI_TASK_OPTIONS),
                subentry_type=SUBENTRY_TYPE_AI_TASK_DATA,
                title=DEFAULT_AI_TASK_NAME,
                unique_id=None,
            ),
        )
    else:
        for sub in list(entry.subentries.values()):
            if sub.subentry_type == SUBENTRY_TYPE_AI_TASK_DATA and not sub.data:
                hass.config_entries.async_update_subentry(
                    entry, sub, data=dict(RECOMMENDED_AI_TASK_OPTIONS)
                )

    if SUBENTRY_TYPE_AI_TASK_IMAGE not in existing_types:
        hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                data=MappingProxyType(RECOMMENDED_AI_TASK_IMAGE_OPTIONS),
                subentry_type=SUBENTRY_TYPE_AI_TASK_IMAGE,
                title=DEFAULT_AI_TASK_IMAGE_NAME,
                unique_id=None,
            ),
        )
    else:
        for sub in list(entry.subentries.values()):
            if sub.subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE and not sub.data:
                hass.config_entries.async_update_subentry(
                    entry,
                    sub,
                    data=dict(RECOMMENDED_AI_TASK_IMAGE_OPTIONS),
                )

    if _SUPPORTS_EVALUATE and SUBENTRY_TYPE_AI_TASK_EVALUATE not in existing_types:
        hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                data=MappingProxyType(RECOMMENDED_EVALUATE_OPTIONS),
                subentry_type=SUBENTRY_TYPE_AI_TASK_EVALUATE,
                title=DEFAULT_AI_TASK_EVALUATE_NAME,
                unique_id=None,
            ),
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    device_registry = dr.async_get(hass)
    entry_devices = dr.async_entries_for_config_entry(
        device_registry, entry.entry_id
    )
    for sub in entry.subentries.values():
        rec_model = get_recommended_model(entry.data, sub.subentry_type)
        if sub.subentry_type in (
            SUBENTRY_TYPE_CONVERSATION,
            SUBENTRY_TYPE_AI_TASK_DATA,
            SUBENTRY_TYPE_AI_TASK_IMAGE,
            SUBENTRY_TYPE_AI_TASK_EVALUATE,
        ):
            if sub.data.get(CONF_RECOMMENDED, True):
                disp_model = rec_model
            elif sub.subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE:
                disp_model = str(sub.data.get(CONF_IMAGE_MODEL) or rec_model)
            else:
                disp_model = str(sub.data.get(CONF_CHAT_MODEL) or rec_model)
        elif sub.subentry_type == SUBENTRY_TYPE_STT:
            disp_model = str(sub.data.get(CONF_STT_MODEL) or rec_model)
        elif sub.subentry_type == SUBENTRY_TYPE_TTS:
            disp_model = str(sub.data.get(CONF_TTS_MODEL) or rec_model)
        else:
            disp_model = rec_model

        dev = next(
            (
                d
                for d in entry_devices
                if (DOMAIN, sub.subentry_id) in d.identifiers
            ),
            None,
        )
        if dev is not None and (dev.model != disp_model or dev.name != sub.title):
            device_registry.async_update_device(
                dev.id,
                name=sub.title,
                model=disp_model,
            )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: GigaChatConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

