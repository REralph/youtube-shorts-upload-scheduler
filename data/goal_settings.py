"""The long-range goal's settings (data/goal_settings.json): the target in years, how many videos a year are wanted after the
3-month buffer, and whether the panel's details are open. A missing or damaged file just means the defaults."""
from __future__ import annotations

import dataclasses
from pathlib import Path

from data import safe_io

GOAL_SETTINGS_PATH = Path(__file__).resolve().parent / "goal_settings.json"

YEAR_CHOICES = (50, 100, 200)
PER_YEAR_CHOICES = (1, 2, 3)


@dataclasses.dataclass
class GoalSettings:
    years: int = 200
    per_year: int = 1
    expanded: bool = False

    @classmethod
    def load(cls) -> "GoalSettings":
        raw = safe_io.read_json_object(GOAL_SETTINGS_PATH, "goal_settings.json") or {}
        years, per_year = raw.get("years"), raw.get("per_year")
        return cls(
            years=years if years in YEAR_CHOICES else 200,
            per_year=per_year if per_year in PER_YEAR_CHOICES else 1,
            expanded=raw.get("expanded") is True,
        )

    def save(self) -> None:
        try:
            safe_io.atomic_write_json(GOAL_SETTINGS_PATH, dataclasses.asdict(self))
        except OSError:
            pass  # a remembered panel setting is never worth an error message
