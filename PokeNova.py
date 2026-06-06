import logging
import sqlite3
import asyncio
import aiohttp
import random
import math
import json
import difflib
import time
import uuid
from datetime import datetime, timezone, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand, ReplyKeyboardMarkup, ReplyKeyboardRemove, InputMediaPhoto
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    filters,
    ContextTypes,
    ConversationHandler,
)

# Enable logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# Replace with your actual bot token
BOT_TOKEN = "8890280942:AAF3DyQRb-VMMHq-0y3onli2SNHU0YduzsY"

# Admin IDs
ADMIN_IDS = [7124832846, 7753964339]

# Define ConversationHandler states
ASK_NAME, CHOOSE_STARTER = range(2)

# Global Store for Pending Move Learning Requests
PENDING_MOVES = {}

# ══════════════════════════════════════════════════════════════════════════════
# ═══════════════ GLOBAL CALLBACK OWNERSHIP / SECURITY SYSTEM ═════════════════
# ══════════════════════════════════════════════════════════════════════════════

async def validate_owner(callback, owner_id: int, msg: str = "This menu belongs to another trainer.") -> bool:
    """
    Reusable ownership guard for ALL trainer-specific callback menus.

    Usage (inside any callback handler):
        if not await validate_owner(query, owner_id):
            return

    Returns True  → caller is the owner, proceed normally.
    Returns False → caller is NOT the owner; an alert has been answered and
                    the caller should return immediately.
    """
    if callback.from_user.id != owner_id:
        await callback.answer(msg, show_alert=True)
        return False
    return True

# ══════════════════════════════════════════════════════════════════════════════

# Global set to track in-progress move learn checks (pokemon_db_id, level) to prevent duplicates
PROCESSED_MOVE_LEARNS = set()

# ── Anti-spam: per-user /hunt processing lock ─────────────────────────────────
# True while a /hunt command is still being processed for that user_id
hunt_processing: dict[int, bool] = {}

# ── Battle timeout: last activity timestamp per user_id (unix seconds) ────────
BATTLE_TIMEOUT_SECONDS = 300  # 5 minutes
battle_last_activity: dict[int, float] = {}

# ── Battle button cooldown: last callback timestamp per user_id ───────────────
BATTLE_CALLBACK_COOLDOWN = 0.5  # seconds
battle_callback_last: dict[int, float] = {}

# Shop Configurations
ITEM_PRICES = {
    "regular": 10, "great": 20, "ultra": 25, "repeat": 25, "nest": 15, "dusk": 35,
    "candy": 50, "berry": 25, "vitamin": 25, "boost": 250
}

ITEM_DB_COLS = {
    "regular": "pokeballs", "great": "greatballs", "ultra": "ultraballs",
    "repeat": "repeatballs", "nest": "nestballs", "dusk": "duskballs",
    "master": "master_ball",
    "candy": "candy", "berry": "berry", "vitamin": "vitamin", "boost": "boost"
}

ITEM_UI_NAMES = {
    "regular": "Regular Ball", "great": "Great Ball", "ultra": "Ultra Ball",
    "repeat": "Repeat Ball", "nest": "Nest Ball", "dusk": "Dusk Ball",
    "candy": "Rare Candy", "berry": "Berry", "vitamin": "Vitamin", "boost": "Boost"
}

# Regional Pokedex ID pools for Common, Legendary, and Mythical Pokemon
REGION_DEX = {
    "Kanto": {"common": list(range(1, 144)) + [147, 148, 149], "legendary": [144, 145, 146, 150], "mythical": [151]},
    "Johto": {"common": list(range(152, 243)) + [246, 247, 248], "legendary": [243, 244, 245, 249, 250], "mythical": [251]},
    "Hoenn": {"common": list(range(252, 377)), "legendary": [377, 378, 379, 380, 381, 382, 383, 384], "mythical": [385, 386]},
    "Sinnoh": {"common": list(range(387, 480)), "legendary": [480, 481, 482, 483, 484, 485, 486, 487, 488], "mythical": [489, 490, 491, 492, 493]},
    "Unova": {"common": list(range(494, 638)), "legendary": [638, 639, 640, 641, 642, 643, 644, 645, 646], "mythical": [647, 648, 649]},
    "Kalos": {"common": list(range(650, 716)), "legendary": [716, 717, 718], "mythical": [719, 720, 721]},
    "Alola": {"common": list(range(722, 785)), "legendary": [785, 786, 787, 788, 789, 790, 791, 792, 800], "mythical": [801, 802, 807]},
    "Galar": {"common": list(range(810, 888)), "legendary": [888, 889, 890, 891, 892, 894, 895, 896, 897], "mythical": [893, 898]}
}

# ════════════ SAFARI ZONE — POKEMON POOLS (curated per region) ════════════
SAFARI_POKEMON_POOL = {
    "Kanto": {
        "common":    [29, 30, 32, 33, 46, 47, 102, 111, 113, 115, 123, 127, 128, 147, 148, 149],
        "legendary": [144, 145, 146, 150, 151],
    },
    "Johto": {
        "common":    [179, 180, 181, 214, 215, 216, 217, 241, 246, 247, 248],
        "legendary": [243, 244, 245, 249, 250, 251],
    },
    "Hoenn": {
        "common":    [328, 329, 330, 335, 336, 357, 359, 369, 371, 372, 373],
        "legendary": [377, 378, 379, 380, 381, 382, 383, 384, 385, 386],
    },
    "Sinnoh": {
        "common":    [442, 443, 444, 445, 447, 448, 449, 450, 468],
        "legendary": [480, 481, 482, 483, 484, 485, 486, 487, 488, 489, 490, 491, 492, 493],
    },
    "Unova": {
        "common":    [610, 611, 612, 621, 626, 627, 628, 629, 630, 633, 634, 635],
        "legendary": [638, 639, 640, 641, 642, 643, 644, 645, 646, 647, 648, 649],
    },
    "Kalos": {
        "common":    [704, 705, 706, 707, 708, 709, 710, 711],
        "legendary": [716, 717, 718, 719, 720, 721],
    },
    "Alola": {
        "common":    [772, 773, 777, 778, 782, 783, 784],
        "legendary": [785, 786, 787, 788, 789, 790, 791, 792, 800, 801, 802, 807],
    },
    "Galar": {
        "common":    [840, 841, 842, 854, 855, 859, 860, 861, 885, 886, 887],
        "legendary": [888, 889, 890, 891, 892, 893, 894, 895, 896, 897, 898],
    },
}

SAFARI_ENTRY_FEE   = 150
SAFARI_BALL_COUNT  = 30
SAFARI_HUNT_LIMIT  = 200

# Indian Standard Time offset (UTC+5:30) — used for daily Safari reset at 05:30 IST
IST = timezone(timedelta(hours=5, minutes=30))

def _safari_reset_date() -> str:
    """Return the current Safari 'day' string.
    A Safari day runs from 05:30 IST to 05:29:59 IST the next day.
    If the current IST time is before 05:30, the day is still the previous calendar date."""
    now_ist = datetime.now(IST)
    # If before 05:30, the reset hasn't happened yet — belong to the previous day
    if now_ist.hour < 5 or (now_ist.hour == 5 and now_ist.minute < 30):
        now_ist = now_ist - timedelta(days=1)
    return now_ist.strftime("%Y-%m-%d")


def _safari_db_check_used(user_id: int) -> bool:
    """Return True if the trainer has already used their Safari visit today
    (based on the persistent DB record, not in-memory state)."""
    today = _safari_reset_date()
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        "SELECT safari_last_cycle, safari_daily_used FROM users WHERE user_id = ?",
        (user_id,)
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return False
    last_cycle, daily_used = row
    return bool(daily_used) and last_cycle == today


def _safari_db_mark_used(user_id: int) -> None:
    """Persistently record that the trainer used their Safari visit today."""
    today = _safari_reset_date()
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE users SET safari_last_cycle = ?, safari_daily_used = 1 WHERE user_id = ?",
        (today, user_id)
    )
    conn.commit()
    conn.close()




# ════════════════════════════════════ CAMP SYSTEM ════════════════════════════════════

CAMP_DURATION_SECONDS = 48 * 60 * 60
CAMP_COOLDOWN_SECONDS = 7 * 24 * 60 * 60
CAMP_SELECT_PAGE_SIZE = 10
CAMP_GIFT_MIN = 6
CAMP_GIFT_MAX = 8

MEGA_STONES = {
    "lucario": ["Lucarionite"],
    "charizard": ["Charizardite X", "Charizardite Y"],
    "metagross": ["Metagrossite"],
    "sceptile": ["Sceptilite"],
    "blaziken": ["Blazikenite"],
    "swampert": ["Swampertite"],
    "gardevoir": ["Gardevoirite"],
    "kangaskhan": ["Kangaskhanite"],
    "mawile": ["Mawilite"],
    "absol": ["Absolite"],
    "gengar": ["Gengarite"],
    "pidgeot": ["Pidgeotite"],
    "beedrill": ["Beedrillite"],
    "aerodactyl": ["Aerodactylite"],
    "salamence": ["Salamencite"],
    "garchomp": ["Garchompite"],
    "altaria": ["Altarianite"],
    "lopunny": ["Lopunnite"],
    "steelix": ["Steelixite"],
    "scizor": ["Scizorite"],
}

def _camp_now_ts() -> int:
    return int(time.time())

def _camp_remaining(seconds: int) -> str:
    seconds = max(0, int(seconds))
    days, rem = divmod(seconds, 86400)
    hours = rem // 3600
    return f"{days}d {hours}h"

def _camp_get_pokemon_row(pokemon_id: int, user_id: int | None = None):
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    if user_id is None:
        cursor.execute(
            "SELECT id, user_id, pokemon_id, pokemon_name, level, pokemon_bond, in_camp, camp_start_time, camp_end_time "
            "FROM user_pokemon WHERE id = ?",
            (pokemon_id,),
        )
    else:
        cursor.execute(
            "SELECT id, user_id, pokemon_id, pokemon_name, level, pokemon_bond, in_camp, camp_start_time, camp_end_time "
            "FROM user_pokemon WHERE id = ? AND user_id = ?",
            (pokemon_id, user_id),
        )
    row = cursor.fetchone()
    conn.close()
    return row

def is_pokemon_in_camp(pokemon_id: int) -> bool:
    row = _camp_get_pokemon_row(pokemon_id)
    return bool(row and row[6])

def _camp_name(pokemon_id: int, name: str) -> str:
    return f"{name} [In Camp]" if is_pokemon_in_camp(pokemon_id) else name

def _camp_get_user_active(user_id: int):
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        """SELECT user_id, camp_pokemon_id, camp_start_time, camp_end_time, camp_cooldown_end,
                  camp_gift_schedule, camp_gifts_given, last_gift_time, camp_cooldown_notified
           FROM users WHERE user_id = ?""",
        (user_id,),
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    data = {
        "user_id": row[0],
        "camp_pokemon_id": row[1] or 0,
        "camp_start_time": row[2] or 0,
        "camp_end_time": row[3] or 0,
        "camp_cooldown_end": row[4] or 0,
        "camp_gift_schedule": row[5] or "[]",
        "camp_gifts_given": row[6] or 0,
        "last_gift_time": row[7] or 0,
        "camp_cooldown_notified": row[8] or 0,
    }
    try:
        data["camp_gift_schedule"] = json.loads(data["camp_gift_schedule"] or "[]")
    except Exception:
        data["camp_gift_schedule"] = []
    return data

def _camp_is_active(user_id: int) -> bool:
    data = _camp_get_user_active(user_id)
    return bool(data and data["camp_pokemon_id"] and data["camp_end_time"] > _camp_now_ts())

def _camp_in_cooldown(user_id: int) -> bool:
    data = _camp_get_user_active(user_id)
    return bool(data and data["camp_cooldown_end"] > _camp_now_ts())

def _camp_generate_schedule(start_ts: int) -> list[int]:
    total = random.randint(CAMP_GIFT_MIN, CAMP_GIFT_MAX)
    first_day = random.randint(3, 4)
    second_day = max(3, total - first_day)
    if first_day + second_day != total:
        second_day = total - first_day
    first_day = max(3, min(4, first_day))
    second_day = max(3, min(4, second_day))
    if first_day + second_day != total:
        total = first_day + second_day

    schedule = []
    windows = [
        (start_ts, start_ts + 24 * 60 * 60, first_day),
        (start_ts + 24 * 60 * 60, start_ts + 48 * 60 * 60, second_day),
    ]
    for win_start, win_end, count in windows:
        count = max(1, count)
        low = win_start + 30 * 60
        high = max(low + 60, win_end - 30 * 60)
        points = sorted(random.randint(low, high) for _ in range(count))
        schedule.extend(points)
    return sorted(schedule)

def _camp_mega_stone_for(species_name: str) -> str | None:
    stones = MEGA_STONES.get((species_name or "").lower())
    if not stones:
        return None
    return random.choice(stones)

async def _camp_send_dm(bot, user_id: int, text: str):
    try:
        await bot.send_message(chat_id=user_id, text=text)
    except Exception as e:
        logger.error(f"Camp DM failed for {user_id}: {e}")

async def _camp_distribute_due_rewards(application: Application):
    now = _camp_now_ts()
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        """SELECT user_id, camp_pokemon_id, camp_start_time, camp_end_time, camp_cooldown_end,
                  camp_gift_schedule, camp_gifts_given, last_gift_time, camp_cooldown_notified
           FROM users
           WHERE camp_pokemon_id != 0 OR camp_cooldown_end != 0"""
    )
    users = cursor.fetchall()
    conn.close()

    for row in users:
        user_id, camp_pokemon_id, camp_start_time, camp_end_time, camp_cooldown_end, schedule_json, gifts_given, last_gift_time, cooldown_notified = row
        camp_pokemon_id = camp_pokemon_id or 0
        camp_start_time = camp_start_time or 0
        camp_end_time = camp_end_time or 0
        camp_cooldown_end = camp_cooldown_end or 0
        gifts_given = gifts_given or 0
        last_gift_time = last_gift_time or 0
        cooldown_notified = cooldown_notified or 0
        try:
            schedule = json.loads(schedule_json or "[]")
        except Exception:
            schedule = []

        if camp_pokemon_id and camp_end_time and now >= camp_end_time:
            p_row = _camp_get_pokemon_row(camp_pokemon_id, user_id)
            if p_row and p_row[6]:
                pokemon_name = p_row[3]
                bond_gain = random.randint(300, 500)
                new_bond = min(10000, (p_row[5] or 0) + bond_gain)

                conn = sqlite3.connect("trainers.db")
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE user_pokemon SET in_camp = 0, camp_start_time = 0, camp_end_time = 0, pokemon_bond = ? WHERE id = ? AND user_id = ?",
                    (new_bond, camp_pokemon_id, user_id),
                )
                cursor.execute(
                    """UPDATE users
                       SET camp_pokemon_id = 0,
                           camp_start_time = 0,
                           camp_end_time = 0,
                           camp_gift_schedule = '[]',
                           camp_gifts_given = 0,
                           last_gift_time = 0,
                           camp_cooldown_end = ?,
                           camp_cooldown_notified = 0
                       WHERE user_id = ?""",
                    (now + CAMP_COOLDOWN_SECONDS, user_id),
                )
                conn.commit()
                conn.close()
                await _camp_send_dm(application.bot, user_id, f"Your {pokemon_name} gained {bond_gain} Bond!\n\nNow you can use Camp again after a week.")
            continue

        if camp_pokemon_id and schedule and camp_end_time and now < camp_end_time:
            due = [ts for ts in schedule if ts <= now]
            if not due:
                continue

            p_row = _camp_get_pokemon_row(camp_pokemon_id, user_id)
            if not p_row:
                continue
            pokemon_name = p_row[3]
            species_name = p_row[2]

            for ts in due:
                mega_stone = _camp_mega_stone_for(species_name)
                if mega_stone:
                    reward_text = f"1 {mega_stone}"
                    conn = sqlite3.connect("trainers.db")
                    cursor = conn.cursor()
                    cursor.execute(
                        "INSERT INTO user_stones (user_id, stone_name, quantity) VALUES (?, ?, 1) "
                        "ON CONFLICT(user_id, stone_name) DO UPDATE SET quantity = quantity + 1",
                        (user_id, mega_stone),
                    )
                else:
                    reward_kind = random.choice([
                        "pokeballs", "greatballs", "ultraballs", "repeatballs", "nestballs",
                        "duskballs", "candy", "berry", "vitamin", "boost", "nova_rupee"
                    ])
                    conn = sqlite3.connect("trainers.db")
                    cursor = conn.cursor()
                    if reward_kind == "pokeballs":
                        amt = random.randint(5, 25)
                        reward_text = f"{amt} Regular Balls"
                        cursor.execute("UPDATE users SET pokeballs = COALESCE(pokeballs, 0) + ? WHERE user_id = ?", (amt, user_id))
                    elif reward_kind == "greatballs":
                        amt = random.randint(3, 15)
                        reward_text = f"{amt} Great Balls"
                        cursor.execute("UPDATE users SET greatballs = COALESCE(greatballs, 0) + ? WHERE user_id = ?", (amt, user_id))
                    elif reward_kind == "ultraballs":
                        amt = random.randint(1, 10)
                        reward_text = f"{amt} Ultra Balls"
                        cursor.execute("UPDATE users SET ultraballs = COALESCE(ultraballs, 0) + ? WHERE user_id = ?", (amt, user_id))
                    elif reward_kind == "repeatballs":
                        amt = random.randint(1, 8)
                        reward_text = f"{amt} Repeat Balls"
                        cursor.execute("UPDATE users SET repeatballs = COALESCE(repeatballs, 0) + ? WHERE user_id = ?", (amt, user_id))
                    elif reward_kind == "nestballs":
                        amt = random.randint(1, 8)
                        reward_text = f"{amt} Nest Balls"
                        cursor.execute("UPDATE users SET nestballs = COALESCE(nestballs, 0) + ? WHERE user_id = ?", (amt, user_id))
                    elif reward_kind == "duskballs":
                        amt = random.randint(1, 6)
                        reward_text = f"{amt} Dusk Balls"
                        cursor.execute("UPDATE users SET duskballs = COALESCE(duskballs, 0) + ? WHERE user_id = ?", (amt, user_id))
                    elif reward_kind == "candy":
                        amt = random.randint(1, 3)
                        reward_text = f"{amt} Rare Candy"
                        cursor.execute("UPDATE users SET candy = COALESCE(candy, 0) + ? WHERE user_id = ?", (amt, user_id))
                    elif reward_kind == "berry":
                        amt = random.randint(1, 4)
                        reward_text = f"{amt} Berry"
                        cursor.execute("UPDATE users SET berry = COALESCE(berry, 0) + ? WHERE user_id = ?", (amt, user_id))
                    elif reward_kind == "vitamin":
                        amt = random.randint(1, 2)
                        reward_text = f"{amt} Vitamin"
                        cursor.execute("UPDATE users SET vitamin = COALESCE(vitamin, 0) + ? WHERE user_id = ?", (amt, user_id))
                    elif reward_kind == "boost":
                        amt = random.randint(1, 2)
                        reward_text = f"{amt} Boost"
                        cursor.execute("UPDATE users SET boost = COALESCE(boost, 0) + ? WHERE user_id = ?", (amt, user_id))
                    else:
                        amt = random.randint(100, 800)
                        reward_text = f"{amt} NovaRupees"
                        cursor.execute("UPDATE users SET nova_rupee = COALESCE(nova_rupee, 0) + ? WHERE user_id = ?", (amt, user_id))

                remaining_schedule = [x for x in schedule if x > ts]
                cursor.execute(
                    "UPDATE users SET camp_gift_schedule = ?, camp_gifts_given = camp_gifts_given + 1, last_gift_time = ? WHERE user_id = ?",
                    (json.dumps(remaining_schedule), ts, user_id),
                )
                conn.commit()
                conn.close()
                schedule = remaining_schedule
                await _camp_send_dm(application.bot, user_id, f"yay! Your {pokemon_name} found:\n\n{reward_text}")
                if not schedule:
                    break

        if camp_cooldown_end and now >= camp_cooldown_end and not cooldown_notified:
            await _camp_send_dm(application.bot, user_id, "Your Camp cooldown is over!\n\nYou can now send another Pokémon to Camp.")
            conn = sqlite3.connect("trainers.db")
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET camp_cooldown_notified = 1 WHERE user_id = ?", (user_id,))
            conn.commit()
            conn.close()

async def camp_background_task(application: Application):
    while True:
        try:
            await _camp_distribute_due_rewards(application)
        except Exception as e:
            logger.error(f"Camp monitor error: {e}")
        await asyncio.sleep(60)

def _camp_get_selected_rows(user_id: int, pokemon_name: str) -> list:
    return find_duplicate_pokemon(user_id, pokemon_name)

def _camp_build_selection_text(rows: list, page: int, pokemon_name: str) -> str:
    total = len(rows)
    total_pages = max(1, math.ceil(total / CAMP_SELECT_PAGE_SIZE))
    offset = (page - 1) * CAMP_SELECT_PAGE_SIZE
    page_rows = rows[offset: offset + CAMP_SELECT_PAGE_SIZE]
    lines = ["Send to Camp — which Pokémon:\n"]
    for i, row in enumerate(page_rows, start=1):
        idx = offset + i
        # row[0]=id, row[2]=pokemon_name, row[4]=level (find_duplicate_pokemon schema)
        camp_tag = " [In Camp]" if is_pokemon_in_camp(row[0]) else ""
        lines.append(f"{idx}. {row[2]}{camp_tag} - {row[3]}")
    lines.append(f"\nPage: {page}/{total_pages}")
    return "\n".join(lines)

def _camp_build_selection_keyboard(rows: list, page: int, pokemon_name: str) -> InlineKeyboardMarkup:
    total = len(rows)
    total_pages = max(1, math.ceil(total / CAMP_SELECT_PAGE_SIZE))
    offset = (page - 1) * CAMP_SELECT_PAGE_SIZE
    page_rows = rows[offset: offset + CAMP_SELECT_PAGE_SIZE]
    keyboard = []
    row_buttons = []
    for i, row in enumerate(page_rows, start=1):
        idx = offset + i
        row_buttons.append(InlineKeyboardButton(f"[{idx}]", callback_data=f"camp_pick:{row[0]}:{page}"))
        if len(row_buttons) == 5:
            keyboard.append(row_buttons)
            row_buttons = []
    if row_buttons:
        keyboard.append(row_buttons)
    nav = []
    if page > 1:
        nav.append(InlineKeyboardButton("⬅️", callback_data=f"camp_page:{pokemon_name}:{page-1}"))
    if page < total_pages:
        nav.append(InlineKeyboardButton("➡️", callback_data=f"camp_page:{pokemon_name}:{page+1}"))
    if nav:
        keyboard.append(nav)
    return InlineKeyboardMarkup(keyboard)

async def _camp_send_confirmation(reply_fn, pokemon_name: str):
    text = (
        "The instructions of camp is given below:\n\n"
        f"You have to give your {pokemon_name} to us and you cannot use the {pokemon_name} for 2 days during battle, trades, stats.\n\n"
        f"It's like losing that pokemon for 2 days.\n\n"
        "The benefits:\n\n"
        "• It will increase the bond with your Pokémon\n\n"
        "• It will decrease miss chances during battle\n\n"
        "• It will increase critical hit chances during battle\n\n"
        "• In some major cases, if your luck is good then the Pokémon will find gifts for you\n\n"
        "Now are you sure you wanna daycare your pokemon?\n\n"
        "If you want your pokemon urgent then you can just do /leavecamp"
    )
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("Yes", callback_data="camp_yes")]])
    await reply_fn(text, reply_markup=keyboard)

async def camp_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if chat.type != "private":
        me = await context.bot.get_me()
        button = InlineKeyboardButton("Go in Private", url=f"https://t.me/{me.username}")
        await update.message.reply_text(
            "It's only works in bot's private chat!",
            reply_markup=InlineKeyboardMarkup([[button]])
        )
        return

    if not is_registered(user.id):
        await update.message.reply_text("❌ You need to register first. Use /start")
        return

    if _camp_is_active(user.id):
        data = _camp_get_user_active(user.id)
        remaining = _camp_remaining((data["camp_end_time"] or 0) - _camp_now_ts())
        await update.message.reply_text(f"Your Pokémon is already in Camp.\nRemaining time: {remaining}")
        return

    if _camp_in_cooldown(user.id):
        data = _camp_get_user_active(user.id)
        remaining = _camp_remaining((data["camp_cooldown_end"] or 0) - _camp_now_ts())
        await update.message.reply_text(f"Camp is on cooldown.\nRemaining time:\n{remaining}")
        return

    msg = await update.message.reply_text(
        "You wanna go on a camp with your Pokemon \nSend the name of the pokemon replying this msg."
    )
    context.user_data[f"camp_prompt_msg_id_{user.id}"] = msg.message_id
    context.user_data[f"camp_prompt_chat_id_{user.id}"] = chat.id

async def camp_name_reply(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if update.effective_chat.type != "private":
        return
    pending_msg_id = context.user_data.get(f"camp_prompt_msg_id_{user.id}")
    pending_chat_id = context.user_data.get(f"camp_prompt_chat_id_{user.id}")
    if not pending_msg_id or not pending_chat_id:
        return
    if not update.message.reply_to_message or update.message.reply_to_message.message_id != pending_msg_id:
        return
    if update.effective_chat.id != pending_chat_id:
        return

    if _camp_is_active(user.id):
        await update.message.reply_text("Your Pokémon is already in Camp.")
        return
    if _camp_in_cooldown(user.id):
        data = _camp_get_user_active(user.id)
        remaining = _camp_remaining((data["camp_cooldown_end"] or 0) - _camp_now_ts())
        await update.message.reply_text(f"Camp is on cooldown.\nRemaining time:\n{remaining}")
        return

    pokemon_name = update.message.text.strip()
    rows = _camp_get_selected_rows(user.id, pokemon_name)
    if not rows:
        await update.message.reply_text(f"❌ You don't own a Pokémon named {pokemon_name}.")
        return

    context.user_data[f"camp_pending_name_{user.id}"] = pokemon_name

    if len(rows) > 1:
        text = _camp_build_selection_text(rows, 1, pokemon_name.lower())
        keyboard = _camp_build_selection_keyboard(rows, 1, pokemon_name.lower())
        await update.message.reply_text(text, reply_markup=keyboard)
        return

    row = rows[0]
    context.user_data[f"camp_selected_{user.id}"] = {"pkmn_id": row[0], "pkmn_name": row[2]}
    await _camp_send_confirmation(update.message.reply_text, row[2])

async def camp_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = query.from_user
    parts = query.data.split(":")
    if len(parts) != 3:
        await query.answer()
        return
    pkmn_db_id = int(parts[1])
    # Ownership check: the pokemon must belong to this user
    row_check = _camp_get_pokemon_row(pkmn_db_id)
    if row_check and not await validate_owner(query, row_check[1]):
        return
    await query.answer()
    row = _camp_get_pokemon_row(pkmn_db_id, user.id)
    if not row:
        await query.answer("Pokémon not found.", show_alert=True)
        return
    context.user_data[f"camp_selected_{user.id}"] = {"pkmn_id": pkmn_db_id, "pkmn_name": row[3]}
    await query.edit_message_text(
        f"Selected {row[3]}.\n\n"
        "The instructions of camp is given below:\n\n"
        f"You have to give your {row[3]} to us and you cannot use the {row[3]} for 2 days during battle, trades, stats.\n\n"
        f"It's like losing that pokemon for 2 days.\n\n"
        "The benefits:\n\n"
        "• It will increase the bond with your Pokémon\n\n"
        "• It will decrease miss chances during battle\n\n"
        "• It will increase critical hit chances during battle\n\n"
        "• In some major cases, if your luck is good then the Pokémon will find gifts for you\n\n"
        "Now are you sure you wanna daycare your pokemon?\n\n"
        "If you want your pokemon urgent then you can just do /leavecamp",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Yes", callback_data="camp_yes")]])
    )

async def camp_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = query.from_user
    parts = query.data.split(":")
    if len(parts) != 3:
        await query.answer()
        return
    pokemon_name = parts[1]
    page = int(parts[2])
    # Ownership: only the trainer who owns pokemon with this name may paginate
    rows = _camp_get_selected_rows(user.id, pokemon_name)
    if not rows:
        await query.answer("No Pokémon found.", show_alert=True)
        return
    await query.answer()
    total_pages = max(1, math.ceil(len(rows) / CAMP_SELECT_PAGE_SIZE))
    if page < 1 or page > total_pages:
        await query.answer("Invalid page.", show_alert=True)
        return
    text = _camp_build_selection_text(rows, page, pokemon_name)
    keyboard = _camp_build_selection_keyboard(rows, page, pokemon_name)
    await query.edit_message_text(text, reply_markup=keyboard)

async def camp_yes_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = query.from_user
    await query.answer()
    selected = context.user_data.get(f"camp_selected_{user.id}")
    if not selected:
        # If session belongs to someone else it simply won't exist under this user's key
        await query.answer("Camp selection expired.", show_alert=True)
        return
    pkmn_id = selected["pkmn_id"]
    row = _camp_get_pokemon_row(pkmn_id, user.id)
    if not row:
        await query.answer("Pokémon not found.", show_alert=True)
        return
    if row[6]:
        await query.answer("This Pokémon is already in the Camp.", show_alert=True)
        return
    if _camp_is_active(user.id):
        await query.answer("You already have an active Camp.", show_alert=True)
        return
    if _camp_in_cooldown(user.id):
        data = _camp_get_user_active(user.id)
        remaining = _camp_remaining((data["camp_cooldown_end"] or 0) - _camp_now_ts())
        await query.answer(f"Camp is on cooldown. {remaining}", show_alert=True)
        return

    start_ts = _camp_now_ts()
    end_ts = start_ts + CAMP_DURATION_SECONDS
    schedule = _camp_generate_schedule(start_ts)

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        """UPDATE users
           SET camp_pokemon_id = ?, camp_start_time = ?, camp_end_time = ?,
               camp_gift_schedule = ?, camp_gifts_given = 0, last_gift_time = 0,
               camp_cooldown_notified = 0
           WHERE user_id = ?""",
        (pkmn_id, start_ts, end_ts, json.dumps(schedule), user.id),
    )
    cursor.execute(
        "UPDATE user_pokemon SET in_camp = 1, camp_start_time = ?, camp_end_time = ?, pokemon_bond = COALESCE(pokemon_bond, 0) WHERE id = ? AND user_id = ?",
        (start_ts, end_ts, pkmn_id, user.id),
    )
    conn.commit()
    conn.close()

    await context.bot.send_photo(
        chat_id=user.id,
        photo="https://files.catbox.moe/pjsc5d.jpg",
        caption=(
            f"You Dropped Your {row[3]} For The Camp For 2 Days!\n\n"
            "Now you can begin your journey once again.\n\n"
            f"Now the {row[3]} will find some gifts for you.\n\n"
            "Your bond increases by sending Pokémon to camp."
        )
    )
    context.user_data.pop(f"camp_selected_{user.id}", None)
    context.user_data.pop(f"camp_pending_name_{user.id}", None)
    context.user_data.pop(f"camp_prompt_msg_id_{user.id}", None)
    context.user_data.pop(f"camp_prompt_chat_id_{user.id}", None)

async def leavecamp(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if update.effective_chat.type != "private":
        await update.message.reply_text("This command must be used in private chat.")
        return
    data = _camp_get_user_active(user.id)
    if not data or not data["camp_pokemon_id"]:
        await update.message.reply_text("You don't have any Pokémon in Camp.")
        return

    p_row = _camp_get_pokemon_row(data["camp_pokemon_id"], user.id)
    pokemon_name = p_row[3] if p_row else "your Pokémon"

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE user_pokemon SET in_camp = 0, camp_start_time = 0, camp_end_time = 0 WHERE id = ? AND user_id = ?", (data["camp_pokemon_id"], user.id))
    cursor.execute(
        """UPDATE users
           SET camp_pokemon_id = 0, camp_start_time = 0, camp_end_time = 0,
               camp_gift_schedule = '[]', camp_gifts_given = 0, last_gift_time = 0,
               camp_cooldown_end = ?, camp_cooldown_notified = 0
           WHERE user_id = ?""",
        (_camp_now_ts() + CAMP_COOLDOWN_SECONDS, user.id),
    )
    conn.commit()
    conn.close()

    context.user_data.pop(f"camp_selected_{user.id}", None)
    await update.message.reply_text(f"You took {pokemon_name} back from Camp.")

# Type emojis for Battle UI mapping
TYPE_EMOJIS = {
    "normal": "🔘", "fighting": "🥊", "flying": "🪽", "poison": "☣️",
    "ground": "⛰", "rock": "🪨", "bug": "🐛", "ghost": "👻",
    "steel": "⚙️", "fire": "🔥", "water": "💧", "grass": "🌿",
    "electric": "⚡", "psychic": "🔮", "ice": "❄️", "dragon": "🐉",
    "dark": "🌑", "fairy": "🧚‍♀️", "stellar": "🌟"
}

# Type effectiveness chart for calculating weaknesses, resistances, and immunities
TYPE_CHART = {
    "normal": {"rock": 0.5, "ghost": 0, "steel": 0.5},
    "fire": {"fire": 0.5, "water": 0.5, "grass": 2.0, "ice": 2.0, "bug": 2.0, "rock": 0.5, "dragon": 0.5, "steel": 2.0},
    "water": {"fire": 2.0, "water": 0.5, "grass": 0.5, "ground": 2.0, "rock": 2.0, "dragon": 0.5},
    "electric": {"water": 2.0, "electric": 0.5, "grass": 0.5, "ground": 0, "flying": 2.0, "dragon": 0.5},
    "grass": {"fire": 0.5, "water": 2.0, "grass": 0.5, "poison": 0.5, "ground": 2.0, "flying": 0.5, "bug": 0.5, "rock": 2.0, "dragon": 0.5, "steel": 0.5},
    "ice": {"fire": 0.5, "water": 0.5, "grass": 2.0, "ice": 0.5, "ground": 2.0, "flying": 2.0, "dragon": 2.0, "steel": 0.5},
    "fighting": {"normal": 2.0, "ice": 2.0, "poison": 0.5, "flying": 0.5, "psychic": 0.5, "bug": 0.5, "rock": 2.0, "ghost": 0, "dark": 2.0, "steel": 2.0, "fairy": 0.5},
    "poison": {"grass": 2.0, "poison": 0.5, "ground": 0.5, "rock": 0.5, "ghost": 0.5, "steel": 0, "fairy": 2.0},
    "ground": {"fire": 2.0, "electric": 2.0, "grass": 0.5, "poison": 2.0, "flying": 0, "bug": 0.5, "rock": 2.0, "steel": 2.0},
    "flying": {"electric": 0.5, "grass": 2.0, "fighting": 2.0, "bug": 2.0, "rock": 0.5, "steel": 0.5},
    "psychic": {"fighting": 2.0, "poison": 2.0, "psychic": 0.5, "dark": 0, "steel": 0.5},
    "bug": {"fire": 0.5, "grass": 2.0, "fighting": 0.5, "poison": 0.5, "flying": 0.5, "psychic": 2.0, "ghost": 0.5, "dark": 2.0, "steel": 0.5, "fairy": 0.5},
    "rock": {"fire": 2.0, "ice": 2.0, "fighting": 0.5, "ground": 0.5, "flying": 2.0, "bug": 2.0, "steel": 0.5},
    "ghost": {"normal": 0, "psychic": 2.0, "ghost": 2.0, "dark": 0.5},
    "dragon": {"dragon": 2.0, "steel": 0.5, "fairy": 0},
    "dark": {"fighting": 0.5, "psychic": 2.0, "ghost": 2.0, "dark": 0.5, "fairy": 0.5},
    "steel": {"fire": 0.5, "water": 0.5, "electric": 0.5, "ice": 2.0, "rock": 2.0, "steel": 0.5, "fairy": 2.0},
    "fairy": {"fire": 0.5, "fighting": 2.0, "poison": 0.5, "dragon": 2.0, "dark": 2.0, "steel": 0.5}
}

# Nature Data
NATURES = {
    "Lonely": {"boost": "attack", "nerf": "defense"},
    "Adamant": {"boost": "attack", "nerf": "special-attack"},
    "Naughty": {"boost": "attack", "nerf": "special-defense"},
    "Brave": {"boost": "attack", "nerf": "speed"},
    "Bold": {"boost": "defense", "nerf": "attack"},
    "Impish": {"boost": "defense", "nerf": "special-attack"},
    "Lax": {"boost": "defense", "nerf": "special-defense"},
    "Relaxed": {"boost": "defense", "nerf": "speed"},
    "Modest": {"boost": "special-attack", "nerf": "attack"},
    "Mild": {"boost": "special-attack", "nerf": "defense"},
    "Rash": {"boost": "special-attack", "nerf": "special-defense"},
    "Quiet": {"boost": "special-attack", "nerf": "speed"},
    "Calm": {"boost": "special-defense", "nerf": "attack"},
    "Gentle": {"boost": "special-defense", "nerf": "defense"},
    "Careful": {"boost": "special-defense", "nerf": "special-attack"},
    "Sassy": {"boost": "special-defense", "nerf": "speed"},
    "Timid": {"boost": "speed", "nerf": "attack"},
    "Hasty": {"boost": "speed", "nerf": "defense"},
    "Jolly": {"boost": "speed", "nerf": "special-attack"},
    "Naive": {"boost": "speed", "nerf": "special-defense"},
    "Hardy": {"boost": "none", "nerf": "none"},
    "Docile": {"boost": "none", "nerf": "none"},
    "Bashful": {"boost": "none", "nerf": "none"},
    "Quirky": {"boost": "none", "nerf": "none"},
    "Serious": {"boost": "none", "nerf": "none"}
}

def _weighted_iv_roll() -> int:
    """
    Returns a single IV (0–31) using a weighted distribution that favours
    mid-to-high values while keeping perfect 31s rare.

    Approximate per-stat weight breakdown:
      0–10   →  ~10 %   (low IVs are uncommon)
      11–20  →  ~40 %   (mid IVs are the most common)
      21–30  →  ~45 %   (high IVs are fairly common)
      31     →   ~5 %   (perfect IV stays rare)

    With 6 independent rolls this produces the following approximate
    total-IV distribution:
      0–80   →  rare      (~5 %)
      81–120 →  common    (~35 %)
      121–140→  uncommon  (~30 %)
      141–160→  very rare (~20 %)
      161–185→  extreme   (~9 %)
      186    →  near-zero (~1 %)
    """
    # Build population & weights once per call (negligible cost)
    population = list(range(0, 32))          # 0 .. 31
    weights = []
    for iv in population:
        if iv <= 10:
            w = 0.6          # low — uncommon
        elif iv <= 20:
            w = 3.0          # mid — most common bucket
        elif iv <= 30:
            w = 4.0          # high — fairly common
        else:                # iv == 31
            w = 1.5          # perfect — rare but not impossible
        weights.append(w)
    return random.choices(population, weights=weights, k=1)[0]

def generate_random_ivs():
    return {
        "hp":             _weighted_iv_roll(),
        "attack":         _weighted_iv_roll(),
        "defense":        _weighted_iv_roll(),
        "special-attack": _weighted_iv_roll(),
        "special-defense":_weighted_iv_roll(),
        "speed":          _weighted_iv_roll(),
    }

def get_nature_modifier(nature, stat_name):
    if nature not in NATURES:
        return 1.0
    n = NATURES[nature]
    if n["boost"] == stat_name:
        return 1.1
    if n["nerf"] == stat_name:
        return 0.9
    return 1.0

def init_db():
    """Initializes the SQLite database and creates the users table if it doesn't exist."""
    conn = sqlite3.connect("t1727372828728stereolodu8.db")
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            trainer_name TEXT,
            starter TEXT,
            starter_level INTEGER DEFAULT 5,
            pokeballs INTEGER DEFAULT 0,
            nova_rupee INTEGER,
            beginner_crate INTEGER,
            current_region TEXT DEFAULT 'Kanto',
            exp INTEGER DEFAULT 0,
            candy INTEGER DEFAULT 0,
            vitamin INTEGER DEFAULT 0,
            boost INTEGER DEFAULT 0,
            berry INTEGER DEFAULT 0,
            greatballs INTEGER DEFAULT 0,
            ultraballs INTEGER DEFAULT 0,
            active_pokemon_id INTEGER DEFAULT 0,
            repeatballs INTEGER DEFAULT 0,
            nestballs INTEGER DEFAULT 0,
            duskballs INTEGER DEFAULT 0,
            master_ball INTEGER DEFAULT 0
        )
    """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS user_pokemon (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            pokemon_id TEXT,
            pokemon_name TEXT,
            level INTEGER,
            exp INTEGER DEFAULT 0,
            nature TEXT,
            iv_hp INTEGER, iv_atk INTEGER, iv_def INTEGER, iv_spa INTEGER, iv_spd INTEGER, iv_spe INTEGER,
            ev_hp INTEGER DEFAULT 0, ev_atk INTEGER DEFAULT 0, ev_def INTEGER DEFAULT 0, ev_spa INTEGER DEFAULT 0, ev_spd INTEGER DEFAULT 0, ev_spe INTEGER DEFAULT 0,
            moves TEXT,
            is_active INTEGER DEFAULT 0
        )
        """
    )
    # Safely alter table for existing databases to support new features
    cols = [
        "current_region TEXT DEFAULT 'Kanto'", "exp INTEGER DEFAULT 0", "candy INTEGER DEFAULT 0",
        "vitamin INTEGER DEFAULT 0", "boost INTEGER DEFAULT 0", "berry INTEGER DEFAULT 0",
        "greatballs INTEGER DEFAULT 0", "ultraballs INTEGER DEFAULT 0", "starter_level INTEGER DEFAULT 5",
        "active_pokemon_id INTEGER DEFAULT 0", "repeatballs INTEGER DEFAULT 0", "nestballs INTEGER DEFAULT 0",
        "duskballs INTEGER DEFAULT 0", "master_ball INTEGER DEFAULT 0"
    ]
    # Add boosted_stats column to user_pokemon if not present
    try:
        cursor.execute("ALTER TABLE user_pokemon ADD COLUMN boosted_stats TEXT DEFAULT '[]'")
    except sqlite3.OperationalError:
        pass
    for _camp_col in [
        "pokemon_bond INTEGER DEFAULT 0",
        "in_camp INTEGER DEFAULT 0",
        "camp_start_time INTEGER DEFAULT 0",
        "camp_end_time INTEGER DEFAULT 0",
    ]:
        try:
            cursor.execute(f"ALTER TABLE user_pokemon ADD COLUMN {_camp_col}")
        except sqlite3.OperationalError:
            pass
    for col in cols:
        try:
            cursor.execute(f"ALTER TABLE users ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass
        
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY
        )
        """
    )
    conn.commit()
    conn.close()

    # Apply the same logic to trainers.db
    conn_trainers = sqlite3.connect("trainers.db")
    cursor_trainers = conn_trainers.cursor()
    cursor_trainers.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            trainer_name TEXT,
            starter TEXT,
            starter_level INTEGER DEFAULT 5,
            pokeballs INTEGER DEFAULT 0,
            nova_rupee INTEGER,
            beginner_crate INTEGER,
            current_region TEXT DEFAULT 'Kanto',
            exp INTEGER DEFAULT 0,
            candy INTEGER DEFAULT 0,
            vitamin INTEGER DEFAULT 0,
            boost INTEGER DEFAULT 0,
            berry INTEGER DEFAULT 0,
            greatballs INTEGER DEFAULT 0,
            ultraballs INTEGER DEFAULT 0,
            active_pokemon_id INTEGER DEFAULT 0,
            repeatballs INTEGER DEFAULT 0,
            nestballs INTEGER DEFAULT 0,
            duskballs INTEGER DEFAULT 0,
            master_ball INTEGER DEFAULT 0
        )
    """
    )
    cursor_trainers.execute(
        """
        CREATE TABLE IF NOT EXISTS user_pokemon (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            pokemon_id TEXT,
            pokemon_name TEXT,
            level INTEGER,
            exp INTEGER DEFAULT 0,
            nature TEXT,
            iv_hp INTEGER, iv_atk INTEGER, iv_def INTEGER, iv_spa INTEGER, iv_spd INTEGER, iv_spe INTEGER,
            ev_hp INTEGER DEFAULT 0, ev_atk INTEGER DEFAULT 0, ev_def INTEGER DEFAULT 0, ev_spa INTEGER DEFAULT 0, ev_spd INTEGER DEFAULT 0, ev_spe INTEGER DEFAULT 0,
            moves TEXT,
            is_active INTEGER DEFAULT 0
        )
        """
    )
    for col in cols:
        try:
            cursor_trainers.execute(f"ALTER TABLE users ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass

    cursor_trainers.execute(
        """
        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY
        )
        """
    )
    # Squad System Table
    cursor_trainers.execute(
        """
        CREATE TABLE IF NOT EXISTS user_squads (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            team_name TEXT,
            pokemon_ids TEXT DEFAULT '[]',
            is_active INTEGER DEFAULT 0
        )
        """
    )

    # Redeem Code Tables
    cursor_trainers.execute(
        """
        CREATE TABLE IF NOT EXISTS redeem_codes (
            code TEXT PRIMARY KEY,
            rewards TEXT NOT NULL,
            usage_count INTEGER DEFAULT 0,
            usage_limit INTEGER,
            created_by INTEGER,
            created_at INTEGER
        )
        """
    )
    cursor_trainers.execute(
        """
        CREATE TABLE IF NOT EXISTS redeem_claims (
            user_id INTEGER NOT NULL,
            code TEXT NOT NULL,
            PRIMARY KEY (user_id, code)
        )
        """
    )
    # Evolution / Mega Stone inventory table
    cursor_trainers.execute(
        """
        CREATE TABLE IF NOT EXISTS user_stones (
            user_id INTEGER NOT NULL,
            stone_name TEXT NOT NULL,
            quantity INTEGER DEFAULT 0,
            PRIMARY KEY (user_id, stone_name)
        )
        """
    )

    # User settings for novapoke system
    cursor_trainers.execute(
        """
        CREATE TABLE IF NOT EXISTS user_settings (
            user_id INTEGER PRIMARY KEY,
            sort_mode TEXT DEFAULT 'level',
            sort_order TEXT DEFAULT 'desc',
            display_mode TEXT DEFAULT 'nature',
            show_numbering INTEGER DEFAULT 1
        )
        """
    )
    # Add caught_at column to user_pokemon if not present
    try:
        cursor_trainers.execute("ALTER TABLE user_pokemon ADD COLUMN caught_at INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    # Safari persistent daily-usage columns (survive bot/VPS restarts)
    for _safari_col in [
        "safari_last_cycle TEXT DEFAULT ''",
        "safari_daily_used INTEGER DEFAULT 0",
    ]:
        try:
            cursor_trainers.execute(f"ALTER TABLE users ADD COLUMN {_safari_col}")
        except sqlite3.OperationalError:
            pass

    # Battle lock column — prevents trainers from starting multiple wild battles at once
    try:
        cursor_trainers.execute("ALTER TABLE users ADD COLUMN active_battle INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    # Add boosted_stats column to user_pokemon if not present
    try:
        cursor_trainers.execute("ALTER TABLE user_pokemon ADD COLUMN boosted_stats TEXT DEFAULT '[]'")
    except sqlite3.OperationalError:
        pass
    for _camp_col in [
        "pokemon_bond INTEGER DEFAULT 0",
        "in_camp INTEGER DEFAULT 0",
        "camp_start_time INTEGER DEFAULT 0",
        "camp_end_time INTEGER DEFAULT 0",
    ]:
        try:
            cursor_trainers.execute(f"ALTER TABLE user_pokemon ADD COLUMN {_camp_col}")
        except sqlite3.OperationalError:
            pass
    for _user_camp_col in [
        "camp_pokemon_id INTEGER DEFAULT 0",
        "camp_start_time INTEGER DEFAULT 0",
        "camp_end_time INTEGER DEFAULT 0",
        "camp_cooldown_end INTEGER DEFAULT 0",
        "camp_gift_schedule TEXT DEFAULT '[]'",
        "camp_gifts_given INTEGER DEFAULT 0",
        "last_gift_time INTEGER DEFAULT 0",
        "camp_cooldown_notified INTEGER DEFAULT 0",
    ]:
        try:
            cursor_trainers.execute(f"ALTER TABLE users ADD COLUMN {_user_camp_col}")
        except sqlite3.OperationalError:
            pass

    # Trade sessions table (persistent audit log; active sessions also tracked in-memory)
    cursor_trainers.execute(
        """
        CREATE TABLE IF NOT EXISTS trade_sessions (
            trade_id TEXT PRIMARY KEY,
            initiator_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            pokemon_1 INTEGER,
            pokemon_2 INTEGER,
            initiator_accepted INTEGER DEFAULT 0,
            target_accepted INTEGER DEFAULT 0,
            created_at INTEGER NOT NULL
        )
        """
    )

    # Ensure head admin is always in the DB
    cursor_trainers.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (7124832846,))
    cursor_trainers.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (7753964339,))
    
    # Load dynamically registered admins into ADMIN_IDS
    cursor_trainers.execute("SELECT user_id FROM admins")
    for row in cursor_trainers.fetchall():
        if row[0] not in ADMIN_IDS:
            ADMIN_IDS.append(row[0])

    conn_trainers.commit()
    conn_trainers.close()
    # Initialize admin panel tables
    _ap_ensure_tables()

def is_registered(user_id):
    """Checks if a user is already registered in the database."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT trainer_name FROM users WHERE user_id = ?", (user_id,))
    result = cursor.fetchone()
    conn.close()
    return result

# ════════════════════════════════════ BATTLE LOCK HELPERS ════════════════════════════════════

def _is_in_battle(user_id: int) -> bool:
    """Returns True if the trainer currently has an active wild battle lock."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT active_battle FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    return bool(row and row[0])

def _set_battle_lock(user_id: int) -> None:
    """Marks the trainer as being in an active battle (persistent, survives restarts)."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET active_battle = 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()

def _clear_battle_lock(user_id: int) -> None:
    """Clears the trainer's active battle lock so they can start new hunts."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET active_battle = 0 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    # Also clean up in-memory battle tracking
    battle_last_activity.pop(user_id, None)
    battle_callback_last.pop(user_id, None)


def _check_battle_cooldown(user_id: int) -> bool:
    """Returns True if the trainer is allowed to act (cooldown elapsed).
    Side-effect: updates battle_callback_last[user_id] on success."""
    now = time.time()
    last = battle_callback_last.get(user_id, 0.0)
    if now - last < BATTLE_CALLBACK_COOLDOWN:
        return False
    battle_callback_last[user_id] = now
    return True


def _refresh_battle_activity(user_id: int) -> None:
    """Resets the inactivity timer for the trainer's current battle."""
    battle_last_activity[user_id] = time.time()

# ════════════════════════════════════ END BATTLE LOCK HELPERS ════════════════════════════════

def ensure_active_pokemon(user_id):
    """Fallback migration to ensure player has active pokemon assigned from starter."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT active_pokemon_id, starter, starter_level FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    if row and not row[0] and row[1]:
        # Generate new pokemon
        ivs = generate_random_ivs()
        nature = random.choice(list(NATURES.keys()))
        cursor.execute("""
            INSERT INTO user_pokemon 
            (user_id, pokemon_id, pokemon_name, level, nature, iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
        """, (user_id, row[1].lower(), row[1].capitalize(), row[2], nature, ivs["hp"], ivs["attack"], ivs["defense"], ivs["special-attack"], ivs["special-defense"], ivs["speed"]))
        new_id = cursor.lastrowid
        cursor.execute("UPDATE users SET active_pokemon_id = ? WHERE user_id = ?", (new_id, user_id))
        conn.commit()
    conn.close()

# ════════════════════════════════════ EXP, LEVEL UP & EVOLUTION MECHANICS ════════════════════════════════════

def get_required_exp(level):
    """Calculates the EXP required to reach the next level."""
    return int((level ** 1.5) * 50)

async def cleanup_expired_move_prompts(application: Application):
    """Background task to remove expired move learning prompts."""
    while True:
        now = time.time()
        expired_keys = []
        for pid, data in PENDING_MOVES.items():
            if now - data['timestamp'] > 600: # 10 minutes
                expired_keys.append(pid)
        
        for pid in expired_keys:
            data = PENDING_MOVES.pop(pid)
            try:
                await application.bot.edit_message_text(
                    chat_id=data['chat_id'],
                    message_id=data['message_id'],
                    text=f"❌ {data['pokemon_name']} did not learn {data['new_move']['name'].replace('-', ' ').title()}."
                )
            except Exception as e:
                logger.error(f"Failed to edit expired move prompt: {e}")
        
        await asyncio.sleep(30)

async def battle_timeout_task(application: Application):
    """Background task: ends wild battles that have been inactive for BATTLE_TIMEOUT_SECONDS."""
    while True:
        await asyncio.sleep(30)
        now = time.time()
        timed_out = [uid for uid, last in list(battle_last_activity.items())
                     if now - last >= BATTLE_TIMEOUT_SECONDS]
        for user_id in timed_out:
            battle_last_activity.pop(user_id, None)
            battle_callback_last.pop(user_id, None)
            # Retrieve in-memory user_data for this user_id if available
            user_data = None
            try:
                user_data = application.user_data.get(user_id)
            except Exception:
                pass
            wild_name = "The wild Pokémon"
            if user_data:
                state = user_data.get('battle_state')
                if state:
                    try:
                        wild_name = state['wild_info']['name']
                    except Exception:
                        pass
                # Clear all battle state
                user_data['battle_state'] = None
                user_data['active_hunt_msg_id'] = None
            _clear_battle_lock(user_id)
            try:
                await application.bot.send_message(
                    chat_id=user_id,
                    text=f"{wild_name} fled!"
                )
            except Exception as e:
                logger.warning(f"Battle timeout notification failed for {user_id}: {e}")

async def check_evolution_eligibility(pkmn_name, pkmn_api_id, current_level, context: ContextTypes.DEFAULT_TYPE, chat_id):
    """Checks if a Pokémon is eligible to evolve dynamically using PokeAPI."""
    try:
        api_lookup_id = normalize_pokemon_name(pkmn_api_id)
        async with aiohttp.ClientSession() as session:
            # Try species endpoint directly
            async with session.get(f"https://pokeapi.co/api/v2/pokemon-species/{api_lookup_id}") as resp:
                if resp.status != 200:
                    # fallback via pokemon endpoint
                    async with session.get(f"https://pokeapi.co/api/v2/pokemon/{api_lookup_id}") as p_resp:
                        if p_resp.status != 200:
                            return
                        p_data = await p_resp.json()
                        species_url = p_data["species"]["url"]
                    async with session.get(species_url) as s_resp:
                        if s_resp.status != 200:
                            return
                        species_data = await s_resp.json()
                else:
                    species_data = await resp.json()

            if not species_data or "evolution_chain" not in species_data:
                return

            evo_chain_url = species_data["evolution_chain"]["url"]

            async with session.get(evo_chain_url) as resp:
                if resp.status != 200:
                    return
                evo_data = await resp.json()

            chain = evo_data.get("chain")
            if not chain:
                return

            def find_node(node, target):
                node_name = node["species"]["name"].lower().replace("-", "").replace(" ", "")
                target_clean = target.lower().replace("-", "").replace(" ", "")
                if node_name == target_clean:
                    return node
                for child in node.get("evolves_to", []):
                    res = find_node(child, target)
                    if res:
                        return res
                return None

            current_node = find_node(chain, api_lookup_id)
            if not current_node:
                current_node = find_node(chain, pkmn_name)

            if current_node and current_node.get("evolves_to"):
                next_evo = current_node["evolves_to"][0]
                evo_details = next_evo.get("evolution_details", [])
                min_level = evo_details[0].get("min_level") if evo_details else None

                if min_level and current_level >= min_level:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=f"🌟 Your {pkmn_name} can now evolve!\nUse: /evolve {pkmn_name.lower()}"
                    )
                elif not min_level:
                    # Non-level evolution (stone, trade, etc.) — just notify
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=f"🌟 Your {pkmn_name} can evolve!\nUse: /evolve {pkmn_name.lower()}"
                    )
    except Exception as e:
        logger.error(f"Evo check error: {e}")

async def check_new_moves(user_id, pokemon_db_id, pkmn_name, pkmn_api_id, old_lvl, new_lvl, moves_json, context: ContextTypes.DEFAULT_TYPE, chat_id):
    """Checks for new level-up moves and handles auto-learn or prompts."""
    # Deduplicate: skip if this exact (pokemon_db_id, old_lvl→new_lvl) combo is already being processed
    dedup_key = (pokemon_db_id, old_lvl, new_lvl)
    if dedup_key in PROCESSED_MOVE_LEARNS:
        return
    PROCESSED_MOVE_LEARNS.add(dedup_key)
    try:
        current_moves = json.loads(moves_json) if moves_json else []
        async with aiohttp.ClientSession() as session:
            async with session.get(f"https://pokeapi.co/api/v2/pokemon/{pkmn_api_id}") as resp:
                if resp.status != 200: return
                data = await resp.json()
                
                moves_to_learn = []
                for m in data["moves"]:
                    for v in m["version_group_details"]:
                        if v["move_learn_method"]["name"] == "level-up":
                            learned_at = v["level_learned_at"]
                            if old_lvl < learned_at <= new_lvl:
                                moves_to_learn.append(m["move"]["name"])
                                break
                                
        for move_name in moves_to_learn:
            if move_name in current_moves: continue
            
            mi = await fetch_move_info(None, f"https://pokeapi.co/api/v2/move/{move_name}/", session_override=True)
            if not mi: continue
            
            # Prevent status moves and moves with 0 power from being learned
            if mi.get("power", 0) <= 0 or mi.get("damage_class") == "status":
                continue
            
            if len(current_moves) < 4:
                current_moves.append(move_name)
                conn = sqlite3.connect("trainers.db")
                c = conn.cursor()
                c.execute("UPDATE user_pokemon SET moves = ? WHERE id = ?", (json.dumps(current_moves), pokemon_db_id))
                conn.commit()
                conn.close()
                await context.bot.send_message(chat_id=chat_id, text=f"✨ {pkmn_name} learnt {mi['name'].replace('-', ' ').title()}!")
            else:
                pending_id = str(random.randint(100000, 999999))
                PENDING_MOVES[pending_id] = {
                    "user_id": user_id,
                    "pokemon_db_id": pokemon_db_id,
                    "pokemon_name": pkmn_name,
                    "new_move": mi,
                    "current_moves": current_moves.copy(),
                    "chat_id": chat_id,
                    "timestamp": time.time(),
                    "status": "pending_yes_no"
                }
                
                keyboard = [
                    [
                        InlineKeyboardButton("Yes", callback_data=f"mlyes_{pending_id}"),
                        InlineKeyboardButton("No", callback_data=f"mlno_{pending_id}")
                    ]
                ]
                msg = await context.bot.send_message(
                    chat_id=chat_id,
                    text=f"{pkmn_name} wants to learn {mi['name'].replace('-', ' ').title()}.\nDo you want to teach this move?",
                    reply_markup=InlineKeyboardMarkup(keyboard)
                )
                PENDING_MOVES[pending_id]["message_id"] = msg.message_id
                
    except Exception as e:
        logger.error(f"Move check error: {e}")
    finally:
        PROCESSED_MOVE_LEARNS.discard(dedup_key)

async def handle_exp_gain(user_id, pokemon_db_id, wild_lvl, rarity, context: ContextTypes.DEFAULT_TYPE, chat_id, is_win):
    """Processes battle EXP, checking for level ups, new moves, and evolution."""
    base_exp = wild_lvl * random.randint(15, 25)
    if is_win:
        if rarity in ["legendary", "mythical"]:
            base_exp = int(base_exp * 1.5)
    else:
        base_exp = int(base_exp * 0.25)
        
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT pokemon_name, pokemon_id, level, exp, moves FROM user_pokemon WHERE id = ?", (pokemon_db_id,))
    row = cursor.fetchone()
    
    if not row:
        conn.close()
        return base_exp
        
    pkmn_name, pkmn_api_id, current_lvl, current_exp, moves_json = row
    new_exp = current_exp + base_exp
    new_lvl = current_lvl
    
    level_ups = 0
    while new_exp >= get_required_exp(new_lvl):
        new_exp -= get_required_exp(new_lvl)
        new_lvl += 1
        level_ups += 1
        
    cursor.execute("UPDATE user_pokemon SET exp = ?, level = ? WHERE id = ?", (new_exp, new_lvl, pokemon_db_id))
    conn.commit()
    conn.close()
    
    if level_ups > 0:
        await check_evolution_eligibility(pkmn_name, pkmn_api_id, new_lvl, context, chat_id)
        await check_new_moves(user_id, pokemon_db_id, pkmn_name, pkmn_api_id, current_lvl, new_lvl, moves_json, context, chat_id)
        
    return base_exp

def normalize_pokemon_name(name: str) -> str:
    """Normalize a Pokémon name to the format PokeAPI expects (lowercase, spaces→hyphens)."""
    return name.strip().lower().replace(" ", "-")


async def evolve(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Command to evolve a Pokémon if requirements are met."""
    user = update.effective_user
    if not context.args:
        await update.message.reply_text("Usage: /evolve <pokemon_name>")
        return

    target_name = " ".join(context.args).strip().lower()
    rows = find_duplicate_pokemon(user.id, target_name)

    if not rows:
        await update.message.reply_text(f"❌ You don't own a Pokémon named {target_name.capitalize()}.")
        return

    if len(rows) == 1:
        pkmn_db_id = rows[0][0]
        if is_pokemon_in_camp(pkmn_db_id):
            await update.message.reply_text("❌ This Pokémon is in The Camp.")
            return
        await _execute_evolve(update, context, user.id, pkmn_db_id)
    else:
        await show_universal_selection_ui(update.message.reply_text, user.id, rows, target_name, "evolve")

async def ml_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles Move Learning Replacement UI Interactions."""
    query = update.callback_query
    data = query.data.split("_")
    action = data[0]
    pending_id = data[1]
    
    if pending_id not in PENDING_MOVES:
        await query.answer("❌ This move learning request has expired.", show_alert=True)
        return
        
    p_data = PENDING_MOVES[pending_id]

    # Ownership guard — only the trainer who owns this Pokémon may interact
    if not await validate_owner(query, p_data["user_id"]):
        return
    
    if action == "mlno":
        await query.edit_message_text(f"❌ {p_data['pokemon_name']} did not learn {p_data['new_move']['name'].replace('-', ' ').title()}.")
        del PENDING_MOVES[pending_id]
        
    elif action == "mlyes":
        # Generate replacement UI
        ui_text = f"Move: {p_data['new_move']['name'].replace('-', ' ').title()}\nType: {p_data['new_move']['type'].capitalize()} {TYPE_EMOJIS.get(p_data['new_move']['type'], '')} [{p_data['new_move']['damage_class'].capitalize()}]\nPower: {p_data['new_move']['power']} | Accuracy: {p_data['new_move'].get('accuracy', '-')}\n\nChoose which move you want to forget for this move:\n\n"
        
        keyboard = []
        row = []
        
        # Fetch current moves info
        async with aiohttp.ClientSession() as session:
            for idx, m_name in enumerate(p_data["current_moves"]):
                mi = await fetch_move_info(session, f"https://pokeapi.co/api/v2/move/{m_name}/")
                if mi:
                    ui_text += f"╭─「 {mi['name'].replace('-', ' ').title()} 」\n├─ Type: {mi['type'].capitalize()} ({TYPE_EMOJIS.get(mi['type'], '')})\n├─ Power: {mi['power']} | Accuracy: {mi.get('accuracy', '-')}\n└─ Category: {mi['damage_class'].capitalize()}\n\n"
                    row.append(InlineKeyboardButton(f"[{idx+1}]", callback_data=f"mlslot_{pending_id}_{idx}"))
                    
        keyboard.append(row)
        keyboard.append([InlineKeyboardButton("Cancel", callback_data=f"mlno_{pending_id}")])
        
        await query.edit_message_text(ui_text, reply_markup=InlineKeyboardMarkup(keyboard))
        
    elif action == "mlslot":
        slot_idx = int(data[2])
        target_move_name = p_data["current_moves"][slot_idx].replace('-', ' ').title()
        
        ui_text = f"Are you sure you want to forget {target_move_name}?"
        keyboard = [
            [
                InlineKeyboardButton("Yes", callback_data=f"mlconfirm_{pending_id}_{slot_idx}"),
                InlineKeyboardButton("Back", callback_data=f"mlyes_{pending_id}")
            ]
        ]
        await query.edit_message_text(ui_text, reply_markup=InlineKeyboardMarkup(keyboard))
        
    elif action == "mlconfirm":
        slot_idx = int(data[2])
        target_move_name = p_data["current_moves"][slot_idx]
        new_move_name = p_data["new_move"]["name"]
        
        p_data["current_moves"][slot_idx] = new_move_name
        
        conn = sqlite3.connect("trainers.db")
        c = conn.cursor()
        c.execute("UPDATE user_pokemon SET moves = ? WHERE id = ?", (json.dumps(p_data["current_moves"]), p_data["pokemon_db_id"]))
        conn.commit()
        conn.close()
        
        await query.edit_message_text(f"✨ {p_data['pokemon_name']} learnt {new_move_name.replace('-', ' ').title()}!")
        del PENDING_MOVES[pending_id]

# ════════════════════════════════════ ITEM USAGE & HELPER FUNCTIONS ════════════════════════════════════

async def get_target_pokemon(user_id, search_args):
    """Helper function to find a Pokémon by name for item use."""
    if not search_args: return None, "Usage error"
    pokemon_name = " ".join(search_args).lower()
    
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id, pokemon_name, level, ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe, iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe FROM user_pokemon WHERE user_id = ? AND LOWER(pokemon_name) = ? LIMIT 1", (user_id, pokemon_name))
    row = cursor.fetchone()
    
    if row:
        if is_pokemon_in_camp(row[0]):
            conn.close()
            return None, "This Pokémon is in The Camp"
        conn.close()
        return row, None
        
    cursor.execute("SELECT DISTINCT pokemon_name FROM user_pokemon WHERE user_id = ?", (user_id,))
    owned = cursor.fetchall()
    conn.close()
    
    owned_list = [r[0].lower() for r in owned]
    matches = difflib.get_close_matches(pokemon_name, owned_list, n=1, cutoff=0.3)
    if matches:
        original_case = next((r[0] for r in owned if r[0].lower() == matches[0]), matches[0].title())
        return None, f"Did you mean '{original_case}'?"
    return None, "Pokémon not found in your inventory."

def map_stat_name(stat):
    if stat == "hp": return "HP"
    if stat == "atk": return "Attack"
    if stat == "def": return "Defense"
    if stat == "spa": return "Sp. Atk"
    if stat == "spd": return "Sp. Def"
    return "Speed"

# ════════════════════════════════════════════════════════════════════════════════
# ══════════════ BOOST / VITAMIN / BERRY HELPER FUNCTIONS ════════════════════════
# ════════════════════════════════════════════════════════════════════════════════

def get_total_evs(evs: dict) -> int:
    """Returns the total EV sum."""
    return sum(evs.values())

def get_total_ivs(ivs: dict) -> int:
    """Returns the total IV sum."""
    return sum(ivs.values())

def calculate_display_damage(actual_damage: int, current_hp: int) -> int:
    """Returns displayed damage capped at current HP."""
    return min(actual_damage, current_hp)

def apply_boost(pkmn_id: int, stat_col: str, current_val: int, boosted_stats: list, user_id: int) -> tuple:
    """
    Applies a +1 IV boost to a stat. Returns (new_val, new_boosted_stats, success, error_msg).
    stat_col is the DB column name e.g. 'iv_hp'.
    """
    stat_key = stat_col.replace("iv_", "")
    if stat_key in boosted_stats:
        return current_val, boosted_stats, False, "This stat has already been boosted."
    if current_val >= 31:
        return current_val, boosted_stats, False, "IV is already at maximum (31)."
    new_val = current_val + 1
    new_boosted = boosted_stats + [stat_key]
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(f"UPDATE user_pokemon SET {stat_col} = ?, boosted_stats = ? WHERE id = ?",
                   (new_val, json.dumps(new_boosted), pkmn_id))
    cursor.execute("UPDATE users SET boost = boost - 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    return new_val, new_boosted, True, None

def apply_vitamin(pkmn_id: int, stat_col: str, current_val: int, all_evs: dict, user_id: int) -> tuple:
    """
    Applies +10 EV vitamin to a stat, respecting 252 cap and 510 total cap.
    Returns (actual_increase, new_val, success, error_msg).
    stat_col is the DB column name e.g. 'ev_hp'.
    """
    total = get_total_evs(all_evs)
    if total >= 510:
        return 0, current_val, False, "Total EVs are already at maximum (510)."
    if current_val >= 252:
        return 0, current_val, False, "This stat's EVs are already at maximum (252)."
    room_in_stat = 252 - current_val
    room_total = 510 - total
    actual_increase = min(10, room_in_stat, room_total)
    new_val = current_val + actual_increase
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(f"UPDATE user_pokemon SET {stat_col} = ? WHERE id = ?", (new_val, pkmn_id))
    cursor.execute("UPDATE users SET vitamin = vitamin - 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    return actual_increase, new_val, True, None

def apply_berry(pkmn_id: int, stat_col: str, current_val: int, user_id: int) -> tuple:
    """
    Reduces EV by 10 (minimum 0). Returns (actual_reduction, new_val, success, error_msg).
    stat_col is the DB column name e.g. 'ev_hp'.
    """
    if current_val <= 0:
        return 0, 0, False, "This stat's EVs are already at 0."
    actual_reduction = min(10, current_val)
    new_val = max(0, current_val - 10)
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(f"UPDATE user_pokemon SET {stat_col} = ? WHERE id = ?", (new_val, pkmn_id))
    cursor.execute("UPDATE users SET berry = berry - 1 WHERE user_id = ?", (user_id,))
    conn.commit()
    conn.close()
    return actual_reduction, new_val, True, None

# ─── IV/EV stat display mappings ────────────────────────────────────────────────
IV_STAT_COLS = [
    ("iv_hp",  "HP"),
    ("iv_atk", "Attack"),
    ("iv_def", "Defense"),
    ("iv_spa", "Sp. Atk"),
    ("iv_spd", "Sp. Def"),
    ("iv_spe", "Speed"),
]
EV_STAT_COLS = [
    ("ev_hp",  "HP"),
    ("ev_atk", "Attack"),
    ("ev_def", "Defense"),
    ("ev_spa", "Sp. Atk"),
    ("ev_spd", "Sp. Def"),
    ("ev_spe", "Speed"),
]

def _iv_col_to_key(col: str) -> str:
    return col.replace("iv_", "")

def _ev_col_to_key(col: str) -> str:
    return col.replace("ev_", "")

def _build_boost_ui(pk_name: str, ivs: dict, boost_count: int, boosted_stats: list) -> tuple:
    """Builds the boost UI text and keyboard. Returns (text, keyboard)."""
    text = (
        f"{pk_name}'s IVs:\n\n"
        f"Stat          IV\n"
        f"──────────────────\n"
        f"HP            {ivs.get('iv_hp', 0)}\n"
        f"Attack        {ivs.get('iv_atk', 0)}\n"
        f"Defense       {ivs.get('iv_def', 0)}\n"
        f"Sp. Atk       {ivs.get('iv_spa', 0)}\n"
        f"Sp. Def       {ivs.get('iv_spd', 0)}\n"
        f"Speed         {ivs.get('iv_spe', 0)}\n\n"
        f"💉 Boosts: {boost_count}\n\n"
        f"Which stat do you want to boost?\n"
        f"(+1 IV each, once per stat)"
    )

    # Build rows — exclude already boosted stats and maxed stats
    stat_buttons_row1 = []
    stat_buttons_row2 = []
    row1_stats = [("iv_hp", "HP"), ("iv_atk", "Attack"), ("iv_def", "Defence")]
    row2_stats = [("iv_spa", "Sp. Atk"), ("iv_spd", "Sp. Def"), ("iv_spe", "Speed")]

    for col, label in row1_stats:
        key = _iv_col_to_key(col)
        if key in boosted_stats:
            continue
        if ivs.get(col, 0) >= 31:
            continue
        stat_buttons_row1.append(InlineKeyboardButton(label, callback_data=f"boost_stat:{col}"))

    for col, label in row2_stats:
        key = _iv_col_to_key(col)
        if key in boosted_stats:
            continue
        if ivs.get(col, 0) >= 31:
            continue
        stat_buttons_row2.append(InlineKeyboardButton(label, callback_data=f"boost_stat:{col}"))

    keyboard = []
    if stat_buttons_row1:
        keyboard.append(stat_buttons_row1)
    if stat_buttons_row2:
        keyboard.append(stat_buttons_row2)

    return text, keyboard

def _build_vitamin_ui(pk_name: str, evs: dict, vitamin_count: int) -> tuple:
    """Builds the vitamin UI text and keyboard. Returns (text, keyboard)."""
    total = get_total_evs(evs)
    text = (
        f"{pk_name}'s EV Spreads:\n\n"
        f"Stat            EV\n"
        f"──────────────────────\n"
        f"HP              {evs.get('ev_hp', 0)}\n"
        f"Attack         {evs.get('ev_atk', 0)}\n"
        f"Defense         {evs.get('ev_def', 0)}\n"
        f"Sp. Atk        {evs.get('ev_spa', 0)}\n"
        f"Sp. Def         {evs.get('ev_spd', 0)}\n"
        f"Speed           {evs.get('ev_spe', 0)}\n"
        f"──────────────────────\n"
        f"Total          {total} / 510\n\n"
        f"Total Vitamins: {vitamin_count}\n\n"
        f"HP Up: +10 HP EV\n"
        f"Protein: +10 Attack EV\n"
        f"Iron: +10 Defense EV\n"
        f"Calcium: +10 Sp. Atk EV\n"
        f"Zinc: +10 Sp. Def EV\n"
        f"Carbos: +10 Speed EV\n\n"
        f"Which vitamin do you want to use?"
    )

    # Build rows — disable stats at cap or total at 510
    row1 = []
    row2 = []
    vit_row1 = [("ev_hp", "HP Up"), ("ev_atk", "Protein"), ("ev_def", "Iron")]
    vit_row2 = [("ev_spa", "Calcium"), ("ev_spd", "Zinc"), ("ev_spe", "Carbos")]

    for col, label in vit_row1:
        if total < 510 and evs.get(col, 0) < 252:
            row1.append(InlineKeyboardButton(label, callback_data=f"vit_stat:{col}"))

    for col, label in vit_row2:
        if total < 510 and evs.get(col, 0) < 252:
            row2.append(InlineKeyboardButton(label, callback_data=f"vit_stat:{col}"))

    keyboard = []
    if row1:
        keyboard.append(row1)
    if row2:
        keyboard.append(row2)

    return text, keyboard

def _build_berry_ui(pk_name: str, evs: dict, berry_count: int) -> tuple:
    """Builds the berry UI text and keyboard. Returns (text, keyboard)."""
    total = get_total_evs(evs)
    text = (
        f"{pk_name}'s EV Spreads:\n\n"
        f"Stat            EV\n"
        f"──────────────────────\n"
        f"HP              {evs.get('ev_hp', 0)}\n"
        f"Attack         {evs.get('ev_atk', 0)}\n"
        f"Defense         {evs.get('ev_def', 0)}\n"
        f"Sp. Atk        {evs.get('ev_spa', 0)}\n"
        f"Sp. Def         {evs.get('ev_spd', 0)}\n"
        f"Speed           {evs.get('ev_spe', 0)}\n"
        f"──────────────────────\n"
        f"Total          {total} / 510\n\n"
        f"Total Berries: {berry_count}\n\n"
        f"Pomeg Berry: -10 HP EV\n"
        f"Kelpsy Berry: -10 Attack EV\n"
        f"Qualot Berry: -10 Defense EV\n"
        f"Hondew Berry: -10 Sp. Atk EV\n"
        f"Grepa Berry: -10 Sp. Def EV\n"
        f"Tamato Berry: -10 Speed EV\n\n"
        f"Which berry do you want to use?"
    )

    row1 = []
    row2 = []
    berry_row1 = [("ev_hp", "Pomeg"), ("ev_atk", "Kelpsy"), ("ev_def", "Qualot")]
    berry_row2 = [("ev_spa", "Hondew"), ("ev_spd", "Grepa"), ("ev_spe", "Tamato")]

    for col, label in berry_row1:
        if evs.get(col, 0) > 0:
            row1.append(InlineKeyboardButton(label, callback_data=f"berry_stat:{col}"))

    for col, label in berry_row2:
        if evs.get(col, 0) > 0:
            row2.append(InlineKeyboardButton(label, callback_data=f"berry_stat:{col}"))

    keyboard = []
    if row1:
        keyboard.append(row1)
    if row2:
        keyboard.append(row2)

    return text, keyboard

def _get_pkmn_iv_ev_row(pkmn_id: int, user_id: int):
    """
    Fetches a pokemon's full IV/EV/boosted_stats row.
    Returns (pkmn_id, pk_name, level, ivs_dict, evs_dict, boosted_stats_list) or None.
    """
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        """SELECT id, pokemon_name, level,
           iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe,
           ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe,
           boosted_stats
           FROM user_pokemon WHERE id = ? AND user_id = ?""",
        (pkmn_id, user_id)
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    ivs = {"iv_hp": row[3] or 0, "iv_atk": row[4] or 0, "iv_def": row[5] or 0,
           "iv_spa": row[6] or 0, "iv_spd": row[7] or 0, "iv_spe": row[8] or 0}
    evs = {"ev_hp": row[9] or 0, "ev_atk": row[10] or 0, "ev_def": row[11] or 0,
           "ev_spa": row[12] or 0, "ev_spd": row[13] or 0, "ev_spe": row[14] or 0}
    try:
        boosted = json.loads(row[15]) if row[15] else []
    except Exception:
        boosted = []
    return row[0], row[1], row[2], ivs, evs, boosted


# ════════════════════════════════════════════════════════════════════════════════
# ═════════════ UNIVERSAL COMMAND EXECUTE HELPERS ════════════════════════════════
# ════════════════════════════════════════════════════════════════════════════════
# These are called both by the direct command (single match) and by the
# universal_pokemon_select_callback (after trainer picks from selection UI).
# All accept a query/update object, context, user_id, and resolved pkmn_db_id.
# ════════════════════════════════════════════════════════════════════════════════

async def _execute_boost(query_or_msg, context, user_id: int, pkmn_db_id: int) -> None:
    """Core boost logic after a pokemon has been resolved."""
    is_callback = hasattr(query_or_msg, "edit_message_text")
    send_text = query_or_msg.edit_message_text if is_callback else query_or_msg.message.reply_text

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT boost FROM users WHERE user_id = ?", (user_id,))
    res = cursor.fetchone()
    conn.close()
    if not res or (res[0] or 0) <= 0:
        await send_text("❌ You don't have any Boosts.")
        return

    boost_count = res[0]
    data = _get_pkmn_iv_ev_row(pkmn_db_id, user_id)
    if not data:
        await send_text("❌ Could not load Pokémon data.")
        return

    _, pk_name, _, ivs, evs, boosted_stats = data

    all_done = all(
        (_iv_col_to_key(col) in boosted_stats or ivs.get(col, 0) >= 31)
        for col, _ in [("iv_hp", "HP"), ("iv_atk", "Atk"), ("iv_def", "Def"),
                       ("iv_spa", "SpA"), ("iv_spd", "SpD"), ("iv_spe", "Spe")]
    )
    if all_done:
        await send_text(f"❌ All of {pk_name}'s IVs are already maxed or boosted.")
        return

    text, keyboard = _build_boost_ui(pk_name, ivs, boost_count, boosted_stats)
    context.user_data[f"boost_pkmn_{user_id}"] = pkmn_db_id
    await send_text(text, reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None)


async def _execute_vitamin(query_or_msg, context, user_id: int, pkmn_db_id: int) -> None:
    """Core vitamin logic after a pokemon has been resolved."""
    is_callback = hasattr(query_or_msg, "edit_message_text")
    send_text = query_or_msg.edit_message_text if is_callback else query_or_msg.message.reply_text

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT vitamin FROM users WHERE user_id = ?", (user_id,))
    res = cursor.fetchone()
    conn.close()
    if not res or (res[0] or 0) <= 0:
        await send_text("❌ You don't have any Vitamins.")
        return

    vitamin_count = res[0]
    data = _get_pkmn_iv_ev_row(pkmn_db_id, user_id)
    if not data:
        await send_text("❌ Could not load Pokémon data.")
        return

    _, pk_name, _, ivs, evs, _ = data
    total = get_total_evs(evs)

    if total >= 510 and all(evs.get(c, 0) >= 252 for c, _ in EV_STAT_COLS):
        await send_text(f"❌ {pk_name}'s EVs are all maxed out.")
        return

    text, keyboard = _build_vitamin_ui(pk_name, evs, vitamin_count)
    context.user_data[f"vit_pkmn_{user_id}"] = pkmn_db_id
    await send_text(text, reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None)


async def _execute_berry(query_or_msg, context, user_id: int, pkmn_db_id: int) -> None:
    """Core berry logic after a pokemon has been resolved."""
    is_callback = hasattr(query_or_msg, "edit_message_text")
    send_text = query_or_msg.edit_message_text if is_callback else query_or_msg.message.reply_text

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT berry FROM users WHERE user_id = ?", (user_id,))
    res = cursor.fetchone()
    conn.close()
    if not res or (res[0] or 0) <= 0:
        await send_text("❌ You don't have any Berries.")
        return

    berry_count = res[0]
    data = _get_pkmn_iv_ev_row(pkmn_db_id, user_id)
    if not data:
        await send_text("❌ Could not load Pokémon data.")
        return

    _, pk_name, _, ivs, evs, _ = data

    if all(evs.get(c, 0) <= 0 for c, _ in EV_STAT_COLS):
        await send_text(f"❌ {pk_name} has no EVs to reduce.")
        return

    text, keyboard = _build_berry_ui(pk_name, evs, berry_count)
    context.user_data[f"berry_pkmn_{user_id}"] = pkmn_db_id
    await send_text(text, reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None)


async def _execute_candy(query_or_msg, context, user_id: int, pkmn_db_id: int) -> None:
    """Core candy logic after a pokemon has been resolved."""
    is_callback = hasattr(query_or_msg, "edit_message_text")
    send_text = query_or_msg.edit_message_text if is_callback else query_or_msg.message.reply_text

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT candy FROM users WHERE user_id = ?", (user_id,))
    res = cursor.fetchone()
    cursor.execute("SELECT pokemon_name, level FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_db_id, user_id))
    p_row = cursor.fetchone()
    conn.close()

    if not res or (res[0] or 0) <= 0:
        await send_text("❌ You don't have any Rare Candies.")
        return
    if not p_row:
        await send_text("❌ Pokémon not found.")
        return

    pk_name, lvl = p_row
    if lvl >= 100:
        await send_text("❌ This Pokémon is already max level.")
        return

    candies_owned = res[0]
    text = (
        f"{pk_name} -> Lv. {lvl}\n\n"
        f"Total Rare Candy 🍬: {candies_owned}\n\n"
        f"🌟 How many candy(s) do you want to use?"
    )
    buttons = [InlineKeyboardButton("[+1]", callback_data=f"candy_use_{pkmn_db_id}_1")]
    if candies_owned >= 5:
        buttons.append(InlineKeyboardButton("[+5]", callback_data=f"candy_use_{pkmn_db_id}_5"))
    if candies_owned >= 10:
        buttons.append(InlineKeyboardButton("[+10]", callback_data=f"candy_use_{pkmn_db_id}_10"))
    await send_text(text, reply_markup=InlineKeyboardMarkup([buttons]))


async def _execute_evolve(query_or_msg, context, user_id: int, pkmn_db_id: int) -> None:
    """Core evolve logic after a pokemon has been resolved."""
    is_callback = hasattr(query_or_msg, "edit_message_text")
    send_text = query_or_msg.edit_message_text if is_callback else query_or_msg.message.reply_text

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id, pokemon_id, pokemon_name, level FROM user_pokemon WHERE id = ? AND user_id = ?",
                   (pkmn_db_id, user_id))
    row = cursor.fetchone()
    conn.close()

    if not row:
        await send_text("❌ Pokémon not found.")
        return

    pkmn_db_id, pkmn_api_id, pkmn_name, current_lvl = row
    api_lookup_id = normalize_pokemon_name(pkmn_api_id)

    # Use the same evolution resolution logic as evolve() but dispatch from here
    try:
        async with aiohttp.ClientSession() as session:
            species_url = f"https://pokeapi.co/api/v2/pokemon-species/{api_lookup_id}"
            async with session.get(species_url) as resp:
                if resp.status != 200:
                    async with session.get(f"https://pokeapi.co/api/v2/pokemon/{api_lookup_id}") as p_resp:
                        if p_resp.status != 200:
                            await send_text("❌ Failed to fetch evolution data.")
                            return
                        p_data = await p_resp.json()
                        species_url = p_data["species"]["url"]
                    async with session.get(species_url) as s_resp:
                        if s_resp.status != 200:
                            await send_text("❌ Failed to fetch evolution data.")
                            return
                        species_data = await s_resp.json()
                else:
                    species_data = await resp.json()

            if not species_data or "evolution_chain" not in species_data:
                await send_text("❌ This Pokémon cannot evolve.")
                return

            evo_chain_url = species_data["evolution_chain"]["url"]
            async with session.get(evo_chain_url) as resp:
                if resp.status != 200:
                    await send_text("❌ Failed to fetch evolution chain.")
                    return
                evo_data = await resp.json()

            chain = evo_data.get("chain")
            if not chain:
                await send_text("❌ This Pokémon cannot evolve.")
                return

            def find_node(node, target):
                node_name = node["species"]["name"].lower().replace("-", "").replace(" ", "")
                target_clean = target.lower().replace("-", "").replace(" ", "")
                if node_name == target_clean:
                    return node
                for child in node.get("evolves_to", []):
                    res = find_node(child, target)
                    if res:
                        return res
                return None

            current_node = find_node(chain, api_lookup_id)
            if not current_node:
                current_node = find_node(chain, pkmn_name)
            if not current_node:
                await send_text("❌ This Pokémon cannot evolve.")
                return

            if not current_node.get("evolves_to"):
                await send_text(f"❌ {pkmn_name} is already at its final evolution stage.")
                return

            next_evo = current_node["evolves_to"][0]
            next_name = next_evo["species"]["name"]
            min_level = None
            evo_details = next_evo.get("evolution_details", [])
            if evo_details:
                min_level = evo_details[0].get("min_level")

            if min_level and current_lvl < min_level:
                await send_text(f"❌ {pkmn_name} needs to reach Lv. {min_level} to evolve.")
                return

            new_api_id = next_name.lower()
            new_display_name = new_api_id.replace("-", " ").title()
            species_url_parts = next_evo["species"]["url"].rstrip("/").split("/")
            try:
                dex_number = int(species_url_parts[-1])
            except (ValueError, IndexError):
                dex_number = None

            conn = sqlite3.connect("trainers.db")
            cursor = conn.cursor()
            cursor.execute("UPDATE user_pokemon SET pokemon_id = ?, pokemon_name = ? WHERE id = ?",
                           (new_api_id, new_display_name, pkmn_db_id))
            conn.commit()
            conn.close()

            if dex_number:
                sprite_url = f"https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/other/official-artwork/{dex_number}.png"
            else:
                sprite_url = f"https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/{new_api_id}.png"

            if is_callback:
                await query_or_msg.message.delete()
                await context.bot.send_photo(
                    chat_id=query_or_msg.message.chat_id,
                    photo=sprite_url,
                    caption=f"💫 {pkmn_name} evolved into {new_display_name}!"
                )
            else:
                await query_or_msg.message.reply_photo(
                    photo=sprite_url,
                    caption=f"💫 {pkmn_name} evolved into {new_display_name}!"
                )
    except Exception as e:
        logger.error(f"Evolution error (_execute_evolve): {e}")
        try:
            await send_text("❌ Failed to process evolution.")
        except Exception:
            pass


async def _execute_release_ask(query_or_msg, context, user_id: int, pkmn_db_id: int) -> None:
    """Shows the release confirmation UI after pokemon is resolved."""
    is_callback = hasattr(query_or_msg, "edit_message_text")
    send_text = query_or_msg.edit_message_text if is_callback else query_or_msg.message.reply_text

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT pokemon_name FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_db_id, user_id))
    row = cursor.fetchone()
    conn.close()

    if not row:
        await send_text("❌ Pokémon not found.")
        return

    pkmn_name = row[0]

    if is_pokemon_in_camp(pkmn_db_id):
        await send_text(f"❌ {pkmn_name} is currently in Camp and cannot be released.\nUse /leavecamp first.")
        return

    text = f"⚠️ Are you sure you want to release {pkmn_name}?\nThis action cannot be undone."
    kbd = [[
        InlineKeyboardButton("Yes", callback_data=f"release_confirm_{pkmn_db_id}"),
        InlineKeyboardButton("No", callback_data=f"release_cancel_{pkmn_db_id}")
    ]]
    await send_text(text, reply_markup=InlineKeyboardMarkup(kbd))


async def _execute_squad_add(query_or_msg, context, user_id: int, pkmn_db_id: int, squad_id: int) -> None:
    """Adds the resolved pokemon to the given squad."""
    is_callback = hasattr(query_or_msg, "edit_message_text")
    send_text = query_or_msg.edit_message_text if is_callback else query_or_msg.message.reply_text

    squad = get_squad_by_id(squad_id, user_id)
    if not squad:
        await send_text("❌ Squad not found.")
        return

    sid, team_name, pokemon_ids_json, is_active = squad
    pokemon_ids = json.loads(pokemon_ids_json or "[]")

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT pokemon_name FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_db_id, user_id))
    row = cursor.fetchone()
    conn.close()

    if not row:
        await send_text("❌ Pokémon not found.")
        return
    if is_pokemon_in_camp(pkmn_db_id):
        await send_text("❌ This Pokémon is currently in Camp.")
        return
    if len(pokemon_ids) >= 6:
        await send_text("❌ Squad is full (max 6)!")
        return
    if pkmn_db_id in pokemon_ids:
        await send_text("❌ That Pokémon is already in this squad!")
        return

    pokemon_ids.append(pkmn_db_id)
    save_squad_pokemon_ids(squad_id, pokemon_ids)

    context.user_data.pop(f"squad_add_pending_{user_id}", None)

    text_ui, _ = await build_squad_ui(user_id, squad_id=squad_id)
    keyboard = _squad_main_keyboard(squad_id)
    await send_text(
        f"✅ {row[0]} added to {team_name}!\n\n{text_ui}",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# ════════════════════════════════════════════════════════════════════════════════
# ═══════════════════ BOOST COMMAND & CALLBACK ═══════════════════════════════════
# ════════════════════════════════════════════════════════════════════════════════

async def use_boost(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Manual boost selection: /boost <pokemon_name>"""
    if update.effective_chat.type != "private":
        await update.message.reply_text("This command must be used in private chat.")
        return
    user = update.effective_user
    if not context.args:
        await update.message.reply_text("Usage: /boost <pokemon_name>")
        return

    # Check item availability first (fast-fail before showing selection UI)
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT boost FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    conn.close()
    if not res or (res[0] or 0) <= 0:
        await update.message.reply_text("❌ You don't have any Boosts.")
        return

    pokemon_name = " ".join(context.args).lower()
    rows = find_duplicate_pokemon(user.id, pokemon_name)

    if not rows:
        await update.message.reply_text(f"❌ You don't own a Pokémon named {pokemon_name.capitalize()}.")
        return

    if len(rows) == 1:
        pkmn_db_id = rows[0][0]
        if is_pokemon_in_camp(pkmn_db_id):
            await update.message.reply_text("❌ This Pokémon is currently in Camp.")
            return
        await _execute_boost(update, context, user.id, pkmn_db_id)
    else:
        await show_universal_selection_ui(update.message.reply_text, user.id, rows, pokemon_name, "boost")


async def boost_stat_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles inline button press for boost stat selection."""
    query = update.callback_query
    user = query.from_user

    # Ownership: boost_pkmn_ is keyed per user, so only the original user has it.
    # Additionally, verify the stored pkmn belongs to this user below.
    pkmn_id = context.user_data.get(f"boost_pkmn_{user.id}")
    if not pkmn_id:
        # Could be another user clicking — show ownership alert
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    await query.answer()

    parts = query.data.split(":")
    if len(parts) != 2:
        return
    stat_col = parts[1]  # e.g. iv_hp

    # Security: verify ownership in DB
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_id, user.id))
    if not cursor.fetchone():
        conn.close()
        await query.answer("❌ You don't own that Pokémon.", show_alert=True)
        return
    cursor.execute("SELECT boost FROM users WHERE user_id = ?", (user.id,))
    item_row = cursor.fetchone()
    conn.close()

    if not item_row or (item_row[0] or 0) <= 0:
        await query.edit_message_text("❌ You don't have any Boosts left.")
        context.user_data.pop(f"boost_pkmn_{user.id}", None)
        return

    boost_count = item_row[0]

    data = _get_pkmn_iv_ev_row(pkmn_id, user.id)
    if not data:
        await query.edit_message_text("❌ Could not load Pokémon data.")
        return

    _, pk_name, _, ivs, evs, boosted_stats = data
    stat_key = _iv_col_to_key(stat_col)

    # Security checks
    if stat_key in boosted_stats:
        await query.answer("❌ This stat has already been boosted.", show_alert=True)
        return
    if ivs.get(stat_col, 0) >= 31:
        await query.answer("❌ This stat's IV is already at maximum (31).", show_alert=True)
        return

    current_val = ivs.get(stat_col, 0)
    new_val, new_boosted, success, err_msg = apply_boost(pkmn_id, stat_col, current_val, boosted_stats, user.id)

    if not success:
        await query.answer(f"❌ {err_msg}", show_alert=True)
        return

    # Reload fresh data for updated UI
    new_data = _get_pkmn_iv_ev_row(pkmn_id, user.id)
    if not new_data:
        await query.edit_message_text("❌ Could not reload Pokémon data.")
        return

    _, pk_name, _, new_ivs, _, new_boosted_stats = new_data
    new_boost_count = boost_count - 1

    # Build updated UI
    all_done = all(
        (_iv_col_to_key(col) in new_boosted_stats or new_ivs.get(col, 0) >= 31)
        for col, _ in [("iv_hp", "HP"), ("iv_atk", "Atk"), ("iv_def", "Def"),
                       ("iv_spa", "SpA"), ("iv_spd", "SpD"), ("iv_spe", "Spe")]
    )

    stat_display_map = {
        "iv_hp": "HP", "iv_atk": "Attack", "iv_def": "Defense",
        "iv_spa": "Sp. Atk", "iv_spd": "Sp. Def", "iv_spe": "Speed"
    }
    stat_label = stat_display_map.get(stat_col, stat_col)

    if all_done or new_boost_count <= 0:
        done_text = (
            f"{pk_name}'s IVs:\n\n"
            f"Stat          IV\n"
            f"──────────────────\n"
            f"HP            {new_ivs.get('iv_hp', 0)}\n"
            f"Attack        {new_ivs.get('iv_atk', 0)}\n"
            f"Defense       {new_ivs.get('iv_def', 0)}\n"
            f"Sp. Atk       {new_ivs.get('iv_spa', 0)}\n"
            f"Sp. Def       {new_ivs.get('iv_spd', 0)}\n"
            f"Speed         {new_ivs.get('iv_spe', 0)}\n\n"
            f"✅ {stat_label} IV boosted from {current_val} → {new_val}!\n"
            f"💉 Boosts remaining: {new_boost_count}"
        )
        await query.edit_message_text(done_text)
        context.user_data.pop(f"boost_pkmn_{user.id}", None)
    else:
        text, keyboard = _build_boost_ui(pk_name, new_ivs, new_boost_count, new_boosted_stats)
        header = f"✅ {stat_label} IV boosted: {current_val} → {new_val}!\n\n"
        try:
            await query.edit_message_text(
                header + text,
                reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None
            )
        except Exception:
            pass


# ════════════════════════════════════════════════════════════════════════════════
# ═══════════════════ VITAMIN COMMAND & CALLBACK ══════════════════════════════════
# ════════════════════════════════════════════════════════════════════════════════

async def use_vitamin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Manual vitamin selection: /vitamin <pokemon_name>"""
    if update.effective_chat.type != "private":
        await update.message.reply_text("This command must be used in private chat.")
        return
    user = update.effective_user
    if not context.args:
        await update.message.reply_text("Usage: /vitamin <pokemon_name>")
        return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT vitamin FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    conn.close()
    if not res or (res[0] or 0) <= 0:
        await update.message.reply_text("❌ You don't have any Vitamins.")
        return

    pokemon_name = " ".join(context.args).lower()
    rows = find_duplicate_pokemon(user.id, pokemon_name)

    if not rows:
        await update.message.reply_text(f"❌ You don't own a Pokémon named {pokemon_name.capitalize()}.")
        return

    if len(rows) == 1:
        pkmn_db_id = rows[0][0]
        if is_pokemon_in_camp(pkmn_db_id):
            await update.message.reply_text("❌ This Pokémon is currently in Camp.")
            return
        await _execute_vitamin(update, context, user.id, pkmn_db_id)
    else:
        await show_universal_selection_ui(update.message.reply_text, user.id, rows, pokemon_name, "vitamin")


async def vitamin_stat_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles inline button press for vitamin stat selection."""
    query = update.callback_query
    user = query.from_user

    pkmn_id = context.user_data.get(f"vit_pkmn_{user.id}")
    if not pkmn_id:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    await query.answer()

    parts = query.data.split(":")
    if len(parts) != 2:
        return
    stat_col = parts[1]  # e.g. ev_hp

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_id, user.id))
    if not cursor.fetchone():
        conn.close()
        await query.answer("❌ You don't own that Pokémon.", show_alert=True)
        return
    cursor.execute("SELECT vitamin FROM users WHERE user_id = ?", (user.id,))
    item_row = cursor.fetchone()
    conn.close()

    if not item_row or (item_row[0] or 0) <= 0:
        await query.edit_message_text("❌ You don't have any Vitamins left.")
        context.user_data.pop(f"vit_pkmn_{user.id}", None)
        return

    vitamin_count = item_row[0]

    data = _get_pkmn_iv_ev_row(pkmn_id, user.id)
    if not data:
        await query.edit_message_text("❌ Could not load Pokémon data.")
        return

    _, pk_name, _, ivs, evs, _ = data
    current_val = evs.get(stat_col, 0)
    total = get_total_evs(evs)

    if total >= 510:
        await query.answer("❌ Total EVs are already at maximum (510).", show_alert=True)
        return
    if current_val >= 252:
        await query.answer("❌ This stat's EVs are already at maximum (252).", show_alert=True)
        return

    actual_increase, new_val, success, err_msg = apply_vitamin(pkmn_id, stat_col, current_val, evs, user.id)
    if not success:
        await query.answer(f"❌ {err_msg}", show_alert=True)
        return

    new_data = _get_pkmn_iv_ev_row(pkmn_id, user.id)
    if not new_data:
        await query.edit_message_text("❌ Could not reload Pokémon data.")
        return

    _, pk_name, _, _, new_evs, _ = new_data
    new_vitamin_count = vitamin_count - 1
    new_total = get_total_evs(new_evs)

    vit_name_map = {
        "ev_hp": "HP Up", "ev_atk": "Protein", "ev_def": "Iron",
        "ev_spa": "Calcium", "ev_spd": "Zinc", "ev_spe": "Carbos"
    }
    stat_label_map = {
        "ev_hp": "HP", "ev_atk": "Attack", "ev_def": "Defense",
        "ev_spa": "Sp. Atk", "ev_spd": "Sp. Def", "ev_spe": "Speed"
    }
    vit_name = vit_name_map.get(stat_col, stat_col)
    stat_label = stat_label_map.get(stat_col, stat_col)

    all_done = new_total >= 510 or all(
        new_evs.get(c, 0) >= 252 for c, _ in EV_STAT_COLS
    )

    if all_done or new_vitamin_count <= 0:
        done_text = (
            f"{pk_name}'s EV Spreads:\n\n"
            f"Stat            EV\n"
            f"──────────────────────\n"
            f"HP              {new_evs.get('ev_hp', 0)}\n"
            f"Attack         {new_evs.get('ev_atk', 0)}\n"
            f"Defense         {new_evs.get('ev_def', 0)}\n"
            f"Sp. Atk        {new_evs.get('ev_spa', 0)}\n"
            f"Sp. Def         {new_evs.get('ev_spd', 0)}\n"
            f"Speed           {new_evs.get('ev_spe', 0)}\n"
            f"──────────────────────\n"
            f"Total          {new_total} / 510\n\n"
            f"✅ {vit_name} used! {stat_label} EV: {current_val} → {new_val} (+{actual_increase})\n"
            f"💊 Vitamins remaining: {new_vitamin_count}"
        )
        await query.edit_message_text(done_text)
        context.user_data.pop(f"vit_pkmn_{user.id}", None)
    else:
        text, keyboard = _build_vitamin_ui(pk_name, new_evs, new_vitamin_count)
        header = f"✅ {vit_name} used! {stat_label} EV: {current_val} → {new_val} (+{actual_increase})\n\n"
        try:
            await query.edit_message_text(
                header + text,
                reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None
            )
        except Exception:
            pass


# ════════════════════════════════════════════════════════════════════════════════
# ═══════════════════ BERRY COMMAND & CALLBACK ════════════════════════════════════
# ════════════════════════════════════════════════════════════════════════════════

async def use_berry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Manual berry selection: /berry <pokemon_name>"""
    if update.effective_chat.type != "private":
        await update.message.reply_text("This command must be used in private chat.")
        return
    user = update.effective_user
    if not context.args:
        await update.message.reply_text("Usage: /berry <pokemon_name>")
        return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT berry FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    conn.close()
    if not res or (res[0] or 0) <= 0:
        await update.message.reply_text("❌ You don't have any Berries.")
        return

    pokemon_name = " ".join(context.args).lower()
    rows = find_duplicate_pokemon(user.id, pokemon_name)

    if not rows:
        await update.message.reply_text(f"❌ You don't own a Pokémon named {pokemon_name.capitalize()}.")
        return

    if len(rows) == 1:
        pkmn_db_id = rows[0][0]
        if is_pokemon_in_camp(pkmn_db_id):
            await update.message.reply_text("❌ This Pokémon is currently in Camp.")
            return
        await _execute_berry(update, context, user.id, pkmn_db_id)
    else:
        await show_universal_selection_ui(update.message.reply_text, user.id, rows, pokemon_name, "berry")


async def berry_stat_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles inline button press for berry stat selection."""
    query = update.callback_query
    user = query.from_user

    pkmn_id = context.user_data.get(f"berry_pkmn_{user.id}")
    if not pkmn_id:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    await query.answer()

    parts = query.data.split(":")
    if len(parts) != 2:
        return
    stat_col = parts[1]  # e.g. ev_hp

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_id, user.id))
    if not cursor.fetchone():
        conn.close()
        await query.answer("❌ You don't own that Pokémon.", show_alert=True)
        return
    cursor.execute("SELECT berry FROM users WHERE user_id = ?", (user.id,))
    item_row = cursor.fetchone()
    conn.close()

    if not item_row or (item_row[0] or 0) <= 0:
        await query.edit_message_text("❌ You don't have any Berries left.")
        context.user_data.pop(f"berry_pkmn_{user.id}", None)
        return

    berry_count = item_row[0]

    data = _get_pkmn_iv_ev_row(pkmn_id, user.id)
    if not data:
        await query.edit_message_text("❌ Could not load Pokémon data.")
        return

    _, pk_name, _, ivs, evs, _ = data
    current_val = evs.get(stat_col, 0)

    if current_val <= 0:
        await query.answer("❌ This stat's EVs are already at 0.", show_alert=True)
        return

    actual_reduction, new_val, success, err_msg = apply_berry(pkmn_id, stat_col, current_val, user.id)
    if not success:
        await query.answer(f"❌ {err_msg}", show_alert=True)
        return

    new_data = _get_pkmn_iv_ev_row(pkmn_id, user.id)
    if not new_data:
        await query.edit_message_text("❌ Could not reload Pokémon data.")
        return

    _, pk_name, _, _, new_evs, _ = new_data
    new_berry_count = berry_count - 1
    new_total = get_total_evs(new_evs)

    berry_name_map = {
        "ev_hp": "Pomeg Berry", "ev_atk": "Kelpsy Berry", "ev_def": "Qualot Berry",
        "ev_spa": "Hondew Berry", "ev_spd": "Grepa Berry", "ev_spe": "Tamato Berry"
    }
    stat_label_map = {
        "ev_hp": "HP", "ev_atk": "Attack", "ev_def": "Defense",
        "ev_spa": "Sp. Atk", "ev_spd": "Sp. Def", "ev_spe": "Speed"
    }
    berry_name = berry_name_map.get(stat_col, stat_col)
    stat_label = stat_label_map.get(stat_col, stat_col)

    all_done = all(new_evs.get(c, 0) <= 0 for c, _ in EV_STAT_COLS)

    if all_done or new_berry_count <= 0:
        done_text = (
            f"{pk_name}'s EV Spreads:\n\n"
            f"Stat            EV\n"
            f"──────────────────────\n"
            f"HP              {new_evs.get('ev_hp', 0)}\n"
            f"Attack         {new_evs.get('ev_atk', 0)}\n"
            f"Defense         {new_evs.get('ev_def', 0)}\n"
            f"Sp. Atk        {new_evs.get('ev_spa', 0)}\n"
            f"Sp. Def         {new_evs.get('ev_spd', 0)}\n"
            f"Speed           {new_evs.get('ev_spe', 0)}\n"
            f"──────────────────────\n"
            f"Total          {new_total} / 510\n\n"
            f"✅ {berry_name} used! {stat_label} EV: {current_val} → {new_val} (-{actual_reduction})\n"
            f"🍇 Berries remaining: {new_berry_count}"
        )
        await query.edit_message_text(done_text)
        context.user_data.pop(f"berry_pkmn_{user.id}", None)
    else:
        text, keyboard = _build_berry_ui(pk_name, new_evs, new_berry_count)
        header = f"✅ {berry_name} used! {stat_label} EV: {current_val} → {new_val} (-{actual_reduction})\n\n"
        try:
            await query.edit_message_text(
                header + text,
                reply_markup=InlineKeyboardMarkup(keyboard) if keyboard else None
            )
        except Exception:
            pass

async def use_candy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Uses a candy to increase a Pokémon's level by 1."""
    if update.effective_chat.type != "private":
        await update.message.reply_text("This command must be used in private chat.")
        return
    user = update.effective_user
    if not context.args:
        await update.message.reply_text("Usage: /candy <pokemon_name>")
        return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT candy FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    conn.close()
    if not res or (res[0] or 0) <= 0:
        await update.message.reply_text("❌ You don't have any Rare Candies.")
        return

    pokemon_name = " ".join(context.args).lower()
    rows = find_duplicate_pokemon(user.id, pokemon_name)

    if not rows:
        await update.message.reply_text(f"❌ You don't own a Pokémon named {pokemon_name.capitalize()}.")
        return

    if len(rows) == 1:
        pkmn_db_id = rows[0][0]
        if is_pokemon_in_camp(pkmn_db_id):
            await update.message.reply_text("❌ This Pokémon is currently in Camp.")
            return
        await _execute_candy(update, context, user.id, pkmn_db_id)
    else:
        await show_universal_selection_ui(update.message.reply_text, user.id, rows, pokemon_name, "candy")


async def candy_use_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the interactive candy usage buttons."""
    query = update.callback_query
    user = query.from_user
    
    parts = query.data.split("_")
    pkmn_id = parts[2]
    amount_requested = int(parts[3])
    
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    
    # Ownership guard: verify this Pokémon belongs to the clicker
    cursor.execute("SELECT pokemon_name, level, pokemon_id, moves, exp FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_id, user.id))
    p_row = cursor.fetchone()
    
    if not p_row:
        conn.close()
        # Could be stolen click — show ownership alert
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return
        
    pk_name, lvl, p_api_id, moves_json, exp = p_row
    
    if lvl >= 100:
        conn.close()
        await query.answer("❌ This Pokémon is already max level.", show_alert=True)
        return
        
    cursor.execute("SELECT candy FROM users WHERE user_id = ?", (user.id,))
    u_row = cursor.fetchone()
    candies_owned = u_row[0] if u_row and u_row[0] else 0
    
    if candies_owned < amount_requested:
        conn.close()
        await query.answer("❌ You don't have enough Rare Candies.", show_alert=True)
        return
        
    # Cap the amount if it exceeds level 100
    actual_amount = min(amount_requested, 100 - lvl)
    if actual_amount <= 0:
        conn.close()
        await query.answer("❌ This Pokémon is already max level.", show_alert=True)
        return
        
    new_lvl = lvl + actual_amount
    new_candies = candies_owned - actual_amount
    
    cursor.execute("UPDATE user_pokemon SET level = ? WHERE id = ?", (new_lvl, pkmn_id))
    cursor.execute("UPDATE users SET candy = ? WHERE user_id = ?", (new_candies, user.id))
    conn.commit()
    conn.close()
    
    success_text = (
        f"🍭 Rare Candy Used!\n\n"
        f"⬆️ {pk_name} grew from Lv. {lvl} → Lv. {new_lvl}!\n\n"
        f"🍬 Candies Remaining: {new_candies}"
    )
    
    keyboard = []
    if new_lvl < 100 and new_candies > 0:
        buttons = [InlineKeyboardButton("[+1]", callback_data=f"candy_use_{pkmn_id}_1")]
        if new_candies >= 5:
            buttons.append(InlineKeyboardButton("[+5]", callback_data=f"candy_use_{pkmn_id}_5"))
        if new_candies >= 10:
            buttons.append(InlineKeyboardButton("[+10]", callback_data=f"candy_use_{pkmn_id}_10"))
        keyboard.append(buttons)
        
    reply_markup = InlineKeyboardMarkup(keyboard) if keyboard else None
    
    await query.edit_message_text(success_text, reply_markup=reply_markup)
    
    # Process level up triggers
    await check_evolution_eligibility(pk_name, p_api_id, new_lvl, context, query.message.chat_id)
    await check_new_moves(user.id, pkmn_id, pk_name, p_api_id, lvl, new_lvl, moves_json, context, query.message.chat_id)

# ════════════════════════════════════ SQUAD SYSTEM ════════════════════════════════════

# ── Helper Functions ─────────────────────────────────────────────────────────────────

def get_user_squads(user_id):
    """Returns all squads (rows) for a user."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id, team_name, pokemon_ids, is_active FROM user_squads WHERE user_id = ? ORDER BY id ASC", (user_id,))
    rows = cursor.fetchall()
    conn.close()
    return rows  # [(id, team_name, pokemon_ids_json, is_active), ...]

def get_active_squad(user_id):
    """Returns the active squad row or None."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id, team_name, pokemon_ids, is_active FROM user_squads WHERE user_id = ? AND is_active = 1 LIMIT 1", (user_id,))
    row = cursor.fetchone()
    conn.close()
    return row

def save_squad_pokemon_ids(squad_id, pokemon_ids: list):
    """Saves the pokemon_ids list for a squad."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE user_squads SET pokemon_ids = ? WHERE id = ?", (json.dumps(pokemon_ids), squad_id))
    conn.commit()
    conn.close()

def set_active_team_db(user_id, squad_id):
    """Sets one squad as active, deactivating all others for that user."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE user_squads SET is_active = 0 WHERE user_id = ?", (user_id,))
    cursor.execute("UPDATE user_squads SET is_active = 1 WHERE id = ? AND user_id = ?", (squad_id, user_id))
    conn.commit()
    conn.close()

def create_squad(user_id, team_name):
    """Creates a new squad and returns its id."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("INSERT INTO user_squads (user_id, team_name, pokemon_ids, is_active) VALUES (?, ?, '[]', 0)", (user_id, team_name))
    squad_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return squad_id

def get_squad_by_id(squad_id, user_id):
    """Returns a single squad row by id, verifying ownership."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT id, team_name, pokemon_ids, is_active FROM user_squads WHERE id = ? AND user_id = ?", (squad_id, user_id))
    row = cursor.fetchone()
    conn.close()
    return row

def get_usable_squad_pokemon(user_id, fainted_ids=None):
    """
    Returns list of (db_id, name, level, nature) for pokemon in the active squad,
    excluding any in fainted_ids.
    """
    if fainted_ids is None:
        fainted_ids = []
    squad = get_active_squad(user_id)
    if not squad:
        return []
    pokemon_ids = json.loads(squad[2] or "[]")
    if not pokemon_ids:
        return []
    usable = []
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    for pid in pokemon_ids:
        if pid in fainted_ids:
            continue
        cursor.execute("SELECT id, pokemon_name, level, nature FROM user_pokemon WHERE id = ? AND user_id = ?", (pid, user_id))
        row = cursor.fetchone()
        if row and not is_pokemon_in_camp(row[0]):
            usable.append(row)
    conn.close()
    return usable

async def build_squad_ui(user_id, squad_id=None):
    """
    Builds the main /mysquad UI text for the given squad (or the first squad).
    Returns (text, squad_row) or (None, None) if no squads.
    """
    squads = get_user_squads(user_id)
    if not squads:
        return None, None

    # Find the squad to display
    target_squad = None
    if squad_id is not None:
        for s in squads:
            if s[0] == squad_id:
                target_squad = s
                break
    if not target_squad:
        # Show active squad, or first
        for s in squads:
            if s[3] == 1:
                target_squad = s
                break
        if not target_squad:
            target_squad = squads[0]

    sid, team_name, pokemon_ids_json, is_active = target_squad
    pokemon_ids = json.loads(pokemon_ids_json or "[]")
    active_tag = " [★ Active]" if is_active else ""

    lines = [f"{team_name}{active_tag}\n", "━━━━━━━━━━━━━━━━━━\n"]

    if pokemon_ids:
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        for i, pid in enumerate(pokemon_ids, 1):
            cursor.execute("SELECT pokemon_name, nature FROM user_pokemon WHERE id = ? AND user_id = ?", (pid, user_id))
            row = cursor.fetchone()
            if row:
                lines.append(f"{i}. {_camp_name(pid, row[0])} - {row[1]}\n")
            else:
                lines.append(f"{i}. [Unknown]\n")
        conn.close()
    else:
        lines.append("(No Pokémon in this team)\n")

    lines.append(f"\n━━━━━━━━━━━━━━━━━━\n")
    lines.append(f"Pokémon: [{len(pokemon_ids)}/6]\n")
    lines.append(f"Sort: Level ▼ | Display: Nature")

    text = "".join(lines)
    return text, target_squad

# ── /mysquad Command ──────────────────────────────────────────────────────────────────

async def mysquad(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Main command for managing battle squads."""
    user = update.effective_user
    squads = get_user_squads(user.id)

    # Auto-create Team 1 if none exist
    if not squads:
        squad_id = create_squad(user.id, "Team 1")
        set_active_team_db(user.id, squad_id)
        squads = get_user_squads(user.id)

    text, target_squad = await build_squad_ui(user.id)
    sid = target_squad[0]

    keyboard = _squad_main_keyboard(sid)
    await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(keyboard))

def _squad_main_keyboard(squad_id):
    return [
        [InlineKeyboardButton("➕ Add Poke", callback_data=f"sq_add_{squad_id}"),
         InlineKeyboardButton("➖ Remove Poke", callback_data=f"sq_rem_{squad_id}")],
        [InlineKeyboardButton("🔄 Swap Order", callback_data=f"sq_swap_{squad_id}_pick"),
         InlineKeyboardButton("🌟 Set Active", callback_data=f"sq_setactive_{squad_id}")],
        [InlineKeyboardButton("📋 Teams", callback_data=f"sq_teams_{squad_id}"),
         InlineKeyboardButton("➕ New Team", callback_data=f"sq_newteam_{squad_id}")],
    ]

# ── Squad Callbacks ───────────────────────────────────────────────────────────────────

async def squad_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Master callback router for all sq_ prefixed callbacks."""
    query = update.callback_query
    user = query.from_user

    data = query.data  # e.g. sq_add_5, sq_rem_5, sq_swap_5_pick, sq_swap_5_1_3, etc.
    parts = data.split("_")
    action = parts[1]  # add / rem / swap / setactive / teams / newteam / viewteam / confirm_newteam

    # ── Ownership guard: extract squad_id and verify it belongs to this user ──
    # viewteam, setdo, and swapdo also carry squad_id in parts[2]
    try:
        cand_squad_id = int(parts[2])
        # get_squad_by_id already checks user_id; if it returns None → not theirs
        cand_squad = get_squad_by_id(cand_squad_id, user.id)
        if cand_squad is None:
            # Squad doesn't belong to this user
            if not await validate_owner(query, -1):  # -1 never matches, always rejects
                return
    except (IndexError, ValueError):
        pass  # No squad_id in parts (shouldn't happen); let later validation handle it

    await query.answer()

    # ── VIEW A SPECIFIC TEAM ──
    if action == "viewteam":
        squad_id = int(parts[2])
        squad = get_squad_by_id(squad_id, user.id)
        if not squad:
            await query.answer("Squad not found.", show_alert=True)
            return
        text, target = await build_squad_ui(user.id, squad_id=squad_id)
        keyboard = _squad_main_keyboard(squad_id)
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
        return

    # Extract squad_id from parts[2] for most actions
    try:
        squad_id = int(parts[2])
    except (IndexError, ValueError):
        await query.answer("Invalid action.", show_alert=True)
        return

    squad = get_squad_by_id(squad_id, user.id)
    if not squad:
        await query.answer("Squad not found.", show_alert=True)
        return

    sid, team_name, pokemon_ids_json, is_active = squad
    pokemon_ids = json.loads(pokemon_ids_json or "[]")

    # ── ADD POKEMON ──
    if action == "add":
        if len(pokemon_ids) >= 6:
            await query.answer("Squad is full (max 6)!", show_alert=True)
            return

        page = 1
        if len(parts) >= 4:
            try:
                page = int(parts[3])
            except ValueError:
                page = 1

        # Fetch all owned pokemon using the standard find_duplicate_pokemon schema
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute(
            """SELECT id, pokemon_id, pokemon_name, level, nature,
                   iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe,
                   ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe,
                   caught_at
               FROM user_pokemon WHERE user_id = ?""",
            (user.id,)
        )
        all_owned = cursor.fetchall()
        conn.close()

        # Filter out pokemon already in squad
        available = [r for r in all_owned if r[0] not in pokemon_ids]

        if not available:
            await query.edit_message_text(
                f"All your Pokémon are already in {team_name}!",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data=f"sq_viewteam_{squad_id}")]])
            )
            return

        settings = get_user_settings(user.id)
        sorted_rows = sort_pokemon_results(available, settings)
        total = len(sorted_rows)
        total_pages = max(1, math.ceil(total / STATS_SELECT_PAGE_SIZE))
        page = max(1, min(page, total_pages))
        offset = (page - 1) * STATS_SELECT_PAGE_SIZE
        page_rows = sorted_rows[offset: offset + STATS_SELECT_PAGE_SIZE]

        display_mode = settings["display_mode"]
        sort_mode = settings["sort_mode"]
        sort_order = settings["sort_order"]
        sort_label = SORT_MODE_LABELS.get(sort_mode, sort_mode.title())
        sort_arrow = "▼" if sort_order == "desc" else "▲"
        display_label = DISPLAY_MODE_LABELS.get(display_mode, display_mode.title())

        lines = [f"➕ Add Pokémon to {team_name}\n"]
        for i, row in enumerate(page_rows, start=1):
            global_idx = offset + i
            val = format_display_value(row, display_mode)
            entry = f"{global_idx}. {_camp_name(row[0], row[2])}"
            if display_mode != "none" and val:
                entry += f" - {val}"
            lines.append(entry)
        lines.append(f"\nPage: {page}/{total_pages}")
        lines.append(f"Sort: {sort_label} {sort_arrow} | Display: {display_label}")
        text = "\n".join(lines)

        # Number buttons → sq_addpick_{squad_id}_{db_id}
        kbd = []
        btn_row = []
        for i, row in enumerate(page_rows):
            global_idx = offset + i + 1
            btn_row.append(InlineKeyboardButton(str(global_idx), callback_data=f"sq_addpick_{squad_id}_{row[0]}"))
            if len(btn_row) == 5:
                kbd.append(btn_row)
                btn_row = []
        if btn_row:
            kbd.append(btn_row)

        nav_row = []
        if page > 1:
            nav_row.append(InlineKeyboardButton("⬅️", callback_data=f"sq_add_{squad_id}_{page - 1}"))
        if page < total_pages:
            nav_row.append(InlineKeyboardButton("➡️", callback_data=f"sq_add_{squad_id}_{page + 1}"))
        if nav_row:
            kbd.append(nav_row)
        kbd.append([InlineKeyboardButton("🔙 Back", callback_data=f"sq_viewteam_{squad_id}")])

        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kbd))
        return

    # ── ADD POKEMON — PICK ──
    if action == "addpick":
        pkmn_db_id = int(parts[3])
        squad = get_squad_by_id(squad_id, user.id)
        sid, team_name, pokemon_ids_json, is_active = squad
        pokemon_ids = json.loads(pokemon_ids_json or "[]")

        # Verify ownership
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute("SELECT pokemon_name FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_db_id, user.id))
        row = cursor.fetchone()
        conn.close()

        if not row:
            await query.answer("Pokémon not found.", show_alert=True)
            return
        if is_pokemon_in_camp(pkmn_db_id):
            await query.answer("This Pokemon is in The Camp", show_alert=True)
            return
        if len(pokemon_ids) >= 6:
            await query.answer("Squad is full!", show_alert=True)
            return
        if pkmn_db_id in pokemon_ids:
            await query.answer("Already in this squad!", show_alert=True)
            return

        pokemon_ids.append(pkmn_db_id)
        save_squad_pokemon_ids(squad_id, pokemon_ids)

        text, target = await build_squad_ui(user.id, squad_id=squad_id)
        keyboard = _squad_main_keyboard(squad_id)
        await query.edit_message_text(
            f"✅ {row[0]} added to {team_name}!\n\n{text}",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    # ── REMOVE POKEMON ──
    if action == "rem":
        if not pokemon_ids:
            await query.answer("Squad is already empty!", show_alert=True)
            return

        text = f"➖ Remove Pokémon from {team_name}\n\nSelect Pokémon to remove:\n"
        keyboard = []
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        for i, pid in enumerate(pokemon_ids, 1):
            cursor.execute("SELECT pokemon_name, level FROM user_pokemon WHERE id = ? AND user_id = ?", (pid, user.id))
            row = cursor.fetchone()
            label = f"{i}. {row[0]} Lv.{row[1]}" if row else f"Slot {i}"
            keyboard.append([InlineKeyboardButton(label, callback_data=f"sq_rempick_{squad_id}_{pid}")])
        conn.close()
        keyboard.append([InlineKeyboardButton("🔙 Back", callback_data=f"sq_viewteam_{squad_id}")])
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
        return

    # ── REMOVE POKEMON — PICK ──
    if action == "rempick":
        pkmn_db_id = int(parts[3])
        squad = get_squad_by_id(squad_id, user.id)
        sid, team_name, pokemon_ids_json, is_active = squad
        pokemon_ids = json.loads(pokemon_ids_json or "[]")

        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute("SELECT pokemon_name FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_db_id, user.id))
        row = cursor.fetchone()
        conn.close()

        if pkmn_db_id not in pokemon_ids:
            await query.answer("Pokémon not in squad.", show_alert=True)
            return

        pokemon_ids.remove(pkmn_db_id)
        save_squad_pokemon_ids(squad_id, pokemon_ids)

        pkmn_name = row[0] if row else "Unknown"
        text, target = await build_squad_ui(user.id, squad_id=squad_id)
        keyboard = _squad_main_keyboard(squad_id)
        await query.edit_message_text(
            f"❌ {pkmn_name} removed from {team_name}!\n\n{text}",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    # ── SWAP ORDER ──
    if action == "swap":
        # parts: sq_swap_{squad_id}_pick  OR  sq_swap_{squad_id}_{slot_from}_{slot_to}
        if len(parts) < 4:
            await query.answer("Invalid swap data.", show_alert=True)
            return

        sub = parts[3]

        if sub == "pick":
            # Step 1: pick source slot
            if not pokemon_ids:
                await query.answer("Squad is empty.", show_alert=True)
                return
            text = f"🔄 Swap Order — {team_name}\n\nSelect Pokémon to move:\n"
            conn = sqlite3.connect("trainers.db")
            cursor = conn.cursor()
            keyboard = []
            row_btns = []
            for i, pid in enumerate(pokemon_ids):
                cursor.execute("SELECT pokemon_name FROM user_pokemon WHERE id = ?", (pid,))
                r = cursor.fetchone()
                label = f"{i+1}. {r[0]}" if r else f"Slot {i+1}"
                row_btns.append(InlineKeyboardButton(str(i+1), callback_data=f"sq_swap_{squad_id}_{i}_dst"))
                if len(row_btns) == 3:
                    keyboard.append(row_btns)
                    row_btns = []
            if row_btns:
                keyboard.append(row_btns)
            conn.close()
            keyboard.append([InlineKeyboardButton("🔙 Back", callback_data=f"sq_viewteam_{squad_id}")])
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
            return

        elif sub.isdigit() and len(parts) == 5 and parts[4] == "dst":
            # Step 2: pick destination slot
            src = int(sub)
            squad = get_squad_by_id(squad_id, user.id)
            sid, team_name, pokemon_ids_json, is_active = squad
            pokemon_ids = json.loads(pokemon_ids_json or "[]")

            conn = sqlite3.connect("trainers.db")
            cursor = conn.cursor()
            src_name = "?"
            cursor.execute("SELECT pokemon_name FROM user_pokemon WHERE id = ?", (pokemon_ids[src],))
            r = cursor.fetchone()
            if r:
                src_name = r[0]
            conn.close()

            text = f"🔄 Moving: {src_name} (Slot {src+1})\n\nSelect destination slot:\n"
            keyboard = []
            row_btns = []
            for i in range(len(pokemon_ids)):
                if i == src:
                    row_btns.append(InlineKeyboardButton(f"[{i+1}]", callback_data=f"sq_noop"))
                else:
                    row_btns.append(InlineKeyboardButton(str(i+1), callback_data=f"sq_swapdo_{squad_id}_{src}_{i}"))
                if len(row_btns) == 3:
                    keyboard.append(row_btns)
                    row_btns = []
            if row_btns:
                keyboard.append(row_btns)
            keyboard.append([InlineKeyboardButton("🔙 Back", callback_data=f"sq_swap_{squad_id}_pick")])
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
            return

    # ── SWAP DO ──
    if action == "swapdo":
        src = int(parts[3])
        dst = int(parts[4])
        squad = get_squad_by_id(squad_id, user.id)
        sid, team_name, pokemon_ids_json, is_active = squad
        pokemon_ids = json.loads(pokemon_ids_json or "[]")

        if src >= len(pokemon_ids) or dst >= len(pokemon_ids):
            await query.answer("Invalid slot.", show_alert=True)
            return

        # Swap
        pokemon_ids[src], pokemon_ids[dst] = pokemon_ids[dst], pokemon_ids[src]
        save_squad_pokemon_ids(squad_id, pokemon_ids)

        # Get moved pokemon name
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute("SELECT pokemon_name FROM user_pokemon WHERE id = ?", (pokemon_ids[dst],))
        r = cursor.fetchone()
        conn.close()
        moved_name = r[0] if r else "Pokémon"

        text, target = await build_squad_ui(user.id, squad_id=squad_id)
        keyboard = _squad_main_keyboard(squad_id)
        await query.edit_message_text(
            f"✅ {moved_name} moved to Slot {dst+1}!\n\n{text}",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    # ── NO-OP (already selected slot) ──
    if action == "noop":
        await query.answer("That's the current slot!", show_alert=True)
        return

    # ── SET ACTIVE ──
    if action == "setactive":
        squads = get_user_squads(user.id)
        text = "🌟 Choose Active Team:\n\n"
        keyboard = []
        for s in squads:
            s_id, s_name, _, s_active = s
            label = f"{'★ ' if s_active else ''}{s_name}"
            keyboard.append([InlineKeyboardButton(label, callback_data=f"sq_setdo_{s_id}")])
        keyboard.append([InlineKeyboardButton("🔙 Back", callback_data=f"sq_viewteam_{squad_id}")])
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
        return

    # ── SET ACTIVE — DO ──
    if action == "setdo":
        set_active_team_db(user.id, squad_id)
        squad = get_squad_by_id(squad_id, user.id)
        team_name = squad[1] if squad else "Team"
        text, target = await build_squad_ui(user.id, squad_id=squad_id)
        keyboard = _squad_main_keyboard(squad_id)
        await query.edit_message_text(
            f"✅ {team_name} is now active!\n\n{text}",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    # ── TEAMS LIST ──
    if action == "teams":
        squads = get_user_squads(user.id)
        text = "📋 Your Teams:\n\n"
        keyboard = []
        for s in squads:
            s_id, s_name, pids_json, s_active = s
            pids = json.loads(pids_json or "[]")
            label = f"{'★ ' if s_active else ''}{s_name} [{len(pids)}/6]"
            keyboard.append([InlineKeyboardButton(label, callback_data=f"sq_viewteam_{s_id}")])
        keyboard.append([InlineKeyboardButton("➕ New Team", callback_data=f"sq_newteam_{squad_id}")])
        keyboard.append([InlineKeyboardButton("🔙 Back", callback_data=f"sq_viewteam_{squad_id}")])
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
        return

    # ── NEW TEAM ──
    if action == "newteam":
        existing = get_user_squads(user.id)
        if len(existing) >= 5:
            await query.answer("Max 5 teams allowed!", show_alert=True)
            return
        new_name = f"Team {len(existing) + 1}"
        new_id = create_squad(user.id, new_name)
        text, target = await build_squad_ui(user.id, squad_id=new_id)
        keyboard = _squad_main_keyboard(new_id)
        await query.edit_message_text(
            f"✅ {new_name} created!\n\n{text}",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    # Fallback: go back to main squad view
    text, target = await build_squad_ui(user.id, squad_id=squad_id)
    if text:
        keyboard = _squad_main_keyboard(squad_id)
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))

# ═══════════════════════════════════════════════════════════════════════════════════════
# ════════════════════════════════════ SHOP COMMANDS ════════════════════════════════════

async def novastore(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Displays the shop UI and available items."""
    user = update.effective_user

    # ── Battle restriction: block store access during any active battle ──────
    if _is_in_battle(user.id) or context.user_data.get('safari_active'):
        await update.message.reply_text(
            "❌ You cannot access the Nova Market while battling!\n\n"
            "Finish your battle first."
        )
        return
    # ─────────────────────────────────────────────────────────────────────────

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT nova_rupee FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    conn.close()
    
    if not res:
        await update.message.reply_text("You haven't registered yet! Type /start to begin your journey.")
        return
        
    rupees = res[0] or 0
    
    ui = (
        "╔══════════════════════════════╗\n"
        "🛒 P O K E N O V A M A R K E T 🛒\n"
        "╚══════════════════════════════╝\n\n"
        f"💰 Your Nova Rupees 💶 : {rupees}\n\n"
        "━━━━━━━━━━━━━━━━━━ 🎯 Poké Balls ━━━━━━━━━━━━━━━━━━\n\n"
        "⚪ Regular Ball — 10 💴\n"
        "🔵 Great Ball — 20 💴\n"
        "🟡 Ultra Ball — 25 💴\n"
        "🔁 Repeat Ball — 25 💴\n"
        "🌿 Nest Ball — 15 💴\n"
        "🌙 Dusk Ball — 35 💴\n\n"
        "━━━━━━━━━━━━━━━━━━ 🎒 Items ━━━━━━━━━━━━━━━━━━\n\n"
        "🍭 Rare Candy — 50 💴\n"
        "🫐 Berry — 25 💴\n"
        "🧬 Vitamin — 25 💴\n"
        "⚡ Boost — 250 💴\n\n"
        "━━━━━━━━━━━━━━━━━━ 🛍️ How To Buy ━━━━━━━━━━━━━━━━━━\n\n"
        "➤ /buy [item] [quantity]\n"
        "Example: • /buy ultra 2\n\n"
        "━━━━━━━━━━━━━━━━━━ 💸 How To Sell ━━━━━━━━━━━━━━━━━━\n\n"
        "➤ /sell [item] [quantity]\n"
        "Example: • /sell candy 3"
    )
    await update.message.reply_text(ui)

async def buy_item(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Buys items from the novastore."""
    user = update.effective_user

    # ── Battle restriction: block purchases during any active battle ─────────
    if _is_in_battle(user.id) or context.user_data.get('safari_active'):
        await update.message.reply_text(
            "❌ You cannot access the Nova Market while battling!\n\n"
            "Finish your battle first."
        )
        return
    # ─────────────────────────────────────────────────────────────────────────

    if len(context.args) < 2:
        await update.message.reply_text("❌ Invalid format. Use /buy [item] [quantity]")
        return
        
    item_name = context.args[0].lower()
    try:
        quantity = int(context.args[1])
        if quantity <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Invalid quantity.")
        return
        
    if item_name not in ITEM_PRICES:
        await update.message.reply_text("❌ Invalid item.")
        return
        
    cost = ITEM_PRICES[item_name] * quantity
    db_col = ITEM_DB_COLS[item_name]
    ui_name = ITEM_UI_NAMES[item_name]
    
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT nova_rupee FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    
    if not res:
        conn.close()
        await update.message.reply_text("You haven't registered yet! Type /start to begin your journey.")
        return
        
    rupees = res[0] or 0
    
    if rupees < cost:
        conn.close()
        await update.message.reply_text("❌ You don't have enough Nova Rupees.")
        return
        
    cursor.execute(f"UPDATE users SET nova_rupee = nova_rupee - ?, {db_col} = {db_col} + ? WHERE user_id = ?", (cost, quantity, user.id))
    conn.commit()
    
    cursor.execute("SELECT nova_rupee FROM users WHERE user_id = ?", (user.id,))
    new_bal = cursor.fetchone()[0]
    conn.close()
    
    ui = (
        "✅ Purchase Successful!\n\n"
        f"🛒 Bought: {ui_name} x{quantity}\n"
        f"💸 Cost: {cost} 💴\n"
        f"💰 Remaining Balance: {new_bal} 💴"
    )
    await update.message.reply_text(ui)

async def sell_item(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Sells items back to the novastore for half price."""
    user = update.effective_user
    if len(context.args) < 2:
        await update.message.reply_text("❌ Invalid format. Use /sell [item] [quantity]")
        return
        
    item_name = context.args[0].lower()
    try:
        quantity = int(context.args[1])
        if quantity <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Invalid quantity.")
        return
        
    if item_name not in ITEM_PRICES:
        await update.message.reply_text("❌ Invalid item.")
        return
        
    earn = (ITEM_PRICES[item_name] // 2) * quantity
    db_col = ITEM_DB_COLS[item_name]
    ui_name = ITEM_UI_NAMES[item_name]
    
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(f"SELECT {db_col} FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    
    if not res:
        conn.close()
        await update.message.reply_text("You haven't registered yet! Type /start to begin your journey.")
        return
        
    current_amount = res[0] or 0
    
    if current_amount < quantity:
        conn.close()
        await update.message.reply_text("❌ You don't have enough of this item to sell.")
        return
        
    cursor.execute(f"UPDATE users SET nova_rupee = nova_rupee + ?, {db_col} = {db_col} - ? WHERE user_id = ?", (earn, quantity, user.id))
    conn.commit()
    
    cursor.execute("SELECT nova_rupee FROM users WHERE user_id = ?", (user.id,))
    new_bal = cursor.fetchone()[0]
    conn.close()
    
    ui = (
        "💸 Sold Successfully!\n\n"
        f"📦 Sold: {ui_name} x{quantity}\n"
        f"💰 Earned: {earn} 💴\n"
        f"💳 New Balance: {new_bal} 💴"
    )
    await update.message.reply_text(ui)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Starts the conversation and sends the Professor introduction."""
    if update.effective_chat.type != "private":
        keyboard = [[InlineKeyboardButton("Open Bot In Private", url="https://t.me/PokeNova_Bot?start=cmd_start")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text("Please open the bot in private chat to continue.", reply_markup=reply_markup)
        return ConversationHandler.END

    user = update.effective_user
    
    # Check if user is already registered to prevent re-doing the start flow
    if is_registered(user.id):
        await update.message.reply_text(
            "Professor Orion: You've already received your starter! Your journey is underway. Type /stats to see your Pokemon's stats."
        )
        return ConversationHandler.END

    intro_text = (
        "Hey there, trainer! 🌟\n\n"
        "Welcome to the incredible world of monsters, mysteries, and battles! "
        "I am Professor Orion. In this vast world, fascinating creatures known as Pokémon live alongside humans...\n\n"
        "Some play with them, some battle with them, and others dedicate their lives to studying their hidden secrets.\n\n"
        "But enough about me! Before your journey officially begins...\n"
        "Tell me, what is your trainer name? (Type your name below)"
    )

    # 1. Professor Introduction & Image
    await update.message.reply_photo(
        photo="https://files.catbox.moe/k90aur.jpg",
        caption=intro_text
    )
    
    # Move to the next state: ASK_NAME
    return ASK_NAME

async def receive_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receives the trainer's name and asks them to pick a starter."""
    trainer_name = update.message.text
    # Save name in temporary context data
    context.user_data["trainer_name"] = trainer_name

    # 3. Choose Starter Pokémon (Kanto)
    keyboard = [
        [
            InlineKeyboardButton("🌿 Bulbasaur", callback_data="starter_bulbasaur"),
            InlineKeyboardButton("🔥 Charmander", callback_data="starter_charmander"),
            InlineKeyboardButton("💧 Squirtle", callback_data="starter_squirtle"),
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(
        f"Ah, {trainer_name}! A fantastic name with a powerful aura! ✨\n\n"
        f"Now comes the most important choice of your life. Which of these three Pokémon will partner with you on your grand adventure?",
        reply_markup=reply_markup
    )

    return CHOOSE_STARTER

async def confirm_starter_prompt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Prompts the user to confirm their starter choice and displays its image."""
    query = update.callback_query
    await query.answer()
    
    starter_choice = query.data.split("_")[1]
    
    # Fetch Starter Image from PokeAPI for the confirmation message
    sprite_url = None
    try:
        async with aiohttp.ClientSession() as session:
            api_url = f"https://pokeapi.co/api/v2/pokemon/{starter_choice}"
            async with session.get(api_url) as response:
                if response.status == 200:
                    data = await response.json()
                    # Using the official artwork sprite
                    sprite_url = data["sprites"]["other"]["official-artwork"]["front_default"]
    except Exception as e:
        logger.error(f"PokeAPI fetch failed during confirmation: {e}")
    
    keyboard = [
        [
            InlineKeyboardButton(f"✅ Yes, choose {starter_choice.capitalize()}!", callback_data=f"confirm_{starter_choice}"),
        ],
        [
            InlineKeyboardButton("❌ No, let me pick again", callback_data="back_starter")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    caption_text = f"You are about to choose {starter_choice.capitalize()} as your partner! Are you absolutely sure?"
    
    # Delete the old text message because we cannot edit a text message into a photo message directly
    await query.message.delete()
    
    if sprite_url:
        await context.bot.send_photo(
            chat_id=query.message.chat_id,
            photo=sprite_url,
            caption=caption_text,
            reply_markup=reply_markup
        )
    else:
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=caption_text,
            reply_markup=reply_markup
        )
    
    return CHOOSE_STARTER

async def back_to_starter_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Takes the user back to the starter selection menu."""
    query = update.callback_query
    await query.answer()
    
    trainer_name = context.user_data.get("trainer_name", "Trainer")
    
    keyboard = [
        [
            InlineKeyboardButton("🌿 Bulbasaur", callback_data="starter_bulbasaur"),
            InlineKeyboardButton("🔥 Charmander", callback_data="starter_charmander"),
            InlineKeyboardButton("💧 Squirtle", callback_data="starter_squirtle"),
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    text_content = (
        f"Ah, {trainer_name}! A fantastic name with a powerful aura! ✨\n\n"
        f"Now comes the most important choice of your life. Which of these three Pokémon will partner with you on your grand adventure?"
    )
    
    # Delete the photo confirmation message and send a text message
    await query.message.delete()
    await context.bot.send_message(
        chat_id=query.message.chat_id,
        text=text_content,
        reply_markup=reply_markup
    )
    
    return CHOOSE_STARTER

async def choose_starter(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handles the starter choice, animates the scanning, fetches PokeAPI, and gives rewards."""
    query = update.callback_query
    await query.answer()

    # Extract the chosen starter from callback data (e.g., "confirm_charmander" -> "charmander")
    starter_choice = query.data.split("_")[1]
    trainer_name = context.user_data.get("trainer_name", "Trainer")
    user = query.from_user

    # 4. Small Animation / Progress Feeling
    # Delete the photo confirmation message and send text for the animation sequence
    await query.message.delete()
    msg = await context.bot.send_message(
        chat_id=query.message.chat_id,
        text=f"Scanning {starter_choice.capitalize()}'s biometric data... 🔄"
    )
    await asyncio.sleep(1.5)
    
    await msg.edit_text("Linking Pokéball to your trainer ID... 🧬")
    await asyncio.sleep(1.5)
    
    await msg.edit_text("Pokédex Registered ✔️")
    await asyncio.sleep(1)

    # Fetch Starter Image from PokeAPI
    sprite_url = None
    try:
        async with aiohttp.ClientSession() as session:
            api_url = f"https://pokeapi.co/api/v2/pokemon/{starter_choice}"
            async with session.get(api_url) as response:
                if response.status == 200:
                    data = await response.json()
                    # Using the official artwork sprite
                    sprite_url = data["sprites"]["other"]["official-artwork"]["front_default"]
    except Exception as e:
        logger.error(f"PokeAPI fetch failed: {e}")

    # Generate Starter Nature and IVs
    nature = random.choice(list(NATURES.keys()))
    ivs = generate_random_ivs()

    # Save to Database
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    
    # Insert Pokemon first to get ID
    cursor.execute("""
        INSERT INTO user_pokemon 
        (user_id, pokemon_id, pokemon_name, level, nature, iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe, is_active)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
    """, (user.id, starter_choice.lower(), starter_choice.capitalize(), 5, nature, ivs["hp"], ivs["attack"], ivs["defense"], ivs["special-attack"], ivs["special-defense"], ivs["speed"]))
    new_pokemon_id = cursor.lastrowid

    cursor.execute(
        """
        INSERT OR REPLACE INTO users (user_id, username, trainer_name, starter, starter_level, pokeballs, greatballs, ultraballs, nova_rupee, beginner_crate, exp, candy, vitamin, boost, berry, active_pokemon_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user.id, user.username, trainer_name, starter_choice.capitalize(), 5, 10, 5, 3, 200, 1, 0, 0, 0, 0, 0, new_pokemon_id)
    )
    conn.commit()
    conn.close()

    # 5. Give Starting Rewards
    reward_text = (
        f"🎉 Congratulations, {trainer_name}! You and {starter_choice.capitalize()} are now officially partners!\n\n"
        f"To help you hit the ground running, Professor Orion has gifted you a starting kit:\n"
        f"🎒 10x Pokéballs\n"
        f"🔵 5x Great Balls\n"
        f"🟡 3x Ultra Balls\n"
        f"💎 200 Nova Rupee 💶\n"
        f"🎁 1x Beginner Crate\n\n"
        f"The world is vast and full of dangers. Your journey begins now. Good luck!"
    )

    # Send the final message with the PokeAPI image (if successfully fetched)
    if sprite_url:
        await msg.delete()
        await context.bot.send_photo(
            chat_id=query.message.chat_id,
            photo=sprite_url,
            caption=reward_text
        )
    else:
        await msg.edit_text(reward_text)

    # Clear temp data and end conversation
    context.user_data.clear()
    return ConversationHandler.END

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Cancels and ends the conversation."""
    await update.message.reply_text(
        "Registration cancelled. Come back when you are ready to begin your journey! Type /start to try again."
    )
    context.user_data.clear()
    return ConversationHandler.END

async def travel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the /Travel command and displays all regions."""
    user = update.effective_user

    # Block travel while inside the Safari Zone
    if context.user_data.get('safari_active'):
        region = context.user_data.get('safari_region', 'Unknown')
        await update.message.reply_text(
            f"You cannot change regions while inside the <b>{region} Safari Zone</b>.\n"
            "Leave using /exit first.",
            parse_mode="HTML"
        )
        return

    # Fetch user's current region
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT current_region FROM users WHERE user_id = ?", (user.id,))
        result = cursor.fetchone()
        current_region = result[0] if result and result[0] else "Kanto"
    except sqlite3.OperationalError:
        current_region = "Kanto"
    conn.close()

    # Define the base layout of regions
    regions_layout = [
        ["Kanto", "Johto", "Hoenn"],
        ["Sinnoh", "Unova", "Kalos"],
        ["Alola", "Galar"]
    ]

    keyboard = []
    for row in regions_layout:
        btn_row = []
        for r in row:
            if r == current_region:
                # Embed owner_id so "already in this region" button is also owner-only
                btn_row.append(InlineKeyboardButton(f"📍 {r}", callback_data=f"region_current_{user.id}"))
            else:
                btn_row.append(InlineKeyboardButton(r, callback_data=f"region_{r.lower()}_{user.id}"))
        keyboard.append(btn_row)

    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_photo(
        photo="https://files.catbox.moe/belc2a.jpg",
        caption=f"Current Region: {current_region}\n\n✈️ Where would you like to travel to? Select a region below:",
        reply_markup=reply_markup
    )

async def travel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the region selection callback from the /Travel command."""
    query = update.callback_query
    user  = query.from_user

    # ── Ownership guard: format is region_{name}_{owner_id} ──────────────────
    raw = query.data  # e.g. "region_kanto_123456789" or "region_current_123456789"
    raw_parts = raw.split("_")
    if len(raw_parts) >= 3:
        try:
            owner_id = int(raw_parts[-1])
            if not await validate_owner(query, owner_id):
                return
        except ValueError:
            await query.answer("This menu belongs to another trainer.", show_alert=True)
            return
    else:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return
    # ─────────────────────────────────────────────────────────────────────────

    # "region_current_{owner_id}" — already in this region
    if raw_parts[1] == "current":
        await query.answer("You are already in this region!", show_alert=True)
        return
        
    await query.answer()
    
    # Extract the chosen region from callback data (e.g., "region_kanto_..." -> "Kanto")
    region = raw_parts[1].capitalize()
    
    # Save the selected region to the database
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET current_region = ? WHERE user_id = ?", (region, user.id))
    conn.commit()
    conn.close()
    
    await query.edit_message_caption(caption=f"✈️ You have safely arrived in the {region} region! Good luck on your adventures here.")

async def get_evolution_stage(session: aiohttp.ClientSession, species_url: str, pokemon_name: str) -> str:
    """Determines the evolution stage of a Pokémon automatically via PokeAPI."""
    try:
        async with session.get(species_url) as resp:
            if resp.status != 200:
                return 'base'
            species_data = await resp.json()
            
            # Check for legendary/mythical status fallback
            if species_data.get("is_legendary"):
                return 'legendary'
            if species_data.get("is_mythical"):
                return 'mythical'

            evo_chain_url = species_data["evolution_chain"]["url"]

        async with session.get(evo_chain_url) as resp:
            if resp.status != 200:
                return 'base'
            evo_data = await resp.json()
            chain = evo_data["chain"]

            # Recursively traverse the evolution tree
            def find_node(current_node, target_name, depth=0):
                if current_node["species"]["name"].lower() == target_name.lower():
                    has_evos = len(current_node["evolves_to"]) > 0
                    return depth, has_evos
                for next_node in current_node["evolves_to"]:
                    res = find_node(next_node, target_name, depth + 1)
                    if res:
                        return res
                return None
            
            result = find_node(chain, pokemon_name)
            if not result:
                return 'base'
            
            depth, has_evos = result
            
            if depth == 0:
                return 'base' if has_evos else 'single'
            else:
                return 'middle' if has_evos else 'final'

    except Exception as e:
        logger.error(f"Error determining evolution stage: {e}")
        return 'base'

def calculate_level(stage: str, rarity: str) -> int:
    """Calculates a logical level based on rarity and evolution stage."""
    if rarity == 'mythical' or stage == 'mythical':
        return random.randint(75, 80)
    if rarity == 'legendary' or stage == 'legendary':
        return random.randint(70, 85)
        
    if stage == 'base':
        return random.randint(1, 25)
    elif stage == 'middle':
        return random.randint(20, 40)
    elif stage == 'final':
        return random.randint(40, 60)
    elif stage == 'single':
        return random.randint(15, 45)
        
    return random.randint(1, 100) # Safe fallback

async def fetch_move_info(session: aiohttp.ClientSession, url: str, session_override=False):
    """Fetches move statistics required for battle UI."""
    if session_override and not session:
        async with aiohttp.ClientSession() as new_session:
            try:
                async with new_session.get(url) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return {
                            "name": data["name"],
                            "power": data.get("power") or 0,
                            "accuracy": data.get("accuracy"),
                            "type": data["type"]["name"],
                            "damage_class": data["damage_class"]["name"]
                        }
            except Exception as e:
                logger.error(f"Failed fetching move: {e}")
        return None

    try:
        async with session.get(url) as resp:
            if resp.status == 200:
                data = await resp.json()
                return {
                    "name": data["name"],
                    "power": data.get("power") or 0,
                    "accuracy": data.get("accuracy"),
                    "type": data["type"]["name"],
                    "damage_class": data["damage_class"]["name"]
                }
    except Exception as e:
        logger.error(f"Failed fetching move: {e}")
    return None

async def get_pokemon_battle_info(pokemon_id_or_name, level, ivs=None, evs=None, nature=None, stored_moves=None):
    """Dynamically fetches base stats and applies proper stat formulas."""
    try:
        async with aiohttp.ClientSession() as session:
            api_url = f"https://pokeapi.co/api/v2/pokemon/{str(pokemon_id_or_name).lower()}"
            async with session.get(api_url) as resp:
                if resp.status != 200: return None
                data = await resp.json()

                # PokeAPI base stats extraction
                base_stats = {"hp": 50, "attack": 50, "defense": 50, "special-attack": 50, "special-defense": 50, "speed": 50}
                for stat in data["stats"]:
                    stat_name = stat["stat"]["name"]
                    if stat_name in base_stats:
                        base_stats[stat_name] = stat["base_stat"]
                
                # Assign default IVs/EVs/Nature if None (wild pokemon)
                if ivs is None: ivs = generate_random_ivs()
                if evs is None: evs = {"hp": 0, "attack": 0, "defense": 0, "special-attack": 0, "special-defense": 0, "speed": 0}
                if nature is None: nature = random.choice(list(NATURES.keys()))

                # Official Stat Formulas
                max_hp = math.floor(((2 * base_stats["hp"] + ivs["hp"] + evs["hp"]/4 + 100) * level) / 100) + 10
                attack = math.floor((((2 * base_stats["attack"] + ivs["attack"] + evs["attack"]/4) * level) / 100 + 5) * get_nature_modifier(nature, "attack"))
                defense = math.floor((((2 * base_stats["defense"] + ivs["defense"] + evs["defense"]/4) * level) / 100 + 5) * get_nature_modifier(nature, "defense"))
                sp_atk = math.floor((((2 * base_stats["special-attack"] + ivs["special-attack"] + evs["special-attack"]/4) * level) / 100 + 5) * get_nature_modifier(nature, "special-attack"))
                sp_def = math.floor((((2 * base_stats["special-defense"] + ivs["special-defense"] + evs["special-defense"]/4) * level) / 100 + 5) * get_nature_modifier(nature, "special-defense"))
                speed = math.floor((((2 * base_stats["speed"] + ivs["speed"] + evs["speed"]/4) * level) / 100 + 5) * get_nature_modifier(nature, "speed"))

                # Extract types
                types = [t["type"]["name"] for t in data["types"]]

                # Fetch Catch Rate
                catch_rate = 45
                species_url = data["species"]["url"]
                async with session.get(species_url) as s_resp:
                    if s_resp.status == 200:
                        s_data = await s_resp.json()
                        catch_rate = s_data.get("capture_rate", 45)

                # Extract Level-up Moves
                moves_data = []
                if stored_moves:
                    for m_name in stored_moves:
                        mi = await fetch_move_info(session, f"https://pokeapi.co/api/v2/move/{m_name}/")
                        if mi: moves_data.append(mi)
                else:
                    valid_moves = []
                    for m in data["moves"]:
                        for v in m["version_group_details"]:
                            if v["move_learn_method"]["name"] == "level-up" and v["level_learned_at"] <= level:
                                valid_moves.append((v["level_learned_at"], m["move"]["url"], m["move"]["name"]))
                                break
                    
                    valid_moves.sort(key=lambda x: x[0], reverse=True)

                    seen_moves = set()
                    for lvl, url, m_name in valid_moves:
                        if m_name not in seen_moves:
                            seen_moves.add(m_name)
                            mi = await fetch_move_info(session, url)
                            if mi and mi.get("power", 0) > 0 and mi.get("damage_class") != "status":
                                moves_data.append(mi)
                                if len(moves_data) == 4:
                                    break

                if not moves_data:
                    mi = await fetch_move_info(session, "https://pokeapi.co/api/v2/move/33/") # Tackle
                    if mi: moves_data.append(mi)

                return {
                    "id": data["id"],
                    "name": data["name"].capitalize(),
                    "base_stats": base_stats,
                    "ivs": ivs,
                    "evs": evs,
                    "nature": nature,
                    "max_hp": max_hp,
                    "attack": attack,
                    "defense": defense,
                    "sp_atk": sp_atk,
                    "sp_def": sp_def,
                    "speed": speed,
                    "types": types,
                    "moves": moves_data,
                    "catch_rate": catch_rate,
                    "sprite": data["sprites"]["other"]["official-artwork"]["front_default"]
                }
    except Exception as e:
        logger.error(f"Error fetching battle info: {e}")
        return None

def generate_hp_bar(current, maximum, length=10):
    """Generates the text-based HP bar."""
    if maximum <= 0: maximum = 1
    filled = max(0, min(length, int((current / maximum) * length)))
    return "█" * filled + "░" * (length - filled)

def format_battle_ui(wild_info, wild_hp, wild_lvl, user_name, user_info, user_hp, user_lvl):
    """Formats the Turn-Based Battle UI."""
    wild_types_str = " / ".join([f"{t.capitalize()} {TYPE_EMOJIS.get(t, '')}" for t in wild_info["types"]])
    user_types_str = " / ".join([f"{t.capitalize()} {TYPE_EMOJIS.get(t, '')}" for t in user_info["types"]])

    ui = f"Wild : {wild_info['name']}  [{wild_types_str}]\n"
    ui += f"Level : {wild_lvl} | HP : {wild_hp}/{wild_info['max_hp']}\n"
    ui += f"{generate_hp_bar(wild_hp, wild_info['max_hp'])}\n\n"

    ui += f"Turn : {user_name} ‎ ‎ ‎ ‎\n"
    ui += f"{user_info['name']}  [{user_types_str}]\n"
    ui += f"Level : {user_lvl} | HP : {user_hp}/{user_info['max_hp']}\n"
    ui += f"{generate_hp_bar(user_hp, user_info['max_hp'])}\n\n"

    for m in user_info["moves"]:
        m_type_str = f"{m['type'].capitalize()} {TYPE_EMOJIS.get(m['type'], '')}"
        accuracy_display = m['accuracy'] if m['accuracy'] is not None else "-"
        ui += f"• {m['name'].replace('-', ' ').title()} [{m_type_str}]\n"
        ui += f"Power: {m['power']} | Accuracy: {accuracy_display} | [{m['damage_class'].capitalize()}]\n"

    return ui

def has_caught_species(user_id: int, species_name: str) -> bool:
    """Returns True if the trainer already owns at least one Pokémon of the given species name.
    Comparison is case-insensitive and based on species name only (ignores nature, level, IVs, etc.)."""
    try:
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute(
            "SELECT 1 FROM user_pokemon WHERE user_id = ? AND LOWER(pokemon_name) = ? LIMIT 1",
            (user_id, species_name.strip().lower())
        )
        result = cursor.fetchone()
        conn.close()
        return result is not None
    except Exception as e:
        logger.error(f"has_caught_species error: {e}")
        return False


async def hunt(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Hunts for a wild Pokémon based on the current region."""
    if update.effective_chat.type != "private":
        keyboard = [[InlineKeyboardButton("Open Bot In Private", url="https://t.me/PokeNova_Bot?start=cmd_hunt")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text("Please open the bot in private chat to continue.", reply_markup=reply_markup)
        return

    user = update.effective_user

    # ── Anti-spam: silently drop duplicate /hunt while one is still processing ──
    if hunt_processing.get(user.id):
        return
    hunt_processing[user.id] = True
    try:
        await _hunt_inner(update, context)
    finally:
        hunt_processing[user.id] = False


async def _hunt_inner(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Core hunt logic — called exactly once per /hunt invocation."""
    user = update.effective_user
    ensure_active_pokemon(user.id)

    # ── Safari Zone branch ──────────────────────────────────────────────────
    if context.user_data.get('safari_active'):
        region = context.user_data.get('safari_region', 'Kanto')

        # Block /hunt only once the trainer has entered the action menu ([Throw Rock]/[Throw Bait]/[Catch]/[Run])
        # Merely spawning a Pokémon (State 1) still lets the trainer re-hunt.
        if context.user_data.get('safari_in_action_menu'):
            await update.message.reply_text(
                "You're already in a Safari encounter!\nFinish it first."
            )
            return

        hunt_count = context.user_data.get('safari_hunt_count', 0)
        if hunt_count >= SAFARI_HUNT_LIMIT:
            _clear_safari_state(context)
            await update.message.reply_text(
                f"The Safari Game has finished and you were kicked out of the "
                f"<b>{region} Safari Zone</b>.",
                parse_mode="HTML"
            )
            return

        safari_balls = context.user_data.get('safari_balls', 0)
        if safari_balls <= 0:
            _clear_safari_state(context)
            await update.message.reply_text(
                f"You have run out of Safari Balls and are now exiting the "
                f"<b>{region} Safari Zone</b>.",
                parse_mode="HTML"
            )
            return

        await _safari_hunt_encounter(user.id, region, context, update.message)
        return
    # ── end Safari branch ───────────────────────────────────────────────────
    
    # ── Battle lock: block /hunt if trainer already has an active wild battle ──
    if _is_in_battle(user.id):
        await update.message.reply_text("⚔️ You are already in a battle!")
        return
    # ── End battle lock check ────────────────────────────────────────────────

    # Fetch user's current region
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT current_region FROM users WHERE user_id = ?", (user.id,))
        result = cursor.fetchone()
        region = result[0] if result and result[0] else "Kanto"
    except sqlite3.OperationalError:
        region = "Kanto"
    conn.close()

    if region not in REGION_DEX:
        region = "Kanto"

    # Spawn rates: 98% Common, 1.5% Legendary, 0.5% Mythical
    roll = random.random()
    if roll <= 0.005:
        rarity = "mythical"
    elif roll <= 0.02:
        rarity = "legendary"
    else:
        rarity = "common"
        
    pokemon_id = random.choice(REGION_DEX[region][rarity])
    
    sprite_url = None
    pokemon_name = "Unknown"
    level = 1
    
    # Fetch from PokeAPI
    try:
        async with aiohttp.ClientSession() as session:
            api_url = f"https://pokeapi.co/api/v2/pokemon/{pokemon_id}"
            async with session.get(api_url) as response:
                if response.status == 200:
                    data = await response.json()
                    raw_name = data["name"]
                    pokemon_name = raw_name.capitalize()
                    
                    # Using the official artwork sprite
                    sprite_url = data["sprites"]["other"]["official-artwork"]["front_default"]
                    species_url = data["species"]["url"]
                    
                    # Determine evolution stage dynamically via API
                    if rarity == "common":
                        stage = await get_evolution_stage(session, species_url, raw_name)
                    else:
                        stage = rarity
                        
                    level = calculate_level(stage, rarity)
    except Exception as e:
        logger.error(f"PokeAPI fetch failed during hunt: {e}")
        level = random.randint(1, 100) # Fallback if API fails

    if sprite_url:
        caught_indicator = " ☆" if has_caught_species(user.id, pokemon_name) else ""
        caption = f"A wild {pokemon_name} (Lv. {level}) has appeared!{caught_indicator}"
        
        # Add the EV Yield and Battle inline buttons for the spawned Pokemon
        keyboard = [
            [
                InlineKeyboardButton("⚔️ Battle", callback_data=f"battle_{pokemon_id}_{level}_{rarity}"),
                InlineKeyboardButton("📊 EV Yields", callback_data=f"ev_{pokemon_id}_{user.id}")
            ]
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        sent_msg = await context.bot.send_photo(
            chat_id=update.message.chat_id,
            photo=sprite_url,
            caption=caption,
            reply_markup=reply_markup
        )
        # Track the latest spawn message ID
        context.user_data['active_hunt_msg_id'] = sent_msg.message_id
    else:
        await update.message.reply_text("The Pokémon fled before you could see it! (Error fetching data)")

# EV Mapping definitions for cleaner formatting
STAT_NAME_MAPPING = {
    "hp": "HP",
    "attack": "Attack",
    "defense": "Defense",
    "special-attack": "Sp. Atk",
    "special-defense": "Sp. Def",
    "speed": "Speed"
}

async def fetch_ev_yields(pokemon_id: str) -> str:
    """Helper function to fetch and format EV yield data from PokeAPI."""
    try:
        async with aiohttp.ClientSession() as session:
            api_url = f"https://pokeapi.co/api/v2/pokemon/{pokemon_id}"
            async with session.get(api_url) as response:
                if response.status == 200:
                    data = await response.json()
                    ev_lines = []
                    
                    for stat in data.get("stats", []):
                        effort = stat.get("effort", 0)
                        if effort > 0:
                            raw_stat_name = stat["stat"]["name"]
                            display_name = STAT_NAME_MAPPING.get(raw_stat_name, raw_stat_name.title())
                            ev_lines.append(f"EV Yield - {display_name}: +{effort}")
                            
                    if ev_lines:
                        return "\n".join(ev_lines)
                    return "No EV Yield data available."
    except Exception as e:
        logger.error(f"Failed to fetch EV yields for ID {pokemon_id}: {e}")
    
    return "Error fetching EV data."

async def ev_yield_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the EV Yields button click and displays a popup alert."""
    query = update.callback_query
    # Format: ev_{pokemon_id}_{owner_id}
    parts = query.data.split("_")
    if len(parts) >= 3:
        try:
            owner_id = int(parts[-1])
            if not await validate_owner(query, owner_id):
                return
        except (ValueError, IndexError):
            await query.answer("This menu belongs to another trainer.", show_alert=True)
            return
    else:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return
    pokemon_id = parts[1]
    ev_text = await fetch_ev_yields(pokemon_id)
    await query.answer(text=ev_text, show_alert=True)

async def battle_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles initiating the turn-based battle mechanics."""
    query = update.callback_query
    user = query.from_user

    # Check if this is the most recently spawned Pokemon
    active_msg_id = context.user_data.get('active_hunt_msg_id')
    
    if query.message.message_id != active_msg_id:
        await query.answer("The Pokémon fled!", show_alert=True)
        return
        
    # Consume the spawn so it can't be battled multiple times
    context.user_data['active_hunt_msg_id'] = None

    parts = query.data.split("_")
    pokemon_id = parts[1]
    wild_lvl = int(parts[2])
    wild_rarity = parts[3] if len(parts) > 3 else "common"

    await query.answer("Initiating battle...")

    battle_msg = await context.bot.send_message(
        chat_id=query.message.chat_id, 
        text="Loading battle data... ⚔️"
    )

    # Fetch user's registered active pokemon
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("""
        SELECT u.trainer_name, p.pokemon_id, p.level, p.nature, p.iv_hp, p.iv_atk, p.iv_def, p.iv_spa, p.iv_spd, p.iv_spe,
        p.ev_hp, p.ev_atk, p.ev_def, p.ev_spa, p.ev_spd, p.ev_spe, p.moves, p.exp, p.id
        FROM users u 
        LEFT JOIN user_pokemon p ON u.active_pokemon_id = p.id
        WHERE u.user_id = ?
    """, (user.id,))
    result = cursor.fetchone()
    conn.close()

    if not result or not result[1]:
        await battle_msg.edit_text(text="You haven't set up your Pokémon! Type /start to begin.")
        return

    trainer_name = result[0]
    p_id = result[1]
    p_lvl = result[2] or 5
    p_nature = result[3] or "Hardy"
    p_ivs = {"hp": result[4] or 0, "attack": result[5] or 0, "defense": result[6] or 0, "special-attack": result[7] or 0, "special-defense": result[8] or 0, "speed": result[9] or 0}
    p_evs = {"hp": result[10] or 0, "attack": result[11] or 0, "defense": result[12] or 0, "special-attack": result[13] or 0, "special-defense": result[14] or 0, "speed": result[15] or 0}
    
    stored_moves_json = result[16]
    stored_moves_list = json.loads(stored_moves_json) if stored_moves_json else None
    
    pokemon_db_id = result[18]

    # ── Squad integration: use first pokemon in active squad if available ──
    squad_pokemon_ids = []
    active_squad = get_active_squad(user.id)
    if active_squad:
        all_squad_pids = json.loads(active_squad[2] or "[]")
        if all_squad_pids:
            squad_pokemon_ids = all_squad_pids
            lead_pid = all_squad_pids[0]
            # Load lead pokemon data
            conn2 = sqlite3.connect("trainers.db")
            c2 = conn2.cursor()
            c2.execute("SELECT pokemon_id, level, nature, iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe, ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe, moves, id FROM user_pokemon WHERE id = ? AND user_id = ?", (lead_pid, user.id))
            lead_row = c2.fetchone()
            conn2.close()
            if lead_row:
                p_id = lead_row[0]
                p_lvl = lead_row[1] or 5
                p_nature = lead_row[2] or "Hardy"
                p_ivs = {"hp": lead_row[3] or 0, "attack": lead_row[4] or 0, "defense": lead_row[5] or 0, "special-attack": lead_row[6] or 0, "special-defense": lead_row[7] or 0, "speed": lead_row[8] or 0}
                p_evs = {"hp": lead_row[9] or 0, "attack": lead_row[10] or 0, "defense": lead_row[11] or 0, "special-attack": lead_row[12] or 0, "special-defense": lead_row[13] or 0, "speed": lead_row[14] or 0}
                stored_moves_list = json.loads(lead_row[15]) if lead_row[15] else None
                pokemon_db_id = lead_row[16]

    wild_info = await get_pokemon_battle_info(pokemon_id, wild_lvl)
    user_info = await get_pokemon_battle_info(p_id, p_lvl, ivs=p_ivs, evs=p_evs, nature=p_nature, stored_moves=stored_moves_list)

    if not wild_info or not user_info:
        await battle_msg.edit_text(text="Failed to load battle data. The wild Pokémon fled!")
        _clear_battle_lock(user.id)
        return
        
    user_info["db_id"] = pokemon_db_id

    context.user_data['battle_state'] = {
        "owner_id": user.id,
        "wild_info": wild_info,
        "wild_hp": wild_info['max_hp'],
        "wild_lvl": wild_lvl,
        "wild_rarity": wild_rarity,
        "user_info": user_info,
        "user_hp": user_info['max_hp'],
        "user_lvl": p_lvl,
        "trainer_name": trainer_name,
        "log_text": "",
        "squad_pokemon_ids": squad_pokemon_ids,
        "fainted_ids": []
    }

    # Lock the trainer into this battle — prevents new /hunt until battle ends
    _set_battle_lock(user.id)
    battle_last_activity[user.id] = time.time()

    ui_text = format_battle_ui(wild_info, wild_info['max_hp'], wild_lvl, trainer_name, user_info, user_info['max_hp'], p_lvl)

    keyboard = get_battle_keyboard(user_info)
    await battle_msg.edit_text(text=ui_text, reply_markup=InlineKeyboardMarkup(keyboard))

def get_battle_keyboard(user_info):
    keyboard = []
    row = []
    for i, m in enumerate(user_info["moves"]):
        row.append(InlineKeyboardButton(m['name'].replace('-', ' ').title(), callback_data=f"bmove_{i}"))
        if len(row) == 2:
            keyboard.append(row)
            row = []
    if row: keyboard.append(row)
    keyboard.append([
        InlineKeyboardButton("🔄 Switch", callback_data="bswitch_menu"),
        InlineKeyboardButton("🏃 Run", callback_data="brun"),
        InlineKeyboardButton("🎒 Pokeballs", callback_data="bpokeball"),
    ])
    return keyboard

def calculate_attack(attacker_lvl, attacker_info, defender_info, move):
    """Calculates official formula damage, critical hits, effectiveness, and misses."""
    power = move.get("power", 0)
    if not power:
        return 0, False, 1.0, False 
        
    accuracy = move.get("accuracy")
    if accuracy is not None and random.randint(1, 100) > accuracy:
        return 0, False, 1.0, True # Missed
        
    if move.get("damage_class") == "special":
        A = attacker_info.get("sp_atk", 10)
        D = defender_info.get("sp_def", 10)
    else: 
        A = attacker_info.get("attack", 10)
        D = defender_info.get("defense", 10)
        
    # Official Damage Formula
    base_damage = ((((2 * attacker_lvl / 5) + 2) * power * A / D) / 50) + 2
    
    is_crit = random.random() < 0.0417
    crit_mult = 1.5 if is_crit else 1.0
    
    stab = 1.5 if move["type"] in attacker_info["types"] else 1.0
    
    type_mult = 1.0
    for def_type in defender_info["types"]:
        type_mult *= TYPE_CHART.get(move["type"], {}).get(def_type, 1.0)
        
    rand_mult = random.uniform(0.85, 1.0)
    
    modifier = crit_mult * stab * type_mult * rand_mult
    final_damage = max(1, int(base_damage * modifier))
    
    if type_mult == 0:
        final_damage = 0
        
    return final_damage, is_crit, type_mult, False

async def _check_battle_owner(query, state) -> bool:
    """
    Returns True if the callback sender is the owner of this battle.
    Sends the ownership alert and returns False if they are not.
    Battle states are stored per user_data, so state will be None for non-owners
    (they never had a battle_state in their own user_data). However, the battle
    message is publicly visible, so we still guard explicitly via owner_id.
    """
    if state is None:
        await query.answer("Battle expired or invalid.", show_alert=True)
        return False
    owner_id = state.get("owner_id")
    if owner_id is None:
        # Legacy state without owner_id — allow (shouldn't happen after this patch)
        return True
    if query.from_user.id != owner_id:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return False
    return True


async def battle_move_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Processes each turn inside the battle with official formulas and mechanics."""
    query = update.callback_query
    user = query.from_user
    state = context.user_data.get('battle_state')

    if not await _check_battle_owner(query, state):
        return

    # ── 2-second button cooldown ──────────────────────────────────────────────
    if not _check_battle_cooldown(user.id):
        await query.answer("Please wait 2 seconds.", show_alert=False)
        return
    _refresh_battle_activity(user.id)
    # ─────────────────────────────────────────────────────────────────────────

    move_idx = int(query.data.split("_")[1])
    user_moves = state["user_info"]["moves"]
    if move_idx >= len(user_moves):
        await query.answer("Invalid move.", show_alert=True)
        return

    chosen_move = user_moves[move_idx]
    
    # --- 1. User Attacks ---
    damage, is_crit, type_mult, missed = calculate_attack(state["user_lvl"], state["user_info"], state["wild_info"], chosen_move)
    
    log_text = f"{state['user_info']['name']} used {chosen_move['name'].replace('-', ' ').title()}!\n"
    if missed:
        log_text += "But it missed!\n"
    else:
        if is_crit and damage > 0: log_text += "A critical hit!\n"
        if type_mult > 1.0 and damage > 0: log_text += "It's super effective!\n"
        elif 0 < type_mult < 1.0 and damage > 0: log_text += "It's not very effective...\n"
        elif type_mult == 0: log_text += "It had no effect!\n"
            
        display_damage = calculate_display_damage(damage, state["wild_hp"])
        log_text += f"It deals {display_damage} Damage!\n"
        
        state["wild_hp"] -= damage

    if state["wild_hp"] <= 0:
        state["wild_hp"] = 0
        reward_rupee = random.randint(15, 20)
        
        # Win EXP logic integrated
        reward_exp = await handle_exp_gain(
            user.id, 
            state["user_info"]["db_id"], 
            state["wild_lvl"], 
            state["wild_rarity"], 
            context, 
            query.message.chat_id, 
            is_win=True
        )
        
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute("UPDATE users SET nova_rupee = nova_rupee + ? WHERE user_id = ?", (reward_rupee, user.id))
        conn.commit()
        conn.close()
        
        log_text += f"\n🌟 {state['wild_info']['name']} fainted!\n\n"
        log_text += f"You earned + {reward_rupee} 💵 NovaRupee!\n"
        log_text += f"{state['user_info']['name']} gained {reward_exp} Exp."
        
        await query.edit_message_text(text=log_text)
        context.user_data['battle_state'] = None
        _clear_battle_lock(user.id)
        return

    # --- 2. Wild Pokémon Attacks ---
    wild_moves = state["wild_info"]["moves"]
    if wild_moves:
        wild_move = random.choice(wild_moves)
        w_damage, w_is_crit, w_type_mult, w_missed = calculate_attack(state["wild_lvl"], state["wild_info"], state["user_info"], wild_move)
        
        log_text += f"\nWild {state['wild_info']['name']} used {wild_move['name'].replace('-', ' ').title()}!\n"
        if w_missed:
            log_text += "But it missed!\n"
        else:
            if w_is_crit and w_damage > 0: log_text += "A critical hit!\n"
            if w_type_mult > 1.0 and w_damage > 0: log_text += "It's super effective!\n"
            elif 0 < w_type_mult < 1.0 and w_damage > 0: log_text += "It's not very effective...\n"
            elif w_type_mult == 0: log_text += "It had no effect!\n"
                
            w_display_damage = calculate_display_damage(w_damage, state["user_hp"])
            log_text += f"It Deals {w_display_damage} Damage!\n"
                
            state["user_hp"] -= w_damage
    else:
        w_damage = 5 
        state["user_hp"] -= w_damage
        log_text += f"\nWild {state['wild_info']['name']} used Struggle!\n"
        log_text += f"It Deals {w_damage} Damage!\n"

    if state["user_hp"] <= 0:
        state["user_hp"] = 0
        
        # Loss EXP logic integrated
        reward_exp = await handle_exp_gain(
            user.id, 
            state["user_info"]["db_id"], 
            state["wild_lvl"], 
            state["wild_rarity"], 
            context, 
            query.message.chat_id, 
            is_win=False
        )

        # Track fainted pokemon
        fainted_ids = state.get("fainted_ids", [])
        if state["user_info"]["db_id"] not in fainted_ids:
            fainted_ids.append(state["user_info"]["db_id"])
        state["fainted_ids"] = fainted_ids

        log_text += f"\n❌ {state['user_info']['name']} fainted!"
        log_text += f"\n(Gained {reward_exp} Exp for the effort.)"

        # Check for usable squad pokemon
        squad_pids = state.get("squad_pokemon_ids", [])
        usable = [pid for pid in squad_pids if pid not in fainted_ids and pid != state["user_info"]["db_id"]]

        if usable:
            # Use new helper to build proper switch UI
            squad_members = get_available_squad(user.id, squad_pids, fainted_ids, state["user_info"]["db_id"])
            header = f"{log_text}\n\nChoose your next Pokémon:"
            text, keyboard = open_switch_menu(squad_members, fainted_ids, state["user_info"]["db_id"], header_text=header, forced=True)
            state["pending_forced_switch"] = True
            state["log_text"] = log_text
            context.user_data['battle_state'] = state
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
            return
        
        log_text += f"\nThe wild {state['wild_info']['name']} fought back! You whited out..."
        
        await query.edit_message_text(text=log_text)
        context.user_data['battle_state'] = None
        _clear_battle_lock(user.id)
        return

    state["log_text"] = log_text

    ui_text = format_battle_ui(
        state['wild_info'], state['wild_hp'], state['wild_lvl'], 
        state['trainer_name'], state['user_info'], state['user_hp'], state['user_lvl']
    )
    final_ui_text = f"{log_text}\n{ui_text}"

    keyboard = get_battle_keyboard(state["user_info"])
    await query.edit_message_text(text=final_ui_text, reply_markup=InlineKeyboardMarkup(keyboard))

async def pokeball_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows the Pokeball inventory during battle."""
    query = update.callback_query
    user = query.from_user
    state = context.user_data.get('battle_state')

    if not await _check_battle_owner(query, state):
        return

    if not _check_battle_cooldown(user.id):
        await query.answer("Please wait 2 seconds.", show_alert=False)
        return
    _refresh_battle_activity(user.id)

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT pokeballs, greatballs, ultraballs, repeatballs, nestballs, duskballs, master_ball FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    conn.close()

    if not res:
        await query.answer("Trainer not found.", show_alert=True)
        return

    pb, gb, ub, rb, nb, db, mb = res
    pb, gb, ub, rb, nb, db, mb = pb or 0, gb or 0, ub or 0, rb or 0, nb or 0, db or 0, mb or 0

    text = f"Choose a Pokeball:\n\nRegular Ball x{pb}\nGreat Ball x{gb}\nUltra Ball x{ub}\nRepeat Ball x{rb}\nNest Ball x{nb}\nDusk Ball x{db}"
    if mb > 0:
        text += f"\nMaster Ball x{mb}"

    keyboard = [
        [
            InlineKeyboardButton("Regular", callback_data="throw_regular"),
            InlineKeyboardButton("Great", callback_data="throw_great"),
            InlineKeyboardButton("Ultra", callback_data="throw_ultra")
        ],
        [
            InlineKeyboardButton("Repeat", callback_data="throw_repeat"),
            InlineKeyboardButton("Nest", callback_data="throw_nest"),
            InlineKeyboardButton("Dusk", callback_data="throw_dusk")
        ],
    ]
    if mb > 0:
        keyboard.append([InlineKeyboardButton("Master Ball", callback_data="throw_master")])
    keyboard.append([InlineKeyboardButton("Back", callback_data="bback")])
    await query.edit_message_text(text=text, reply_markup=InlineKeyboardMarkup(keyboard))

async def bback_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Returns back to the main battle UI from Pokeball menu."""
    query = update.callback_query
    state = context.user_data.get('battle_state')
    if not await _check_battle_owner(query, state):
        return

    user = query.from_user
    if not _check_battle_cooldown(user.id):
        await query.answer("Please wait 2 seconds.", show_alert=False)
        return
    _refresh_battle_activity(user.id)

    ui_text = format_battle_ui(
        state['wild_info'], state['wild_hp'], state['wild_lvl'], 
        state['trainer_name'], state['user_info'], state['user_hp'], state['user_lvl']
    )
    final_ui_text = f"{state.get('log_text', '')}\n{ui_text}"

    keyboard = get_battle_keyboard(state["user_info"])
    await query.edit_message_text(text=final_ui_text, reply_markup=InlineKeyboardMarkup(keyboard))

async def _do_battle_switch(query, context: ContextTypes.DEFAULT_TYPE, pkmn_db_id: int, wild_attacks: bool = False):
    """Internal helper: switches the active battle pokemon to pkmn_db_id.
    If wild_attacks=True, the wild Pokémon attacks after the switch (voluntary switch consumes turn)."""
    user = query.from_user
    state = context.user_data.get('battle_state')
    if not state:
        return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT pokemon_id, level, nature, iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe, ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe, moves FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_db_id, user.id))
    row = cursor.fetchone()
    conn.close()

    if not row:
        try:
            await query.edit_message_text("Couldn't load that Pokémon.")
        except Exception:
            pass
        return

    p_id, p_lvl, p_nature = row[0], row[1], row[2]
    p_ivs = {"hp": row[3] or 0, "attack": row[4] or 0, "defense": row[5] or 0, "special-attack": row[6] or 0, "special-defense": row[7] or 0, "speed": row[8] or 0}
    p_evs = {"hp": row[9] or 0, "attack": row[10] or 0, "defense": row[11] or 0, "special-attack": row[12] or 0, "special-defense": row[13] or 0, "speed": row[14] or 0}
    stored_moves_list = json.loads(row[15]) if row[15] else None

    new_user_info = await get_pokemon_battle_info(p_id, p_lvl, ivs=p_ivs, evs=p_evs, nature=p_nature, stored_moves=stored_moves_list)
    if not new_user_info:
        try:
            await query.edit_message_text("Failed to load Pokémon battle data.")
        except Exception:
            pass
        return

    new_user_info["db_id"] = pkmn_db_id
    state["user_info"] = new_user_info
    state["user_hp"] = new_user_info["max_hp"]
    state["user_lvl"] = p_lvl
    state["log_text"] = ""
    context.user_data['battle_state'] = state

    switch_text = f"✨ Go! {new_user_info['name']}!\n\n"

    # Voluntary switch: wild Pokémon attacks
    if wild_attacks:
        wild_moves = state["wild_info"]["moves"]
        if wild_moves:
            wild_move = random.choice(wild_moves)
            w_damage, w_is_crit, w_type_mult, w_missed = calculate_attack(
                state["wild_lvl"], state["wild_info"], new_user_info, wild_move
            )
            switch_text += f"Wild {state['wild_info']['name']} used {wild_move['name'].replace('-', ' ').title()}!\n"
            if w_missed:
                switch_text += "But it missed!\n"
            else:
                if w_is_crit and w_damage > 0: switch_text += "A critical hit!\n"
                if w_type_mult > 1.0 and w_damage > 0: switch_text += "It's super effective!\n"
                elif 0 < w_type_mult < 1.0 and w_damage > 0: switch_text += "It's not very effective...\n"
                elif w_type_mult == 0: switch_text += "It had no effect!\n"
                w_display = calculate_display_damage(w_damage, state["user_hp"])
                switch_text += f"It Deals {w_display} Damage!\n"
                state["user_hp"] -= w_damage
        else:
            w_damage = 5
            state["user_hp"] -= w_damage
            switch_text += f"Wild {state['wild_info']['name']} used Struggle!\nIt Deals {w_damage} Damage!\n"

        if state["user_hp"] <= 0:
            state["user_hp"] = 0
            fainted_ids = state.get("fainted_ids", [])
            if new_user_info["db_id"] not in fainted_ids:
                fainted_ids.append(new_user_info["db_id"])
            state["fainted_ids"] = fainted_ids
            switch_text += f"\n❌ {new_user_info['name']} fainted!"
            squad_pids = state.get("squad_pokemon_ids", [])
            usable = [pid for pid in squad_pids if pid not in fainted_ids and pid != new_user_info["db_id"]]
            if usable:
                squad_members = get_available_squad(user.id, squad_pids, fainted_ids, new_user_info["db_id"])
                header = f"{switch_text}\n\nChoose your next Pokémon:"
                text, keyboard = open_switch_menu(squad_members, fainted_ids, new_user_info["db_id"], header_text=header, forced=True)
                context.user_data['battle_state'] = state
                try:
                    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
                except Exception:
                    pass
            else:
                switch_text += f"\nThe wild {state['wild_info']['name']} fought back! You whited out..."
                await query.edit_message_text(switch_text)
                context.user_data['battle_state'] = None
                _clear_battle_lock(user.id)
            return

        state["log_text"] = switch_text
        context.user_data['battle_state'] = state

    ui_text = format_battle_ui(
        state['wild_info'], state['wild_hp'], state['wild_lvl'],
        state['trainer_name'], new_user_info, state['user_hp'], p_lvl
    )
    keyboard = get_battle_keyboard(new_user_info)
    try:
        await query.edit_message_text(switch_text + ui_text, reply_markup=InlineKeyboardMarkup(keyboard))
    except Exception:
        pass

def get_available_squad(user_id, squad_pokemon_ids, fainted_ids, current_db_id):
    """Returns list of (db_id, name, level, is_fainted) for all squad pokemon."""
    result = []
    if not squad_pokemon_ids:
        return result
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    for pid in squad_pokemon_ids:
        cursor.execute("SELECT pokemon_name, level FROM user_pokemon WHERE id = ? AND user_id = ?", (pid, user_id))
        row = cursor.fetchone()
        if row and not is_pokemon_in_camp(pid):
            is_fainted = pid in fainted_ids
            result.append({"db_id": pid, "name": row[0], "level": row[1], "fainted": is_fainted})
    conn.close()
    return result


def build_team_popup(squad_members, fainted_ids, current_db_id):
    """Returns a string suitable for show_alert popup listing the team."""
    lines = []
    for i, m in enumerate(squad_members, 1):
        status = " [Fainted]" if m["fainted"] else (" (Active)" if m["db_id"] == current_db_id else "")
        lines.append(f"{i}. {_camp_name(m['db_id'], m['name'])}{status}")
    return "\n".join(lines) if lines else "No squad members found."


def build_switch_keyboard(squad_members, fainted_ids, current_db_id, forced=False):
    """Builds inline keyboard for switch menu. forced=True removes Back button."""
    kbd = []
    row = []
    for i, m in enumerate(squad_members, 1):
        is_fainted = m["fainted"]
        is_current = m["db_id"] == current_db_id
        if is_fainted or is_current:
            btn = InlineKeyboardButton(" ", callback_data="bswitch_noop")
        else:
            btn = InlineKeyboardButton(str(i), callback_data=f"bswitch_{m['db_id']}")
        row.append(btn)
        if len(row) == 2:
            kbd.append(row)
            row = []
    if row:
        kbd.append(row)
    bottom = [InlineKeyboardButton("👥 View Team", callback_data="bswitch_viewteam")]
    if not forced:
        bottom.append(InlineKeyboardButton("◀️ Back", callback_data="bback"))
    kbd.append(bottom)
    return kbd


def open_switch_menu(squad_members, fainted_ids, current_db_id, header_text="Choose a Pokémon to switch to:", forced=False):
    """Builds the switch menu text and keyboard."""
    lines = [header_text + "\n"]
    for i, m in enumerate(squad_members, 1):
        if m["fainted"]:
            status = " [Fainted]"
        elif m["db_id"] == current_db_id:
            status = " (Active)"
        else:
            status = ""
        lines.append(f"{i}. {m['name']}{status}")
    text = "\n".join(lines)
    keyboard = build_switch_keyboard(squad_members, fainted_ids, current_db_id, forced=forced)
    return text, keyboard


def attempt_escape(user_speed, wild_speed):
    """Calculates escape attempt success. Returns True if successful."""
    # Standard escape formula: escape_odds = (user_speed * 128 / max(wild_speed, 1) + 30) / 256
    # Clamp between ~40% and ~95%
    odds = min(0.95, max(0.40, (user_speed * 128 / max(wild_speed, 1) + 30) / 256.0))
    return random.random() < odds


async def bswitch_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows voluntary switch menu from the [Switch] battle button."""
    query = update.callback_query
    user = query.from_user

    state = context.user_data.get('battle_state')
    if not await _check_battle_owner(query, state):
        return

    await query.answer()

    if not _check_battle_cooldown(user.id):
        await query.answer("Please wait 2 seconds.", show_alert=False)
        return
    _refresh_battle_activity(user.id)

    squad_pids = state.get("squad_pokemon_ids", [])
    fainted_ids = state.get("fainted_ids", [])
    current_db_id = state["user_info"].get("db_id")

    squad_members = get_available_squad(user.id, squad_pids, fainted_ids, current_db_id)
    if not squad_members:
        await query.answer("No squad members available.", show_alert=True)
        return

    text, keyboard = open_switch_menu(squad_members, fainted_ids, current_db_id, forced=False)
    try:
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
    except Exception:
        pass


async def brun_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the Run button in wild battles."""
    query = update.callback_query
    user = query.from_user

    state = context.user_data.get('battle_state')
    if not await _check_battle_owner(query, state):
        return

    await query.answer()

    if not _check_battle_cooldown(user.id):
        await query.answer("Please wait 2 seconds.", show_alert=False)
        return
    _refresh_battle_activity(user.id)

    user_speed = state["user_info"].get("speed", 50)
    wild_speed = state["wild_info"].get("speed", 50)

    if attempt_escape(user_speed, wild_speed):
        # Successful escape
        context.user_data['battle_state'] = None
        _clear_battle_lock(user.id)
        await query.edit_message_text(
            f"🏃 You safely ran away from the wild {state['wild_info']['name']}!"
        )
    else:
        # Failed escape — wild Pokémon attacks
        wild_moves = state["wild_info"]["moves"]
        log_text = "Couldn't escape!\n"
        if wild_moves:
            wild_move = random.choice(wild_moves)
            w_damage, w_is_crit, w_type_mult, w_missed = calculate_attack(
                state["wild_lvl"], state["wild_info"], state["user_info"], wild_move
            )
            log_text += f"\nWild {state['wild_info']['name']} used {wild_move['name'].replace('-', ' ').title()}!\n"
            if w_missed:
                log_text += "But it missed!\n"
            else:
                if w_is_crit and w_damage > 0: log_text += "A critical hit!\n"
                if w_type_mult > 1.0 and w_damage > 0: log_text += "It's super effective!\n"
                elif 0 < w_type_mult < 1.0 and w_damage > 0: log_text += "It's not very effective...\n"
                elif w_type_mult == 0: log_text += "It had no effect!\n"
                w_display_damage = calculate_display_damage(w_damage, state["user_hp"])
                log_text += f"It Deals {w_display_damage} Damage!\n"
                state["user_hp"] -= w_damage
        else:
            w_damage = 5
            state["user_hp"] -= w_damage
            log_text += f"\nWild {state['wild_info']['name']} used Struggle!\nIt Deals {w_damage} Damage!\n"

        if state["user_hp"] <= 0:
            state["user_hp"] = 0
            fainted_ids = state.get("fainted_ids", [])
            if state["user_info"]["db_id"] not in fainted_ids:
                fainted_ids.append(state["user_info"]["db_id"])
            state["fainted_ids"] = fainted_ids

            log_text += f"\n❌ {state['user_info']['name']} fainted!"
            squad_pids = state.get("squad_pokemon_ids", [])
            usable = [pid for pid in squad_pids if pid not in fainted_ids and pid != state["user_info"]["db_id"]]
            if usable:
                squad_members = get_available_squad(user.id, squad_pids, fainted_ids, state["user_info"]["db_id"])
                header = f"{log_text}\n\nChoose your next Pokémon:"
                text, keyboard = open_switch_menu(squad_members, fainted_ids, state["user_info"]["db_id"], header_text=header, forced=True)
                context.user_data['battle_state'] = state
                await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard))
            else:
                log_text += f"\nThe wild {state['wild_info']['name']} fought back! You whited out..."
                await query.edit_message_text(log_text)
                context.user_data['battle_state'] = None
                _clear_battle_lock(user.id)
            return

        state["log_text"] = log_text
        context.user_data['battle_state'] = state
        ui_text = format_battle_ui(
            state['wild_info'], state['wild_hp'], state['wild_lvl'],
            state['trainer_name'], state['user_info'], state['user_hp'], state['user_lvl']
        )
        keyboard = get_battle_keyboard(state["user_info"])
        try:
            await query.edit_message_text(f"{log_text}\n{ui_text}", reply_markup=InlineKeyboardMarkup(keyboard))
        except Exception:
            pass


async def bswitch_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles in-battle Pokémon switch selection (forced faint or voluntary)."""
    query = update.callback_query
    user = query.from_user

    state = context.user_data.get('battle_state')
    if not await _check_battle_owner(query, state):
        return

    parts = query.data.split("_")
    # bswitch_noop: disabled slot button
    if len(parts) < 2 or parts[1] == "noop":
        await query.answer()
        return
    # bswitch_menu: show voluntary switch menu (handled by bswitch_menu_callback)
    if parts[1] == "menu":
        await bswitch_menu_callback(update, context)
        return
    # bswitch_viewteam: show team popup alert (must answer ONLY once, with show_alert=True)
    if parts[1] == "viewteam":
        squad_pids = state.get("squad_pokemon_ids", [])
        fainted_ids = state.get("fainted_ids", [])
        current_db_id = state["user_info"].get("db_id")
        squad_members = get_available_squad(user.id, squad_pids, fainted_ids, current_db_id)
        popup_text = build_team_popup(squad_members, fainted_ids, current_db_id)
        await query.answer(popup_text, show_alert=True)
        return

    # Actual switch — apply cooldown
    if not _check_battle_cooldown(user.id):
        await query.answer("Please wait 2 seconds.", show_alert=False)
        return
    _refresh_battle_activity(user.id)

    await query.answer()

    try:
        pkmn_db_id = int(parts[1])
    except (ValueError, IndexError):
        await query.answer("Invalid selection.", show_alert=True)
        return

    # Validate: not fainted, not current
    fainted_ids = state.get("fainted_ids", [])
    current_id = state["user_info"].get("db_id")
    if pkmn_db_id in fainted_ids:
        await query.answer("That Pokémon has fainted!", show_alert=True)
        return
    if pkmn_db_id == current_id:
        await query.answer("That Pokémon is already in battle!", show_alert=True)
        return

    # Check if this is a voluntary switch (battle still active) — wild attacks after switch
    is_forced_faint = state.get("pending_forced_switch", False)
    state["pending_forced_switch"] = False
    context.user_data['battle_state'] = state

    await _do_battle_switch(query, context, pkmn_db_id, wild_attacks=not is_forced_faint)

async def throw_ball_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles throwing a pokeball with real catch mechanics and animations."""
    query = update.callback_query
    user = query.from_user
    state = context.user_data.get('battle_state')

    if not await _check_battle_owner(query, state):
        return

    if not _check_battle_cooldown(user.id):
        await query.answer("Please wait 2 seconds.", show_alert=False)
        return
    _refresh_battle_activity(user.id)

    ball_type = query.data.split("_")[1]
    
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT pokeballs, greatballs, ultraballs, repeatballs, nestballs, duskballs, master_ball FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()

    pb, gb, ub, rb, nb, db, mb = res if res else (0,0,0,0,0,0,0)
    pb, gb, ub, rb, nb, db, mb = pb or 0, gb or 0, ub or 0, rb or 0, nb or 0, db or 0, mb or 0

    # Master Ball — show confirmation before catching; do NOT deduct yet
    if ball_type == "master":
        conn.close()
        if mb <= 0:
            return await query.answer("No Master Balls left!", show_alert=True)
        confirm_text = "Are you sure want to use Master Ball ?"
        keyboard = [
            [InlineKeyboardButton("Yes", callback_data="master_ball_yes"),
             InlineKeyboardButton("Back", callback_data="master_ball_back")]
        ]
        await query.edit_message_text(confirm_text, reply_markup=InlineKeyboardMarkup(keyboard))
        return

    if ball_type == "regular":
        if pb <= 0: return await query.answer("No Regular Balls left!", show_alert=True)
        cursor.execute("UPDATE users SET pokeballs = pokeballs - 1 WHERE user_id = ?", (user.id,))
        bonus = 1.0
        ball_name = "Pokéball"
    elif ball_type == "great":
        if gb <= 0: return await query.answer("No Great Balls left!", show_alert=True)
        cursor.execute("UPDATE users SET greatballs = greatballs - 1 WHERE user_id = ?", (user.id,))
        bonus = 1.5
        ball_name = "Great Ball"
    elif ball_type == "ultra":
        if ub <= 0: return await query.answer("No Ultra Balls left!", show_alert=True)
        cursor.execute("UPDATE users SET ultraballs = ultraballs - 1 WHERE user_id = ?", (user.id,))
        bonus = 2.0
        ball_name = "Ultra Ball"
    elif ball_type == "repeat":
        if rb <= 0: return await query.answer("No Repeat Balls left!", show_alert=True)
        cursor.execute("UPDATE users SET repeatballs = repeatballs - 1 WHERE user_id = ?", (user.id,))
        cursor.execute("SELECT 1 FROM user_pokemon WHERE user_id = ? AND pokemon_id = ? LIMIT 1", (user.id, str(state["wild_info"]["id"])))
        caught_before = cursor.fetchone() is not None
        bonus = 3.0 if caught_before else 1.0
        ball_name = "Repeat Ball"
    elif ball_type == "nest":
        if nb <= 0: return await query.answer("No Nest Balls left!", show_alert=True)
        cursor.execute("UPDATE users SET nestballs = nestballs - 1 WHERE user_id = ?", (user.id,))
        bonus = max(1.0, (41 - state["wild_lvl"]) / 10.0)
        ball_name = "Nest Ball"
    elif ball_type == "dusk":
        if db <= 0: return await query.answer("No Dusk Balls left!", show_alert=True)
        cursor.execute("UPDATE users SET duskballs = duskballs - 1 WHERE user_id = ?", (user.id,))
        ist = timezone(timedelta(hours=5, minutes=30))
        now_ist = datetime.now(ist)
        if now_ist.hour >= 18 or now_ist.hour < 6:
            bonus = 3.5
        else:
            bonus = 1.0
        ball_name = "Dusk Ball"
        
    conn.commit()
    conn.close()

    await query.edit_message_text(f"You threw a {ball_name}!")
    
    max_hp = state["wild_info"]["max_hp"]
    cur_hp = state["wild_hp"]
    catch_rate = state["wild_info"].get("catch_rate", 45)
    
    a = math.floor(((3 * max_hp - 2 * cur_hp) / (3 * max_hp)) * catch_rate * bonus)
    
    caught = False
    shakes = 0
    if a >= 255:
        caught = True
        shakes = 3
    else:
        b = 65536 / (max(255 / max(a, 1), 1) ** 0.1875)
        for _ in range(4):
            if random.randint(0, 65535) < b:
                shakes += 1
            else:
                break
        caught = (shakes == 4)

    # Animation
    anim_text = f"You threw a {ball_name}!\n"
    for i in range(min(shakes, 3)):
        await asyncio.sleep(1.2)
        anim_text += "★ "
        await query.edit_message_text(anim_text)

    await asyncio.sleep(1.2)

    if caught:
        w = state["wild_info"]
        moves_json = json.dumps([m["name"] for m in w["moves"]])
        
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO user_pokemon 
            (user_id, pokemon_id, pokemon_name, level, nature, iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe, moves)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (user.id, w["id"], w["name"], state["wild_lvl"], w["nature"], w["ivs"]["hp"], w["ivs"]["attack"], w["ivs"]["defense"], w["ivs"]["special-attack"], w["ivs"]["special-defense"], w["ivs"]["speed"], moves_json))
        new_pkmn_id = cursor.lastrowid
        conn.commit()
        conn.close()

        success_text = f"{anim_text}\nGotcha! {w['name']} was caught!"
        kbd = [
            [InlineKeyboardButton("View Stats", callback_data=f"stats_view_{new_pkmn_id}"),
             InlineKeyboardButton("Release", callback_data=f"release_ask_{new_pkmn_id}")]
        ]
        await query.edit_message_text(success_text, reply_markup=InlineKeyboardMarkup(kbd))
        context.user_data['battle_state'] = None
        _clear_battle_lock(user.id)
    else:
        fail_text = f"{anim_text}\nOh no! The Pokémon broke free!"
        
        # Wild pokemon attacks back
        wild_moves = state["wild_info"]["moves"]
        if wild_moves:
            wild_move = random.choice(wild_moves)
            w_damage, w_is_crit, w_type_mult, w_missed = calculate_attack(state["wild_lvl"], state["wild_info"], state["user_info"], wild_move)
            fail_text += f"\n\nWild {state['wild_info']['name']} used {wild_move['name'].replace('-', ' ').title()}!\n"
            if not w_missed:
                state["user_hp"] -= w_damage
                if w_is_crit and w_damage > 0: fail_text += "A critical hit!\n"
                if w_type_mult > 1.0 and w_damage > 0: fail_text += "It's super effective!\n"
                w_display_damage = calculate_display_damage(w_damage, max(0, state["user_hp"] + w_damage))
                fail_text += f"It Deals {w_display_damage} Damage!\n"
            else:
                fail_text += "But it missed!\n"

        if state["user_hp"] <= 0:
            state["user_hp"] = 0
            
            # Integrated Loss EXP logically
            reward_exp = await handle_exp_gain(
                user.id, 
                state["user_info"]["db_id"], 
                state["wild_lvl"], 
                state["wild_rarity"], 
                context, 
                query.message.chat_id, 
                is_win=False
            )

            fainted_ids = state.get("fainted_ids", [])
            if state["user_info"]["db_id"] not in fainted_ids:
                fainted_ids.append(state["user_info"]["db_id"])
            state["fainted_ids"] = fainted_ids

            fail_text += f"\n❌ {state['user_info']['name']} fainted!"
            fail_text += f"\n(Gained {reward_exp} Exp for the effort.)"

            squad_pids = state.get("squad_pokemon_ids", [])
            usable = [pid for pid in squad_pids if pid not in fainted_ids and pid != state["user_info"]["db_id"]]

            if usable:
                conn_sw = sqlite3.connect("trainers.db")
                cur_sw = conn_sw.cursor()
                switch_lines = [f"{fail_text}\n\nChoose another Pokémon:\n"]
                switch_kbd = []
                row_btns = []
                slot_num = 1
                valid_slots = []
                for pid in usable:
                    cur_sw.execute("SELECT pokemon_name, level FROM user_pokemon WHERE id = ? AND user_id = ?", (pid, user.id))
                    pr = cur_sw.fetchone()
                    if pr:
                        switch_lines.append(f"{slot_num}️⃣ {pr[0]} Lv. {pr[1]}\n")
                        row_btns.append(InlineKeyboardButton(str(slot_num), callback_data=f"bswitch_{pid}"))
                        valid_slots.append(pid)
                        slot_num += 1
                        if len(row_btns) == 3:
                            switch_kbd.append(row_btns)
                            row_btns = []
                conn_sw.close()
                if row_btns:
                    switch_kbd.append(row_btns)
                state["log_text"] = fail_text

                if len(valid_slots) == 1:
                    await query.edit_message_text(text=fail_text)
                    context.user_data['battle_state'] = state
                    await _do_battle_switch(query, context, valid_slots[0])
                    return

                await query.edit_message_text("".join(switch_lines), reply_markup=InlineKeyboardMarkup(switch_kbd))
                context.user_data['battle_state'] = state
                return

            fail_text += f"\nYour {state['user_info']['name']} fainted! You whited out..."
            
            await query.edit_message_text(text=fail_text)
            context.user_data['battle_state'] = None
            _clear_battle_lock(user.id)
            return

        state["log_text"] = fail_text

        # DEBUG: verify level vs HP values before rebuilding UI after failed catch
        logger.info(
            "[throw_ball] state['user_lvl']=%s | state['user_hp']=%s | "
            "state['user_info']['max_hp']=%s | state['user_info'].get('level')=%s",
            state.get("user_lvl"),
            state.get("user_hp"),
            state["user_info"].get("max_hp"),
            state["user_info"].get("level"),
        )

        ui_text = format_battle_ui(
            state['wild_info'], state['wild_hp'], state['wild_lvl'],
            state['trainer_name'], state['user_info'], state['user_hp'], state['user_lvl']
        )
        final_ui_text = f"{fail_text}\n{ui_text}"

        keyboard = get_battle_keyboard(state["user_info"])
        await query.edit_message_text(text=final_ui_text, reply_markup=InlineKeyboardMarkup(keyboard))

# ═══════════════════════════ MASTER BALL CALLBACKS ════════════════════════════

async def master_ball_yes_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the [Yes] confirmation for using a Master Ball — guaranteed catch."""
    query = update.callback_query
    user = query.from_user
    state = context.user_data.get('battle_state')

    if not await _check_battle_owner(query, state):
        return

    if not _check_battle_cooldown(user.id):
        await query.answer("Please wait 2 seconds.", show_alert=False)
        return
    _refresh_battle_activity(user.id)

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT master_ball FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    mb = (res[0] or 0) if res else 0

    if mb <= 0:
        conn.close()
        await query.answer("No Master Balls left!", show_alert=True)
        return

    # Deduct one Master Ball
    cursor.execute("UPDATE users SET master_ball = master_ball - 1 WHERE user_id = ?", (user.id,))
    w = state["wild_info"]
    moves_json = json.dumps([m["name"] for m in w["moves"]])
    cursor.execute("""
        INSERT INTO user_pokemon
        (user_id, pokemon_id, pokemon_name, level, nature, iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe, moves)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (user.id, w["id"], w["name"], state["wild_lvl"], w["nature"],
          w["ivs"]["hp"], w["ivs"]["attack"], w["ivs"]["defense"],
          w["ivs"]["special-attack"], w["ivs"]["special-defense"], w["ivs"]["speed"],
          moves_json))
    new_pkmn_id = cursor.lastrowid
    conn.commit()
    conn.close()

    # Animated star sequence — Master Ball always scores 3 shakes
    anim_text = "You threw a Master Ball!\n"
    await query.edit_message_text(anim_text)
    for star_line in ["★", "★★", "★★★"]:
        await asyncio.sleep(1.2)
        await query.edit_message_text(f"You threw a Master Ball!\n{star_line}")

    await asyncio.sleep(1.2)

    success_text = f"You threw a Master Ball!\n★★★\n\nGotcha!\n\n{w['name']} was caught!"
    kbd = [
        [InlineKeyboardButton("View Stats", callback_data=f"stats_view_{new_pkmn_id}"),
         InlineKeyboardButton("Release", callback_data=f"release_ask_{new_pkmn_id}")]
    ]
    await query.edit_message_text(success_text, reply_markup=InlineKeyboardMarkup(kbd))
    context.user_data['battle_state'] = None
    _clear_battle_lock(user.id)


async def master_ball_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the [Back] button on the Master Ball confirmation — returns to the Pokeball menu."""
    query = update.callback_query
    user = query.from_user
    state = context.user_data.get('battle_state')

    if not await _check_battle_owner(query, state):
        return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT pokeballs, greatballs, ultraballs, repeatballs, nestballs, duskballs, master_ball FROM users WHERE user_id = ?", (user.id,))
    res = cursor.fetchone()
    conn.close()

    if not res:
        await query.answer("Trainer not found.", show_alert=True)
        return

    pb, gb, ub, rb, nb, db, mb = res
    pb, gb, ub, rb, nb, db, mb = pb or 0, gb or 0, ub or 0, rb or 0, nb or 0, db or 0, mb or 0

    text = f"Choose a Pokeball:\n\nRegular Ball x{pb}\nGreat Ball x{gb}\nUltra Ball x{ub}\nRepeat Ball x{rb}\nNest Ball x{nb}\nDusk Ball x{db}"
    if mb > 0:
        text += f"\nMaster Ball x{mb}"

    keyboard = [
        [
            InlineKeyboardButton("Regular", callback_data="throw_regular"),
            InlineKeyboardButton("Great", callback_data="throw_great"),
            InlineKeyboardButton("Ultra", callback_data="throw_ultra")
        ],
        [
            InlineKeyboardButton("Repeat", callback_data="throw_repeat"),
            InlineKeyboardButton("Nest", callback_data="throw_nest"),
            InlineKeyboardButton("Dusk", callback_data="throw_dusk")
        ],
    ]
    if mb > 0:
        keyboard.append([InlineKeyboardButton("Master Ball", callback_data="throw_master")])
    keyboard.append([InlineKeyboardButton("Back", callback_data="bback")])
    await query.edit_message_text(text=text, reply_markup=InlineKeyboardMarkup(keyboard))

# ══════════════════════════════════════════════════════════════════════════════

def remove_pokemon_from_system(user_id, pkmn_id):
    """Helper to cleanly delete a pokemon and remove it from squads and active status."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    
    # 1. Remove from squads
    cursor.execute("SELECT id, pokemon_ids FROM user_squads WHERE user_id = ?", (user_id,))
    squads = cursor.fetchall()
    for sq_id, pids_json in squads:
        pids = json.loads(pids_json or "[]")
        if pkmn_id in pids:
            pids.remove(pkmn_id)
            cursor.execute("UPDATE user_squads SET pokemon_ids = ? WHERE id = ?", (json.dumps(pids), sq_id))
    
    # 2. Check if active pokemon
    cursor.execute("SELECT active_pokemon_id FROM users WHERE user_id = ?", (user_id,))
    row = cursor.fetchone()
    if row and row[0] == pkmn_id:
        # Reassign active to the first available pokemon
        cursor.execute("SELECT id FROM user_pokemon WHERE user_id = ? AND id != ? LIMIT 1", (user_id, pkmn_id))
        fallback = cursor.fetchone()
        new_active = fallback[0] if fallback else 0
        cursor.execute("UPDATE users SET active_pokemon_id = ? WHERE user_id = ?", (new_active, user_id))
    
    # 3. Delete from DB
    cursor.execute("DELETE FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_id, user_id))
    
    conn.commit()
    conn.close()

async def release_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the interactive release confirmation system."""
    query = update.callback_query
    user = query.from_user
    parts = query.data.split("_")
    action = parts[1] # ask, confirm, cancel
    pkmn_id = int(parts[2])

    if action == "cancel":
        if pkmn_id == 0:
            await query.edit_message_text("You chose to keep your Pokémon.")
            return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT pokemon_name FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_id, user.id))
    row = cursor.fetchone()
    conn.close()
    
    if not row:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return
        
    pkmn_name = row[0]
    
    if action == "ask":
        text = f"⚠️ Are you sure you want to release {pkmn_name}?\nThis action cannot be undone."
        kbd = [
    [
        InlineKeyboardButton("Yes", callback_data=f"release_confirm_{pkmn_id}"),
        InlineKeyboardButton("No", callback_data=f"release_cancel_{pkmn_id}")
    ]
]

        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kbd))
        
    elif action == "confirm":
        remove_pokemon_from_system(user.id, pkmn_id)
        await query.edit_message_text(f"🐾 {pkmn_name} has been released into the wild.")
        
    elif action == "cancel":
        await query.edit_message_text("You chose to keep your Pokémon.")

async def release_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Trainer command to release a Pokémon from inventory."""
    user = update.effective_user
    if update.effective_chat.type != "private":
        await update.message.reply_text("This command must be used in private chat.")
        return

    if not context.args:
        await update.message.reply_text("Usage: /release <pokemon_name>")
        return

    pokemon_name = " ".join(context.args).lower()
    rows = find_duplicate_pokemon(user.id, pokemon_name)

    if not rows:
        await update.message.reply_text(f"❌ You don't own a Pokémon named {pokemon_name.capitalize()}.")
        return

    if len(rows) == 1:
        pkmn_db_id = rows[0][0]
        # Release shows [In Camp] Pokémon in the list but blocks action after selection
        await _execute_release_ask(update, context, user.id, pkmn_db_id)
    else:
        await show_universal_selection_ui(update.message.reply_text, user.id, rows, pokemon_name, "release")

# ════════════════════════════════════ /STATS COMMAND SYSTEM ════════════════════════════════════

async def fetch_pokemon_stats_data(pkmn_id, user_id):
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("""
        SELECT pokemon_id, pokemon_name, level, exp, nature, 
        iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe,
        ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe, moves, pokemon_bond, in_camp
        FROM user_pokemon WHERE id = ? AND user_id = ?
    """, (pkmn_id, user_id))
    row = cursor.fetchone()
    conn.close()
    
    if not row: return None
    
    p_data = {
        "id": pkmn_id,
        "pokemon_id": row[0],
        "name": row[1],
        "level": row[2],
        "exp": row[3],
        "nature": row[4],
        "ivs": {"hp": row[5], "attack": row[6], "defense": row[7], "special-attack": row[8], "special-defense": row[9], "speed": row[10]},
        "evs": {"hp": row[11], "attack": row[12], "defense": row[13], "special-attack": row[14], "special-defense": row[15], "speed": row[16]},
        "moves_json": row[17],
        "pokemon_bond": row[18] or 0,
        "in_camp": row[19] or 0
    }
    
    stored_moves_list = json.loads(p_data["moves_json"]) if p_data["moves_json"] else None
    
    # Calculate real stats
    info = await get_pokemon_battle_info(p_data["pokemon_id"], p_data["level"], ivs=p_data["ivs"], evs=p_data["evs"], nature=p_data["nature"], stored_moves=stored_moves_list)
    if info:
        p_data.update(info)
    
    return p_data

# ── /stats duplicate helpers ──────────────────────────────────────────────────

STATS_SELECT_PAGE_SIZE = 10


def find_duplicate_pokemon(user_id: int, pokemon_name: str) -> list:
    """Returns all user_pokemon rows matching pokemon_name (case-insensitive)."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        """SELECT id, pokemon_id, pokemon_name, level, nature,
               iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe,
               ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe,
               caught_at
           FROM user_pokemon
           WHERE user_id = ? AND LOWER(pokemon_name) = ?""",
        (user_id, pokemon_name.lower()),
    )
    rows = cursor.fetchall()
    conn.close()
    return rows


def sort_pokemon_results(rows: list, settings: dict) -> list:
    """Sorts a list of user_pokemon rows using the trainer's active sort settings."""
    sort_mode = settings["sort_mode"]
    sort_order = settings["sort_order"]  # 'asc' or 'desc'
    reverse = sort_order == "desc"

    # Map sort_mode to row-tuple index
    # row: (id[0], pokemon_id[1], pokemon_name[2], level[3], nature[4],
    #       iv_hp[5], iv_atk[6], iv_def[7], iv_spa[8], iv_spd[9], iv_spe[10],
    #       ev_hp[11], ev_atk[12], ev_def[13], ev_spa[14], ev_spd[15], ev_spe[16],
    #       caught_at[17])
    sort_key_map = {
        "name":        lambda r: (r[2] or "").lower(),
        "caught_at":   lambda r: r[17] or 0,
        "level":       lambda r: r[3] or 0,
        "nature":      lambda r: (r[4] or "").lower(),
        "types":       lambda r: (r[1] or "").lower(),
        "total_ivs":   lambda r: (r[5] or 0) + (r[6] or 0) + (r[7] or 0) + (r[8] or 0) + (r[9] or 0) + (r[10] or 0),
        "total_evs":   lambda r: (r[11] or 0) + (r[12] or 0) + (r[13] or 0) + (r[14] or 0) + (r[15] or 0) + (r[16] or 0),
        "id":          lambda r: r[0],
        "iv_hp":       lambda r: r[5] or 0,
        "iv_atk":      lambda r: r[6] or 0,
        "iv_def":      lambda r: r[7] or 0,
        "iv_spa":      lambda r: r[8] or 0,
        "iv_spd":      lambda r: r[9] or 0,
        "iv_spe":      lambda r: r[10] or 0,
        "ev_hp":       lambda r: r[11] or 0,
        "ev_atk":      lambda r: r[12] or 0,
        "ev_def":      lambda r: r[13] or 0,
        "ev_spa":      lambda r: r[14] or 0,
        "ev_spd":      lambda r: r[15] or 0,
        "ev_spe":      lambda r: r[16] or 0,
    }
    key_fn = sort_key_map.get(sort_mode, lambda r: r[3] or 0)
    try:
        return sorted(rows, key=key_fn, reverse=reverse)
    except Exception:
        return rows


def format_display_value(row: tuple, display_mode: str) -> str:
    """Returns the display string for a single pokemon row given the display mode.
    Delegates to the existing get_display_value function."""
    return get_display_value(row, display_mode)


def _camp_suffix_for_row(pokemon_id: int) -> str:
    return " [In Camp]" if is_pokemon_in_camp(pokemon_id) else ""


def _camp_name(pokemon_id: int, name: str) -> str:
    return f"{name}{_camp_suffix_for_row(pokemon_id)}"


def build_stats_selection_text(rows: list, settings: dict, page: int, pkmn_name: str) -> str:
    """Builds the duplicate-selection message text."""
    display_mode = settings["display_mode"]
    sort_mode = settings["sort_mode"]
    sort_order = settings["sort_order"]
    total = len(rows)
    total_pages = max(1, math.ceil(total / STATS_SELECT_PAGE_SIZE))

    sort_label = SORT_MODE_LABELS.get(sort_mode, sort_mode.title())
    sort_arrow = "▼" if sort_order == "desc" else "▲"
    display_label = DISPLAY_MODE_LABELS.get(display_mode, display_mode.title())

    offset = (page - 1) * STATS_SELECT_PAGE_SIZE
    page_rows = rows[offset: offset + STATS_SELECT_PAGE_SIZE]

    lines = [f"Check stats of which Pokémon:\n"]
    for i, row in enumerate(page_rows, start=1):
        global_idx = offset + i
        val = format_display_value(row, display_mode)
        if display_mode == "none" or not val:
            lines.append(f"{global_idx}. {_camp_name(row[0], row[2])}")
        else:
            lines.append(f"{global_idx}. {_camp_name(row[0], row[2])} - {val}")

    lines.append(f"\nPage: {page}/{total_pages}")
    lines.append(f"Sort: {sort_label} {sort_arrow} | Display: {display_label}")
    return "\n".join(lines)


def build_stats_selection_keyboard(rows: list, page: int, pkmn_name_key: str) -> InlineKeyboardMarkup:
    """Builds numbered inline keyboard for duplicate-pokemon selection with pagination."""
    total = len(rows)
    total_pages = max(1, math.ceil(total / STATS_SELECT_PAGE_SIZE))
    offset = (page - 1) * STATS_SELECT_PAGE_SIZE
    page_rows = rows[offset: offset + STATS_SELECT_PAGE_SIZE]

    keyboard = []
    btn_row = []
    for i, row in enumerate(page_rows):
        global_idx = offset + i + 1
        pkmn_db_id = row[0]
        btn_row.append(
            InlineKeyboardButton(
                str(global_idx),
                callback_data=f"stats_select:{pkmn_name_key}:{pkmn_db_id}:{page}"
            )
        )
        if len(btn_row) == 5:
            keyboard.append(btn_row)
            btn_row = []
    if btn_row:
        keyboard.append(btn_row)

    # Pagination row
    nav_row = []
    if page > 1:
        nav_row.append(InlineKeyboardButton("⬅️", callback_data=f"stats_selectpage:{pkmn_name_key}:{page - 1}"))
    if page < total_pages:
        nav_row.append(InlineKeyboardButton("➡️", callback_data=f"stats_selectpage:{pkmn_name_key}:{page + 1}"))
    if nav_row:
        keyboard.append(nav_row)

    return InlineKeyboardMarkup(keyboard)


async def show_stats_selection_ui(send_fn, user_id: int, rows: list, settings: dict, pkmn_name_key: str, page: int = 1):
    """Sends or edits the duplicate-selection UI.  send_fn should be reply_text or edit_message_text."""
    sorted_rows = sort_pokemon_results(rows, settings)
    text = build_stats_selection_text(sorted_rows, settings, page, pkmn_name_key)
    keyboard = build_stats_selection_keyboard(sorted_rows, page, pkmn_name_key)
    await send_fn(text, reply_markup=keyboard)


# ════════════════════════════════════════════════════════════════════════════════
# ═══════════════ UNIVERSAL POKEMON SELECTION SYSTEM ════════════════════════════
# ════════════════════════════════════════════════════════════════════════════════
#
# Used by: /boost, /vitamin, /berry, /candy, /evolve, /release, /mysquad add
# Callback prefix: "pkmn_sel"
# Callback format:
#   pkmn_sel:{cmd}:{pkmn_name_key}:{pkmn_db_id}:{page}   — trainer picked a pokemon
#   pkmn_selpage:{cmd}:{pkmn_name_key}:{page}             — page navigation
#
# When a trainer picks, the appropriate command's _execute_* helper is called
# with the resolved pkmn_db_id.
# ════════════════════════════════════════════════════════════════════════════════

def build_universal_selection_text(rows: list, settings: dict, page: int, pkmn_name: str, cmd: str) -> str:
    """Builds the selection message text for universal pokemon picking (reuses stats UI style)."""
    display_mode = settings["display_mode"]
    sort_mode = settings["sort_mode"]
    sort_order = settings["sort_order"]
    total = len(rows)
    total_pages = max(1, math.ceil(total / STATS_SELECT_PAGE_SIZE))

    sort_label = SORT_MODE_LABELS.get(sort_mode, sort_mode.title())
    sort_arrow = "▼" if sort_order == "desc" else "▲"
    display_label = DISPLAY_MODE_LABELS.get(display_mode, display_mode.title())

    offset = (page - 1) * STATS_SELECT_PAGE_SIZE
    page_rows = rows[offset: offset + STATS_SELECT_PAGE_SIZE]

    CMD_VERBS = {
        "boost":   "Use Boost on",
        "vitamin": "Use Vitamin on",
        "berry":   "Use Berry on",
        "candy":   "Use Candy on",
        "evolve":  "Evolve",
        "release": "Release",
        "squad_add": "Add to squad",
    }
    verb = CMD_VERBS.get(cmd, "Select")

    lines = [f"{verb} which Pokémon:\n"]
    for i, row in enumerate(page_rows, start=1):
        global_idx = offset + i
        val = format_display_value(row, display_mode)
        if display_mode == "none" or not val:
            lines.append(f"{global_idx}. {_camp_name(row[0], row[2])}")
        else:
            lines.append(f"{global_idx}. {_camp_name(row[0], row[2])} - {val}")

    lines.append(f"\nPage: {page}/{total_pages}")
    lines.append(f"Sort: {sort_label} {sort_arrow} | Display: {display_label}")
    return "\n".join(lines)


def build_universal_selection_keyboard(rows: list, page: int, pkmn_name_key: str, cmd: str) -> InlineKeyboardMarkup:
    """Builds numbered inline keyboard for universal pokemon selection with pagination."""
    total = len(rows)
    total_pages = max(1, math.ceil(total / STATS_SELECT_PAGE_SIZE))
    offset = (page - 1) * STATS_SELECT_PAGE_SIZE
    page_rows = rows[offset: offset + STATS_SELECT_PAGE_SIZE]

    keyboard = []
    btn_row = []
    for i, row in enumerate(page_rows):
        global_idx = offset + i + 1
        pkmn_db_id = row[0]
        btn_row.append(
            InlineKeyboardButton(
                str(global_idx),
                callback_data=f"pkmn_sel:{cmd}:{pkmn_name_key}:{pkmn_db_id}:{page}"
            )
        )
        if len(btn_row) == 5:
            keyboard.append(btn_row)
            btn_row = []
    if btn_row:
        keyboard.append(btn_row)

    nav_row = []
    if page > 1:
        nav_row.append(InlineKeyboardButton("⬅️", callback_data=f"pkmn_selpage:{cmd}:{pkmn_name_key}:{page - 1}"))
    if page < total_pages:
        nav_row.append(InlineKeyboardButton("➡️", callback_data=f"pkmn_selpage:{cmd}:{pkmn_name_key}:{page + 1}"))
    if nav_row:
        keyboard.append(nav_row)

    return InlineKeyboardMarkup(keyboard)


async def show_universal_selection_ui(send_fn, user_id: int, rows: list, pkmn_name_key: str, cmd: str, page: int = 1):
    """Sends the universal duplicate-pokemon selection UI for a given command."""
    settings = get_user_settings(user_id)
    sorted_rows = sort_pokemon_results(rows, settings)
    text = build_universal_selection_text(sorted_rows, settings, page, pkmn_name_key, cmd)
    keyboard = build_universal_selection_keyboard(sorted_rows, page, pkmn_name_key, cmd)
    await send_fn(text, reply_markup=keyboard)


async def universal_pokemon_select_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Unified callback for universal pokemon selection UI (pkmn_sel: and pkmn_selpage: prefixes)."""
    query = update.callback_query
    await query.answer()
    user = query.from_user
    data = query.data

    # ── Page navigation ────────────────────────────────────────────────────────
    if data.startswith("pkmn_selpage:"):
        # pkmn_selpage:{cmd}:{pkmn_name_key}:{page}
        parts = data.split(":", 3)
        if len(parts) != 4:
            await query.answer("Invalid action.", show_alert=True)
            return
        cmd = parts[1]
        pkmn_name_key = parts[2]
        try:
            page = int(parts[3])
        except ValueError:
            await query.answer("Invalid page.", show_alert=True)
            return

        rows = find_duplicate_pokemon(user.id, pkmn_name_key)
        if not rows:
            await query.edit_message_text("Pokémon not found in your inventory.")
            return

        settings = get_user_settings(user.id)
        sorted_rows = sort_pokemon_results(rows, settings)
        total_pages = max(1, math.ceil(len(sorted_rows) / STATS_SELECT_PAGE_SIZE))
        page = max(1, min(page, total_pages))

        text = build_universal_selection_text(sorted_rows, settings, page, pkmn_name_key, cmd)
        keyboard = build_universal_selection_keyboard(sorted_rows, page, pkmn_name_key, cmd)
        try:
            await query.edit_message_text(text, reply_markup=keyboard)
        except Exception:
            pass
        return

    # ── Pokemon selected ───────────────────────────────────────────────────────
    if data.startswith("pkmn_sel:"):
        # pkmn_sel:{cmd}:{pkmn_name_key}:{pkmn_db_id}:{page}
        parts = data.split(":")
        if len(parts) != 5:
            await query.answer("Invalid action.", show_alert=True)
            return
        cmd = parts[1]
        pkmn_name_key = parts[2]
        try:
            pkmn_db_id = int(parts[3])
        except ValueError:
            await query.answer("Invalid Pokémon.", show_alert=True)
            return

        # Security: verify ownership
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM user_pokemon WHERE id = ? AND user_id = ?", (pkmn_db_id, user.id))
        owned_row = cursor.fetchone()
        conn.close()
        if not owned_row:
            await query.answer("You don't own that Pokémon.", show_alert=True)
            return

        # Camp restriction check for commands that cannot act on camped Pokémon
        CAMP_RESTRICTED_CMDS = {"boost", "vitamin", "berry", "candy", "evolve", "squad_add"}
        if cmd in CAMP_RESTRICTED_CMDS and is_pokemon_in_camp(pkmn_db_id):
            await query.edit_message_text("❌ This Pokémon is currently in Camp.")
            return

        # Dispatch to the right execute helper
        if cmd == "boost":
            await _execute_boost(query, context, user.id, pkmn_db_id)
        elif cmd == "vitamin":
            await _execute_vitamin(query, context, user.id, pkmn_db_id)
        elif cmd == "berry":
            await _execute_berry(query, context, user.id, pkmn_db_id)
        elif cmd == "candy":
            await _execute_candy(query, context, user.id, pkmn_db_id)
        elif cmd == "evolve":
            await _execute_evolve(query, context, user.id, pkmn_db_id)
        elif cmd == "release":
            await _execute_release_ask(query, context, user.id, pkmn_db_id)
        elif cmd == "squad_add":
            # squad_add stores squad_id in context.user_data
            squad_id = context.user_data.get(f"squad_add_pending_{user.id}")
            if not squad_id:
                await query.edit_message_text("❌ Squad selection expired. Please try again.")
                return
            await _execute_squad_add(query, context, user.id, pkmn_db_id, squad_id)
        else:
            await query.answer("Unknown command.", show_alert=True)


async def _resolve_or_show_selection(update_or_query, context, user_id: int, args: list, cmd: str,
                                     execute_fn, is_callback: bool = False):
    """
    Helper: resolves a pokemon name from args. If one match, calls execute_fn(pkmn_db_id).
    If multiple, shows the universal selection UI. If none, reports error.
    execute_fn signature: async fn(update_or_query, context, user_id, pkmn_db_id)
    """
    if not args:
        return False  # caller handles usage message

    pokemon_name = " ".join(args).lower()
    rows = find_duplicate_pokemon(user_id, pokemon_name)

    if not rows:
        return False  # not found — caller handles

    if len(rows) == 1:
        pkmn_db_id = rows[0][0]
        await execute_fn(update_or_query, context, user_id, pkmn_db_id)
        return True

    # Multiple — show selection UI
    if is_callback:
        send_fn = update_or_query.edit_message_text
    else:
        send_fn = update_or_query.message.reply_text
    await show_universal_selection_ui(send_fn, user_id, rows, pokemon_name, cmd)
    return True


async def _send_stats_photo(send_photo_fn, pkmn_id: int, user_id: int):
    """Fetches pokemon stats data and sends the stats photo. Returns True on success."""
    p_data = await fetch_pokemon_stats_data(pkmn_id, user_id)
    if not p_data:
        return False
    caption = format_stats_info(p_data)
    kbd = [
        [
            InlineKeyboardButton("Ivs/Evs", callback_data=f"stats_ivs_{pkmn_id}"),
            InlineKeyboardButton("Stats", callback_data=f"stats_stats_{pkmn_id}"),
            InlineKeyboardButton("Moves", callback_data=f"stats_moves_{pkmn_id}")
        ]
    ]
    await send_photo_fn(photo=p_data["sprite"], caption=caption, reply_markup=InlineKeyboardMarkup(kbd))
    return True


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    ensure_active_pokemon(user.id)

    if not context.args:
        await update.message.reply_text("Usage: /stats <pokemon_name>")
        return

    pokemon_name = " ".join(context.args).lower()

    # ── Exact-name lookup (all matching rows) ──────────────────────────────
    exact_rows = find_duplicate_pokemon(user.id, pokemon_name)

    if exact_rows:
        if len(exact_rows) == 1:
            # Only one — go straight to stats
            pkmn_id = exact_rows[0][0]
            ok = await _send_stats_photo(update.message.reply_photo, pkmn_id, user.id)
            if not ok:
                await update.message.reply_text("Error fetching Pokémon data.")
        else:
            # Multiple — show selection UI
            settings = get_user_settings(user.id)
            await show_stats_selection_ui(
                update.message.reply_text,
                user.id,
                exact_rows,
                settings,
                pokemon_name,
                page=1,
            )
        return

    # ── Fuzzy search fallback ──────────────────────────────────────────────
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT DISTINCT pokemon_name, pokemon_id FROM user_pokemon WHERE user_id = ?", (user.id,))
    owned = cursor.fetchall()
    conn.close()

    owned_dict = {r[0].lower(): (r[0], r[1]) for r in owned}
    matches = difflib.get_close_matches(pokemon_name, list(owned_dict.keys()), n=5, cutoff=0.3)

    if matches:
        msg = f"Search Results for '{pokemon_name}':\nPage: 1/1\nDid you mean one of these Pokémon?\n\n"
        keyboard = []
        for idx, match in enumerate(matches, start=1):
            original_name, match_id = owned_dict[match]
            emoji_str = ""
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.get(f"https://pokeapi.co/api/v2/pokemon/{match_id}") as resp:
                        if resp.status == 200:
                            d = await resp.json()
                            t_names = [t["type"]["name"] for t in d["types"]]
                            emoji_str = "".join([TYPE_EMOJIS.get(t, "") for t in t_names])
            except Exception as e:
                logger.error(f"Error fetching type for search result: {e}")

            emoji_display = f" ({emoji_str})" if emoji_str else ""
            msg += f"{idx}. {original_name}{emoji_display}\n"
            keyboard.append([InlineKeyboardButton(f"{idx}. {original_name}", callback_data=f"sstats_{original_name.lower()}")])

        await update.message.reply_text(msg, reply_markup=InlineKeyboardMarkup(keyboard))
    else:
        await update.message.reply_text(
            f"Search Results for '{pokemon_name}':\nPage: 1/1\nNo matching Pokémon found in your inventory."
        )


async def sstats_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the fuzzy-search result inline buttons to open a Pokemon's stats.
    Also handles stats_select: and stats_selectpage: callbacks for duplicate selection."""
    query = update.callback_query
    await query.answer()
    user = query.from_user
    data = query.data

    # ── Duplicate selection — page navigation ─────────────────────────────
    if data.startswith("stats_selectpage:"):
        # stats_selectpage:{pkmn_name_key}:{page}
        parts = data.split(":", 2)
        if len(parts) != 3:
            await query.answer("Invalid action.", show_alert=True)
            return
        pkmn_name_key = parts[1]
        try:
            page = int(parts[2])
        except ValueError:
            await query.answer("Invalid page.", show_alert=True)
            return

        exact_rows = find_duplicate_pokemon(user.id, pkmn_name_key)
        if not exact_rows:
            await query.edit_message_text("Pokémon not found in your inventory.")
            return

        settings = get_user_settings(user.id)
        sorted_rows = sort_pokemon_results(exact_rows, settings)
        total_pages = max(1, math.ceil(len(sorted_rows) / STATS_SELECT_PAGE_SIZE))
        page = max(1, min(page, total_pages))

        text = build_stats_selection_text(sorted_rows, settings, page, pkmn_name_key)
        keyboard = build_stats_selection_keyboard(sorted_rows, page, pkmn_name_key)
        try:
            await query.edit_message_text(text, reply_markup=keyboard)
        except Exception:
            pass
        return

    # ── Duplicate selection — trainer chose a specific pokemon ────────────
    if data.startswith("stats_select:"):
        # stats_select:{pkmn_name_key}:{pkmn_db_id}:{page}
        parts = data.split(":")
        if len(parts) != 4:
            await query.answer("Invalid action.", show_alert=True)
            return
        pkmn_name_key = parts[1]
        try:
            pkmn_db_id = int(parts[2])
        except ValueError:
            await query.answer("Invalid Pokémon.", show_alert=True)
            return

        # Security: verify ownership
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM user_pokemon WHERE id = ? AND user_id = ?",
            (pkmn_db_id, user.id),
        )
        owned_row = cursor.fetchone()
        conn.close()

        if not owned_row:
            await query.answer("You don't own that Pokémon.", show_alert=True)
            return

        p_data = await fetch_pokemon_stats_data(pkmn_db_id, user.id)
        if not p_data:
            await query.edit_message_text("Error fetching Pokémon data.")
            return

        caption = format_stats_info(p_data)
        kbd = [
            [
                InlineKeyboardButton("Ivs/Evs", callback_data=f"stats_ivs_{pkmn_db_id}"),
                InlineKeyboardButton("Stats", callback_data=f"stats_stats_{pkmn_db_id}"),
                InlineKeyboardButton("Moves", callback_data=f"stats_moves_{pkmn_db_id}")
            ]
        ]

        await query.message.delete()
        await context.bot.send_photo(
            chat_id=query.message.chat_id,
            photo=p_data["sprite"],
            caption=caption,
            reply_markup=InlineKeyboardMarkup(kbd),
        )
        return

    # ── Fuzzy-search result button (sstats_<name>) ────────────────────────
    pokemon_name = data.split("_", 1)[1]

    exact_rows = find_duplicate_pokemon(user.id, pokemon_name)

    if not exact_rows:
        await query.edit_message_text("Pokémon not found in your inventory.")
        return

    if len(exact_rows) == 1:
        pkmn_id = exact_rows[0][0]
        p_data = await fetch_pokemon_stats_data(pkmn_id, user.id)
        if not p_data:
            await query.edit_message_text("Error fetching Pokémon data.")
            return

        caption = format_stats_info(p_data)
        kbd = [
            [
                InlineKeyboardButton("Ivs/Evs", callback_data=f"stats_ivs_{pkmn_id}"),
                InlineKeyboardButton("Stats", callback_data=f"stats_stats_{pkmn_id}"),
                InlineKeyboardButton("Moves", callback_data=f"stats_moves_{pkmn_id}")
            ]
        ]
        await query.message.delete()
        await context.bot.send_photo(
            chat_id=query.message.chat_id,
            photo=p_data["sprite"],
            caption=caption,
            reply_markup=InlineKeyboardMarkup(kbd),
        )
    else:
        # Multiple duplicates found via fuzzy path — show selection UI
        settings = get_user_settings(user.id)
        sorted_rows = sort_pokemon_results(exact_rows, settings)
        text = build_stats_selection_text(sorted_rows, settings, 1, pokemon_name)
        keyboard = build_stats_selection_keyboard(sorted_rows, 1, pokemon_name)
        await query.edit_message_text(text, reply_markup=keyboard)

async def stats_view_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles opening the complete stats UI directly from catch success (fixes text/photo mismatch)."""
    query = update.callback_query
    await query.answer()
    pkmn_id = query.data.split("_")[2]
    user_id = query.from_user.id
    
    p_data = await fetch_pokemon_stats_data(pkmn_id, user_id)
    if not p_data:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return
        
    caption = format_stats_info(p_data)
    kbd = [
        [
            InlineKeyboardButton("Ivs/Evs", callback_data=f"stats_ivs_{pkmn_id}"),
            InlineKeyboardButton("Stats", callback_data=f"stats_stats_{pkmn_id}"),
            InlineKeyboardButton("Moves", callback_data=f"stats_moves_{pkmn_id}")
        ]
    ]
    
    # Send the stats photo embed without deleting the original catch message
    await context.bot.send_photo(
        chat_id=query.message.chat_id,
        photo=p_data["sprite"],
        caption=caption,
        reply_markup=InlineKeyboardMarkup(kbd)
    )

def format_stats_info(p_data):
    # Build type string with emojis for single and dual types
    type_parts = [f"{t.capitalize()} {TYPE_EMOJIS.get(t, '')}" for t in p_data["types"]]
    types_str = " / ".join(type_parts)

    req_exp = get_required_exp(p_data["level"])
    curr_exp = p_data["exp"]
    to_next = max(0, req_exp - curr_exp)

    # Dynamic progress bar (12 blocks) and percentage
    bar_length = 12
    ratio = min(1.0, curr_exp / req_exp) if req_exp > 0 else 1.0
    filled = int(ratio * bar_length)
    bar = "█" * filled + "░" * (bar_length - filled)
    pct = int(ratio * 100)

    return (
        f"╔═════════════════╗\n"
        f"  {p_data['name'].upper()}     Lv {p_data['level']}\n"
        f"╚═════════════════╝\n"
        f"➤ NATURE   ⌁ {p_data['nature']}\n"
        f"➤ ELEMENT  ⌁ {types_str}\n"
        f"➤ NovaBond ⌁ {p_data.get('pokemon_bond', 0):,}/10,000\n"
        f"───────────────────\n"
        f"➤ EXPERIENCE POINTS\n\n"
        f"➤ Current  ⌁ {curr_exp:,} XP\n"
        f"➤ Next Lv  ⌁ {to_next:,} XP\n"
        f"{bar}  {pct}%"
    )

def format_stats_ivsevs(p_data):
    ivs = p_data["ivs"]
    evs = p_data["evs"]
    tot_iv = sum(ivs.values())
    tot_ev = sum(evs.values())
    return (
        f"Score         IV | EV\n"
        f"───────────────────\n"
        f"HP        ➤ {ivs['hp']:>2} | EV ➤ {evs['hp']}\n"
        f"Attack    ➤ {ivs['attack']:>2} | EV ➤ {evs['attack']}\n"
        f"Defence   ➤ {ivs['defense']:>2} | EV ➤ {evs['defense']}\n"
        f"Sp. Atk   ➤ {ivs['special-attack']:>2} | EV ➤ {evs['special-attack']}\n"
        f"Sp. Def   ➤ {ivs['special-defense']:>2} | EV ➤ {evs['special-defense']}\n"
        f"Speed     ➤ {ivs['speed']:>2} | EV ➤ {evs['speed']}\n"
        f"───────────────────\n"
        f"Total   IV ➤ {tot_iv:>3} | EV ➤ {tot_ev}"
    )
def format_stats_stats(p_data):
    n = NATURES.get(p_data["nature"], {"boost": "none", "nerf": "none"})
    def mod_sym(stat):
        if n["boost"] == stat: return " (+)"
        if n["nerf"] == stat: return " (-)"
        return ""

    ivs = p_data["ivs"]
    total = sum(ivs.values())

    return (
        f"╭──────╮\n"
        f" Stats Profile\n"
        f"╰──────╯\n"
        f"————————————\n"
        f"HP: {ivs['hp']}\n"
        f"Attack: {ivs['attack']}{mod_sym('attack')}\n"
        f"Defense: {ivs['defense']}{mod_sym('defense')}\n"
        f"Special Attack: {ivs['special-attack']}{mod_sym('special-attack')}\n"
        f"Special Defense: {ivs['special-defense']}{mod_sym('special-defense')}\n"
        f"Speed: {ivs['speed']}{mod_sym('speed')}\n"
        f"————————————\n"
        f"Total Stats — {total}"
    )

def format_stats_moves(p_data):
    circled = ["①", "②", "③", "④"]
    text = (
        "╭───────╮\n"
        "     📖 Moves\n"
        "╰───────╯\n\n"
    )
    for i, m in enumerate(p_data["moves"]):
        num = circled[i] if i < len(circled) else f"{i + 1}."
        emoji = TYPE_EMOJIS.get(m["type"], "")
        name = m["name"].replace("-", " ").title()
        power = m["power"] if m["power"] is not None else "—"
        acc = m["accuracy"] if m["accuracy"] is not None else "—"
        category = m["damage_class"].capitalize()
        text += f"{num} {emoji} {name}\nPower: {power} • Acc: {acc} • {category}\n\n"
    return text.strip()

async def stats_pagination_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = query.from_user
    data_parts = query.data.split("_")
    page = data_parts[1]
    pkmn_id = data_parts[2]
    
    # Ownership guard: fetch_pokemon_stats_data verifies user owns this pokemon via user_id
    p_data = await fetch_pokemon_stats_data(pkmn_id, user.id)
    if not p_data:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    await query.answer()

    if page == "info":
        caption = format_stats_info(p_data)
        kbd = [["Ivs/Evs", "stats_ivs"], ["Stats", "stats_stats"], ["Moves", "stats_moves"]]
    elif page == "ivs":
        caption = format_stats_ivsevs(p_data)
        kbd = [["Info", "stats_info"], ["Stats", "stats_stats"], ["Moves", "stats_moves"]]
    elif page == "stats":
        caption = format_stats_stats(p_data)
        kbd = [["Ivs/Evs", "stats_ivs"], ["Info", "stats_info"], ["Moves", "stats_moves"]]
    elif page == "moves":
        caption = format_stats_moves(p_data)
        kbd = [["Ivs/Evs", "stats_ivs"], ["Stats", "stats_stats"], ["Info", "stats_info"]]

    # Build keyboard row
    row = []
    for btn_text, callback in kbd:
        row.append(InlineKeyboardButton(btn_text, callback_data=f"{callback}_{pkmn_id}"))
        
    try:
        await query.edit_message_caption(caption=caption, reply_markup=InlineKeyboardMarkup([row]))
    except Exception as e:
        pass # Ignore if message is exactly the same

async def open_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Opens the hunt menu keyboard."""
    if update.effective_chat.type != "private":
        keyboard = [[InlineKeyboardButton("Open Bot In Private", url="https://t.me/PokeNova_Bot?start=cmd_open")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text("Please open the bot in private chat to continue.", reply_markup=reply_markup)
        return

    keyboard = [
        ["/hunt", "/close"]
    ]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True, is_persistent=True)
    await update.message.reply_text("Hunt menu opened!", reply_markup=reply_markup)

async def close_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Closes the hunt menu keyboard."""
    if update.effective_chat.type != "private":
        keyboard = [[InlineKeyboardButton("Open Bot In Private", url="https://t.me/PokeNova_Bot?start=cmd_close")]]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text("Please open the bot in private chat to continue.", reply_markup=reply_markup)
        return

    reply_markup = ReplyKeyboardRemove()
    await update.message.reply_text("Hunt menu closed.", reply_markup=reply_markup)

async def inventory(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Displays the user's current inventory."""
    user = update.effective_user
    
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT trainer_name, nova_rupee, exp, candy, vitamin, boost, berry FROM users WHERE user_id = ?", (user.id,))
    result = cursor.fetchone()
    conn.close()
    
    if not result:
        await update.message.reply_text("You haven't registered yet! Type /start to begin your journey.")
        return
        
    trainer_name, nova_rupee, exp, candy, vitamin, boost, berry = result
    
    # Ensure default values are displayed cleanly if missing
    nova_rupee = nova_rupee or 0
    exp = exp or 0
    candy = candy or 0
    vitamin = vitamin or 0
    boost = boost or 0
    berry = berry or 0
    
    inventory_text = (
        f"{trainer_name}'s inventory\n\n"
        f"•  NovaRupee 💶: {nova_rupee}\n"
        f"•  Exp: {exp}\n\n"
        f"Items:\n"
        f"  🍬 Candy: {candy}\n"
        f"  💊 Vitamin: {vitamin}\n"
        f"  💉 Boost: {boost}\n"
        f"  🍇 berry: {berry}"
    )

    # Show Safari Balls only while the trainer is inside the Safari Zone
    if context.user_data.get('safari_active'):
        safari_balls_count = context.user_data.get('safari_balls', 0)
        inventory_text += f"\n\nSafari Ball: {safari_balls_count}"
    
    # Embed owner_id in every inventory callback so the handler can verify ownership
    uid = user.id
    keyboard = [
        [
            InlineKeyboardButton("Poke Balls", callback_data=f"inv_pokeballs_{uid}"),
            InlineKeyboardButton("Mega Stones", callback_data=f"inv_megastones_{uid}")
        ],
        [
            InlineKeyboardButton("TMs", callback_data=f"inv_tms_{uid}"),
            InlineKeyboardButton("Orbs", callback_data=f"inv_orbs_{uid}")
        ],
        [
            InlineKeyboardButton("Dynamax Band", callback_data=f"inv_dynamax_{uid}"),
            InlineKeyboardButton("Z Move Band", callback_data=f"inv_zmove_{uid}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(inventory_text, reply_markup=reply_markup)

async def inventory_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the inline button clicks for the inventory menu."""
    query = update.callback_query
    user = query.from_user

    # ── Ownership guard: callback_data format is inv_{category}_{owner_id} ──
    raw_parts = query.data.split("_")
    # Minimum: ["inv", category, owner_id]  — owner_id is the last segment
    if len(raw_parts) >= 3:
        try:
            owner_id = int(raw_parts[-1])
            if not await validate_owner(query, owner_id):
                return
        except ValueError:
            # Old-format button without owner_id embedded — deny to be safe
            await query.answer("This menu belongs to another trainer.", show_alert=True)
            return
    else:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    await query.answer()
    
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        "SELECT trainer_name, nova_rupee, exp, candy, vitamin, boost, berry, pokeballs, greatballs, ultraballs, repeatballs, nestballs, duskballs, master_ball FROM users WHERE user_id = ?",
        (user.id,)
    )
    result = cursor.fetchone()
    conn.close()
    
    if not result:
        await query.edit_message_text("You haven't registered yet! Type /start to begin your journey.")
        return
        
    trainer_name, nova_rupee, exp, candy, vitamin, boost, berry, pokeballs, greatballs, ultraballs, repeatballs, nestballs, duskballs, master_ball_count = result
    
    # Ensure default values are cleanly handled
    nova_rupee = nova_rupee or 0
    exp = exp or 0
    candy = candy or 0
    vitamin = vitamin or 0
    boost = boost or 0
    berry = berry or 0
    pokeballs = pokeballs or 0
    greatballs = greatballs or 0
    ultraballs = ultraballs or 0
    repeatballs = repeatballs or 0
    nestballs = nestballs or 0
    duskballs = duskballs or 0
    master_ball_count = master_ball_count or 0
    
    category = query.data.split("_")[1]
    
    header = f"{trainer_name}'s inventory\n\n•  NovaRupee 💶: {nova_rupee}\n•  Exp: {exp}\n\n"
    
    if category == "pokeballs":
        content = f"PokeBalls:\n\nRegular: {pokeballs}\nGreat: {greatballs}\nUltra: {ultraballs}\nRepeat: {repeatballs}\nNest: {nestballs}\nDusk: {duskballs}"
        if master_ball_count > 0:
            content += f"\nMaster Ball: {master_ball_count}"
        # Append Safari Balls only while inside the Safari Zone
        if context.user_data.get('safari_active'):
            safari_balls_count = context.user_data.get('safari_balls', 0)
            content += f"\nSafari Ball: {safari_balls_count}"
    elif category == "megastones":
        conn_s = sqlite3.connect("trainers.db")
        cursor_s = conn_s.cursor()
        cursor_s.execute("SELECT stone_name, quantity FROM user_stones WHERE user_id = ? AND quantity > 0 ORDER BY stone_name", (user.id,))
        stone_rows = cursor_s.fetchall()
        conn_s.close()
        if stone_rows:
            content = "Mega Stones & Evolution Stones:\n\n" + "\n".join(f"🪨 {r[0]}: {r[1]}" for r in stone_rows)
        else:
            content = "Mega Stones & Evolution Stones:\n\nNone"
    elif category == "tms":
        content = "TMs:\n\nNone"
    elif category == "orbs":
        content = "Orbs:\n\nNone"
    elif category == "dynamax":
        content = "Dynamax Band:\n\nNone"
    elif category == "zmove":
        content = "Z Move Band:\n\nNone"
    elif category == "items":
        content = (
            f"Items:\n"
            f"  🍬 Candy: {candy}\n"
            f"  💊 Vitamin: {vitamin}\n"
            f"  💉 Boost: {boost}\n"
            f"  🍇 berry: {berry}"
        )
    else:
        # Fallback to general items
        content = (
            f"Items:\n"
            f"  🍬 Candy: {candy}\n"
            f"  💊 Vitamin: {vitamin}\n"
            f"  💉 Boost: {boost}\n"
            f"  🍇 berry: {berry}"
        )
        
    inventory_text = header + content
    
    # Embed owner_id in all buttons so ownership is preserved on next click
    uid = user.id
    base_layout = [
        [("Poke Balls", f"inv_pokeballs_{uid}"), ("Mega Stones", f"inv_megastones_{uid}")],
        [("TMs", f"inv_tms_{uid}"), ("Orbs", f"inv_orbs_{uid}")],
        [("Dynamax Band", f"inv_dynamax_{uid}"), ("Z Move Band", f"inv_zmove_{uid}")]
    ]
    
    keyboard = []
    for row in base_layout:
        new_row = []
        for btn_text, cb_data in row:
            cb_category = cb_data.split("_")[1]
            if cb_category == category and category != "items":
                new_row.append(InlineKeyboardButton("Items", callback_data=f"inv_items_{uid}"))
            else:
                new_row.append(InlineKeyboardButton(btn_text, callback_data=cb_data))
        keyboard.append(new_row)
        
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    try:
        await query.edit_message_text(inventory_text, reply_markup=reply_markup)
    except Exception as e:
        pass

async def dbreset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin command to reset all database data."""
    user = update.effective_user
    if user.id not in ADMIN_IDS:
        await update.message.reply_text("Unauthorized.")
        return

    try:
        # Reset t17273728287283373738.db
        conn = sqlite3.connect("t17273728287283373738.db")
        cursor = conn.cursor()
        cursor.execute("DELETE FROM users")
        cursor.execute("DELETE FROM user_pokemon")
        conn.commit()
        conn.close()

        # Reset trainers.db
        conn_trainers = sqlite3.connect("trainers.db")
        cursor_trainers = conn_trainers.cursor()
        cursor_trainers.execute("DELETE FROM users")
        cursor_trainers.execute("DELETE FROM user_pokemon")
        conn_trainers.commit()
        conn_trainers.close()

        await update.message.reply_text("Database has been fully reset. All user data is cleared.")
    except Exception as e:
        logger.error(f"Error resetting database: {e}")
        await update.message.reply_text("An error occurred while resetting the database.")

async def add_nova_rupee(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin command to add Nova Rupees to a user."""
    user = update.effective_user
    
    if user.id not in ADMIN_IDS:
        await update.message.reply_text("❌ You are not authorized to use this command.")
        return
        
    if not update.message.reply_to_message:
        await update.message.reply_text("❌ Reply to a user's message.")
        return
        
    if not context.args:
        await update.message.reply_text("❌ Invalid amount.")
        return
        
    try:
        amount = int(context.args[0])
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Invalid amount.")
        return
        
    target_user = update.message.reply_to_message.from_user
    
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    
    # Check if target user is registered
    cursor.execute("SELECT trainer_name, nova_rupee FROM users WHERE user_id = ?", (target_user.id,))
    row = cursor.fetchone()
    
    if not row:
        conn.close()
        await update.message.reply_text("❌ Target user is not registered.")
        return
        
    trainer_name, current_balance = row
    current_balance = current_balance or 0
    new_balance = current_balance + amount
    
    cursor.execute("UPDATE users SET nova_rupee = ? WHERE user_id = ?", (new_balance, target_user.id))
    conn.commit()
    conn.close()
    
    ui = (
        "✅ NovaRupees 💶 Added!\n\n"
        f"👤 Trainer: {trainer_name}\n 💰 Added: {amount} 💴\n 🏦 New Balance: {new_balance} 💴"
    )
    await update.message.reply_text(ui)

async def give_rupee(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Command to transfer NovaRupee to another user."""
    if not update.message.reply_to_message:
        await update.message.reply_text("❌ You must reply to a user to give them NovaRupees.")
        return

    if not context.args:
        await update.message.reply_text("❌ Usage: /give <amount>")
        return

    try:
        amount = int(context.args[0])
        if amount <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("❌ Invalid amount. Please enter a positive number.")
        return

    sender = update.effective_user
    receiver = update.message.reply_to_message.from_user

    if sender.id == receiver.id:
        await update.message.reply_text("❌ You cannot give NovaRupees to yourself.")
        return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()

    # Check Sender
    cursor.execute("SELECT nova_rupee FROM users WHERE user_id = ?", (sender.id,))
    sender_row = cursor.fetchone()
    
    if not sender_row:
        conn.close()
        await update.message.reply_text("❌ You are not registered. Type /start to begin.")
        return

    sender_bal = sender_row[0] or 0

    if sender_bal < amount:
        conn.close()
        await update.message.reply_text("❌ You don't have enough NovaRupees.")
        return

    # Check Receiver
    cursor.execute("SELECT nova_rupee FROM users WHERE user_id = ?", (receiver.id,))
    receiver_row = cursor.fetchone()
    
    if not receiver_row:
        conn.close()
        await update.message.reply_text("❌ Target user is not registered.")
        return

    # Perform Transaction
    cursor.execute("UPDATE users SET nova_rupee = nova_rupee - ? WHERE user_id = ?", (amount, sender.id))
    cursor.execute("UPDATE users SET nova_rupee = nova_rupee + ? WHERE user_id = ?", (amount, receiver.id))
    conn.commit()
    conn.close()

    await update.message.reply_text(f"{sender.first_name} gave {amount} NovaRupee 💶 to {receiver.first_name}")

async def promote(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Head admin command to add a new admin."""
    user = update.effective_user
    # Only the Head Admin ID is permitted to use this command
    if user.id not in [7124832846, 7753964339]:
        await update.message.reply_text("Unauthorized. Only the Head Admin can use this command.")
        return

    if not update.message.reply_to_message:
        await update.message.reply_text("Please reply to a user's message to promote them.")
        return

    target_user = update.message.reply_to_message.from_user

    if target_user.id in ADMIN_IDS:
        await update.message.reply_text(f"{target_user.first_name} is already an admin.")
        return

    ADMIN_IDS.append(target_user.id)

    conn1 = sqlite3.connect("t17273728287283373738.db")
    cursor1 = conn1.cursor()
    cursor1.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (target_user.id,))
    conn1.commit()
    conn1.close()

    conn2 = sqlite3.connect("trainers.db")
    cursor2 = conn2.cursor()
    cursor2.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (target_user.id,))
    conn2.commit()
    conn2.close()

    await update.message.reply_text(f"Successfully promoted {target_user.first_name} to admin!")

async def demote(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Head admin command to remove an admin."""
    user = update.effective_user
    if user.id not in [7124832846, 7753964339]:
        await update.message.reply_text("Unauthorized. Only the Head Admin can use this command.")
        return

    if not update.message.reply_to_message:
        await update.message.reply_text("Please reply to a user's message to demote them.")
        return

    target_user = update.message.reply_to_message.from_user

    if target_user.id in [7124832846, 7753964339]:
        await update.message.reply_text("You cannot demote the Head Admin.")
        return

    if target_user.id not in ADMIN_IDS:
        await update.message.reply_text(f"{target_user.first_name} is not an admin.")
        return

    ADMIN_IDS.remove(target_user.id)

    conn1 = sqlite3.connect("t17273728287283373738.db")
    cursor1 = conn1.cursor()
    cursor1.execute("DELETE FROM admins WHERE user_id = ?", (target_user.id,))
    conn1.commit()
    conn1.close()

    conn2 = sqlite3.connect("trainers.db")
    cursor2 = conn2.cursor()
    cursor2.execute("DELETE FROM admins WHERE user_id = ?", (target_user.id,))
    conn2.commit()
    conn2.close()

    await update.message.reply_text(f"Successfully demoted {target_user.first_name} from admin.")

async def rmadmins(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Head admin command to remove all promoted admins."""
    user = update.effective_user
    if user.id not in [7124832846, 7753964339]:
        await update.message.reply_text("Unauthorized. Only the Head Admin can use this command.")
        return

    ADMIN_IDS[:] = [7124832846, 7753964339]

    conn1 = sqlite3.connect("t17273728287283373738.db")
    cursor1 = conn1.cursor()
    cursor1.execute("DELETE FROM admins WHERE user_id NOT IN (7124832846, 7753964339)")
    conn1.commit()
    conn1.close()

    conn2 = sqlite3.connect("trainers.db")
    cursor2 = conn2.cursor()
    cursor2.execute("DELETE FROM admins WHERE user_id NOT IN (7124832846, 7753964339)")
    conn2.commit()
    conn2.close()

    await update.message.reply_text("Successfully removed all promoted admins.")


# ════════════════════════════════════ RESET LIMIT COMMAND ════════════════════════════════════

async def resetlimit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Head Admin command: /resetlimit {tg_id}  OR  reply to a user's message with /resetlimit
    Resets ALL cooldowns, limits, and temporary restriction data for the target trainer.
    Does NOT touch Pokémon, inventory, NovaRupees, squads, stats, bonds, or catches.
    """
    admin = update.effective_user

    # ── Access control: Head Admins only ──────────────────────────────────────
    if admin.id not in HEAD_ADMIN_IDS:
        await update.message.reply_text("❌ You are not authorized to use this command.")
        return

    # ── Resolve the target trainer ID ─────────────────────────────────────────
    target_id   = None
    target_name = None
    used_reply  = False

    # Method 1: argument provided  →  /resetlimit 123456789
    if context.args:
        try:
            target_id = int(context.args[0])
        except ValueError:
            await update.message.reply_text(
                "Usage:\n\n/resetlimit {tg_id}\n\nor reply to a user's message with:\n\n/resetlimit"
            )
            return

    # Method 2: replying to a message  →  /resetlimit (no args)
    elif update.message.reply_to_message:
        target_id  = update.message.reply_to_message.from_user.id
        used_reply = True

    else:
        await update.message.reply_text(
            "Usage:\n\n/resetlimit {tg_id}\n\nor reply to a user's message with:\n\n/resetlimit"
        )
        return

    # ── Verify the trainer exists in the DB ───────────────────────────────────
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT trainer_name FROM users WHERE user_id = ?", (target_id,))
    row = cursor.fetchone()

    if not row:
        conn.close()
        await update.message.reply_text("❌ Trainer not found.")
        return

    target_name = row[0] or str(target_id)

    # ── Step 1: Reset all user-level cooldowns / limits in `users` table ──────
    cursor.execute(
        """
        UPDATE users SET
            -- Safari cooldowns & limits
            safari_last_cycle       = '',
            safari_daily_used       = 0,
            -- Camp cooldowns & flags
            camp_pokemon_id         = 0,
            camp_start_time         = 0,
            camp_end_time           = 0,
            camp_cooldown_end       = 0,
            camp_gift_schedule      = '[]',
            camp_gifts_given        = 0,
            last_gift_time          = 0,
            camp_cooldown_notified  = 0,
            -- Battle lock
            active_battle           = 0
        WHERE user_id = ?
        """,
        (target_id,),
    )

    # ── Step 2: If the trainer had a Pokémon in camp, restore it ──────────────
    # Find any pokemon still flagged in_camp = 1 for this trainer and clear it.
    cursor.execute(
        """
        UPDATE user_pokemon
        SET in_camp         = 0,
            camp_start_time = 0,
            camp_end_time   = 0
        WHERE user_id = ? AND in_camp = 1
        """,
        (target_id,),
    )

    conn.commit()
    conn.close()

    # ── Step 3: Build & send the success reply ────────────────────────────────
    now_ts   = datetime.now(timezone.utc)
    now_str  = now_ts.strftime("%Y-%m-%d %H:%M:%S UTC")

    if used_reply:
        success_msg = (
            "✅ Limits reset successfully.\n\n"
            f"Trainer:\n{target_name}\n\n"
            "Reset:\n"
            "• Safari\n"
            "• Camp\n"
            "• Cooldowns\n"
            "• Daily Limits"
        )
    else:
        success_msg = (
            "✅ Limits reset successfully.\n\n"
            f"Trainer ID: {target_id}\n\n"
            "Reset:\n"
            "• Safari\n"
            "• Camp\n"
            "• Cooldowns\n"
            "• Daily Limits"
        )

    await update.message.reply_text(success_msg)

    # ── Step 4: Log the action ────────────────────────────────────────────────
    logger.info(
        "HEAD_ADMIN_RESETLIMIT | Head Admin: %s | Reset limits for: %s | Time: %s",
        admin.id,
        target_id,
        now_str,
    )

# ════════════════════════════════════ END RESET LIMIT COMMAND ════════════════════════════════════


# ══════════════════════════════════════════════════════════════════════════════
# ═══════════════════════════ REDEEM CODE SYSTEM ═══════════════════════════════
# ══════════════════════════════════════════════════════════════════════════════

# ── Canonical stone name lookup ──────────────────────────────────────────────
# Keys are lowercased. Supports: canonical names, "[pokemon] stone", "[pokemon] x/y stone",
# plural forms, and common spelling variants.
STONE_NAME_MAP = {
    # ── Standard evolution stones ────────────────────────────────────────────
    "fire stone": "Fire Stone",
    "water stone": "Water Stone",
    "thunder stone": "Thunder Stone",
    "thunderstone": "Thunder Stone",
    "leaf stone": "Leaf Stone",
    "moon stone": "Moon Stone",
    "moonstone": "Moon Stone",
    "sun stone": "Sun Stone",
    "sunstone": "Sun Stone",
    "shiny stone": "Shiny Stone",
    "dusk stone": "Dusk Stone",
    "dawn stone": "Dawn Stone",
    "ice stone": "Ice Stone",
    "oval stone": "Oval Stone",
    "link cable": "Link Cable",

    # ── Charizardite X ───────────────────────────────────────────────────────
    "charizard x stone": "Charizardite X",
    "charizard x": "Charizardite X",
    "charizardite x": "Charizardite X",
    "charizardite-x": "Charizardite X",

    # ── Charizardite Y ───────────────────────────────────────────────────────
    "charizard y stone": "Charizardite Y",
    "charizard y": "Charizardite Y",
    "charizardite y": "Charizardite Y",
    "charizardite-y": "Charizardite Y",

    # bare "charizard stone" defaults to X (most common)
    "charizard stone": "Charizardite X",
    "charizardite": "Charizardite X",

    # ── Mewtwonite X ─────────────────────────────────────────────────────────
    "mewtwo x stone": "Mewtwonite X",
    "mewtwo x": "Mewtwonite X",
    "mewtwonite x": "Mewtwonite X",
    "mewtwonite-x": "Mewtwonite X",
    "mewtwoite x": "Mewtwonite X",
    "mewtwo stone x": "Mewtwonite X",

    # ── Mewtwonite Y ─────────────────────────────────────────────────────────
    "mewtwo y stone": "Mewtwonite Y",
    "mewtwo y": "Mewtwonite Y",
    "mewtwonite y": "Mewtwonite Y",
    "mewtwonite-y": "Mewtwonite Y",
    "mewtwoite y": "Mewtwonite Y",
    "mewtwo stone y": "Mewtwonite Y",

    # bare "mewtwo stone" defaults to X
    "mewtwo stone": "Mewtwonite X",
    "mewtwonite": "Mewtwonite X",

    # ── Venusaurite ──────────────────────────────────────────────────────────
    "venusaur stone": "Venusaurite",
    "venusaurite": "Venusaurite",

    # ── Blastoisinite ────────────────────────────────────────────────────────
    "blastoise stone": "blastoisite",
    "blastoisinite": "blastoisite",
    "blastoisite": "blastoisite",

    # ── Sceptilite ───────────────────────────────────────────────────────────
    "sceptile stone": "Sceptilite",
    "sceptilite": "Sceptilite",

    # ── Blazikenite ──────────────────────────────────────────────────────────
    "blaziken stone": "Blazikenite",
    "blazikenite": "Blazikenite",

    # ── Swampertite ──────────────────────────────────────────────────────────
    "swampert stone": "Swampertite",
    "swampertite": "Swampertite",

    # ── Gardevoirite ─────────────────────────────────────────────────────────
    "gardevoir stone": "Gardevoirite",
    "gardevoirite": "Gardevoirite",

    # ── Sableye / Sablenite ───────────────────────────────────────────────────
    "sableye stone": "Sablenite",
    "sablenite": "Sablenite",

    # ── Mawilite ─────────────────────────────────────────────────────────────
    "mawile stone": "Mawilite",
    "mawilite": "Mawilite",

    # ── Aggronite ────────────────────────────────────────────────────────────
    "aggron stone": "Aggronite",
    "aggronite": "Aggronite",

    # ── Medichamite ──────────────────────────────────────────────────────────
    "medicham stone": "Medichamite",
    "medichamite": "Medichamite",

    # ── Manectite ────────────────────────────────────────────────────────────
    "manectric stone": "Manectite",
    "manectric": "Manectite",
    "manectite": "Manectite",

    # ── Sharpedonite ─────────────────────────────────────────────────────────
    "sharpedo stone": "Sharpedonite",
    "sharpedonite": "Sharpedonite",

    # ── Cameruptite ──────────────────────────────────────────────────────────
    "camerupt stone": "Cameruptite",
    "cameruptite": "Cameruptite",

    # ── Altarianite ──────────────────────────────────────────────────────────
    "altaria stone": "Altarianite",
    "altarianite": "Altarianite",

    # ── Banettite ────────────────────────────────────────────────────────────
    "banette stone": "Banettite",
    "banettite": "Banettite",

    # ── Absolite ─────────────────────────────────────────────────────────────
    "absol stone": "Absolite",
    "absolite": "Absolite",

    # ── Glalitite ────────────────────────────────────────────────────────────
    "glalie stone": "Glalitite",
    "glalitite": "Glalitite",

    # ── Salamencite ──────────────────────────────────────────────────────────
    "salamence stone": "Salamencite",
    "salamencite": "Salamencite",

    # ── Metagrossite ─────────────────────────────────────────────────────────
    "metagross stone": "Metagrossite",
    "metagrossite": "Metagrossite",

    # ── Latiasite ────────────────────────────────────────────────────────────
    "latias stone": "Latiasite",
    "latiasite": "Latiasite",

    # ── Latiosite ────────────────────────────────────────────────────────────
    "latios stone": "Latiosite",
    "latiosite": "Latiosite",

    # ── Lucarionite ──────────────────────────────────────────────────────────
    "lucario stone": "Lucarionite",
    "lucarionite": "Lucarionite",

    # ── Ampharosite ──────────────────────────────────────────────────────────
    "ampharos stone": "Ampharosite",
    "ampharosite": "Ampharosite",

    # ── Scizorite ────────────────────────────────────────────────────────────
    "scizor stone": "Scizorite",
    "scizorite": "Scizorite",

    # ── Heracronite ──────────────────────────────────────────────────────────
    "heracross stone": "Heracronite",
    "heracronite": "Heracronite",

    # ── Houndoominite ────────────────────────────────────────────────────────
    "houndoom stone": "Houndoominite",
    "houndoominite": "Houndoominite",

    # ── Tyranitarite ─────────────────────────────────────────────────────────
    "tyranitar stone": "Tyranitarite",
    "tyranitarite": "Tyranitarite",

    # ── Slowbronite ──────────────────────────────────────────────────────────
    "slowbro stone": "Slowbronite",
    "slowbronite": "Slowbronite",

    # ── Steelixite ───────────────────────────────────────────────────────────
    "steelix stone": "Steelixite",
    "steelixite": "Steelixite",

    # ── Kangaskhanite ────────────────────────────────────────────────────────
    "kangaskhan stone": "Kangaskhanite",
    "kangaskhanite": "Kangaskhanite",

    # ── Pinsirite ────────────────────────────────────────────────────────────
    "pinsir stone": "Pinsirite",
    "pinsirite": "Pinsirite",

    # ── Gyaradosite ──────────────────────────────────────────────────────────
    "gyarados stone": "Gyaradosite",
    "gyaradosite": "Gyaradosite",

    # ── Aerodactylite ────────────────────────────────────────────────────────
    "aerodactyl stone": "Aerodactylite",
    "aerodactylite": "Aerodactylite",

    # ── Alakazite ────────────────────────────────────────────────────────────
    "alakazam stone": "Alakazite",
    "alakazite": "Alakazite",

    # ── Gengarite ────────────────────────────────────────────────────────────
    "gengar stone": "Gengarite",
    "gengarite": "Gengarite",

    # ── Abomasnowite ─────────────────────────────────────────────────────────
    "abomasnow stone": "Abomasite",
    "Abomasite": "Abomasite",

    # ── Lopunnite ────────────────────────────────────────────────────────────
    "lopunny stone": "Lopunnite",
    "lopunnite": "Lopunnite",

    # ── Galladite ────────────────────────────────────────────────────────────
    "gallade stone": "Galladite",
    "galladite": "Galladite",

    # ── Garchompite ──────────────────────────────────────────────────────────
    "garchomp stone": "Garchompite",
    "garchompite": "Garchompite",

    # ── Diancite ─────────────────────────────────────────────────────────────
    "diancie stone": "Diancite",
    "diancite": "Diancite",

    # ── Pidgeotite ───────────────────────────────────────────────────────────
    "pidgeot stone": "Pidgeotite",
    "pidgeotite": "Pidgeotite",

    # ── Beedrillite ──────────────────────────────────────────────────────────
    "beedrill stone": "Beedrillite",
    "beedrillite": "Beedrillite",

    # ── Audinite ─────────────────────────────────────────────────────────────
    "audino stone": "Audinite",
    "audinite": "Audinite",
}

# ── Ball emoji display map ────────────────────────────────────────────────────
BALL_EMOJIS = {
    "regular": "", "great": "", "ultra": "",
    "repeat": "", "nest": "", "dusk": "",
    "master": ""
}

BALL_DISPLAY = {
    "regular": "Regular Balls", "great": "Great Balls", "ultra": "Ultra Balls",
    "repeat": "Repeat Balls", "nest": "Nest Balls", "dusk": "Dusk Balls",
    "master": "Master Ball"
}

HEAD_ADMIN_IDS = [7124832846, 7753964339]


def generate_random_code() -> str:
    """Generates a random 7-char uppercase alphanumeric code."""
    chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    return "".join(random.choices(chars, k=7))


def _normalize_stone_input(raw: str) -> str:
    """
    Normalises a raw item string for lookup in STONE_NAME_MAP.

    Handles:
    - Leading/trailing whitespace
    - Plural "stones" → "stone"
    - "X" / "Y" suffix reordering so both
        "charizard y stone" AND "charizard stone y" resolve correctly
    - Collapsed internal whitespace
    """
    import re
    s = raw.strip().lower()
    # Collapse multiple spaces
    s = re.sub(r"\s+", " ", s)
    # "X stones" / "Y stones" → strip trailing plural 's'
    # e.g. "sceptile stones" → "sceptile stone"
    s = re.sub(r"\bstones\b", "stone", s)
    # Handle "charizard stone y" → "charizard y stone"  (variant ordering)
    m = re.match(r"^(.+?)\s+stone\s+([xy])$", s)
    if m:
        s = f"{m.group(1)} {m.group(2)} stone"
    return s


def parse_gencode_text(full_text: str) -> dict:
    """
    Parses the body of a /gencode command (everything after the command line).

    Returns a dict:
        {
            "mode": "fix" | "random",
            "rewards": {"novarupees": int, "balls": {type: qty}, "stones": {canonical_name: qty}},
            "limit": int | None,
            "custom_code": str | None,
            "error": str | None
        }
    """
    result = {
        "mode": None,
        "rewards": {"novarupees": 0, "balls": {}, "stones": {}},
        "limit": None,
        "custom_code": None,
        "error": None,
    }

    lines = [ln.strip() for ln in full_text.strip().splitlines() if ln.strip()]
    if not lines:
        result["error"] = "❌ Empty command body."
        return result

    # First line is mode
    mode_line = lines[0].lower()
    if mode_line == "fix":
        result["mode"] = "fix"
    elif mode_line == "random":
        result["mode"] = "random"
    else:
        result["error"] = "❌ First line must be `Fix` or `Random`."
        return result

    for line in lines[1:]:
        line_lower = line.lower()

        # Limit line: "Limit 15"
        if line_lower.startswith("limit"):
            parts = line_lower.split()
            if len(parts) >= 2 and parts[1].isdigit():
                val = int(parts[1])
                if val <= 0:
                    result["error"] = "❌ Limit must be a positive number."
                    return result
                result["limit"] = val
            else:
                result["error"] = "❌ Invalid Limit format. Use: Limit <number>"
                return result
            continue

        # Custom code line: "code: STARTER"
        if line_lower.startswith("code:"):
            code_val = line.split(":", 1)[1].strip().upper()
            if not code_val or not code_val.isalnum():
                result["error"] = "❌ Invalid code format. Code must be alphanumeric."
                return result
            result["custom_code"] = code_val
            continue

        # Reward lines: "<qty> <item>"
        import re
        m = re.match(r"^(\d+)\s+(.+)$", line_lower)
        if m:
            qty = int(m.group(1))
            item_raw = m.group(2).strip()

            if qty <= 0:
                result["error"] = f"❌ Invalid quantity for '{item_raw}'. Must be positive."
                return result

            # Check NovaRupees
            if "novarupee" in item_raw:
                result["rewards"]["novarupees"] += qty
                continue

            # Normalize "master ball" / "master balls" to the ITEM_DB_COLS key "master"
            if item_raw in ("master ball", "master balls"):
                item_raw = "master"

            # Check if it's a ball type
            if item_raw in ITEM_DB_COLS:
                result["rewards"]["balls"][item_raw] = result["rewards"]["balls"].get(item_raw, 0) + qty
                continue

            # Check if it's a stone (supports multi-word, X/Y variants, plurals)
            normalized_stone = _normalize_stone_input(item_raw)
            canonical = STONE_NAME_MAP.get(normalized_stone)
            # Fallback: also try the raw value in case it was already canonical
            if not canonical:
                canonical = STONE_NAME_MAP.get(item_raw)
            if canonical:
                result["rewards"]["stones"][canonical] = result["rewards"]["stones"].get(canonical, 0) + qty
                continue

            # Unknown item — skip silently (flexible parser)
            logger.warning(f"gencode parser: unrecognized item '{item_raw}' — skipping")
            continue

    # Validation
    if not any([
        result["rewards"]["novarupees"],
        result["rewards"]["balls"],
        result["rewards"]["stones"],
    ]):
        result["error"] = "❌ No valid rewards found. Add balls, stones, or NovaRupees."
        return result

    if result["mode"] == "fix" and not result["custom_code"]:
        result["error"] = "❌ Fix mode requires a `code: <CODE>` line."
        return result

    return result


def build_gencode_success_msg(code: str, rewards: dict, limit) -> str:
    """Builds the HTML success message after a code is created."""
    lines = [f"Redeem code created: <code>{code}</code>\n"]
    if rewards["novarupees"]:
        lines.append(f"NovaRupees: <b>{rewards['novarupees']:,}</b>")
    for ball_type, qty in rewards["balls"].items():
        lines.append(f"Ball: <b>{qty}x {BALL_DISPLAY.get(ball_type, ball_type.capitalize())}</b>")
    for stone_name, qty in rewards["stones"].items():
        stone_str = stone_name + (f" x{qty}" if qty > 1 else "")
        lines.append(f"Stone: <b>{stone_str}</b>")
    lines.append(f"Limit: <b>{limit if limit else 'Unlimited'}</b>")
    return "\n".join(lines)


def build_redeem_success_msg(code: str, rewards: dict) -> str:
    """Builds the reward delivery message shown to the trainer."""
    lines = ["🎉 Redeem Successful!\n", f"Code: {code}\n"]
    if rewards["novarupees"]:
        lines.append(f"💰 +{rewards['novarupees']:,} NovaRupees")
    for ball_type, qty in rewards["balls"].items():
        emoji = BALL_EMOJIS.get(ball_type, "🎯")
        lines.append(f"{emoji} +{qty} {BALL_DISPLAY.get(ball_type, ball_type.capitalize())}")
    for stone_name, qty in rewards["stones"].items():
        lines.append(f"🪨 +{qty} {stone_name}")
    return "\n".join(lines)


async def gencode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Head-admin-only command to create a redeem code."""
    user = update.effective_user

    if user.id not in HEAD_ADMIN_IDS:
        # Silent — don't reveal the command exists to non-head-admins
        return

    # The full message text includes "/gencode\n..." — strip the first line
    full_text = update.message.text or ""
    # Remove the command line itself
    body = "\n".join(full_text.splitlines()[1:]).strip()

    if not body:
        await update.message.reply_text(
            "Usage:\n/gencode\nFix or Random\n10 great\n5000 NovaRupees\nLimit 10\ncode: MYCODE  ← (Fix only)"
        )
        return

    parsed = parse_gencode_text(body)

    if parsed["error"]:
        await update.message.reply_text(parsed["error"])
        return

    mode = parsed["mode"]
    rewards = parsed["rewards"]
    limit = parsed["limit"]

    # Determine the code
    overwrite_existing = False  # whether to UPDATE instead of INSERT
    if mode == "fix":
        code = parsed["custom_code"]
        # Allow reuse only if the existing code's limit is exhausted
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute("SELECT usage_count, usage_limit FROM redeem_codes WHERE code = ?", (code,))
        existing = cursor.fetchone()
        conn.close()
        if existing:
            usage_count, usage_limit = existing
            if usage_limit is None or usage_count < usage_limit:
                await update.message.reply_text(
                    f"❌ Code <code>{code}</code> already exists and is still active. Choose a different code.",
                    parse_mode="HTML"
                )
                return
            overwrite_existing = True  # limit reached — safe to overwrite
    else:
        # Generate random code; reuse one whose limit is exhausted, otherwise find a fresh one
        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        code = None
        for _ in range(20):  # retry up to 20 times
            candidate = generate_random_code()
            cursor.execute("SELECT usage_count, usage_limit FROM redeem_codes WHERE code = ?", (candidate,))
            row = cursor.fetchone()
            if not row:
                code = candidate  # brand-new code
                break
            usage_count, usage_limit = row
            if usage_limit is not None and usage_count >= usage_limit:
                code = candidate  # limit exhausted — safe to reuse
                overwrite_existing = True
                break
            # Code exists and still active — try another candidate
        conn.close()
        if code is None:
            await update.message.reply_text("❌ Failed to generate a unique code. Please try again.")
            return

    # Save to DB
    rewards_json = json.dumps(rewards)
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    if overwrite_existing:
        cursor.execute(
            "UPDATE redeem_codes SET rewards = ?, usage_count = 0, usage_limit = ?, created_by = ?, created_at = ? WHERE code = ?",
            (rewards_json, limit, user.id, int(time.time()), code)
        )
    else:
        cursor.execute(
            "INSERT INTO redeem_codes (code, rewards, usage_count, usage_limit, created_by, created_at) VALUES (?, ?, 0, ?, ?, ?)",
            (code, rewards_json, limit, user.id, int(time.time()))
        )
    conn.commit()
    conn.close()

    msg = build_gencode_success_msg(code, rewards, limit)
    await update.message.reply_text(msg, parse_mode="HTML")


async def redeem_code(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Trainer command: /redeem <CODE>"""
    user = update.effective_user

    # Must be registered
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT trainer_name FROM users WHERE user_id = ?", (user.id,))
    row = cursor.fetchone()
    conn.close()

    if not row:
        await update.message.reply_text("You haven't registered yet! Type /start to begin your journey.")
        return

    if not context.args:
        await update.message.reply_text("Usage: /redeem <code>\nExample: /redeem STARTER")
        return

    code_input = context.args[0].strip().upper()

    # Validate format
    if not code_input.isalnum():
        await update.message.reply_text("❌ Invalid code format.")
        return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()

    # Look up code
    cursor.execute(
        "SELECT rewards, usage_count, usage_limit FROM redeem_codes WHERE code = ?",
        (code_input,)
    )
    code_row = cursor.fetchone()

    if not code_row:
        conn.close()
        await update.message.reply_text("❌ Invalid redeem code.")
        return

    rewards_json, usage_count, usage_limit = code_row
    rewards = json.loads(rewards_json)

    # Check usage limit
    if usage_limit is not None and usage_count >= usage_limit:
        conn.close()
        await update.message.reply_text("❌ This redeem code has reached its usage limit.")
        return

    # Check duplicate claim
    cursor.execute(
        "SELECT 1 FROM redeem_claims WHERE user_id = ? AND code = ?",
        (user.id, code_input)
    )
    if cursor.fetchone():
        conn.close()
        await update.message.reply_text("❌ You already redeemed this code.")
        return

    # ── Deliver rewards ──────────────────────────────────────────────────────

    # NovaRupees
    if rewards.get("novarupees", 0) > 0:
        cursor.execute(
            "UPDATE users SET nova_rupee = nova_rupee + ? WHERE user_id = ?",
            (rewards["novarupees"], user.id)
        )

    # Balls
    for ball_type, qty in rewards.get("balls", {}).items():
        db_col = ITEM_DB_COLS.get(ball_type)
        if db_col and qty > 0:
            cursor.execute(
                f"UPDATE users SET {db_col} = {db_col} + ? WHERE user_id = ?",
                (qty, user.id)
            )

    # Stones
    for stone_name, qty in rewards.get("stones", {}).items():
        if qty > 0:
            cursor.execute(
                """
                INSERT INTO user_stones (user_id, stone_name, quantity)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, stone_name) DO UPDATE SET quantity = quantity + excluded.quantity
                """,
                (user.id, stone_name, qty)
            )

    # Record claim and increment usage
    cursor.execute(
        "INSERT INTO redeem_claims (user_id, code) VALUES (?, ?)",
        (user.id, code_input)
    )
    cursor.execute(
        "UPDATE redeem_codes SET usage_count = usage_count + 1 WHERE code = ?",
        (code_input,)
    )

    conn.commit()
    conn.close()

    msg = build_redeem_success_msg(code_input, rewards)
    await update.message.reply_text(msg)


async def list_codes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Hidden head-admin-only command: /codes — lists all generated redeem codes."""
    user = update.effective_user

    # Silently ignore anyone who is not a head admin
    if user.id not in HEAD_ADMIN_IDS:
        return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        "SELECT code, usage_count, usage_limit, rewards, created_at FROM redeem_codes ORDER BY created_at DESC"
    )
    rows = cursor.fetchall()
    conn.close()

    if not rows:
        await update.message.reply_text("📋 No redeem codes found.")
        return

    lines = ["📋 <b>All Redeem Codes</b>\n"]
    for code, usage_count, usage_limit, rewards_json, created_at in rows:
        # Usage display
        if usage_limit is None:
            usage_str = f"{usage_count}/∞"
            status = "🟢 Active"
        elif usage_count >= usage_limit:
            usage_str = f"{usage_count}/{usage_limit}"
            status = "🔴 Exhausted"
        else:
            usage_str = f"{usage_count}/{usage_limit}"
            status = "🟢 Active"

        # Created date
        try:
            dt = datetime.fromtimestamp(created_at, tz=timezone.utc).strftime("%Y-%m-%d")
        except Exception:
            dt = "N/A"

        # Rewards summary
        try:
            rewards = json.loads(rewards_json)
            reward_parts = []
            if rewards.get("novarupees", 0):
                reward_parts.append(f"{rewards['novarupees']:,} NR")
            for ball_type, qty in rewards.get("balls", {}).items():
                reward_parts.append(f"{qty}x {BALL_DISPLAY.get(ball_type, ball_type)}")
            for stone_name, qty in rewards.get("stones", {}).items():
                reward_parts.append(f"{qty}x {stone_name}")
            rewards_str = ", ".join(reward_parts) if reward_parts else "—"
        except Exception:
            rewards_str = "—"

        lines.append(
            f"<code>{code}</code> | {status}\n"
            f"  Used: {usage_str} | Date: {dt}\n"
            f"  Rewards: {rewards_str}"
        )

    # Telegram message limit guard: split into chunks if needed
    full_text = "\n\n".join(lines)
    CHUNK_SIZE = 4000
    for i in range(0, len(full_text), CHUNK_SIZE):
        await update.message.reply_text(full_text[i:i + CHUNK_SIZE], parse_mode="HTML")


async def rmcode(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Hidden head-admin-only command: /rmcode <CODE> — forcefully expires an active code."""
    user = update.effective_user

    # Silently ignore anyone who is not a head admin
    if user.id not in HEAD_ADMIN_IDS:
        return

    if not context.args:
        await update.message.reply_text("Usage: /rmcode <CODE>\nExample: /rmcode STARTER7")
        return

    code_input = context.args[0].strip().upper()

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        "SELECT usage_count, usage_limit FROM redeem_codes WHERE code = ?",
        (code_input,)
    )
    row = cursor.fetchone()

    if not row:
        conn.close()
        await update.message.reply_text(f"❌ Code <code>{code_input}</code> does not exist.", parse_mode="HTML")
        return

    usage_count, usage_limit = row

    # Only allow expiring codes that are still active:
    #   - Infinite limit (usage_limit IS NULL), OR
    #   - Limit not yet reached (usage_count < usage_limit)
    if usage_limit is not None and usage_count >= usage_limit:
        conn.close()
        await update.message.reply_text(
            f"⚠️ Code <code>{code_input}</code> is already exhausted (used {usage_count}/{usage_limit}).\n"
            f"It cannot be expired again.",
            parse_mode="HTML"
        )
        return

    # Expire the code by setting usage_limit = usage_count
    # This makes usage_count >= usage_limit, so the code is immediately unusable
    # while preserving the claims history intact
    new_limit = usage_count if usage_count > 0 else 0
    cursor.execute(
        "UPDATE redeem_codes SET usage_limit = ? WHERE code = ?",
        (new_limit, code_input)
    )
    conn.commit()
    conn.close()

    limit_label = "∞ (infinite)" if usage_limit is None else str(usage_limit)
    await update.message.reply_text(
        f"✅ Code <code>{code_input}</code> has been expired.\n"
        f"Previous limit: <b>{limit_label}</b> | Times used: <b>{usage_count}</b>\n"
        f"The code can no longer be redeemed.",
        parse_mode="HTML"
    )


# ════════════════════════════════════ NOVAPOKE COLLECTION SYSTEM ════════════════════════════════════

SORT_OPTIONS = {
    1: ("name", "Name"),
    2: ("caught_at", "Time"),
    3: ("level", "Level"),
    4: ("nature", "Nature"),
    5: ("types", "Types"),
    6: ("total_ivs", "Total IVs"),
    7: ("total_evs", "Total EVs"),
    8: ("id", "Poke ID"),
    9: ("iv_hp", "IV - HP"),
    10: ("iv_atk", "IV - Attack"),
    11: ("iv_def", "IV - Defense"),
    12: ("iv_spa", "IV - Sp. Attack"),
    13: ("iv_spd", "IV - Sp. Defense"),
    14: ("iv_spe", "IV - Speed"),
    15: ("ev_hp", "EV - HP"),
    16: ("ev_atk", "EV - Attack"),
    17: ("ev_def", "EV - Defense"),
    18: ("ev_spa", "EV - Sp. Attack"),
    19: ("ev_spd", "EV - Sp. Defense"),
    20: ("ev_spe", "EV - Speed"),
}

DISPLAY_OPTIONS = {
    1: ("none", "None"),
    2: ("level", "Level"),
    3: ("nature", "Nature"),
    4: ("types", "Types"),
    5: ("total_ivs", "Total IVs"),
    6: ("total_evs", "Total EVs"),
    7: ("type_symbol", "Type Symbol"),
    8: ("iv_hp", "IV - HP"),
    9: ("iv_atk", "IV - Attack"),
    10: ("iv_def", "IV - Defense"),
    11: ("iv_spa", "IV - Sp. Attack"),
    12: ("iv_spd", "IV - Sp. Defense"),
    13: ("iv_spe", "IV - Speed"),
    14: ("ev_hp", "EV - HP"),
    15: ("ev_atk", "EV - Attack"),
    16: ("ev_def", "EV - Defense"),
    17: ("ev_spa", "EV - Sp. Attack"),
    18: ("ev_spd", "EV - Sp. Defense"),
    19: ("ev_spe", "EV - Speed"),
    20: ("stat_hp", "HP points"),
    21: ("stat_atk", "Attack points"),
    22: ("stat_def", "Defense points"),
    23: ("stat_spa", "Sp. Attack points"),
    24: ("stat_spd", "Sp. Defense points"),
    25: ("stat_spe", "Speed points"),
    26: ("total_stats", "Total stats points"),
}

SORT_MODE_LABELS = {v[0]: v[1] for v in SORT_OPTIONS.values()}
DISPLAY_MODE_LABELS = {v[0]: v[1] for v in DISPLAY_OPTIONS.values()}

NOVAPOKE_PAGE_SIZE = 20


def get_user_settings(user_id: int) -> dict:
    """Fetches user settings or returns defaults."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        "SELECT sort_mode, sort_order, display_mode, show_numbering FROM user_settings WHERE user_id = ?",
        (user_id,)
    )
    row = cursor.fetchone()
    conn.close()
    if row:
        return {"sort_mode": row[0], "sort_order": row[1], "display_mode": row[2], "show_numbering": bool(row[3])}
    return {"sort_mode": "level", "sort_order": "desc", "display_mode": "nature", "show_numbering": True}


def save_user_settings(user_id: int, **kwargs):
    """Saves user settings fields."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        "INSERT OR IGNORE INTO user_settings (user_id) VALUES (?)", (user_id,)
    )
    for key, val in kwargs.items():
        cursor.execute(f"UPDATE user_settings SET {key} = ? WHERE user_id = ?", (val, user_id))
    conn.commit()
    conn.close()


def get_sort_sql_key(sort_mode: str) -> str:
    """Returns the SQL column or expression for sorting."""
    computed = {
        "total_ivs": "(iv_hp + iv_atk + iv_def + iv_spa + iv_spd + iv_spe)",
        "total_evs": "(ev_hp + ev_atk + ev_def + ev_spa + ev_spd + ev_spe)",
        "types": "pokemon_id",  # approximate by api id / name
    }
    return computed.get(sort_mode, sort_mode)


def get_user_pokemon_page(user_id: int, page: int, settings: dict) -> tuple:
    """Returns (pokemon_list, total_count) for a page. Each row is a full user_pokemon row."""
    sort_mode = settings["sort_mode"]
    sort_order = settings["sort_order"].upper()
    if sort_order not in ("ASC", "DESC"):
        sort_order = "DESC"

    sort_key = get_sort_sql_key(sort_mode)
    offset = (page - 1) * NOVAPOKE_PAGE_SIZE

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM user_pokemon WHERE user_id = ?", (user_id,))
    total = cursor.fetchone()[0]

    cursor.execute(
        f"""SELECT id, pokemon_id, pokemon_name, level, nature,
            iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe,
            ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe,
            caught_at
            FROM user_pokemon WHERE user_id = ?
            ORDER BY {sort_key} {sort_order}
            LIMIT ? OFFSET ?""",
        (user_id, NOVAPOKE_PAGE_SIZE, offset)
    )
    rows = cursor.fetchall()
    conn.close()
    return rows, total


def calculate_stat(base, iv, ev, level, nature_mult=1.0, is_hp=False) -> int:
    """Gen 3+ stat formula."""
    if is_hp:
        return int(((2 * base + iv + ev // 4) * level) / 100) + level + 10
    return int((int(((2 * base + iv + ev // 4) * level) / 100) + 5) * nature_mult)


def get_display_value(row: tuple, display_mode: str) -> str:
    """Formats the display value for a Pokémon row based on display mode."""
    # row: (id, pokemon_id, pokemon_name, level, nature, iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe,
    #        ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe, caught_at)
    _, poke_api_id, poke_name, level, nature, \
        iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe, \
        ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe, caught_at = row

    if display_mode == "none":
        return ""
    elif display_mode == "level":
        return f"Lv. {level}"
    elif display_mode == "nature":
        return nature or "—"
    elif display_mode == "types":
        # We don't have type in DB; show pokemon_id as proxy label
        return poke_api_id.replace("-", "/").title() if "-" in poke_api_id else poke_api_id.title()
    elif display_mode == "type_symbol":
        # Can't do live API calls here; show placeholder
        return "🔘"
    elif display_mode == "total_ivs":
        total = iv_hp + iv_atk + iv_def + iv_spa + iv_spd + iv_spe
        return str(total)
    elif display_mode == "total_evs":
        return str(ev_hp + ev_atk + ev_def + ev_spa + ev_spd + ev_spe)
    elif display_mode == "iv_hp":
        return f"HP {iv_hp}"
    elif display_mode == "iv_atk":
        return f"Atk {iv_atk}"
    elif display_mode == "iv_def":
        return f"Def {iv_def}"
    elif display_mode == "iv_spa":
        return f"SpA {iv_spa}"
    elif display_mode == "iv_spd":
        return f"SpD {iv_spd}"
    elif display_mode == "iv_spe":
        return f"Spe {iv_spe}"
    elif display_mode == "ev_hp":
        return f"HP {ev_hp}"
    elif display_mode == "ev_atk":
        return f"Atk {ev_atk}"
    elif display_mode == "ev_def":
        return f"Def {ev_def}"
    elif display_mode == "ev_spa":
        return f"SpA {ev_spa}"
    elif display_mode == "ev_spd":
        return f"SpD {ev_spd}"
    elif display_mode == "ev_spe":
        return f"Spe {ev_spe}"
    elif display_mode in ("stat_hp", "stat_atk", "stat_def", "stat_spa", "stat_spd", "stat_spe", "total_stats"):
        # Basic stat estimate (base stats unknown without API, use level as rough scale)
        if display_mode == "stat_hp":
            return f"HP ~{level * 2 + iv_hp}"
        elif display_mode == "stat_atk":
            return f"Atk ~{level * 2 + iv_atk}"
        elif display_mode == "stat_def":
            return f"Def ~{level * 2 + iv_def}"
        elif display_mode == "stat_spa":
            return f"SpA ~{level * 2 + iv_spa}"
        elif display_mode == "stat_spd":
            return f"SpD ~{level * 2 + iv_spd}"
        elif display_mode == "stat_spe":
            return f"Spe ~{level * 2 + iv_spe}"
        elif display_mode == "total_stats":
            total = sum([level * 2 + iv for iv in [iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe]])
            return f"~{total}"
    return ""


def format_pokemon_display(rows: list, settings: dict, page: int, total: int) -> str:
    """Formats the full Pokémon list message."""
    display_mode = settings["display_mode"]
    show_numbering = settings["show_numbering"]
    sort_mode = settings["sort_mode"]
    sort_order = settings["sort_order"]
    total_pages = math.ceil(total / NOVAPOKE_PAGE_SIZE)
    offset = (page - 1) * NOVAPOKE_PAGE_SIZE

    sort_label = SORT_MODE_LABELS.get(sort_mode, sort_mode.title())
    sort_arrow = "▼" if sort_order == "desc" else "▲"
    display_label = DISPLAY_MODE_LABELS.get(display_mode, display_mode.title())

    lines = ["<b>Your Pokémons:</b>\n"]
    for i, row in enumerate(rows):
        poke_name = row[2]
        val = get_display_value(row, display_mode)
        num = offset + i + 1

        if display_mode == "none":
            entry = f"<b>{_camp_name(row[0], poke_name)}</b>"
        else:
            entry = f"<b>{_camp_name(row[0], poke_name)}</b> - {val}"

        if show_numbering:
            lines.append(f"{num}. {entry}")
        else:
            lines.append(entry)

    footer = (
        f"\n<b>Total:</b> {total} | <b>Page:</b> {page}/{total_pages} "
        f"<b>Sort:</b> {sort_label} {sort_arrow} | <b>Display:</b> {display_label}"
    )
    lines.append(footer)
    return "\n".join(lines)


def build_novapoke_keyboard(page: int, total: int, owner_id: int = 0) -> InlineKeyboardMarkup:
    """Builds pagination keyboard for /novapoke. owner_id is embedded for ownership validation."""
    total_pages = math.ceil(total / NOVAPOKE_PAGE_SIZE) if total > 0 else 1
    page = max(1, min(page, total_pages))
    oid = owner_id  # embed in every callback

    row1 = []
    if page > 1:
        row1.append(InlineKeyboardButton("⬅️", callback_data=f"novapoke:{page - 1}:{oid}"))
    row1.append(InlineKeyboardButton(f"{page}/{total_pages}", callback_data=f"novapoke:noop:{oid}"))
    if page < total_pages:
        row1.append(InlineKeyboardButton("➡️", callback_data=f"novapoke:{page + 1}:{oid}"))

    row2 = []
    if total_pages > 5:
        if page > 5:
            row2.append(InlineKeyboardButton("⏪ 5", callback_data=f"novapoke:{page - 5}:{oid}"))
        row2.append(InlineKeyboardButton("5 ⏩", callback_data=f"novapoke:{min(page + 5, total_pages)}:{oid}"))
    if total_pages > 10:
        row2.append(InlineKeyboardButton("10 ⏭️", callback_data=f"novapoke:{min(page + 10, total_pages)}:{oid}"))

    keyboard = [row1]
    if row2:
        keyboard.append(row2)
    return InlineKeyboardMarkup(keyboard)


async def novapoke(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows all caught Pokémon with advanced pagination."""
    user = update.effective_user
    if not is_registered(user.id):
        await update.message.reply_text("❌ You need to register first. Use /start")
        return

    settings = get_user_settings(user.id)
    page = 1
    rows, total = get_user_pokemon_page(user.id, page, settings)

    if total == 0:
        await update.message.reply_text("You haven't caught any Pokémon yet!")
        return

    text = format_pokemon_display(rows, settings, page, total)
    keyboard = build_novapoke_keyboard(page, total, owner_id=user.id)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


async def novapoke_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles novapoke pagination callbacks."""
    query = update.callback_query
    user = query.from_user
    data = query.data  # novapoke:PAGE:OWNER_ID

    parts = data.split(":")

    # ── Ownership guard ──────────────────────────────────────────────────────
    # Format: novapoke:{page|noop}:{owner_id}
    if len(parts) >= 3:
        try:
            owner_id = int(parts[2])
            if not await validate_owner(query, owner_id):
                return
        except (ValueError, IndexError):
            await query.answer("This menu belongs to another trainer.", show_alert=True)
            return
    else:
        # Old-format callback without owner_id — deny
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return
    # ─────────────────────────────────────────────────────────────────────────

    if parts[1] == "noop":
        await query.answer()
        return

    if len(parts) < 2:
        await query.answer("❌ Invalid action.", show_alert=True)
        return

    try:
        page = int(parts[1])
    except ValueError:
        await query.answer("❌ Invalid page.", show_alert=True)
        return

    if page < 1:
        await query.answer("You're already on the first page.", show_alert=True)
        return

    settings = get_user_settings(user.id)
    rows, total = get_user_pokemon_page(user.id, page, settings)
    total_pages = math.ceil(total / NOVAPOKE_PAGE_SIZE) if total > 0 else 1

    if page > total_pages:
        await query.answer("You're already on the last page.", show_alert=True)
        return

    text = format_pokemon_display(rows, settings, page, total)
    keyboard = build_novapoke_keyboard(page, total, owner_id=user.id)

    try:
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    except Exception:
        pass
    await query.answer()


def build_sort_keyboard(settings: dict, owner_id: int = 0) -> InlineKeyboardMarkup:
    """Builds the /sort command keyboard."""
    order_label = "Descending" if settings["sort_order"] == "desc" else "Ascending"
    rows = []
    items = list(SORT_OPTIONS.items())
    for i in range(0, len(items), 5):
        chunk = items[i:i + 5]
        rows.append([InlineKeyboardButton(str(k), callback_data=f"sort:set:{k}:{owner_id}") for k, _ in chunk])
    rows.append([InlineKeyboardButton(order_label, callback_data=f"sort:order:toggle:{owner_id}")])
    return InlineKeyboardMarkup(rows)


def build_sort_text(settings: dict) -> str:
    lines = ["<b>How would you like to sort Pokémon?</b>\n"]
    for k, (_, label) in SORT_OPTIONS.items():
        lines.append(f"{k}. {label}")
    sort_label = SORT_MODE_LABELS.get(settings["sort_mode"], settings["sort_mode"].title())
    order_label = "Descending" if settings["sort_order"] == "desc" else "Ascending"
    lines.append(f"\n<b>Currently Sort:</b> {sort_label} <b>Ordered by:</b> {order_label}")
    return "\n".join(lines)


async def sort_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows sort options for /novapoke."""
    user = update.effective_user
    if not is_registered(user.id):
        await update.message.reply_text("❌ You need to register first. Use /start")
        return
    settings = get_user_settings(user.id)
    text = build_sort_text(settings)
    keyboard = build_sort_keyboard(settings, owner_id=user.id)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


async def sort_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles /sort button callbacks."""
    query = update.callback_query
    user = query.from_user
    data = query.data  # sort:set:N:OWNER_ID or sort:order:toggle:OWNER_ID

    parts = data.split(":")
    # Minimum expected: ["sort", action, value, owner_id]
    if len(parts) < 4:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    # ── Ownership guard ──────────────────────────────────────────────────────
    try:
        owner_id = int(parts[3])
        if not await validate_owner(query, owner_id):
            return
    except (ValueError, IndexError):
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return
    # ─────────────────────────────────────────────────────────────────────────

    action = parts[1]
    settings = get_user_settings(user.id)

    if action == "set":
        try:
            option_id = int(parts[2])
        except ValueError:
            await query.answer("❌ Invalid option.", show_alert=True)
            return
        if option_id not in SORT_OPTIONS:
            await query.answer("❌ Invalid sort option.", show_alert=True)
            return
        sort_mode = SORT_OPTIONS[option_id][0]
        save_user_settings(user.id, sort_mode=sort_mode)
        settings["sort_mode"] = sort_mode

    elif action == "order":
        new_order = "asc" if settings["sort_order"] == "desc" else "desc"
        save_user_settings(user.id, sort_order=new_order)
        settings["sort_order"] = new_order

    text = build_sort_text(settings)
    keyboard = build_sort_keyboard(settings, owner_id=user.id)
    try:
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    except Exception:
        pass
    await query.answer()


def build_display_keyboard(settings: dict, owner_id: int = 0) -> InlineKeyboardMarkup:
    """Builds the /display command keyboard."""
    numbering_label = "Numbering: Yes" if settings["show_numbering"] else "Numbering: No"
    rows = []
    items = list(DISPLAY_OPTIONS.items())
    for i in range(0, len(items), 5):
        chunk = items[i:i + 5]
        rows.append([InlineKeyboardButton(str(k), callback_data=f"display:set:{k}:{owner_id}") for k, _ in chunk])
    rows.append([InlineKeyboardButton(numbering_label, callback_data=f"display:numbering:toggle:{owner_id}")])
    return InlineKeyboardMarkup(rows)


def build_display_text(settings: dict) -> str:
    lines = ["<b>Which Pokémon detail would you like to display?</b>\n"]
    for k, (_, label) in DISPLAY_OPTIONS.items():
        lines.append(f"{k}. {label}")
    display_label = DISPLAY_MODE_LABELS.get(settings["display_mode"], settings["display_mode"].title())
    num_label = "Yes" if settings["show_numbering"] else "No"
    lines.append(f"\n<b>Currently displaying:</b> {display_label} <b>Show Pokémon numbering:</b> {num_label}")
    return "\n".join(lines)


async def display_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows display options for /novapoke."""
    user = update.effective_user
    if not is_registered(user.id):
        await update.message.reply_text("❌ You need to register first. Use /start")
        return
    settings = get_user_settings(user.id)
    text = build_display_text(settings)
    keyboard = build_display_keyboard(settings, owner_id=user.id)
    await update.message.reply_text(text, parse_mode="HTML", reply_markup=keyboard)


async def display_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles /display button callbacks."""
    query = update.callback_query
    user = query.from_user
    data = query.data  # display:set:N:OWNER_ID or display:numbering:toggle:OWNER_ID

    parts = data.split(":")
    # Minimum expected: ["display", action, value, owner_id]
    if len(parts) < 4:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    # ── Ownership guard ──────────────────────────────────────────────────────
    try:
        owner_id = int(parts[3])
        if not await validate_owner(query, owner_id):
            return
    except (ValueError, IndexError):
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return
    # ─────────────────────────────────────────────────────────────────────────

    action = parts[1]
    settings = get_user_settings(user.id)

    if action == "set":
        try:
            option_id = int(parts[2])
        except ValueError:
            await query.answer("❌ Invalid option.", show_alert=True)
            return
        if option_id not in DISPLAY_OPTIONS:
            await query.answer("❌ Invalid display option.", show_alert=True)
            return
        display_mode = DISPLAY_OPTIONS[option_id][0]
        save_user_settings(user.id, display_mode=display_mode)
        settings["display_mode"] = display_mode

    elif action == "numbering":
        new_val = 0 if settings["show_numbering"] else 1
        save_user_settings(user.id, show_numbering=new_val)
        settings["show_numbering"] = bool(new_val)

    text = build_display_text(settings)
    keyboard = build_display_keyboard(settings, owner_id=user.id)
    try:
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    except Exception:
        pass
    await query.answer()


async def setup_commands(application: Application) -> None:
    """Registers bot commands for the Telegram menu."""
    commands = [
        BotCommand("start", "Start the bot"),
        BotCommand("inventory", "Check your inventory"),
        BotCommand("stats", "Check your Pokémon stats"),
        BotCommand("hunt", "Explore through tall grass"),
        BotCommand("safari", "Enter the Safari Zone to hunt rare Pokémon"),
        BotCommand("exit", "Leave the Safari Zone"),
        BotCommand("travel", "Travel to another regions"),
        BotCommand("evolve", "Evolve a Pokémon (Usage: /evolve pokemon)"),
        BotCommand("release", "Release a Pokémon (Usage: /release pokemon_name)"),
        BotCommand("open", "Open hunt menu"),
        BotCommand("close", "Close hunt menu"),
        BotCommand("novastore", "Open the PokeNova market"),
        BotCommand("buy", "Buy an item (Usage: /buy item amount)"),
        BotCommand("sell", "Sell an item (Usage: /sell item amount)"),
        BotCommand("berry", "Use a Berry (Usage: /berry pokemon_name)"),
        BotCommand("vitamin", "Use a Vitamin (Usage: /vitamin pokemon_name)"),
        BotCommand("boost", "Use a Boost (Usage: /boost pokemon_name)"),
        BotCommand("candy", "Use a Rare Candy (Usage: /candy pokemon_name)"),
        BotCommand("give", "Transfer NovaRupee to another user (Reply to them)"),
        BotCommand("mysquad", "Manage your battle squad teams"),
        BotCommand("novapoke", "View your Pokémon collection"),
        BotCommand("sort", "Customize Pokémon sorting"),
        BotCommand("display", "Customize Pokémon display"),
        BotCommand("trade", "Trade a Pokémon (Reply to a trainer's message)"),
        BotCommand("camp", "Send a Pokémon to Camp for 2 days"),
        BotCommand("leavecamp", "Take your Pokémon back from Camp"),
    ]
    await application.bot.set_my_commands(commands)
    
    # Initialize the automated background cleanup job right here
    asyncio.create_task(cleanup_expired_move_prompts(application))
    asyncio.create_task(camp_background_task(application))
    asyncio.create_task(battle_timeout_task(application))

# ════════════════════════════════════ SAFARI ZONE SYSTEM ════════════════════════════════════

def _clear_safari_state(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Ends the active Safari session but preserves the daily-use stamp in the DB.
    The persistent DB record (safari_last_cycle / safari_daily_used) keeps the
    trainer locked out until 05:30 IST the next day regardless of bot restarts.
    Call _clear_safari_state_full() only when you want to wipe the DB record too
    (e.g. a hard admin reset)."""
    for key in ['safari_active', 'safari_region', 'safari_balls', 'safari_hunt_count',
                'safari_encounter', 'safari_in_action_menu',
                'safari_current_encounter_id']:
        context.user_data.pop(key, None)


def _clear_safari_state_full(user_id: int, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Wipes ALL Safari state including the persistent DB daily-use stamp (admin/debug use)."""
    for key in ['safari_active', 'safari_region', 'safari_balls', 'safari_hunt_count',
                'safari_encounter', 'safari_in_action_menu',
                'safari_current_encounter_id']:
        context.user_data.pop(key, None)
    # Also clear the DB record so the trainer can re-enter immediately
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE users SET safari_last_cycle = '', safari_daily_used = 0 WHERE user_id = ?",
        (user_id,)
    )
    conn.commit()
    conn.close()


def _safari_spawn_pokemon(region: str) -> tuple:
    """Returns (pokemon_id, rarity) for a Safari encounter.
    Legendary rate is ~8% — much higher than the normal 1.5%."""
    pool = SAFARI_POKEMON_POOL.get(region, SAFARI_POKEMON_POOL["Kanto"])
    if random.random() < 0.20:
        rarity = "legendary"
        pkmn_id = random.choice(pool["legendary"])
    else:
        rarity = "common"
        pkmn_id = random.choice(pool["common"])
    return pkmn_id, rarity


async def _check_safari_limits(user_id: int, context: ContextTypes.DEFAULT_TYPE, query) -> None:
    """Auto-exits Safari Zone when balls run out or hunt limit is reached."""
    safari_balls = context.user_data.get('safari_balls', 0)
    hunt_count   = context.user_data.get('safari_hunt_count', 0)
    region       = context.user_data.get('safari_region', 'Unknown')

    if safari_balls <= 0:
        _clear_safari_state(context)
        try:
            await query.message.reply_text(
                f"You have run out of Safari Balls and are now exiting the "
                f"<b>{region} Safari Zone</b>.",
                parse_mode="HTML"
            )
        except Exception:
            pass
        return

    if hunt_count >= SAFARI_HUNT_LIMIT:
        _clear_safari_state(context)
        try:
            await query.message.reply_text(
                f"The Safari Game has finished and you were kicked out of the "
                f"<b>{region} Safari Zone</b>.",
                parse_mode="HTML"
            )
        except Exception:
            pass


async def safari_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/safari — Enter the Safari Zone for the trainer's current region."""
    if update.effective_chat.type != "private":
        keyboard = [[InlineKeyboardButton("Open Bot In Private",
                      url="https://t.me/PokeNova_Bot?start=cmd_safari")]]
        await update.message.reply_text(
            "Please open the bot in private chat to continue.",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    user = update.effective_user

    if not is_registered(user.id):
        await update.message.reply_text("You need to register first! Use /start.")
        return

    # Already inside Safari Zone
    if context.user_data.get('safari_active'):
        region = context.user_data.get('safari_region', 'Unknown')
        balls  = context.user_data.get('safari_balls', 0)
        hunts  = context.user_data.get('safari_hunt_count', 0)
        await update.message.reply_text(
            f"You are already inside the <b>{region} Safari Zone</b>!\n\n"
            f"Safari Balls: <b>{balls}</b>\n"
            f"Hunts: <b>{hunts}/{SAFARI_HUNT_LIMIT}</b>\n\n"
            "Use /hunt to find Pokémon, or /exit to leave.",
            parse_mode="HTML"
        )
        return

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT current_region, nova_rupee FROM users WHERE user_id = ?", (user.id,))
    row = cursor.fetchone()
    conn.close()

    if not row:
        await update.message.reply_text("You need to register first! Use /start.")
        return

    region  = row[0] if row[0] else "Kanto"
    balance = row[1] or 0

    keyboard = [[InlineKeyboardButton("Yes, Enter", callback_data=f"safari_enter_{region}_{user.id}")]]

    await update.message.reply_text(
        f"Do you want to enter the <b>{region} Safari Zone</b>?\n\n"
        f"You will receive <b>30 Safari Balls</b>.\n"
        f"Hunt Limit: 200 Hunts\n"
        f"Only Safari Zone Pokémon will appear while hunting!\n"
        f"Use /exit to leave at any time.\n\n"
        f"<b>Entry Fee</b>: {SAFARI_ENTRY_FEE} NovaRupees\n"
        f"Your Balance: {balance} 💴",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def safari_enter_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the [Yes, Enter] button — deducts fee and activates Safari."""
    query = update.callback_query
    user  = query.from_user

    # ── Ownership guard: format is safari_enter_{region}_{owner_id} ──────────
    raw = query.data[len("safari_enter_"):]  # e.g. "Kanto_123456789"
    parts = raw.rsplit("_", 1)
    if len(parts) == 2:
        region = parts[0]
        try:
            owner_id = int(parts[1])
            if not await validate_owner(query, owner_id):
                return
        except ValueError:
            await query.answer("This menu belongs to another trainer.", show_alert=True)
            return
    else:
        # No owner_id embedded — deny
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return
    # ─────────────────────────────────────────────────────────────────────────

    # ── Daily Safari access check (persistent — survives bot restarts) ───────
    if _safari_db_check_used(user.id):
        from datetime import datetime as _dt
        now_ist = _dt.now(IST)
        # Calculate next reset time
        next_reset = now_ist.replace(hour=5, minute=30, second=0, microsecond=0)
        if now_ist >= next_reset:
            next_reset = next_reset + timedelta(days=1)
        time_left = next_reset - now_ist
        hours_left, rem = divmod(int(time_left.total_seconds()), 3600)
        mins_left = rem // 60
        await query.answer(
            f"You already visited the Safari Zone today!\nCome back after the daily reset.\nNext reset: {hours_left}h {mins_left}m",
            show_alert=True
        )
        return
    # ── end daily check ──────────────────────────────────────────────────────

    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT nova_rupee FROM users WHERE user_id = ?", (user.id,))
    row = cursor.fetchone()

    if not row:
        await query.answer("Could not find your trainer data.", show_alert=True)
        conn.close()
        return

    balance = row[0] or 0

    if balance < SAFARI_ENTRY_FEE:
        await query.answer(
            f"Not enough NovaRupees! You need {SAFARI_ENTRY_FEE} 💴.",
            show_alert=True
        )
        conn.close()
        return

    new_balance = balance - SAFARI_ENTRY_FEE
    cursor.execute("UPDATE users SET nova_rupee = ? WHERE user_id = ?", (new_balance, user.id))
    conn.commit()
    conn.close()

    context.user_data['safari_active']       = True
    context.user_data['safari_region']       = region
    context.user_data['safari_balls']        = SAFARI_BALL_COUNT
    context.user_data['safari_hunt_count']   = 0
    context.user_data['safari_encounter']    = None
    # Persistently mark today's Safari visit so it survives bot/VPS restarts
    _safari_db_mark_used(user.id)

    await query.edit_message_text(
        f"You entered the <b>{region} Safari Zone</b>!\n\n"
        f"You received <b>30 Safari Balls</b>.\n"
        f"-{SAFARI_ENTRY_FEE} NovaRupees\n"
        f"(Balance: {new_balance} 💴)\n\n"
        f"Use /hunt to find Pokémon.\n"
        f"Use /exit to leave.",
        parse_mode="HTML"
    )


async def exit_safari(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/exit — Leave the Safari Zone."""
    if update.effective_chat.type != "private":
        return

    if not context.user_data.get('safari_active'):
        await update.message.reply_text("You are not currently in a Safari Zone.")
        return

    region = context.user_data.get('safari_region', 'Unknown')
    _clear_safari_state(context)

    await update.message.reply_text(
        f"You left the <b>{region} Safari Zone</b>.\n"
        "Remaining Safari Balls have been discarded.",
        parse_mode="HTML"
    )


async def _safari_hunt_encounter(user_id: int, region: str,
                                  context: ContextTypes.DEFAULT_TYPE, message) -> None:
    """Spawns a Safari encounter when /hunt is used inside the Safari Zone."""
    safari_balls = context.user_data.get('safari_balls', 0)
    hunt_count   = context.user_data.get('safari_hunt_count', 0)

    pkmn_id, rarity = _safari_spawn_pokemon(region)
    level = random.randint(45, 70) if rarity == "legendary" else random.randint(15, 50)

    sprite_url   = None
    pokemon_name = "Unknown"

    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(f"https://pokeapi.co/api/v2/pokemon/{pkmn_id}") as resp:
                if resp.status == 200:
                    data         = await resp.json()
                    raw_name     = data["name"]
                    pokemon_name = raw_name.capitalize()
                    sprite_url   = data["sprites"]["other"]["official-artwork"]["front_default"]
    except Exception as e:
        logger.error(f"Safari PokeAPI fetch failed: {e}")

    context.user_data['safari_encounter'] = {
        "id":        str(pkmn_id),
        "name":      pokemon_name,
        "level":     level,
        "rarity":    rarity,
        "sprite_url": sprite_url,
        "rocks":     3,
        "baits":     3,
        "catch_mod": 0.0,
        "flee_mod":  0.0,
    }
    context.user_data['safari_hunt_count'] = hunt_count + 1

    # Generate a unique encounter ID and store it as the trainer's active encounter
    encounter_id = uuid.uuid4().hex
    context.user_data['safari_current_encounter_id'] = encounter_id

    caught_indicator = " ☆" if has_caught_species(user_id, pokemon_name) else ""
    caption = (
        f"A wild <b>{pokemon_name}</b> (Lv. {level}) has appeared!{caught_indicator}\n\n"
        f"/hunt limit: <b>{hunt_count + 1}/{SAFARI_HUNT_LIMIT}</b>\n"
        f"Safari Balls remaining: <b>{safari_balls}</b>"
    )

    keyboard = [[InlineKeyboardButton("Catch", callback_data=f"safari_catch_menu_{encounter_id}")]]

    if sprite_url:
        await context.bot.send_photo(
            chat_id=message.chat_id,
            photo=sprite_url,
            caption=caption,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    else:
        await message.reply_text(caption, parse_mode="HTML",
                                 reply_markup=InlineKeyboardMarkup(keyboard))


async def safari_catch_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Shows the Safari action menu (Rock / Bait / Catch / Run).
    Sets safari_in_action_menu so /hunt is blocked until the encounter ends."""
    query = update.callback_query

    if not context.user_data.get('safari_active'):
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    enc = context.user_data.get('safari_encounter')
    if not enc:
        await query.answer("Pokémon already fled!", show_alert=True)
        return

    # ── Encounter ID validation ──────────────────────────────────────────────
    # Callback data format: safari_catch_menu_{encounter_id}
    callback_data    = query.data  # e.g. "safari_catch_menu_abc123..."
    prefix           = "safari_catch_menu_"
    callback_enc_id  = callback_data[len(prefix):] if callback_data.startswith(prefix) else None
    active_enc_id    = context.user_data.get('safari_current_encounter_id')

    if not callback_enc_id or callback_enc_id != active_enc_id:
        await query.answer("Pokémon already fled!", show_alert=True)
        return
    # ── end validation ───────────────────────────────────────────────────────


    # Trainer has now entered the action menu — block /hunt until this ends
    context.user_data['safari_in_action_menu'] = True
    safari_balls = context.user_data.get('safari_balls', 0)
    rocks  = enc.get('rocks', 0)
    baits  = enc.get('baits', 0)

    keyboard = [
        [
            InlineKeyboardButton(f"Throw Rock ({rocks})",  callback_data="safari_rock"),
            InlineKeyboardButton(f"Throw Bait ({baits})",  callback_data="safari_bait"),
        ],
        [
            InlineKeyboardButton("Catch", callback_data="safari_throw_ball"),
            InlineKeyboardButton("Run",   callback_data="safari_run"),
        ],
    ]

    await query.edit_message_caption(
        caption=(
            f"Choose an action for <b>{enc['name']}</b>.\n\n"
            f"Safari Balls: <b>{safari_balls}</b>"
        ),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def safari_rock_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Throw Rock — raises catch chance AND flee rate; 30% instant flee."""
    query = update.callback_query

    enc = context.user_data.get('safari_encounter')
    if not enc:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    if enc.get('rocks', 0) <= 0:
        await query.answer("No rocks left!", show_alert=True)
        return

    enc['rocks']     -= 1
    enc['catch_mod']  = enc.get('catch_mod', 0.0) + 0.20
    enc['flee_mod']   = enc.get('flee_mod',  0.0) + 0.30
    context.user_data['safari_encounter'] = enc

    safari_balls = context.user_data.get('safari_balls', 0)

    # 30% chance of immediate flee
    if random.random() < 0.30:
        context.user_data['safari_encounter'] = None
        context.user_data['safari_in_action_menu'] = False
        context.user_data.pop('safari_current_encounter_id', None)
        await query.edit_message_caption(
            caption=f"🪨 You threw a Rock!\n<b>{enc['name']}</b> got angry and fled!",
            parse_mode="HTML"
        )
        return

    rocks_left = enc['rocks']
    baits_left = enc.get('baits', 0)

    keyboard = [
        [
            InlineKeyboardButton(f"Throw Rock ({rocks_left})", callback_data="safari_rock"),
            InlineKeyboardButton(f"Throw Bait ({baits_left})", callback_data="safari_bait"),
        ],
        [
            InlineKeyboardButton("Catch", callback_data="safari_throw_ball"),
            InlineKeyboardButton("Run",   callback_data="safari_run"),
        ],
    ]

    await query.edit_message_caption(
        caption=(
            f"🪨 You threw a Rock!\n"
            f"<b>{enc['name']}</b> became angry!\n\n"
            f"Catch ↑ | Flee chance ↑\n\n"
            f"Choose an action for <b>{enc['name']}</b>.\n\n"
            f"Safari Balls: <b>{safari_balls}</b>"
        ),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def safari_bait_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Throw Bait — lowers catch chance AND flee rate."""
    query = update.callback_query

    enc = context.user_data.get('safari_encounter')
    if not enc:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    if enc.get('baits', 0) <= 0:
        await query.answer("No bait left!", show_alert=True)
        return

    enc['baits']     -= 1
    enc['catch_mod']  = enc.get('catch_mod', 0.0) - 0.15
    enc['flee_mod']   = enc.get('flee_mod',  0.0) - 0.25
    context.user_data['safari_encounter'] = enc

    safari_balls = context.user_data.get('safari_balls', 0)
    rocks_left   = enc.get('rocks', 0)
    baits_left   = enc['baits']

    keyboard = [
        [
            InlineKeyboardButton(f"Throw Rock ({rocks_left})", callback_data="safari_rock"),
            InlineKeyboardButton(f"Throw Bait ({baits_left})", callback_data="safari_bait"),
        ],
        [
            InlineKeyboardButton("Catch", callback_data="safari_throw_ball"),
            InlineKeyboardButton("Run",   callback_data="safari_run"),
        ],
    ]

    await query.edit_message_caption(
        caption=(
            f"🍖 You threw Bait!\n"
            f"<b>{enc['name']}</b> started eating!\n\n"
            f"Catch ↓ | Flee chance ↓\n\n"
            f"Choose an action for <b>{enc['name']}</b>.\n\n"
            f"Safari Balls: <b>{safari_balls}</b>"
        ),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def safari_throw_ball_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Catch button — consume 1 Safari Ball and attempt to catch."""
    query = update.callback_query
    user  = query.from_user

    if not context.user_data.get('safari_active'):
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    enc = context.user_data.get('safari_encounter')
    if not enc:
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    safari_balls = context.user_data.get('safari_balls', 0)
    if safari_balls <= 0:
        await query.answer("No Safari Balls left!", show_alert=True)
        return

    # Consume one ball
    safari_balls -= 1
    context.user_data['safari_balls'] = safari_balls

    # ── Safari Ball throw animation: ★ → ★★ → ★★★ ─────────────────────────
    await query.edit_message_caption(caption="★", parse_mode="HTML")
    await asyncio.sleep(0.8)
    await query.edit_message_caption(caption="★★", parse_mode="HTML")
    await asyncio.sleep(0.8)
    await query.edit_message_caption(caption="★★★", parse_mode="HTML")
    await asyncio.sleep(0.8)
    # ── end animation ────────────────────────────────────────────────────────

    # Base catch rates — legendaries are harder
    base_catch = 0.35 if enc.get('rarity') == 'legendary' else 0.30
    catch_chance = max(0.05, min(0.90, base_catch + enc.get('catch_mod', 0.0)))
    caught = random.random() < catch_chance

    if caught:
        ivs    = generate_random_ivs()
        nature = random.choice(list(NATURES.keys()))

        conn = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO user_pokemon
            (user_id, pokemon_id, pokemon_name, level, nature,
             iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            user.id, enc['id'], enc['name'], enc['level'], nature,
            ivs["hp"], ivs["attack"], ivs["defense"],
            ivs["special-attack"], ivs["special-defense"], ivs["speed"]
        ))
        new_pkmn_id = cursor.lastrowid
        conn.commit()
        conn.close()

        context.user_data['safari_encounter'] = None
        context.user_data['safari_in_action_menu'] = False
        context.user_data.pop('safari_current_encounter_id', None)

        kbd = [[
            InlineKeyboardButton("View Stats", callback_data=f"stats_view_{new_pkmn_id}"),
            InlineKeyboardButton("Release",    callback_data=f"release_ask_{new_pkmn_id}"),
        ]]

        await query.edit_message_caption(
            caption=f"★★★\nGotcha! <b>{enc['name']}</b> was caught!",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(kbd)
        )
        await _check_safari_limits(user.id, context, query)
        return

    # Failed catch — check if Pokémon flees
    base_flee  = 0.15 if enc.get('rarity') == 'legendary' else 0.10
    flee_chance = max(0.05, min(0.80, base_flee + enc.get('flee_mod', 0.0)))
    fled = random.random() < flee_chance

    if fled:
        context.user_data['safari_encounter'] = None
        context.user_data['safari_in_action_menu'] = False
        context.user_data.pop('safari_current_encounter_id', None)
        await query.edit_message_caption(
            caption=f"The Safari Ball missed!\n<b>{enc['name']}</b> got angry and fled!",
            parse_mode="HTML"
        )
        await _check_safari_limits(user.id, context, query)
        return

    # Pokémon stays — show action menu again
    rocks_left = enc.get('rocks', 0)
    baits_left = enc.get('baits', 0)

    keyboard = [
        [
            InlineKeyboardButton(f"Throw Rock ({rocks_left})", callback_data="safari_rock"),
            InlineKeyboardButton(f"Throw Bait ({baits_left})", callback_data="safari_bait"),
        ],
        [
            InlineKeyboardButton("Catch", callback_data="safari_throw_ball"),
            InlineKeyboardButton("Run",   callback_data="safari_run"),
        ],
    ]

    await query.edit_message_caption(
        caption=(
            f"The Safari Ball missed!\n"
            f"<b>{enc['name']}</b> is still there!\n\n"
            f"Choose an action for <b>{enc['name']}</b>.\n\n"
            f"Safari Balls: <b>{safari_balls}</b>"
        ),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )
    await _check_safari_limits(user.id, context, query)


async def safari_run_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Run button — ends encounter, trainer stays inside Safari Zone."""
    query = update.callback_query

    if not context.user_data.get('safari_active'):
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    enc  = context.user_data.get('safari_encounter')
    name = enc['name'] if enc else "the wild Pokémon"
    context.user_data['safari_encounter'] = None
    context.user_data['safari_in_action_menu'] = False
    context.user_data.pop('safari_current_encounter_id', None)

    await query.edit_message_caption(
        caption=f"You ran away from the wild <b>{name}</b>.",
        parse_mode="HTML"
    )


# ════════════════════════════════════ END SAFARI ZONE SYSTEM ════════════════════════════════════


# ════════════════════════════════════ TRADE SYSTEM ════════════════════════════════════

# In-memory trade session store  { trade_id -> session_dict }
TRADE_SESSIONS: dict = {}
# Maps user_id -> trade_id so we can detect duplicate trade attempts quickly
USER_TRADE_MAP: dict = {}
# Timeout for a trade session (seconds)
TRADE_TIMEOUT = 600  # 10 minutes


def _new_trade_id() -> str:
    """Generates a short unique trade identifier (12-char hex)."""
    return uuid.uuid4().hex[:12]


def _expire_old_trades() -> None:
    """Removes trade sessions that have exceeded the timeout."""
    now = time.time()
    expired = [tid for tid, s in list(TRADE_SESSIONS.items())
               if now - s["created_at"] > TRADE_TIMEOUT]
    for tid in expired:
        _cancel_trade(tid)


def _cancel_trade(trade_id: str) -> None:
    """Removes a trade session and unmaps both participants."""
    session = TRADE_SESSIONS.pop(trade_id, None)
    if session:
        USER_TRADE_MAP.pop(session.get("initiator_id"), None)
        USER_TRADE_MAP.pop(session.get("target_id"), None)


def _get_pokemon_by_db_id(pk_db_id: int) -> dict | None:
    """Fetches a full user_pokemon row as a dict, or None if not found."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        """SELECT id, user_id, pokemon_id, pokemon_name, level, exp, nature,
                  iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe,
                  ev_hp, ev_atk, ev_def, ev_spa, ev_spd, ev_spe,
                  moves, is_active, boosted_stats, caught_at
           FROM user_pokemon WHERE id = ?""",
        (pk_db_id,),
    )
    row = cursor.fetchone()
    conn.close()
    if not row:
        return None
    keys = [
        "id", "user_id", "pokemon_id", "pokemon_name", "level", "exp", "nature",
        "iv_hp", "iv_atk", "iv_def", "iv_spa", "iv_spd", "iv_spe",
        "ev_hp", "ev_atk", "ev_def", "ev_spa", "ev_spd", "ev_spe",
        "moves", "is_active", "boosted_stats", "caught_at",
    ]
    return dict(zip(keys, row))


def _get_active_squad_ids(user_id: int) -> list:
    """Returns the list of pokemon DB ids in the user's active squad."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute(
        "SELECT pokemon_ids FROM user_squads WHERE user_id = ? AND is_active = 1",
        (user_id,),
    )
    row = cursor.fetchone()
    conn.close()
    if row:
        try:
            return json.loads(row[0]) or []
        except Exception:
            return []
    return []


def _count_user_pokemon(user_id: int) -> int:
    """Returns the total number of pokemon owned by a user."""
    conn = sqlite3.connect("trainers.db")
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) FROM user_pokemon WHERE user_id = ?", (user_id,))
    count = cursor.fetchone()[0]
    conn.close()
    return count


# ── Trade Pokemon Selection UI ──────────────────────────────────────────────

def _format_trade_select_text(
    trainer_name: str,
    rows: list,
    settings: dict,
    page: int,
    total: int,
) -> str:
    """Formats the pokemon selection list for a trade participant."""
    display_mode = settings["display_mode"]
    sort_mode = settings["sort_mode"]
    sort_order = settings["sort_order"]
    total_pages = math.ceil(total / NOVAPOKE_PAGE_SIZE) if total > 0 else 1
    offset = (page - 1) * NOVAPOKE_PAGE_SIZE

    sort_label = SORT_MODE_LABELS.get(sort_mode, sort_mode.title())
    sort_arrow = "▼" if sort_order == "desc" else "▲"
    display_label = DISPLAY_MODE_LABELS.get(display_mode, display_mode.title())

    lines = [f"<b>{trainer_name}</b>, select the Pokémon you want to offer:\n"]
    for i, row in enumerate(rows):
        poke_name = row[2]
        val = get_display_value(row, display_mode)
        num = offset + i + 1
        entry = f"{num}. <b>{_camp_name(row[0], poke_name)}</b>"
        if val:
            entry += f" - {val}"
        lines.append(entry)

    lines.append(
        f"\n<b>Total:</b> {total} | <b>Page:</b> {page}/{total_pages}\n"
        f"<b>Sort:</b> {sort_label} {sort_arrow} | <b>Display:</b> {display_label}"
    )
    return "\n".join(lines)


def _build_trade_select_keyboard(
    trade_id: str,
    role: str,
    rows: list,
    page: int,
    total: int,
) -> InlineKeyboardMarkup:
    """
    Builds the keyboard for pokemon selection during a trade.
    Number buttons [1]..[N] for selecting a pokemon, plus pagination.
    role is 'i' (initiator) or 't' (target).
    """
    total_pages = math.ceil(total / NOVAPOKE_PAGE_SIZE) if total > 0 else 1
    page = max(1, min(page, total_pages))
    offset = (page - 1) * NOVAPOKE_PAGE_SIZE

    # Build numbered selection buttons
    sel_buttons = []
    for i, row in enumerate(rows):
        db_id = row[0]
        num = offset + i + 1
        sel_buttons.append(
            InlineKeyboardButton(
                str(num),
                callback_data=f"trd_sel:{trade_id}:{role}:{db_id}",
            )
        )

    kbd = []
    for i in range(0, len(sel_buttons), 5):
        kbd.append(sel_buttons[i : i + 5])

    # Pagination row
    pag_row = []
    if page > 1:
        pag_row.append(
            InlineKeyboardButton("⬅️", callback_data=f"trd_page:{trade_id}:{role}:{page - 1}")
        )
    pag_row.append(InlineKeyboardButton(f"{page}/{total_pages}", callback_data="trd_noop"))
    if page < total_pages:
        pag_row.append(
            InlineKeyboardButton("➡️", callback_data=f"trd_page:{trade_id}:{role}:{page + 1}")
        )
    kbd.append(pag_row)

    # Fast-forward row
    ff_row = []
    if total_pages > 5:
        if page > 5:
            ff_row.append(
                InlineKeyboardButton(
                    "⏪ 5", callback_data=f"trd_page:{trade_id}:{role}:{max(1, page - 5)}"
                )
            )
        if page + 5 <= total_pages:
            ff_row.append(
                InlineKeyboardButton(
                    "5 ⏩",
                    callback_data=f"trd_page:{trade_id}:{role}:{min(page + 5, total_pages)}",
                )
            )
    if total_pages > 10 and page + 10 <= total_pages:
        ff_row.append(
            InlineKeyboardButton(
                "10 ⏭️",
                callback_data=f"trd_page:{trade_id}:{role}:{min(page + 10, total_pages)}",
            )
        )
    if ff_row:
        kbd.append(ff_row)

    # Cancel button
    kbd.append([InlineKeyboardButton("❌ Cancel Trade", callback_data=f"trd_cx:{trade_id}")])
    return InlineKeyboardMarkup(kbd)


def _build_trade_confirm_text(session: dict, pkmn1: dict, pkmn2: dict) -> str:
    """
    Builds the IV/EV comparison confirmation message.
    pkmn1 = initiator's offered pokemon, pkmn2 = target's offered pokemon.
    Uses HTML parse mode.
    """
    initiator_id   = session["initiator_id"]
    initiator_name = session["initiator_name"]
    target_id      = session["target_id"]
    target_name    = session["target_name"]

    def _pkmn_block(name: str, uid: int, p: dict) -> str:
        # Build stat table
        lines = [
            f'• <a href="tg://user?id={uid}">{name}</a>',
            "",
            f"Pokémon: <b>{p['pokemon_name']}</b>",
            f"Nature: {p['nature']}",
            "",
            "<pre>",
            "      IV   EV",
            f"HP   {p['iv_hp']:>4} {p['ev_hp']:>4}",
            f"Atk  {p['iv_atk']:>4} {p['ev_atk']:>4}",
            f"Def  {p['iv_def']:>4} {p['ev_def']:>4}",
            f"SpA  {p['iv_spa']:>4} {p['ev_spa']:>4}",
            f"SpD  {p['iv_spd']:>4} {p['ev_spd']:>4}",
            f"Spe  {p['iv_spe']:>4} {p['ev_spe']:>4}",
            "</pre>",
        ]
        return "\n".join(lines)

    sep = "\n━━━━━━━━━━━━━━━━━━\n"
    body = (
        _pkmn_block(initiator_name, initiator_id, pkmn1)
        + sep
        + _pkmn_block(target_name, target_id, pkmn2)
        + sep
        + "Both, please accept the trade!"
    )
    return body


def _build_confirm_keyboard(trade_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Accept", callback_data=f"trd_cf:{trade_id}"),
            InlineKeyboardButton("❌ Decline", callback_data=f"trd_cx:{trade_id}"),
        ]
    ])


# ── Command Handler ─────────────────────────────────────────────────────────

async def trade_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/trade command — must be used by replying to another trainer's message."""
    msg  = update.message
    user = update.effective_user

    _expire_old_trades()

    # Registration check
    if not is_registered(user.id):
        await msg.reply_text("❌ You need to register first. Use /start")
        return

    # Must reply to someone
    if not msg.reply_to_message:
        await msg.reply_text("❌ Reply to another trainer's message to trade with them.\nUsage: Reply to a message, then send /trade")
        return

    target = msg.reply_to_message.from_user
    if not target or target.is_bot:
        await msg.reply_text("❌ You can't trade with a bot.")
        return

    if target.id == user.id:
        await msg.reply_text("❌ You can't trade with yourself.")
        return

    # Target registration check
    if not is_registered(target.id):
        await msg.reply_text("❌ That trainer hasn't registered yet.")
        return

    # Duplicate trade check
    if user.id in USER_TRADE_MAP:
        await msg.reply_text("❌ You're already in an active trade session.")
        return
    if target.id in USER_TRADE_MAP:
        await msg.reply_text("❌ That trainer is already in a trade session.")
        return

    # Fetch trainer names from DB
    initiator_row = is_registered(user.id)
    target_row    = is_registered(target.id)
    initiator_name = initiator_row[0] if initiator_row else (user.full_name or "Trainer")
    target_name    = target_row[0]    if target_row    else (target.full_name or "Trainer")

    # Create session
    trade_id = _new_trade_id()
    TRADE_SESSIONS[trade_id] = {
        "initiator_id":       user.id,
        "target_id":          target.id,
        "initiator_name":     initiator_name,
        "target_name":        target_name,
        "pokemon_1":          None,   # initiator's chosen pokemon DB id
        "pokemon_2":          None,   # target's chosen pokemon DB id
        "initiator_accepted": False,
        "target_accepted":    False,
        "created_at":         time.time(),
        "phase":              "request",
        "chat_id":            msg.chat_id,
        "message_id":         None,
    }
    USER_TRADE_MAP[user.id]  = trade_id
    USER_TRADE_MAP[target.id] = trade_id

    text = (
        f'[{initiator_name}](tg://user?id={user.id}) '
        f'requested a Pokémon trade with '
        f'[{target_name}](tg://user?id={target.id})'
    )
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Accept",  callback_data=f"trd_accept:{trade_id}"),
            InlineKeyboardButton("❌ Decline", callback_data=f"trd_decline:{trade_id}"),
        ]
    ])
    sent = await msg.reply_text(text, parse_mode="Markdown", reply_markup=keyboard)
    TRADE_SESSIONS[trade_id]["message_id"] = sent.message_id

    # Schedule timeout cleanup
    asyncio.create_task(
        _trade_timeout_task(trade_id, sent.chat_id, sent.message_id, context.application)
    )


async def _trade_timeout_task(
    trade_id: str, chat_id: int, message_id: int, application
) -> None:
    """Cancels the trade after TRADE_TIMEOUT seconds if still pending."""
    await asyncio.sleep(TRADE_TIMEOUT)
    if trade_id in TRADE_SESSIONS:
        _cancel_trade(trade_id)
        try:
            await application.bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text="⏰ Trade request expired.",
            )
        except Exception:
            pass


# ── Callback Handlers ───────────────────────────────────────────────────────

async def trd_noop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """No-op for page indicator buttons — only trade participants may interact."""
    query = update.callback_query
    user  = query.from_user

    # Even the page-indicator noop should only respond to trade participants
    # We extract trade_id from surrounding session via USER_TRADE_MAP
    trade_id = USER_TRADE_MAP.get(user.id)
    if not trade_id:
        # This user is not part of any active trade — silently deny
        await query.answer("This menu belongs to another trainer.", show_alert=True)
        return

    await query.answer()


async def trd_accept_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Target trainer accepts the trade request → show initiator's pokemon list."""
    query    = update.callback_query
    user     = query.from_user
    trade_id = query.data.split(":", 1)[1]

    _expire_old_trades()
    session = TRADE_SESSIONS.get(trade_id)
    if not session:
        await query.answer("❌ Trade session expired.", show_alert=True)
        return

    if user.id != session["target_id"]:
        await query.answer("This trade does not belong to you.", show_alert=True)
        return

    if session["phase"] != "request":
        await query.answer("❌ Trade is already in progress.", show_alert=True)
        return

    session["phase"] = "initiator_select"
    await query.answer()

    # Show initiator's pokemon list
    initiator_id   = session["initiator_id"]
    initiator_name = session["initiator_name"]
    settings       = get_user_settings(initiator_id)
    rows, total    = get_user_pokemon_page(initiator_id, 1, settings)

    if total == 0:
        _cancel_trade(trade_id)
        await query.edit_message_text("❌ The initiating trainer has no Pokémon to trade. Trade cancelled.")
        return

    text     = _format_trade_select_text(initiator_name, rows, settings, 1, total)
    keyboard = _build_trade_select_keyboard(trade_id, "i", rows, 1, total)
    await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)


async def trd_decline_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Either trainer declines — cancels the entire trade."""
    query    = update.callback_query
    user     = query.from_user
    trade_id = query.data.split(":", 1)[1]

    session = TRADE_SESSIONS.get(trade_id)
    if not session:
        await query.answer("Trade already cancelled.", show_alert=True)
        return

    if user.id not in (session["initiator_id"], session["target_id"]):
        await query.answer("This trade does not belong to you.", show_alert=True)
        return

    _cancel_trade(trade_id)
    await query.answer()
    await query.edit_message_text("Trade has been cancelled.")


async def trd_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles pokemon list pagination during trade selection."""
    query = update.callback_query
    user  = query.from_user
    # Format: trd_page:trade_id:role:page
    parts = query.data.split(":")
    if len(parts) != 4:
        await query.answer()
        return

    _, trade_id, role, page_str = parts
    try:
        page = int(page_str)
    except ValueError:
        await query.answer()
        return

    _expire_old_trades()
    session = TRADE_SESSIONS.get(trade_id)
    if not session:
        await query.answer("❌ Trade session expired.", show_alert=True)
        return

    # Validate that this is the correct user's turn
    if role == "i" and user.id != session["initiator_id"]:
        await query.answer("This trade does not belong to you.", show_alert=True)
        return
    if role == "t" and user.id != session["target_id"]:
        await query.answer("This trade does not belong to you.", show_alert=True)
        return

    selector_id   = session["initiator_id"] if role == "i" else session["target_id"]
    selector_name = session["initiator_name"] if role == "i" else session["target_name"]

    settings         = get_user_settings(selector_id)
    rows, total      = get_user_pokemon_page(selector_id, page, settings)
    total_pages      = math.ceil(total / NOVAPOKE_PAGE_SIZE) if total > 0 else 1

    if page < 1 or page > total_pages:
        await query.answer("Invalid page.", show_alert=True)
        return

    text     = _format_trade_select_text(selector_name, rows, settings, page, total)
    keyboard = _build_trade_select_keyboard(trade_id, role, rows, page, total)
    try:
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)
    except Exception:
        pass
    await query.answer()


async def trd_sel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles a trainer selecting a pokemon to offer in the trade."""
    query = update.callback_query
    user  = query.from_user
    # Format: trd_sel:trade_id:role:pokemon_db_id
    parts = query.data.split(":")
    if len(parts) != 4:
        await query.answer()
        return

    _, trade_id, role, pk_id_str = parts
    try:
        pk_db_id = int(pk_id_str)
    except ValueError:
        await query.answer()
        return

    _expire_old_trades()
    session = TRADE_SESSIONS.get(trade_id)
    if not session:
        await query.answer("❌ Trade session expired.", show_alert=True)
        return

    # Validate it's the right user's turn
    if role == "i":
        if user.id != session["initiator_id"]:
            await query.answer("This trade does not belong to you.", show_alert=True)
            return
        if session["phase"] != "initiator_select":
            await query.answer("❌ Unexpected selection.", show_alert=True)
            return
    else:
        if user.id != session["target_id"]:
            await query.answer("This trade does not belong to you.", show_alert=True)
            return
        if session["phase"] != "target_select":
            await query.answer("❌ Unexpected selection.", show_alert=True)
            return

    owner_id = session["initiator_id"] if role == "i" else session["target_id"]

    # Validate ownership
    pkmn = _get_pokemon_by_db_id(pk_db_id)
    if not pkmn or pkmn["user_id"] != owner_id:
        await query.answer("❌ Pokémon not found or ownership mismatch.", show_alert=True)
        return
    if is_pokemon_in_camp(pk_db_id):
        await query.answer("This Pokemon is in The Camp", show_alert=True)
        return

    # Cannot trade another session's pokemon
    if role == "i" and session.get("pokemon_1") == pk_db_id:
        await query.answer("Already selected.", show_alert=True)
        return

    # Cannot trade if it would leave the trainer with zero pokemon
    if _count_user_pokemon(owner_id) <= 1:
        await query.answer(
            "❌ You can't trade your last Pokémon.", show_alert=True
        )
        return

    # Cannot trade the active battle pokemon (is_active == 1) if only one usable pokemon left
    # (loose restriction: allow active pokemon trades as long as trainer has >1 total)

    await query.answer()

    if role == "i":
        # Initiator chose — now show target's list
        session["pokemon_1"] = pk_db_id
        session["phase"]     = "target_select"

        target_id   = session["target_id"]
        target_name = session["target_name"]
        settings    = get_user_settings(target_id)
        rows, total = get_user_pokemon_page(target_id, 1, settings)

        if total == 0:
            _cancel_trade(trade_id)
            await query.edit_message_text("❌ The other trainer has no Pokémon to trade. Trade cancelled.")
            return

        text     = _format_trade_select_text(target_name, rows, settings, 1, total)
        keyboard = _build_trade_select_keyboard(trade_id, "t", rows, 1, total)
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)

    else:
        # Target chose — show confirmation with IV/EV comparison
        session["pokemon_2"] = pk_db_id
        session["phase"]     = "confirm"

        pkmn1 = _get_pokemon_by_db_id(session["pokemon_1"])
        pkmn2 = _get_pokemon_by_db_id(session["pokemon_2"])

        if not pkmn1 or not pkmn2:
            _cancel_trade(trade_id)
            await query.edit_message_text("❌ A Pokémon no longer exists. Trade cancelled.")
            return

        text     = _build_trade_confirm_text(session, pkmn1, pkmn2)
        keyboard = _build_confirm_keyboard(trade_id)
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=keyboard)


async def trd_cf_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles the Accept button on the trade confirmation screen."""
    query    = update.callback_query
    user     = query.from_user
    trade_id = query.data.split(":", 1)[1]

    _expire_old_trades()
    session = TRADE_SESSIONS.get(trade_id)
    if not session:
        await query.answer("❌ Trade session expired.", show_alert=True)
        return

    if user.id not in (session["initiator_id"], session["target_id"]):
        await query.answer("This trade does not belong to you.", show_alert=True)
        return

    if session["phase"] != "confirm":
        await query.answer("❌ Not in confirmation phase.", show_alert=True)
        return

    is_initiator = (user.id == session["initiator_id"])

    # Guard against double-clicking
    if is_initiator and session["initiator_accepted"]:
        await query.answer("You already accepted.", show_alert=True)
        return
    if not is_initiator and session["target_accepted"]:
        await query.answer("You already accepted.", show_alert=True)
        return

    if is_initiator:
        session["initiator_accepted"] = True
    else:
        session["target_accepted"] = True

    await query.answer()

    # ── Both accepted → execute trade ──────────────────────────────────────
    if session["initiator_accepted"] and session["target_accepted"]:
        pkmn1 = _get_pokemon_by_db_id(session["pokemon_1"])
        pkmn2 = _get_pokemon_by_db_id(session["pokemon_2"])

        # Final ownership re-validation before any DB write
        if not pkmn1 or pkmn1["user_id"] != session["initiator_id"]:
            _cancel_trade(trade_id)
            await query.edit_message_text(
                "❌ Trade failed: ownership of a Pokémon changed. Trade cancelled."
            )
            return
        if not pkmn2 or pkmn2["user_id"] != session["target_id"]:
            _cancel_trade(trade_id)
            await query.edit_message_text(
                "❌ Trade failed: ownership of a Pokémon changed. Trade cancelled."
            )
            return

        # Swap ownership — transfer ALL data (only user_id changes; all stats preserved)
        conn   = sqlite3.connect("trainers.db")
        cursor = conn.cursor()
        # pkmn1 (initiator's) → target
        cursor.execute(
            "UPDATE user_pokemon SET user_id = ?, is_active = 0 WHERE id = ?",
            (session["target_id"], session["pokemon_1"]),
        )
        # pkmn2 (target's) → initiator
        cursor.execute(
            "UPDATE user_pokemon SET user_id = ?, is_active = 0 WHERE id = ?",
            (session["initiator_id"], session["pokemon_2"]),
        )
        conn.commit()
        conn.close()

        initiator_id   = session["initiator_id"]
        initiator_name = session["initiator_name"]
        target_id      = session["target_id"]
        target_name    = session["target_name"]
        name1          = pkmn1["pokemon_name"]
        name2          = pkmn2["pokemon_name"]

        success = (
            f"✅ <b>Trade Successful!</b>\n\n"
            f'<a href="tg://user?id={target_id}">{target_name}</a> received <b>{name1}</b>\n\n'
            f'<a href="tg://user?id={initiator_id}">{initiator_name}</a> received <b>{name2}</b>'
        )
        _cancel_trade(trade_id)
        await query.edit_message_text(success, parse_mode="HTML")

    # ── One accepted, waiting for the other ────────────────────────────────
    else:
        user_name  = session["initiator_name"] if is_initiator else session["target_name"]
        other_id   = session["target_id"]   if is_initiator else session["initiator_id"]
        other_name = session["target_name"] if is_initiator else session["initiator_name"]

        pkmn1 = _get_pokemon_by_db_id(session["pokemon_1"])
        pkmn2 = _get_pokemon_by_db_id(session["pokemon_2"])
        if not pkmn1 or not pkmn2:
            _cancel_trade(trade_id)
            await query.edit_message_text("❌ A Pokémon no longer exists. Trade cancelled.")
            return

        confirm_text = _build_trade_confirm_text(session, pkmn1, pkmn2)
        waiting_text = (
            confirm_text
            + f'\n\n✅ <a href="tg://user?id={user.id}">{user_name}</a> accepted.\n'
            f'⏳ Waiting for <a href="tg://user?id={other_id}">{other_name}</a>...'
        )
        keyboard = _build_confirm_keyboard(trade_id)
        try:
            await query.edit_message_text(waiting_text, parse_mode="HTML", reply_markup=keyboard)
        except Exception:
            pass


async def trd_cx_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Cancel trade during selection or confirmation phase."""
    query    = update.callback_query
    user     = query.from_user
    trade_id = query.data.split(":", 1)[1]

    session = TRADE_SESSIONS.get(trade_id)
    if not session:
        await query.answer("Trade already cancelled.", show_alert=True)
        return

    if user.id not in (session["initiator_id"], session["target_id"]):
        await query.answer("This trade does not belong to you.", show_alert=True)
        return

    _cancel_trade(trade_id)
    await query.answer()
    await query.edit_message_text("Trade has been cancelled.")


# ════════════════════════════════════ END TRADE SYSTEM ════════════════════════════════════



# ══════════════════════════════════════════════════════════════════════════════
# ═══════════════════════════ ADMIN PANEL SYSTEM ═══════════════════════════════
# ══════════════════════════════════════════════════════════════════════════════

# Owner IDs — only these users can manage Head Admins
OWNER_IDS = [7124832846, 7753964339]

# In-memory admin state for pending admin actions
ADMIN_PENDING = {}  # user_id -> {action, data}

# In-memory battles tracker for admin panel
# (populated from DB active_battle column)

# ── DB helpers ────────────────────────────────────────────────────────────────

def _ap_db() -> sqlite3.Connection:
    return sqlite3.connect("trainers.db")


def _ap_is_admin(user_id: int) -> bool:
    """Returns True if user is a registered admin OR owner."""
    if user_id in OWNER_IDS:
        return True
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return bool(row)


def _ap_is_head_admin(user_id: int) -> bool:
    """Returns True if user is a head admin."""
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM head_admins WHERE user_id = ?", (user_id,))
    row = cur.fetchone()
    conn.close()
    return bool(row)


def _ap_is_owner(user_id: int) -> bool:
    return user_id in OWNER_IDS


def _ap_get_admins() -> list:
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute("SELECT user_id, username, first_name FROM admin_details ORDER BY first_name")
    rows = cur.fetchall()
    conn.close()
    return rows


def _ap_get_head_admins() -> list:
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute("SELECT user_id, username, first_name FROM head_admin_details ORDER BY first_name")
    rows = cur.fetchall()
    conn.close()
    return rows


def _ap_lookup_user(query_str: str) -> dict | None:
    """Lookup a user by ID, username, or trainer name. Returns dict or None."""
    conn = _ap_db()
    cur = conn.cursor()
    # Try numeric ID
    try:
        uid = int(query_str)
        cur.execute(
            "SELECT user_id, username, trainer_name, current_region, nova_rupee FROM users WHERE user_id = ?",
            (uid,)
        )
        row = cur.fetchone()
        if row:
            conn.close()
            return {"user_id": row[0], "username": row[1], "trainer_name": row[2],
                    "region": row[3], "balance": row[4] or 0}
    except ValueError:
        pass
    # Try username (strip @)
    uname = query_str.lstrip("@").lower()
    cur.execute(
        "SELECT user_id, username, trainer_name, current_region, nova_rupee FROM users WHERE LOWER(username) = ?",
        (uname,)
    )
    row = cur.fetchone()
    if row:
        conn.close()
        return {"user_id": row[0], "username": row[1], "trainer_name": row[2],
                "region": row[3], "balance": row[4] or 0}
    # Try trainer name
    cur.execute(
        "SELECT user_id, username, trainer_name, current_region, nova_rupee FROM users WHERE LOWER(trainer_name) = ?",
        (query_str.lower(),)
    )
    row = cur.fetchone()
    conn.close()
    if row:
        return {"user_id": row[0], "username": row[1], "trainer_name": row[2],
                "region": row[3], "balance": row[4] or 0}
    return None


def _ap_get_trainer_full(user_id: int) -> dict | None:
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute(
        """SELECT u.user_id, u.username, u.trainer_name, u.current_region,
                  u.nova_rupee, u.candy, u.berry, u.vitamin, u.boost,
                  u.pokeballs, u.greatballs, u.ultraballs, u.master_ball,
                  u.repeatballs, u.nestballs, u.duskballs,
                  COUNT(p.id) as poke_count
           FROM users u
           LEFT JOIN user_pokemon p ON u.user_id = p.user_id
           WHERE u.user_id = ?
           GROUP BY u.user_id""",
        (user_id,)
    )
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    return {
        "user_id": row[0], "username": row[1], "trainer_name": row[2],
        "region": row[3], "balance": row[4] or 0,
        "candy": row[5] or 0, "berry": row[6] or 0,
        "vitamin": row[7] or 0, "boost": row[8] or 0,
        "pokeballs": row[9] or 0, "greatballs": row[10] or 0,
        "ultraballs": row[11] or 0, "master_ball": row[12] or 0,
        "repeatballs": row[13] or 0, "nestballs": row[14] or 0,
        "duskballs": row[15] or 0, "poke_count": row[16] or 0
    }


def _ap_is_banned(user_id: int) -> bool:
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute("SELECT 1 FROM banned_users WHERE user_id = ? AND (expires_at IS NULL OR expires_at > ?)",
                (user_id, int(time.time())))
    row = cur.fetchone()
    conn.close()
    return bool(row)


def _ap_log(admin_id: int, admin_name: str, action: str, target_id: int | None, target_name: str | None):
    """Write a log entry for every admin action."""
    conn = _ap_db()
    cur = conn.cursor()
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    cur.execute(
        "INSERT INTO admin_logs (admin_id, admin_name, action, target_id, target_name, logged_at) VALUES (?,?,?,?,?,?)",
        (admin_id, admin_name, action, target_id, target_name, now_str)
    )
    conn.commit()
    conn.close()


def _ap_get_stats() -> dict:
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM users")
    trainers = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM user_pokemon")
    pokemon = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM users WHERE active_battle = 1")
    battles = cur.fetchone()[0]
    cur.execute("SELECT SUM(usage_count) FROM redeem_codes")
    codes_r = cur.fetchone()[0] or 0
    # Count active camps
    now_ts = int(time.time())
    cur.execute("SELECT COUNT(*) FROM users WHERE camp_pokemon_id != 0 AND camp_end_time > ?", (now_ts,))
    camps = cur.fetchone()[0]
    # Safari: users who used safari today
    today = _safari_reset_date()
    cur.execute("SELECT COUNT(*) FROM users WHERE safari_last_cycle = ? AND safari_daily_used = 1", (today,))
    safari_visits = cur.fetchone()[0]
    conn.close()
    return {
        "trainers": trainers, "pokemon": pokemon, "battles": battles,
        "codes_redeemed": codes_r, "camps": camps, "safari_visits": safari_visits
    }


def _ap_get_active_battles() -> list:
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute(
        """SELECT u.user_id, u.trainer_name FROM users u WHERE u.active_battle = 1"""
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def _ap_get_codes() -> list:
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute(
        "SELECT code, rewards, usage_count, usage_limit, created_at FROM redeem_codes ORDER BY created_at DESC"
    )
    rows = cur.fetchall()
    conn.close()
    return rows


def _ap_get_maintenance_mode() -> bool:
    conn = _ap_db()
    cur = conn.cursor()
    try:
        cur.execute("SELECT value FROM bot_settings WHERE key = 'maintenance_mode'")
        row = cur.fetchone()
        conn.close()
        return bool(row and row[0] == '1')
    except Exception:
        conn.close()
        return False


def _ap_set_maintenance_mode(enabled: bool):
    conn = _ap_db()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO bot_settings (key, value) VALUES ('maintenance_mode', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        ('1' if enabled else '0',)
    )
    conn.commit()
    conn.close()


def _ap_ensure_tables():
    """Ensure admin panel specific tables exist."""
    conn = _ap_db()
    cur = conn.cursor()
    # Head admins
    cur.execute("""CREATE TABLE IF NOT EXISTS head_admins (
        user_id INTEGER PRIMARY KEY
    )""")
    # Admin details (for display)
    cur.execute("""CREATE TABLE IF NOT EXISTS admin_details (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        first_name TEXT
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS head_admin_details (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        first_name TEXT
    )""")
    # Banned users
    cur.execute("""CREATE TABLE IF NOT EXISTS banned_users (
        user_id INTEGER PRIMARY KEY,
        ban_type TEXT DEFAULT 'permanent',
        reason TEXT,
        banned_by INTEGER,
        banned_at TEXT,
        expires_at INTEGER
    )""")
    # Muted users
    cur.execute("""CREATE TABLE IF NOT EXISTS muted_users (
        user_id INTEGER PRIMARY KEY,
        reason TEXT,
        muted_by INTEGER,
        muted_at TEXT,
        expires_at INTEGER
    )""")
    # Admin logs
    cur.execute("""CREATE TABLE IF NOT EXISTS admin_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        admin_id INTEGER,
        admin_name TEXT,
        action TEXT,
        target_id INTEGER,
        target_name TEXT,
        logged_at TEXT
    )""")
    # Bot settings
    cur.execute("""CREATE TABLE IF NOT EXISTS bot_settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )""")
    # Ensure owners are head admins
    for owner_id in OWNER_IDS:
        cur.execute("INSERT OR IGNORE INTO head_admins (user_id) VALUES (?)", (owner_id,))
        cur.execute(
            "INSERT OR IGNORE INTO head_admin_details (user_id, username, first_name) VALUES (?, 'owner', 'Owner')",
            (owner_id,)
        )
    conn.commit()
    conn.close()


# ── Keyboards ─────────────────────────────────────────────────────────────────

def _ap_main_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("👥 User Management", callback_data="ap_user_mgmt")],
        [InlineKeyboardButton("🎁 Rewards & Economy", callback_data="ap_rewards")],
        [InlineKeyboardButton("🧩 Pokémon Management", callback_data="ap_pokemon_mgmt")],
        [InlineKeyboardButton("⚔️ Battle Controls", callback_data="ap_battles")],
        [InlineKeyboardButton("🎟 Redeem Codes", callback_data="ap_codes")],
        [InlineKeyboardButton("📊 Statistics", callback_data="ap_stats")],
        [InlineKeyboardButton("🛠 Maintenance", callback_data="ap_maintenance")],
        [InlineKeyboardButton("📜 Admin Logs", callback_data="ap_logs:1")],
        [InlineKeyboardButton("⚠️ Punishment", callback_data="ap_punishment")],
    ])


def _ap_main_text() -> str:
    return (
        "╔════════════════╗\n"
        "      ADMIN PANEL\n"
        "╚════════════════╝\n\n"
        "Select a section below:"
    )


def _ap_back_btn(target: str = "ap_main") -> list:
    return [InlineKeyboardButton("🔙 Back", callback_data=target)]


# ── /admin command ─────────────────────────────────────────────────────────────

async def admin_panel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/admin — Opens the Admin Panel."""
    user = update.effective_user
    if not _ap_is_admin(user.id):
        await update.message.reply_text("❌ You don't have access to the admin panel.")
        return
    await update.message.reply_text(_ap_main_text(), reply_markup=_ap_main_keyboard())


# ── Main callback router ───────────────────────────────────────────────────────

async def ap_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Master callback handler for all ap_ prefixed callbacks."""
    query = update.callback_query
    user = query.from_user
    data = query.data

    # Security: all admin panel callbacks require admin access
    if not _ap_is_admin(user.id):
        await query.answer("❌ Unauthorized.", show_alert=True)
        return

    await query.answer()

    # ── Main panel ─────────────────────────────────────────────────────────
    if data == "ap_main":
        try:
            await query.edit_message_text(_ap_main_text(), reply_markup=_ap_main_keyboard())
        except Exception:
            pass
        return

    # ── User Management ────────────────────────────────────────────────────
    if data == "ap_user_mgmt":
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("👮🏿 Admin List", callback_data="ap_admin_list")],
            [InlineKeyboardButton("👮🏻 Head Admin List", callback_data="ap_hadmin_list")],
            [InlineKeyboardButton("🔎 Trainer Lookup", callback_data="ap_lookup_prompt")],
            _ap_back_btn(),
        ])
        await query.edit_message_text("👥 *User Management*", parse_mode="Markdown", reply_markup=kb)
        return

    # ── Admin List ─────────────────────────────────────────────────────────
    if data == "ap_admin_list":
        admins = _ap_get_admins()
        if admins:
            lines = ["Admins in PᴏᴋéNᴏᴠä:\n"]
            for uid, uname, fname in admins:
                tag = f"@{uname}" if uname else f"ID:{uid}"
                lines.append(f"- {tag} [{fname or 'N/A'}]")
            text = "\n".join(lines)
        else:
            text = "No admins registered yet."
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Add Admin", callback_data="ap_add_admin_prompt"),
             InlineKeyboardButton("➖ Remove Admin", callback_data="ap_remove_admin_list")],
            _ap_back_btn("ap_user_mgmt"),
        ])
        await query.edit_message_text(text, reply_markup=kb)
        return

    # ── Head Admin List ────────────────────────────────────────────────────
    if data == "ap_hadmin_list":
        hadmins = _ap_get_head_admins()
        if hadmins:
            lines = ["Head Admins in PᴏᴋéNᴏᴠä:\n"]
            for uid, uname, fname in hadmins:
                tag = f"@{uname}" if uname else f"ID:{uid}"
                lines.append(f"- {tag} [{fname or 'N/A'}]")
            text = "\n".join(lines)
        else:
            text = "No head admins registered."
        kb_rows = []
        if _ap_is_owner(user.id):
            kb_rows.append([
                InlineKeyboardButton("➕ Add Head Admin", callback_data="ap_add_hadmin_prompt"),
                InlineKeyboardButton("➖ Remove Head Admin", callback_data="ap_remove_hadmin_list"),
            ])
        kb_rows.append(_ap_back_btn("ap_user_mgmt"))
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb_rows))
        return

    # ── Add Admin prompt ───────────────────────────────────────────────────
    if data == "ap_add_admin_prompt":
        ADMIN_PENDING[user.id] = {"action": "add_admin"}
        await query.edit_message_text(
            "Send the Telegram ID of the user you want to add as Admin.\n\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_admin_list")])
        )
        return

    # ── Add Head Admin prompt (owner only) ────────────────────────────────
    if data == "ap_add_hadmin_prompt":
        if not _ap_is_owner(user.id):
            await query.answer("❌ Only bot owners can manage Head Admins.", show_alert=True)
            return
        ADMIN_PENDING[user.id] = {"action": "add_head_admin"}
        await query.edit_message_text(
            "Send the Telegram ID of the user you want to add as Head Admin.\n\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_hadmin_list")])
        )
        return

    # ── Remove Admin list ──────────────────────────────────────────────────
    if data == "ap_remove_admin_list":
        admins = _ap_get_admins()
        if not admins:
            await query.edit_message_text(
                "No admins to remove.",
                reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_admin_list")])
            )
            return
        rows = [[InlineKeyboardButton(f"❌ {fname or uname or str(uid)}", callback_data=f"ap_rm_admin_confirm:{uid}")]
                for uid, uname, fname in admins]
        rows.append(_ap_back_btn("ap_admin_list"))
        await query.edit_message_text("Select admin to remove:", reply_markup=InlineKeyboardMarkup(rows))
        return

    # ── Remove Admin confirmation ──────────────────────────────────────────
    if data.startswith("ap_rm_admin_confirm:"):
        target_id = int(data.split(":")[1])
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("SELECT first_name, username FROM admin_details WHERE user_id = ?", (target_id,))
        row = cur.fetchone()
        conn.close()
        name = (row[0] if row else None) or str(target_id)
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Yes", callback_data=f"ap_rm_admin_do:{target_id}"),
             InlineKeyboardButton("🔙 Back", callback_data="ap_remove_admin_list")],
        ])
        await query.edit_message_text(f"Remove admin {name}?", reply_markup=kb)
        return

    # ── Remove Admin execute ───────────────────────────────────────────────
    if data.startswith("ap_rm_admin_do:"):
        target_id = int(data.split(":")[1])
        if target_id in OWNER_IDS:
            await query.answer("Cannot remove an owner.", show_alert=True)
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("SELECT first_name FROM admin_details WHERE user_id = ?", (target_id,))
        row = cur.fetchone()
        name = (row[0] if row else None) or str(target_id)
        cur.execute("DELETE FROM admins WHERE user_id = ?", (target_id,))
        cur.execute("DELETE FROM admin_details WHERE user_id = ?", (target_id,))
        conn.commit()
        conn.close()
        if target_id in ADMIN_IDS:
            ADMIN_IDS.remove(target_id)
        _ap_log(user.id, user.first_name or str(user.id), f"Removed admin: {name}", target_id, name)
        await query.edit_message_text(
            f"✅ {name} has been removed from admins.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_admin_list")])
        )
        return

    # ── Remove Head Admin list (owner only) ────────────────────────────────
    if data == "ap_remove_hadmin_list":
        if not _ap_is_owner(user.id):
            await query.answer("❌ Only bot owners can manage Head Admins.", show_alert=True)
            return
        hadmins = _ap_get_head_admins()
        removable = [(uid, uname, fname) for uid, uname, fname in hadmins if uid not in OWNER_IDS]
        if not removable:
            await query.edit_message_text(
                "No removable head admins.",
                reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_hadmin_list")])
            )
            return
        rows = [[InlineKeyboardButton(f"❌ {fname or uname or str(uid)}", callback_data=f"ap_rm_hadmin_confirm:{uid}")]
                for uid, uname, fname in removable]
        rows.append(_ap_back_btn("ap_hadmin_list"))
        await query.edit_message_text("Select Head Admin to remove:", reply_markup=InlineKeyboardMarkup(rows))
        return

    # ── Remove Head Admin confirmation ─────────────────────────────────────
    if data.startswith("ap_rm_hadmin_confirm:"):
        if not _ap_is_owner(user.id):
            await query.answer("❌ Only owners can manage Head Admins.", show_alert=True)
            return
        target_id = int(data.split(":")[1])
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("SELECT first_name FROM head_admin_details WHERE user_id = ?", (target_id,))
        row = cur.fetchone()
        conn.close()
        name = (row[0] if row else None) or str(target_id)
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ Yes", callback_data=f"ap_rm_hadmin_do:{target_id}"),
             InlineKeyboardButton("🔙 Back", callback_data="ap_remove_hadmin_list")],
        ])
        await query.edit_message_text(f"Remove Head Admin {name}?", reply_markup=kb)
        return

    # ── Remove Head Admin execute ──────────────────────────────────────────
    if data.startswith("ap_rm_hadmin_do:"):
        if not _ap_is_owner(user.id):
            await query.answer("❌ Only owners can manage Head Admins.", show_alert=True)
            return
        target_id = int(data.split(":")[1])
        if target_id in OWNER_IDS:
            await query.answer("Cannot remove an owner.", show_alert=True)
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("SELECT first_name FROM head_admin_details WHERE user_id = ?", (target_id,))
        row = cur.fetchone()
        name = (row[0] if row else None) or str(target_id)
        cur.execute("DELETE FROM head_admins WHERE user_id = ?", (target_id,))
        cur.execute("DELETE FROM head_admin_details WHERE user_id = ?", (target_id,))
        conn.commit()
        conn.close()
        _ap_log(user.id, user.first_name or str(user.id), f"Removed head admin: {name}", target_id, name)
        await query.edit_message_text(
            f"✅ {name} has been removed from Head Admins.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_hadmin_list")])
        )
        return

    # ── Trainer Lookup prompt ──────────────────────────────────────────────
    if data == "ap_lookup_prompt":
        ADMIN_PENDING[user.id] = {"action": "lookup"}
        await query.edit_message_text(
            "🔎 *Trainer Lookup*\n\nSend User ID, @username, or Trainer Name to search.\nSend /cancel to abort.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_user_mgmt")])
        )
        return

    # ── Trainer Info view ──────────────────────────────────────────────────
    if data.startswith("ap_trainer_view:"):
        target_id = int(data.split(":")[1])
        info = _ap_get_trainer_full(target_id)
        if not info:
            await query.edit_message_text("❌ Trainer not found.", reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_user_mgmt")]))
            return
        banned = _ap_is_banned(target_id)
        ban_status = "🚫 BANNED" if banned else "✅ Active"
        uname = f"@{info['username']}" if info.get("username") else "N/A"
        text = (
            f"👤 Trainer: {info['trainer_name']}\n"
            f"🆔 ID: {target_id}\n"
            f"📛 Username: {uname}\n"
            f"🗺 Region: {info['region']}\n"
            f"💰 NovaRupees: {info['balance']:,}\n"
            f"🐾 Pokémon: {info['poke_count']}\n"
            f"Status: {ban_status}"
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Add Money", callback_data=f"ap_add_money:{target_id}"),
             InlineKeyboardButton("➖ Remove Money", callback_data=f"ap_remove_money:{target_id}")],
            [InlineKeyboardButton("🎁 Give Item", callback_data=f"ap_give_item_menu:{target_id}"),
             InlineKeyboardButton("🐾 Give Pokémon", callback_data=f"ap_give_poke_prompt:{target_id}")],
            [InlineKeyboardButton("🚫 Ban", callback_data=f"ap_ban_menu:{target_id}"),
             InlineKeyboardButton("✅ Unban", callback_data=f"ap_unban:{target_id}")],
            [InlineKeyboardButton("🔄 Reset Limits", callback_data=f"ap_reset_limits:{target_id}"),
             InlineKeyboardButton("🎒 Inventory", callback_data=f"ap_inv_view:{target_id}")],
            _ap_back_btn("ap_user_mgmt"),
        ])
        await query.edit_message_text(text, reply_markup=kb)
        return

    # ── Inventory View ─────────────────────────────────────────────────────
    if data.startswith("ap_inv_view:"):
        target_id = int(data.split(":")[1])
        info = _ap_get_trainer_full(target_id)
        if not info:
            await query.answer("Trainer not found.", show_alert=True)
            return
        text = (
            f"🎒 Inventory of {info['trainer_name']}\n\n"
            f"Pokéballs: {info['pokeballs']}\n"
            f"Great Balls: {info['greatballs']}\n"
            f"Ultra Balls: {info['ultraballs']}\n"
            f"Master Ball: {info['master_ball']}\n"
            f"Repeat Balls: {info['repeatballs']}\n"
            f"Nest Balls: {info['nestballs']}\n"
            f"Dusk Balls: {info['duskballs']}\n"
            f"Candy: {info['candy']}\n"
            f"Berry: {info['berry']}\n"
            f"Vitamin: {info['vitamin']}\n"
            f"Boost: {info['boost']}"
        )
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Add Item", callback_data=f"ap_give_item_menu:{target_id}"),
             InlineKeyboardButton("➖ Remove Item", callback_data=f"ap_remove_item_menu:{target_id}")],
            _ap_back_btn(f"ap_trainer_view:{target_id}"),
        ])
        await query.edit_message_text(text, reply_markup=kb)
        return

    # ── Add Money prompt ───────────────────────────────────────────────────
    if data.startswith("ap_add_money:"):
        target_id = int(data.split(":")[1])
        ADMIN_PENDING[user.id] = {"action": "add_money", "target_id": target_id}
        await query.edit_message_text(
            f"Enter amount of NovaRupees to ADD to trainer {target_id}.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn(f"ap_trainer_view:{target_id}")])
        )
        return

    # ── Remove Money prompt ────────────────────────────────────────────────
    if data.startswith("ap_remove_money:"):
        target_id = int(data.split(":")[1])
        ADMIN_PENDING[user.id] = {"action": "remove_money", "target_id": target_id}
        await query.edit_message_text(
            f"Enter amount of NovaRupees to REMOVE from trainer {target_id}.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn(f"ap_trainer_view:{target_id}")])
        )
        return

    # ── Give Item menu ─────────────────────────────────────────────────────
    if data.startswith("ap_give_item_menu:"):
        target_id = int(data.split(":")[1])
        items = [
            ("🎯 Pokéballs", "pokeballs"), ("🔵 Great Balls", "greatballs"),
            ("🟡 Ultra Balls", "ultraballs"), ("⚪ Master Ball", "master_ball"),
            ("🍬 Candy", "candy"), ("🫐 Berry", "berry"),
            ("💊 Vitamin", "vitamin"), ("⚡ Boost", "boost"),
        ]
        rows = []
        for label, col in items:
            rows.append([InlineKeyboardButton(label, callback_data=f"ap_give_item_prompt:{target_id}:{col}")])
        rows.append(_ap_back_btn(f"ap_trainer_view:{target_id}"))
        await query.edit_message_text("Select item to give:", reply_markup=InlineKeyboardMarkup(rows))
        return

    # ── Give Item prompt ───────────────────────────────────────────────────
    if data.startswith("ap_give_item_prompt:"):
        parts = data.split(":")
        target_id = int(parts[1])
        col = parts[2]
        ADMIN_PENDING[user.id] = {"action": "give_item", "target_id": target_id, "col": col}
        await query.edit_message_text(
            f"Enter amount of {col.replace('_', ' ').title()} to give to trainer {target_id}.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn(f"ap_give_item_menu:{target_id}")])
        )
        return

    # ── Remove Item menu ───────────────────────────────────────────────────
    if data.startswith("ap_remove_item_menu:"):
        target_id = int(data.split(":")[1])
        items = [
            ("🎯 Pokéballs", "pokeballs"), ("🔵 Great Balls", "greatballs"),
            ("🟡 Ultra Balls", "ultraballs"), ("⚪ Master Ball", "master_ball"),
            ("🍬 Candy", "candy"), ("🫐 Berry", "berry"),
            ("💊 Vitamin", "vitamin"), ("⚡ Boost", "boost"),
        ]
        rows = []
        for label, col in items:
            rows.append([InlineKeyboardButton(label, callback_data=f"ap_remove_item_prompt:{target_id}:{col}")])
        rows.append(_ap_back_btn(f"ap_inv_view:{target_id}"))
        await query.edit_message_text("Select item to remove:", reply_markup=InlineKeyboardMarkup(rows))
        return

    # ── Remove Item prompt ─────────────────────────────────────────────────
    if data.startswith("ap_remove_item_prompt:"):
        parts = data.split(":")
        target_id = int(parts[1])
        col = parts[2]
        ADMIN_PENDING[user.id] = {"action": "remove_item", "target_id": target_id, "col": col}
        await query.edit_message_text(
            f"Enter amount of {col.replace('_', ' ').title()} to REMOVE from trainer {target_id}.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn(f"ap_remove_item_menu:{target_id}")])
        )
        return

    # ── Give Pokémon prompt ────────────────────────────────────────────────
    if data.startswith("ap_give_poke_prompt:"):
        target_id = int(data.split(":")[1])
        ADMIN_PENDING[user.id] = {"action": "give_pokemon", "target_id": target_id, "step": "name"}
        await query.edit_message_text(
            f"🐾 Give Pokémon to trainer {target_id}\n\nSend Pokémon name.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn(f"ap_trainer_view:{target_id}")])
        )
        return

    # ── Reset Limits ───────────────────────────────────────────────────────
    if data.startswith("ap_reset_limits:"):
        target_id = int(data.split(":")[1])
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute(
            """UPDATE users SET
                safari_last_cycle='', safari_daily_used=0,
                camp_pokemon_id=0, camp_start_time=0, camp_end_time=0,
                camp_cooldown_end=0, camp_gift_schedule='[]', camp_gifts_given=0,
                last_gift_time=0, camp_cooldown_notified=0, active_battle=0
               WHERE user_id=?""",
            (target_id,)
        )
        cur.execute(
            "UPDATE user_pokemon SET in_camp=0, camp_start_time=0, camp_end_time=0 WHERE user_id=? AND in_camp=1",
            (target_id,)
        )
        conn.commit()
        conn.close()
        _clear_battle_lock(target_id)
        info = _ap_get_trainer_full(target_id)
        name = info["trainer_name"] if info else str(target_id)
        _ap_log(user.id, user.first_name or str(user.id), "Reset limits", target_id, name)
        await query.edit_message_text(
            f"✅ All limits reset for {name}.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn(f"ap_trainer_view:{target_id}")])
        )
        return

    # ── Ban menu ───────────────────────────────────────────────────────────
    if data.startswith("ap_ban_menu:"):
        target_id = int(data.split(":")[1])
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🚫 Permanent Ban", callback_data=f"ap_ban_perm:{target_id}"),
             InlineKeyboardButton("⏳ Temp Ban", callback_data=f"ap_ban_temp_prompt:{target_id}")],
            _ap_back_btn(f"ap_trainer_view:{target_id}"),
        ])
        await query.edit_message_text("Select ban type:", reply_markup=kb)
        return

    # ── Permanent Ban ──────────────────────────────────────────────────────
    if data.startswith("ap_ban_perm:"):
        target_id = int(data.split(":")[1])
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute(
            "INSERT OR REPLACE INTO banned_users (user_id, ban_type, banned_by, banned_at, expires_at) VALUES (?,?,?,?,NULL)",
            (target_id, "permanent", user.id, now_str)
        )
        conn.commit()
        conn.close()
        info = _ap_get_trainer_full(target_id)
        name = info["trainer_name"] if info else str(target_id)
        _ap_log(user.id, user.first_name or str(user.id), "Permanent ban", target_id, name)
        await query.edit_message_text(
            f"🚫 {name} has been permanently banned.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn(f"ap_trainer_view:{target_id}")])
        )
        return

    # ── Temp Ban prompt ────────────────────────────────────────────────────
    if data.startswith("ap_ban_temp_prompt:"):
        target_id = int(data.split(":")[1])
        ADMIN_PENDING[user.id] = {"action": "temp_ban", "target_id": target_id}
        await query.edit_message_text(
            f"Enter ban duration in hours for trainer {target_id}.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn(f"ap_ban_menu:{target_id}")])
        )
        return

    # ── Unban ──────────────────────────────────────────────────────────────
    if data.startswith("ap_unban:"):
        target_id = int(data.split(":")[1])
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("DELETE FROM banned_users WHERE user_id = ?", (target_id,))
        conn.commit()
        conn.close()
        info = _ap_get_trainer_full(target_id)
        name = info["trainer_name"] if info else str(target_id)
        _ap_log(user.id, user.first_name or str(user.id), "Unban", target_id, name)
        await query.edit_message_text(
            f"✅ {name} has been unbanned.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn(f"ap_trainer_view:{target_id}")])
        )
        return

    # ── Rewards & Economy ──────────────────────────────────────────────────
    if data == "ap_rewards":
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("💰 Give NovaRupees", callback_data="ap_reward_money_prompt"),
             InlineKeyboardButton("🍬 Give Candy", callback_data="ap_reward_item_prompt:candy")],
            [InlineKeyboardButton("🫐 Give Berry", callback_data="ap_reward_item_prompt:berry"),
             InlineKeyboardButton("💊 Give Vitamin", callback_data="ap_reward_item_prompt:vitamin")],
            [InlineKeyboardButton("⚡ Give Boost", callback_data="ap_reward_item_prompt:boost")],
            [InlineKeyboardButton("🎁 Give All Users NovaRupees", callback_data="ap_global_money_prompt"),
             InlineKeyboardButton("🎁 Give All Users Items", callback_data="ap_global_items_prompt")],
            [InlineKeyboardButton("🎁 Global Gift", callback_data="ap_global_gift_prompt")],
            _ap_back_btn(),
        ])
        await query.edit_message_text("🎁 *Rewards & Economy*\n\nSelect reward action:", parse_mode="Markdown", reply_markup=kb)
        return

    # ── Reward money prompt ────────────────────────────────────────────────
    if data == "ap_reward_money_prompt":
        ADMIN_PENDING[user.id] = {"action": "reward_money_target"}
        await query.edit_message_text(
            "Enter the Trainer ID/username to give NovaRupees to.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_rewards")])
        )
        return

    # ── Reward item prompt ─────────────────────────────────────────────────
    if data.startswith("ap_reward_item_prompt:"):
        col = data.split(":")[1]
        ADMIN_PENDING[user.id] = {"action": "reward_item_target", "col": col}
        await query.edit_message_text(
            f"Enter the Trainer ID/username to give {col.title()} to.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_rewards")])
        )
        return

    # ── Global money prompt ────────────────────────────────────────────────
    if data == "ap_global_money_prompt":
        ADMIN_PENDING[user.id] = {"action": "global_money"}
        await query.edit_message_text(
            "Enter amount of NovaRupees to give to ALL trainers.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_rewards")])
        )
        return

    # ── Global items prompt ────────────────────────────────────────────────
    if data == "ap_global_items_prompt":
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🍬 Candy", callback_data="ap_global_item_confirm:candy"),
             InlineKeyboardButton("🫐 Berry", callback_data="ap_global_item_confirm:berry")],
            [InlineKeyboardButton("💊 Vitamin", callback_data="ap_global_item_confirm:vitamin"),
             InlineKeyboardButton("⚡ Boost", callback_data="ap_global_item_confirm:boost")],
            _ap_back_btn("ap_rewards"),
        ])
        await query.edit_message_text("Select item to give to ALL trainers:", reply_markup=kb)
        return

    # ── Global item confirm ────────────────────────────────────────────────
    if data.startswith("ap_global_item_confirm:"):
        col = data.split(":")[1]
        ADMIN_PENDING[user.id] = {"action": "global_item", "col": col}
        await query.edit_message_text(
            f"Enter amount of {col.title()} to give to ALL trainers.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_global_items_prompt")])
        )
        return

    # ── Global gift prompt ─────────────────────────────────────────────────
    if data == "ap_global_gift_prompt":
        ADMIN_PENDING[user.id] = {"action": "global_gift"}
        await query.edit_message_text(
            "Enter the gift details (e.g. '5000 novarupees 5 candy').\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_rewards")])
        )
        return

    # ── Pokémon Management ─────────────────────────────────────────────────
    if data == "ap_pokemon_mgmt":
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🐾 Give Pokémon", callback_data="ap_give_poke_search"),
             InlineKeyboardButton("📈 Level Up", callback_data="ap_poke_action_search:levelup")],
            [InlineKeyboardButton("✨ Make Shiny", callback_data="ap_poke_action_search:shiny"),
             InlineKeyboardButton("❌ Delete Pokémon", callback_data="ap_poke_action_search:delete")],
            [InlineKeyboardButton("🎯 Set Active", callback_data="ap_poke_action_search:setactive"),
             InlineKeyboardButton("🧬 Edit IVs", callback_data="ap_poke_action_search:editiv")],
            _ap_back_btn(),
        ])
        await query.edit_message_text("🧩 *Pokémon Management*", parse_mode="Markdown", reply_markup=kb)
        return

    # ── Give Pokémon search (find trainer first) ───────────────────────────
    if data == "ap_give_poke_search":
        ADMIN_PENDING[user.id] = {"action": "give_pokemon_find_trainer"}
        await query.edit_message_text(
            "🐾 Give Pokémon\n\nFirst, enter Trainer ID/username.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_pokemon_mgmt")])
        )
        return

    # ── Pokemon action search ──────────────────────────────────────────────
    if data.startswith("ap_poke_action_search:"):
        action = data.split(":")[1]
        ADMIN_PENDING[user.id] = {"action": f"poke_action_{action}_find_trainer"}
        await query.edit_message_text(
            f"Enter Trainer ID/username for Pokémon action [{action}].\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_pokemon_mgmt")])
        )
        return

    # ── Battle Controls ────────────────────────────────────────────────────
    if data == "ap_battles":
        battles = _ap_get_active_battles()
        if battles:
            lines = ["⚔️ *Active Battles*\n"]
            for i, (uid, tname) in enumerate(battles, 1):
                lines.append(f"#{i} — {tname} (ID: {uid})")
            text = "\n".join(lines)
        else:
            text = "⚔️ No active battles right now."
        rows = []
        for uid, tname in battles:
            rows.append([InlineKeyboardButton(f"❌ Force End — {tname}", callback_data=f"ap_force_end_battle:{uid}")])
        rows.append([InlineKeyboardButton("🔄 Reset All Battle Locks", callback_data="ap_reset_all_battles"),
                     InlineKeyboardButton("🧹 Clear Stuck Battles", callback_data="ap_clear_stuck_battles")])
        rows.append(_ap_back_btn())
        await query.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(rows))
        return

    # ── Force end battle ───────────────────────────────────────────────────
    if data.startswith("ap_force_end_battle:"):
        target_id = int(data.split(":")[1])
        _clear_battle_lock(target_id)
        info = _ap_get_trainer_full(target_id)
        name = info["trainer_name"] if info else str(target_id)
        _ap_log(user.id, user.first_name or str(user.id), "Force ended battle", target_id, name)
        await query.edit_message_text(
            f"✅ Battle ended for {name}.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_battles")])
        )
        return

    # ── Reset all battle locks ─────────────────────────────────────────────
    if data == "ap_reset_all_battles":
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("UPDATE users SET active_battle = 0")
        conn.commit()
        conn.close()
        battle_last_activity.clear()
        battle_callback_last.clear()
        _ap_log(user.id, user.first_name or str(user.id), "Reset all battle locks", None, None)
        await query.edit_message_text(
            "✅ All battle locks reset.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_battles")])
        )
        return

    # ── Clear stuck battles ────────────────────────────────────────────────
    if data == "ap_clear_stuck_battles":
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("UPDATE users SET active_battle = 0")
        conn.commit()
        conn.close()
        battle_last_activity.clear()
        battle_callback_last.clear()
        _ap_log(user.id, user.first_name or str(user.id), "Cleared stuck battles", None, None)
        await query.edit_message_text(
            "✅ All stuck battles cleared.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_battles")])
        )
        return

    # ── Redeem Codes ───────────────────────────────────────────────────────
    if data == "ap_codes":
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Create Code", callback_data="ap_create_code_prompt"),
             InlineKeyboardButton("📋 Active Codes", callback_data="ap_list_codes")],
            [InlineKeyboardButton("❌ Delete Code", callback_data="ap_delete_code_prompt"),
             InlineKeyboardButton("📊 Code Stats", callback_data="ap_code_stats")],
            _ap_back_btn(),
        ])
        await query.edit_message_text("🎟 *Redeem Manager*", parse_mode="Markdown", reply_markup=kb)
        return

    # ── Create Code prompt ─────────────────────────────────────────────────
    if data == "ap_create_code_prompt":
        ADMIN_PENDING[user.id] = {"action": "create_code"}
        await query.edit_message_text(
            "➕ Create Redeem Code\n\nSend rewards in format:\n5000 novarupees\n5 candy\n10 great\nLimit 100\ncode: MYCODE  (optional)\n\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_codes")])
        )
        return

    # ── List Active Codes ──────────────────────────────────────────────────
    if data == "ap_list_codes":
        codes = _ap_get_codes()
        if not codes:
            await query.edit_message_text(
                "📋 No active codes.",
                reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_codes")])
            )
            return
        lines = ["📋 Active Redeem Codes\n"]
        for code, rewards_json, usage_count, usage_limit, created_at in codes[:20]:
            limit_str = str(usage_limit) if usage_limit else "∞"
            status = "🟢" if (usage_limit is None or usage_count < usage_limit) else "🔴"
            try:
                r = json.loads(rewards_json)
                parts = []
                if r.get("novarupees"): parts.append(f"{r['novarupees']} NR")
                for bt, qty in r.get("balls", {}).items(): parts.append(f"{qty}x {bt}")
                reward_str = ", ".join(parts) or "—"
            except Exception:
                reward_str = "—"
            lines.append(f"{status} {code}\n  Used: {usage_count}/{limit_str}\n  Rewards: {reward_str}")
        await query.edit_message_text(
            "\n\n".join(lines),
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_codes")])
        )
        return

    # ── Delete Code prompt ─────────────────────────────────────────────────
    if data == "ap_delete_code_prompt":
        ADMIN_PENDING[user.id] = {"action": "delete_code"}
        await query.edit_message_text(
            "Enter the code to delete/expire.\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_codes")])
        )
        return

    # ── Code Stats ─────────────────────────────────────────────────────────
    if data == "ap_code_stats":
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*), SUM(usage_count), SUM(usage_limit) FROM redeem_codes")
        row = cur.fetchone()
        conn.close()
        total = row[0] or 0
        redeemed = row[1] or 0
        available = row[2] or 0
        text = (
            f"📊 Code Statistics\n\n"
            f"Total Codes: {total}\n"
            f"Total Redeems: {redeemed}\n"
            f"Total Slots: {available}"
        )
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_codes")])
        )
        return

    # ── Statistics Panel ───────────────────────────────────────────────────
    if data == "ap_stats":
        stats = _ap_get_stats()
        text = (
            "📊 *Live Statistics*\n\n"
            f"👥 Trainers: {stats['trainers']:,}\n"
            f"🐾 Pokémon: {stats['pokemon']:,}\n"
            f"⚔️ Active Battles: {stats['battles']}\n"
            f"🎁 Codes Redeemed: {stats['codes_redeemed']:,}\n"
            f"🏕 Active Camps: {stats['camps']}\n"
            f"🦁 Safari Visits Today: {stats['safari_visits']}"
        )
        await query.edit_message_text(
            text, parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🔄 Refresh", callback_data="ap_stats")],
                _ap_back_btn(),
            ])
        )
        return

    # ── Maintenance Panel ──────────────────────────────────────────────────
    if data == "ap_maintenance":
        maint = _ap_get_maintenance_mode()
        status = "🔒 ON" if maint else "🔓 OFF"
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔒 Enable Maintenance", callback_data="ap_maint_on"),
             InlineKeyboardButton("🔓 Disable Maintenance", callback_data="ap_maint_off")],
            [InlineKeyboardButton("📢 Broadcast", callback_data="ap_broadcast_prompt"),
             InlineKeyboardButton("🧹 Clear Cache", callback_data="ap_clear_cache")],
            [InlineKeyboardButton("💾 DB Backup Info", callback_data="ap_db_info")],
            _ap_back_btn(),
        ])
        await query.edit_message_text(
            f"🛠 *Maintenance Panel*\n\nMaintenance Mode: {status}",
            parse_mode="Markdown", reply_markup=kb
        )
        return

    # ── Maintenance ON/OFF ─────────────────────────────────────────────────
    if data == "ap_maint_on":
        _ap_set_maintenance_mode(True)
        _ap_log(user.id, user.first_name or str(user.id), "Enabled maintenance mode", None, None)
        await query.edit_message_text(
            "🔒 Maintenance mode ENABLED.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_maintenance")])
        )
        return

    if data == "ap_maint_off":
        _ap_set_maintenance_mode(False)
        _ap_log(user.id, user.first_name or str(user.id), "Disabled maintenance mode", None, None)
        await query.edit_message_text(
            "🔓 Maintenance mode DISABLED.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_maintenance")])
        )
        return

    # ── Clear cache (in-memory) ────────────────────────────────────────────
    if data == "ap_clear_cache":
        battle_last_activity.clear()
        battle_callback_last.clear()
        hunt_processing.clear()
        _ap_log(user.id, user.first_name or str(user.id), "Cleared in-memory cache", None, None)
        await query.edit_message_text(
            "🧹 In-memory cache cleared.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_maintenance")])
        )
        return

    # ── DB Info ────────────────────────────────────────────────────────────
    if data == "ap_db_info":
        import os
        size = 0
        try:
            size = os.path.getsize("trainers.db") // 1024
        except Exception:
            pass
        text = (
            f"💾 Database Info\n\n"
            f"File: trainers.db\n"
            f"Size: {size} KB\n\n"
            f"Use a file manager or SCP to download for backup."
        )
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_maintenance")])
        )
        return

    # ── Broadcast prompt ───────────────────────────────────────────────────
    if data == "ap_broadcast_prompt":
        ADMIN_PENDING[user.id] = {"action": "broadcast"}
        await query.edit_message_text(
            "📢 *Broadcast*\n\nSend the message you want to broadcast to all trainers.\nSend /cancel to abort.",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_maintenance")])
        )
        return

    # ── Admin Logs ─────────────────────────────────────────────────────────
    if data.startswith("ap_logs:"):
        page = int(data.split(":")[1])
        conn = _ap_db()
        cur = conn.cursor()
        per_page = 10
        offset = (page - 1) * per_page
        cur.execute(
            "SELECT admin_name, action, target_name, logged_at FROM admin_logs ORDER BY id DESC LIMIT ? OFFSET ?",
            (per_page, offset)
        )
        rows = cur.fetchall()
        cur.execute("SELECT COUNT(*) FROM admin_logs")
        total = cur.fetchone()[0]
        conn.close()

        if not rows:
            await query.edit_message_text(
                "📜 No admin logs yet.",
                reply_markup=InlineKeyboardMarkup([_ap_back_btn()])
            )
            return

        total_pages = max(1, (total + per_page - 1) // per_page)
        lines = [f"📜 Admin Logs (Page {page}/{total_pages})\n"]
        for aname, action, tname, logged_at in rows:
            lines.append(f"• {logged_at}\n  Admin: {aname}\n  Action: {action}\n  Target: {tname or '—'}")

        nav = []
        if page > 1:
            nav.append(InlineKeyboardButton("⬅️", callback_data=f"ap_logs:{page-1}"))
        if page < total_pages:
            nav.append(InlineKeyboardButton("➡️", callback_data=f"ap_logs:{page+1}"))
        kb_rows = []
        if nav:
            kb_rows.append(nav)
        kb_rows.append(_ap_back_btn())
        await query.edit_message_text(
            "\n\n".join(lines),
            reply_markup=InlineKeyboardMarkup(kb_rows)
        )
        return

    # ── Punishment ─────────────────────────────────────────────────────────
    if data == "ap_punishment":
        ADMIN_PENDING[user.id] = {"action": "punish_find_trainer"}
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("⚠️ Warning", callback_data="ap_punish_prompt:warning"),
             InlineKeyboardButton("🔇 Mute", callback_data="ap_punish_prompt:mute")],
            [InlineKeyboardButton("⏳ Temp Ban", callback_data="ap_punish_prompt:tempban"),
             InlineKeyboardButton("❌ Perm Ban", callback_data="ap_punish_prompt:permban")],
            _ap_back_btn(),
        ])
        await query.edit_message_text("⚠️ *Punishment System*\n\nSelect punishment type:", parse_mode="Markdown", reply_markup=kb)
        return

    # ── Punish prompt ──────────────────────────────────────────────────────
    if data.startswith("ap_punish_prompt:"):
        ptype = data.split(":")[1]
        ADMIN_PENDING[user.id] = {"action": f"punish_{ptype}"}
        await query.edit_message_text(
            f"Enter Trainer ID/username to apply [{ptype}].\nSend /cancel to abort.",
            reply_markup=InlineKeyboardMarkup([_ap_back_btn("ap_punishment")])
        )
        return


# ── Admin Panel text message handler ──────────────────────────────────────────

async def ap_message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handles text input for multi-step admin panel flows."""
    user = update.effective_user
    if user.id not in ADMIN_PENDING:
        return
    pending = ADMIN_PENDING.get(user.id)
    if not pending:
        return

    text = (update.message.text or "").strip()

    # Cancel
    if text.lower() == "/cancel":
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text("↩️ Action cancelled.", reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("🔙 Back to Admin Panel", callback_data="ap_main")
        ]]))
        return

    action = pending.get("action")

    # ── Add Admin ──────────────────────────────────────────────────────────
    if action == "add_admin":
        try:
            new_id = int(text)
        except ValueError:
            await update.message.reply_text("❌ Invalid ID. Send a numeric Telegram ID.")
            return
        # Try to get username from DB
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("SELECT username, trainer_name FROM users WHERE user_id = ?", (new_id,))
        row = cur.fetchone()
        uname = row[0] if row else None
        fname = row[1] if row else str(new_id)
        cur.execute("INSERT OR IGNORE INTO admins (user_id) VALUES (?)", (new_id,))
        cur.execute(
            "INSERT OR REPLACE INTO admin_details (user_id, username, first_name) VALUES (?,?,?)",
            (new_id, uname, fname)
        )
        conn.commit()
        conn.close()
        if new_id not in ADMIN_IDS:
            ADMIN_IDS.append(new_id)
        _ap_log(user.id, user.first_name or str(user.id), f"Added admin ID:{new_id}", new_id, fname)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Admin added: {fname} (ID: {new_id})")
        return

    # ── Add Head Admin (owner only) ────────────────────────────────────────
    if action == "add_head_admin":
        if not _ap_is_owner(user.id):
            ADMIN_PENDING.pop(user.id, None)
            await update.message.reply_text("❌ Only bot owners can manage Head Admins.")
            return
        try:
            new_id = int(text)
        except ValueError:
            await update.message.reply_text("❌ Invalid ID. Send a numeric Telegram ID.")
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("SELECT username, trainer_name FROM users WHERE user_id = ?", (new_id,))
        row = cur.fetchone()
        uname = row[0] if row else None
        fname = row[1] if row else str(new_id)
        cur.execute("INSERT OR IGNORE INTO head_admins (user_id) VALUES (?)", (new_id,))
        cur.execute(
            "INSERT OR REPLACE INTO head_admin_details (user_id, username, first_name) VALUES (?,?,?)",
            (new_id, uname, fname)
        )
        conn.commit()
        conn.close()
        _ap_log(user.id, user.first_name or str(user.id), f"Added head admin ID:{new_id}", new_id, fname)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Head Admin added: {fname} (ID: {new_id})")
        return

    # ── Trainer Lookup ─────────────────────────────────────────────────────
    if action == "lookup":
        info = _ap_lookup_user(text)
        if not info:
            await update.message.reply_text("❌ Trainer not found. Try again or /cancel.")
            return
        ADMIN_PENDING.pop(user.id, None)
        full = _ap_get_trainer_full(info["user_id"])
        if not full:
            await update.message.reply_text("❌ Trainer data not found.")
            return
        banned = _ap_is_banned(info["user_id"])
        ban_status = "🚫 BANNED" if banned else "✅ Active"
        uname = f"@{full['username']}" if full.get("username") else "N/A"
        msg_text = (
            f"👤 Trainer: {full['trainer_name']}\n"
            f"🆔 ID: {full['user_id']}\n"
            f"📛 Username: {uname}\n"
            f"🗺 Region: {full['region']}\n"
            f"💰 NovaRupees: {full['balance']:,}\n"
            f"🐾 Pokémon: {full['poke_count']}\n"
            f"Status: {ban_status}"
        )
        tid = info["user_id"]
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("➕ Add Money", callback_data=f"ap_add_money:{tid}"),
             InlineKeyboardButton("➖ Remove Money", callback_data=f"ap_remove_money:{tid}")],
            [InlineKeyboardButton("🎁 Give Item", callback_data=f"ap_give_item_menu:{tid}"),
             InlineKeyboardButton("🐾 Give Pokémon", callback_data=f"ap_give_poke_prompt:{tid}")],
            [InlineKeyboardButton("🚫 Ban", callback_data=f"ap_ban_menu:{tid}"),
             InlineKeyboardButton("✅ Unban", callback_data=f"ap_unban:{tid}")],
            [InlineKeyboardButton("🔄 Reset Limits", callback_data=f"ap_reset_limits:{tid}"),
             InlineKeyboardButton("🎒 Inventory", callback_data=f"ap_inv_view:{tid}")],
            _ap_back_btn("ap_user_mgmt"),
        ])
        await update.message.reply_text(msg_text, reply_markup=kb)
        return

    # ── Add Money ──────────────────────────────────────────────────────────
    if action == "add_money":
        target_id = pending["target_id"]
        try:
            amount = int(text)
            if amount <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a positive integer amount.")
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("UPDATE users SET nova_rupee = COALESCE(nova_rupee,0) + ? WHERE user_id = ?", (amount, target_id))
        conn.commit()
        conn.close()
        info = _ap_get_trainer_full(target_id)
        name = info["trainer_name"] if info else str(target_id)
        _ap_log(user.id, user.first_name or str(user.id), f"Added {amount} NovaRupees", target_id, name)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Added {amount:,} NovaRupees to {name}.")
        return

    # ── Remove Money ───────────────────────────────────────────────────────
    if action == "remove_money":
        target_id = pending["target_id"]
        try:
            amount = int(text)
            if amount <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a positive integer amount.")
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("UPDATE users SET nova_rupee = MAX(0, COALESCE(nova_rupee,0) - ?) WHERE user_id = ?", (amount, target_id))
        conn.commit()
        conn.close()
        info = _ap_get_trainer_full(target_id)
        name = info["trainer_name"] if info else str(target_id)
        _ap_log(user.id, user.first_name or str(user.id), f"Removed {amount} NovaRupees", target_id, name)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Removed {amount:,} NovaRupees from {name}.")
        return

    # ── Give Item ──────────────────────────────────────────────────────────
    if action == "give_item":
        target_id = pending["target_id"]
        col = pending["col"]
        try:
            amount = int(text)
            if amount <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a positive integer amount.")
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute(f"UPDATE users SET {col} = COALESCE({col},0) + ? WHERE user_id = ?", (amount, target_id))
        conn.commit()
        conn.close()
        info = _ap_get_trainer_full(target_id)
        name = info["trainer_name"] if info else str(target_id)
        _ap_log(user.id, user.first_name or str(user.id), f"Gave {amount}x {col}", target_id, name)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Gave {amount}x {col.replace('_',' ').title()} to {name}.")
        return

    # ── Remove Item ────────────────────────────────────────────────────────
    if action == "remove_item":
        target_id = pending["target_id"]
        col = pending["col"]
        try:
            amount = int(text)
            if amount <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a positive integer amount.")
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute(f"UPDATE users SET {col} = MAX(0, COALESCE({col},0) - ?) WHERE user_id = ?", (amount, target_id))
        conn.commit()
        conn.close()
        info = _ap_get_trainer_full(target_id)
        name = info["trainer_name"] if info else str(target_id)
        _ap_log(user.id, user.first_name or str(user.id), f"Removed {amount}x {col}", target_id, name)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Removed {amount}x {col.replace('_',' ').title()} from {name}.")
        return

    # ── Give Pokémon (find trainer) ────────────────────────────────────────
    if action == "give_pokemon_find_trainer":
        info = _ap_lookup_user(text)
        if not info:
            await update.message.reply_text("❌ Trainer not found. Try again or /cancel.")
            return
        ADMIN_PENDING[user.id] = {"action": "give_pokemon", "target_id": info["user_id"], "step": "name"}
        await update.message.reply_text(
            f"✅ Found: {info['trainer_name']}\n\nNow enter the Pokémon name to give."
        )
        return

    # ── Give Pokémon flow ──────────────────────────────────────────────────
    if action == "give_pokemon":
        target_id = pending["target_id"]
        step = pending.get("step", "name")

        if step == "name":
            pending["poke_name"] = text.capitalize()
            pending["step"] = "level"
            ADMIN_PENDING[user.id] = pending
            await update.message.reply_text(f"Pokémon: {pending['poke_name']}\n\nNow enter the level (1–100).")
            return
        if step == "level":
            try:
                lvl = int(text)
                if not (1 <= lvl <= 100):
                    raise ValueError
            except ValueError:
                await update.message.reply_text("❌ Enter a level between 1 and 100.")
                return
            pending["level"] = lvl
            pending["step"] = "nature"
            ADMIN_PENDING[user.id] = pending
            await update.message.reply_text(f"Level: {lvl}\n\nEnter nature (e.g. Jolly) or 'random'.")
            return
        if step == "nature":
            nature = text.capitalize()
            if nature.lower() == "random":
                nature = random.choice(list(NATURES.keys()))
            if nature not in NATURES:
                await update.message.reply_text(f"❌ Unknown nature '{nature}'. Try again or type 'random'.")
                return
            pending["nature"] = nature
            pending["step"] = "shiny"
            ADMIN_PENDING[user.id] = pending
            await update.message.reply_text(f"Nature: {nature}\n\nShiny? (yes/no)")
            return
        if step == "shiny":
            shiny = text.lower() in ("yes", "y", "true", "1")
            pending["shiny"] = shiny
            pending["step"] = "confirm"
            ADMIN_PENDING[user.id] = pending
            shiny_str = "✨ Shiny" if shiny else "Normal"
            await update.message.reply_text(
                f"Ready to give:\n\n"
                f"Pokémon: {pending['poke_name']}\n"
                f"Level: {pending['level']}\n"
                f"Nature: {pending['nature']}\n"
                f"Form: {shiny_str}\n\n"
                f"Type 'confirm' to proceed or /cancel."
            )
            return
        if step == "confirm":
            if text.lower() != "confirm":
                await update.message.reply_text("Type 'confirm' to proceed or /cancel to abort.")
                return
            # Insert pokemon
            poke_name = pending["poke_name"]
            level = pending["level"]
            nature = pending["nature"]
            shiny = pending["shiny"]
            ivs = generate_random_ivs()
            shiny_prefix = "✨" if shiny else ""
            display_name = f"{shiny_prefix}{poke_name}"
            conn = _ap_db()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO user_pokemon
                (user_id, pokemon_id, pokemon_name, level, nature, iv_hp, iv_atk, iv_def, iv_spa, iv_spd, iv_spe, is_active)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,0)
            """, (target_id, poke_name.lower(), display_name, level, nature,
                  ivs["hp"], ivs["attack"], ivs["defense"],
                  ivs["special-attack"], ivs["special-defense"], ivs["speed"]))
            conn.commit()
            conn.close()
            info = _ap_get_trainer_full(target_id)
            name = info["trainer_name"] if info else str(target_id)
            _ap_log(user.id, user.first_name or str(user.id),
                    f"Gave Pokémon {display_name} Lv{level}", target_id, name)
            ADMIN_PENDING.pop(user.id, None)
            await update.message.reply_text(f"✅ Gave {display_name} Lv{level} to {name}!")
            # Notify target
            try:
                await context.bot.send_message(
                    chat_id=target_id,
                    text=f"🎁 You received {display_name} Lv{level} ({nature}) from an Admin!"
                )
            except Exception:
                pass
            return

    # ── Poke action: find trainer ──────────────────────────────────────────
    for pa in ["levelup", "shiny", "delete", "setactive", "editiv"]:
        if action == f"poke_action_{pa}_find_trainer":
            info = _ap_lookup_user(text)
            if not info:
                await update.message.reply_text("❌ Trainer not found. Try again or /cancel.")
                return
            ADMIN_PENDING[user.id] = {"action": f"poke_action_{pa}", "target_id": info["user_id"]}
            await update.message.reply_text(
                f"Found: {info['trainer_name']}\n\nEnter Pokémon DB ID (from /novapoke) for action [{pa}]."
            )
            return

    # ── Poke action: execute ───────────────────────────────────────────────
    for pa, desc in [("levelup", "leveled up"), ("shiny", "made shiny"),
                     ("delete", "deleted"), ("setactive", "set as active"), ("editiv", "IVs edited")]:
        if action == f"poke_action_{pa}":
            target_id = pending["target_id"]
            try:
                poke_db_id = int(text)
            except ValueError:
                await update.message.reply_text("❌ Enter a numeric Pokémon DB ID.")
                return
            conn = _ap_db()
            cur = conn.cursor()
            cur.execute("SELECT pokemon_name, level FROM user_pokemon WHERE id = ? AND user_id = ?", (poke_db_id, target_id))
            prow = cur.fetchone()
            if not prow:
                conn.close()
                await update.message.reply_text("❌ Pokémon not found for that trainer.")
                return
            pname, plevel = prow
            if pa == "levelup":
                new_level = min(100, (plevel or 1) + 1)
                cur.execute("UPDATE user_pokemon SET level = ? WHERE id = ?", (new_level, poke_db_id))
                result_msg = f"✅ {pname} leveled up to {new_level}!"
            elif pa == "shiny":
                shiny_name = f"✨{pname.lstrip('✨')}"
                cur.execute("UPDATE user_pokemon SET pokemon_name = ? WHERE id = ?", (shiny_name, poke_db_id))
                result_msg = f"✅ {pname} is now {shiny_name}!"
            elif pa == "delete":
                cur.execute("DELETE FROM user_pokemon WHERE id = ?", (poke_db_id,))
                result_msg = f"✅ {pname} has been deleted."
            elif pa == "setactive":
                cur.execute("UPDATE user_pokemon SET is_active = 0 WHERE user_id = ?", (target_id,))
                cur.execute("UPDATE user_pokemon SET is_active = 1 WHERE id = ?", (poke_db_id,))
                cur.execute("UPDATE users SET active_pokemon_id = ? WHERE user_id = ?", (poke_db_id, target_id))
                result_msg = f"✅ {pname} set as active Pokémon!"
            elif pa == "editiv":
                new_ivs = generate_random_ivs()
                cur.execute(
                    "UPDATE user_pokemon SET iv_hp=?,iv_atk=?,iv_def=?,iv_spa=?,iv_spd=?,iv_spe=? WHERE id=?",
                    (new_ivs["hp"], new_ivs["attack"], new_ivs["defense"],
                     new_ivs["special-attack"], new_ivs["special-defense"], new_ivs["speed"], poke_db_id)
                )
                result_msg = f"✅ {pname}'s IVs have been randomized."
            conn.commit()
            conn.close()
            info = _ap_get_trainer_full(target_id)
            name = info["trainer_name"] if info else str(target_id)
            _ap_log(user.id, user.first_name or str(user.id), f"Poke action {pa}: {pname}", target_id, name)
            ADMIN_PENDING.pop(user.id, None)
            await update.message.reply_text(result_msg)
            return

    # ── Reward money: target ───────────────────────────────────────────────
    if action == "reward_money_target":
        info = _ap_lookup_user(text)
        if not info:
            await update.message.reply_text("❌ Trainer not found. Try again or /cancel.")
            return
        ADMIN_PENDING[user.id] = {"action": "reward_money_amount", "target_id": info["user_id"],
                                   "target_name": info["trainer_name"]}
        await update.message.reply_text(
            f"Found: {info['trainer_name']}\n\nEnter amount of NovaRupees to give."
        )
        return

    # ── Reward money: amount ───────────────────────────────────────────────
    if action == "reward_money_amount":
        target_id = pending["target_id"]
        target_name = pending["target_name"]
        try:
            amount = int(text)
            if amount <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a positive integer.")
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("UPDATE users SET nova_rupee = COALESCE(nova_rupee,0) + ? WHERE user_id = ?", (amount, target_id))
        conn.commit()
        conn.close()
        _ap_log(user.id, user.first_name or str(user.id), f"Gave {amount} NovaRupees", target_id, target_name)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Gave {amount:,} NovaRupees to {target_name}.")
        return

    # ── Reward item: target ────────────────────────────────────────────────
    if action == "reward_item_target":
        col = pending["col"]
        info = _ap_lookup_user(text)
        if not info:
            await update.message.reply_text("❌ Trainer not found. Try again or /cancel.")
            return
        ADMIN_PENDING[user.id] = {"action": "reward_item_amount", "target_id": info["user_id"],
                                   "target_name": info["trainer_name"], "col": col}
        await update.message.reply_text(
            f"Found: {info['trainer_name']}\n\nEnter amount of {col.title()} to give."
        )
        return

    # ── Reward item: amount ────────────────────────────────────────────────
    if action == "reward_item_amount":
        target_id = pending["target_id"]
        target_name = pending["target_name"]
        col = pending["col"]
        try:
            amount = int(text)
            if amount <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a positive integer.")
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute(f"UPDATE users SET {col} = COALESCE({col},0) + ? WHERE user_id = ?", (amount, target_id))
        conn.commit()
        conn.close()
        _ap_log(user.id, user.first_name or str(user.id), f"Gave {amount}x {col}", target_id, target_name)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Gave {amount}x {col.title()} to {target_name}.")
        return

    # ── Global money ───────────────────────────────────────────────────────
    if action == "global_money":
        try:
            amount = int(text)
            if amount <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a positive integer.")
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("UPDATE users SET nova_rupee = COALESCE(nova_rupee,0) + ?", (amount,))
        affected = cur.rowcount
        conn.commit()
        conn.close()
        _ap_log(user.id, user.first_name or str(user.id), f"Global gave {amount} NovaRupees to all ({affected} trainers)", None, None)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Gave {amount:,} NovaRupees to all {affected} trainers.")
        return

    # ── Global item ────────────────────────────────────────────────────────
    if action == "global_item":
        col = pending["col"]
        try:
            amount = int(text)
            if amount <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a positive integer.")
            return
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute(f"UPDATE users SET {col} = COALESCE({col},0) + ?", (amount,))
        affected = cur.rowcount
        conn.commit()
        conn.close()
        _ap_log(user.id, user.first_name or str(user.id), f"Global gave {amount}x {col} to all ({affected})", None, None)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Gave {amount}x {col.title()} to all {affected} trainers.")
        return

    # ── Broadcast ──────────────────────────────────────────────────────────
    if action == "broadcast":
        broadcast_msg = text
        ADMIN_PENDING.pop(user.id, None)
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("SELECT user_id FROM users")
        all_users = [row[0] for row in cur.fetchall()]
        conn.close()
        total = len(all_users)
        progress_msg = await update.message.reply_text(f"📢 Sending...\n0/{total}")
        sent_count = 0
        for i, uid in enumerate(all_users):
            try:
                await context.bot.send_message(chat_id=uid, text=f"📢 Admin Broadcast:\n\n{broadcast_msg}")
                sent_count += 1
            except Exception:
                pass
            if (i + 1) % 50 == 0:
                try:
                    await progress_msg.edit_text(f"📢 Sending...\n{i+1}/{total}")
                except Exception:
                    pass
            await asyncio.sleep(0.05)
        _ap_log(user.id, user.first_name or str(user.id), f"Broadcast to {sent_count}/{total} trainers", None, None)
        try:
            await progress_msg.edit_text(f"✅ Broadcast sent successfully to {sent_count}/{total} trainers.")
        except Exception:
            await update.message.reply_text(f"✅ Broadcast complete: {sent_count}/{total} delivered.")
        return

    # ── Delete code ────────────────────────────────────────────────────────
    if action == "delete_code":
        code_input = text.upper()
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute("SELECT usage_count, usage_limit FROM redeem_codes WHERE code = ?", (code_input,))
        row = cur.fetchone()
        if not row:
            conn.close()
            await update.message.reply_text(f"❌ Code {code_input} not found.")
            return
        usage_count, usage_limit = row
        new_limit = usage_count if usage_count > 0 else 0
        cur.execute("UPDATE redeem_codes SET usage_limit = ? WHERE code = ?", (new_limit, code_input))
        conn.commit()
        conn.close()
        _ap_log(user.id, user.first_name or str(user.id), f"Deleted/expired code {code_input}", None, None)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ Code {code_input} has been expired/deleted.")
        return

    # ── Create code ────────────────────────────────────────────────────────
    if action == "create_code":
        parsed = parse_gencode_text(text)
        if parsed["error"]:
            await update.message.reply_text(parsed["error"])
            return
        mode = parsed["mode"]
        rewards = parsed["rewards"]
        limit = parsed["limit"]
        if mode == "fix":
            code = parsed["custom_code"]
        else:
            code = generate_random_code()
        rewards_json = json.dumps(rewards)
        conn = _ap_db()
        cur = conn.cursor()
        try:
            cur.execute(
                "INSERT INTO redeem_codes (code, rewards, usage_count, usage_limit, created_by, created_at) VALUES (?,?,0,?,?,?)",
                (code, rewards_json, limit, user.id, int(time.time()))
            )
        except Exception:
            cur.execute(
                "UPDATE redeem_codes SET rewards=?, usage_count=0, usage_limit=?, created_by=?, created_at=? WHERE code=?",
                (rewards_json, limit, user.id, int(time.time()), code)
            )
        conn.commit()
        conn.close()
        _ap_log(user.id, user.first_name or str(user.id), f"Created code {code}", None, None)
        ADMIN_PENDING.pop(user.id, None)
        msg = build_gencode_success_msg(code, rewards, limit)
        await update.message.reply_text(msg, parse_mode="HTML")
        return

    # ── Temp ban ───────────────────────────────────────────────────────────
    if action == "temp_ban":
        target_id = pending["target_id"]
        try:
            hours = int(text)
            if hours <= 0:
                raise ValueError
        except ValueError:
            await update.message.reply_text("❌ Enter a positive number of hours.")
            return
        expires = int(time.time()) + hours * 3600
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        conn = _ap_db()
        cur = conn.cursor()
        cur.execute(
            "INSERT OR REPLACE INTO banned_users (user_id, ban_type, banned_by, banned_at, expires_at) VALUES (?,?,?,?,?)",
            (target_id, "temporary", user.id, now_str, expires)
        )
        conn.commit()
        conn.close()
        info = _ap_get_trainer_full(target_id)
        name = info["trainer_name"] if info else str(target_id)
        _ap_log(user.id, user.first_name or str(user.id), f"Temp ban {hours}h", target_id, name)
        ADMIN_PENDING.pop(user.id, None)
        await update.message.reply_text(f"✅ {name} banned for {hours} hours.")
        return

    # ── Punish: find trainer ───────────────────────────────────────────────
    for ptype in ["warning", "mute", "tempban", "permban"]:
        if action == f"punish_{ptype}":
            info = _ap_lookup_user(text)
            if not info:
                await update.message.reply_text("❌ Trainer not found. Try again or /cancel.")
                return
            target_id = info["user_id"]
            name = info["trainer_name"]
            if ptype == "warning":
                _ap_log(user.id, user.first_name or str(user.id), "Warning issued", target_id, name)
                ADMIN_PENDING.pop(user.id, None)
                await update.message.reply_text(f"⚠️ Warning issued to {name}.")
                try:
                    await context.bot.send_message(chat_id=target_id,
                        text=f"⚠️ You have received a warning from an admin.")
                except Exception:
                    pass
                return
            elif ptype == "mute":
                now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
                conn = _ap_db()
                cur = conn.cursor()
                cur.execute(
                    "INSERT OR REPLACE INTO muted_users (user_id, muted_by, muted_at) VALUES (?,?,?)",
                    (target_id, user.id, now_str)
                )
                conn.commit()
                conn.close()
                _ap_log(user.id, user.first_name or str(user.id), "Muted", target_id, name)
                ADMIN_PENDING.pop(user.id, None)
                await update.message.reply_text(f"🔇 {name} has been muted.")
                return
            elif ptype == "permban":
                now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
                conn = _ap_db()
                cur = conn.cursor()
                cur.execute(
                    "INSERT OR REPLACE INTO banned_users (user_id, ban_type, banned_by, banned_at, expires_at) VALUES (?,?,?,?,NULL)",
                    (target_id, "permanent", user.id, now_str)
                )
                conn.commit()
                conn.close()
                _ap_log(user.id, user.first_name or str(user.id), "Permanent ban", target_id, name)
                ADMIN_PENDING.pop(user.id, None)
                await update.message.reply_text(f"❌ {name} permanently banned.")
                return
            elif ptype == "tempban":
                ADMIN_PENDING[user.id] = {"action": "temp_ban", "target_id": target_id}
                await update.message.reply_text(f"Found: {name}\n\nEnter ban duration in hours.")
                return

    # ── Global gift ────────────────────────────────────────────────────────
    if action == "global_gift":
        # Simple parse: "5000 novarupees 5 candy"
        parts = text.lower().split()
        nova = 0
        candy = 0
        berry = 0
        vitamin = 0
        boost = 0
        i = 0
        while i < len(parts) - 1:
            try:
                qty = int(parts[i])
                item = parts[i + 1]
                if item in ("novarupees", "novarupee", "rupees"):
                    nova = qty
                elif item == "candy":
                    candy = qty
                elif item == "berry":
                    berry = qty
                elif item == "vitamin":
                    vitamin = qty
                elif item == "boost":
                    boost = qty
                i += 2
            except Exception:
                i += 1
        conn = _ap_db()
        cur = conn.cursor()
        if nova > 0:
            cur.execute("UPDATE users SET nova_rupee = COALESCE(nova_rupee,0) + ?", (nova,))
        if candy > 0:
            cur.execute("UPDATE users SET candy = COALESCE(candy,0) + ?", (candy,))
        if berry > 0:
            cur.execute("UPDATE users SET berry = COALESCE(berry,0) + ?", (berry,))
        if vitamin > 0:
            cur.execute("UPDATE users SET vitamin = COALESCE(vitamin,0) + ?", (vitamin,))
        if boost > 0:
            cur.execute("UPDATE users SET boost = COALESCE(boost,0) + ?", (boost,))
        conn.commit()
        conn.close()
        _ap_log(user.id, user.first_name or str(user.id),
                f"Global gift: {nova}NR {candy}candy {berry}berry {vitamin}vit {boost}boost", None, None)
        ADMIN_PENDING.pop(user.id, None)
        summary = []
        if nova: summary.append(f"{nova:,} NovaRupees")
        if candy: summary.append(f"{candy} Candy")
        if berry: summary.append(f"{berry} Berry")
        if vitamin: summary.append(f"{vitamin} Vitamin")
        if boost: summary.append(f"{boost} Boost")
        await update.message.reply_text(f"✅ Global gift sent!\n" + "\n".join(summary) if summary else "⚠️ No valid items parsed.")
        return

# ── End of Admin Panel System ──────────────────────────────────────────────────


def main() -> None:
    """Run the bot."""
    init_db()

    application = Application.builder().token(BOT_TOKEN).post_init(setup_commands).build()

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            ASK_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_name)],
            CHOOSE_STARTER: [
                CallbackQueryHandler(confirm_starter_prompt, pattern="^starter_"),
                CallbackQueryHandler(choose_starter, pattern="^confirm_"),
                CallbackQueryHandler(back_to_starter_menu, pattern="^back_starter"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    application.add_handler(conv_handler)
    application.add_handler(CommandHandler("Travel", travel))
    application.add_handler(CallbackQueryHandler(travel_callback, pattern="^region_"))
    application.add_handler(CommandHandler("hunt", hunt))

    # ── Safari Zone Handlers ───────────────────────────────────────────────
    application.add_handler(CommandHandler("safari", safari_cmd))
    application.add_handler(CommandHandler("exit", exit_safari))
    application.add_handler(CallbackQueryHandler(safari_enter_callback,     pattern="^safari_enter_"))
    application.add_handler(CallbackQueryHandler(safari_catch_menu_callback, pattern="^safari_catch_menu_"))
    application.add_handler(CallbackQueryHandler(safari_rock_callback,       pattern="^safari_rock$"))
    application.add_handler(CallbackQueryHandler(safari_bait_callback,       pattern="^safari_bait$"))
    application.add_handler(CallbackQueryHandler(safari_throw_ball_callback, pattern="^safari_throw_ball$"))
    application.add_handler(CallbackQueryHandler(safari_run_callback,        pattern="^safari_run$"))
    # ── End Safari Zone Handlers ───────────────────────────────────────────
    application.add_handler(CommandHandler("inventory", inventory))
    application.add_handler(CallbackQueryHandler(inventory_callback, pattern="^inv_"))
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(CommandHandler("camp", camp_cmd))
    application.add_handler(CommandHandler("leavecamp", leavecamp))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & filters.REPLY, camp_name_reply))
    application.add_handler(CallbackQueryHandler(camp_pick_callback, pattern="^camp_pick:"))
    application.add_handler(CallbackQueryHandler(camp_page_callback, pattern="^camp_page:"))
    application.add_handler(CallbackQueryHandler(camp_yes_callback, pattern="^camp_yes$"))
    application.add_handler(CommandHandler("evolve", evolve))
    application.add_handler(CommandHandler("release", release_cmd))
    application.add_handler(CallbackQueryHandler(sstats_callback, pattern="^sstats_"))
    application.add_handler(CallbackQueryHandler(sstats_callback, pattern="^stats_select:"))
    application.add_handler(CallbackQueryHandler(sstats_callback, pattern="^stats_selectpage:"))
    application.add_handler(CallbackQueryHandler(stats_view_callback, pattern="^stats_view_"))
    application.add_handler(CallbackQueryHandler(stats_pagination_callback, pattern="^stats_"))
    application.add_handler(CallbackQueryHandler(universal_pokemon_select_callback, pattern="^pkmn_sel:"))
    application.add_handler(CallbackQueryHandler(universal_pokemon_select_callback, pattern="^pkmn_selpage:"))
    application.add_handler(CallbackQueryHandler(ev_yield_callback, pattern="^ev_"))
    application.add_handler(CallbackQueryHandler(battle_start_callback, pattern="^battle_"))
    application.add_handler(CallbackQueryHandler(battle_move_callback, pattern="^bmove_"))
    application.add_handler(CallbackQueryHandler(pokeball_menu_callback, pattern="^bpokeball$"))
    application.add_handler(CallbackQueryHandler(bback_callback, pattern="^bback$"))
    application.add_handler(CallbackQueryHandler(throw_ball_callback, pattern="^throw_"))
    application.add_handler(CallbackQueryHandler(master_ball_yes_callback, pattern="^master_ball_yes$"))
    application.add_handler(CallbackQueryHandler(master_ball_back_callback, pattern="^master_ball_back$"))
    application.add_handler(CallbackQueryHandler(release_callback, pattern="^release_"))
    application.add_handler(CallbackQueryHandler(ml_callback, pattern="^ml"))
    application.add_handler(CallbackQueryHandler(candy_use_callback, pattern="^candy_use_"))
    application.add_handler(CommandHandler("open", open_menu))
    application.add_handler(CommandHandler("close", close_menu))
    application.add_handler(CommandHandler("dbreset", dbreset))
    application.add_handler(CommandHandler("addNovaRupee", add_nova_rupee))
    application.add_handler(CommandHandler("give", give_rupee))
    application.add_handler(CommandHandler("Promote", promote))
    application.add_handler(CommandHandler("Demote", demote))
    application.add_handler(CommandHandler("rmadmins", rmadmins))
    application.add_handler(CommandHandler("resetlimit", resetlimit))
    
    application.add_handler(CommandHandler("mysquad", mysquad))
    application.add_handler(CallbackQueryHandler(squad_callback, pattern="^sq_"))
    application.add_handler(CallbackQueryHandler(bswitch_menu_callback, pattern="^bswitch_menu$"))
    application.add_handler(CallbackQueryHandler(brun_callback, pattern="^brun$"))
    application.add_handler(CallbackQueryHandler(bswitch_callback, pattern="^bswitch_"))
    
    # Store and Item Usage Handlers
    application.add_handler(CommandHandler("novastore", novastore))
    application.add_handler(CommandHandler("buy", buy_item))
    application.add_handler(CommandHandler("sell", sell_item))
    application.add_handler(CommandHandler("berry", use_berry))
    application.add_handler(CommandHandler("vitamin", use_vitamin))
    application.add_handler(CommandHandler("boost", use_boost))
    application.add_handler(CommandHandler("candy", use_candy))
    application.add_handler(CallbackQueryHandler(boost_stat_callback, pattern="^boost_stat:"))
    application.add_handler(CallbackQueryHandler(vitamin_stat_callback, pattern="^vit_stat:"))
    application.add_handler(CallbackQueryHandler(berry_stat_callback, pattern="^berry_stat:"))

    # Redeem Code System
    application.add_handler(CommandHandler("gencode", gencode))
    application.add_handler(CommandHandler("redeem", redeem_code))

    # Hidden Head-Admin Code Management Commands
    application.add_handler(CommandHandler("codes", list_codes))
    application.add_handler(CommandHandler("rmcode", rmcode))

    # NovaPoke Collection System
    application.add_handler(CommandHandler("novapoke", novapoke))
    application.add_handler(CallbackQueryHandler(novapoke_callback, pattern="^novapoke:"))
    application.add_handler(CommandHandler("sort", sort_cmd))
    application.add_handler(CallbackQueryHandler(sort_callback, pattern="^sort:"))
    application.add_handler(CommandHandler("display", display_cmd))
    application.add_handler(CallbackQueryHandler(display_callback, pattern="^display:"))

    # ── Trade System Handlers ──────────────────────────────────────────────
    application.add_handler(CommandHandler("trade", trade_cmd))
    application.add_handler(CallbackQueryHandler(trd_accept_callback,  pattern="^trd_accept:"))
    application.add_handler(CallbackQueryHandler(trd_decline_callback, pattern="^trd_decline:"))
    application.add_handler(CallbackQueryHandler(trd_page_callback,    pattern="^trd_page:"))
    application.add_handler(CallbackQueryHandler(trd_sel_callback,     pattern="^trd_sel:"))
    application.add_handler(CallbackQueryHandler(trd_cf_callback,      pattern="^trd_cf:"))
    application.add_handler(CallbackQueryHandler(trd_cx_callback,      pattern="^trd_cx:"))
    application.add_handler(CallbackQueryHandler(trd_noop_callback,    pattern="^trd_noop$"))
    # ── End Trade System Handlers ──────────────────────────────────────────

    # ── Admin Panel Handlers ───────────────────────────────────────────────────
    application.add_handler(CommandHandler("admin", admin_panel_cmd))
    application.add_handler(CallbackQueryHandler(ap_callback, pattern="^ap_"))
    # Admin panel text message handler - must be before camp_name_reply to intercept pending actions
    application.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND & filters.ChatType.PRIVATE,
        ap_message_handler,
    ))

    logger.info("Bot is starting...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()