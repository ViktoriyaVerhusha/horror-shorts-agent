import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from collections import defaultdict

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from dotenv import load_dotenv
from google import genai
from google.genai import types
from googleapiclient.discovery import build

# Load environment variables
load_dotenv()
logging.basicConfig(level=logging.INFO)

# Required keys (set them in a .env file)
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY")
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID")  # optional, for automated digests
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

# ---------------------------------------------------------------------------
# Bot and client initialisation
# ---------------------------------------------------------------------------
bot = Bot(token=TELEGRAM_BOT_TOKEN)
dp = Dispatcher()
ai_client = genai.Client(api_key=GEMINI_API_KEY)

# Store last 12 messages per user to keep context short
user_histories = defaultdict(list)

# ---------------------------------------------------------------------------
# System prompt – gives the model its "persona"
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """
You are a top‑tier producer and scriptwriter for viral AI‑generated horror Shorts on YouTube.
Target audience: men and women aged 18‑45, primarily Russia and CIS.

Your specialty:
- 15‑second AI‑generated videos (Veo, Kling, Runway, Flux, etc.)
- Psychological triggers that resonate with the post‑Soviet aesthetic (old elevators, night corridors, dachas, uncanny‑valley effects, quiet domestic anomalies that suddenly break reality).
- Hook in the first 1.5 s, rising suspense, shocking twist, loopable ending, and a comment‑bait line.

Response rules:
1. Always respond in Russian (except English image/video generation prompts).
2. Be concrete, no filler.
3. When analysing trends, list WHAT scared viewers, WHY they commented, and HOW to adapt it.
4. When writing a script, provide per-second breakdown, camera movement, sound design, English prompts for key frames, title, and a comment-bait trigger.
"""

# ---------------------------------------------------------------------------
# YouTube search queries – used for trend monitoring
# ---------------------------------------------------------------------------
SEARCH_QUERIES = [
    "страшные истории shorts",
    "хоррор нейросеть shorts",
    "крипипаста shorts",
    "ai horror short uncanny",
    "found footage horror short",
]

# ---------------------------------------------------------------------------
# Helper: fetch recent popular horror Shorts and top comments
# ---------------------------------------------------------------------------
def fetch_viral_horror_shorts(days_back: int = 14, max_per_query: int = 3) -> str:
    """Collect recent popular horror Shorts and top comments via YouTube Data API v3.
    Optimised: fewer queries, only top-5 videos, comments only for top 3.
    """
    if not YOUTUBE_API_KEY:
        return "YouTube API key not set – analysis will rely on model knowledge."

    youtube = build("youtube", "v3", developerKey=YOUTUBE_API_KEY)
    published_after = (datetime.now(timezone.utc) - timedelta(days=days_back)).isoformat()

    video_ids: list[str] = []
    # Use only first 3 queries to stay fast
    for q in SEARCH_QUERIES[:3]:
        try:
            resp = youtube.search().list(
                q=q,
                part="id",
                type="video",
                videoDuration="short",
                order="viewCount",
                publishedAfter=published_after,
                maxResults=max_per_query,
            ).execute()
            for item in resp.get("items", []):
                vid = item["id"]["videoId"]
                if vid not in video_ids:
                    video_ids.append(vid)
        except Exception as e:
            logging.warning(f"YouTube search error for '{q}': {e}")

    if not video_ids:
        return "No recent Shorts found."

    # Batch request for details
    videos_resp = youtube.videos().list(
        part="snippet,statistics",
        id=",".join(video_ids[:15]),
    ).execute()

    items = videos_resp.get("items", [])
    items.sort(key=lambda x: int(x.get("statistics", {}).get("viewCount", 0)), reverse=True)

    report = []
    for idx, v in enumerate(items[:5], start=1):  # only top 5
        vid = v["id"]
        title = v["snippet"]["title"]
        stats = v["statistics"]
        views = int(stats.get("viewCount", 0))
        likes = int(stats.get("likeCount", 0))
        comments_cnt = int(stats.get("commentCount", 0))

        # Top 2 comments for top 3 videos only
        top_comments = []
        if idx <= 3:
            try:
                comm = youtube.commentThreads().list(
                    part="snippet",
                    videoId=vid,
                    order="relevance",
                    maxResults=2,
                ).execute()
                for c in comm.get("items", []):
                    txt = c["snippet"]["topLevelComment"]["snippet"]["textDisplay"]
                    top_comments.append(txt[:150].replace("\n", " "))
            except Exception:
                pass
        comments_str = " | ".join(top_comments) if top_comments else "—"

        report.append(
            f"{idx}. {title}\n"
            f"   Views: {views:,} | Likes: {likes:,} | Comments: {comments_cnt:,}\n"
            f"   Link: https://youtube.com/shorts/{vid}\n"
            f"   Audience reactions: {comments_str}"
        )
    return "\n\n".join(report)

# ---------------------------------------------------------------------------
# Gemini interaction – keep a short per‑user history
# ---------------------------------------------------------------------------
async def ask_agent(user_id: int, prompt: str, use_search: bool = False) -> str:
    history = user_histories[user_id]
    history.append(types.Content(role="user", parts=[types.Part.from_text(text=prompt)]))
    if len(history) > 12:
        history = history[-12:]
        user_histories[user_id] = history

    cfg = {
        "system_instruction": SYSTEM_PROMPT,
        "temperature": 0.85,
    }
    if use_search:
        cfg["tools"] = [{"google_search": {}}]

    try:
        response = await ai_client.aio.models.generate_content(
            model=GEMINI_MODEL,
            contents=history,
            config=types.GenerateContentConfig(**cfg),
        )
        reply = response.text or "Не удалось сгенерировать ответ."
        history.append(types.Content(role="model", parts=[types.Part.from_text(text=reply)]))
        return reply
    except Exception as e:
        logging.error(f"Gemini API error: {e}")
        # Remove the failed user message from history
        if history and history[-1].role == "user":
            history.pop()
        return f"⚠️ Ошибка при обращении к AI: {str(e)[:200]}\n\nПопробуйте позже или напишите /reset"

# ---------------------------------------------------------------------------
# Telegram helper – split long messages (Telegram limit ≈ 4096 chars)
# ---------------------------------------------------------------------------
async def send_long_message(chat_id: int, text: str):
    chunk = 4000
    for i in range(0, len(text), chunk):
        await bot.send_message(chat_id, text[i:i+chunk])

# ---------------------------------------------------------------------------
# Bot commands
# ---------------------------------------------------------------------------
@dp.message(Command("start"))
async def cmd_start(message: Message):
    await message.answer(
        "👻 Хоррор‑Shorts бот готов к работе!\n\n"
        "Команды:\n"
        "/trends – собрать свежие хоррор‑Shorts и проанализировать триггеры\n"
        "/idea [тема] – сгенерировать 5 вирусных идей\n"
        "/script [идея] – подробный посекундный сценарий + промпты\n"
        "/reset – очистить диалоговую память\n\n"
        "Или просто напиши любую мысль – поможем её развить."
    )

@dp.message(Command("reset"))
async def cmd_reset(message: Message):
    user_histories[message.from_user.id].clear()
    await message.answer("🧹 Память очищена.")

@dp.message(Command("trends"))
async def cmd_trends(message: Message):
    wait = await message.answer("🔎 Сканирую YouTube Shorts…")
    try:
        raw = await asyncio.to_thread(fetch_viral_horror_shorts, 14, 3)
        prompt = (
            "Вот свежие популярные хоррор-Shorts за последние 14 дней и реальные комментарии зрителей:\n\n"
            f"{raw}\n\n"
            "Сделай жесткую аналитику на русском языке:\n"
            "1. Топ-3 психологических триггера, которые сейчас лучше всего пробивают людей.\n"
            "2. Что вызывает больше всего споров и пересмотров в комментариях.\n"
            "3. Предложи 3 готовые идеи для наших AI-Shorts (до 15 сек), адаптированные под аудиторию СНГ/РФ 18–45 лет."
        )
        analysis = await ask_agent(message.from_user.id, prompt, use_search=False)
        await wait.delete()
        await send_long_message(message.chat.id, analysis)
    except Exception as e:
        logging.error(f"/trends error: {e}")
        try:
            await wait.delete()
        except Exception:
            pass
        await message.answer(f"⚠️ Ошибка при сборе трендов: {str(e)[:300]}")

@dp.message(Command("idea"))
async def cmd_idea(message: Message):
    topic = message.text.replace("/idea", "").strip()
    extra = f"on the theme: \"{topic}\"" if topic else "in various horror settings (home, mystic, techno‑fear)"
    prompt = (
        f"Generate 5 viral AI‑horror Short ideas (≤15 s) {extra}. For each provide:\n"
        "- Core concept in 2 sentences\n"
        "- Main psychological trigger for CIS 18‑45 audience\n"
        "- Hook for the first 1.5 s\n"
        "- Hidden twist that forces re‑watch & comments."
    )
    wait = await message.answer("💡 Генерирую идеи…")
    reply = await ask_agent(message.from_user.id, prompt)
    await wait.delete()
    await send_long_message(message.chat.id, reply)

@dp.message(Command("script"))
async def cmd_script(message: Message):
    idea = message.text.replace("/script", "").strip()
    if not idea:
        await message.answer(
            "⚠️ Укажи идею после команды. Пример:\n"
            "`/script ночной лифт застрял между этажами, а в зеркале отражение моргнуло позже`"
        )
        return
    prompt = (
        f"Write a detailed production script for a 12‑15 s AI‑horror Short based on this idea: {idea}.\n"
        "Provide:\n"
        "- Per‑second storyboard (0‑3 s, 3‑7 s, 7‑12 s, 12‑15 s)\n"
        "- Camera moves & visual cues\n"
        "- Sound‑design notes (ambient, foley, synths)\n"
        "- English prompts for generating key frames / animation with diffusion models\n"
        "- Click‑bait title and a comment‑bait question."
    )
    wait = await message.answer("📝 Пишу сценарий…")
    reply = await ask_agent(message.from_user.id, prompt)
    await wait.delete()
    await send_long_message(message.chat.id, reply)

@dp.message(F.text)
async def handle_chat(message: Message):
    await bot.send_chat_action(message.chat.id, "typing")
    reply = await ask_agent(message.from_user.id, message.text)
    await send_long_message(message.chat.id, reply)

# ---------------------------------------------------------------------------
# Automated weekly digest (optional, sent to ADMIN_CHAT_ID)
# ---------------------------------------------------------------------------
async def scheduled_trend_digest():
    if not ADMIN_CHAT_ID:
        return
    raw = await asyncio.to_thread(fetch_viral_horror_shorts, 7, 4)
    prompt = (
        "Create a short morning digest of horror‑Short trends from the last 7 days:\n\n"
        f"{raw}\n\n"
        "Highlight the 2 strongest weekly triggers and give 2 ready ideas to shoot today."
    )
    report = await ask_agent(int(ADMIN_CHAT_ID), prompt, use_search=True)
    await send_long_message(int(ADMIN_CHAT_ID), "🔥 Weekly horror‑trend radar:\n\n" + report)

# ---------------------------------------------------------------------------
# Main entry point – starts the scheduler and the bot
# ---------------------------------------------------------------------------
async def main():
    scheduler = AsyncIOScheduler()
    # Every Monday & Thursday at 10:00 server time
    scheduler.add_job(scheduled_trend_digest, "cron", day_of_week="mon,thu", hour=10, minute=0)
    scheduler.start()
    logging.info("Bot started → polling Telegram…")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
