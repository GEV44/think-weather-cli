"""``--compare CITY1 CITY2``: side-by-side view in rich, plain and JSON."""

from __future__ import annotations

import io
import json

import httpx
import pytest

from conftest import YEREVAN, FakeApi, fresh_forecast, geo_result
from weather_cli.cli import main
from weather_cli.errors import ExitCode

TBILISI = geo_result(
    "Tbilisi", 41.69, 44.83, country="Georgia", cc="GE", tz="Asia/Tbilisi",
    population=1118035, feature_code="PPLC", ident=611717,
)  # fmt: skip


def run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(argv, stdin=io.StringIO(), stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


@pytest.fixture
def two_cities(patch_http: FakeApi) -> FakeApi:
    def geocode(request: httpx.Request) -> httpx.Response:
        name = request.url.params["name"].casefold()
        hit = {"yerevan": YEREVAN, "tbilisi": TBILISI}.get(name)
        return httpx.Response(200, json={"results": [hit] if hit else []})

    def forecast(request: httpx.Request) -> httpx.Response:
        warm = float(request.url.params["latitude"]) > 41
        tz = "Asia/Tbilisi" if warm else "Asia/Yerevan"
        payload = fresh_forecast(tz, current_overrides={"temperature_2m": 19.0 if warm else 14.6})
        return httpx.Response(200, json=payload)

    patch_http.geocode = geocode
    patch_http.forecast = forecast
    return patch_http


def test_plain_table_has_both_cities(two_cities: FakeApi) -> None:
    code, out, err = run(["--compare", "Yerevan", "Tbilisi", "--plain", "--no-cache"])
    assert code == 0, err
    assert "Yerevan" in out and "Tbilisi" in out
    assert "14.6" in out and "19.0" in out
    assert "Tbilisi is warmer by 4.4" in out


def test_rich_table(two_cities: FakeApi) -> None:
    code, out, _ = run(["--compare", "Yerevan", "Tbilisi", "--no-cache"])
    assert code == 0 and "Yerevan" in out and "Tbilisi" in out and "Temperature" in out


def test_imperial_units(two_cities: FakeApi) -> None:
    _, out, _ = run(["--compare", "Yerevan", "Tbilisi", "-u", "f", "--plain", "--no-cache"])
    assert "58.3" in out and "66.2" in out


def test_json_schema(two_cities: FakeApi) -> None:
    code, out, _ = run(["--compare", "Yerevan", "Tbilisi", "-o", "json", "--no-cache"])
    data = json.loads(out)
    assert code == 0
    assert data["schema"] == "think-weather-cli/compare/v1"
    assert [c["location"]["name"] for c in data["cities"]] == ["Yerevan", "Tbilisi"]
    assert data["cities"][1]["current"]["temperature"] == 19.0
    assert data["difference"]["temperature"] == 4.4


def test_with_alerts_adds_row(two_cities: FakeApi) -> None:
    _, out, _ = run(["--compare", "Yerevan", "Tbilisi", "--alerts", "--plain", "--no-cache"])
    assert "Alerts" in out


def test_unknown_city_fails_cleanly(two_cities: FakeApi) -> None:
    code, _, err = run(["--compare", "Yerevan", "Nowhereville", "--plain", "--no-cache"])
    assert code == ExitCode.NOT_FOUND and "Nowhereville" in err


def test_cannot_combine_with_location_or_demo(two_cities: FakeApi) -> None:
    code, _, err = run(["Yerevan", "--compare", "Yerevan", "Tbilisi"])
    assert code == ExitCode.USAGE and "--compare" in err
    code, _, err = run(["--compare", "Yerevan", "Tbilisi", "--demo"])
    assert code == ExitCode.USAGE and "--demo" in err


def test_needs_two_cities() -> None:
    code, _, _ = run(["--compare", "Yerevan"])
    assert code == 2
