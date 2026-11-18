"""Threshold alerts: pure evaluation, rendering and the --alerts flag."""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime, timedelta

from conftest import FakeApi, fresh_forecast
from weather_cli.alerts import Alert, Level, Thresholds, evaluate
from weather_cli.cli import main
from weather_cli.models import CurrentConditions, DayForecast, HourlyPoint

T0 = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)


def current(**kw: float | None) -> CurrentConditions:
    base: dict[str, float | None] = {"temperature_c": 20.0, "wind_speed_kmh": 5.0}
    base.update(kw)
    return CurrentConditions(time=T0, weather_code=1, **base)  # type: ignore[arg-type]


def hour(i: int, temp: float = 20.0, rain: float | None = 0.0, wind: float = 5.0) -> HourlyPoint:
    return HourlyPoint(
        time=T0 + timedelta(hours=i),
        temperature_c=temp,
        precipitation_probability_pct=rain,
        wind_speed_kmh=wind,
    )


def day(rain_mm: float | None = 0.0) -> DayForecast:
    return DayForecast(T0.date(), 25.0, 15.0, precipitation_sum_mm=rain_mm)


def kinds(alerts: tuple[Alert, ...]) -> list[tuple[str, Level]]:
    return [(a.kind, a.level) for a in alerts]


def test_calm_weather_has_no_alerts() -> None:
    assert evaluate(current(), [hour(i) for i in range(24)], day()) == ()


def test_rain_watch_and_warning_by_probability() -> None:
    watch = evaluate(current(), [hour(0), hour(5, rain=65)], None)
    assert kinds(watch) == [("rain", Level.WATCH)]
    assert watch[0].value == 65 and watch[0].at == T0 + timedelta(hours=5)
    warn = evaluate(current(), [hour(2, rain=85)], None)
    assert kinds(warn) == [("rain", Level.WARNING)]


def test_rain_warning_by_daily_total() -> None:
    assert kinds(evaluate(current(), [hour(0, rain=10)], day(rain_mm=14.0))) == [
        ("rain", Level.WARNING)
    ]


def test_wind_uses_gusts_and_hourly_speed() -> None:
    assert kinds(evaluate(current(wind_gusts_kmh=45.0), [], None)) == [("wind", Level.WATCH)]
    assert kinds(evaluate(current(), [hour(3, wind=70.0)], None)) == [("wind", Level.WARNING)]


def test_heat_and_cold() -> None:
    assert kinds(evaluate(current(temperature_c=36.0), [], None)) == [("heat", Level.WATCH)]
    assert kinds(evaluate(current(), [hour(4, temp=41.0)], None)) == [("heat", Level.WARNING)]
    assert kinds(evaluate(current(temperature_c=-12.0), [], None)) == [("cold", Level.WATCH)]


def test_missing_values_are_ignored() -> None:
    assert evaluate(current(wind_speed_kmh=None), [hour(0, rain=None)], day(rain_mm=None)) == ()


def test_custom_thresholds_and_ordering_warnings_first() -> None:
    limits = Thresholds(heat_c=25.0)
    alerts = evaluate(current(temperature_c=26.0), [hour(1, rain=90)], None, limits)
    assert kinds(alerts) == [("rain", Level.WARNING), ("heat", Level.WATCH)]


def run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(argv, stdin=io.StringIO(), stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def stormy(i: int) -> float:
    return 38.0


def test_cli_plain_lists_alerts(patch_http: FakeApi) -> None:
    patch_http.forecast = fresh_forecast(temperature=stormy)
    code, out, err = run(["Yerevan", "--alerts", "--plain", "--no-cache"])
    assert code == 0, err
    assert "ALERTS" in out and "Heat" in out


def test_cli_plain_reports_all_clear(patch_http: FakeApi) -> None:
    payload = fresh_forecast(temperature=lambda i: 15.0, current_overrides={"temperature_2m": 15.0})
    payload["hourly"]["precipitation_probability"] = [0] * len(payload["hourly"]["time"])
    patch_http.forecast = payload
    code, out, _ = run(["Yerevan", "--alerts", "--plain", "--no-cache"])
    assert code == 0 and "No weather alerts" in out


def test_cli_json_has_alerts_array(patch_http: FakeApi) -> None:
    patch_http.forecast = fresh_forecast(temperature=stormy)
    code, out, _ = run(["Yerevan", "--alerts", "--output", "json", "--no-cache"])
    data = json.loads(out)
    assert code == 0
    assert any(a["kind"] == "heat" for a in data["alerts"])
    assert {"kind", "level", "message"} <= set(data["alerts"][0])


def test_cli_rich_shows_alert_panel(patch_http: FakeApi) -> None:
    patch_http.forecast = fresh_forecast(temperature=stormy)
    _, out, _ = run(["Yerevan", "--alerts", "--no-cache"])
    assert "Alerts" in out and "Heat" in out


def test_without_flag_no_alerts_key(patch_http: FakeApi) -> None:
    _, out, _ = run(["Yerevan", "--output", "json", "--no-cache"])
    assert "alerts" not in json.loads(out)
