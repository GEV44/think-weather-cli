"""Threshold alerts for rain, wind, heat and cold.

Pure functions over already-selected data: no I/O, no unit conversion. Values
are canonical (Celsius, km/h, percent, mm); the renderers convert for display.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from weather_cli.models import CurrentConditions, DayForecast, HourlyPoint


class Level(StrEnum):
    WATCH = "watch"
    WARNING = "warning"


@dataclass(frozen=True, slots=True)
class Thresholds:
    """``*_c`` in Celsius, ``wind_*`` in km/h, ``rain_*_pct`` in percent, ``rain_mm`` per day."""

    rain_watch_pct: float = 60.0
    rain_warning_pct: float = 80.0
    rain_mm: float = 10.0
    wind_watch_kmh: float = 40.0
    wind_warning_kmh: float = 60.0
    heat_c: float = 35.0
    extreme_heat_c: float = 40.0
    cold_c: float = -10.0
    extreme_cold_c: float = -20.0


@dataclass(frozen=True, slots=True)
class Alert:
    kind: str
    """``rain``, ``wind``, ``heat`` or ``cold``."""
    level: Level
    value: float
    """The peak value in canonical units (percent, km/h or Celsius; mm for daily rain totals)."""
    at: datetime | None
    """When the peak happens; ``None`` for the current reading or a whole-day total."""
    unit: str = ""
    """``%``, ``mm``, ``km/h`` or ``C``, so renderers know what to convert."""


def _peak(
    pairs: Sequence[tuple[float | None, datetime | None]], *, low: bool = False
) -> tuple[float, datetime | None] | None:
    known = [(v, t) for v, t in pairs if v is not None]
    if not known:
        return None
    return min(known, key=lambda p: p[0]) if low else max(known, key=lambda p: p[0])


def evaluate(
    current: CurrentConditions,
    hours: Sequence[HourlyPoint],
    today: DayForecast | None,
    limits: Thresholds | None = None,
) -> tuple[Alert, ...]:
    """Alerts for the current reading plus the given upcoming hours, warnings first."""
    t = limits or Thresholds()
    found: list[Alert] = []

    rain = _peak([(h.precipitation_probability_pct, h.time) for h in hours])
    total = today.precipitation_sum_mm if today is not None else None
    if total is not None and total >= t.rain_mm:
        found.append(Alert("rain", Level.WARNING, total, None, "mm"))
    elif rain is not None and rain[0] >= t.rain_watch_pct:
        level = Level.WARNING if rain[0] >= t.rain_warning_pct else Level.WATCH
        found.append(Alert("rain", level, rain[0], rain[1], "%"))

    wind = _peak(
        [(current.wind_speed_kmh, None), (current.wind_gusts_kmh, None)]
        + [(h.wind_speed_kmh, h.time) for h in hours]
    )
    if wind is not None and wind[0] >= t.wind_watch_kmh:
        level = Level.WARNING if wind[0] >= t.wind_warning_kmh else Level.WATCH
        found.append(Alert("wind", level, wind[0], wind[1], "km/h"))

    temps = [(current.temperature_c, None)] + [(h.temperature_c, h.time) for h in hours]
    hot = _peak(temps)
    if hot is not None and hot[0] >= t.heat_c:
        level = Level.WARNING if hot[0] >= t.extreme_heat_c else Level.WATCH
        found.append(Alert("heat", level, hot[0], hot[1], "C"))
    cold = _peak(temps, low=True)
    if cold is not None and cold[0] <= t.cold_c:
        level = Level.WARNING if cold[0] <= t.extreme_cold_c else Level.WATCH
        found.append(Alert("cold", level, cold[0], cold[1], "C"))

    return tuple(sorted(found, key=lambda a: a.level is not Level.WARNING))
