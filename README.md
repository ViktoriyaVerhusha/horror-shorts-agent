# Horror Shorts Agent (Telegram Bot)

Telegram-бот-продюсер для генерации идей и сценариев вирусных AI-хоррор Shorts (до 15 секунд) под аудиторию РФ и СНГ (18–45 лет).

## Возможности
- `/trends` — сбор свежих популярных хоррор-Shorts с YouTube, анализ топ-комментариев и психологических триггеров.
- `/idea [тема]` — генерация 5 вирусных идей с хуком на первые 1.5 секунды и байтом на пересмотр/комментарии.
- `/script [идея]` — посекундная раскадровка (0–15 сек), саунд-дизайн и готовые промпты на английском для AI-генерации видео/кадров.
- `/reset` — очистка истории диалога.
- Свободный чат с ИИ-продюсером и автоматический дайджест трендов по расписанию (пн/чт в 10:00).

## Установка и запуск

1. Установите зависимости:
   ```bash
   pip install -r requirements.txt
   ```

2. Скопируйте `.env.example` в `.env` и заполните ключи:
   ```bash
   cp .env.example .env
   ```
   - `TELEGRAM_BOT_TOKEN` — токен от `@BotFather`
   - `GEMINI_API_KEY` — ключ Google Gemini API ([aistudio.google.com/apikey](https://aistudio.google.com/apikey))
   - `YOUTUBE_API_KEY` — ключ YouTube Data API v3
   - `ADMIN_CHAT_ID` — ваш Telegram ID (опционально, для автодайджеста)
   - `GEMINI_MODEL` — модель Gemini (по умолчанию `gemini-3.8-flash`)

3. Запустите бота:
   ```bash
   python bot.py
   ```
