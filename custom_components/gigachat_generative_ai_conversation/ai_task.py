"""AI Task integration for Sber GigaChat AI (text, structured data, camera Vision, Kandinsky 3.1, and Evaluation)."""

from __future__ import annotations

import asyncio
import base64
from json import JSONDecodeError
import logging
import re
from typing import Any, override

import aiohttp

from homeassistant.components import ai_task, conversation
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.json import json_dumps
from homeassistant.util.json import json_loads

from .const import (
    CLOUD_RU_BASE_URL,
    CONF_CHAT_MODEL,
    CONF_IMAGE_MODEL,
    CONF_MAX_TOKENS,
    CONF_RECOMMENDED,
    CONF_TEMPERATURE,
    DEFAULT_CHAT_MODEL,
    DEFAULT_IMAGE_MODEL,
    DEFAULT_SBER_VISION_MODEL,
    DEFAULT_VISION_MODEL,
    DOMAIN,
    GIGACHAT_BASE_URL,
    GIGACHAT_USER_AGENT,
    RECOMMENDED_EVALUATE_MAX_TOKENS,
    RECOMMENDED_EVALUATE_TEMPERATURE,
    SBER_TRANSIENT_HTTP_STATUSES,
    SUBENTRY_TYPE_AI_TASK_DATA,
    SUBENTRY_TYPE_AI_TASK_EVALUATE,
    SUBENTRY_TYPE_AI_TASK_IMAGE,
)
from .entity import GigaChatBaseLLMEntity
from .helpers import (
    EVALUATE_SYSTEM_PROMPT,
    build_evaluation_json_schema,
    build_sber_eval_messages,
    classify_model_provider,
    detect_image_mime,
    estimate_gigachat_cost_rub,
    extract_evaluation_observation,
    format_structured_output_instruction,
    is_cloud_ru_vision_model,
    parse_and_validate_evaluation_answers,
    read_and_normalize_image_path,
    strip_markdown_code_fence,
)

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 0
_IMG_SRC_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)

_EVALUATE_FEATURE = getattr(
    ai_task.AITaskEntityFeature, "EVALUATE", ai_task.AITaskEntityFeature(0)
)
SUPPORTS_EVALUATE: bool = bool(_EVALUATE_FEATURE) and hasattr(
    ai_task, "EvaluationTaskResult"
)


async def _async_upload_sber_image_with_retry(
    session: aiohttp.ClientSession,
    token: str,
    img_bytes: bytes,
    mime_type: str,
    filename: str,
    verify_ssl: bool,
) -> str:
    """Upload image bytes to Sber GigaChat /files with retry on transient 5xx errors."""
    last_status = 0
    last_err = ""
    for attempt in range(2):
        form = aiohttp.FormData()
        form.add_field(
            "file",
            img_bytes,
            filename=filename,
            content_type=mime_type,
        )
        form.add_field("purpose", "general")
        async with session.post(
            f"{GIGACHAT_BASE_URL}/files",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "User-Agent": GIGACHAT_USER_AGENT,
            },
            data=form,
            ssl=verify_ssl,
            timeout=aiohttp.ClientTimeout(total=45),
        ) as upload_resp:
            if upload_resp.status == 200:
                upload_json = await upload_resp.json()
                file_id = str(upload_json.get("id") or "")
                if not file_id:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="empty_response",
                    )
                return file_id
            last_status = upload_resp.status
            last_err = await upload_resp.text()
            if last_status in SBER_TRANSIENT_HTTP_STATUSES and attempt == 0:
                await asyncio.sleep(1.0)
                continue
            break

    raise HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="api_error",
        translation_placeholders={
            "details": f"GigaChat Files ({last_status}): {last_err[:200]}"
        },
    )


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up AI Task entities."""
    for subentry in config_entry.subentries.values():
        if subentry.subentry_type in (
            SUBENTRY_TYPE_AI_TASK_DATA,
            SUBENTRY_TYPE_AI_TASK_IMAGE,
        ):
            async_add_entities(
                [GigaChatAITaskEntity(config_entry, subentry)],
                config_subentry_id=subentry.subentry_id,
            )
        elif (
            SUPPORTS_EVALUATE
            and subentry.subentry_type == SUBENTRY_TYPE_AI_TASK_EVALUATE
        ):
            async_add_entities(
                [GigaChatAIEvaluationEntity(config_entry, subentry)],
                config_subentry_id=subentry.subentry_id,
            )


class GigaChatAITaskEntity(ai_task.AITaskEntity, GigaChatBaseLLMEntity):
    """Sber GigaChat AI Task entity."""

    def __init__(self, entry: ConfigEntry, subentry: ConfigSubentry) -> None:
        """Initialize the entity."""
        default_model = (
            DEFAULT_IMAGE_MODEL
            if subentry.subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE
            else DEFAULT_CHAT_MODEL
        )
        super().__init__(entry, subentry, default_model)
        if subentry.subentry_type == SUBENTRY_TYPE_AI_TASK_IMAGE:
            self._attr_supported_features = ai_task.AITaskEntityFeature.GENERATE_IMAGE
        else:
            self._attr_supported_features = (
                ai_task.AITaskEntityFeature.GENERATE_DATA
                | ai_task.AITaskEntityFeature.SUPPORT_ATTACHMENTS
            )

    @override
    async def _async_generate_data(
        self,
        task: ai_task.GenDataTask,
        chat_log: conversation.ChatLog,
    ) -> ai_task.GenDataTaskResult:
        """Handle a generate data task (including camera/image attachments)."""
        last_msg = chat_log.content[-1] if chat_log.content else None
        if (
            isinstance(last_msg, conversation.UserContent)
            and getattr(last_msg, "attachments", None)
        ):
            text = await self._async_analyze_image_attachments(
                last_msg, chat_log, task.structure
            )
        else:
            await self._async_handle_chat_log(chat_log, task.structure)
            if not chat_log.content or not isinstance(
                chat_log.content[-1], conversation.AssistantContent
            ):
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="empty_response",
                )
            text = (chat_log.content[-1].content or "").strip()

        if not task.structure:
            return ai_task.GenDataTaskResult(
                conversation_id=chat_log.conversation_id,
                data=text,
            )

        cleaned = strip_markdown_code_fence(text)
        try:
            data = json_loads(cleaned)
        except JSONDecodeError as err:
            _LOGGER.error("Failed to parse JSON response: %s. Raw: %s", err, text[:300])
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="invalid_json_response",
            ) from err

        return ai_task.GenDataTaskResult(
            conversation_id=chat_log.conversation_id,
            data=data,
        )

    async def _async_analyze_image_attachments(
        self,
        user_message: conversation.UserContent,
        chat_log: conversation.ChatLog,
        structure: Any | None = None,
    ) -> str:
        """Analyze attached camera snapshots or images via Sber Studio or Cloud.ru VLM."""
        prompt_text = (
            user_message.content
            or "Опиши на русском языке, что изображено на снимке."
        )
        if structure is not None:
            prompt_text = (
                f"{prompt_text}{format_structured_output_instruction(structure)}"
            )

        attachments = list(user_message.attachments or [])
        if not attachments:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="empty_response",
            )

        prepared_images: list[tuple[bytes, str, str]] = []
        for att in attachments:
            mime = str(getattr(att, "mime_type", "") or "").partition(";")[0].lower().strip()
            fname = getattr(att.path, "name", "") or "snapshot.jpg"
            if not mime.startswith("image/") and not fname.lower().endswith(
                (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
            ):
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="unsupported_attachment_type",
                    translation_placeholders={"mime_type": mime or fname},
                )
            prepared_images.append(
                await self.hass.async_add_executor_job(
                    read_and_normalize_image_path, att.path, mime
                )
            )

        is_recommended = bool(self.subentry.data.get(CONF_RECOMMENDED, True))
        if is_recommended:
            prefer_sber = bool(self.auth_key) or not bool(self.cloud_ru_api_key)
        else:
            raw_model = self.model.strip()
            kind = classify_model_provider(raw_model)
            if kind == "invalid":
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_model_format",
                    translation_placeholders={"model": raw_model},
                )
            if kind == "cloud_ru":
                if not self.cloud_ru_api_key:
                    if self.auth_key and self.auto_fallback:
                        prefer_sber = True
                    else:
                        raise HomeAssistantError(
                            translation_domain=DOMAIN,
                            translation_key="missing_model_credentials",
                            translation_placeholders={
                                "model": raw_model,
                                "provider": "Cloud.ru",
                            },
                        )
                else:
                    prefer_sber = False
            else:
                if not self.auth_key:
                    if self.cloud_ru_api_key and self.auto_fallback:
                        prefer_sber = False
                    else:
                        raise HomeAssistantError(
                            translation_domain=DOMAIN,
                            translation_key="missing_model_credentials",
                            translation_placeholders={
                                "model": raw_model,
                                "provider": "Sber Studio",
                            },
                        )
                else:
                    prefer_sber = True

        if prefer_sber:
            try:
                return await self._async_analyze_images_sber(
                    prepared_images, prompt_text, chat_log
                )
            except HomeAssistantError as sber_err:
                if not (self.cloud_ru_api_key and self.auto_fallback):
                    raise
                _LOGGER.warning(
                    "Sber Studio Vision failed (%s); auto_fallback enabled, falling back to Cloud.ru VLM",
                    sber_err,
                )

        if self.cloud_ru_api_key:
            try:
                return await self._async_analyze_images_cloud_ru(
                    prepared_images, prompt_text, chat_log
                )
            except HomeAssistantError as cloud_err:
                if not (self.auth_key and self.auto_fallback) or prefer_sber:
                    raise
                _LOGGER.warning(
                    "Cloud.ru VLM failed (%s); auto_fallback enabled, falling back to Sber Studio Vision",
                    cloud_err,
                )

        return await self._async_analyze_images_sber(
            prepared_images, prompt_text, chat_log
        )

    async def _async_analyze_images_cloud_ru(
        self,
        prepared_images: list[tuple[bytes, str, str]],
        prompt_text: str,
        chat_log: conversation.ChatLog,
    ) -> str:
        """Analyze normalized image attachments via Cloud.ru Foundation Models VLM."""
        content_parts: list[dict[str, Any]] = []
        for img_bytes, mime_type, _fname in prepared_images:
            b64_img = base64.b64encode(img_bytes).decode("ascii")
            content_parts.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime_type};base64,{b64_img}"},
                }
            )
        content_parts.append({"type": "text", "text": prompt_text})

        is_recommended = bool(self.subentry.data.get(CONF_RECOMMENDED, True))
        raw_model = self.model.strip()
        candidates: list[str] = []
        if is_recommended:
            candidates.append(DEFAULT_VISION_MODEL)
        elif classify_model_provider(raw_model) == "cloud_ru":
            candidates.append(raw_model)
        elif self.auto_fallback:
            candidates.append(DEFAULT_VISION_MODEL)
        else:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="invalid_model_format",
                translation_placeholders={"model": raw_model},
            )
        if self.auto_fallback:
            for fb in (
                DEFAULT_VISION_MODEL,
                "deepseek-ai/DeepSeek-V4.1-Flash-Latest",
                "Qwen/Qwen3.5-397B-A17B",
                "MiniMaxAI/MiniMax-M3",
            ):
                if fb not in candidates:
                    candidates.append(fb)

        last_status = 0
        last_err = ""
        session = self._get_http_session(use_sber_ssl=False)
        for candidate in candidates:
            payload = {
                "model": candidate,
                "messages": [{"role": "user", "content": content_parts}],
                "stream": False,
            }
            try:
                async with session.post(
                    f"{CLOUD_RU_BASE_URL}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.cloud_ru_api_key}",
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                    },
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=60),
                ) as resp:
                    if resp.status == 200:
                        res_data = await resp.json()
                        choices = res_data.get("choices") or []
                        if choices:
                            reply_text = (
                                choices[0].get("message", {}).get("content") or ""
                            ).strip()
                            if reply_text:
                                usage = res_data.get("usage") or {}
                                in_tok = int(usage.get("prompt_tokens", 0) or 0)
                                out_tok = int(usage.get("completion_tokens", 0) or 0)
                                tot_tok = int(
                                    usage.get("total_tokens", 0) or (in_tok + out_tok)
                                )
                                if self.hass is not None and tot_tok:
                                    async_dispatcher_send(
                                        self.hass,
                                        f"{DOMAIN}_usage_{self.subentry.subentry_id}",
                                        {
                                            "tokens": tot_tok,
                                            "input_tokens": in_tok,
                                            "output_tokens": out_tok,
                                            "cost_rub": estimate_gigachat_cost_rub(
                                                candidate,
                                                tot_tok,
                                                in_tok,
                                                out_tok,
                                                self.get_cloud_ru_pricing(),
                                            ),
                                            "model": candidate,
                                        },
                                    )
                                chat_log.async_add_assistant_content_without_tools(
                                    conversation.AssistantContent(
                                        agent_id=self.entity_id,
                                        content=reply_text,
                                    )
                                )
                                return reply_text
                    last_status = resp.status
                    last_err = await resp.text()
                    if last_status == 402:
                        self.mark_cloud_ru_exhausted()
                        break
            except (aiohttp.ClientError, TimeoutError) as err:
                last_err = str(err)

        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="api_error",
            translation_placeholders={
                "details": f"Cloud.ru Vision ({last_status}): {last_err[:200]}"
            },
        )

    async def _async_analyze_images_sber(
        self,
        prepared_images: list[tuple[bytes, str, str]],
        prompt_text: str,
        chat_log: conversation.ChatLog,
    ) -> str:
        """Analyze normalized image attachments via Sber Studio GigaChat Vision."""
        token = await self.async_get_access_token(is_speech=False)
        uploaded_file_ids: list[str] = []
        session = self._get_http_session(use_sber_ssl=True)

        try:
            for img_bytes, mime_type, filename in prepared_images:
                file_id = await _async_upload_sber_image_with_retry(
                    session, token, img_bytes, mime_type, filename, self.verify_ssl
                )
                uploaded_file_ids.append(file_id)

            is_recommended = bool(self.subentry.data.get(CONF_RECOMMENDED, True))
            raw_model = self.model.strip()
            vision_candidates: list[str] = []
            if is_recommended:
                vision_candidates.append(DEFAULT_SBER_VISION_MODEL)
            elif classify_model_provider(raw_model) == "sber_studio":
                vision_candidates.append(raw_model)
            elif self.auto_fallback:
                vision_candidates.append(DEFAULT_SBER_VISION_MODEL)
            else:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_model_format",
                    translation_placeholders={"model": raw_model},
                )
            if self.auto_fallback:
                for fb in (DEFAULT_SBER_VISION_MODEL, "GigaChat-2-Max", "GigaChat-2"):
                    if fb not in vision_candidates:
                        vision_candidates.append(fb)

            res_data: dict[str, Any] | None = None
            used_model = DEFAULT_SBER_VISION_MODEL
            last_status = 0
            last_err = ""

            for candidate in vision_candidates:
                payload = {
                    "model": candidate,
                    "messages": [
                        {
                            "role": "user",
                            "content": prompt_text,
                            "attachments": uploaded_file_ids[:1],
                        }
                    ],
                    "stream": False,
                }
                for attempt in range(2):
                    async with session.post(
                        f"{GIGACHAT_BASE_URL}/chat/completions",
                        headers=self._sber_headers(
                            token, content_type="application/json"
                        ),
                        json=payload,
                        ssl=self.verify_ssl,
                        timeout=aiohttp.ClientTimeout(total=60),
                    ) as resp:
                        if resp.status == 200:
                            res_data = await resp.json()
                            used_model = candidate
                            break
                        last_status = resp.status
                        last_err = await resp.text()
                        if last_status in SBER_TRANSIENT_HTTP_STATUSES and attempt == 0:
                            await asyncio.sleep(0.8)
                            continue
                        break
                if res_data is not None:
                    break

            if res_data is None:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="api_error",
                    translation_placeholders={
                        "details": f"GigaChat Vision ({last_status}): {last_err[:200]}"
                    },
                )

            choices = res_data.get("choices") or []
            if not choices:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="empty_response",
                )
            reply_text = (choices[0].get("message", {}).get("content") or "").strip()

            usage = res_data.get("usage") or {}
            in_tokens = int(usage.get("prompt_tokens", 0) or 0)
            out_tokens = int(usage.get("completion_tokens", 0) or 0)
            tot_tokens = int(usage.get("total_tokens", 0) or (in_tokens + out_tokens))
            if self.hass is not None and tot_tokens:
                async_dispatcher_send(
                    self.hass,
                    f"{DOMAIN}_usage_{self.subentry.subentry_id}",
                    {
                        "tokens": tot_tokens,
                        "input_tokens": in_tokens,
                        "output_tokens": out_tokens,
                        "cost_rub": estimate_gigachat_cost_rub(used_model, tot_tokens),
                        "model": used_model,
                    },
                )

            chat_log.async_add_assistant_content_without_tools(
                conversation.AssistantContent(
                    agent_id=self.entity_id,
                    content=reply_text,
                )
            )
            return reply_text
        except HomeAssistantError:
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="connection_error",
                translation_placeholders={"details": str(err)},
            ) from err
        finally:
            for fid in uploaded_file_ids:
                try:
                    async with session.post(
                        f"{GIGACHAT_BASE_URL}/files/{fid}/delete",
                        headers=self._sber_headers(token),
                        ssl=self.verify_ssl,
                        timeout=aiohttp.ClientTimeout(total=10),
                    ):
                        pass
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Failed to delete temporary Sber image %s: %s", fid, err)

    @override
    async def _async_generate_image(
        self,
        task: ai_task.GenImageTask,
        chat_log: conversation.ChatLog,
    ) -> ai_task.GenImageTaskResult:
        """Handle a generate image task via GigaChat built-in Kandinsky (`text2image`)."""
        user_message = chat_log.content[-1] if chat_log.content else None
        if not isinstance(user_message, conversation.UserContent):
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="empty_response",
            )

        prompt = (user_message.content or "").strip()
        image_model = (
            DEFAULT_IMAGE_MODEL
            if self.subentry.data.get(CONF_RECOMMENDED)
            else str(self.subentry.data.get(CONF_IMAGE_MODEL) or DEFAULT_IMAGE_MODEL).strip()
        )
        token = await self.async_get_access_token(is_speech=False)
        candidates = [image_model]
        if self.auto_fallback:
            for fallback in ("GigaChat-2-Pro", "GigaChat-2", "GigaChat"):
                if fallback not in candidates:
                    candidates.append(fallback)

        try:
            session = self._get_http_session(use_sber_ssl=True)
            res_data: dict[str, Any] | None = None
            used_model = image_model
            last_status = 0
            last_err = ""

            for candidate in candidates:
                payload = {
                    "model": candidate,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Ты — нейросеть-художник. Сгенерируй изображение "
                                "по запросу пользователя с помощью функции text2image."
                            ),
                        },
                        {"role": "user", "content": f"Нарисуй: {prompt}"},
                    ],
                    "function_call": "auto",
                }
                for attempt in range(2):
                    async with session.post(
                        f"{GIGACHAT_BASE_URL}/chat/completions",
                        headers=self._sber_headers(
                            token, content_type="application/json"
                        ),
                        json=payload,
                        ssl=self.verify_ssl,
                        timeout=aiohttp.ClientTimeout(total=120),
                    ) as resp:
                        if resp.status == 200:
                            res_data = await resp.json()
                            used_model = candidate
                            break
                        last_status = resp.status
                        last_err = await resp.text()
                        if last_status in SBER_TRANSIENT_HTTP_STATUSES and attempt == 0:
                            await asyncio.sleep(0.8)
                            continue
                        break
                if res_data is not None or last_status in (400, 401, 403):
                    break

            if res_data is None:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="image_generation_error",
                    translation_placeholders={
                        "details": f"HTTP {last_status}: {last_err[:200]}"
                    },
                )

            choices = res_data.get("choices") or []
            content = choices[0].get("message", {}).get("content", "") if choices else ""
            match = _IMG_SRC_RE.search(content)
            if not match:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="image_generation_error",
                    translation_placeholders={"details": str(content)[:200]},
                )

            file_id = match.group(1)
            async with session.get(
                f"{GIGACHAT_BASE_URL}/files/{file_id}/content",
                headers=self._sber_headers(token, accept="application/jpg"),
                ssl=self.verify_ssl,
                timeout=aiohttp.ClientTimeout(total=60),
            ) as file_resp:
                if file_resp.status != 200:
                    err_text = await file_resp.text()
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="image_generation_error",
                        translation_placeholders={
                            "details": f"HTTP {file_resp.status}: {err_text[:200]}"
                        },
                    )
                image_data = await file_resp.read()

            mime_type = detect_image_mime(image_data, "image/jpeg")
            tot_tokens = int((res_data.get("usage") or {}).get("total_tokens", 0) or 0)
            cost_rub = (
                estimate_gigachat_cost_rub(used_model, tot_tokens)
                if tot_tokens
                else 2.0
            )
            if self.hass is not None:
                async_dispatcher_send(
                    self.hass,
                    f"{DOMAIN}_usage_{self.subentry.subentry_id}",
                    {"images": 1, "cost_rub": cost_rub, "model": used_model},
                )

            chat_log.async_add_assistant_content_without_tools(
                conversation.AssistantContent(agent_id=self.entity_id, content="OK")
            )
            return ai_task.GenImageTaskResult(
                image_data=image_data,
                conversation_id=chat_log.conversation_id,
                mime_type=mime_type,
                model=used_model,
            )
        except HomeAssistantError:
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="image_generation_error",
                translation_placeholders={"details": str(err)},
            ) from err


class GigaChatAIEvaluationEntity(ai_task.AITaskEntity, GigaChatBaseLLMEntity):
    """Sber GigaChat AI Task evaluation entity (`ai_task.evaluate` / Decisions)."""

    def __init__(self, entry: ConfigEntry, subentry: ConfigSubentry) -> None:
        """Initialize the evaluation entity."""
        super().__init__(entry, subentry, DEFAULT_CHAT_MODEL)
        self._attr_supported_features = (
            _EVALUATE_FEATURE | ai_task.AITaskEntityFeature.SUPPORT_ATTACHMENTS
        )

    async def _async_prepare_eval_inputs(
        self, task: Any
    ) -> tuple[list[tuple[bytes, str, str]], str]:
        """Load image attachments and build structured evaluation user prompt."""
        loaded_images: list[tuple[bytes, str, str]] = []
        for att in getattr(task, "attachments", None) or []:
            mime = str(getattr(att, "mime_type", "") or "").partition(";")[0].lower().strip()
            fname = getattr(att.path, "name", "") or "snapshot.jpg"
            if not mime.startswith("image/"):
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="unsupported_attachment_type",
                    translation_placeholders={"mime_type": mime or fname},
                )
            loaded_images.append(
                await self.hass.async_add_executor_job(
                    read_and_normalize_image_path, att.path, mime
                )
            )

        questions_spec: dict[str, Any] = {}
        for q_id, question in task.questions.items():
            q_type = question["type"]
            q_entry: dict[str, Any] = {
                "type": q_type,
                "instructions": question["instructions"],
            }
            if q_type == "choice":
                q_entry["criteria"] = dict(question["criteria"])
            elif q_type == "score":
                q_entry["criteria"] = list(question["criteria"])
            questions_spec[q_id] = q_entry

        sections = [f"Task: {task.name}"]
        if task.state is not None:
            state_str = (
                task.state
                if isinstance(task.state, str)
                else json_dumps(task.state)
            )
            sections.append(f"<evaluated_state>\n{state_str}\n</evaluated_state>")
        sections.append(f"Questions (JSON):\n{json_dumps(questions_spec)}")
        return loaded_images, "\n\n".join(sections)


    async def _async_evaluate_cloud_ru(
        self,
        task: Any,
        model_name: str,
        temperature: float,
        max_tokens: int,
        images: list[tuple[bytes, str, str]],
        user_text: str,
    ) -> tuple[str, str]:
        """Run evaluation against Cloud.ru Foundation Models."""
        cleaned_model = model_name.strip()
        if classify_model_provider(cleaned_model) == "cloud_ru":
            effective_model = cleaned_model
        elif self.auto_fallback or bool(self.subentry.data.get(CONF_RECOMMENDED, True)):
            effective_model = DEFAULT_VISION_MODEL
        else:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="invalid_model_format",
                translation_placeholders={"model": model_name},
            )

        prompt_body = (
            f"{user_text}\n\n/no_think"
            if "qwen3" in effective_model.lower()
            else user_text
        )
        if images:
            content: Any = [
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
                    },
                }
                for raw, mime, _fn in images
            ]
            content.append({"type": "text", "text": prompt_body})
        else:
            content = prompt_body

        strict_format = {
            "type": "json_schema",
            "json_schema": {
                "name": "ha_evaluation_answers",
                "schema": build_evaluation_json_schema(task.questions),
                "strict": True,
            },
        }
        use_strict = True
        forced_no_think = False
        cur_max = max(max_tokens, RECOMMENDED_EVALUATE_MAX_TOKENS)
        session = self._get_http_session(use_sber_ssl=False)
        headers = {
            "Authorization": f"Bearer {self.cloud_ru_api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

        for _attempt in range(3):
            payload = {
                "model": effective_model,
                "messages": [
                    {"role": "system", "content": EVALUATE_SYSTEM_PROMPT},
                    {"role": "user", "content": content},
                ],
                "temperature": temperature,
                "max_tokens": cur_max,
                "stream": False,
                "response_format": strict_format if use_strict else {"type": "json_object"},
            }
            async with session.post(
                f"{CLOUD_RU_BASE_URL}/chat/completions",
                headers=headers,
                json=payload,
                timeout=aiohttp.ClientTimeout(total=90),
            ) as resp:
                if resp.status == 400 and use_strict:
                    use_strict = False
                    continue
                if resp.status != 200:
                    err_text = await resp.text()
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="api_error",
                        translation_placeholders={
                            "details": f"Cloud.ru Evaluate ({resp.status}): {err_text[:200]}"
                        },
                    )
                res_data = await resp.json()
                choices = res_data.get("choices") or []
                if not choices:
                    raise HomeAssistantError(
                        translation_domain=DOMAIN,
                        translation_key="empty_response",
                    )
                finish_reason = str(choices[0].get("finish_reason") or "")
                raw_content = str((choices[0].get("message") or {}).get("content") or "")

                if finish_reason == "length" and not forced_no_think:
                    try:
                        parse_and_validate_evaluation_answers(raw_content, task.questions)
                    except Exception:  # noqa: BLE001
                        forced_no_think = True
                        cur_max = 8000
                        if isinstance(content, str) and "/no_think" not in content:
                            content = f"{content}\n\n/no_think"
                        continue

                usage = res_data.get("usage") or {}
                in_tok = int(usage.get("prompt_tokens", 0) or 0)
                out_tok = int(usage.get("completion_tokens", 0) or 0)
                tot_tok = int(usage.get("total_tokens", 0) or (in_tok + out_tok))
                if self.hass is not None and tot_tok:
                    async_dispatcher_send(
                        self.hass,
                        f"{DOMAIN}_usage_{self.subentry.subentry_id}",
                        {
                            "tokens": tot_tok,
                            "input_tokens": in_tok,
                            "output_tokens": out_tok,
                            "cost_rub": estimate_gigachat_cost_rub(
                                effective_model,
                                tot_tok,
                                in_tok,
                                out_tok,
                                self.get_cloud_ru_pricing(),
                            ),
                            "model": effective_model,
                        },
                    )
                return raw_content, finish_reason

        return "", ""

    async def _async_evaluate_sber(
        self,
        task: Any,
        model_name: str,
        temperature: float,
        max_tokens: int,
        images: list[tuple[bytes, str, str]],
        user_text: str,
    ) -> tuple[str, str]:
        """Run evaluation against Sber Studio GigaChat API."""
        token = await self.async_get_access_token(is_speech=False)
        session = self._get_http_session(use_sber_ssl=True)
        uploaded_ids: list[str] = []

        try:
            for img_bytes, mime_type, filename in images:
                fid = await _async_upload_sber_image_with_retry(
                    session, token, img_bytes, mime_type, filename, self.verify_ssl
                )
                uploaded_ids.append(fid)

            eval_schema = build_evaluation_json_schema(task.questions)
            sys_prompt = f"{EVALUATE_SYSTEM_PROMPT}\n\nJSON Schema:\n{json_dumps(eval_schema)}"
            is_recommended = bool(self.subentry.data.get(CONF_RECOMMENDED, True))
            cleaned_model = model_name.strip()
            if is_recommended:
                primary_model = DEFAULT_SBER_VISION_MODEL
            elif classify_model_provider(cleaned_model) == "sber_studio":
                primary_model = cleaned_model
            elif self.auto_fallback:
                primary_model = DEFAULT_SBER_VISION_MODEL
            else:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_model_format",
                    translation_placeholders={"model": model_name},
                )
            candidates = [primary_model]
            if (is_recommended or self.auto_fallback) and images and "GigaChat-2-Pro" not in candidates:
                candidates.append("GigaChat-2-Pro")

            messages = build_sber_eval_messages(sys_prompt, user_text, uploaded_ids)
            res_data: dict[str, Any] | None = None
            effective_model = primary_model
            last_status = 0
            last_err = ""

            for candidate in candidates:
                payload = {
                    "model": candidate,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "stream": False,
                }
                for attempt in range(2):
                    async with session.post(
                        f"{GIGACHAT_BASE_URL}/chat/completions",
                        headers=self._sber_headers(
                            token, content_type="application/json"
                        ),
                        json=payload,
                        ssl=self.verify_ssl,
                        timeout=aiohttp.ClientTimeout(total=90),
                    ) as resp:
                        if resp.status == 200:
                            res_data = await resp.json()
                            effective_model = candidate
                            break
                        last_status = resp.status
                        last_err = await resp.text()
                        if last_status in SBER_TRANSIENT_HTTP_STATUSES and attempt == 0:
                            await asyncio.sleep(0.8)
                            continue
                        break
                if res_data is not None:
                    break
                if last_status not in (402, 404, 422, *SBER_TRANSIENT_HTTP_STATUSES):
                    break

            if res_data is None:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="api_error",
                    translation_placeholders={
                        "details": f"GigaChat Evaluate ({last_status}): {last_err[:200]}"
                    },
                )

            choices = res_data.get("choices") or []
            if not choices:
                raise HomeAssistantError(translation_domain=DOMAIN, translation_key="empty_response")
            usage = res_data.get("usage") or {}
            in_tok = int(usage.get("prompt_tokens", 0) or 0)
            out_tok = int(usage.get("completion_tokens", 0) or 0)
            tot_tok = int(usage.get("total_tokens", 0) or (in_tok + out_tok))
            if self.hass is not None and tot_tok:
                async_dispatcher_send(
                    self.hass,
                    f"{DOMAIN}_usage_{self.subentry.subentry_id}",
                    {
                        "tokens": tot_tok,
                        "input_tokens": in_tok,
                        "output_tokens": out_tok,
                        "cost_rub": estimate_gigachat_cost_rub(effective_model, tot_tok),
                        "model": effective_model,
                    },
                )
            return (
                str((choices[0].get("message") or {}).get("content") or ""),
                str(choices[0].get("finish_reason") or ""),
            )
        finally:
            for fid in uploaded_ids:
                try:
                    async with session.post(
                        f"{GIGACHAT_BASE_URL}/files/{fid}/delete",
                        headers=self._sber_headers(token),
                        ssl=self.verify_ssl,
                        timeout=aiohttp.ClientTimeout(total=10),
                    ):
                        pass
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Failed to delete temporary Sber eval image %s: %s", fid, err)

    async def _async_evaluate(
        self, task: ai_task.EvaluationTask
    ) -> ai_task.EvaluationTaskResult:
        """Evaluate typed questions (`noul`, `choice`, `score`)."""
        options = self.subentry.data
        is_recommended = bool(options.get(CONF_RECOMMENDED, True))
        if is_recommended:
            model_name = self.default_model
            temperature = float(RECOMMENDED_EVALUATE_TEMPERATURE)
            max_tokens = int(RECOMMENDED_EVALUATE_MAX_TOKENS)
        else:
            model_name = str(options.get(CONF_CHAT_MODEL, self.default_model))
            temperature = float(
                options.get(CONF_TEMPERATURE, RECOMMENDED_EVALUATE_TEMPERATURE)
            )
            max_tokens = int(
                options.get(CONF_MAX_TOKENS, RECOMMENDED_EVALUATE_MAX_TOKENS)
            )

        images, user_text = await self._async_prepare_eval_inputs(task)
        if is_recommended:
            use_cloud_ru = bool(
                self.cloud_ru_api_key
                and not self.is_cloud_ru_exhausted()
                and (not self.auth_key or bool(images))
            )
            model_name = (
                DEFAULT_VISION_MODEL if use_cloud_ru else DEFAULT_SBER_VISION_MODEL
            )
            used_provider_model = model_name
        else:
            model_name = model_name.strip()
            kind = classify_model_provider(model_name)
            if kind == "invalid":
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_model_format",
                    translation_placeholders={"model": model_name},
                )
            if kind == "cloud_ru":
                if not self.cloud_ru_api_key:
                    if self.auth_key and self.auto_fallback:
                        use_cloud_ru = False
                        model_name = DEFAULT_SBER_VISION_MODEL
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
                        model_name = DEFAULT_SBER_VISION_MODEL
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
                        use_cloud_ru = True
                        model_name = DEFAULT_VISION_MODEL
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
            used_provider_model = model_name

        try:
            if use_cloud_ru:
                try:
                    raw_content, finish_reason = await self._async_evaluate_cloud_ru(
                        task, model_name, temperature, max_tokens, images, user_text
                    )
                except HomeAssistantError as cloud_err:
                    err_s = str(cloud_err)
                    if "402" in err_s or "Not enough money" in err_s:
                        self.mark_cloud_ru_exhausted()
                    if not (self.auth_key and self.auto_fallback):
                        raise
                    _LOGGER.warning(
                        "Cloud.ru Evaluate failed (%s); auto_fallback enabled, switching to Sber Studio (%s)",
                        cloud_err,
                        DEFAULT_SBER_VISION_MODEL,
                    )
                    used_provider_model = DEFAULT_SBER_VISION_MODEL
                    raw_content, finish_reason = await self._async_evaluate_sber(
                        task,
                        used_provider_model,
                        temperature,
                        max_tokens,
                        images,
                        user_text,
                    )
            else:
                try:
                    raw_content, finish_reason = await self._async_evaluate_sber(
                        task, model_name, temperature, max_tokens, images, user_text
                    )
                except HomeAssistantError as sber_err:
                    if (
                        not (self.cloud_ru_api_key and self.auto_fallback)
                        or self.is_cloud_ru_exhausted()
                    ):
                        raise
                    _LOGGER.warning(
                        "Sber Studio Evaluate failed (%s); auto_fallback enabled, switching to Cloud.ru",
                        sber_err,
                    )
                    used_provider_model = DEFAULT_VISION_MODEL
                    raw_content, finish_reason = await self._async_evaluate_cloud_ru(
                        task,
                        used_provider_model,
                        temperature,
                        max_tokens,
                        images,
                        user_text,
                    )
        except HomeAssistantError:
            raise
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="connection_error",
                translation_placeholders={"details": str(err)},
            ) from err

        try:
            answers = parse_and_validate_evaluation_answers(
                raw_content, task.questions
            )
        except (JSONDecodeError, ValueError, TypeError, KeyError) as err:
            detail_msg = (
                "finish_reason=length (increase max_tokens)"
                if finish_reason == "length" and not raw_content.strip()
                else str(err)[:160]
            )
            _LOGGER.error(
                "Invalid evaluation response (finish_reason=%s): %s. Raw: %s",
                finish_reason,
                err,
                raw_content[:300],
            )
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="invalid_evaluation_response",
                translation_placeholders={"details": detail_msg},
            ) from err

        _LOGGER.debug(
            "GigaChat Evaluate [%s] observation=%s",
            used_provider_model,
            extract_evaluation_observation(raw_content)[:240],
        )
        return ai_task.EvaluationTaskResult(answers=answers)





