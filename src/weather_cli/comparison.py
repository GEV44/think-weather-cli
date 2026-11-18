"""Side-by-side comparison of two places (``weather --compare A B``).

Like the single-place renderers these are pure functions of fetched results.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from rich import box
from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from weather_cli.alerts import Alert
from weather_cli.config import ATTRIBUTION
from weather_cli.models import FetchResult, Origin
from weather_cli.rendering import (
    _ORIGIN_BADGE,
    Formatter,
    ViewOptions,
    _temp_style,
    alert_json,
    alert_message,
    alerts_for,
    render_json,
    today_forecast,
)
from weather_cli.weather_codes import describe

SCHEMA = "think-weather-cli/compare/v1"


@dataclass(frozen=True, slots=True)
class Difference:
    """Temperature gap between two results, in the units of the view."""

    warmer: str | None
    """Name of the warmer place, ``None`` when the displayed temperatures are equal."""
    degrees: float


def temperature_difference(first: FetchResult, second: FetchResult, fmt: Formatter) -> Difference:
    a = fmt.temp_value(first.report.current.temperature_c) or 0.0
    b = fmt.temp_value(second.report.current.temperature_c) or 0.0
    gap = round(abs(a - b), 1)
    if gap == 0:
        return Difference(None, 0.0)
    winner = first if a > b else second
    return Difference(winner.report.location.name, gap)


def summary(first: FetchResult, second: FetchResult, fmt: Formatter) -> str:
    diff = temperature_difference(first, second, fmt)
    if diff.warmer is None:
        return "Both places show the same temperature."
    return f"{diff.warmer} is warmer by {diff.degrees:.1f} {fmt.temp_unit.strip()}"


def _rows(
    results: Sequence[FetchResult], fmt: Formatter, view: ViewOptions
) -> list[tuple[str, list[str]]]:
    def per(getter: Callable[[FetchResult], str]) -> list[str]:
        return [getter(r) for r in results]

    def today_range(r: FetchResult) -> str:
        today = today_forecast(r.report, r.as_of)
        if today is None:
            return fmt.NA
        high = fmt.temp(today.temperature_max_c, unit=False)
        return f"{high} / {fmt.temp(today.temperature_min_c, unit=False)}"

    def rain_today(r: FetchResult) -> str:
        today = today_forecast(r.report, r.as_of)
        return fmt.pct(today.precipitation_probability_max_pct if today else None)

    rows = [
        ("Conditions", per(lambda r: describe(r.report.current.weather_code).description)),
        ("Temperature", per(lambda r: fmt.temp(r.report.current.temperature_c))),
        ("Feels like", per(lambda r: fmt.temp(r.report.current.apparent_temperature_c))),
        ("Humidity", per(lambda r: fmt.pct(r.report.current.relative_humidity_pct))),
        ("Wind", per(lambda r: fmt.wind(r.report.current))),
        ("Gusts", per(lambda r: fmt.speed(r.report.current.wind_gusts_kmh))),
        ("Today high/low", per(today_range)),
        ("Rain chance", per(rain_today)),
    ]
    if view.alerts:
        rows.append(("Alerts", per(lambda r: _alert_cell(alerts_for(r, view), fmt))))
    return rows


def _alert_cell(found: Sequence[Alert], fmt: Formatter) -> str:
    return "; ".join(alert_message(a, fmt) for a in found) if found else "none"


def _names(results: Sequence[FetchResult]) -> list[str]:
    return [r.report.location.label for r in results]


def _notes(results: Sequence[FetchResult]) -> list[str]:
    notes = [
        f"{r.report.location.name}: showing cached data (service unreachable), may be outdated."
        for r in results
        if r.origin is Origin.STALE
    ]
    return notes


def render_compare_plain(results: Sequence[FetchResult], view: ViewOptions) -> str:
    fmt = Formatter(view.units, ascii_only=True)
    names = _names(results)
    rows = _rows(results, fmt, view)
    label_w = max(len(label) for label, _ in rows)
    widths = [max(len(name), *(len(cells[i]) for _, cells in rows)) for i, name in enumerate(names)]
    titles = "  ".join(n.ljust(w) for n, w in zip(names, widths, strict=True))
    header = " " * label_w + "  " + titles
    lines = [header, "-" * len(header)]
    for label, cells in rows:
        body = "  ".join(c.ljust(w) for c, w in zip(cells, widths, strict=True))
        lines.append(f"{label.ljust(label_w)}  {body}".rstrip())
    lines += ["", summary(results[0], results[1], fmt)]
    lines.extend(f"Warning: {note}" for note in _notes(results))
    lines.append(ATTRIBUTION)
    return "\n".join(lines)


def render_compare_rich(
    results: Sequence[FetchResult], view: ViewOptions, width: int
) -> RenderableType:
    fmt = Formatter(view.units, view.ascii_only)
    table = Table(
        box=box.ROUNDED,
        title="Compare",
        title_justify="left",
        header_style="accent",
        border_style="cloud",
        expand=width >= 80,
    )
    table.add_column("", style="label", no_wrap=True)
    for result in results:
        label, style = _ORIGIN_BADGE[result.origin]
        head = Text(result.report.location.label, style="accent")
        head.append(f"  {label}", style=style)
        table.add_column(head, overflow="fold")
    for label, cells in _rows(results, fmt, view):
        styled: list[Text | str] = list(cells)
        if label == "Temperature":
            styled = [
                Text(c, style=_temp_style(r.report.current.temperature_c))
                for c, r in zip(cells, results, strict=True)
            ]
        elif label == "Alerts":
            styled = [Text(c, style="live" if c == "none" else "warn") for c in cells]
        table.add_row(label, *styled)
    footer = Text()
    footer.append(summary(results[0], results[1], fmt) + "\n", style="bold")
    for note in _notes(results):
        footer.append(f"Warning: {note}\n", style="warn")
    footer.append(ATTRIBUTION, style="meta")
    return Group(table, footer)


def render_compare_json(results: Sequence[FetchResult], view: ViewOptions) -> str:
    fmt = Formatter(view.units, ascii_only=False)
    cities: list[dict[str, Any]] = []
    first: dict[str, Any] = {}
    for result in results:
        data: dict[str, Any] = json.loads(render_json(result, view))
        first = first or data
        city: dict[str, Any] = {k: data[k] for k in ("mode", "location", "current") if k in data}
        if view.alerts:
            city["alerts"] = [alert_json(a, fmt) for a in alerts_for(result, view)]
        cities.append(city)
    diff = temperature_difference(results[0], results[1], fmt)
    payload = {
        "schema": SCHEMA,
        "source": {"provider": "Open-Meteo", "attribution": ATTRIBUTION},
        "units": first["units"],
        "cities": cities,
        "difference": {"temperature": diff.degrees, "warmer": diff.warmer},
    }
    return json.dumps(payload, ensure_ascii=True, indent=2)
