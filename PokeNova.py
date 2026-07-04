# PokeNova Bot Configuration

# List of authorized admin IDs
ADMIN_IDS = [5242138546, 123456789, 987654321]

def is_admin(user_id):
    return user_id in ADMIN_IDS

import os
import sys
import subprocess
from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

BOT_TOKEN = os.getenv("BOT_TOKEN", "")

async def git_pull_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not is_admin(user_id):
        await update.message.reply_text("You are not authorized to use this command.")
        return

    await update.message.reply_text("⏳ Pulling latest code from GitHub...")

    try:
        result = subprocess.run(
            ["git", "pull"],
            capture_output=True, text=True,
            cwd=os.path.dirname(os.path.abspath(__file__))
        )
        output = (result.stdout + result.stderr).strip() or "No output."
        await update.message.reply_text(f"✅ Git pull complete:\n\n<code>{output}</code>", parse_mode="HTML")
    except Exception as e:
        await update.message.reply_text(f"❌ Git pull failed: {e}")
        return

    await update.message.reply_text("🔄 Restarting bot with new code...")

    # Replace current process with a fresh one (loads new code from disk)
    os.execv(sys.executable, [sys.executable] + sys.argv)


def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("git_pull", git_pull_command))
    print("Bot running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
