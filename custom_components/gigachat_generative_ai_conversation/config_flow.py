"""Config flow for Sber GigaChat AI integration."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any, override
import uuid

import aiohttp
import voluptuous as vol

from homeassistant.components import ai_task
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_LLM_HASS_API, CONF_NAME, CONF_PROMPT
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import llm
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TemplateSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CHAT_MODEL_LABELS,
    CHAT_MODELS,
    CLOUD_RU_BASE_URL,
    CONF_AUTH_KEY,
    CONF_AUTO_FALLBACK,
    CONF_CHAT_MODEL,
    CONF_CLOUD_RU_API_KEY,
    CONF_IMAGE_MODEL,
    CONF_MAX_TOKENS,
    CONF_RECOMMENDED,
    CONF_SCOPE,
    CONF_SPEECH_AUTH_KEY,
    CONF_SPEECH_SCOPE,
    CONF_STT_LANGUAGE,
    CONF_STT_MODEL,
    CONF_TEMPERATURE,
    CONF_TTS_MODEL,
    CONF_TTS_VOICE,
    CONF_VERIFY_SSL,
    DEFAULT_AI_TASK_EVALUATE_NAME,
    DEFAULT_AI_TASK_IMAGE_NAME,
    DEFAULT_AI_TASK_NAME,
    DEFAULT_CHAT_MODEL,
    DEFAULT_CONVERSATION_NAME,
    DEFAULT_IMAGE_MODEL,
    DEFAULT_PROMPT,
    DEFAULT_SBER_STUDIO_CHAT_MODEL,
    DEFAULT_SCOPE,
    DEFAULT_SPEECH_SCOPE,
    DEFAULT_STT_LANGUAGE,
    DEFAULT_STT_NAME,
    DEFAULT_TITLE,
    DEFAULT_TTS_NAME,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    GIGACHAT_SCOPES,
    IMAGE_MODEL_LABELS,
    IMAGE_MODELS,
    OAUTH_URL,
    RECOMMENDED_AI_TASK_IMAGE_OPTIONS,
    RECOMMENDED_AI_TASK_OPTIONS,
    RECOMMENDED_CONVERSATION_OPTIONS,
    RECOMMENDED_EVALUATE_MAX_TOKENS,
    RECOMMENDED_EVALUATE_OPTIONS,
    RECOMMENDED_EVALUATE_TEMPERATURE,
    RECOMMENDED_MAX_TOKENS,
    RECOMMENDED_STT_OPTIONS,
    RECOMMENDED_TEMPERATURE,
    RECOMMENDED_TTS_OPTIONS,
    SALUTE_SPEECH_SCOPES,
    STT_LANGUAGES,
    STT_MODELS,
    SUBENTRY_TYPE_AI_TASK_DATA,
    SUBENTRY_TYPE_AI_TASK_EVALUATE,
    SUBENTRY_TYPE_AI_TASK_IMAGE,
    SUBENTRY_TYPE_CONVERSATION,
    SUBENTRY_TYPE_STT,
    SUBENTRY_TYPE_TTS,
    TTS_MODELS,
    get_recommended_model,
)
from .helpers import clean_auth_key

_SUPPORTS_EVALUATE = bool(
    getattr(ai_task.AITaskEntityFeature, "EVALUATE", 0)
) and hasattr(ai_task, "EvaluationTaskResult")


async def _async_validate_credentials(
    hass: HomeAssistant, user_input: Mapping[str, Any]
) -> str | None:
    """Validate Cloud.ru and/or Sber Studio keys before saving ConfigEntry."""
    cloud_key = clean_auth_key(str(user_input.get(CONF_CLOUD_RU_API_KEY, "")))
    sber_key = clean_auth_key(str(user_input.get(CONF_AUTH_KEY, "")))
    if not cloud_key and not sber_key:
        return "missing_credentials"

    verify_ssl = bool(user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL))
    scope = str(user_input.get(CONF_SCOPE, DEFAULT_SCOPE))

    if cloud_key:
        try:
            session = async_get_clientsession(hass)
            async with session.get(
                f"{CLOUD_RU_BASE_URL}/models",
                headers={
                    "Authorization": f"Bearer {cloud_key}",
                    "Accept": "application/json",
                },
                timeout=aiohttp.ClientTimeout(total=12),
            ) as resp:
                if resp.status in (401, 403):
                    return "invalid_auth"
        except (aiohttp.ClientError, asyncio.TimeoutError):
            if not sber_key:
                return "cannot_connect"

    if sber_key:
        try:
            session = async_get_clientsession(hass, verify_ssl=verify_ssl)
            async with session.post(
                OAUTH_URL,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                    "RqUID": str(uuid.uuid4()),
                    "Authorization": f"Basic {sber_key}",
                },
                data={"scope": scope},
                ssl=verify_ssl,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status in (400, 401, 403):
                    return "invalid_auth"
                if resp.status != 200:
                    return "cannot_connect"
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return "cannot_connect"

    return None


def _build_main_credentials_schema(
    cur: Mapping[str, Any], *, include_name: bool
) -> vol.Schema:
    """Build schema for user / reconfigure credential steps."""
    fields: dict[Any, Any] = {}
    if include_name:
        fields[vol.Required("name", default=DEFAULT_TITLE)] = TextSelector()

    fields.update(
        {
            vol.Optional(
                CONF_CLOUD_RU_API_KEY,
                default=cur.get(CONF_CLOUD_RU_API_KEY, ""),
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Optional(
                CONF_AUTH_KEY,
                default=cur.get(CONF_AUTH_KEY, ""),
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Optional(
                CONF_SCOPE,
                default=cur.get(CONF_SCOPE, DEFAULT_SCOPE),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[SelectOptionDict(label=s, value=s) for s in GIGACHAT_SCOPES],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_SPEECH_AUTH_KEY,
                default=cur.get(CONF_SPEECH_AUTH_KEY, ""),
            ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            vol.Optional(
                CONF_SPEECH_SCOPE,
                default=cur.get(CONF_SPEECH_SCOPE, DEFAULT_SPEECH_SCOPE),
            ): SelectSelector(
                SelectSelectorConfig(
                    options=[SelectOptionDict(label=s, value=s) for s in SALUTE_SPEECH_SCOPES],
                    mode=SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(
                CONF_VERIFY_SSL,
                default=cur.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
            ): BooleanSelector(),
        }
    )
    return vol.Schema(fields)


class GigaChatAIConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Sber GigaChat AI."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial setup step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            err = await _async_validate_credentials(self.hass, user_input)
            if err:
                errors["base"] = err
            else:
                cloud_key = clean_auth_key(str(user_input.get(CONF_CLOUD_RU_API_KEY, "")))
                sber_key = clean_auth_key(str(user_input.get(CONF_AUTH_KEY, "")))
                uid_seed = (cloud_key or sber_key)[:16]
                await self.async_set_unique_id(f"{DOMAIN}_{uid_seed}")
                self._abort_if_unique_id_configured()

                name = user_input.pop("name", DEFAULT_TITLE)
                has_cloud_ru = bool(cloud_key)
                has_sber_studio = bool(sber_key)

                default_conv = RECOMMENDED_CONVERSATION_OPTIONS.copy()
                default_task = RECOMMENDED_AI_TASK_OPTIONS.copy()
                default_eval = RECOMMENDED_EVALUATE_OPTIONS.copy()
                if not has_cloud_ru and has_sber_studio:
                    default_conv[CONF_CHAT_MODEL] = DEFAULT_SBER_STUDIO_CHAT_MODEL
                    default_task[CONF_CHAT_MODEL] = DEFAULT_SBER_STUDIO_CHAT_MODEL
                    default_eval[CONF_CHAT_MODEL] = DEFAULT_SBER_STUDIO_CHAT_MODEL

                subentries: list[dict[str, Any]] = [
                    {
                        "subentry_type": SUBENTRY_TYPE_CONVERSATION,
                        "data": default_conv,
                        "title": DEFAULT_CONVERSATION_NAME,
                        "unique_id": None,
                    },
                    {
                        "subentry_type": SUBENTRY_TYPE_AI_TASK_DATA,
                        "data": default_task,
                        "title": DEFAULT_AI_TASK_NAME,
                        "unique_id": None,
                    },
                    {
                        "subentry_type": SUBENTRY_TYPE_AI_TASK_IMAGE,
                        "data": RECOMMENDED_AI_TASK_IMAGE_OPTIONS.copy(),
                        "title": DEFAULT_AI_TASK_IMAGE_NAME,
                        "unique_id": None,
                    },
                ]
                if _SUPPORTS_EVALUATE:
                    subentries.append(
                        {
                            "subentry_type": SUBENTRY_TYPE_AI_TASK_EVALUATE,
                            "data": default_eval,
                            "title": DEFAULT_AI_TASK_EVALUATE_NAME,
                            "unique_id": None,
                        }
                    )
                if has_cloud_ru or str(user_input.get(CONF_SPEECH_AUTH_KEY, "")).strip():
                    subentries.extend(
                        [
                            {
                                "subentry_type": SUBENTRY_TYPE_TTS,
                                "data": RECOMMENDED_TTS_OPTIONS.copy(),
                                "title": DEFAULT_TTS_NAME,
                                "unique_id": None,
                            },
                            {
                                "subentry_type": SUBENTRY_TYPE_STT,
                                "data": RECOMMENDED_STT_OPTIONS.copy(),
                                "title": DEFAULT_STT_NAME,
                                "unique_id": None,
                            },
                        ]
                    )
                return self.async_create_entry(
                    title=name,
                    data=user_input,
                    subentries=subentries,
                )

        return self.async_show_form(
            step_id="user",
            errors=errors,
            data_schema=_build_main_credentials_schema(
                user_input or {}, include_name=True
            ),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow reconfiguring API keys on the main integration entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            err = await _async_validate_credentials(self.hass, user_input)
            if err:
                errors["base"] = err
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates=user_input,
                )

        return self.async_show_form(
            step_id="reconfigure",
            errors=errors,
            data_schema=_build_main_credentials_schema(
                user_input or entry.data, include_name=False
            ),
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle initiation of re-authentication."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm updated credentials during re-authentication."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            merged = {**entry.data, **user_input}
            err = await _async_validate_credentials(self.hass, merged)
            if err:
                errors["base"] = err
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates=merged,
                )

        cur = user_input or entry.data
        return self.async_show_form(
            step_id="reauth_confirm",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_CLOUD_RU_API_KEY,
                        default=cur.get(CONF_CLOUD_RU_API_KEY, ""),
                    ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                    vol.Optional(
                        CONF_AUTH_KEY,
                        default=cur.get(CONF_AUTH_KEY, ""),
                    ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                    vol.Optional(
                        CONF_SCOPE,
                        default=cur.get(CONF_SCOPE, DEFAULT_SCOPE),
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(label=s, value=s)
                                for s in GIGACHAT_SCOPES
                            ],
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                }
            ),
        )

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return subentries supported by this integration."""
        types: dict[str, type[ConfigSubentryFlow]] = {
            SUBENTRY_TYPE_CONVERSATION: GigaChatAISubentryFlowHandler,
            SUBENTRY_TYPE_STT: GigaChatAISubentryFlowHandler,
            SUBENTRY_TYPE_TTS: GigaChatAISubentryFlowHandler,
            SUBENTRY_TYPE_AI_TASK_DATA: GigaChatAISubentryFlowHandler,
            SUBENTRY_TYPE_AI_TASK_IMAGE: GigaChatAISubentryFlowHandler,
        }
        if _SUPPORTS_EVALUATE:
            types[SUBENTRY_TYPE_AI_TASK_EVALUATE] = GigaChatAISubentryFlowHandler
        return types


async def _async_fetch_cloud_ru_models(
    hass: HomeAssistant, api_key: str
) -> list[dict[str, Any]]:
    """Fetch live model list from Cloud.ru GET /v1/models."""
    headers: dict[str, str] = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        session = async_get_clientsession(hass)
        async with session.get(
            f"{CLOUD_RU_BASE_URL}/models",
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=5),
        ) as resp:
            if resp.status == 200:
                payload = await resp.json()
                data = payload.get("data")
                if isinstance(data, list):
                    return [m for m in data if isinstance(m, dict) and m.get("id")]
    except Exception:  # noqa: BLE001
        pass
    return []


class GigaChatAISubentryFlowHandler(ConfigSubentryFlow):
    """Flow for managing Sber GigaChat AI subentries."""

    last_rendered_recommended: bool = True
    _cloud_ru_live_models: list[dict[str, Any]] | None = None

    @property
    def _is_new(self) -> bool:
        """Return if this is a new subentry."""
        return self.source == "user"

    def _default_options_for_type(self) -> dict[str, Any]:
        """Return default subentry options for the current subentry type."""
        if self._subentry_type == SUBENTRY_TYPE_TTS:
            return RECOMMENDED_TTS_OPTIONS.copy()
        if self._subentry_type == SUBENTRY_TYPE_STT:
            return RECOMMENDED_STT_OPTIONS.copy()
        if self._subentry_type == SUBENTRY_TYPE_AI_TASK_DATA:
            return RECOMMENDED_AI_TASK_OPTIONS.copy()
        if self._subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE:
            return RECOMMENDED_AI_TASK_IMAGE_OPTIONS.copy()
        if self._subentry_type == SUBENTRY_TYPE_AI_TASK_EVALUATE:
            return RECOMMENDED_EVALUATE_OPTIONS.copy()
        return RECOMMENDED_CONVERSATION_OPTIONS.copy()

    async def async_step_set_options(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Set subentry options."""
        if self._get_entry().state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")

        entry_data = self._get_entry().data
        cloud_key = str(entry_data.get(CONF_CLOUD_RU_API_KEY, "")).strip()
        if cloud_key and self._cloud_ru_live_models is None:
            self._cloud_ru_live_models = await _async_fetch_cloud_ru_models(
                self.hass, cloud_key
            )

        errors: dict[str, str] = {}
        if user_input is None:
            if self._is_new:
                options = self._default_options_for_type()
            else:
                options = dict(self._get_reconfigure_subentry().data)
            self.last_rendered_recommended = bool(
                options.get(CONF_RECOMMENDED, True)
            )
        else:
            if (
                CONF_RECOMMENDED in user_input
                and self.last_rendered_recommended
                and not bool(user_input[CONF_RECOMMENDED])
            ):
                self.last_rendered_recommended = False
                base_opts = (
                    {}
                    if self._is_new
                    else dict(self._get_reconfigure_subentry().data)
                )
                options = {**base_opts, **user_input}
                if (
                    self._subentry_type == SUBENTRY_TYPE_CONVERSATION
                    and CONF_LLM_HASS_API not in user_input
                ):
                    options[CONF_LLM_HASS_API] = []
                options[CONF_CHAT_MODEL] = get_recommended_model(
                    entry_data, self._subentry_type
                )
                schema = _gigachat_config_option_schema(
                    self.hass,
                    self._is_new,
                    self._subentry_type,
                    options,
                    entry_data,
                    self._cloud_ru_live_models,
                )
                return self.async_show_form(
                    step_id="set_options",
                    data_schema=vol.Schema(schema),
                )

            if self._subentry_type == SUBENTRY_TYPE_CONVERSATION:
                user_input[CONF_LLM_HASS_API] = list(
                    user_input.get(CONF_LLM_HASS_API) or []
                )
            elif user_input.get(CONF_LLM_HASS_API) is None:
                user_input.pop(CONF_LLM_HASS_API, None)

            if user_input.get(CONF_RECOMMENDED):
                rec_model = get_recommended_model(
                    entry_data, self._subentry_type
                )
                if self._subentry_type in (
                    SUBENTRY_TYPE_CONVERSATION,
                    SUBENTRY_TYPE_AI_TASK_DATA,
                ):
                    user_input[CONF_CHAT_MODEL] = rec_model
                    user_input[CONF_TEMPERATURE] = RECOMMENDED_TEMPERATURE
                    user_input[CONF_MAX_TOKENS] = RECOMMENDED_MAX_TOKENS
                elif self._subentry_type == SUBENTRY_TYPE_AI_TASK_EVALUATE:
                    user_input[CONF_CHAT_MODEL] = rec_model
                    user_input[CONF_TEMPERATURE] = RECOMMENDED_EVALUATE_TEMPERATURE
                    user_input[CONF_MAX_TOKENS] = RECOMMENDED_EVALUATE_MAX_TOKENS
                elif self._subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE:
                    user_input[CONF_IMAGE_MODEL] = rec_model

            if self._is_new:
                return self.async_create_entry(
                    title=user_input.pop(CONF_NAME),
                    data=user_input,
                )

            entry = self._get_entry()
            return self.async_update_reload_and_abort(
                entry,
                self._get_reconfigure_subentry(),
                data=user_input,
            )

        schema = _gigachat_config_option_schema(
            self.hass,
            self._is_new,
            self._subentry_type,
            options,
            entry_data,
            self._cloud_ru_live_models,
        )
        return self.async_show_form(
            step_id="set_options",
            errors=errors,
            data_schema=vol.Schema(schema),
        )

    async_step_reconfigure = async_step_set_options
    async_step_user = async_step_set_options


def _gigachat_config_option_schema(
    hass: HomeAssistant,
    is_new: bool,
    subentry_type: str,
    options: Mapping[str, Any],
    entry_data: Mapping[str, Any] | None = None,
    cloud_ru_live_models: list[dict[str, Any]] | None = None,
) -> dict[Any, Any]:
    """Return a schema for Sber GigaChat AI subentry options filtered by active API keys."""
    edata = entry_data or {}
    has_cloud_ru = bool(str(edata.get(CONF_CLOUD_RU_API_KEY, "")).strip())
    has_sber_studio = bool(str(edata.get(CONF_AUTH_KEY, "")).strip())
    has_speech_key = bool(str(edata.get(CONF_SPEECH_AUTH_KEY, "")).strip())

    if is_new:
        default_names = {
            SUBENTRY_TYPE_TTS: DEFAULT_TTS_NAME,
            SUBENTRY_TYPE_STT: DEFAULT_STT_NAME,
            SUBENTRY_TYPE_AI_TASK_DATA: DEFAULT_AI_TASK_NAME,
            SUBENTRY_TYPE_AI_TASK_IMAGE: DEFAULT_AI_TASK_IMAGE_NAME,
            SUBENTRY_TYPE_AI_TASK_EVALUATE: DEFAULT_AI_TASK_EVALUATE_NAME,
        }
        default_name = default_names.get(subentry_type, DEFAULT_CONVERSATION_NAME)
        schema: dict[Any, Any] = {
            vol.Required(CONF_NAME, default=default_name): str,
        }
    else:
        schema = {}

    live_cloud_ids: set[str] = set()
    dynamic_labels: dict[str, str] = dict(CHAT_MODEL_LABELS)
    if cloud_ru_live_models:
        for m_obj in cloud_ru_live_models:
            mid = str(m_obj.get("id") or "")
            meta = m_obj.get("metadata") or {}
            if not mid or meta.get("provider") != "cloud.ru":
                continue
            live_cloud_ids.add(mid)
            if mid not in dynamic_labels and meta.get("type") in (
                "llm",
                "image+text-to-text",
            ):
                title = meta.get("name") or mid
                dynamic_labels[mid] = f"{title} [Cloud.ru]"

    available_chat_models = [
        m
        for m in CHAT_MODELS
        if (
            "/" in m
            and has_cloud_ru
            and (not live_cloud_ids or m in live_cloud_ids)
        )
        or ("/" not in m and has_sber_studio)
        or (not has_cloud_ru and not has_sber_studio)
    ]
    if has_cloud_ru and cloud_ru_live_models:
        for m_obj in cloud_ru_live_models:
            mid = str(m_obj.get("id") or "")
            meta = m_obj.get("metadata") or {}
            if (
                mid
                and meta.get("provider") == "cloud.ru"
                and meta.get("type") in ("llm", "image+text-to-text")
                and mid not in available_chat_models
            ):
                available_chat_models.append(mid)

    chat_model_choices = [
        SelectOptionDict(label=dynamic_labels.get(m, m), value=m)
        for m in available_chat_models
    ]
    image_model_choices = [
        SelectOptionDict(label=IMAGE_MODEL_LABELS.get(m, m), value=m)
        for m in IMAGE_MODELS
    ]

    if subentry_type == SUBENTRY_TYPE_CONVERSATION:
        hass_apis = [
            SelectOptionDict(label=api.name, value=api.id)
            for api in llm.async_get_apis(hass)
        ]
        suggested_apis = options.get(CONF_LLM_HASS_API)
        if isinstance(suggested_apis, str):
            suggested_apis = [suggested_apis] if suggested_apis != "none" else []
        elif not isinstance(suggested_apis, list):
            suggested_apis = []
        known_apis = {api.id for api in llm.async_get_apis(hass)}
        suggested_apis = [a for a in suggested_apis if a in known_apis]

        schema.update(
            {
                vol.Optional(
                    CONF_PROMPT,
                    description={
                        "suggested_value": options.get(CONF_PROMPT, DEFAULT_PROMPT)
                    },
                    default=options.get(CONF_PROMPT, DEFAULT_PROMPT),
                ): TemplateSelector(),
                vol.Optional(
                    CONF_LLM_HASS_API,
                    description={"suggested_value": suggested_apis},
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=hass_apis,
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                vol.Optional(
                    CONF_RECOMMENDED,
                    default=options.get(CONF_RECOMMENDED, True),
                ): BooleanSelector(),
                vol.Optional(
                    CONF_AUTO_FALLBACK,
                    default=options.get(CONF_AUTO_FALLBACK, False),
                ): BooleanSelector(),
            }
        )
        if not options.get(CONF_RECOMMENDED, True):
            schema.update(
                {
                    vol.Optional(
                        CONF_CHAT_MODEL,
                        default=options.get(CONF_CHAT_MODEL, DEFAULT_CHAT_MODEL),
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=chat_model_choices,
                            mode=SelectSelectorMode.DROPDOWN,
                            custom_value=True,
                        )
                    ),
                    vol.Optional(
                        CONF_TEMPERATURE,
                        default=options.get(
                            CONF_TEMPERATURE, RECOMMENDED_TEMPERATURE
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0.0, max=2.0, step=0.05, mode=NumberSelectorMode.SLIDER
                        )
                    ),
                    vol.Optional(
                        CONF_MAX_TOKENS,
                        default=options.get(CONF_MAX_TOKENS, RECOMMENDED_MAX_TOKENS),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=100, max=8000, step=100, mode=NumberSelectorMode.BOX
                        )
                    ),
                }
            )

    elif subentry_type == SUBENTRY_TYPE_STT:
        available_stt_models = [
            m
            for m in STT_MODELS
            if ("/" in m and has_cloud_ru)
            or (m == "GigaChat-Audio" and has_sber_studio)
            or (m in ("general", "callcenter") and has_speech_key)
        ]
        if not available_stt_models:
            available_stt_models = list(STT_MODELS)
        stt_model_choices = [
            SelectOptionDict(label=m, value=m) for m in available_stt_models
        ]
        stt_lang_choices = [
            SelectOptionDict(label=lang, value=lang) for lang in STT_LANGUAGES
        ]
        default_stt = options.get(CONF_STT_MODEL, available_stt_models[0])
        if default_stt not in available_stt_models:
            default_stt = available_stt_models[0]
        schema.update(
            {
                vol.Optional(
                    CONF_STT_MODEL,
                    default=default_stt,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=stt_model_choices,
                        mode=SelectSelectorMode.DROPDOWN,
                        custom_value=True,
                    )
                ),
                vol.Optional(
                    CONF_STT_LANGUAGE,
                    default=options.get(CONF_STT_LANGUAGE, DEFAULT_STT_LANGUAGE),
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=stt_lang_choices,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )

    elif subentry_type == SUBENTRY_TYPE_TTS:
        available_tts_models: list[str] = []
        if has_cloud_ru:
            available_tts_models.append("GigaChat/SaluteSpeech")
        if has_speech_key:
            available_tts_models.append("SaluteSpeech")
        if not available_tts_models:
            available_tts_models = list(TTS_MODELS)

        default_tts = options.get(CONF_TTS_MODEL, available_tts_models[0])
        if default_tts not in available_tts_models:
            default_tts = available_tts_models[0]
        tts_labels = {
            "GigaChat/SaluteSpeech": "GigaChat/SaluteSpeech [Cloud.ru, 24 kHz]",
            "SaluteSpeech": "SaluteSpeech Classic [Sber Studio]",
        }
        schema.update(
            {
                vol.Optional(
                    CONF_TTS_MODEL,
                    default=default_tts,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(label=tts_labels.get(m, m), value=m)
                            for m in available_tts_models
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )

    elif subentry_type == SUBENTRY_TYPE_AI_TASK_DATA:
        schema.update(
            {
                vol.Optional(
                    CONF_RECOMMENDED,
                    default=options.get(CONF_RECOMMENDED, True),
                ): BooleanSelector(),
                vol.Optional(
                    CONF_AUTO_FALLBACK,
                    default=options.get(CONF_AUTO_FALLBACK, False),
                ): BooleanSelector(),
            }
        )
        if not options.get(CONF_RECOMMENDED, True):
            schema.update(
                {
                    vol.Optional(
                        CONF_CHAT_MODEL,
                        default=options.get(CONF_CHAT_MODEL, DEFAULT_CHAT_MODEL),
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=chat_model_choices,
                            mode=SelectSelectorMode.DROPDOWN,
                            custom_value=True,
                        )
                    ),
                    vol.Optional(
                        CONF_TEMPERATURE,
                        default=options.get(
                            CONF_TEMPERATURE, RECOMMENDED_TEMPERATURE
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0.0, max=2.0, step=0.05, mode=NumberSelectorMode.SLIDER
                        )
                    ),
                    vol.Optional(
                        CONF_MAX_TOKENS,
                        default=options.get(CONF_MAX_TOKENS, RECOMMENDED_MAX_TOKENS),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=100, max=8000, step=100, mode=NumberSelectorMode.BOX
                        )
                    ),
                }
            )

    elif subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE:
        schema.update(
            {
                vol.Optional(
                    CONF_RECOMMENDED,
                    default=options.get(CONF_RECOMMENDED, True),
                ): BooleanSelector(),
                vol.Optional(
                    CONF_AUTO_FALLBACK,
                    default=options.get(CONF_AUTO_FALLBACK, False),
                ): BooleanSelector(),
            }
        )
        if not options.get(CONF_RECOMMENDED, True):
            schema.update(
                {
                    vol.Optional(
                        CONF_IMAGE_MODEL,
                        default=options.get(CONF_IMAGE_MODEL, DEFAULT_IMAGE_MODEL),
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=image_model_choices,
                            mode=SelectSelectorMode.DROPDOWN,
                            custom_value=True,
                        )
                    ),
                }
            )

    elif subentry_type == SUBENTRY_TYPE_AI_TASK_EVALUATE:
        schema.update(
            {
                vol.Optional(
                    CONF_RECOMMENDED,
                    default=options.get(CONF_RECOMMENDED, True),
                ): BooleanSelector(),
                vol.Optional(
                    CONF_AUTO_FALLBACK,
                    default=options.get(CONF_AUTO_FALLBACK, False),
                ): BooleanSelector(),
            }
        )
        if not options.get(CONF_RECOMMENDED, True):
            schema.update(
                {
                    vol.Optional(
                        CONF_CHAT_MODEL,
                        default=options.get(CONF_CHAT_MODEL, DEFAULT_CHAT_MODEL),
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=chat_model_choices,
                            mode=SelectSelectorMode.DROPDOWN,
                            custom_value=True,
                        )
                    ),
                    vol.Optional(
                        CONF_TEMPERATURE,
                        default=options.get(
                            CONF_TEMPERATURE, RECOMMENDED_EVALUATE_TEMPERATURE
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0.0, max=2.0, step=0.05, mode=NumberSelectorMode.SLIDER
                        )
                    ),
                    vol.Optional(
                        CONF_MAX_TOKENS,
                        default=options.get(
                            CONF_MAX_TOKENS, RECOMMENDED_EVALUATE_MAX_TOKENS
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=200, max=8000, step=100, mode=NumberSelectorMode.BOX
                        )
                    ),
                }
            )

    return schema







