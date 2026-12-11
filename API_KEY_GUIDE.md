# Как получить ключи для Sber GigaChat AI

Интеграция умеет работать с ключом **Cloud.ru Evolution**, с ключом **Sber Studio** или с **обоими ключами сразу**. Проще всего указать оба: тогда озвучка `SaluteSpeech TTS` и модели `GigaChat 3` будут работать через Cloud.ru, а `GigaChat-2-Pro`, распознавание речи `GigaChat-Audio`, камеры и `Kandinsky 3.1` — через Sber Studio.

---

## 1. Ключ Cloud.ru Evolution (`Key Secret`)

1. Откройте каталог [Cloud.ru Foundation Models](https://cloud.ru/products/evolution-ai-factory/catalog-foundation-models) и войдите в [консоль Cloud.ru](https://console.cloud.ru/spa/ml-foundation-models/models) по Сбер ID.

<p align="center">
  <img width="760" alt="Каталог моделей в Cloud.ru Foundation Models" src="images/cloud_ru_catalog.png" />
</p>

2. Перейдите в **Пользователи → Сервисные аккаунты → Создать аккаунт** (уровень — **Проект**).

<p align="center">
  <img width="760" alt="Создание сервисного аккаунта в Cloud.ru" src="images/cloud_ru_service_account.png" />
</p>

3. Выдайте роли проекта (`Пользователь проекта` / `Пользователь сервисов`), а на вкладке **Другие сервисы** отметьте **`SaluteSpeech → smartspeech.admin`**.

<p align="center">
  <img width="760" alt="Роли проекта в Cloud.ru" src="images/cloud_ru_roles.png" />
</p>

<p align="center">
  <img width="760" alt="Роль SaluteSpeech smartspeech.admin" src="images/cloud_ru_speech_role.png" />
</p>

4. Откройте созданный сервисный аккаунт → **Создать API-ключ**, выберите сервис **Foundation Models** и скопируйте **`Key Secret`** в поле **«API-ключ Cloud.ru (Key Secret)»** в Home Assistant.

<p align="center">
  <img width="760" alt="Созданный API-ключ Foundation Models" src="images/cloud_ru_api_key.png" />
</p>

---

## 2. Ключ Sber Studio (`Authorization Key`)

1. Войдите в [Sber Studio (`developers.sber.ru/studio`)](https://developers.sber.ru/studio) и откройте ваш проект **`GigaChat API`**.

<p align="center">
  <img width="760" alt="Личный кабинет Sber Studio" src="images/sber_studio_freemium.png" />
</p>

2. В меню слева перейдите в **Настройки API → Получить ключ** и скопируйте **`Authorization Key`** (длинная строка Base64).
3. Вставьте его в поле **«Ключ авторизации Sber Studio (Base64)»** в Home Assistant.

---

## 3. Что оставить пустым при вводе в Home Assistant

<p align="center">
  <img width="440" alt="Заполнение полей в Home Assistant" src="images/ha_setup_keys.png" />
</p>

- **Архивный ключ SaluteSpeech** — оставьте **пустым** (не вставляйте туда ключи от Cloud.ru или GigaChat API, иначе `smartspeech.sber.ru` вернёт ошибку `400`).
- **Проверять SSL-сертификат НУЦ Минцифры** — оставьте **выключенным**, если не ставили российские корневые сертификаты внутрь контейнера Home Assistant.

⬅️ **[Вернуться к основной документации (README.md)](README.md)**
