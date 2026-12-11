<p align="center">
  <a href="README.md">🇷🇺 Русский</a> | <b>🇬🇧 English</b>
</p>

<p align="center">
  <img width="128" alt="Sber GigaChat AI" src="custom_components/gigachat_generative_ai_conversation/brand/icon@2x.png" />
</p>

<h1 align="center">Sber GigaChat AI for Home Assistant</h1>

<!-- ha-marketplace:exclude-start -->
<p align="center">
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img alt="Marketplace" src="https://img.shields.io/badge/Marketplace-Default-41BDF5.svg" /></a>
  <a href="https://github.com/Eugen417/HA-GigaChat-generative_ai_conversation/releases"><img alt="Release" src="https://img.shields.io/github/v/release/Eugen417/HA-GigaChat-generative_ai_conversation" /></a>
  <a href="https://github.com/Eugen417/HA-GigaChat-generative_ai_conversation/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/Eugen417/HA-GigaChat-generative_ai_conversation/total" /></a>
  <a href="https://www.home-assistant.io/"><img alt="Home Assistant" src="https://img.shields.io/badge/Home%20Assistant-2025.8%2B%20%7C%202026.x-blue.svg" /></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-yellow.svg" /></a>
</p>
<!-- ha-marketplace:exclude-end -->

Brings **GigaChat 2 / 3 / 3.5**, **SaluteSpeech / GigaASR** voice services, and **Kandinsky 3.1** image generation into Home Assistant (`2025.8+` and `2026.x`) for **Assist** voice pipelines and smart home automations.

Supports **[Cloud.ru Evolution](https://cloud.ru/products/evolution-ai-factory/catalog-foundation-models)** and **[Sber Studio](https://developers.sber.ru/studio)** — individually or combined in a single setup.

### Included Services

1. **Conversation Agent (`GigaChat Conversation`)** — smart home voice & chat control and MCP tool support.
2. **Speech-to-Text (`SaluteSpeech STT`)** — `GigaChat/GigaASR` & `Whisper` on Cloud.ru, direct `GigaChat-Audio` on Sber Studio, or classic `SaluteSpeech`.
3. **Text-to-Speech (`SaluteSpeech TTS`)** — 9 realtime 24 kHz voices via Cloud.ru WebSocket (`/v1/realtime`) or classic `SaluteSpeech` voices.
4. **AI Task (`GigaChat AI Task`)** — text generation, structured JSON output, and camera snapshot inspection (`ai_task.generate_data` with attachments).
5. **Image Generation (`GigaChat AI Task image`)** — **Kandinsky 3.1** image creation (`ai_task.generate_image`).
6. **AI Task Evaluation (`GigaChat AI Task evaluate`)** — `ai_task.evaluate` and **Decisions** (`HA 2026.11+`: `noul`, `choice`, `score` questions over states and camera snapshots).

<p align="center">
  <img width="720" alt="Sber GigaChat AI services in Home Assistant" src="images/services_overview.png" />
</p>

---

## Installation

<!-- ha-marketplace:exclude-start -->
[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Eugen417&repository=HA-GigaChat-generative_ai_conversation&category=integration)
<!-- ha-marketplace:exclude-end -->

1. Open **Settings → Marketplace** in Home Assistant, search for **Sber GigaChat AI**, and click **Install**.
2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration → Sber GigaChat AI**.

<!-- ha-marketplace:exclude-start -->
<details>
<summary>Manual Installation</summary>

Copy `custom_components/gigachat_generative_ai_conversation` into your Home Assistant `/config/custom_components/` directory and restart Home Assistant.
</details>
<!-- ha-marketplace:exclude-end -->

---

## API Keys & Configuration

See **[API_KEY_GUIDE.md](API_KEY_GUIDE.md)** for illustrated step-by-step instructions.

| Setup Field | Source | Purpose |
| :--- | :--- | :--- |
| **Cloud.ru API Key (`Key Secret`)** | Service account in [console.cloud.ru](https://console.cloud.ru) | Realtime **SaluteSpeech TTS** (9 voices, 24 kHz), `GigaChat 3 Pro` / `3.5` / `Qwen 3.6 Vision`, and `GigaASR` / `Whisper` STT. |
| **Sber Studio Authorization Key** | `GigaChat API` project at [developers.sber.ru/studio](https://developers.sber.ru/studio) | `GigaChat-2-Pro` / `GigaChat-3-Ultra`, direct **`GigaChat-Audio`** STT, Camera Vision, and **Kandinsky 3.1** image generation. Also acts as fallback when Cloud.ru has zero ruble balance. |
| **Legacy SaluteSpeech Key** *(optional)* | Archived `SaluteSpeech` project on `developers.sber.ru` | **Leave empty** unless you own a legacy `SALUTE_SPEECH_PERS` project. |
| **Verify Sber Studio SSL certificate** | Default `Off` | Keep disabled on HAOS / Docker unless Russian Trusted Root CA certificates are installed. |

---

## Assist & ESPHome / Wyoming Voice Satellites

<p align="center">
  <img width="260" alt="Conversation agent settings" src="images/conversation_settings.png" />
  <img width="260" alt="Assist voice pipeline" src="images/assist_pipeline.png" />
  <img width="245" alt="Assist chat" src="images/assist_chat.png" />
</p>

- **ESPHome / Wyoming Voice Satellites:** select **`Device control`** (and non-admin tools such as `SmartPlex`) under **AI tools**. Home Assistant Core restricts admin-only APIs (**`Home Assistant`**, **`HA-MCP`**) to logged-in admins in browser/app chats; on physical voice satellites, this integration automatically skips admin-only tools so voice requests never fail with `Unauthorized`.
- **Faster STT without Cloud.ru balance:** if your Cloud.ru account has zero ruble balance, open **`SaluteSpeech STT`** settings and select **`GigaChat-Audio`** to use Sber Studio directly without waiting for a Cloud.ru `402` check.

---

## Automation Examples (`AI Task`)

You can assign default task entities under **Settings → System → General → AI Suggestions** (including **Decisions** for `GigaChat AI Task evaluate`).

### 1. Camera Snapshot Inspection (`ai_task.generate_data`)
```yaml
action: ai_task.generate_data
data:
  entity_id: ai_task.gigachat_ai_task
  task_name: "Front door check"
  instructions: "Briefly describe who or what is in front of the door."
  attachments:
    - media_content_id: media-source://camera/camera.front_door
      media_content_type: image/jpeg
response_variable: door_check
```

### 2. Kandinsky 3.1 Image Generation (`ai_task.generate_image`)
```yaml
action: ai_task.generate_image
data:
  entity_id: ai_task.gigachat_ai_task_image
  task_name: "Weather cover"
  instructions: "A cozy cabin on a snowy winter evening with warm glowing windows"
response_variable: cover_image
```

### 3. Decisions & Evaluation (`ai_task.evaluate`, `HA 2026.11+`)
```yaml
action: ai_task.evaluate
data:
  entity_id: ai_task.gigachat_ai_task_evaluate
  task_name: "Driveway gate check"
  attachments:
    - media_content_id: media-source://camera/camera.gate
      media_content_type: image/jpeg
  questions:
    car_arrived:
      type: noul
      instructions: "Is a car parked right in front of the gate?"
response_variable: gate_decision
```

---

## Data Updates & Cost Tracking

The integration does not poll cloud servers on a background timer — API calls happen **only on demand** when you talk to Assist or run an `ai_task.*` action (Sber OAuth tokens are cached for 30 minutes and Sber quota balances for 5 minutes).

<p align="center">
  <img width="720" alt="Token and estimated RUB cost sensors" src="images/device_diagnostics.png" />
</p>

Each service exposes persistent diagnostic sensors for usage and **Estimated cost (`RUB`)**. Cost values are approximate reference estimates and do not account for Freemium packages, promotional grants, or custom corporate tariffs — check exact balances in [Sber Studio](https://developers.sber.ru/docs/ru/gigachat/tariffs/individual-tariffs) and [Cloud.ru](https://cloud.ru/products/evolution-ai-factory/catalog-foundation-models).

---

## Known Limitations

- **Kandinsky 3.1** image generation requires a **Sber Studio** key (`text2image` is not offered on Cloud.ru Foundation Models).
- **SaluteSpeech TTS** requires either a **Cloud.ru** key (Realtime `/v1/realtime` voices) or a legacy `SALUTE_SPEECH_PERS` key.
- Attachments in `ai_task.generate_data` and `ai_task.evaluate` support image/camera formats (`JPEG`, `PNG`, `WebP`, `GIF`).

---

## Troubleshooting

| Symptom | Cause & Fix |
| :--- | :--- |
| `Cloud.ru STT requires ruble balance (402); switching to Sber Studio` | Cloud.ru has `0 RUB` balance; STT fell back to Sber Studio automatically. Select **`GigaChat-Audio`** in `SaluteSpeech STT` settings to skip the Cloud.ru check. |
| Admin server tools unavailable on voice satellites | HA Core restricts `Home Assistant` / `HA-MCP` to logged-in admins. Keep **`Device control`** enabled for voice control of lights, climate, sensors, and media. |
| `400 Can't decode 'Authorization' header` on speech | A Cloud.ru or GigaChat key was pasted into **Legacy SaluteSpeech Key**. Clear that field. |
| SSL certificate verification failure on Sber Studio | Keep **Verify Sber Studio SSL certificate** disabled in the integration credentials dialog. |

---

## Removal

1. Go to **Settings → Devices & Services → Sber GigaChat AI**.
2. Open the `⋮` menu on the integration entry and click **Delete**.
3. Optionally uninstall **Sber GigaChat AI** under **Settings → Marketplace** and restart Home Assistant.

---

## License

Distributed under the [MIT License](LICENSE).

