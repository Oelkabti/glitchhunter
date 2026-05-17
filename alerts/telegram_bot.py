"""
Telegram alert bot.

Sends a rich formatted message when a glitch is detected.
Uses python-telegram-bot (v21) in async mode.

Message format:
  ⚡ GLITCH DETECTED — Score 97/100
  ─────────────────────────
  🎧 Sony WH-1000XM5
  📍 Walmart · New · In Stock

  💥 Glitch Price:  $2.47
  ✅ Normal Price:  $279.99
  📉 Drop:          99.1%
  💰 You save:      $277.52

  🔍 Signals: price is 99% below 30-day avg; competitors still normal
  ⚠️  Cancel Risk: HIGH (price error likely)

  👉 [Buy Now](https://walmart.com/...)
"""
from __future__ import annotations

import asyncio
from typing import Optional

from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import TelegramError

from config import settings
from detection.anomaly import AnomalyResult

_bot: Optional[Bot] = None


def _get_bot() -> Bot:
    global _bot
    if _bot is None:
        if not settings.telegram_bot_token:
            raise ValueError("TELEGRAM_BOT_TOKEN not set in .env")
        _bot = Bot(token=settings.telegram_bot_token)
    return _bot


def _cancel_risk(score: float) -> str:
    if score >= 95:
        return "🔴 VERY HIGH — order may be cancelled"
    if score >= 85:
        return "🟠 HIGH — retailer may cancel"
    if score >= 70:
        return "🟡 MEDIUM — check carefully"
    return "🟢 LOW — may be intentional sale"


def _score_emoji(score: float) -> str:
    if score >= 95: return "🚨"
    if score >= 85: return "⚡"
    if score >= 70: return "⚠️"
    return "ℹ️"


def format_alert_message(
    product_name: str,
    retailer: str,
    result: AnomalyResult,
    url: str,
    brand: str = "",
    model: str = "",
    category: str = "",
) -> str:
    """Build the Telegram message string (MarkdownV2-escaped)."""
    save = result.normal_price - result.glitch_price
    emoji = _score_emoji(result.score)

    lines = [
        f"{emoji} *GLITCH DETECTED* — Score {result.score:.0f}/100",
        "─" * 28,
        f"📦 *{_escape(product_name)}*",
    ]
    if brand or model:
        lines.append(f"🏷  {_escape(brand)} · {_escape(model)}")
    lines += [
        f"📍 {retailer.title()} · New · {'In Stock ✅' if result.glitch_price > 0 else 'OOS ❌'}",
        "",
        f"💥 Glitch Price:  `${result.glitch_price:.2f}`",
        f"✅ Normal Price:  `${result.normal_price:.2f}`",
        f"📉 Drop:           `{result.drop_pct:.1f}%`",
        f"💰 You save:      `${save:.2f}`",
        "",
        f"🔍 _{_escape(result.reasoning)}_",
        f"⚠️  Cancel Risk: {_cancel_risk(result.score)}",
        "",
        f"👉 [Buy Now]({url})",
    ]
    return "\n".join(lines)


def _escape(text: str) -> str:
    """Escape special MarkdownV2 characters."""
    special = r"\_*[]()~`>#+-=|{}.!"
    return "".join(f"\\{c}" if c in special else c for c in str(text))


async def send_alert(
    product_name: str,
    retailer: str,
    result: AnomalyResult,
    url: str,
    brand: str = "",
    model: str = "",
    category: str = "",
) -> bool:
    """Send a glitch alert to the configured Telegram chat. Returns True on success."""
    if not settings.telegram_chat_id:
        print("[Telegram] TELEGRAM_CHAT_ID not set — skipping alert")
        return False

    message = format_alert_message(
        product_name, retailer, result, url, brand, model, category
    )

    try:
        bot = _get_bot()
        await bot.send_message(
            chat_id=settings.telegram_chat_id,
            text=message,
            parse_mode=ParseMode.MARKDOWN_V2,
            disable_web_page_preview=False,
        )
        return True
    except TelegramError as e:
        print(f"[Telegram] Failed to send alert: {e}")
        return False


async def send_scan_summary(
    total_scanned: int,
    glitches_found: int,
    retailers: list[str],
    elapsed_secs: float,
) -> None:
    """Send a brief scan summary (optional — useful for monitoring)."""
    if not settings.telegram_chat_id:
        return
    msg = (
        f"🔄 *Scan Complete*\n"
        f"Retailers: {', '.join(r.title() for r in retailers)}\n"
        f"Products scanned: `{total_scanned:,}`\n"
        f"Glitches found: `{glitches_found}`\n"
        f"Duration: `{elapsed_secs:.1f}s`"
    )
    try:
        bot = _get_bot()
        await bot.send_message(
            chat_id=settings.telegram_chat_id,
            text=msg,
            parse_mode=ParseMode.MARKDOWN_V2,
        )
    except TelegramError as e:
        print(f"[Telegram] Summary send failed: {e}")
