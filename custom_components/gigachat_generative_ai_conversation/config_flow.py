"""Config flow for Sber GigaChat AI integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any, override
import uuid

import aiohttp
import voluptuous as vol

try:
    import probatio
    from homeassistant import data_entry_flow as _data_entry_flow

    _HAS_FIELD_VISIBILITY = hasattr(_data_entry_flow, "Optional")
except ImportError:
    probatio = None  # type: ignore[assignment]
    _data_entry_flow = None  # type: ignore[assignment]
    _HAS_FIELD_VISIBILITY = False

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
    CLOUD_RU_VALIDATION_MODEL,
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
    CONF_VERIFY_SSL,
    DEFAULT_AI_TASK_EVALUATE_NAME,
    DEFAULT_AI_TASK_IMAGE_NAME,
    DEFAULT_AI_TASK_NAME,
    DEFAULT_CONVERSATION_NAME,
    DEFAULT_IMAGE_MODEL,
    DEFAULT_PROMPT,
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
    LEGACY_STT_LANGUAGE_MAP,
    NON_TOOL_CLOUD_MODELS,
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
from .helpers import (
    classify_model_provider,
    clean_auth_key,
    is_sber_studio_base64_key,
)

_LOGGER = logging.getLogger(__name__)

_SUPPORTS_EVALUATE = bool(
    getattr(ai_task.AITaskEntityFeature, "EVALUATE", 0)
) and hasattr(ai_task, "EvaluationTaskResult")

_NOT_RECOMMENDED_CONDITION: dict[str, Any] = {
    "field": CONF_RECOMMENDED,
    "value": False,
}


def _schema_req(key: str, *, default: Any = vol.UNDEFINED) -> Any:
    """Build a Required marker compatible with probatio (HA 2026.11+) or voluptuous."""
    if _HAS_FIELD_VISIBILITY and probatio is not None:
        if default is vol.UNDEFINED:
            return probatio.Required(key)
        return probatio.Required(key, default=default)
    if default is vol.UNDEFINED:
        return vol.Required(key)
    return vol.Required(key, default=default)


def _schema_opt(
    key: str,
    *,
    default: Any = vol.UNDEFINED,
    description: dict[str, Any] | None = None,
    visible_when_not_recommended: bool = False,
) -> Any:
    """Build an Optional marker with client-side visibility on HA 2026.11+."""
    kwargs: dict[str, Any] = {}
    if default is not vol.UNDEFINED:
        kwargs["default"] = default
    if description is not None:
        kwargs["description"] = description
    if _HAS_FIELD_VISIBILITY and _data_entry_flow is not None:
        if visible_when_not_recommended:
            kwargs["visible"] = dict(_NOT_RECOMMENDED_CONDITION)
        return _data_entry_flow.Optional(key, **kwargs)
    return vol.Optional(key, **kwargs)


def _wrap_subentry_schema(schema: dict[Any, Any]) -> Any:
    """Wrap subentry schema in probatio.Schema (HA 2026.11+) or vol.Schema."""
    if _HAS_FIELD_VISIBILITY and probatio is not None:
        return probatio.Schema(schema)
    return vol.Schema(schema)


def _validate_selected_chat_model(
    subentry_type: str,
    user_input: Mapping[str, Any],
    entry_data: Mapping[str, Any],
) -> str | None:
    """Validate manually selected/typed chat_model against format and active keys."""
    if bool(user_input.get(CONF_RECOMMENDED, False)):
        return None
    if subentry_type not in (
        SUBENTRY_TYPE_CONVERSATION,
        SUBENTRY_TYPE_AI_TASK_DATA,
        SUBENTRY_TYPE_AI_TASK_EVALUATE,
    ):
        return None
    chat_model = str(user_input.get(CONF_CHAT_MODEL) or "").strip()
    kind = classify_model_provider(chat_model)
    if kind == "invalid":
        return "invalid_cloud_ru_model"
    has_cloud_ru = bool(str(entry_data.get(CONF_CLOUD_RU_API_KEY, "")).strip())
    has_sber_studio = bool(str(entry_data.get(CONF_AUTH_KEY, "")).strip())
    if kind == "cloud_ru" and not has_cloud_ru:
        return "missing_provider_key"
    if kind == "sber_studio" and not has_sber_studio:
        return "missing_provider_key"
    return None


async def _async_validate_credentials(
    hass: HomeAssistant, user_input: Mapping[str, Any]
) -> str | None:
    """Validate Cloud.ru, Sber Studio, and optional SaluteSpeech keys before saving."""
    cloud_key = clean_auth_key(str(user_input.get(CONF_CLOUD_RU_API_KEY, "")))
    sber_key = clean_auth_key(str(user_input.get(CONF_AUTH_KEY, "")))
    speech_key = clean_auth_key(str(user_input.get(CONF_SPEECH_AUTH_KEY, "")))
    if not cloud_key and not sber_key:
        return "missing_credentials"

    verify_ssl = bool(user_input.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL))
    scope = str(user_input.get(CONF_SCOPE, DEFAULT_SCOPE))
    speech_scope = str(user_input.get(CONF_SPEECH_SCOPE, DEFAULT_SPEECH_SCOPE))

    if cloud_key:
        try:
            session = async_get_clientsession(hass)
            async with session.post(
                f"{CLOUD_RU_BASE_URL}/chat/completions",
                headers={
                    "Authorization": f"Bearer {cloud_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                json={
                    "model": CLOUD_RU_VALIDATION_MODEL,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                    "stream": False,
                },
                timeout=aiohttp.ClientTimeout(total=12),
            ) as resp:
                if resp.status in (401, 403):
                    return "invalid_auth"
                if resp.status == 402:
                    _LOGGER.warning(
                        "Cloud.ru API key validated, but monetary balance is 0 RUB (HTTP 402)"
                    )
                elif resp.status >= 500 and not sber_key:
                    return "cannot_connect"
        except (aiohttp.ClientError, TimeoutError):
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
        except (aiohttp.ClientError, TimeoutError):
            return "cannot_connect"

    if speech_key:
        if not is_sber_studio_base64_key(speech_key):
            return "invalid_auth"
        try:
            session = async_get_clientsession(hass, verify_ssl=verify_ssl)
            async with session.post(
                OAUTH_URL,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                    "RqUID": str(uuid.uuid4()),
                    "Authorization": f"Basic {speech_key}",
                },
                data={"scope": speech_scope},
                ssl=verify_ssl,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status in (400, 401, 403):
                    return "invalid_auth"
                if resp.status != 200:
                    return "cannot_connect"
        except (aiohttp.ClientError, TimeoutError):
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
                default=bool(cur.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL)),
            ): bool,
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

                default_conv = RECOMMENDED_CONVERSATION_OPTIONS.copy()
                default_task = RECOMMENDED_AI_TASK_OPTIONS.copy()
                default_eval = RECOMMENDED_EVALUATE_OPTIONS.copy()
                default_conv[CONF_CHAT_MODEL] = get_recommended_model(
                    user_input, SUBENTRY_TYPE_CONVERSATION
                )
                default_task[CONF_CHAT_MODEL] = get_recommended_model(
                    user_input, SUBENTRY_TYPE_AI_TASK_DATA
                )
                default_eval[CONF_CHAT_MODEL] = get_recommended_model(
                    user_input, SUBENTRY_TYPE_AI_TASK_EVALUATE
                )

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
        entry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")

        entry_data = entry.data
        cloud_key = str(entry_data.get(CONF_CLOUD_RU_API_KEY, "")).strip()
        if cloud_key and self._cloud_ru_live_models is None:
            self._cloud_ru_live_models = await _async_fetch_cloud_ru_models(
                self.hass, cloud_key
            )
            rt = getattr(entry, "runtime_data", None)
            if (
                rt is not None
                and hasattr(rt, "cloud_ru_pricing")
                and self._cloud_ru_live_models
            ):
                for m_obj in self._cloud_ru_live_models:
                    mid = str(m_obj.get("id") or "")
                    meta = m_obj.get("metadata") or {}
                    in_c = meta.get("prompt_tokens_cost")
                    out_c = meta.get("generated_tokens_cost")
                    if mid and (in_c is not None or out_c is not None):
                        try:
                            rt.cloud_ru_pricing[mid] = (
                                float(in_c or 0.0),
                                float(out_c or 0.0),
                            )
                        except (TypeError, ValueError):
                            pass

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
                not _HAS_FIELD_VISIBILITY
                and CONF_RECOMMENDED in user_input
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
                    data_schema=_wrap_subentry_schema(schema),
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
            else:
                if CONF_CHAT_MODEL in user_input:
                    user_input[CONF_CHAT_MODEL] = str(
                        user_input[CONF_CHAT_MODEL] or ""
                    ).strip()
                model_err = _validate_selected_chat_model(
                    self._subentry_type, user_input, entry_data
                )
                if model_err is not None:
                    errors[CONF_CHAT_MODEL] = model_err
                    base_opts = (
                        {}
                        if self._is_new
                        else dict(self._get_reconfigure_subentry().data)
                    )
                    options = {**base_opts, **user_input}

            if not errors:
                if self._is_new:
                    return self.async_create_entry(
                        title=user_input.pop(CONF_NAME),
                        data=user_input,
                    )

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
            data_schema=_wrap_subentry_schema(schema),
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
            _schema_req(CONF_NAME, default=default_name): str,
        }
    else:
        schema = {}

    require_tools = subentry_type == SUBENTRY_TYPE_CONVERSATION
    live_cloud_ids: set[str] = set()
    tool_capable_live_ids: set[str] = set()
    dynamic_labels: dict[str, str] = dict(CHAT_MODEL_LABELS)
    if cloud_ru_live_models:
        for m_obj in cloud_ru_live_models:
            mid = str(m_obj.get("id") or "")
            meta = m_obj.get("metadata") or {}
            provider = str(meta.get("provider") or "")
            m_type = str(meta.get("type") or "")
            if (
                not mid
                or provider not in ("cloud.ru", "external")
                or m_type not in ("llm", "image+text-to-text")
            ):
                continue
            live_cloud_ids.add(mid)
            if bool(m_obj.get("function_calling")):
                tool_capable_live_ids.add(mid)
            if mid not in dynamic_labels:
                title = meta.get("name") or mid
                tag = "Cloud.ru" if provider == "cloud.ru" else "Cloud.ru External"
                dynamic_labels[mid] = f"{title} [{tag}]"

    available_chat_models: list[str] = []
    for m in CHAT_MODELS:
        is_cloud_model = "/" in m or m == "auto"
        if is_cloud_model:
            if not has_cloud_ru and (has_cloud_ru or has_sber_studio):
                continue
            if live_cloud_ids and m not in live_cloud_ids:
                continue
            if require_tools and (
                m in NON_TOOL_CLOUD_MODELS
                or (live_cloud_ids and m not in tool_capable_live_ids)
            ):
                continue
            available_chat_models.append(m)
        elif has_sber_studio or (not has_cloud_ru and not has_sber_studio):
            available_chat_models.append(m)

    if has_cloud_ru and cloud_ru_live_models:
        for target_provider in ("cloud.ru", "external"):
            for m_obj in cloud_ru_live_models:
                mid = str(m_obj.get("id") or "")
                meta = m_obj.get("metadata") or {}
                if (
                    mid
                    and meta.get("provider") == target_provider
                    and meta.get("type") in ("llm", "image+text-to-text")
                    and (not require_tools or bool(m_obj.get("function_calling")))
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

    is_recommended = bool(options.get(CONF_RECOMMENDED, True))
    show_model_fields = _HAS_FIELD_VISIBILITY or not is_recommended
    rec_model = get_recommended_model(edata, subentry_type)
    selected_chat_model = (
        rec_model
        if is_recommended
        else str(options.get(CONF_CHAT_MODEL) or rec_model)
    )
    selected_image_model = (
        DEFAULT_IMAGE_MODEL
        if is_recommended
        else str(options.get(CONF_IMAGE_MODEL) or DEFAULT_IMAGE_MODEL)
    )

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
                _schema_opt(
                    CONF_PROMPT,
                    description={
                        "suggested_value": options.get(CONF_PROMPT, DEFAULT_PROMPT)
                    },
                    default=options.get(CONF_PROMPT, DEFAULT_PROMPT),
                ): TemplateSelector(),
                _schema_opt(
                    CONF_LLM_HASS_API,
                    description={"suggested_value": suggested_apis},
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=hass_apis,
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                    )
                ),
                _schema_opt(
                    CONF_RECOMMENDED,
                    default=is_recommended,
                ): bool,
            }
        )
        if show_model_fields:
            schema.update(
                {
                    _schema_opt(
                        CONF_CHAT_MODEL,
                        description={"suggested_value": selected_chat_model},
                        default=rec_model,
                        visible_when_not_recommended=True,
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=chat_model_choices,
                            mode=SelectSelectorMode.DROPDOWN,
                            custom_value=True,
                        )
                    ),
                    _schema_opt(
                        CONF_TEMPERATURE,
                        description={
                            "suggested_value": options.get(
                                CONF_TEMPERATURE, RECOMMENDED_TEMPERATURE
                            )
                        },
                        default=RECOMMENDED_TEMPERATURE,
                        visible_when_not_recommended=True,
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0.0, max=2.0, step=0.05, mode=NumberSelectorMode.SLIDER
                        )
                    ),
                    _schema_opt(
                        CONF_MAX_TOKENS,
                        description={
                            "suggested_value": options.get(
                                CONF_MAX_TOKENS, RECOMMENDED_MAX_TOKENS
                            )
                        },
                        default=RECOMMENDED_MAX_TOKENS,
                        visible_when_not_recommended=True,
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=100, max=8000, step=100, mode=NumberSelectorMode.BOX
                        )
                    ),
                }
            )
        schema[
            _schema_opt(
                CONF_AUTO_FALLBACK,
                default=bool(options.get(CONF_AUTO_FALLBACK, False)),
            )
        ] = bool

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
        raw_stt_lang = str(options.get(CONF_STT_LANGUAGE, DEFAULT_STT_LANGUAGE))
        default_stt_lang = LEGACY_STT_LANGUAGE_MAP.get(raw_stt_lang, raw_stt_lang)
        if default_stt_lang not in STT_LANGUAGES:
            default_stt_lang = DEFAULT_STT_LANGUAGE
        schema.update(
            {
                _schema_opt(
                    CONF_STT_MODEL,
                    default=default_stt,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=stt_model_choices,
                        mode=SelectSelectorMode.DROPDOWN,
                        custom_value=True,
                    )
                ),
                _schema_opt(
                    CONF_STT_LANGUAGE,
                    default=default_stt_lang,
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
                _schema_opt(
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
        schema[
            _schema_opt(
                CONF_RECOMMENDED,
                default=is_recommended,
            )
        ] = bool
        if show_model_fields:
            schema.update(
                {
                    _schema_opt(
                        CONF_CHAT_MODEL,
                        description={"suggested_value": selected_chat_model},
                        default=rec_model,
                        visible_when_not_recommended=True,
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=chat_model_choices,
                            mode=SelectSelectorMode.DROPDOWN,
                            custom_value=True,
                        )
                    ),
                    _schema_opt(
                        CONF_TEMPERATURE,
                        description={
                            "suggested_value": options.get(
                                CONF_TEMPERATURE, RECOMMENDED_TEMPERATURE
                            )
                        },
                        default=RECOMMENDED_TEMPERATURE,
                        visible_when_not_recommended=True,
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0.0, max=2.0, step=0.05, mode=NumberSelectorMode.SLIDER
                        )
                    ),
                    _schema_opt(
                        CONF_MAX_TOKENS,
                        description={
                            "suggested_value": options.get(
                                CONF_MAX_TOKENS, RECOMMENDED_MAX_TOKENS
                            )
                        },
                        default=RECOMMENDED_MAX_TOKENS,
                        visible_when_not_recommended=True,
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=100, max=8000, step=100, mode=NumberSelectorMode.BOX
                        )
                    ),
                }
            )
        schema[
            _schema_opt(
                CONF_AUTO_FALLBACK,
                default=bool(options.get(CONF_AUTO_FALLBACK, False)),
            )
        ] = bool

    elif subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE:
        schema[
            _schema_opt(
                CONF_RECOMMENDED,
                default=is_recommended,
            )
        ] = bool
        if show_model_fields:
            schema.update(
                {
                    _schema_opt(
                        CONF_IMAGE_MODEL,
                        description={"suggested_value": selected_image_model},
                        default=DEFAULT_IMAGE_MODEL,
                        visible_when_not_recommended=True,
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=image_model_choices,
                            mode=SelectSelectorMode.DROPDOWN,
                            custom_value=True,
                        )
                    ),
                }
            )
        schema[
            _schema_opt(
                CONF_AUTO_FALLBACK,
                default=bool(options.get(CONF_AUTO_FALLBACK, False)),
            )
        ] = bool

    elif subentry_type == SUBENTRY_TYPE_AI_TASK_EVALUATE:
        schema[
            _schema_opt(
                CONF_RECOMMENDED,
                default=is_recommended,
            )
        ] = bool
        if show_model_fields:
            schema.update(
                {
                    _schema_opt(
                        CONF_CHAT_MODEL,
                        description={"suggested_value": selected_chat_model},
                        default=rec_model,
                        visible_when_not_recommended=True,
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=chat_model_choices,
                            mode=SelectSelectorMode.DROPDOWN,
                            custom_value=True,
                        )
                    ),
                    _schema_opt(
                        CONF_TEMPERATURE,
                        description={
                            "suggested_value": options.get(
                                CONF_TEMPERATURE, RECOMMENDED_EVALUATE_TEMPERATURE
                            )
                        },
                        default=RECOMMENDED_EVALUATE_TEMPERATURE,
                        visible_when_not_recommended=True,
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=0.0, max=2.0, step=0.05, mode=NumberSelectorMode.SLIDER
                        )
                    ),
                    _schema_opt(
                        CONF_MAX_TOKENS,
                        description={
                            "suggested_value": options.get(
                                CONF_MAX_TOKENS, RECOMMENDED_EVALUATE_MAX_TOKENS
                            )
                        },
                        default=RECOMMENDED_EVALUATE_MAX_TOKENS,
                        visible_when_not_recommended=True,
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=200, max=8000, step=100, mode=NumberSelectorMode.BOX
                        )
                    ),
                }
            )
        schema[
            _schema_opt(
                CONF_AUTO_FALLBACK,
                default=bool(options.get(CONF_AUTO_FALLBACK, False)),
            )
        ] = bool

    return schema







