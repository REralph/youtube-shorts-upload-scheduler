"""The 3-month plan's settings (plan_settings.json, beside the queue-order ledger). Nothing is on until you turn it on: `active`
(new uploads go where the plan puts them) is set by confirming the plan, `auto` (keep YouTube up to date without asking) by its
own switch. A missing or damaged file means everything is off."""
from __future__ import annotations

import dataclasses
import datetime as dt
from pathlib import Path

from data import queue_order, safe_io

DEFAULT_FRIDAY = "10:00"


def settings_path() -> Path:
    # follows the ledger's location, so a test that redirects the ledger can never touch the real settings
    return queue_order.QUEUE_ORDER_PATH.with_name("plan_settings.json")


def parse_time(text: str):
    """'10:00' -> time(10, 0); None if it is not a time of day."""
    try:
        return dt.datetime.strptime(str(text).strip(), "%H:%M").time()
    except ValueError:
        return None


@dataclasses.dataclass
class PlanSettings:
    active: bool = False
    auto: bool = False
    per_day: int = 2
    friday: str = DEFAULT_FRIDAY
    last_relay: str = ""  # when the videos beyond the 3 months were last re-spread

    @property
    def friday_time(self) -> dt.time:
        return parse_time(self.friday) or parse_time(DEFAULT_FRIDAY)

    @classmethod
    def load(cls) -> "PlanSettings":
        raw = safe_io.read_json_object(settings_path(), "plan_settings.json") or {}
        per_day = raw.get("per_day")
        return cls(
            active=raw.get("active") is True,
            auto=raw.get("auto") is True,
            per_day=per_day if per_day in (1, 2, 3, 4, 5, 6) else 2,
            friday=raw["friday"] if parse_time(raw.get("friday", "")) else DEFAULT_FRIDAY,
            last_relay=str(raw.get("last_relay", "") or ""),
        )

    def save(self) -> None:
        safe_io.atomic_write_json(settings_path(), dataclasses.asdict(self))
