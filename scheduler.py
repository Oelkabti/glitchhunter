"""
Scheduler daemon.
Runs the full scan pipeline every SCAN_INTERVAL_MINUTES minutes.

Usage:
    python scheduler.py

Keep alive with: systemd, screen, tmux, or a process manager like supervisord.
"""
from __future__ import annotations

import asyncio
import signal
import sys

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from rich.console import Console

from config import settings
from database import get_pool, close_pool
from main import run_scan

console = Console()
_scheduler: AsyncIOScheduler | None = None


async def scheduled_scan():
    """Wrapper called by APScheduler — catches errors so the scheduler keeps running."""
    try:
        await run_scan()
    except Exception as e:
        console.log(f"[bold red]Scan error:[/] {e}", highlight=False)


async def main():
    global _scheduler

    console.rule("[bold orange1]GlitchHunter Daemon[/]")
    console.log(f"Scan interval : every [bold]{settings.scan_interval_minutes}[/] minutes")
    console.log(f"Alert threshold: score ≥ [bold]{settings.min_alert_score}[/]")
    console.log(f"Drop threshold : ≥ [bold]{settings.min_drop_threshold}[/]%")

    # Initialise DB pool once at startup
    await get_pool()
    console.log("[green]✓ Database pool initialised[/]")

    # Run one scan immediately on startup
    console.log("\n[bold]Running initial scan…[/]")
    await scheduled_scan()

    # Then schedule recurring scans
    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(
        scheduled_scan,
        trigger=IntervalTrigger(minutes=settings.scan_interval_minutes),
        id="glitch_scan",
        name="GlitchHunter full scan",
        max_instances=1,  # don't overlap scans
        coalesce=True,
        misfire_grace_time=120,
    )
    _scheduler.start()
    console.log(f"[green]✓ Scheduler started — next scan in {settings.scan_interval_minutes} min[/]")

    # Wait forever (until Ctrl+C)
    stop_event = asyncio.Event()

    def _handle_signal(sig, frame):
        console.log(f"\n[yellow]Received {signal.Signals(sig).name} — shutting down…[/]")
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    await stop_event.wait()

    if _scheduler:
        _scheduler.shutdown(wait=False)
    await close_pool()
    console.log("[bold]Goodbye.[/]")


if __name__ == "__main__":
    asyncio.run(main())
