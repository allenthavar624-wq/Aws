"""Focused regression tests for Batch 2C Actual vs Predicted chart series separation."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app as app_module
import auth as auth_module
import aws_services
from tariff_engine import project_monthly_curve


def _auth_local_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch2c_test_local_secret_minimum_32chars")
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    monkeypatch.setattr(app_module, "aws", aws_services.AWSContext())
    tokens = auth_module.issue_local_tokens(user_sub="local_batch2c", email="b2c@example.com", username="B2C", live_mode_override=False)
    client = TestClient(app_module.app)
    client.headers.update({"Authorization": f"Bearer {tokens['access_token']}"})
    return client


def _assert_series_invariants(proj: dict, expected_days_elapsed: int, expected_cycle_days: int, expected_units_so_far: float) -> None:
    series = proj["series"]
    assert proj["days_elapsed"] == expected_days_elapsed
    assert proj["cycle_days"] == expected_cycle_days
    assert len(series) == expected_cycle_days + 1  # Day 0 .. cycle_days

    # Day 0: Cycle start anchor (0 incremental kWh)
    assert series[0]["day"] == 0
    assert series[0]["actual_kwh"] == 0.0
    assert series[0]["predicted_kwh"] is None
    assert series[0]["optimized_predicted_kwh"] is None
    assert series[0]["point_type"] == "actual_start"
    assert series[0]["is_measured"] is True

    # Intermediate elapsed days (1 .. days_elapsed - 1): must NOT interpolate fake actual readings
    for pt in series[1:expected_days_elapsed]:
        assert pt["actual_kwh"] is None
        assert pt["predicted_kwh"] is None
        assert pt["optimized_predicted_kwh"] is None
        assert pt["point_type"] == "elapsed_unmeasured"
        assert pt["is_measured"] is False

    # Transition point (day == days_elapsed): actual stops here, predicted begins here
    trans = series[expected_days_elapsed]
    assert trans["day"] == expected_days_elapsed
    assert trans["actual_kwh"] == round(expected_units_so_far, 1)
    assert trans["predicted_kwh"] == round(expected_units_so_far, 1)
    assert trans["optimized_predicted_kwh"] == round(expected_units_so_far, 1)
    assert trans["point_type"] == "transition"
    assert trans["is_measured"] is True

    # Remaining days (days_elapsed + 1 .. cycle_days): actual is None, predicted continues
    for pt in series[expected_days_elapsed + 1 :]:
        assert pt["actual_kwh"] is None
        assert pt["predicted_kwh"] is not None
        assert pt["optimized_predicted_kwh"] is not None
        assert pt["point_type"] == "predicted"
        assert pt["is_measured"] is False

    # Final predicted point must agree with backend projected_bill & optimized_bill
    assert series[-1]["predicted_kwh"] == proj["projected_bill"]["units"]
    assert series[-1]["optimized_predicted_kwh"] == proj["optimized_bill"]["units"]


def test_series_separation_few_elapsed_days() -> None:
    proj = project_monthly_curve(
        cycle_days=30,
        days_elapsed=2,
        units_used_so_far=18.4,
        baseline_daily_units=5.0,
        cold_wave_multipliers=[1.0] * 28,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
    )
    _assert_series_invariants(proj, expected_days_elapsed=2, expected_cycle_days=30, expected_units_so_far=18.4)


@pytest.mark.parametrize("days_elapsed,units_so_far", [(29, 252.3), (30, 261.0)])
def test_series_separation_near_and_on_final_day(days_elapsed: int, units_so_far: float) -> None:
    proj = project_monthly_curve(
        cycle_days=30,
        days_elapsed=days_elapsed,
        units_used_so_far=units_so_far,
        baseline_daily_units=5.0,
        cold_wave_multipliers=[1.0] * 5,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
    )
    _assert_series_invariants(
        proj,
        expected_days_elapsed=days_elapsed,
        expected_cycle_days=30,
        expected_units_so_far=units_so_far,
    )


@pytest.mark.parametrize("sample_id", ["delhi_200_cliff", "noida_shared_flat", "pg_submeter_budget"])
def test_api_sample_bills_series_separation(sample_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _auth_local_client(monkeypatch)
    rs = client.post(f"/api/sample-bills/{sample_id}/load")
    assert rs.status_code == 200
    s = rs.json()["sample"]

    ra = client.post(
        "/api/analyze",
        json={
            "household_id": rs.json()["household_id"],
            "tariff_id": s["tariff_id"],
            "household_mode": s["household_mode"],
            "sanctioned_kw": s["sanctioned_kw"],
            "last_bill_closing_reading": s["last_bill_closing_reading"],
            "last_month_units": s["last_month_units"],
            "current_meter_reading": s["suggested_current_reading"],
            "days_elapsed": s["suggested_days_elapsed"],
            "billing_cycle_days": s["billing_cycle_days"],
            "away_days": s["away_days"],
            "heater_watts": s["default_answers"]["heater_watts"],
            "heater_hours_per_night": s["default_answers"]["heater_hours_per_night"],
            "geyser_extra_mins": s["default_answers"]["geyser_extra_mins"],
            "heater_reduction_hours_day": 1.0,
            "geyser_reduction_mins_day": 10,
            "flat_rate_override": s.get("flat_rate_override"),
            "budget_cap_units": s.get("budget_cap_units"),
        },
    )
    assert ra.status_code == 200
    data = ra.json()
    expected_used = s["suggested_current_reading"] - s["last_bill_closing_reading"]
    _assert_series_invariants(
        data["projection"],
        expected_days_elapsed=s["suggested_days_elapsed"],
        expected_cycle_days=s["billing_cycle_days"],
        expected_units_so_far=expected_used,
    )


def test_missing_current_reading_rejected_without_fabricating_series(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _auth_local_client(monkeypatch)
    r = client.post(
        "/api/analyze",
        json={
            "tariff_id": "DELHI_BSES",
            "last_bill_closing_reading": 14380,
            "last_month_units": 155,
            "current_meter_reading": None,
            "days_elapsed": 14,
            "billing_cycle_days": 30,
        },
    )
    assert r.status_code == 422
