"""Standalone validation and logic tests for Sber GigaChat AI (runs without full HA core installed)."""

from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path
import struct
import sys
import types
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMP_DIR = ROOT / "custom_components" / "gigachat_generative_ai_conversation"


def _flatten_keys(obj: dict, prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for k, v in obj.items():
        full = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict):
            keys.update(_flatten_keys(v, full))
        else:
            keys.add(full)
    return keys


class TestRepositoryStandards(unittest.TestCase):
    """Verify manifests, translations parity, icons, PNG privacy, and AST cleanliness."""

    def test_manifest_and_hacs_json(self) -> None:
        manifest = json.loads((COMP_DIR / "manifest.json").read_text(encoding="utf-8"))
        keys = list(manifest.keys())
        self.assertEqual(keys[:2], ["domain", "name"])
        self.assertEqual(keys[2:], sorted(keys[2:]), "manifest.json keys after domain/name must be sorted")
        self.assertEqual(manifest["domain"], "gigachat_generative_ai_conversation")
        self.assertEqual(
            manifest["categories"],
            ["ai_voice.ai_models", "ai_voice.speech", "ai_voice.voice_assistants"],
        )
        self.assertEqual(manifest["connectivity"], ["cloud"])
        self.assertNotIn("ffmpeg", manifest.get("after_dependencies", []))
        self.assertNotIn("quality_scale", manifest)

        hacs = json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))
        self.assertTrue(hacs["zip_release"])
        self.assertEqual(hacs["filename"], "gigachat_generative_ai_conversation.zip")
        self.assertEqual(hacs["homeassistant"], "2025.8.0")
        self.assertNotIn("country", hacs)

    def test_translations_100_percent_parity(self) -> None:
        import re

        key_re = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
        strings = json.loads((COMP_DIR / "strings.json").read_text(encoding="utf-8"))
        en = json.loads((COMP_DIR / "translations" / "en.json").read_text(encoding="utf-8"))
        ru = json.loads((COMP_DIR / "translations" / "ru.json").read_text(encoding="utf-8"))

        s_keys = _flatten_keys(strings)
        en_keys = _flatten_keys(en)
        ru_keys = _flatten_keys(ru)

        self.assertEqual(s_keys, en_keys, f"strings vs en mismatch: {s_keys ^ en_keys}")
        self.assertEqual(s_keys, ru_keys, f"strings vs ru mismatch: {s_keys ^ ru_keys}")
        self.assertGreater(len(s_keys), 100)
        for full_k in s_keys:
            for part in full_k.split("."):
                self.assertRegex(part, key_re, f"Invalid hassfest translation key segment '{part}' in '{full_k}'")

        def _check_no_angle_brackets(obj: object, path: str = "") -> None:
            if isinstance(obj, dict):
                for k, v in obj.items():
                    _check_no_angle_brackets(v, f"{path}.{k}" if path else str(k))
            elif isinstance(obj, str):
                self.assertIsNone(
                    re.search(r"<[a-zA-Z_/][^>]*>", obj),
                    f"HTML-like angle brackets found at '{path}': {obj}",
                )
                self.assertIsNone(
                    re.search(r"https?://", obj, flags=re.IGNORECASE),
                    f"Direct URL found in translation at '{path}': {obj}",
                )
                self.assertIsNone(
                    re.search(r"'\{[a-zA-Z0-9_]+\}'", obj),
                    f"Single-quoted placeholder forbidden by hassfest at '{path}': {obj}",
                )

        for label, doc in (("strings", strings), ("en", en), ("ru", ru)):
            _check_no_angle_brackets(doc, label)

    def test_brand_icons_and_icons_json(self) -> None:
        self.assertFalse((COMP_DIR / "icon.png").exists(), "Duplicate icon.png in component root")
        self.assertFalse((COMP_DIR / "icon@2x.png").exists(), "Duplicate icon@2x.png in component root")
        brand_dir = COMP_DIR / "brand"
        for name, lo, hi in (
            ("icon.png", 128, 256),
            ("icon@2x.png", 256, 512),
            ("logo.png", 128, 256),
            ("logo@2x.png", 256, 512),
        ):
            p = brand_dir / name
            self.assertTrue(p.exists(), f"Missing {p}")
            raw = p.read_bytes()
            w, h = struct.unpack(">II", raw[16:24])
            shortest = min(w, h)
            self.assertTrue(lo <= shortest <= hi, f"{name} shortest side {shortest} not in [{lo}, {hi}]")
        self.assertNotEqual((brand_dir / "icon.png").read_bytes(), (brand_dir / "icon@2x.png").read_bytes())
        self.assertNotEqual((brand_dir / "logo.png").read_bytes(), (brand_dir / "logo@2x.png").read_bytes())
        icons = json.loads((COMP_DIR / "icons.json").read_text(encoding="utf-8"))
        self.assertIn("tokens_used", icons["entity"]["sensor"])
        self.assertNotIn("rag_queries", icons["entity"]["sensor"])

    def test_no_png_exif_or_text_metadata(self) -> None:
        for png_path in list((ROOT / "images").glob("*.png")) + list(COMP_DIR.rglob("*.png")):
            raw = png_path.read_bytes()
            self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
            pos = 8
            forbidden: list[str] = []
            while pos + 8 <= len(raw):
                length, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
                ct = ctype.decode("latin1")
                if ct in ("eXIf", "tEXt", "iTXt", "zTXt"):
                    forbidden.append(ct)
                pos += 12 + length
            self.assertEqual(forbidden, [], f"{png_path} contains metadata chunks: {forbidden}")

    def test_ast_no_if_true_no_assert_no_subprocess_no_hass_data(self) -> None:
        for py_path in sorted(COMP_DIR.glob("*.py")):
            src = py_path.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.If) and isinstance(node.test, ast.Constant) and node.test.value is True:
                    self.fail(f"Found 'if True:' in {py_path.name}:{node.lineno}")
                if isinstance(node, ast.Assert):
                    self.fail(f"Found 'assert' in {py_path.name}:{node.lineno}")
            self.assertNotIn("subprocess", src, f"Found subprocess in {py_path.name}")
            self.assertNotIn("hass.data", src, f"Found legacy hass.data in {py_path.name}")


def _install_ha_stubs_if_needed() -> None:
    if importlib.util.find_spec("homeassistant") is not None:
        return

    def _mk(name: str, **attrs: object) -> types.ModuleType:
        m = types.ModuleType(name)
        for k, v in attrs.items():
            setattr(m, k, v)
        sys.modules[name] = m
        return m

    class HomeAssistantError(Exception):
        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(*args)
            self.kwargs = kwargs

    _mk("homeassistant")
    _mk(
        "homeassistant.const",
        CONF_LLM_HASS_API="llm_hass_api",
        CONF_PROMPT="prompt",
        CONF_NAME="name",
        MATCH_ALL="*",
        Platform=types.SimpleNamespace(
            CONVERSATION="conversation", STT="stt", TTS="tts", AI_TASK="ai_task", SENSOR="sensor"
        ),
        EntityCategory=types.SimpleNamespace(DIAGNOSTIC="diagnostic"),
    )
    class _StubConfigFlow:
        def __init_subclass__(cls, **kwargs: object) -> None:
            super().__init_subclass__()

    _mk("homeassistant.core", HomeAssistant=object, callback=lambda f: f)
    _mk("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
    _mk(
        "homeassistant.config_entries",
        ConfigEntry=object,
        ConfigEntryState=types.SimpleNamespace(LOADED="loaded"),
        ConfigFlow=_StubConfigFlow,
        ConfigFlowResult=dict,
        ConfigSubentry=object,
        ConfigSubentryFlow=type("ConfigSubentryFlow", (), {}),
        SubentryFlowResult=dict,
    )
    ha_llm = _mk(
        "homeassistant.helpers.llm",
        LLM_API_ASSIST="assist",
        selector_serializer=lambda x: x,
        Tool=type("Tool", (), {}),
        API=type("API", (), {"__init__": lambda self, **kw: self.__dict__.update(kw)}),
        APIInstance=lambda **kw: types.SimpleNamespace(**kw),
        LLMContext=type("LLMContext", (), {}),
        ToolInput=lambda **kw: types.SimpleNamespace(**kw),
        async_get_apis=lambda hass: getattr(hass, "_apis", []),
        async_register_api=lambda hass, api: (lambda: None),
    )
    ha_cv = _mk(
        "homeassistant.helpers.config_validation",
        string=str,
        config_entry_only_config_schema=lambda d: {},
    )
    ha_dr = _mk(
        "homeassistant.helpers.device_registry",
        DeviceEntryType=types.SimpleNamespace(SERVICE="service"),
        DeviceInfo=lambda **kw: kw,
    )
    ha_er = _mk("homeassistant.helpers.entity_registry")
    _mk(
        "homeassistant.helpers",
        llm=ha_llm,
        config_validation=ha_cv,
        device_registry=ha_dr,
        entity_registry=ha_er,
    )
    _mk("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda *a, **k: None)
    _mk(
        "homeassistant.helpers.dispatcher",
        async_dispatcher_send=lambda *a, **k: None,
        async_dispatcher_connect=lambda *a, **k: (lambda: None),
    )
    _mk("homeassistant.helpers.entity", Entity=type("Entity", (), {}))
    _mk("homeassistant.helpers.entity_platform", AddConfigEntryEntitiesCallback=object)
    _mk("homeassistant.helpers.json", json_dumps=json.dumps)
    _mk(
        "homeassistant.helpers.selector",
        BooleanSelector=lambda cfg=None: types.SimpleNamespace(config=cfg),
        NumberSelector=lambda cfg=None: types.SimpleNamespace(config=cfg),
        NumberSelectorConfig=lambda **kw: dict(kw),
        NumberSelectorMode=types.SimpleNamespace(SLIDER="slider", BOX="box"),
        SelectOptionDict=lambda **kw: dict(kw),
        SelectSelector=lambda cfg=None: types.SimpleNamespace(config=cfg),
        SelectSelectorConfig=lambda **kw: dict(kw),
        SelectSelectorMode=types.SimpleNamespace(DROPDOWN="dropdown", LIST="list", BOX="box"),
        TemplateSelector=lambda cfg=None: types.SimpleNamespace(config=cfg),
        TextSelector=lambda cfg=None: types.SimpleNamespace(config=cfg),
        TextSelectorConfig=lambda **kw: dict(kw),
        TextSelectorType=types.SimpleNamespace(PASSWORD="password", TEXT="text"),
    )
    _mk("homeassistant.util")
    _mk("homeassistant.util.json", json_loads=json.loads)

    ha_conv = _mk(
        "homeassistant.components.conversation",
        ConversationEntity=type("ConversationEntity", (), {}),
        AbstractConversationAgent=type("AbstractConversationAgent", (), {}),
        ConversationEntityFeature=types.SimpleNamespace(CONTROL=1),
        ConverseError=Exception,
        Content=type("Content", (), {}),
        SystemContent=type(
            "SystemContent",
            (),
            {"__init__": lambda self, content="": setattr(self, "content", content)},
        ),
        UserContent=type(
            "UserContent",
            (),
            {"__init__": lambda self, content="": setattr(self, "content", content)},
        ),
        AssistantContent=type(
            "AssistantContent",
            (),
            {
                "__init__": lambda self, agent_id="", content=None, tool_calls=None: (
                    setattr(self, "agent_id", agent_id),
                    setattr(self, "content", content),
                    setattr(self, "tool_calls", tool_calls),
                )[-1]
            },
        ),
        ToolResultContent=type(
            "ToolResultContent",
            (),
            {
                "__init__": lambda self, agent_id="", tool_call_id="", tool_name="", result=None: (
                    setattr(self, "agent_id", agent_id),
                    setattr(self, "tool_call_id", tool_call_id),
                    setattr(self, "tool_name", tool_name),
                    setattr(self, "result", result),
                )[-1]
            },
        ),
        ChatLog=type("ChatLog", (), {}),
        ConversationInput=type("ConversationInput", (), {}),
        ConversationResult=type("ConversationResult", (), {}),
    )
    import enum

    class _AITaskEntityFeature(enum.IntFlag):
        GENERATE_DATA = 1
        GENERATE_IMAGE = 2
        SUPPORT_ATTACHMENTS = 4
        EVALUATE = 8

    ha_ai = _mk(
        "homeassistant.components.ai_task",
        AITaskEntity=type("AITaskEntity", (), {}),
        AITaskEntityFeature=_AITaskEntityFeature,
        EvaluationTask=type("EvaluationTask", (), {}),
        GenDataTask=type("GenDataTask", (), {}),
        GenDataTaskResult=type("GenDataTaskResult", (), {}),
        GenImageTask=type("GenImageTask", (), {}),
        GenImageTaskResult=type("GenImageTaskResult", (), {}),
        EvaluationTaskResult=lambda **kw: kw,
    )
    stub_ns = types.SimpleNamespace(
        WAV="wav", OGG="ogg", PCM="pcm", OPUS="opus", BITRATE_16=16,
        SAMPLERATE_8000=8000, SAMPLERATE_16000=16000, SAMPLERATE_48000=48000,
        CHANNEL_MONO=1, ERROR="error", SUCCESS="success",
    )
    _mk(
        "homeassistant.components.stt",
        AudioBitRates=stub_ns, AudioChannels=stub_ns, AudioCodecs=stub_ns,
        AudioFormats=stub_ns, AudioSampleRates=stub_ns, SpeechMetadata=stub_ns,
        SpeechResult=stub_ns, SpeechResultState=stub_ns,
        SpeechToTextEntity=type("SpeechToTextEntity", (), {}),
    )
    _mk(
        "homeassistant.components.tts",
        ATTR_VOICE="voice",
        TextToSpeechEntity=type("TextToSpeechEntity", (), {}),
        TtsAudioType=tuple,
        Voice=lambda vid, vname: types.SimpleNamespace(voice_id=vid, name=vname),
    )
    _mk("homeassistant.components", conversation=ha_conv, ai_task=ha_ai)

    if importlib.util.find_spec("aiohttp") is None:
        _mk("aiohttp", ClientError=Exception, ClientTimeout=lambda **kw: kw)
    if importlib.util.find_spec("voluptuous") is None:
        class _Undefined:
            pass

        _undef = _Undefined()

        class _VolMarker:
            def __init__(
                self, key: object, default: object = _undef, description: object = None
            ) -> None:
                self.schema = key
                self.default = default
                self.description = description

            def __hash__(self) -> int:
                return hash(self.schema)

            def __eq__(self, other: object) -> bool:
                return isinstance(other, _VolMarker) and self.schema == other.schema

        _mk(
            "voluptuous",
            UNDEFINED=_undef,
            Schema=lambda x: x,
            Required=lambda k, **kw: _VolMarker(k, **kw),
            Optional=lambda k, **kw: _VolMarker(k, **kw),
        )


_install_ha_stubs_if_needed()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from custom_components.gigachat_generative_ai_conversation import (  # noqa: E402
    GigaChatRuntimeData,
    config_flow as gc_config_flow,
)
from custom_components.gigachat_generative_ai_conversation.config_flow import (  # noqa: E402
    _async_validate_credentials,
    _build_main_credentials_schema,
    _gigachat_config_option_schema,
    _validate_selected_chat_model,
)
from custom_components.gigachat_generative_ai_conversation.const import (  # noqa: E402
    DEFAULT_PROMPT,
    DEFAULT_STT_LANGUAGE,
    GIGACHAT_BASE_URL,
    GIGACHAT_LEGACY_BASE_URL,
    GIGACHAT_USER_AGENT,
    STT_LANGUAGES,
    STT_SUPPORTED_LANGUAGES,
    get_recommended_model,
)
from custom_components.gigachat_generative_ai_conversation.conversation import (  # noqa: E402
    GigaChatConversationEntity,
)
from custom_components.gigachat_generative_ai_conversation.entity import (  # noqa: E402
    _build_gigachat_messages,
    _build_openai_messages,
    _format_tool,
)
from custom_components.gigachat_generative_ai_conversation.helpers import (  # noqa: E402
    MAX_API_TOOL_NAME_LENGTH,
    build_evaluation_json_schema,
    build_sber_eval_messages,
    build_smart_home_system_addon,
    build_tool_name_maps,
    classify_model_provider,
    clean_auth_key,
    estimate_gigachat_cost_rub,
    extract_evaluation_observation,
    is_cloud_ru_vision_model,
    normalize_gigachat_json_schema,
    normalize_image_bytes,
    parse_and_validate_evaluation_answers,
    resolve_declared_tool_name,
    resolve_tool_name_to_ha,
    resolve_tool_name_to_wire,
    sanitize_api_tool_name,
)
from custom_components.gigachat_generative_ai_conversation.stt import (  # noqa: E402
    SaluteSpeechSTTEntity,
    _ensure_wav_header,
)
from custom_components.gigachat_generative_ai_conversation.tts import (  # noqa: E402
    SaluteSpeechTTSEntity,
)


class TestCoreLogic(unittest.TestCase):
    """Test helper logic, evaluation parser, schema normalization, and 4K image downscaling."""

    def test_clean_auth_key(self) -> None:
        self.assertEqual(clean_auth_key("  Bearer abc123  "), "abc123")
        self.assertEqual(clean_auth_key("Basic xyz=="), "xyz==")
        self.assertEqual(
            get_recommended_model({"auth_key": "sber_key"}, "ai_task_evaluate"),
            "GigaChat-2-Max",
        )
        self.assertEqual(
            get_recommended_model({"cloud_ru_api_key": "cloud_key"}, "ai_task_evaluate"),
            "Qwen/Qwen3.6-35B-A3B",
        )

    def test_normalize_4k_image_downscale(self) -> None:
        from io import BytesIO

        if importlib.util.find_spec("PIL") is not None:
            from PIL import Image

            buf = BytesIO()
            Image.new("RGB", (3840, 2160), color=(30, 80, 140)).save(buf, format="JPEG", quality=95)
            out_bytes, mime, fname = normalize_image_bytes(
                buf.getvalue(), "image/jpeg", "camera_4k.jpg"
            )
            self.assertEqual(mime, "image/jpeg")
            self.assertEqual(fname, "camera_4k.jpg")
            with Image.open(BytesIO(out_bytes)) as resized:
                self.assertLessEqual(max(resized.size), 1920)
        else:
            calls: list[tuple[int, int]] = []

            class _FakeImg:
                size = (3840, 2160)

                def __enter__(self) -> _FakeImg:
                    return self

                def __exit__(self, *args: object) -> None:
                    return None

                def convert(self, mode: str) -> _FakeImg:
                    return self

                def thumbnail(self, dim: tuple[int, int], resample: object) -> None:
                    calls.append(dim)

                def save(self, out: BytesIO, **kwargs: object) -> None:
                    out.write(b"\xff\xd8\xff\xe0resized_jpeg")

            fake_pil = types.ModuleType("PIL")
            fake_img_mod = types.ModuleType("PIL.Image")
            fake_img_mod.open = lambda _: _FakeImg()  # type: ignore[attr-defined]
            fake_img_mod.Resampling = types.SimpleNamespace(LANCZOS=1)  # type: ignore[attr-defined]
            fake_pil.Image = fake_img_mod  # type: ignore[attr-defined]
            sys.modules["PIL"] = fake_pil
            sys.modules["PIL.Image"] = fake_img_mod
            try:
                out_bytes, mime, fname = normalize_image_bytes(
                    b"\xff\xd8\xff\xe0raw4k", "image/jpeg", "camera_4k.jpg"
                )
            finally:
                sys.modules.pop("PIL.Image", None)
                sys.modules.pop("PIL", None)
            self.assertEqual(calls, [(1920, 1920)])
            self.assertEqual(mime, "image/jpeg")
            self.assertEqual(fname, "camera_4k.jpg")
            self.assertTrue(out_bytes.startswith(b"\xff\xd8\xff"))

    def test_normalize_gigachat_json_schema(self) -> None:
        raw = {
            "anyOf": [{"type": "null"}, {"type": "array", "items": {"type": "string"}}],
            "additionalProperties": False,
        }
        norm = normalize_gigachat_json_schema(raw)
        self.assertEqual(norm["type"], "array")
        self.assertEqual(norm["items"], {"type": "string"})
        self.assertNotIn("additionalProperties", norm)

    def test_evaluation_answers_parser_includes_computed_score(self) -> None:
        questions = {
            "q_door": {"type": "noul", "instructions": "Is the door open?"},
            "q_mode": {
                "type": "choice",
                "instructions": "Weather?",
                "criteria": {"rain": "Raining", "clear": "Clear sky"},
            },
            "q_risk": {
                "type": "score",
                "instructions": "Risk?",
                "criteria": ["low", "medium", "high"],
            },
        }
        schema = build_evaluation_json_schema(questions)
        self.assertIn("observation", schema["properties"])
        raw_reply = """<think>Checking frame...</think>
```json
{
  "observation": "Clear sky, door closed.",
  "answers": {
    "q_door": {"noul": 0.05},
    "q_mode": {"choice": "clear", "probabilities": {"rain": 0.1, "clear": 0.9}},
    "q_risk": {"probabilities": [0.8, 0.15, 0.05]}
  }
}
```"""
        parsed = parse_and_validate_evaluation_answers(raw_reply, questions)
        door = parsed["q_door"]
        mode = parsed["q_mode"]
        risk = parsed["q_risk"]
        door_val = door["noul"] if isinstance(door, dict) else door.noul
        mode_choice = mode["choice"] if isinstance(mode, dict) else mode.choice
        mode_probs = mode["probabilities"] if isinstance(mode, dict) else mode.probabilities
        risk_score = risk["score"] if isinstance(risk, dict) else risk.score
        risk_probs = risk["probabilities"] if isinstance(risk, dict) else risk.probabilities
        self.assertAlmostEqual(door_val, 0.05)
        self.assertEqual(mode_choice, "clear")
        self.assertAlmostEqual(sum(mode_probs.values()), 1.0)
        self.assertEqual(len(risk_probs), 3)
        self.assertAlmostEqual(risk_score, 0.25)
        self.assertEqual(
            extract_evaluation_observation(raw_reply),
            "Clear sky, door closed.",
        )

    def test_sber_eval_messages_folds_prompt_into_user_for_vision(self) -> None:
        with_img = build_sber_eval_messages("SYS_RULES", "USER_Q", ["file-uuid-1"])
        self.assertEqual(len(with_img), 1)
        self.assertEqual(with_img[0]["role"], "user")
        self.assertEqual(with_img[0]["attachments"], ["file-uuid-1"])
        self.assertIn("SYS_RULES", with_img[0]["content"])
        self.assertIn("USER_Q", with_img[0]["content"])

        no_img = build_sber_eval_messages("SYS_RULES", "USER_Q", [])
        self.assertEqual(len(no_img), 2)
        self.assertEqual([m["role"] for m in no_img], ["system", "user"])

    def test_wav_header_wrapping(self) -> None:
        pcm = b"\x00\x01" * 160
        wav = _ensure_wav_header(pcm, 16000)
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertEqual(len(wav), 44 + len(pcm))
        self.assertEqual(_ensure_wav_header(wav, 16000), wav)

    def test_tts_entity_sets_explicit_engine_name(self) -> None:
        sub = types.SimpleNamespace(
            subentry_id="sub_tts_1",
            subentry_type="tts",
            title="SaluteSpeech TTS",
            data={},
        )
        entry = types.SimpleNamespace(
            data={"cloud_ru_api_key": "test_cloud_key"},
            subentries={"sub_tts_1": sub},
            runtime_data=types.SimpleNamespace(tokens={}, sber_balance={}),
        )
        tts_entity = SaluteSpeechTTSEntity(entry, sub)
        self.assertFalse(tts_entity._attr_has_entity_name)
        self.assertEqual(tts_entity._attr_name, "SaluteSpeech TTS")

    def test_conversation_llm_hass_api_uses_checkbox_list_mode(self) -> None:
        hass = types.SimpleNamespace(
            _apis=[
                types.SimpleNamespace(id=f"mcp_tool_{idx}", name=f"MCP Tool {idx}")
                for idx in range(7)
            ]
        )
        schema = _gigachat_config_option_schema(
            hass,
            is_new=False,
            subentry_type="conversation",
            options={"llm_hass_api": ["mcp_tool_0", "mcp_tool_2"]},
            entry_data={"cloud_ru_api_key": "test_cloud_key"},
        )
        llm_key = next(
            k for k in schema if getattr(k, "schema", k) == "llm_hass_api"
        )
        selector = schema[llm_key]
        self.assertTrue(selector.config["multiple"])
        self.assertEqual(selector.config["mode"], "list")
        self.assertEqual(len(selector.config["options"]), 7)
        self.assertEqual(
            llm_key.description,
            {"suggested_value": ["mcp_tool_0", "mcp_tool_2"]},
        )
        self.assertEqual(
            type(llm_key.default).__name__.lower().lstrip("_"),
            "undefined",
        )


class TestVoiceSatelliteAdminFilter(unittest.IsolatedAsyncioTestCase):
    """Verify admin-only LLM APIs (`homeassistant`, `ha_mcp_tools`) are skipped on voice satellites."""

    def _make_agent(self, is_admin_user: bool) -> tuple[GigaChatConversationEntity, object]:
        sub = types.SimpleNamespace(
            subentry_id="sub_conv_1",
            subentry_type="conversation",
            title="GigaChat Conversation",
            data={"llm_hass_api": ["assist", "homeassistant", "plex_smart"]},
        )
        entry = types.SimpleNamespace(
            data={"auth_key": "dGVzdF9jbGllbnRfaWRfMTIzNDU6dGVzdF9zZWNyZXRfMTIzNDU="},
            subentries={"sub_conv_1": sub},
            runtime_data=types.SimpleNamespace(tokens={}, sber_balance={}, iam_tokens={}),
        )
        agent = GigaChatConversationEntity(entry, sub)

        async def _get_user(uid: str) -> object:
            return types.SimpleNamespace(is_admin=is_admin_user)

        hass = types.SimpleNamespace(
            _apis=[
                types.SimpleNamespace(id="assist", requires_admin=False),
                types.SimpleNamespace(id="homeassistant", requires_admin=True),
                types.SimpleNamespace(id="plex_smart", requires_admin=False),
            ],
            auth=types.SimpleNamespace(async_get_user=_get_user),
        )
        agent.hass = hass
        return agent, hass

    async def test_satellite_without_user_id_drops_homeassistant_admin_api(self) -> None:
        agent, _ = self._make_agent(is_admin_user=False)
        satellite_ctx = types.SimpleNamespace(context=types.SimpleNamespace(user_id=None))
        filtered = await agent._async_filter_llm_apis_for_context(
            ["assist", "homeassistant", "plex_smart"], satellite_ctx
        )
        self.assertEqual(filtered, ["assist", "plex_smart"])

    async def test_browser_admin_keeps_all_selected_apis(self) -> None:
        agent, _ = self._make_agent(is_admin_user=True)
        admin_ctx = types.SimpleNamespace(context=types.SimpleNamespace(user_id="admin_1"))
        filtered = await agent._async_filter_llm_apis_for_context(
            ["assist", "homeassistant", "plex_smart"], admin_ctx
        )
        self.assertEqual(filtered, ["assist", "homeassistant", "plex_smart"])


class TestV132Regressions(unittest.IsolatedAsyncioTestCase):
    """Regression suite for Issue #7: checkbox visibility, Cloud.ru tool_call_id, HA 2026.12 prefixes, and catalog."""

    def test_openai_tool_messages_omit_name_and_preserve_sber_function_name(self) -> None:
        from homeassistant.components import conversation

        tc = types.SimpleNamespace(
            id="call_1",
            tool_name="homeassistant__GetLiveContext",
            tool_args={},
        )
        tr = conversation.ToolResultContent(
            agent_id="conversation.gigachat",
            tool_call_id="call_1",
            tool_name="homeassistant__GetLiveContext",
            result=types.SimpleNamespace(data={"temp": "21.5"}, error=False),
        )
        contents = [
            conversation.SystemContent("Sys"),
            conversation.UserContent("Какая температура?"),
            conversation.AssistantContent("conversation.gigachat", "", [tc]),
            tr,
        ]

        openai_msgs = _build_openai_messages(
            contents,
            has_tools=True,
            declared_tool_names=["homeassistant__GetLiveContext"],
        )
        tool_msg = next(m for m in openai_msgs if m["role"] == "tool")
        self.assertEqual(tool_msg["tool_call_id"], "call_1")
        self.assertNotIn("name", tool_msg)

        sber_msgs = _build_gigachat_messages(
            contents,
            has_tools=True,
            declared_tool_names=["homeassistant__GetLiveContext"],
        )
        fn_msg = next(m for m in sber_msgs if m["role"] == "function")
        self.assertEqual(fn_msg["name"], "homeassistant__GetLiveContext")

    def test_tool_name_prefix_normalization_and_history_sanitization(self) -> None:
        from homeassistant.components import conversation

        declared = [
            "homeassistant__GetLiveContext",
            "intent__HassTurnOn",
            "media_player__HassMediaUnpause",
        ]
        self.assertEqual(
            resolve_declared_tool_name("HassTurnOn", declared),
            "intent__HassTurnOn",
        )
        self.assertEqual(
            resolve_declared_tool_name("GetLiveContext", declared),
            "homeassistant__GetLiveContext",
        )
        self.assertEqual(
            resolve_declared_tool_name("HassMediaPlay", declared),
            "media_player__HassMediaUnpause",
        )
        self.assertIsNone(resolve_declared_tool_name("FakeUndeclaredTool", declared))

        addon = build_smart_home_system_addon(declared)
        self.assertIn("homeassistant__GetLiveContext", addon)
        self.assertIn("intent__HassTurnOn", addon)
        self.assertIn("media_player__HassMediaUnpause", addon)

        bad_tc = types.SimpleNamespace(
            id="call_bad", tool_name="FakeUndeclaredTool", tool_args={}
        )
        good_tc = types.SimpleNamespace(
            id="call_ok", tool_name="HassTurnOn", tool_args={"name": "Kitchen"}
        )
        contents = [
            conversation.UserContent("Включи свет"),
            conversation.AssistantContent("ag", "", [bad_tc, good_tc]),
            conversation.ToolResultContent(
                "ag", "call_bad", "FakeUndeclaredTool", types.SimpleNamespace(data={}, error=True)
            ),
            conversation.ToolResultContent(
                "ag", "call_ok", "HassTurnOn", types.SimpleNamespace(data={"ok": True}, error=False)
            ),
        ]
        openai_msgs = _build_openai_messages(
            contents, has_tools=True, declared_tool_names=declared
        )
        asst_msg = next(m for m in openai_msgs if m["role"] == "assistant")
        self.assertEqual(len(asst_msg["tool_calls"]), 1)
        self.assertEqual(
            asst_msg["tool_calls"][0]["function"]["name"],
            "intent__HassTurnOn",
        )
        tool_msgs = [m for m in openai_msgs if m["role"] == "tool"]
        self.assertEqual(len(tool_msgs), 1)
        self.assertEqual(tool_msgs[0]["tool_call_id"], "call_ok")

    def test_recommended_checkbox_and_client_side_visibility(self) -> None:
        hass = types.SimpleNamespace(_apis=[])
        main_schema = _build_main_credentials_schema({}, include_name=True)
        main_dict = getattr(main_schema, "schema", main_schema)
        verify_key = next(
            k for k in main_dict if getattr(k, "schema", k) == "verify_ssl"
        )
        self.assertIs(main_dict[verify_key], bool)

        class _StubProbatioOpt:
            def __init__(self, key: str, **kwargs: object) -> None:
                self.schema = key
                self.default = kwargs.get("default")
                self.description = kwargs.get("description")
                self.visible = kwargs.get("visible")

            def __hash__(self) -> int:
                return hash(self.schema)

            def __eq__(self, other: object) -> bool:
                return isinstance(other, _StubProbatioOpt) and self.schema == other.schema

        orig_flag = gc_config_flow._HAS_FIELD_VISIBILITY
        orig_def = gc_config_flow._data_entry_flow
        orig_prob = gc_config_flow.probatio
        try:
            gc_config_flow._HAS_FIELD_VISIBILITY = True
            gc_config_flow._data_entry_flow = types.SimpleNamespace(
                Optional=_StubProbatioOpt
            )
            gc_config_flow.probatio = types.SimpleNamespace(
                Required=_StubProbatioOpt,
                Schema=lambda s: s,
            )
            for stype, model_field in (
                ("conversation", "chat_model"),
                ("ai_task_data", "chat_model"),
                ("ai_task_image", "image_model"),
                ("ai_task_evaluate", "chat_model"),
            ):
                schema = _gigachat_config_option_schema(
                    hass,
                    is_new=False,
                    subentry_type=stype,
                    options={"recommended": True},
                    entry_data={"cloud_ru_api_key": "cloud_secret"},
                )
                by_name = {getattr(k, "schema", k): (k, v) for k, v in schema.items()}
                self.assertIs(by_name["recommended"][1], bool)
                self.assertIs(by_name["auto_fallback"][1], bool)
                self.assertIn(model_field, by_name)
                m_marker = by_name[model_field][0]
                self.assertEqual(
                    m_marker.visible,
                    {"field": "recommended", "value": False},
                )
        finally:
            gc_config_flow._HAS_FIELD_VISIBILITY = orig_flag
            gc_config_flow._data_entry_flow = orig_def
            gc_config_flow.probatio = orig_prob

    def test_cloud_ru_catalog_includes_external_and_filters_function_calling_by_subentry(self) -> None:
        hass = types.SimpleNamespace(_apis=[])
        live_models = [
            {
                "id": "auto",
                "function_calling": None,
                "metadata": {"provider": "cloud.ru", "type": "llm", "name": "auto"},
            },
            {
                "id": "GigaChat/GigaChat-4-708B-A41",
                "function_calling": None,
                "metadata": {"provider": "cloud.ru", "type": "llm", "name": "GigaChat-4-708B"},
            },
            {
                "id": "ai-sage/GigaChat3-10B-A1.8B",
                "function_calling": True,
                "metadata": {"provider": "cloud.ru", "type": "llm", "name": "GigaChat3-10B"},
            },
            {
                "id": "qwen/qwen3.7-flash",
                "function_calling": True,
                "metadata": {"provider": "external", "type": "llm", "name": "qwen3.7-flash"},
            },
            {
                "id": "BAAI/bge-m3",
                "function_calling": None,
                "metadata": {"provider": "cloud.ru", "type": "embedder", "name": "bge-m3"},
            },
        ]
        conv_schema = _gigachat_config_option_schema(
            hass,
            is_new=False,
            subentry_type="conversation",
            options={"recommended": False},
            entry_data={"cloud_ru_api_key": "cloud_secret"},
            cloud_ru_live_models=live_models,
        )
        conv_model_sel = next(
            v for k, v in conv_schema.items() if getattr(k, "schema", k) == "chat_model"
        )
        conv_vals = [opt["value"] for opt in conv_model_sel.config["options"]]
        self.assertIn("ai-sage/GigaChat3-10B-A1.8B", conv_vals)
        self.assertIn("qwen/qwen3.7-flash", conv_vals)
        self.assertNotIn("GigaChat/GigaChat-4-708B-A41", conv_vals)
        self.assertNotIn("auto", conv_vals)
        self.assertNotIn("BAAI/bge-m3", conv_vals)

        task_schema = _gigachat_config_option_schema(
            hass,
            is_new=False,
            subentry_type="ai_task_data",
            options={"recommended": False},
            entry_data={"cloud_ru_api_key": "cloud_secret"},
            cloud_ru_live_models=live_models,
        )
        task_model_sel = next(
            v for k, v in task_schema.items() if getattr(k, "schema", k) == "chat_model"
        )
        task_vals = [opt["value"] for opt in task_model_sel.config["options"]]
        self.assertIn("GigaChat/GigaChat-4-708B-A41", task_vals)
        self.assertIn("auto", task_vals)
        self.assertIn("qwen/qwen3.7-flash", task_vals)
        self.assertNotIn("BAAI/bge-m3", task_vals)

    def test_new_model_cost_estimates_and_vision_detection(self) -> None:
        self.assertAlmostEqual(
            estimate_gigachat_cost_rub("qwen/qwen3.7-flash", 2000, 1000, 1000),
            (1000 * 5.34 + 1000 * 23.14) / 1_000_000.0,
        )
        self.assertEqual(
            estimate_gigachat_cost_rub("GigaChat/GigaChat-4-708B-A41", 5000, 4000, 1000),
            0.0,
        )
        self.assertAlmostEqual(
            estimate_gigachat_cost_rub(
                "vendor/custom-model",
                2000,
                1000,
                1000,
                custom_pricing={"vendor/custom-model": (10.0, 30.0)},
            ),
            40_000.0 / 1_000_000.0,
        )
        self.assertTrue(is_cloud_ru_vision_model("qwen/qwen3.7-flash"))
        self.assertTrue(is_cloud_ru_vision_model("openai/gpt-6-luna"))
        self.assertTrue(is_cloud_ru_vision_model("deepseek-ai/DeepSeek-V4.1-Flash-Latest"))
        self.assertFalse(is_cloud_ru_vision_model("openai/gpt-oss-20b"))
        self.assertFalse(is_cloud_ru_vision_model("Qwen/Qwen3-Coder-Next"))

    async def test_cloud_ru_402_ttl_and_credentials_validation_allows_402_rejects_401(self) -> None:
        rt = GigaChatRuntimeData()
        sub = types.SimpleNamespace(
            subentry_id="sub_1",
            subentry_type="conversation",
            title="GigaChat Conversation",
            data={"llm_hass_api": ["assist"]},
        )
        entry = types.SimpleNamespace(
            data={"cloud_ru_api_key": "cloud_secret"},
            subentries={"sub_1": sub},
            runtime_data=rt,
        )
        agent = GigaChatConversationEntity(entry, sub)
        self.assertFalse(agent.is_cloud_ru_exhausted())
        agent.mark_cloud_ru_exhausted()
        self.assertTrue(agent.is_cloud_ru_exhausted())
        rt.cloud_ru_exhausted_until = 1.0
        self.assertFalse(agent.is_cloud_ru_exhausted())

        class _FakeResp:
            def __init__(self, status: int) -> None:
                self.status = status

            async def __aenter__(self) -> _FakeResp:
                return self

            async def __aexit__(self, *args: object) -> None:
                return None

        calls: list[tuple[str, str]] = []

        class _FakeSession:
            def post(self, url: str, **kwargs: object) -> _FakeResp:
                calls.append(("POST", url))
                auth = (kwargs.get("headers") or {}).get("Authorization", "")  # type: ignore[union-attr]
                if "bad_key" in auth:
                    return _FakeResp(401)
                return _FakeResp(402)

        orig_get_session = gc_config_flow.async_get_clientsession
        gc_config_flow.async_get_clientsession = lambda *a, **k: _FakeSession()
        try:
            err_bad = await _async_validate_credentials(
                object(), {"cloud_ru_api_key": "bad_key"}
            )
            self.assertEqual(err_bad, "invalid_auth")

            err_402 = await _async_validate_credentials(
                object(), {"cloud_ru_api_key": "valid_zero_balance_key"}
            )
            self.assertIsNone(err_402)

            err_speech = await _async_validate_credentials(
                object(),
                {
                    "cloud_ru_api_key": "valid_zero_balance_key",
                    "speech_auth_key": "not_a_base64_sber_key",
                },
            )
            self.assertEqual(err_speech, "invalid_auth")
        finally:
            gc_config_flow.async_get_clientsession = orig_get_session

        self.assertTrue(any(u.endswith("/chat/completions") for _, u in calls))

    async def test_tts_skips_cached_unsupported_cloud_voices_and_conversation_streaming_flag(self) -> None:
        sub = types.SimpleNamespace(
            subentry_id="sub_tts_2",
            subentry_type="tts",
            title="SaluteSpeech TTS",
            data={},
        )
        entry = types.SimpleNamespace(
            data={"cloud_ru_api_key": "cloud_secret"},
            subentries={"sub_tts_2": sub},
            runtime_data=GigaChatRuntimeData(),
        )
        tts_entity = SaluteSpeechTTSEntity(entry, sub)
        self.assertFalse(GigaChatConversationEntity._attr_supports_streaming)

        tts_entity._unsupported_cloud_voices.add("Tsb-Hesitating")
        sent_voices: list[str] = []

        class _FakeWS:
            async def __aenter__(self) -> _FakeWS:
                return self

            async def __aexit__(self, *args: object) -> None:
                return None

            async def send_json(self, payload: dict) -> None:
                sent_voices.append(payload["response"]["audio"]["output"]["voice"])

            def __aiter__(self) -> _FakeWS:
                self._items = [
                    types.SimpleNamespace(type=2, data=b"\x00\x01" * 80),
                    types.SimpleNamespace(
                        type=1, data=json.dumps({"type": "response.done"})
                    ),
                ]
                return self

            async def __anext__(self) -> object:
                if not self._items:
                    raise StopAsyncIteration
                return self._items.pop(0)

        import aiohttp as _aio

        orig_bin = getattr(_aio, "WSMsgType", None)
        _aio.WSMsgType = types.SimpleNamespace(BINARY=2, TEXT=1, CLOSED=3, ERROR=4)  # type: ignore[attr-defined]
        tts_entity._get_http_session = lambda **k: types.SimpleNamespace(  # type: ignore[method-assign]
            ws_connect=lambda *a, **kw: _FakeWS()
        )
        try:
            wav = await tts_entity._async_cloud_ru_realtime_tts("Привет", "Tsb-Hesitating")
        finally:
            if orig_bin is not None:
                _aio.WSMsgType = orig_bin  # type: ignore[attr-defined]

        self.assertIsNotNone(wav)
        self.assertEqual(sent_voices, ["Bab-Freespeech"])


class TestV133Regressions(unittest.IsolatedAsyncioTestCase):
    """Regression suite for 1.3.3b1: MCP/Music Assistant tool names and Done->Готово."""

    def test_tool_name_sanitization_bijection_collisions_and_length_limit(self) -> None:
        import re

        valid_re = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
        long_mcp = "music-assistant__" + "very_long_action_name_" * 4
        ha_names = [
            "homeassistant__GetLiveContext",
            "intent__HassTurnOn",
            "music-assistant__play_media",
            "music_assistant__play_media",
            "play-media",
            "esphome-device-builder__compile.firmware",
            "1c-server__get-status",
            long_mcp,
        ]
        ha_to_wire, wire_to_ha = build_tool_name_maps(ha_names)

        self.assertEqual(ha_to_wire["homeassistant__GetLiveContext"], "homeassistant__GetLiveContext")
        self.assertEqual(ha_to_wire["intent__HassTurnOn"], "intent__HassTurnOn")
        self.assertEqual(ha_to_wire["music_assistant__play_media"], "music_assistant__play_media")
        self.assertEqual(len(ha_to_wire), len(ha_names))
        self.assertEqual(len(wire_to_ha), len(ha_names))
        self.assertNotEqual(
            ha_to_wire["music-assistant__play_media"],
            ha_to_wire["music_assistant__play_media"],
        )
        for ha_name, wire_name in ha_to_wire.items():
            self.assertRegex(wire_name, valid_re)
            self.assertLessEqual(len(wire_name), MAX_API_TOOL_NAME_LENGTH)
            self.assertEqual(wire_to_ha[wire_name], ha_name)

        self.assertEqual(sanitize_api_tool_name("music-assistant__search"), "music_assistant__search")
        self.assertEqual(sanitize_api_tool_name("1c-server__ping"), "_1c_server__ping")

    def test_stt_short_language_codes_legacy_compat_and_prompt_without_done(self) -> None:
        self.assertEqual(DEFAULT_STT_LANGUAGE, "ru")
        self.assertEqual(STT_LANGUAGES, ["ru", "en", "kk"])
        self.assertEqual(STT_SUPPORTED_LANGUAGES[0], "ru")
        self.assertIn("ru-RU", STT_SUPPORTED_LANGUAGES)

        sub = types.SimpleNamespace(
            subentry_id="sub_stt_1", subentry_type="stt", title="SaluteSpeech STT", data={"stt_language": "ru-RU"}
        )
        entry = types.SimpleNamespace(
            data={"cloud_ru_api_key": "test_cloud_key"},
            subentries={"sub_stt_1": sub},
            runtime_data=GigaChatRuntimeData(),
        )
        self.assertEqual(SaluteSpeechSTTEntity(entry, sub).supported_languages, STT_SUPPORTED_LANGUAGES)

        schema = _gigachat_config_option_schema(
            types.SimpleNamespace(_apis=[]),
            is_new=False,
            subentry_type="stt",
            options={"stt_language": "ru-RU"},
            entry_data={"cloud_ru_api_key": "test_cloud_key"},
        )
        lang_key = next(k for k in schema if getattr(k, "schema", k) == "stt_language")
        self.assertEqual(lang_key.default, "ru")
        self.assertEqual([opt["value"] for opt in schema[lang_key].config["options"]], ["ru", "en", "kk"])

        self.assertNotIn("done", DEFAULT_PROMPT.lower())
        self.assertNotIn("done", build_smart_home_system_addon(["homeassistant__GetLiveContext"]).lower())

    def test_multi_turn_history_roundtrip_cloud_ru_and_sber_studio(self) -> None:
        from homeassistant.components import conversation

        ha_names = [
            "homeassistant__GetLiveContext",
            "music-assistant__search",
            "plex-mcp__search",
            "play-media",
        ]
        ha_to_wire, wire_to_ha = build_tool_name_maps(ha_names)

        self.assertEqual(
            resolve_tool_name_to_ha("music_assistant__search", ha_to_wire, wire_to_ha),
            "music-assistant__search",
        )
        self.assertEqual(
            resolve_tool_name_to_ha("music-assistant__search", ha_to_wire, wire_to_ha),
            "music-assistant__search",
        )
        self.assertEqual(
            resolve_tool_name_to_ha("play_media", ha_to_wire, wire_to_ha),
            "play-media",
        )
        self.assertIsNone(resolve_tool_name_to_ha("nonexistent-tool", ha_to_wire, wire_to_ha))

        fake_tool = types.SimpleNamespace(
            name="music-assistant__search", description="Search", parameters={}
        )
        spec = _format_tool(fake_tool, None, wire_name=ha_to_wire["music-assistant__search"])
        self.assertEqual(spec["name"], "music_assistant__search")

        tc_plex = types.SimpleNamespace(
            id="call_plex", tool_name="plex-mcp__search", tool_args={"query": "Dune"}
        )
        tc_play = types.SimpleNamespace(
            id="call_play", tool_name="play-media", tool_args={"title": "Моя волна"}
        )
        contents = [
            conversation.SystemContent("Sys"),
            conversation.UserContent("Моя волна"),
            conversation.AssistantContent("ag", "", [tc_plex, tc_play]),
            conversation.ToolResultContent(
                "ag", "call_plex", "plex-mcp__search", types.SimpleNamespace(data={"ok": 1}, error=False)
            ),
            conversation.ToolResultContent(
                "ag", "call_play", "play-media", types.SimpleNamespace(data={"playing": True}, error=False)
            ),
        ]

        openai_msgs = _build_openai_messages(
            contents, has_tools=True, ha_to_wire=ha_to_wire, wire_to_ha=wire_to_ha
        )
        asst_openai = next(m for m in openai_msgs if m["role"] == "assistant")
        self.assertEqual(
            [tc["function"]["name"] for tc in asst_openai["tool_calls"]],
            ["plex_mcp__search", "play_media"],
        )
        self.assertEqual(
            [m["tool_call_id"] for m in openai_msgs if m["role"] == "tool"],
            ["call_plex", "call_play"],
        )

        sber_msgs = _build_gigachat_messages(
            contents, has_tools=True, ha_to_wire=ha_to_wire, wire_to_ha=wire_to_ha
        )
        self.assertEqual(
            [m["function_call"]["name"] for m in sber_msgs if m["role"] == "assistant" and "function_call" in m],
            ["plex_mcp__search", "play_media"],
        )
        self.assertEqual(
            [m["name"] for m in sber_msgs if m["role"] == "function"],
            ["plex_mcp__search", "play_media"],
        )

    async def test_sber_studio_uses_api_giga_chat_user_agent_and_retries_502(self) -> None:
        from homeassistant.components import conversation

        self.assertEqual(GIGACHAT_BASE_URL, "https://api.giga.chat/v1")
        self.assertEqual(
            GIGACHAT_LEGACY_BASE_URL,
            "https://gigachat.devices.sberbank.ru/api/v1",
        )

        sub = types.SimpleNamespace(
            subentry_id="sub_sber_502",
            subentry_type="conversation",
            title="GigaChat Conversation",
            data={"recommended": False, "chat_model": "GigaChat-2-Pro"},
        )
        entry = types.SimpleNamespace(
            data={"auth_key": "dGVzdF9jbGllbnRfaWRfMTIzNDU6dGVzdF9zZWNyZXRfMTIzNDU="},
            subentries={"sub_sber_502": sub},
            runtime_data=GigaChatRuntimeData(),
        )
        agent = GigaChatConversationEntity(entry, sub)
        agent.hass = None
        agent.entity_id = "conversation.gigachat"

        hdrs = agent._sber_headers("tok123", content_type="application/json")
        self.assertEqual(hdrs["User-Agent"], GIGACHAT_USER_AGENT)
        self.assertEqual(hdrs["Authorization"], "Bearer tok123")

        calls: list[tuple[str, str]] = []
        responses = [
            (502, "<html>502 Bad Gateway</html>"),
            (502, "<html>502 Bad Gateway</html>"),
            (
                200,
                {
                    "choices": [{"message": {"role": "assistant", "content": "Готово"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            ),
        ]

        class _FakeResp:
            def __init__(self, status: int, body: object) -> None:
                self.status = status
                self._body = body

            async def __aenter__(self) -> _FakeResp:
                return self

            async def __aexit__(self, *args: object) -> None:
                return None

            async def text(self) -> str:
                return str(self._body)

            async def json(self) -> object:
                return self._body

        class _FakeSession:
            def post(self, url: str, **kwargs: object) -> _FakeResp:
                ua = (kwargs.get("headers") or {}).get("User-Agent", "")  # type: ignore[union-attr]
                calls.append((url, ua))
                st, body = responses.pop(0)
                return _FakeResp(st, body)

        async def _fake_token(*a: object, **kw: object) -> str:
            return "tok123"

        async def _fake_balance(*a: object, **kw: object) -> dict[str, int]:
            return {}

        added: list[object] = []

        class _FakeChatLog:
            llm_api = None
            unresponded_tool_results = False
            content = [conversation.UserContent("Привет")]

            async def async_add_assistant_content(self, item: object):
                added.append(item)
                if False:
                    yield item

        import asyncio as _aio
        import custom_components.gigachat_generative_ai_conversation.entity as gc_entity

        orig_sleep = gc_entity.asyncio.sleep

        async def _no_sleep(_: float) -> None:
            return None

        agent.async_get_access_token = _fake_token  # type: ignore[method-assign]
        agent.async_get_sber_balance = _fake_balance  # type: ignore[method-assign]
        agent._get_http_session = lambda **k: _FakeSession()  # type: ignore[method-assign]
        gc_entity.asyncio.sleep = _no_sleep  # type: ignore[assignment]
        try:
            await agent._async_handle_chat_log(_FakeChatLog())  # type: ignore[arg-type]
        finally:
            gc_entity.asyncio.sleep = orig_sleep  # type: ignore[assignment]
            _ = _aio

        self.assertEqual(
            [u for u, _ in calls],
            [
                "https://api.giga.chat/v1/chat/completions",
                "https://api.giga.chat/v1/chat/completions",
                "https://gigachat.devices.sberbank.ru/api/v1/chat/completions",
            ],
        )
        self.assertTrue(all(ua == GIGACHAT_USER_AGENT for _, ua in calls))
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0].content, "Готово")  # type: ignore[attr-defined]


class TestV134NoSilentModelSubstitution(unittest.IsolatedAsyncioTestCase):
    """Regression suite for 1.3.4b1: forbid silent paid model substitution."""

    def test_classify_and_config_flow_rejects_unprefixed_cloud_model(self) -> None:
        self.assertEqual(classify_model_provider("qwen/qwen3.7-flash"), "cloud_ru")
        self.assertEqual(classify_model_provider("GigaChat/GigaChat-3-Pro"), "cloud_ru")
        self.assertEqual(classify_model_provider("GigaChat-2-Pro"), "sber_studio")
        self.assertEqual(classify_model_provider("Qwen3.7-flash"), "invalid")
        self.assertEqual(classify_model_provider("gpt-oss-20b"), "invalid")
        self.assertEqual(classify_model_provider("/broken"), "invalid")

        both_keys = {
            "cloud_ru_api_key": "cloud_secret",
            "auth_key": "dGVzdF9jbGllbnRfaWRfMTIzNDU6dGVzdF9zZWNyZXRfMTIzNDU=",
        }
        self.assertEqual(
            _validate_selected_chat_model(
                "conversation",
                {"recommended": False, "chat_model": "Qwen3.7-flash"},
                both_keys,
            ),
            "invalid_cloud_ru_model",
        )
        self.assertIsNone(
            _validate_selected_chat_model(
                "conversation",
                {"recommended": False, "chat_model": "qwen/qwen3.7-flash"},
                {"cloud_ru_api_key": "cloud_secret"},
            )
        )
        self.assertEqual(
            _validate_selected_chat_model(
                "conversation",
                {"recommended": False, "chat_model": "GigaChat-2-Pro"},
                {"cloud_ru_api_key": "cloud_secret"},
            ),
            "missing_provider_key",
        )
        self.assertEqual(
            _validate_selected_chat_model(
                "ai_task_evaluate",
                {"recommended": False, "chat_model": "qwen/qwen3.7-flash"},
                {"auth_key": "dGVzdF9jbGllbnRfaWRfMTIzNDU6dGVzdF9zZWNyZXRfMTIzNDU="},
            ),
            "missing_provider_key",
        )

    async def test_runtime_raises_honest_error_with_zero_http_calls(self) -> None:
        from homeassistant.components import conversation
        from homeassistant.exceptions import HomeAssistantError

        http_calls: list[str] = []

        class _BoomSession:
            def post(self, url: str, **kwargs: object) -> object:
                http_calls.append(url)
                raise RuntimeError(f"Unexpected HTTP request to {url}")

        class _FakeChatLog:
            llm_api = None
            unresponded_tool_results = False
            content = [conversation.UserContent("Привет")]

        sub_bad = types.SimpleNamespace(
            subentry_id="sub_bad",
            subentry_type="conversation",
            title="GigaChat Conversation",
            data={"recommended": False, "auto_fallback": False, "chat_model": "Qwen3.7-flash"},
        )
        entry_cloud = types.SimpleNamespace(
            data={"cloud_ru_api_key": "cloud_secret"},
            subentries={"sub_bad": sub_bad},
            runtime_data=GigaChatRuntimeData(),
        )
        agent_bad = GigaChatConversationEntity(entry_cloud, sub_bad)
        agent_bad.hass = None
        agent_bad.entity_id = "conversation.gigachat"
        agent_bad._get_http_session = lambda **k: _BoomSession()  # type: ignore[method-assign]

        with self.assertRaises(HomeAssistantError) as ctx1:
            await agent_bad._async_handle_chat_log(_FakeChatLog())  # type: ignore[arg-type]
        self.assertEqual(ctx1.exception.kwargs.get("translation_key"), "invalid_model_format")
        self.assertEqual(http_calls, [])

        sub_sber = types.SimpleNamespace(
            subentry_id="sub_sber",
            subentry_type="conversation",
            title="GigaChat Conversation",
            data={"recommended": False, "auto_fallback": False, "chat_model": "GigaChat-2-Pro"},
        )
        agent_no_sber = GigaChatConversationEntity(entry_cloud, sub_sber)
        agent_no_sber.hass = None
        agent_no_sber.entity_id = "conversation.gigachat"
        agent_no_sber._get_http_session = lambda **k: _BoomSession()  # type: ignore[method-assign]

        with self.assertRaises(HomeAssistantError) as ctx2:
            await agent_no_sber._async_handle_chat_log(_FakeChatLog())  # type: ignore[arg-type]
        self.assertEqual(ctx2.exception.kwargs.get("translation_key"), "missing_model_credentials")
        self.assertEqual(http_calls, [])

    async def test_ai_task_vision_and_evaluate_do_not_silently_swap_to_expensive_qwen36_35b(self) -> None:
        from custom_components.gigachat_generative_ai_conversation.ai_task import (
            GigaChatAIEvaluationEntity,
            GigaChatAITaskEntity,
        )

        sent_models: list[str] = []

        class _FakeResp:
            status = 200

            async def __aenter__(self) -> _FakeResp:
                return self

            async def __aexit__(self, *args: object) -> None:
                return None

            async def json(self) -> dict:
                return {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"observation": "ok", "answers": {"q1": {"noul": 0.9}}}
                                )
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                }

        class _FakeSession:
            def post(self, url: str, **kwargs: object) -> _FakeResp:
                body = kwargs.get("json") or {}
                sent_models.append(body.get("model", ""))  # type: ignore[union-attr]
                return _FakeResp()

        sub_eval = types.SimpleNamespace(
            subentry_id="sub_eval",
            subentry_type="ai_task_evaluate",
            title="Eval",
            data={"recommended": False, "auto_fallback": False, "chat_model": "openai/gpt-oss-20b"},
        )
        entry = types.SimpleNamespace(
            data={"cloud_ru_api_key": "cloud_secret"},
            subentries={"sub_eval": sub_eval},
            runtime_data=GigaChatRuntimeData(),
        )
        eval_ent = GigaChatAIEvaluationEntity(entry, sub_eval)
        eval_ent.hass = None
        eval_ent._get_http_session = lambda **k: _FakeSession()  # type: ignore[method-assign]
        task = types.SimpleNamespace(
            name="Test",
            state="on",
            attachments=[],
            questions={"q1": {"type": "noul", "instructions": "On?"}},
        )
        await eval_ent._async_evaluate_cloud_ru(
            task, "openai/gpt-oss-20b", 0.0, 2000, [(b"img", "image/jpeg", "a.jpg")], "Prompt"
        )
        self.assertEqual(sent_models, ["openai/gpt-oss-20b"])

        sent_models.clear()
        sub_vis = types.SimpleNamespace(
            subentry_id="sub_vis",
            subentry_type="ai_task_data",
            title="Task",
            data={"recommended": False, "auto_fallback": False, "chat_model": "qwen/qwen3.7-flash"},
        )
        vis_ent = GigaChatAITaskEntity(entry, sub_vis)
        vis_ent.hass = None
        vis_ent.entity_id = "ai_task.gigachat"
        vis_ent._get_http_session = lambda **k: _FakeSession()  # type: ignore[method-assign]
        fake_log = types.SimpleNamespace(
            async_add_assistant_content_without_tools=lambda _: None
        )
        await vis_ent._async_analyze_images_cloud_ru(
            [(b"img", "image/jpeg", "a.jpg")], "Что на фото?", fake_log  # type: ignore[arg-type]
        )
        self.assertEqual(sent_models, ["qwen/qwen3.7-flash"])


if __name__ == "__main__":
    unittest.main()

