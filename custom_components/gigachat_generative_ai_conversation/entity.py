"""Base entity for the Sber GigaChat AI integration."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Collection, Mapping
import hashlib
import logging
import time
from typing import Any
import uuid

import aiohttp

from homeassistant.components import conversation
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, llm
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.json import json_dumps
from homeassistant.util.json import json_loads

from .const import (
    CLOUD_RU_BASE_URL,
    CLOUD_RU_EXHAUSTED_TTL_SECONDS,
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
    CONF_STT_MODEL,
    CONF_TEMPERATURE,
    CONF_TTS_MODEL,
    CONF_TTS_VOICE,
    CONF_VERIFY_SSL,
    DEFAULT_CHAT_MODEL,
    DEFAULT_CLOUD_RU_CHAT_MODEL,
    DEFAULT_SBER_STUDIO_CHAT_MODEL,
    DEFAULT_SCOPE,
    DEFAULT_SPEECH_SCOPE,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    GIGACHAT_BASE_URL,
    GIGACHAT_LEGACY_BASE_URL,
    GIGACHAT_USER_AGENT,
    OAUTH_URL,
    RECOMMENDED_MAX_TOKENS,
    RECOMMENDED_TEMPERATURE,
    SBER_TRANSIENT_HTTP_STATUSES,
    SUBENTRY_TYPE_AI_TASK_DATA,
    SUBENTRY_TYPE_AI_TASK_EVALUATE,
    SUBENTRY_TYPE_AI_TASK_IMAGE,
    SUBENTRY_TYPE_CONVERSATION,
    get_recommended_model,
)
from .helpers import (
    build_smart_home_system_addon,
    build_tool_name_maps,
    classify_model_provider,
    clean_auth_key,
    estimate_gigachat_cost_rub,
    format_structured_output_instruction,
    is_sber_studio_base64_key,
    normalize_gigachat_json_schema,
    resolve_declared_tool_name,
    resolve_tool_name_to_ha,
    resolve_tool_name_to_wire,
    schema_to_openapi,
)

_LOGGER = logging.getLogger(__name__)
MAX_TOOL_ITERATIONS = 10

_LEGACY_MODEL_MAP: dict[str, str] = {
    "GigaChat-Pro": "GigaChat-2-Pro",
    "GigaChat-Max": "GigaChat-2-Max",
    "GigaChat/GigaChat-2-Max": "GigaChat/GigaChat-3-Pro",
    "ai-sage/GigaChat3.5-432B-A28B-Reasoning": "ai-sage/GigaChat3.5-432B-A28B",
    "deepseek-ai/DeepSeek-V4-Pro": "deepseek-ai/DeepSeek-V4.1-Flash-Latest",
}

_SMART_HOME_ADDON_HEADER = "\n\nПРАВИЛА УПРАВЛЕНИЯ УМНЫМ ДОМОМ HOME ASSISTANT:"


def _format_tool(
    tool: llm.Tool,
    custom_serializer: Callable[[Any], Any] | None,
    include_examples: bool = False,
    wire_name: str | None = None,
) -> dict[str, Any]:
    """Format tool specification for GigaChat / Cloud.ru API (`functions` / `tools`)."""
    schema: dict[str, Any] = {"type": "object", "properties": {}}
    try:
        raw_schema = schema_to_openapi(tool.parameters, custom_serializer)
        if isinstance(raw_schema, dict):
            if "type" not in raw_schema or not isinstance(raw_schema["type"], str):
                raw_schema["type"] = "object"
            schema = normalize_gigachat_json_schema(raw_schema)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Failed to convert tool schema for %s: %s", tool.name, err)

    public_name = wire_name or tool.name
    desc = tool.description or f"Вызов инструмента {public_name}"
    examples: list[dict[str, Any]] | None = None
    if "GetLiveContext" in tool.name:
        desc = (
            "Получает текущие показания всех датчиков (температура, влажность, CO2) "
            f"и актуальное состояние устройств умного дома. {desc}"
        )
        examples = [
            {"request": "Какая температура в спальне?", "params": {}},
            {"request": "Включен ли свет на кухне?", "params": {}},
        ]
    elif "HassTurnOn" in tool.name:
        desc = f"Включает устройство, свет, выключатель или сцену в умном доме. {desc}"
    elif "HassTurnOff" in tool.name:
        desc = f"Выключает устройство, свет или выключатель в умном доме. {desc}"

    func_spec: dict[str, Any] = {
        "name": public_name,
        "description": desc,
        "parameters": schema,
    }
    if include_examples and examples:
        func_spec["few_shot_examples"] = examples
    return func_spec


def _extract_tool_result_payload(
    content: conversation.ToolResultContent,
    *,
    compact_live_context: bool,
) -> dict[str, Any]:
    """Extract tool result dict compatibly across HA 2025.8+ and 2026.12+."""
    if compact_live_context and "GetLiveContext" in content.tool_name:
        return {"status": "ok"}
    if hasattr(content, "result"):
        return {
            "data": content.result.data,
            "error": content.result.error,
        }
    return {"data": getattr(content, "tool_result", {})}


def _build_gigachat_messages(
    chat_contents: list[conversation.Content],
    has_tools: bool = False,
    state_ids: dict[str, str] | None = None,
    declared_tool_names: Collection[str] | None = None,
    ha_to_wire: Mapping[str, str] | None = None,
    wire_to_ha: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Convert ChatLog.content into GigaChat messages with strict function_call/function pairing."""
    system_parts: list[str] = []
    messages: list[dict[str, Any]] = []
    skipped_call_ids: set[str] = set()
    use_maps = ha_to_wire is not None and wire_to_ha is not None
    addon_names: Collection[str] = (
        wire_to_ha.keys() if wire_to_ha is not None else (declared_tool_names or ())
    )

    def _to_wire(raw_name: str) -> str | None:
        if use_maps:
            return resolve_tool_name_to_wire(raw_name, ha_to_wire, wire_to_ha)  # type: ignore[arg-type]
        if declared_tool_names is not None:
            return resolve_declared_tool_name(raw_name, declared_tool_names)
        return raw_name

    last_user_idx = 0
    for idx, item in enumerate(chat_contents):
        if isinstance(item, conversation.UserContent):
            last_user_idx = idx

    idx = 0
    n = len(chat_contents)
    while idx < n:
        content = chat_contents[idx]
        if isinstance(content, conversation.SystemContent):
            if content.content:
                system_parts.append(content.content)
            idx += 1
            continue

        if isinstance(content, conversation.UserContent):
            messages.append({"role": "user", "content": content.content or " "})
            idx += 1
            continue

        if isinstance(content, conversation.AssistantContent):
            if content.tool_calls:
                tool_results: list[conversation.ToolResultContent] = []
                next_idx = idx + 1
                while next_idx < n and isinstance(
                    chat_contents[next_idx], conversation.ToolResultContent
                ):
                    tool_results.append(chat_contents[next_idx])  # type: ignore[arg-type]
                    next_idx += 1

                results_by_id = {tr.tool_call_id: tr for tr in tool_results}
                used_ids: set[str] = set()
                emitted_any = False

                for tc in content.tool_calls:
                    resolved_name = _to_wire(tc.tool_name)
                    if resolved_name is None:
                        skipped_call_ids.add(tc.id)
                        continue

                    assistant_msg: dict[str, Any] = {
                        "role": "assistant",
                        "content": (content.content or "") if not emitted_any else "",
                        "function_call": {
                            "name": resolved_name,
                            "arguments": tc.tool_args or {},
                        },
                    }
                    if state_ids and tc.id in state_ids:
                        assistant_msg["functions_state_id"] = state_ids[tc.id]
                    messages.append(assistant_msg)
                    emitted_any = True

                    matched_tr = results_by_id.get(tc.id)
                    if matched_tr is None:
                        for tr in tool_results:
                            if (
                                tr.tool_call_id not in used_ids
                                and tr.tool_name in (tc.tool_name, resolved_name)
                            ):
                                matched_tr = tr
                                break
                    if matched_tr is not None:
                        used_ids.add(matched_tr.tool_call_id)
                        res_payload = _extract_tool_result_payload(
                            matched_tr,
                            compact_live_context=idx < last_user_idx,
                        )
                    else:
                        res_payload = {"status": "ok"}

                    messages.append(
                        {
                            "role": "function",
                            "name": resolved_name,
                            "content": json_dumps(res_payload),
                        }
                    )

                if not emitted_any and content.content:
                    messages.append(
                        {"role": "assistant", "content": content.content}
                    )

                idx = next_idx
                continue

            messages.append(
                {"role": "assistant", "content": content.content or " "}
            )
            idx += 1
            continue

        if isinstance(content, conversation.ToolResultContent):
            if content.tool_call_id in skipped_call_ids:
                idx += 1
                continue
            resolved_tr_name = _to_wire(content.tool_name)
            if resolved_tr_name is None:
                idx += 1
                continue
            res_payload = _extract_tool_result_payload(
                content,
                compact_live_context=idx < last_user_idx,
            )
            messages.append(
                {
                    "role": "function",
                    "name": resolved_tr_name,
                    "content": json_dumps(res_payload),
                }
            )
            idx += 1
            continue

        idx += 1

    if has_tools:
        system_parts.append(build_smart_home_system_addon(addon_names))
    if system_parts:
        messages.insert(0, {"role": "system", "content": "\n\n".join(system_parts)})
    return messages


def _build_openai_messages(
    chat_contents: list[conversation.Content],
    has_tools: bool = False,
    declared_tool_names: Collection[str] | None = None,
    ha_to_wire: Mapping[str, str] | None = None,
    wire_to_ha: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Convert ChatLog.content into OpenAI-compatible messages for Cloud.ru Foundation Models."""
    messages: list[dict[str, Any]] = []
    skipped_call_ids: set[str] = set()
    use_maps = ha_to_wire is not None and wire_to_ha is not None
    addon_names: Collection[str] = (
        wire_to_ha.keys() if wire_to_ha is not None else (declared_tool_names or ())
    )
    addon = build_smart_home_system_addon(addon_names) if has_tools else ""

    def _to_wire(raw_name: str) -> str | None:
        if use_maps:
            return resolve_tool_name_to_wire(raw_name, ha_to_wire, wire_to_ha)  # type: ignore[arg-type]
        if declared_tool_names is not None:
            return resolve_declared_tool_name(raw_name, declared_tool_names)
        return raw_name

    last_user_idx = 0
    for idx, item in enumerate(chat_contents):
        if isinstance(item, conversation.UserContent):
            last_user_idx = idx

    for idx, content in enumerate(chat_contents):
        if isinstance(content, conversation.SystemContent):
            if content.content:
                sys_text = (
                    f"{content.content}{addon}" if has_tools else content.content
                )
                messages.append({"role": "system", "content": sys_text})
        elif isinstance(content, conversation.UserContent):
            messages.append({"role": "user", "content": content.content or " "})
        elif isinstance(content, conversation.AssistantContent):
            if content.tool_calls:
                valid_tool_calls: list[dict[str, Any]] = []
                for tc in content.tool_calls:
                    resolved_name = _to_wire(tc.tool_name)
                    if resolved_name is None:
                        skipped_call_ids.add(tc.id)
                        continue
                    valid_tool_calls.append(
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": resolved_name,
                                "arguments": json_dumps(tc.tool_args or {}),
                            },
                        }
                    )
                if valid_tool_calls:
                    messages.append(
                        {
                            "role": "assistant",
                            "content": content.content or "",
                            "tool_calls": valid_tool_calls,
                        }
                    )
                elif content.content:
                    messages.append(
                        {"role": "assistant", "content": content.content}
                    )
            else:
                messages.append(
                    {"role": "assistant", "content": content.content or " "}
                )
        elif isinstance(content, conversation.ToolResultContent):
            if content.tool_call_id in skipped_call_ids:
                continue
            if _to_wire(content.tool_name) is None:
                continue
            res_payload = _extract_tool_result_payload(
                content,
                compact_live_context=idx < last_user_idx,
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": content.tool_call_id,
                    "content": json_dumps(res_payload),
                }
            )
    return messages


def _compact_sber_messages(
    messages: list[dict[str, Any]], max_chars: int = 9000
) -> list[dict[str, Any]]:
    """Compact oversized messages so GigaChat does not fail with HTTP 413."""
    compacted: list[dict[str, Any]] = []
    for msg in messages:
        content = msg.get("content")
        if isinstance(content, str) and len(content) > max_chars:
            role = msg.get("role")
            if role == "system" and _SMART_HOME_ADDON_HEADER in content:
                base_part, header_part, addon_part = content.partition(
                    _SMART_HOME_ADDON_HEADER
                )
                addon_full = f"{header_part}{addon_part}"
                keep_base = max(2000, max_chars - len(addon_full) - 80)
                trimmed = (
                    f"{base_part[:keep_base]}\n...[список сокращён]..."
                    f"{addon_full[:1200]}"
                )
            elif role in ("function", "tool"):
                trimmed = (
                    f"{content[: max_chars - 120]}... [данные сокращены из-за лимита токенов]"
                )
            else:
                trimmed = f"{content[: max_chars - 60]}..."
            compacted.append({**msg, "content": trimmed})
        else:
            compacted.append(msg)
    return compacted


class GigaChatBaseLLMEntity(Entity):
    """Sber GigaChat AI base entity."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(
        self,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
        default_model: str = DEFAULT_CHAT_MODEL,
    ) -> None:
        """Initialize the base entity."""
        self.entry = entry
        self._subentry = subentry
        self._subentry_id = subentry.subentry_id
        self._functions_state_ids: dict[str, str] = {}
        self._local_cloud_ru_exhausted_until: float = 0.0
        self._local_tokens: dict[str, dict[str, Any]] = {}
        self._local_token_lock = asyncio.Lock()
        self._local_balance: dict[str, Any] = {}

        raw_cloud = clean_auth_key(str(entry.data.get(CONF_CLOUD_RU_API_KEY, "")))
        raw_auth = clean_auth_key(str(entry.data.get(CONF_AUTH_KEY, "")))
        raw_speech = clean_auth_key(str(entry.data.get(CONF_SPEECH_AUTH_KEY, "")))

        self.cloud_ru_api_key = raw_cloud
        self.auth_key = raw_auth
        self.speech_auth_key = ""
        self.has_separate_speech_key = False

        if raw_speech and is_sber_studio_base64_key(raw_speech):
            self.speech_auth_key = raw_speech
            self.has_separate_speech_key = True

        self.scope = str(entry.data.get(CONF_SCOPE, DEFAULT_SCOPE))
        self.speech_scope = str(
            entry.data.get(CONF_SPEECH_SCOPE, DEFAULT_SPEECH_SCOPE)
        )
        self.verify_ssl = bool(entry.data.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL))
        rec_model = get_recommended_model(entry.data, subentry.subentry_type)
        self.default_model = rec_model or default_model
        self._attr_unique_id = subentry.subentry_id

        if subentry.subentry_type in (
            SUBENTRY_TYPE_CONVERSATION,
            SUBENTRY_TYPE_AI_TASK_DATA,
            SUBENTRY_TYPE_AI_TASK_IMAGE,
            SUBENTRY_TYPE_AI_TASK_EVALUATE,
        ) and subentry.data.get(CONF_RECOMMENDED, True):
            model = self.default_model
        elif subentry.subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE:
            model = subentry.data.get(CONF_IMAGE_MODEL) or self.default_model
        else:
            model = (
                subentry.data.get(CONF_CHAT_MODEL)
                or subentry.data.get(CONF_STT_MODEL)
                or subentry.data.get(CONF_TTS_MODEL)
                or subentry.data.get(CONF_TTS_VOICE)
                or subentry.data.get(CONF_IMAGE_MODEL)
                or self.default_model
            )
        model_str = _LEGACY_MODEL_MAP.get(str(model), str(model))
        self._attr_device_info = dr.DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            manufacturer="Sber",
            model=model_str,
            entry_type=dr.DeviceEntryType.SERVICE,
        )

    @property
    def subentry(self) -> ConfigSubentry:
        """Return the latest subentry from the config entry."""
        return self.entry.subentries.get(self._subentry_id, self._subentry)

    @property
    def auto_fallback(self) -> bool:
        """Return True if user explicitly enabled automatic model switching."""
        return bool(self.subentry.data.get(CONF_AUTO_FALLBACK, False))

    def _get_http_session(self, *, use_sber_ssl: bool = False) -> aiohttp.ClientSession:
        """Return the shared Home Assistant aiohttp ClientSession."""
        verify = self.verify_ssl if use_sber_ssl else True
        return async_get_clientsession(self.hass, verify_ssl=verify)

    @property
    def model(self) -> str:
        """Return the currently configured model for this subentry."""
        data = self.subentry.data
        if data.get(CONF_RECOMMENDED):
            return self.default_model
        raw = str(
            data.get(CONF_CHAT_MODEL)
            or data.get(CONF_IMAGE_MODEL)
            or data.get(CONF_STT_MODEL)
            or data.get(CONF_TTS_VOICE)
            or self.default_model
        )
        return _LEGACY_MODEL_MAP.get(raw, raw)

    def _get_token_store(self) -> dict[str, dict[str, Any]]:
        """Return runtime OAuth token cache."""
        rt = getattr(self.entry, "runtime_data", None)
        if rt is not None and hasattr(rt, "tokens"):
            return rt.tokens
        return self._local_tokens

    def _get_token_lock(self) -> asyncio.Lock:
        """Return runtime asyncio Lock protecting concurrent OAuth refreshes."""
        rt = getattr(self.entry, "runtime_data", None)
        if rt is not None and hasattr(rt, "token_lock"):
            return rt.token_lock
        return self._local_token_lock

    def _get_balance_store(self) -> dict[str, Any]:
        """Return runtime Sber balance cache."""
        rt = getattr(self.entry, "runtime_data", None)
        if rt is not None and hasattr(rt, "sber_balance"):
            return rt.sber_balance
        return self._local_balance

    def get_cloud_ru_pricing(self) -> dict[str, tuple[float, float]]:
        """Return live Cloud.ru token pricing cached on runtime_data."""
        rt = getattr(self.entry, "runtime_data", None)
        if rt is not None and hasattr(rt, "cloud_ru_pricing"):
            return rt.cloud_ru_pricing
        return {}

    def is_cloud_ru_exhausted(self) -> bool:
        """Return True if Cloud.ru recently returned HTTP 402 within the 5-minute cooldown."""
        rt = getattr(self.entry, "runtime_data", None)
        until = (
            float(rt.cloud_ru_exhausted_until)
            if rt is not None and hasattr(rt, "cloud_ru_exhausted_until")
            else self._local_cloud_ru_exhausted_until
        )
        return until > time.time()

    def mark_cloud_ru_exhausted(self) -> None:
        """Mark Cloud.ru balance as exhausted for CLOUD_RU_EXHAUSTED_TTL_SECONDS (5 min)."""
        until = time.time() + CLOUD_RU_EXHAUSTED_TTL_SECONDS
        rt = getattr(self.entry, "runtime_data", None)
        if rt is not None and hasattr(rt, "cloud_ru_exhausted_until"):
            rt.cloud_ru_exhausted_until = until
        else:
            self._local_cloud_ru_exhausted_until = until

    async def async_get_access_token(
        self, is_speech: bool = False, force_refresh: bool = False
    ) -> str:
        """Obtain or return cached OAuth 2.0 access token from Sber NGW."""
        key = self.speech_auth_key if is_speech else self.auth_key
        scope = self.speech_scope if is_speech else self.scope
        cache_key = hashlib.sha256(f"{key}:{scope}".encode()).hexdigest()[:16]
        token_store = self._get_token_store()

        now = time.time()
        if not force_refresh and cache_key in token_store:
            cached = token_store[cache_key]
            if (
                cached.get("access_token")
                and float(cached.get("expires_at", 0)) > now + 60
            ):
                return str(cached["access_token"])

        async with self._get_token_lock():
            now = time.time()
            if not force_refresh and cache_key in token_store:
                cached = token_store[cache_key]
                if (
                    cached.get("access_token")
                    and float(cached.get("expires_at", 0)) > now + 60
                ):
                    return str(cached["access_token"])

            headers = {
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "RqUID": str(uuid.uuid4()),
                "Authorization": f"Basic {key}",
            }
            data = {"scope": scope}

            try:
                session = self._get_http_session(use_sber_ssl=True)
                async with session.post(
                    OAUTH_URL,
                    headers=headers,
                    data=data,
                    ssl=self.verify_ssl,
                    timeout=aiohttp.ClientTimeout(total=20),
                ) as resp:
                    if resp.status != 200:
                        err_text = await resp.text()
                        _LOGGER.error(
                            "Sber OAuth error (%s) for scope %s: %s",
                            resp.status,
                            scope,
                            err_text[:200],
                        )
                        raise HomeAssistantError(
                            translation_domain=DOMAIN,
                            translation_key="api_error",
                            translation_placeholders={
                                "details": f"Sber OAuth ({resp.status}): {err_text[:200]}"
                            },
                        )

                    res_json = await resp.json()
                    access_token = res_json.get("access_token")
                    if not access_token:
                        raise HomeAssistantError(
                            translation_domain=DOMAIN,
                            translation_key="empty_response",
                        )

                    raw_exp = float(res_json.get("expires_at", 0) or 0)
                    if raw_exp > 1e11:
                        expires_at = raw_exp / 1000.0
                    elif raw_exp > now:
                        expires_at = raw_exp
                    else:
                        expires_at = now + 1740

                    token_store[cache_key] = {
                        "access_token": access_token,
                        "expires_at": expires_at,
                    }
                    return str(access_token)
            except HomeAssistantError:
                raise
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.error("Error connecting to Sber OAuth: %s", err)
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="connection_error",
                    translation_placeholders={"details": str(err)},
                ) from err

    def _sber_headers(
        self,
        token: str,
        *,
        content_type: str | None = None,
        accept: str = "application/json",
    ) -> dict[str, str]:
        """Build Sber GigaChat API headers including User-Agent required by api.giga.chat."""
        headers: dict[str, str] = {
            "Authorization": f"Bearer {token}",
            "Accept": accept,
            "User-Agent": GIGACHAT_USER_AGENT,
        }
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    async def async_get_sber_balance(self, token: str) -> dict[str, int]:
        """Fetch remaining token quotas from Sber Studio GET /v1/balance (cached for 5 min)."""
        if not self.auth_key or not token:
            return {}
        now = time.time()
        balance_store = self._get_balance_store()
        if (
            balance_store.get("data")
            and float(balance_store.get("expires_at", 0)) > now
        ):
            return dict(balance_store["data"])

        try:
            session = self._get_http_session(use_sber_ssl=True)
            async with session.get(
                f"{GIGACHAT_BASE_URL}/balance",
                headers=self._sber_headers(token),
                ssl=self.verify_ssl,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status == 200:
                    payload = await resp.json()
                    items = payload.get("balance") or []
                    result: dict[str, int] = {}
                    for item in items:
                        if isinstance(item, dict) and item.get("usage"):
                            result[str(item["usage"])] = int(item.get("value", 0) or 0)
                    if result:
                        balance_store["data"] = result
                        balance_store["expires_at"] = now + 300
                    return result
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not fetch Sber Studio token balance: %s", err)
        return {}

    async def _async_handle_cloud_ru_chat_log(
        self,
        chat_log: conversation.ChatLog,
        model_name: str,
        temperature: float,
        max_tokens: int,
        tools: list[dict[str, Any]] | None,
        structure_instruction: str | None,
        ha_to_wire: dict[str, str] | None = None,
        wire_to_ha: dict[str, str] | None = None,
    ) -> None:
        """Handle chat log via Cloud.ru Evolution Foundation Models (OpenAI-compatible)."""
        openai_tools = (
            [{"type": "function", "function": t} for t in tools] if tools else None
        )
        declared_names: list[str] | None = (
            [str(t["name"]) for t in tools if t.get("name")]
            if tools is not None
            else ([] if chat_log.llm_api else None)
        )
        if ha_to_wire is None or wire_to_ha is None:
            if chat_log.llm_api is not None:
                ha_to_wire, wire_to_ha = build_tool_name_maps(
                    tool.name for tool in chat_log.llm_api.tools
                )
            elif declared_names is not None:
                ha_to_wire = {n: n for n in declared_names}
                wire_to_ha = {n: n for n in declared_names}
        cleaned_model = model_name.strip()
        if classify_model_provider(cleaned_model) != "cloud_ru":
            if self.auto_fallback:
                _LOGGER.warning(
                    "Model '%s' is not a valid Cloud.ru model ID; auto_fallback enabled, switching to %s",
                    model_name,
                    DEFAULT_CLOUD_RU_CHAT_MODEL,
                )
                cloud_model = DEFAULT_CLOUD_RU_CHAT_MODEL
            else:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_model_format",
                    translation_placeholders={"model": model_name},
                )
        else:
            cloud_model = cleaned_model
        candidates = [cloud_model]
        if self.auto_fallback:
            for fb in (
                DEFAULT_CLOUD_RU_CHAT_MODEL,
                "ai-sage/GigaChat3-10B-A1.8B",
                "ai-sage/GigaChat3.5-432B-A28B",
            ):
                if fb not in candidates:
                    candidates.append(fb)

        headers = {
            "Authorization": f"Bearer {self.cloud_ru_api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        called_in_turn: set[str] = set()

        for _iteration in range(MAX_TOOL_ITERATIONS):
            messages = _build_openai_messages(
                chat_log.content,
                has_tools=bool(chat_log.llm_api),
                declared_tool_names=declared_names,
                ha_to_wire=ha_to_wire,
                wire_to_ha=wire_to_ha,
            )
            if structure_instruction and messages:
                messages[-1] = {
                    **messages[-1],
                    "content": f"{messages[-1].get('content', '')}{structure_instruction}",
                }

            res_data: dict[str, Any] | None = None
            last_status = 0
            last_err = ""
            used_model = cloud_model

            try:
                session = self._get_http_session(use_sber_ssl=False)
                for candidate in candidates:
                    payload: dict[str, Any] = {
                        "model": candidate,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                        "stream": False,
                    }
                    if openai_tools:
                        payload["tools"] = openai_tools
                        payload["tool_choice"] = "auto"

                    async with session.post(
                        f"{CLOUD_RU_BASE_URL}/chat/completions",
                        headers=headers,
                        json=payload,
                        timeout=aiohttp.ClientTimeout(total=60),
                    ) as resp:
                        if resp.status == 200:
                            res_data = await resp.json()
                            used_model = candidate
                            break
                        last_status = resp.status
                        last_err = await resp.text()
                        if last_status not in (402, 404, 422):
                            break

                if res_data is None:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="api_error",
                        translation_placeholders={
                            "details": f"Cloud.ru ({last_status}): {last_err[:200]}"
                        },
                    )

                choices = res_data.get("choices") or []
                if not choices:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="empty_response",
                    )

                usage = res_data.get("usage") or {}
                in_tokens = int(usage.get("prompt_tokens", 0) or 0)
                out_tokens = int(usage.get("completion_tokens", 0) or 0)
                tot_tokens = int(
                    usage.get("total_tokens", 0) or (in_tokens + out_tokens)
                )
                cost_rub = estimate_gigachat_cost_rub(
                    used_model,
                    tot_tokens,
                    in_tokens,
                    out_tokens,
                    self.get_cloud_ru_pricing(),
                )
                if self.hass is not None:
                    async_dispatcher_send(
                        self.hass,
                        f"{DOMAIN}_usage_{self.subentry.subentry_id}",
                        {
                            "tokens": tot_tokens,
                            "input_tokens": in_tokens,
                            "output_tokens": out_tokens,
                            "cost_rub": cost_rub,
                            "model": used_model,
                        },
                    )

                message = choices[0].get("message") or {}
                ha_tool_calls: list[llm.ToolInput] = []

                for idx_tc, tc in enumerate(message.get("tool_calls") or []):
                    fn = tc.get("function") or {}
                    raw_args = fn.get("arguments", {})
                    if isinstance(raw_args, str):
                        try:
                            parsed = json_loads(raw_args) if raw_args.strip() else {}
                            t_args = parsed if isinstance(parsed, dict) else {}
                        except Exception:  # noqa: BLE001
                            t_args = {}
                    elif isinstance(raw_args, dict):
                        t_args = raw_args
                    else:
                        t_args = {}

                    raw_fn_name = str(fn.get("name") or "").strip()
                    if not raw_fn_name or chat_log.llm_api is None:
                        continue
                    if ha_to_wire is not None and wire_to_ha is not None:
                        resolved_fn = resolve_tool_name_to_ha(
                            raw_fn_name, ha_to_wire, wire_to_ha
                        )
                    elif declared_names is not None:
                        resolved_fn = resolve_declared_tool_name(
                            raw_fn_name, declared_names
                        )
                    else:
                        resolved_fn = raw_fn_name
                    if resolved_fn is None:
                        _LOGGER.warning(
                            "Ignoring undeclared tool call '%s' from Cloud.ru model %s",
                            raw_fn_name,
                            used_model,
                        )
                        continue

                    sig = f"{resolved_fn}:{json_dumps(t_args)}"
                    if sig in called_in_turn:
                        continue
                    called_in_turn.add(sig)
                    call_id = str(tc.get("id") or f"call_{idx_tc}_{resolved_fn}")

                    ha_tool_calls.append(
                        llm.ToolInput(
                            id=call_id,
                            tool_name=resolved_fn,
                            tool_args=t_args,
                        )
                    )

                assistant_content = conversation.AssistantContent(
                    agent_id=self.entity_id,
                    content=message.get("content") or None,
                    tool_calls=ha_tool_calls or None,
                )
                _LOGGER.debug(
                    "Cloud.ru LLM [%s] tokens=%s tool_calls=%s text=%s",
                    used_model,
                    tot_tokens,
                    [tc.tool_name for tc in ha_tool_calls],
                    (message.get("content") or "")[:120],
                )
                async for _ in chat_log.async_add_assistant_content(assistant_content):
                    pass

            except HomeAssistantError:
                raise
            except (aiohttp.ClientError, TimeoutError) as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="connection_error",
                    translation_placeholders={"details": str(err)},
                ) from err

            if not chat_log.unresponded_tool_results:
                break

    async def _async_handle_chat_log(
        self,
        chat_log: conversation.ChatLog,
        structure: Any | None = None,
    ) -> None:
        """Generate an answer for the chat log using Cloud.ru or Sber Studio GigaChat API."""
        options = self.subentry.data
        is_recommended = bool(options.get(CONF_RECOMMENDED, True))

        if is_recommended:
            model_name = (
                DEFAULT_SBER_STUDIO_CHAT_MODEL
                if self.auth_key
                else DEFAULT_CLOUD_RU_CHAT_MODEL
            )
            temperature = float(RECOMMENDED_TEMPERATURE)
            max_tokens = int(RECOMMENDED_MAX_TOKENS)
            use_cloud_ru = bool(
                self.cloud_ru_api_key
                and not self.is_cloud_ru_exhausted()
                and not self.auth_key
            )
        else:
            raw_model = str(options.get(CONF_CHAT_MODEL, self.default_model)).strip()
            model_name = _LEGACY_MODEL_MAP.get(raw_model, raw_model)
            temperature = float(options.get(CONF_TEMPERATURE, RECOMMENDED_TEMPERATURE))
            max_tokens = int(options.get(CONF_MAX_TOKENS, RECOMMENDED_MAX_TOKENS))

            provider_kind = classify_model_provider(model_name)
            if provider_kind == "invalid":
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_model_format",
                    translation_placeholders={"model": raw_model or model_name},
                )
            if provider_kind == "cloud_ru":
                if not self.cloud_ru_api_key:
                    if self.auth_key and self.auto_fallback:
                        _LOGGER.warning(
                            "Cloud.ru key not configured for model '%s'; auto_fallback enabled, switching to Sber Studio (%s)",
                            model_name,
                            DEFAULT_SBER_STUDIO_CHAT_MODEL,
                        )
                        use_cloud_ru = False
                        model_name = DEFAULT_SBER_STUDIO_CHAT_MODEL
                    else:
                        raise HomeAssistantError(
                            translation_domain=DOMAIN,
                            translation_key="missing_model_credentials",
                            translation_placeholders={
                                "model": model_name,
                                "provider": "Cloud.ru",
                            },
                        )
                elif self.is_cloud_ru_exhausted():
                    if self.auth_key and self.auto_fallback:
                        use_cloud_ru = False
                        model_name = DEFAULT_SBER_STUDIO_CHAT_MODEL
                    else:
                        raise HomeAssistantError(
                            translation_domain=DOMAIN,
                            translation_key="insufficient_balance",
                        )
                else:
                    use_cloud_ru = True
            else:
                if not self.auth_key:
                    if (
                        self.cloud_ru_api_key
                        and not self.is_cloud_ru_exhausted()
                        and self.auto_fallback
                    ):
                        _LOGGER.warning(
                            "Sber Studio key not configured for model '%s'; auto_fallback enabled, switching to Cloud.ru (%s)",
                            model_name,
                            DEFAULT_CLOUD_RU_CHAT_MODEL,
                        )
                        use_cloud_ru = True
                        model_name = DEFAULT_CLOUD_RU_CHAT_MODEL
                    else:
                        raise HomeAssistantError(
                            translation_domain=DOMAIN,
                            translation_key="missing_model_credentials",
                            translation_placeholders={
                                "model": model_name,
                                "provider": "Sber Studio",
                            },
                        )
                else:
                    use_cloud_ru = False

        def _build_tools(
            *, include_examples: bool, drop_get_datetime: bool
        ) -> tuple[list[dict[str, Any]] | None, dict[str, str], dict[str, str]]:
            if not chat_log.llm_api:
                return None, {}, {}
            active_tools = [
                tool
                for tool in chat_log.llm_api.tools
                if not (drop_get_datetime and "GetDateTime" in tool.name)
            ]
            if not active_tools:
                return None, {}, {}
            ha_to_wire, wire_to_ha = build_tool_name_maps(
                tool.name for tool in active_tools
            )
            items = [
                _format_tool(
                    tool,
                    chat_log.llm_api.custom_serializer,
                    include_examples=include_examples,
                    wire_name=ha_to_wire[tool.name],
                )
                for tool in active_tools
            ]
            return items or None, ha_to_wire, wire_to_ha

        tools, ha_to_wire, wire_to_ha = _build_tools(
            include_examples=not use_cloud_ru,
            drop_get_datetime=not use_cloud_ru,
        )

        structure_instruction: str | None = None
        if structure is not None:
            structure_instruction = (
                format_structured_output_instruction(
                    structure,
                    chat_log.llm_api.custom_serializer if chat_log.llm_api else None,
                )
                or None
            )

        if use_cloud_ru:
            try:
                await self._async_handle_cloud_ru_chat_log(
                    chat_log,
                    model_name,
                    temperature,
                    max_tokens,
                    tools,
                    structure_instruction,
                    ha_to_wire=ha_to_wire if chat_log.llm_api else None,
                    wire_to_ha=wire_to_ha if chat_log.llm_api else None,
                )
                return
            except HomeAssistantError as err:
                err_str = str(err)
                if "402" in err_str or "Not enough money" in err_str:
                    self.mark_cloud_ru_exhausted()
                if self.auth_key and self.auto_fallback:
                    _LOGGER.warning(
                        "Cloud.ru request for model %s failed (%s); "
                        "falling back to Sber Studio key",
                        model_name,
                        err,
                    )
                    tools, ha_to_wire, wire_to_ha = _build_tools(
                        include_examples=True,
                        drop_get_datetime=True,
                    )
                elif "402" in err_str or "Not enough money" in err_str:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="insufficient_balance",
                    ) from err
                else:
                    raise

        if classify_model_provider(model_name) != "sber_studio":
            if self.auto_fallback:
                model_name = DEFAULT_SBER_STUDIO_CHAT_MODEL
            else:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_model_format",
                    translation_placeholders={"model": model_name},
                )
        model_name = _LEGACY_MODEL_MAP.get(model_name, model_name)

        sber_declared_names: list[str] | None = (
            [str(t["name"]) for t in tools if t.get("name")]
            if tools is not None
            else ([] if chat_log.llm_api else None)
        )
        sber_ha_to_wire = ha_to_wire if chat_log.llm_api else None
        sber_wire_to_ha = wire_to_ha if chat_log.llm_api else None
        called_in_turn: set[str] = set()
        force_no_tools = False

        for _iteration in range(MAX_TOOL_ITERATIONS):
            messages = _build_gigachat_messages(
                chat_log.content,
                has_tools=bool(chat_log.llm_api),
                state_ids=self._functions_state_ids,
                declared_tool_names=sber_declared_names,
                ha_to_wire=sber_ha_to_wire,
                wire_to_ha=sber_wire_to_ha,
            )
            if structure_instruction and messages:
                messages[-1] = {
                    **messages[-1],
                    "content": f"{messages[-1].get('content', '')}{structure_instruction}",
                }

            token = await self.async_get_access_token(is_speech=False)
            sber_balance = await self.async_get_sber_balance(token)

            def _quota_for(
                cand: str, bal: dict[str, int] = sber_balance
            ) -> int:
                if not bal:
                    return 1
                cl = cand.lower()
                if "ultra" in cl:
                    return bal.get("GigaChat-3-Ultra", 1)
                if "max" in cl:
                    return bal.get("GigaChat-Max", 1)
                if "pro" in cl:
                    return bal.get("GigaChat-Pro", 1)
                return bal.get("GigaChat", 1)

            raw_candidates = [model_name]
            if self.auto_fallback:
                for fallback in (
                    "GigaChat-2-Pro",
                    "GigaChat-3-Ultra",
                    "GigaChat-2-Max",
                    "GigaChat-2",
                    "GigaChat",
                ):
                    if fallback not in raw_candidates:
                        raw_candidates.append(fallback)

            if self.auto_fallback and sber_balance:
                with_quota = [c for c in raw_candidates if _quota_for(c) > 0]
                without_quota = [c for c in raw_candidates if _quota_for(c) <= 0]
                candidate_models = with_quota + without_quota
            else:
                candidate_models = raw_candidates

            max_msg_chars = max(
                (len(str(m.get("content") or "")) for m in messages),
                default=0,
            )
            if self.auto_fallback and max_msg_chars > 8000:
                gen2_plus = [
                    c
                    for c in candidate_models
                    if c not in ("GigaChat", "GigaChat-Pro", "GigaChat-Max")
                ]
                legacy_gen1 = [
                    c
                    for c in candidate_models
                    if c in ("GigaChat", "GigaChat-Pro", "GigaChat-Max")
                ]
                candidate_models = gen2_plus + legacy_gen1

            res_data: dict[str, Any] | None = None
            last_status = 0
            last_err = ""
            used_model = model_name

            try:
                session = self._get_http_session(use_sber_ssl=True)
                for attempt_compact in (False, True):
                    req_messages = (
                        _compact_sber_messages(messages, max_chars=9000)
                        if attempt_compact
                        else messages
                    )
                    for candidate in candidate_models:
                        payload: dict[str, Any] = {
                            "model": candidate,
                            "messages": req_messages,
                            "temperature": temperature,
                            "max_tokens": max_tokens,
                            "stream": False,
                        }
                        if tools:
                            payload["functions"] = tools
                            payload["function_call"] = (
                                "none" if force_no_tools else "auto"
                            )

                        base_urls = (GIGACHAT_BASE_URL, GIGACHAT_LEGACY_BASE_URL)
                        last_conn_err: Exception | None = None

                        for base_idx, base_url in enumerate(base_urls):
                            for attempt in range(2):
                                headers = self._sber_headers(
                                    token, content_type="application/json"
                                )
                                try:
                                    async with session.post(
                                        f"{base_url}/chat/completions",
                                        headers=headers,
                                        json=payload,
                                        ssl=self.verify_ssl,
                                        timeout=aiohttp.ClientTimeout(total=60),
                                    ) as resp:
                                        if resp.status == 401 and attempt == 0:
                                            token = await self.async_get_access_token(
                                                is_speech=False, force_refresh=True
                                            )
                                            continue
                                        if resp.status == 200:
                                            res_data = await resp.json()
                                            used_model = candidate
                                            break
                                        last_status = resp.status
                                        last_err = await resp.text()
                                        if (
                                            last_status in SBER_TRANSIENT_HTTP_STATUSES
                                            and attempt == 0
                                        ):
                                            await asyncio.sleep(0.8)
                                            continue
                                        break
                                except (aiohttp.ClientError, TimeoutError) as err:
                                    last_conn_err = err
                                    if base_idx + 1 < len(base_urls):
                                        _LOGGER.debug(
                                            "Sber GigaChat %s connection failed (%s); trying fallback endpoint",
                                            base_url,
                                            err,
                                        )
                                        break
                                    raise

                            if res_data is not None:
                                break
                            if (
                                last_conn_err is None
                                and last_status
                                not in (404, *SBER_TRANSIENT_HTTP_STATUSES)
                            ):
                                break
                        if res_data is not None:
                            break
                        if last_status not in (
                            402,
                            404,
                            413,
                            422,
                            *SBER_TRANSIENT_HTTP_STATUSES,
                        ):
                            break

                    if res_data is not None or last_status not in (402, 413):
                        break
                    if not attempt_compact and max_msg_chars <= 9000 and last_status != 413:
                        break

                if res_data is None:
                    _LOGGER.error(
                        "GigaChat API error %s for model %s: %s",
                        last_status,
                        candidate_models[0],
                        last_err[:300],
                    )
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="api_error",
                        translation_placeholders={
                            "details": f"GigaChat ({last_status}): {last_err[:200]}"
                        },
                    )

                choices = res_data.get("choices") or []
                if not choices:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="empty_response",
                    )

                usage = res_data.get("usage") or {}
                in_tokens = int(usage.get("prompt_tokens", 0) or 0) + int(
                    usage.get("precached_prompt_tokens", 0) or 0
                )
                out_tokens = int(usage.get("completion_tokens", 0) or 0)
                tot_tokens = in_tokens + out_tokens
                cost_rub = estimate_gigachat_cost_rub(used_model, tot_tokens)
                if self.hass is not None:
                    usage_event: dict[str, Any] = {
                        "tokens": tot_tokens,
                        "input_tokens": in_tokens,
                        "output_tokens": out_tokens,
                        "cost_rub": cost_rub,
                        "model": used_model,
                    }
                    if sber_balance:
                        usage_event["sber_balance"] = sber_balance
                    async_dispatcher_send(
                        self.hass,
                        f"{DOMAIN}_usage_{self.subentry.subentry_id}",
                        usage_event,
                    )

                message = choices[0].get("message") or {}
                state_id = message.get("functions_state_id")
                tool_calls: list[llm.ToolInput] = []

                if not force_no_tools and (func_call := message.get("function_call")):
                    raw_args = func_call.get("arguments", {})
                    if isinstance(raw_args, str):
                        try:
                            parsed_args = (
                                json_loads(raw_args) if raw_args.strip() else {}
                            )
                            tool_args = (
                                parsed_args if isinstance(parsed_args, dict) else {}
                            )
                        except Exception:  # noqa: BLE001
                            tool_args = {}
                    elif isinstance(raw_args, dict):
                        tool_args = raw_args
                    else:
                        tool_args = {}

                    if raw_func_name := str(func_call.get("name") or "").strip():
                        if chat_log.llm_api is None:
                            force_no_tools = True
                        else:
                            if (
                                sber_ha_to_wire is not None
                                and sber_wire_to_ha is not None
                            ):
                                resolved_sber_fn = resolve_tool_name_to_ha(
                                    raw_func_name,
                                    sber_ha_to_wire,
                                    sber_wire_to_ha,
                                )
                            elif sber_declared_names is not None:
                                resolved_sber_fn = resolve_declared_tool_name(
                                    raw_func_name, sber_declared_names
                                )
                            else:
                                resolved_sber_fn = raw_func_name
                            if resolved_sber_fn is None:
                                _LOGGER.warning(
                                    "Ignoring undeclared function_call '%s' from Sber model %s",
                                    raw_func_name,
                                    used_model,
                                )
                                if not message.get("content"):
                                    force_no_tools = True
                                    continue
                            else:
                                sig = f"{resolved_sber_fn}:{json_dumps(tool_args)}"
                                if sig in called_in_turn:
                                    force_no_tools = True
                                    continue
                                called_in_turn.add(sig)

                                ti = llm.ToolInput(
                                    tool_name=resolved_sber_fn,
                                    tool_args=tool_args,
                                )
                                if state_id:
                                    self._functions_state_ids[ti.id] = str(state_id)
                                tool_calls.append(ti)

                assistant_content = conversation.AssistantContent(
                    agent_id=self.entity_id,
                    content=message.get("content") or None,
                    tool_calls=tool_calls or None,
                )
                _LOGGER.debug(
                    "GigaChat LLM [%s] tokens=%s tool_calls=%s text=%s",
                    used_model,
                    tot_tokens,
                    [tc.tool_name for tc in tool_calls],
                    (message.get("content") or "")[:120],
                )
                async for _ in chat_log.async_add_assistant_content(assistant_content):
                    pass

            except HomeAssistantError:
                raise
            except (aiohttp.ClientError, TimeoutError) as err:
                _LOGGER.error("Error communicating with GigaChat API: %s", err)
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="connection_error",
                    translation_placeholders={"details": str(err)},
                ) from err

            if not chat_log.unresponded_tool_results:
                break









