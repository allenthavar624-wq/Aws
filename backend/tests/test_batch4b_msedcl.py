"""Independent official verification & regression tests for Batch 4B (Maharashtra MSEDCL LT-I Residential).

All Maharashtra expected values are derived independently from:
- MERC Review Order in Case No. 75 of 2025 (dated 25 March 2026, effective 1 April 2026 for FY 2026-27)
- Maharashtra Electricity Duty Act, 2016 (Section 2(1)(e) & Schedule A Part A = 16%) & MSEDCL Commercial Circular No. 273
- MSEDCL Commercial Circular No. 354 (dated 15 April 2026, ToSE = Nil for Residential)
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app as app_module
import auth as auth_module
import aws_services
from agent_detective import _build_registered_tools, run_energy_detective
from app import app
from tariff_engine import (
    calculate_bill,
    evaluate_tariff_cliff_risk,
    get_tariff_thresholds,
    project_monthly_curve,
)


# ---------------------------------------------------------------------------
# 1 & 2. Official MSEDCL slab boundaries & just-below / just-above transitions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "units,exp_energy,exp_wheeling,exp_fixed,exp_duty,exp_total",
    [
        # 0 units: Fixed = 130.00, Duty = 16% * 130 = 20.80 -> 150.80
        (0.0, 0.00, 0.00, 130.00, 20.80, 150.80),
        # 100 units (top of Slab 1 @ 3.96): E=396.00, W=160.00, F=130.00, Base=686.00, ED=109.76 -> 795.76
        (100.0, 396.00, 160.00, 130.00, 109.76, 795.76),
        # 101 units (first unit in Slab 2 @ 10.80): E=406.80, W=161.60, F=130.00, Base=698.40, ED=111.74 -> 810.14
        (101.0, 406.80, 161.60, 130.00, 111.74, 810.14),
        # 300 units (top of Slab 2 @ 10.80): E=396+2160=2556.00, W=480.00, F=130.00, Base=3166.00, ED=506.56 -> 3672.56
        (300.0, 2556.00, 480.00, 130.00, 506.56, 3672.56),
        # 301 units (first unit in Slab 3 @ 15.03): E=2571.03, W=481.60, F=130.00, Base=3182.63, ED=509.22 -> 3691.85
        (301.0, 2571.03, 481.60, 130.00, 509.22, 3691.85),
        # 500 units (top of Slab 3 @ 15.03): E=2556+3006=5562.00, W=800.00, F=130.00, Base=6492.00, ED=1038.72 -> 7530.72
        (500.0, 5562.00, 800.00, 130.00, 1038.72, 7530.72),
        # 501 units (first unit in Slab 4 @ 17.53): E=5579.53, W=801.60, F=130.00, Base=6511.13, ED=1041.78 -> 7552.91
        (501.0, 5579.53, 801.60, 130.00, 1041.78, 7552.91),
    ],
)
def test_msedcl_verified_slab_boundaries_and_step_transitions(
    units: float,
    exp_energy: float,
    exp_wheeling: float,
    exp_fixed: float,
    exp_duty: float,
    exp_total: float,
) -> None:
    bill = calculate_bill(units=units, sanctioned_kw=2.0, tariff_id="MAHA_MSEDCL", connection_phase=1)
    assert bill["energy_charge_inr"] == exp_energy
    assert bill["wheeling_charge_inr"] == exp_wheeling
    assert bill["fixed_charge_inr"] == exp_fixed
    assert bill["electricity_duty_inr"] == exp_duty
    assert bill["tose_inr"] == 0.0
    assert bill["surcharge_inr"] == 0.0
    assert bill["duty_and_surcharge_inr"] == exp_duty
    assert bill["total_inr"] == exp_total


# ---------------------------------------------------------------------------
# 3. Fixed charge calculation (Single Phase, Three Phase, >10 kW Load)
# ---------------------------------------------------------------------------


def test_msedcl_fixed_charge_per_connection_and_phase_rules() -> None:
    # Single-phase residential: fixed = Rs 130 regardless of small kW variations (2 kW vs 5 kW)
    b_1p_2kw = calculate_bill(units=100, sanctioned_kw=2.0, tariff_id="MAHA_MSEDCL", connection_phase=1)
    b_1p_5kw = calculate_bill(units=100, sanctioned_kw=5.0, tariff_id="MAHA_MSEDCL", connection_phase=1)
    assert b_1p_2kw["fixed_charge_inr"] == 130.00
    assert b_1p_5kw["fixed_charge_inr"] == 130.00
    assert b_1p_2kw["connection_phase"] == 1

    # Three-phase residential up to 10 kW: Rs 435/conn/month
    b_3p_5kw = calculate_bill(units=400, sanctioned_kw=5.0, tariff_id="MAHA_MSEDCL", connection_phase=3)
    assert b_3p_5kw["fixed_charge_inr"] == 435.00
    assert b_3p_5kw["connection_phase"] == 3

    # Three-phase above 10 kW: Rs 435 + Rs 215 per 10 kW load or part thereof above 10 kW = Rs 650 (verified on wss.mahadiscom.in)
    b_3p_15kw = calculate_bill(units=400, sanctioned_kw=15.0, tariff_id="MAHA_MSEDCL", connection_phase=3)
    assert b_3p_15kw["fixed_charge_inr"] == 650.00

    # Auto-inferred phase when omitted: <=7.5 kW -> 1-Phase (130), >7.5 kW -> 3-Phase (435)
    assert calculate_bill(units=100, sanctioned_kw=3.0, tariff_id="MAHA_MSEDCL")["fixed_charge_inr"] == 130.00
    assert calculate_bill(units=100, sanctioned_kw=10.0, tariff_id="MAHA_MSEDCL")["fixed_charge_inr"] == 435.00


# ---------------------------------------------------------------------------
# 4. Wheeling charge separation (no double-counting)
# ---------------------------------------------------------------------------


def test_msedcl_wheeling_charge_is_separated_and_never_double_counted() -> None:
    # 400 units: Energy = 100*3.96 + 200*10.80 + 100*15.03 = 4059.00 (NOT mixed with wheeling)
    # Wheeling = 400 * 1.60 = 640.00 (charged once)
    bill = calculate_bill(units=400, sanctioned_kw=2.0, tariff_id="MAHA_MSEDCL", connection_phase=1)
    assert bill["energy_charge_inr"] == 4059.00
    assert bill["wheeling_charge_inr"] == 640.00
    assert bill["slab_lines"] == [
        {"range": "1-100", "units": 100.0, "rate": 3.96, "charge_inr": 396.00},
        {"range": "101-300", "units": 200.0, "rate": 10.8, "charge_inr": 2160.00},
        {"range": "301-500", "units": 100.0, "rate": 15.03, "charge_inr": 1503.00},
    ]


# ---------------------------------------------------------------------------
# 5. Electricity Duty base calculation (Fixed + Energy + Wheeling + FAC) & ToSE Nil
# ---------------------------------------------------------------------------


def test_msedcl_electricity_duty_applies_to_full_consumption_base_and_tose_is_nil() -> None:
    # 200 units Single Phase with FAC=0.00:
    # Energy = 100*3.96 + 100*10.80 = 1476.00
    # Wheeling = 200*1.60 = 320.00
    # Fixed = 130.00
    # Taxable base = 1476 + 320 + 130 = 1926.00
    # ED (16% of 1926.00) = 308.16  (NOT 16% of energy only, which would be 236.16)
    # Total = 1926.00 + 308.16 = 2234.16
    bill = calculate_bill(units=200, sanctioned_kw=2.0, tariff_id="MAHA_MSEDCL", connection_phase=1, fac_per_unit=0.0)
    assert bill["gross_before_duty_inr"] == 1926.00
    assert bill["electricity_duty_inr"] == 308.16
    assert bill["tose_inr"] == 0.00
    assert bill["total_inr"] == 2234.16


# ---------------------------------------------------------------------------
# 6. FAC calculation & missing FAC handling (cross-checked against official MSEDCL values)
# ---------------------------------------------------------------------------


def test_msedcl_fac_missing_vs_supplied_flat_and_slab_rates() -> None:
    # A) Missing FAC -> fac_charge_inr=0, flagged explicitly as unavailable variable estimate
    bill_missing = calculate_bill(units=200, sanctioned_kw=2.0, tariff_id="MAHA_MSEDCL", connection_phase=1)
    assert bill_missing["fac_charge_inr"] == 0.00
    assert bill_missing["fac_status"] == "unavailable"
    assert bill_missing["is_estimate"] is True
    assert "FAC (Fuel Adjustment Charge)" in bill_missing["variable_charges_unavailable"]
    assert any("FAC" in note for note in bill_missing["tariff_notes"])

    # B) Flat explicit FAC = Rs 0.40/unit on 200u:
    # FAC = 80.00; Base = 1476 + 320 + 130 + 80 = 2006.00; ED = 0.16 * 2006 = 320.96 -> 2326.96
    bill_flat_fac = calculate_bill(
        units=200, sanctioned_kw=2.0, tariff_id="MAHA_MSEDCL", connection_phase=1, fac_per_unit=0.40
    )
    assert bill_flat_fac["fac_charge_inr"] == 80.00
    assert bill_flat_fac["fac_status"] == "applied"
    assert bill_flat_fac["is_estimate"] is False
    assert bill_flat_fac["variable_charges_unavailable"] == []
    assert bill_flat_fac["electricity_duty_inr"] == 320.96
    assert bill_flat_fac["total_inr"] == 2326.96

    # C) Slab-wise FAC schedule matching MSEDCL official Nov-2026 FAC schedule (0.30, 0.55, 0.75, 0.85):
    nov_fac_slabs = [
        {"up_to": 100, "rate": 0.30},
        {"up_to": 300, "rate": 0.55},
        {"up_to": 500, "rate": 0.75},
        {"up_to": None, "rate": 0.85},
    ]
    # Verified directly against official wss.mahadiscom.in calculator outputs:
    b100 = calculate_bill(100, 2.0, "MAHA_MSEDCL", connection_phase=1, fac_slab_rates=nov_fac_slabs)
    assert (b100["fac_charge_inr"], b100["electricity_duty_inr"], b100["total_inr"]) == (30.00, 114.56, 830.56)

    b200 = calculate_bill(200, 2.0, "MAHA_MSEDCL", connection_phase=1, fac_slab_rates=nov_fac_slabs)
    assert (b200["fac_charge_inr"], b200["electricity_duty_inr"], b200["total_inr"]) == (85.00, 321.76, 2332.76)

    b400_3p = calculate_bill(400, 5.0, "MAHA_MSEDCL", connection_phase=3, fac_slab_rates=nov_fac_slabs)
    assert (b400_3p["fixed_charge_inr"], b400_3p["fac_charge_inr"], b400_3p["electricity_duty_inr"], b400_3p["total_inr"]) == (
        435.00,
        215.00,
        855.84,
        6204.84,
    )

    b600 = calculate_bill(600, 2.0, "MAHA_MSEDCL", connection_phase=1, fac_slab_rates=nov_fac_slabs)
    assert (b600["fac_charge_inr"], b600["electricity_duty_inr"], b600["total_inr"]) == (375.00, 1404.80, 10184.80)


# ---------------------------------------------------------------------------
# 7 & 8. Complete itemized bill & billing-cycle variations + Strands integration
# ---------------------------------------------------------------------------


def test_msedcl_complete_itemized_bill_and_cycle_proration() -> None:
    # 15-day billing cycle, 100 units, 1-Phase:
    # Prorated Fixed = 130 * 15 / 30 = 65.00
    # Energy = 396.00, Wheeling = 160.00, Base = 621.00, ED = 99.36 -> Total = 720.36
    b_15d = calculate_bill(
        units=100,
        sanctioned_kw=2.0,
        tariff_id="MAHA_MSEDCL",
        billing_cycle_days=15,
        connection_phase=1,
    )
    assert b_15d["fixed_charge_inr"] == 65.00
    assert b_15d["electricity_duty_inr"] == 99.36
    assert b_15d["total_inr"] == 720.36
    assert any("15-day" in note for note in b_15d["tariff_notes"])

    # 28-day cycle via project_monthly_curve forwards billing_cycle_days & phase:
    # 100 units in 14 elapsed days, baseline 100u/28d, 28-day cycle -> projected 200.0 units
    # Fixed = round(130 * 28 / 30, 2) = 121.33; Base = 1476 + 320 + 121.33 = 1917.33
    # ED = round(1917.33 * 0.16, 2) = 306.77 -> Total = 2224.10
    proj = project_monthly_curve(
        cycle_days=28,
        days_elapsed=14,
        units_used_so_far=100.0,
        baseline_daily_units=100.0 / 28.0,
        cold_wave_multipliers=[1.0] * 14,
        tariff_id="MAHA_MSEDCL",
        sanctioned_kw=2.0,
        connection_phase=1,
    )
    pb = proj["projected_bill"]
    assert pb["units"] == 200.0
    assert pb["fixed_charge_inr"] == 121.33
    assert pb["electricity_duty_inr"] == 306.77
    assert pb["total_inr"] == 2224.10

    # Strands agent tool exposes full Maharashtra itemized charges & unavailable FAC flag cleanly
    tools = {
        t.tool_name: t
        for t in _build_registered_tools(
            {
                "household_id": "hh_pune_1",
                "tariff_id": "MAHA_MSEDCL",
                "sanctioned_kw": 2.0,
                "billing_cycle_days": 30,
                "connection_phase": 1,
                "has_measured_reading": True,
                "units_used_so_far": 150.0,
                "projected_units": 300.0,
            }
        )
    }
    tool_bill = tools["analyze_tariff_slab"](units=300.0)
    assert tool_bill["wheeling_charge_inr"] == 480.00
    assert tool_bill["electricity_duty_inr"] == 506.56
    assert tool_bill["fac_status"] == "unavailable"
    assert tool_bill["is_estimate"] is True

    det_res = run_energy_detective(
        extra_daily_kwh=4.0,
        projected_units=340.0,
        tariff_id="MAHA_MSEDCL",
        sanctioned_kw=2.0,
        target_limit_units=300.0,
        remaining_days=15,
        heater_hours_per_night=2.0,
        heater_watts=1500,
        connection_phase=1,
    )
    assert "estimate" in det_res["answer"].lower()
    assert "fac" in det_res["answer"].lower()


# ---------------------------------------------------------------------------
# 9 & 10. Tariff cliff detection & projected bill impact for MSEDCL
# ---------------------------------------------------------------------------


def test_msedcl_tariff_cliff_thresholds_and_projected_impact() -> None:
    assert get_tariff_thresholds("MAHA_MSEDCL") == [100.0, 300.0, 500.0]

    # Crossing 100-unit slab threshold: 90u used -> 125u projected (+25u in 101-300 slab @ 10.80 + 1.60 wheeling + 16% ED)
    # 25 * (10.80 + 1.60) * 1.16 = 310.00 * 1.16 = 359.60 (exact diff: 1155.36 - 795.76 = 359.60)
    risk_100 = evaluate_tariff_cliff_risk("MAHA_MSEDCL", units_used_so_far=90.0, projected_units=125.0, sanctioned_kw=2.0)
    assert risk_100["should_alert"] is True
    assert risk_100["next_threshold_units"] == 100.0
    assert risk_100["bill_at_threshold_inr"] == 795.76
    assert risk_100["projected_bill_inr"] == 1155.36
    assert risk_100["bill_impact_inr"] == 359.60
    assert risk_100["is_estimate"] is True

    # Already past 100u, safely below 300u -> no false alert
    risk_safe = evaluate_tariff_cliff_risk("MAHA_MSEDCL", units_used_so_far=150.0, projected_units=280.0, sanctioned_kw=2.0)
    assert risk_safe["should_alert"] is False
    assert risk_safe["reason"] == "below_next_threshold"
    assert risk_safe["next_threshold_units"] == 300.0

    # Above all thresholds (>500u) -> no false alert
    risk_above = evaluate_tariff_cliff_risk("MAHA_MSEDCL", units_used_so_far=520.0, projected_units=650.0, sanctioned_kw=2.0)
    assert risk_above["should_alert"] is False
    assert risk_above["reason"] == "already_above_all_thresholds"


# ---------------------------------------------------------------------------
# 11. Decimal rounding & API validation checks
# ---------------------------------------------------------------------------


def test_msedcl_decimal_rounding_and_api_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    # 150.5 units, 1-Phase:
    # E = 100*3.96 + 50.5*10.80 = 396.00 + 545.40 = 941.40
    # W = 150.5 * 1.60 = 240.80
    # F = 130.00
    # Base = 1312.20; ED = 0.16 * 1312.20 = 209.952 -> 209.95; Total = 1522.15
    bill_dec = calculate_bill(units=150.5, sanctioned_kw=2.0, tariff_id="MAHA_MSEDCL", connection_phase=1)
    assert bill_dec["energy_charge_inr"] == 941.40
    assert bill_dec["wheeling_charge_inr"] == 240.80
    assert bill_dec["electricity_duty_inr"] == 209.95
    assert bill_dec["total_inr"] == 1522.15

    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch4b_test_local_secret_minimum_32chars")
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    monkeypatch.setattr(app_module, "aws", aws_services.AWSContext())
    tokens = auth_module.issue_local_tokens(user_sub="local_b4b", email="b4b@example.com", username="B4B", live_mode_override=False)

    client = TestClient(app)
    r_calc = client.get("/api/bill-calc?units=200&tariff_id=MAHA_MSEDCL&sanctioned_kw=2&connection_phase=1")
    assert r_calc.status_code == 200
    body = r_calc.json()
    assert body["energy_charge_inr"] == 1476.00
    assert body["wheeling_charge_inr"] == 320.00
    assert body["fixed_charge_inr"] == 130.00
    assert body["electricity_duty_inr"] == 308.16
    assert body["total_inr"] == 2234.16
    assert body["is_estimate"] is True

    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    r_analyze = client.post(
        "/api/analyze",
        headers=headers,
        json={
            "tariff_id": "MAHA_MSEDCL",
            "sanctioned_kw": 2.0,
            "last_bill_closing_reading": 10000,
            "last_month_units": 150,
            "current_meter_reading": 10150,
            "days_elapsed": 15,
            "billing_cycle_days": 30,
            "connection_phase": 1,
        },
    )
    assert r_analyze.status_code == 200
    pb = r_analyze.json()["projection"]["projected_bill"]
    assert pb["wheeling_charge_inr"] > 0
    assert pb["fac_status"] == "unavailable"
    assert pb["is_estimate"] is True

    # Invalid connection_phase rejected cleanly with 422
    r_bad = client.post(
        "/api/analyze",
        headers=headers,
        json={
            "tariff_id": "MAHA_MSEDCL",
            "sanctioned_kw": 2.0,
            "last_bill_closing_reading": 10000,
            "last_month_units": 150,
            "current_meter_reading": 10100,
            "days_elapsed": 10,
            "billing_cycle_days": 30,
            "connection_phase": 2,
        },
    )
    assert r_bad.status_code == 422


# ---------------------------------------------------------------------------
# 12. Regression tests confirming Delhi, UP, Punjab, PG remain UNCHANGED
# ---------------------------------------------------------------------------


def test_non_maharashtra_discoms_remain_unchanged() -> None:
    # Delhi BSES 3 kW: <=200u -> Rs 0 total;
    # 201u -> Energy=604.50, Fixed=150.00, Duty(5%)+Surcharge(8%)=13%*604.50=78.585 (78.59)
    # Gross=833.085, 50% subsidy=416.5425 -> Total=416.54
    b_delhi_zero = calculate_bill(units=200, sanctioned_kw=3.0, tariff_id="DELHI_BSES")
    assert b_delhi_zero["total_inr"] == 0.0
    assert b_delhi_zero["wheeling_charge_inr"] == 0.0

    b_delhi_201 = calculate_bill(units=201, sanctioned_kw=3.0, tariff_id="DELHI_BSES")
    assert b_delhi_201["energy_charge_inr"] == 604.50
    assert b_delhi_201["fixed_charge_inr"] == 150.00
    assert b_delhi_201["duty_and_surcharge_inr"] == 78.59
    assert b_delhi_201["total_inr"] == 416.54
    assert b_delhi_201["is_estimate"] is False

    # UP UPPCL 350u, 4 kW: Fixed=440, Energy=150*5.5+150*6.0+50*6.5=2050, Duty(5%)+Surcharge(2%)=143.50 -> 2633.50
    b_up = calculate_bill(units=350, sanctioned_kw=4.0, tariff_id="UP_UPPCL")
    assert b_up["energy_charge_inr"] == 2050.00
    assert b_up["fixed_charge_inr"] == 440.00
    assert b_up["duty_and_surcharge_inr"] == 143.50
    assert b_up["total_inr"] == 2633.50

    # Punjab PSPCL 290u, 2 kW: <=300u free subsidy -> Rs 0.00
    b_pb = calculate_bill(units=290, sanctioned_kw=2.0, tariff_id="PUNJAB_PSPCL")
    assert b_pb["total_inr"] == 0.0

    # PG Sub-Meter 200u @ flat override Rs 12/u -> Rs 2400.00
    b_pg = calculate_bill(units=200, sanctioned_kw=1.0, tariff_id="PG_SUBMETER", flat_rate_override=12.0)
    assert b_pg["total_inr"] == 2400.00
    assert b_pg["wheeling_charge_inr"] == 0.0
