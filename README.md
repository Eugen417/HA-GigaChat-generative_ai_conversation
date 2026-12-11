<p align="center">
  <b>🇷🇺 Русский</b> | <a href="README.en.md">🇬🇧 English</a>
</p>

<p align="center">
  <img width="128" alt="Sber GigaChat AI" src="custom_components/gigachat_generative_ai_conversation/brand/icon@2x.png" />
</p>

<h1 align="center">Sber GigaChat AI для Home Assistant</h1>

<!-- ha-marketplace:exclude-start -->
<p align="center">
  <a href="https://www.home-assistant.io/integrations/marketplace/"><img alt="Marketplace" src="https://img.shields.io/badge/Marketplace-Default-41BDF5.svg" /></a>
  <a href="https://github.com/Eugen417/HA-GigaChat-generative_ai_conversation/releases"><img alt="Release" src="https://img.shields.io/github/v/release/Eugen417/HA-GigaChat-generative_ai_conversation" /></a>
  <a href="https://github.com/Eugen417/HA-GigaChat-generative_ai_conversation/releases"><img alt="Downloads" src="https://img.shields.io/github/downloads/Eugen417/HA-GigaChat-generative_ai_conversation/total" /></a>
  <a href="https://www.home-assistant.io/"><img alt="Home Assistant" src="https://img.shields.io/badge/Home%20Assistant-2025.8%2B%20%7C%202026.x-blue.svg" /></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-yellow.svg" /></a>
</p>
<!-- ha-marketplace:exclude-end -->

Интеграция объединяет модели **GigaChat 2 / 3 / 3.5**, речевые сервисы **SaluteSpeech / GigaASR** и генерацию картинок **Kandinsky 3.1** в одном подключении для голосового ассистента **Assist** и автоматизаций Home Assistant (`2025.8+` и `2026.x`).

Работает сразу с двумя площадками Сбера — **[Cloud.ru Evolution](https://cloud.ru/products/evolution-ai-factory/catalog-foundation-models)** и **[Sber Studio](https://developers.sber.ru/studio)** — можно указать один из ключей или оба в паре.

### Что создаётся после подключения

1. **Диалоговый агент (`GigaChat Conversation`)** — управление светом, климатом, медиа и датчиками голосом или в чате, включая поддержку сторонних MCP-инструментов.
2. **Распознавание речи (`SaluteSpeech STT`)** — `GigaChat/GigaASR` и `Whisper` через Cloud.ru, прямое распознавание `GigaChat-Audio` через Sber Studio либо классический `SaluteSpeech`.
3. **Синтез речи (`SaluteSpeech TTS`)** — 9 потоковых голосов 24 кГц через Cloud.ru WebSocket (`/v1/realtime`) или голоса классического `SaluteSpeech`.
4. **Задача ИИ (`GigaChat AI Task`)** — генерация текста, JSON по схеме и осмотр снимков с камер (`ai_task.generate_data` с вложениями).
5. **Генерация картинок (`GigaChat AI Task image`)** — создание иллюстраций через встроенный **Kandinsky 3.1** (`ai_task.generate_image`).
6. **Задача оценки ИИ (`GigaChat AI Task evaluate`)** — действие `ai_task.evaluate` и системное поле **«Решения» (`Decisions`)** в `HA 2026.11+` (вопросы `noul`, `choice`, `score` по состояниям датчиков и снимкам с камер).

<p align="center">
  <img width="720" alt="Службы Sber GigaChat AI в Home Assistant" src="images/services_overview.png" />
</p>

---

## Установка

<!-- ha-marketplace:exclude-start -->
[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Eugen417&repository=HA-GigaChat-generative_ai_conversation&category=integration)
<!-- ha-marketplace:exclude-end -->

1. В Home Assistant откройте **Настройки → Маркетплейс**, найдите **Sber GigaChat AI** и нажмите **Установить**.
2. Перезапустите Home Assistant.
3. Перейдите в **Настройки → Устройства и службы → Добавить интеграцию → Sber GigaChat AI**.

<!-- ha-marketplace:exclude-start -->
<details>
<summary>Ручная установка (без Маркетплейса)</summary>

Скопируйте папку `custom_components/gigachat_generative_ai_conversation` в `/config/custom_components/` вашего Home Assistant и перезапустите сервер.
</details>
<!-- ha-marketplace:exclude-end -->

---

## Ключи и настройка

Пошаговая инструкция со скриншотами личных кабинетов вынесена в **[API_KEY_GUIDE.md](API_KEY_GUIDE.md)**.

<p align="center">
  <img width="440" alt="Окно настройки ключей Sber GigaChat AI" src="images/ha_setup_keys.png" />
</p>

| Поле | Откуда брать | Зачем нужно |
| :--- | :--- | :--- |
| **API-ключ Cloud.ru (`Key Secret`)** | Сервисный аккаунт в [console.cloud.ru](https://console.cloud.ru) | Живая озвучка **SaluteSpeech TTS** (9 голосов 24 кГц), модели `GigaChat 3 Pro` / `3.5` / `Qwen 3.6 Vision` и распознавание `GigaASR` / `Whisper`. |
| **Ключ авторизации Sber Studio** | Проект `GigaChat API` на [developers.sber.ru/studio](https://developers.sber.ru/studio) | Модели `GigaChat-2-Pro` / `GigaChat-3-Ultra`, голосовое распознавание **`GigaChat-Audio`**, осмотр камер и генерация картинок **Kandinsky 3.1**. Служит резервом, если на Cloud.ru нулевой рублёвый баланс. |
| **Архивный ключ SaluteSpeech** *(необязательно)* | Старый проект `SaluteSpeech` в `developers.sber.ru` | **Оставьте пустым**, если у вас нет старого отдельного ключа `SALUTE_SPEECH_PERS`. |
| **Проверять SSL-сертификат Минцифры** | По умолчанию `Выкл` | Оставляйте выключенным в HAOS / Docker, где не установлены корневые сертификаты НУЦ Минцифры. |

---

## Голосовой ассистент Assist и спутники ESPHome / Wyoming

<p align="center">
  <img width="260" alt="Настройки диалогового агента" src="images/conversation_settings.png" />
  <img width="260" alt="Голосовой конвейер Assist" src="images/assist_pipeline.png" />
  <img width="245" alt="Чат Assist" src="images/assist_chat.png" />
</p>

- **Инструменты ИИ на голосовых колонках и в чате:** в поле **Инструменты ИИ** (`AI tools`) у диалогового агента обязательно отметьте **`Управление устройствами` (`Device control`)** (и при необходимости пользовательские сервисы вроде `SmartPlex`). Если рядом отмечены админские инструменты (**`Home Assistant`**, **`HA-MCP`**), они будут работать в браузере и мобильном приложении у администратора, а на физических колонках ESPHome / Wyoming автоматически пропустятся без ошибки `Unauthorized`.
- **Быстрый STT без баланса на Cloud.ru:** если на счёте Cloud.ru `0 ₽`, откройте настройки **`SaluteSpeech STT`** и выберите модель **`GigaChat-Audio`** — голос будет распознаваться напрямую через Sber Studio без паузы на проверку Cloud.ru.

---

## Примеры автоматизаций (`AI Task`)

Назначить службы по умолчанию можно в **Настройки → Система → Общие → Предложения от ИИ** (включая поле **«Решения»** для `GigaChat AI Task evaluate`).

<p align="center">
  <img width="420" alt="Назначение служб ИИ в настройках Home Assistant" src="images/ai_suggestions.png" />
</p>

### 1. Осмотр камеры (`ai_task.generate_data`)
```yaml
action: ai_task.generate_data
data:
  entity_id: ai_task.gigachat_ai_task
  task_name: "Камера у входа"
  instructions: "Коротко опиши, кто или что находится перед дверью."
  attachments:
    - media_content_id: media-source://camera/camera.front_door
      media_content_type: image/jpeg
response_variable: door_check
```

### 2. Генерация картинки Kandinsky 3.1 (`ai_task.generate_image`)
```yaml
action: ai_task.generate_image
data:
  entity_id: ai_task.gigachat_ai_task_image
  task_name: "Обложка погоды"
  instructions: "Уютный загородный дом зимним вечером, тёплый свет в окнах"
response_variable: cover_image
```

### 3. Оценка и принятие решений (`ai_task.evaluate`, `HA 2026.11+`)
```yaml
action: ai_task.evaluate
data:
  entity_id: ai_task.gigachat_ai_task_evaluate
  task_name: "Проверка ворот"
  attachments:
    - media_content_id: media-source://camera/camera.gate
      media_content_type: image/jpeg
  questions:
    car_arrived:
      type: noul
      instructions: "Стоит ли машина непосредственно перед воротами?"
response_variable: gate_decision
```

---

## Обновление данных и учёт затрат

Интеграция не опрашивает облако по таймеру в фоне: сетевые запросы выполняются **только в момент вашего обращения** к ассистенту или вызова действия `ai_task.*` (OAuth-токен Sber Studio кэшируется на 30 минут, остаток квот Sber Studio — на 5 минут).

<p align="center">
  <img width="720" alt="Сенсоры токенов и расчётных затрат" src="images/device_diagnostics.png" />
</p>

У каждой службы есть диагностические счётчики запросов/токенов и **«Расчётные затраты (`RUB`)»** с сохранением значений при перезапуске. Счётчик рублей — ориентировочный: он не знает о ваших бесплатных пакетах `Freemium`, бонусных грантах и индивидуальных скидках, поэтому точный баланс проверяйте в кабинетах [Sber Studio](https://developers.sber.ru/docs/ru/gigachat/tariffs/individual-tariffs) и [Cloud.ru](https://cloud.ru/products/evolution-ai-factory/catalog-foundation-models).

---

## Известные ограничения

- Генерация изображений **Kandinsky 3.1** работает только при наличии ключа **Sber Studio** (`text2image` не представлен в каталоге Cloud.ru Foundation Models).
- Синтез речи **SaluteSpeech TTS** требует либо ключа **Cloud.ru** (9 потоковых голосов `/v1/realtime`), либо архивного ключа `SALUTE_SPEECH_PERS`.
- Вложения в `ai_task.generate_data` и `ai_task.evaluate` поддерживают изображения и камеры (`JPEG`, `PNG`, `WebP`, `GIF`).

---

## Устранение неполадок

| Симптом в логе или чате | Причина и простое решение |
| :--- | :--- |
| `Cloud.ru STT requires ruble balance (402); switching to Sber Studio` | На Cloud.ru нет рублёвого баланса — интеграция сама переключилась на Sber Studio. Чтобы убрать лишнюю задержку, выберите модель **`GigaChat-Audio`** в настройках `SaluteSpeech STT`. |
| На голосовой колонке не работают админские команды сервера | Ядро HA блокирует `Home Assistant` / `HA-MCP` без админского `user_id`. Для колонок используйте **`Управление устройствами` (`Device control`)** — датчики, свет и медиа работают через него. |
| `400 Can't decode 'Authorization' header` в речи | В поле «Архивный ключ SaluteSpeech» вставлен ключ от Cloud.ru или GigaChat. Очистите это поле. |
| Ошибка проверки SSL-сертификата Sber Studio | Отключите галочку **«Проверять SSL-сертификат НУЦ Минцифры»** в настройках ключей интеграции. |

---

## Удаление интеграции

1. Откройте **Настройки → Устройства и службы → Sber GigaChat AI**.
2. Нажмите меню `⋮` на основной записи и выберите **Удалить**.
3. При необходимости удалите пакет **Sber GigaChat AI** в разделе **Настройки → Маркетплейс** и перезапустите Home Assistant.

---

## Лицензия

Проект распространяется под лицензией [MIT](LICENSE).

