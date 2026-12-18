"""Focused regression tests for Batch 2B What-If and Flatmate Fair-Split fixes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app as app_module
import auth as auth_module
import aws_services
from agent_detective import _compute_fair_flatmate_split
from tariff_engine import calculate_bill, project_monthly_curve


# ---------------------------------------------------------------------------
# 1. What-If slider baseline & floor tests (backend/tariff_engine.py)
# ---------------------------------------------------------------------------


def test_whatif_max_sliders_never_drop_below_base_load() -> None:
    # Last month baseline: 150 units / 30 days = 5.0 kWh/day
    # Current 15-day pace: 120 units / 15 days = 8.0 kWh/day (+3.0 winter spike)
    # Controllable appliances: 2h @ 1500W = 3.0 kWh/day + 0 geyser
    proj = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=120.0,
        baseline_daily_units=5.0,
        cold_wave_multipliers=[1.0] * 15,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
        heater_watts=1500,
        heater_hours_per_night=2.0,
        geyser_extra_mins=0,
        heater_reduction_hours_day=10.0,  # Huge slider attempt
        geyser_reduction_mins_day=120,
    )
    # Must NEVER drop below 5.0 kWh/day base load (120 + 15 * 5.0 = 195.0, NOT 0.6 * 5 = 3.0/day)
    assert proj["whatif"]["base_load_daily_kwh"] == 5.0
    assert proj["optimized_bill"]["units"] == 195.0
    assert proj["optimized_bill"]["total_inr"] == calculate_bill(195.0, 3.0, "DELHI_BSES")["total_inr"]


def test_whatif_zero_appliance_hours_yields_zero_reduction() -> None:
    proj = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=120.0,
        baseline_daily_units=5.0,
        cold_wave_multipliers=[1.0] * 15,
        tariff_id="DELHI_BSES",
        heater_watts=1500,
        heater_hours_per_night=0.0,
        geyser_extra_mins=0,
        heater_reduction_hours_day=2.0,
        geyser_reduction_mins_day=30,
    )
    assert proj["whatif"]["heater_reduction_kwh_day"] == 0.0
    assert proj["whatif"]["geyser_reduction_kwh_day"] == 0.0
    assert proj["optimized_bill"]["units"] == proj["projected_bill"]["units"]
    assert proj["potential_savings_inr"] == 0.0


def test_whatif_sensible_reduction_and_non_negative() -> None:
    proj = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=135.0,  # 9.0/day
        baseline_daily_units=5.0,
        cold_wave_multipliers=[1.0] * 15,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
        heater_watts=2000,
        heater_hours_per_night=2.0,
        geyser_extra_mins=0,
        heater_reduction_hours_day=1.0,  # cuts 2.0 kWh/day -> 7.0/day for remaining 15 days
        geyser_reduction_mins_day=0,
    )
    # 135 + 15 * 7.0 = 240.0 (vs 135 + 15 * 9.0 = 270.0)
    assert proj["projected_bill"]["units"] == 270.0
    assert proj["optimized_bill"]["units"] == 240.0
    assert proj["optimized_bill"]["units"] <= proj["projected_bill"]["units"]
    assert proj["potential_savings_inr"] > 0.0


# ---------------------------------------------------------------------------
# 2. Heater wattage conversion tests (1000W, 1500W, 2000W)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "watts,expected_kwh_day,expected_opt_units",
    [
        (1000, 1.0, 255.0),  # 270 - 15 * 1.0 = 255.0
        (1500, 1.5, 247.5),  # 270 - 15 * 1.5 = 247.5
        (2000, 2.0, 240.0),  # 270 - 15 * 2.0 = 240.0
    ],
)
def test_heater_wattage_conversion_updates_consumption_and_savings(
    watts: int,
    expected_kwh_day: float,
    expected_opt_units: float,
) -> None:
    proj = project_monthly_curve(
        cycle_days=30,
        days_elapsed=15,
        units_used_so_far=135.0,  # 9.0/day -> 270.0 projected
        baseline_daily_units=4.5,
        cold_wave_multipliers=[1.0] * 15,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
        heater_watts=watts,
        heater_hours_per_night=2.0,
        geyser_extra_mins=0,
        heater_reduction_hours_day=1.0,
        geyser_reduction_mins_day=0,
    )
    assert proj["whatif"]["heater_watts"] == watts
    assert proj["whatif"]["heater_kw"] == round(watts / 1000.0, 2)
    assert proj["whatif"]["heater_reduction_kwh_day"] == expected_kwh_day
    assert proj["optimized_bill"]["units"] == expected_opt_units
    expected_bill = calculate_bill(expected_opt_units, 3.0, "DELHI_BSES")["total_inr"]
    assert proj["optimized_bill"]["total_inr"] == expected_bill


# ---------------------------------------------------------------------------
# 3. Flatmate Fair-Split tests (backend/agent_detective.py & app.py)
# ---------------------------------------------------------------------------


def test_flatmate_split_respects_pg_flat_rate_override() -> None:
    roommates = [
        {"name": "Aarav", "heater_hours": 0.0, "heater_watts": 0},
        {"name": "Rohan", "heater_hours": 4.0, "heater_watts": 1500},
    ]
    # 300 units at ₹12/unit = ₹3600 total
    # Rohan heater = 1.5 kW * 4h * 30d = 180 units -> ₹2160
    # Shared baseline = 120 units -> ₹1440 -> ₹720 each
    split = _compute_fair_flatmate_split(
        projected_units=300.0,
        tariff_id="PG_SUBMETER",
        sanctioned_kw=2.0,
        roommates=roommates,
        cycle_days=30,
        flat_rate_override=12.0,
    )
    assert split["total_projected_bill_inr"] == 3600.0
    assert split["baseline_shared_inr"] == 1440.0
    assert split["heater_spike_pool_inr"] == 2160.0
    assert split["members"][0]["fair_total_inr"] == 720.0
    assert split["members"][1]["fair_total_inr"] == 2880.0
    assert round(sum(m["fair_total_inr"] for m in split["members"]), 2) == 3600.0


def test_flatmate_split_uses_actual_cycle_days_and_individual_wattages() -> None:
    roommates = [
        {"name": "Aarav", "heater_hours": 0.0, "heater_watts": 0},
        {"name": "Rohan", "heater_hours": 2.0, "heater_watts": 2000},  # 4.0 kWh/day * 28d = 112 kWh
        {"name": "Kabir", "heater_hours": 2.0, "heater_watts": 1000},  # 2.0 kWh/day * 28d = 56 kWh
    ]
    split = _compute_fair_flatmate_split(
        projected_units=350.0,
        tariff_id="UP_UPPCL",
        sanctioned_kw=4.0,
        roommates=roommates,
        cycle_days=28,
    )
    assert split["cycle_days"] == 28
    assert split["individual_units_kwh"] == 168.0
    assert split["shared_units_kwh"] == 182.0
    # Rohan uses 2x the wattage of Kabir for same hours -> 2x heater spike share
    assert split["members"][1]["individual_kwh"] == 112.0
    assert split["members"][2]["individual_kwh"] == 56.0
    assert split["members"][1]["heater_spike_share_inr"] > split["members"][2]["heater_spike_share_inr"]
    # Sum of all roommate shares must exactly equal total projected bill
    total_sum = round(sum(m["fair_total_inr"] for m in split["members"]), 2)
    assert total_sum == split["total_projected_bill_inr"]
    assert "28-day cycle" in split["allocation_method"]


def test_flatmate_split_rejects_missing_or_invalid_roommate_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="Missing heater_watts"):
        _compute_fair_flatmate_split(
            projected_units=300.0,
            tariff_id="UP_UPPCL",
            sanctioned_kw=3.0,
            roommates=[{"name": "Rohan", "heater_hours": 3.0}],
        )

    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch2b_test_local_secret_minimum_32chars")
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    monkeypatch.setattr(app_module, "aws", aws_services.AWSContext())

    tokens = auth_module.issue_local_tokens(user_sub="local_batch2b", email="b2b@example.com", username="B2B", live_mode_override=False)
    client = TestClient(app_module.app)
    r_bad = client.post(
        "/api/detective",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
        json={
            "extra_daily_kwh": 4.0,
            "projected_units": 350.0,
            "tariff_id": "UP_UPPCL",
            "sanctioned_kw": 3.0,
            "target_limit_units": 300.0,
            "remaining_days": 15,
            "billing_cycle_days": 30,
            "household_mode": "SHARED_FLAT",
            "roommates": [{"name": "Rohan", "heater_hours": -2.0, "heater_watts": 2000}],
        },
    )
    assert r_bad.status_code == 422
