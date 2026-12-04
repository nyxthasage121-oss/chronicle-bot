"""clock.py — the chronicle's own time zone (CHRONICLE_TZ, default America/New_York).

Nights, blanks, claim windows and unlock dates all go by the date on the clock where the game is played,
not UTC, so a night doesn't end at 8 pm for an Eastern-time server.
"""
import os
from datetime import date, datetime
from zoneinfo import ZoneInfo

TZ = ZoneInfo(os.getenv("CHRONICLE_TZ") or "America/New_York")


def now() -> datetime:
    return datetime.now(TZ)


def today() -> date:
    return now().date()


def today_str() -> str:
    return today().isoformat()
