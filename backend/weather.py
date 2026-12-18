"""Live cold-wave weather forecast fetcher using Open-Meteo (free, no API key)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

IST = timezone(timedelta(hours=5, minutes=30))

CITY_COORDS: dict[str, tuple[float, float, str]] = {
    "DELHI_BSES": (28.6139, 77.2090, "New Delhi"),
    "UP_UPPCL": (26.8467, 80.9462, "Lucknow / Noida"),
    "PUNJAB_PSPCL": (30.7333, 76.7794, "Chandigarh / Ludhiana"),
    "MAHA_MSEDCL": (18.5204, 73.8567, "Pune"),
    "PG_SUBMETER": (28.5355, 77.3910, "Noida / Delhi NCR"),
}


def _incremental_heating_multiplier(
    forecast_min_c: float,
    observed_avg_min_c: float | None,
) -> tuple[float, str]:
    """Compute incremental heating adjustment relative to recent observed temperatures."""
    if observed_avg_min_c is None:
        return 1.00, "Baseline (No Comparison)"

    temp_drop = observed_avg_min_c - forecast_min_c
    if forecast_min_c > 13.5 or temp_drop < 2.0:
        return 1.00, "Normal Seasonal"
    if temp_drop >= 4.0 and forecast_min_c <= 7.0:
        return 1.20, "Colder Wave Ahead"
    if temp_drop >= 2.0 and forecast_min_c <= 11.0:
        return 1.10, "Cooling Trend"
    return 1.05, "Slightly Cooler"


async def fetch_cold_wave_forecast(
    tariff_id: str,
    custom_city: str | None = None,
    days_elapsed: int = 14,
) -> dict[str, Any]:
    """Fetch observed baseline + 14-day forecast and return incremental heating multipliers."""
    lat, lon, default_city = CITY_COORDS.get(tariff_id, CITY_COORDS["DELHI_BSES"])
    city_label = custom_city or default_city
    url = (
        f"https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        f"&daily=temperature_2m_min,temperature_2m_max"
        f"&past_days=14&forecast_days=14&timezone=Asia%2FKolkata"
    )

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()

        daily = data.get("daily", {})
        dates = daily.get("time", [])
        mins = daily.get("temperature_2m_min", [])
        maxs = daily.get("temperature_2m_max", [])

        today_ist = datetime.now(IST).date().isoformat()
        observed_mins: list[float] = []
        future_entries: list[tuple[str, float, float]] = []

        for idx, dt in enumerate(dates):
            if idx >= len(mins) or mins[idx] is None:
                continue
            tmin = float(mins[idx])
            tmax = float(maxs[idx]) if idx < len(maxs) and maxs[idx] is not None else tmin + 10.0
            if dt < today_ist:
                observed_mins.append(tmin)
            else:
                future_entries.append((dt, tmin, tmax))

        if not future_entries:
            raise ValueError("No forecast entries returned by Open-Meteo")

        # Match recent observed window to elapsed billing days (up to 14 days available)
        window = max(1, min(len(observed_mins), int(days_elapsed)))
        recent_observed = observed_mins[-window:] if observed_mins else []
        observed_avg_min_c = (
            round(sum(recent_observed) / len(recent_observed), 1)
            if recent_observed
            else None
        )

        forecast_days = []
        multipliers = []
        for idx, (dt, tmin, tmax) in enumerate(future_entries):
            mult, severity = _incremental_heating_multiplier(tmin, observed_avg_min_c)
            multipliers.append(mult)
            if idx < 7:
                forecast_days.append(
                    {
                        "date": dt,
                        "min_temp_c": round(tmin, 1),
                        "max_temp_c": round(tmax, 1),
                        "multiplier": mult,
                        "severity": severity,
                    }
                )

        avg_min = sum(d["min_temp_c"] for d in forecast_days) / max(1, len(forecast_days))
        return {
            "source": "Open-Meteo Live Forecast",
            "city": city_label,
            "observed_avg_min_c": observed_avg_min_c,
            "avg_night_min_c": round(avg_min, 1),
            "cold_wave_alert": any(d["multiplier"] > 1.0 for d in forecast_days),
            "days": forecast_days,
            "multipliers": multipliers,
        }
    except Exception:
        # Neutral 1.0 fallback when weather API is unavailable; do not invent cold-wave surges
        return {
            "source": "Neutral Baseline (Weather API Unavailable)",
            "city": city_label,
            "observed_avg_min_c": None,
            "avg_night_min_c": None,
            "cold_wave_alert": False,
            "days": [],
            "multipliers": [1.0] * 14,
        }
