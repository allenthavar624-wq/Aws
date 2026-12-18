"""Focused regression tests for Batch 2A core calculation accuracy fixes."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from agent_detective import reconcile_appliance_budget
from tariff_engine import calculate_bill, project_monthly_curve
from weather import _incremental_heating_multiplier, fetch_cold_wave_forecast


# ---------------------------------------------------------------------------
# 1. Phantom-load reconciliation tests (backend/agent_detective.py)
# ---------------------------------------------------------------------------


def test_ac_switched_off_causes_no_false_phantom_load() -> None:
    res = reconcile_appliance_budget(
        extra_daily_kwh=3.0,
        heater_hours_per_night=2.0,
        heater_watts=1500,
        geyser_extra_mins=0,
        kettle_or_iron_uses_per_day=0,
        ac_switched_off=True,
    )
    assert res["explained_daily_kwh"] == 3.0
    assert res["unexplained_daily_kwh"] == 0.0
    assert res["phantom_load_warning"] is None
    assert all("Phantom" not in item["appliance"] for item in res["culprit_breakdown"])


def test_heater_and_geyser_explain_additional_consumption() -> None:
    # 1500W * 2h = 3.0 kWh + 2000W * 20m = 0.67 kWh + 1500W * 8m * 1 = 0.2 kWh -> 3.87 kWh
    res = reconcile_appliance_budget(
        extra_daily_kwh=3.85,
        heater_hours_per_night=2.0,
        heater_watts=1500,
        geyser_extra_mins=20,
        kettle_or_iron_uses_per_day=1,
        ac_switched_off=True,
    )
    assert res["unexplained_daily_kwh"] == 0.0
    assert res["phantom_load_warning"] is None


def test_genuine_unexplained_consumption_triggers_phantom_warning() -> None:
    res = reconcile_appliance_budget(
        extra_daily_kwh=5.0,
        heater_hours_per_night=1.0,
        heater_watts=1500,
        geyser_extra_mins=0,
        kettle_or_iron_uses_per_day=0,
        ac_switched_off=True,
    )
    assert res["explained_daily_kwh"] == 1.5
    assert res["unexplained_daily_kwh"] == 3.5
    assert res["phantom_load_warning"] is not None
    assert any("Phantom" in item["appliance"] for item in res["culprit_breakdown"])


def test_ac_usage_included_only_when_valid_active_estimate_exists() -> None:
    # Even if ac_hours_per_day > 0, ac_switched_off=True must not add AC load
    res_off = reconcile_appliance_budget(
        extra_daily_kwh=3.0,
        heater_hours_per_night=2.0,
        heater_watts=1500,
        geyser_extra_mins=0,
        kettle_or_iron_uses_per_day=0,
        ac_switched_off=True,
        ac_hours_per_day=2.0,
        ac_watts=1500,
    )
    assert not any("AC" in item["appliance"] for item in res_off["culprit_breakdown"])

    # Active AC usage (ac_switched_off=False and ac_hours_per_day > 0) is included
    res_on = reconcile_appliance_budget(
        extra_daily_kwh=3.0,
        heater_hours_per_night=0.0,
        heater_watts=1500,
        geyser_extra_mins=0,
        kettle_or_iron_uses_per_day=0,
        ac_switched_off=False,
        ac_hours_per_day=2.0,
        ac_watts=1500,
    )
    assert res_on["explained_daily_kwh"] == 3.0
    assert res_on["unexplained_daily_kwh"] == 0.0
    assert any(item["appliance"] == "Air Conditioner (AC)" and item["kwh_day"] == 3.0 for item in res_on["culprit_breakdown"])


# ---------------------------------------------------------------------------
# 2. Weather double-counting tests (backend/weather.py & tariff_engine.py)
# ---------------------------------------------------------------------------


def test_normal_december_forecast_does_not_double_count() -> None:
    # Observed nights avg 9.0°C, forecast is 9.0°C (same seasonal winter conditions)
    mult, severity = _incremental_heating_multiplier(forecast_min_c=9.0, observed_avg_min_c=9.0)
    assert mult == 1.0
    assert severity == "Normal Seasonal"

    # Projection with neutral multipliers must preserve measured daily pace (8.0 * 30 = 240.0)
    proj = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=120.0,
        baseline_daily_units=5.0,
        cold_wave_multipliers=[mult] * 15,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
    )
    assert proj["projected_bill"]["units"] == 240.0


def test_colder_than_recent_forecast_applies_incremental_adjustment() -> None:
    # Observed avg 11.5°C drops by 5.0°C to 6.5°C -> incremental adjustment applied
    mult, severity = _incremental_heating_multiplier(forecast_min_c=6.5, observed_avg_min_c=11.5)
    assert mult == 1.20
    assert severity == "Colder Wave Ahead"

    proj_neutral = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=120.0,  # 8.0/day = +3.0 extra/day
        baseline_daily_units=5.0,
        cold_wave_multipliers=[1.0] * 15,
        tariff_id="DELHI_BSES",
    )
    proj_colder = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=120.0,
        baseline_daily_units=5.0,
        cold_wave_multipliers=[mult] * 15,
        tariff_id="DELHI_BSES",
    )
    # 15 remaining days * 3.0 extra * (1.20 - 1.00) = +9.0 incremental units
    assert proj_colder["projected_bill"]["units"] - proj_neutral["projected_bill"]["units"] == 9.0


def test_missing_weather_data_uses_neutral_multiplier(monkeypatch) -> None:
    class FailingClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            raise httpx.ConnectError("Network down")

    monkeypatch.setattr("weather.httpx.AsyncClient", FailingClient)
    weather = asyncio.run(fetch_cold_wave_forecast("DELHI_BSES", days_elapsed=14))
    assert weather["cold_wave_alert"] is False
    assert all(m == 1.0 for m in weather["multipliers"])

    # Empty multipliers list passed to project_monthly_curve must also default to 1.0 (not 1.08)
    proj = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=120.0,
        baseline_daily_units=5.0,
        cold_wave_multipliers=[],
        tariff_id="DELHI_BSES",
    )
    assert proj["projected_bill"]["units"] == 240.0


def test_open_meteo_observed_baseline_comparison(monkeypatch) -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    today = datetime.now(ist).date()
    dates = [(today - timedelta(days=3 - i)).isoformat() for i in range(3)] + [
        (today + timedelta(days=i)).isoformat() for i in range(7)
    ]
    # Observed past 3 days: 12.0°C avg; Forecast: first 2 days stay 11.0°C (normal), next 5 days drop to 6.5°C (colder)
    mins = [12.0, 12.0, 12.0, 11.0, 11.0, 6.5, 6.5, 6.5, 6.5, 6.5]
    maxs = [t + 10.0 for t in mins]

    class MockResp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"daily": {"time": dates, "temperature_2m_min": mins, "temperature_2m_max": maxs}}

    class MockClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            return MockResp()

    monkeypatch.setattr("weather.httpx.AsyncClient", MockClient)
    weather = asyncio.run(fetch_cold_wave_forecast("DELHI_BSES", days_elapsed=3))
    assert weather["observed_avg_min_c"] == 12.0
    assert weather["multipliers"][0] == 1.0  # 11.0°C vs 12.0°C (< 2°C drop)
    assert weather["multipliers"][2] == 1.2  # 6.5°C vs 12.0°C (5.5°C drop)
    assert weather["cold_wave_alert"] is True


# ---------------------------------------------------------------------------
# 3. Tariff cliff rounding consistency tests (backend/tariff_engine.py)
# ---------------------------------------------------------------------------


def test_delhi_200_unit_threshold_rounding_consistency() -> None:
    b199 = calculate_bill(199.0, 3.0, "DELHI_BSES")
    b200 = calculate_bill(200.0, 3.0, "DELHI_BSES")
    b200_04 = calculate_bill(200.04, 3.0, "DELHI_BSES")
    b201 = calculate_bill(201.0, 3.0, "DELHI_BSES")

    assert b199["total_inr"] == 0.0
    assert b200["total_inr"] == 0.0
    assert b200_04["units"] == 200.0
    assert b200_04["total_inr"] == 0.0  # Must agree with rounded units
    assert b201["total_inr"] > 0.0

    # Construct projection whose Day 30 unrounded value is 200.04 kWh
    # Day 15 = 100.02 -> actual_daily = 6.668, 15 remaining days * 6.668 = 200.04
    proj = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=100.02,
        baseline_daily_units=100.02 / 15.0,
        cold_wave_multipliers=[1.0] * 15,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
    )
    assert proj["projected_bill"]["units"] == 200.0
    assert proj["cliff_day_projected"] is None
    assert proj["projected_bill"]["total_inr"] == 0.0

    # Crossing slightly past 200.05 -> 200.1 units triggers cliff and non-zero bill
    proj_over = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=100.05,
        baseline_daily_units=100.05 / 15.0,
        cold_wave_multipliers=[1.0] * 15,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
    )
    assert proj_over["projected_bill"]["units"] == 200.1
    assert proj_over["cliff_day_projected"] == 30
    assert proj_over["projected_bill"]["total_inr"] > 0.0


def test_punjab_300_unit_threshold_rounding_consistency() -> None:
    b300_04 = calculate_bill(300.04, 3.0, "PUNJAB_PSPCL")
    b301 = calculate_bill(301.0, 3.0, "PUNJAB_PSPCL")
    assert b300_04["units"] == 300.0
    assert b300_04["total_inr"] == 0.0
    assert b301["total_inr"] > 0.0

    proj_safe = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=150.02,  # 300.04 over 30 days -> rounds to 300.0
        baseline_daily_units=150.02 / 15.0,
        cold_wave_multipliers=[1.0] * 15,
        tariff_id="PUNJAB_PSPCL",
        sanctioned_kw=3.0,
    )
    assert proj_safe["projected_bill"]["units"] == 300.0
    assert proj_safe["cliff_day_projected"] is None
    assert proj_safe["projected_bill"]["total_inr"] == 0.0

    proj_cross = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=150.05,  # 300.10 over 30 days -> 300.1
        baseline_daily_units=150.05 / 15.0,
        cold_wave_multipliers=[1.0] * 15,
        tariff_id="PUNJAB_PSPCL",
        sanctioned_kw=3.0,
    )
    assert proj_cross["projected_bill"]["units"] == 300.1
    assert proj_cross["cliff_day_projected"] == 30
    assert proj_cross["projected_bill"]["total_inr"] > 0.0
