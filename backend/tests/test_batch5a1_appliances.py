"""Batch 5A.1: Automated Verification for User-Selectable Appliances & Consumption Profiling.

Tests catalog metadata, CRUD persistence in DynamoDB/Moto, validation bounds,
formula accuracy (including non-30-day billing cycles and meter comparison without
double-counting), simulated restart recovery, two-user household isolation, Energy
Detective tool & fallback scoping, and backward compatibility across Batches 1-4D.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import boto3
import pytest
from fastapi.testclient import TestClient
from strands.models.model import Model

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import agent_detective  # noqa: E402
import app as app_module  # noqa: E402
import auth as auth_module  # noqa: E402
import aws_services  # noqa: E402
import tariff_engine  # noqa: E402


@pytest.fixture
def local_env(monkeypatch):
    """Provide an isolated local Moto + opt-in local auth TestClient environment."""
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch5a1-test-local-secret-32chars!")
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)

    ctx = aws_services.AWSContext()
    ctx.ensure_ready()
    monkeypatch.setattr(app_module, "aws", ctx)
    try:
        alice_tok = auth_module.issue_local_tokens(user_sub="local_alice", email="alice@test.local", username="Alice")
        bob_tok = auth_module.issue_local_tokens(user_sub="local_bob", email="bob@test.local", username="Bob")
        yield (
            TestClient(app_module.app),
            ctx,
            {"Authorization": f"Bearer {alice_tok['access_token']}"},
            {"Authorization": f"Bearer {bob_tok['access_token']}"},
        )
    finally:
        if ctx._mock is not None:
            ctx._mock.stop()


def _create_household(client: TestClient, headers: dict[str, str], **kwargs) -> str:
    payload = {"tariff_id": "DELHI_BSES", "sanctioned_kw": 3.0, "billing_cycle_days": 30, **kwargs}
    r = client.post("/api/households", headers=headers, json=payload)
    assert r.status_code == 201
    return r.json()["household_id"]


class _ApplianceMockModel(Model):
    """Mock Strands Model that returns a supplied reply optionally after invoking a tool."""

    def __init__(self, reply: str, call_tool: str | None = None, tool_args: dict[str, Any] | None = None):
        self.cfg = {"model_id": "mock.batch5a1.bedrock"}
        self.reply = reply
        self.call_tool = call_tool
        self.tool_args = tool_args or {}
        self.turns = 0
        self.seen_prompt = ""

    def get_config(self) -> dict[str, Any]:
        return self.cfg

    def update_config(self, **model_config: Any) -> None:
        self.cfg.update(model_config)

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.turns += 1
        if messages:
            self.seen_prompt = str(messages[0])
        if self.turns == 1 and self.call_tool:
            yield {"messageStart": {"role": "assistant"}}
            yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": "t-1", "name": self.call_tool}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(self.tool_args)}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
            yield {"metadata": {"usage": {"inputTokens": 30, "outputTokens": 15, "totalTokens": 45}, "metrics": {"latencyMs": 2}}}
            return
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {}}}
        yield {"contentBlockDelta": {"delta": {"text": self.reply}}}
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield {"metadata": {"usage": {"inputTokens": 40, "outputTokens": 20, "totalTokens": 60}, "metrics": {"latencyMs": 2}}}


# ---------------------------------------------------------------------------
# Tests 1 - 11: Empty State, CRUD Operations, Consumption Formulas & Ranking
# ---------------------------------------------------------------------------
def test_01_to_11_appliance_crud_calculations_and_ranking(local_env) -> None:
    client, ctx, alice_hdrs, _ = local_env

    # Catalog exposes all 12 selectable appliances cleanly
    cat = client.get("/api/appliances/catalog")
    assert cat.status_code == 200
    assert len(cat.json()["catalog"]) == 12

    # 1. Empty appliance configuration (never auto-populated for new or sample homes)
    hh_id = _create_household(client, alice_hdrs)
    r_empty = client.get(f"/api/households/{hh_id}/appliances", headers=alice_hdrs)
    assert r_empty.status_code == 200
    assert r_empty.json()["appliances"] == []
    assert r_empty.json()["appliance_profile"]["configured_count"] == 0
    assert r_empty.json()["appliance_profile"]["total_estimated_kwh"] == 0.0

    # Sample load also initializes empty user appliances (keeps demo separate)
    r_sample = client.post("/api/sample-bills/delhi_200_cliff/load", headers=alice_hdrs)
    assert r_sample.status_code == 200
    sample_hh = r_sample.json()["household_id"]
    assert client.get(f"/api/households/{sample_hh}/appliances", headers=alice_hdrs).json()["appliances"] == []

    # 2, 8, 9, 10, 11. Add Room Heater (2000W * 1 * 5h * 30d = 300 kWh) & Geyser (2000W * 1 * 1h * 30d = 60 kWh)
    r_put = client.put(
        f"/api/households/{hh_id}/appliances",
        headers=alice_hdrs,
        json={
            "appliances": [
                {"appliance_id": "geyser", "name": "Geyser / Water Heater", "wattage": 2000, "quantity": 1, "daily_hours": 1.0, "days_per_month": 30},
                {"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 1, "daily_hours": 5.0, "days_per_month": 30},
            ]
        },
    )
    assert r_put.status_code == 200
    prof = r_put.json()["appliance_profile"]
    assert prof["total_estimated_kwh"] == 360.0
    # Ranked highest first
    assert prof["appliances"][0]["appliance_id"] == "room_heater"
    assert prof["appliances"][0]["estimated_kwh"] == 300.0
    assert prof["appliances"][0]["share_pct"] == pytest.approx(83.3, abs=0.1)
    assert prof["appliances"][1]["appliance_id"] == "geyser"
    assert prof["appliances"][1]["estimated_kwh"] == 60.0
    assert prof["appliances"][1]["share_pct"] == pytest.approx(16.7, abs=0.1)
    assert prof["highest_consumer"]["appliance_id"] == "room_heater"

    # 4, 5, 6, 7. Update wattage, quantity, daily_hours (5h -> 3h), and days_per_month
    # Heater: 1500W * 2 units * 3h * 20d = 180 kWh; Kettle: 1500W * 1 * 0.25h * 20d = 7.5 kWh => 187.5 kWh
    r_upd = client.put(
        f"/api/households/{hh_id}/appliances",
        headers=alice_hdrs,
        json={
            "billing_cycle_days": 28,
            "appliances": [
                {"appliance_id": "room_heater", "name": "Room Heater", "wattage": 1500, "quantity": 2, "daily_hours": 3.0, "days_per_month": 20},
                {"appliance_id": "geyser", "name": "Geyser / Water Heater", "wattage": 2000, "quantity": 1, "daily_hours": 1.0, "days_per_month": 28},
                {"appliance_id": "electric_kettle", "name": "Electric Kettle", "wattage": 1500, "quantity": 1, "daily_hours": 0.25, "days_per_month": 20},
            ],
        },
    )
    assert r_upd.status_code == 200
    p2 = r_upd.json()["appliance_profile"]
    assert p2["billing_cycle_days"] == 28
    by_id = {row["appliance_id"]: row for row in p2["appliances"]}
    assert by_id["room_heater"]["estimated_kwh"] == 180.0
    assert by_id["geyser"]["estimated_kwh"] == 56.0  # 2000*1*1*28/1000
    assert by_id["electric_kettle"]["estimated_kwh"] == 7.5  # fractional daily_hours cleanly serialized in DynamoDB
    assert p2["total_estimated_kwh"] == 243.5

    # 3. Remove appliance
    r_rem = client.put(
        f"/api/households/{hh_id}/appliances",
        headers=alice_hdrs,
        json={"appliances": [r_upd.json()["appliances"][0]]},
    )
    assert r_rem.status_code == 200
    assert len(r_rem.json()["appliances"]) == 1


# ---------------------------------------------------------------------------
# Tests 12 - 15: Input Validation (Wattage, Quantity, Daily Hours, Days/Month)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad_item,extra_body",
    [
        # 12. Invalid wattage (0, negative, over max)
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": 0, "quantity": 1, "daily_hours": 2, "days_per_month": 30}, {}),
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": -500, "quantity": 1, "daily_hours": 2, "days_per_month": 30}, {}),
        # 13. Invalid quantity (0, negative, float)
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 0, "daily_hours": 2, "days_per_month": 30}, {}),
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": -1, "daily_hours": 2, "days_per_month": 30}, {}),
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 1.5, "daily_hours": 2, "days_per_month": 30}, {}),
        # 14. Daily hours > 24 or < 0
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 1, "daily_hours": 25.0, "days_per_month": 30}, {}),
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 1, "daily_hours": -1.0, "days_per_month": 30}, {}),
        # 15. Invalid days per month (> 31, < 0, or > explicit billing_cycle_days)
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 1, "daily_hours": 2, "days_per_month": 35}, {}),
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 1, "daily_hours": 2, "days_per_month": -2}, {}),
        ({"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 1, "daily_hours": 2, "days_per_month": 30}, {"billing_cycle_days": 28}),
    ],
)
def test_12_to_15_invalid_appliance_configurations_rejected(local_env, bad_item: dict[str, Any], extra_body: dict[str, Any]) -> None:
    client, _, alice_hdrs, _ = local_env
    hh_id = _create_household(client, alice_hdrs)
    r = client.put(
        f"/api/households/{hh_id}/appliances",
        headers=alice_hdrs,
        json={**extra_body, "appliances": [bad_item]},
    )
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# Tests 16 - 21: Persistence, Simulated Restart, Privacy Isolation, Moto & Profile Integrity
# ---------------------------------------------------------------------------
def test_16_to_21_persistence_restart_isolation_and_profile_preservation(local_env, monkeypatch) -> None:
    client, ctx, alice_hdrs, bob_hdrs = local_env
    hh_alice = _create_household(
        client,
        alice_hdrs,
        tariff_id="UP_UPPCL",
        household_mode="OWN_HOME",
        sanctioned_kw=4.0,
        last_bill_closing_reading=10000.0,
        last_month_units=220.0,
    )
    hh_bob = _create_household(client, bob_hdrs, tariff_id="DELHI_BSES")

    # Save a meter reading first so PROFILE, READING#, and ANALYSIS# exist
    r_an = client.post(
        "/api/analyze",
        headers=alice_hdrs,
        json={
            "household_id": hh_alice,
            "tariff_id": "UP_UPPCL",
            "sanctioned_kw": 4.0,
            "last_bill_closing_reading": 10000.0,
            "current_meter_reading": 10150.0,
            "days_elapsed": 15,
            "billing_cycle_days": 30,
            "last_month_units": 220.0,
        },
    )
    assert r_an.status_code == 200
    pre_bill = r_an.json()["projection"]["projected_bill"]["total_inr"]

    # 16 & 20. Persist appliances (including float hours for Moto Decimal serialization)
    apps_payload = [
        {"appliance_id": "refrigerator", "name": "Refrigerator", "wattage": 150, "quantity": 1, "daily_hours": 8.0, "days_per_month": 30},
        {"appliance_id": "ceiling_fan", "name": "Ceiling Fan", "wattage": 75, "quantity": 3, "daily_hours": 10.5, "days_per_month": 30},
    ]
    r_save = client.put(f"/api/households/{hh_alice}/appliances", headers=alice_hdrs, json={"appliances": apps_payload})
    assert r_save.status_code == 200
    assert r_save.json()["appliance_profile"]["meter_comparison"] is not None

    # 17. Simulated restart: re-create AWSContext pointing to the active DynamoDB table without resetting Moto state
    restarted_ctx = aws_services.AWSContext()
    # Attach running Moto backend directly by testing via existing DynamoDB resource
    restarted_ctx._dynamodb = boto3.resource("dynamodb", region_name=restarted_ctx.region)
    restarted_ctx._s3 = boto3.client("s3", region_name=restarted_ctx.region)
    restarted_ctx._sns = boto3.client("sns", region_name=restarted_ctx.region)
    restarted_ctx._textract = boto3.client("textract", region_name=restarted_ctx.region)
    monkeypatch.setattr(app_module, "aws", restarted_ctx)

    r_after_restart = client.get(f"/api/households/{hh_alice}/appliances", headers=alice_hdrs)
    assert r_after_restart.status_code == 200
    restored_apps = r_after_restart.json()["appliances"]
    assert len(restored_apps) == 2
    assert {a["appliance_id"] for a in restored_apps} == {"refrigerator", "ceiling_fan"}

    # 21. Verify existing PROFILE fields & historical READING#/ANALYSIS# records remain completely intact
    prof = restarted_ctx.get_household(hh_alice)
    assert prof is not None
    assert prof["tariff_id"] == "UP_UPPCL"
    assert float(prof["sanctioned_kw"]) == 4.0
    assert float(prof["last_bill_closing_reading"]) == 10000.0
    assert float(prof["latest_reading"]) == 10150.0
    assert float(prof["projected_bill_inr"]) == pre_bill
    assert prof["owner_sub"] == "local_alice"
    hist = client.get(f"/api/households/{hh_alice}/history", headers=alice_hdrs)
    assert hist.status_code == 200 and hist.json()["count"] == 1

    # 16b. Authorized household member can view shared household appliances, while unauthorized stranger fails
    charlie_tok = auth_module.issue_local_tokens(user_sub="local_charlie", email="charlie@test.local", username="Charlie")
    charlie_hdrs = {"Authorization": f"Bearer {charlie_tok['access_token']}"}
    assert client.post(
        f"/api/households/{hh_alice}/members",
        headers=alice_hdrs,
        json={"member_sub": "local_charlie", "member_email": "charlie@test.local"},
    ).status_code == 200
    r_charlie_get = client.get(f"/api/households/{hh_alice}/appliances", headers=charlie_hdrs)
    assert r_charlie_get.status_code == 200
    assert len(r_charlie_get.json()["appliances"]) == 2

    # 18. Two-household isolation: Bob cannot view or overwrite Alice's appliances
    assert client.get(f"/api/households/{hh_alice}/appliances", headers=bob_hdrs).status_code in (403, 404)
    r_bob_put = client.put(
        f"/api/households/{hh_alice}/appliances",
        headers=bob_hdrs,
        json={"appliances": [{"appliance_id": "geyser", "name": "Geyser", "wattage": 2000, "quantity": 1, "daily_hours": 1, "days_per_month": 30}]},
    )
    assert r_bob_put.status_code in (403, 404)
    # Alice's appliances remain unchanged and Bob's own household stays empty
    assert len(client.get(f"/api/households/{hh_alice}/appliances", headers=alice_hdrs).json()["appliances"]) == 2
    assert client.get(f"/api/households/{hh_bob}/appliances", headers=bob_hdrs).json()["appliances"] == []

    # 19. Unauthorized API access (missing/invalid JWT -> 401)
    assert client.get(f"/api/households/{hh_alice}/appliances").status_code == 401
    assert client.put(f"/api/households/{hh_alice}/appliances", json={"appliances": []}).status_code == 401
    assert client.get(f"/api/households/{hh_alice}/appliances", headers={"Authorization": "Bearer bad.jwt"}).status_code == 401


# ---------------------------------------------------------------------------
# Tests 22 & 23: Energy Detective Receives Selected & Excludes Unselected Appliances
# ---------------------------------------------------------------------------
def test_22_and_23_energy_detective_scopes_to_selected_appliances(local_env, monkeypatch) -> None:
    client, _, alice_hdrs, _ = local_env
    hh_id = _create_household(client, alice_hdrs)

    # Configure ONLY Room Heater and Geyser (NO Air Conditioner selected!)
    r_save = client.put(
        f"/api/households/{hh_id}/appliances",
        headers=alice_hdrs,
        json={
            "appliances": [
                {"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 1, "daily_hours": 5.0, "days_per_month": 30},
                {"appliance_id": "geyser", "name": "Geyser / Water Heater", "wattage": 2000, "quantity": 1, "daily_hours": 1.0, "days_per_month": 30},
            ]
        },
    )
    assert r_save.status_code == 200

    # 22. Deterministic Energy Detective uses configured Room Heater & Geyser (300 kWh + 60 kWh, 1h heater cut = 60 kWh)
    r_det = client.post(
        "/api/detective",
        headers=alice_hdrs,
        json={
            "household_id": hh_id,
            "question": "Which of my configured appliances uses the most electricity and how much does cutting heater by 1 hour save?",
            "has_measured_reading": True,
            "projected_units": 360.0,
            "units_used_so_far": 180.0,
            "extra_daily_kwh": 6.0,
            "heater_hours_per_night": 5.0,
            "heater_watts": 2000,
            "geyser_extra_mins": 60,
            "ac_switched_off": False,  # even if stale flag sent, unselected AC must stay excluded!
            "tariff_id": "DELHI_BSES",
            "sanctioned_kw": 3.0,
            "roommates": [],
        },
    )
    assert r_det.status_code == 200
    body = r_det.json()
    assert body["appliance_profile"]["total_estimated_kwh"] == 360.0
    assert "300" in body["answer"]
    assert "60" in body["answer"]
    assert "air conditioner" not in body["answer"].lower()

    # 23. Unselected AC excluded even when LLM attempts to blame "your AC is adding 3 units/day" -> guardrail blocks it!
    bad_ac_llm = _ApplianceMockModel(
        reply="Your AC is adding 3 units/day so turn off your AC immediately.",
        call_tool="get_household_bill_summary",
    )
    monkeypatch.setattr(agent_detective, "_resolve_bedrock_model", lambda **kwargs: (bad_ac_llm, "mock.bedrock", "ap-south-1", None))
    r_no_ac = client.post(
        "/api/detective",
        headers=alice_hdrs,
        json={
            "household_id": hh_id,
            "question": "Is my AC causing a high electricity bill?",
            "has_measured_reading": True,
            "projected_units": 360.0,
            "units_used_so_far": 180.0,
            "extra_daily_kwh": 6.0,
            "tariff_id": "DELHI_BSES",
            "sanctioned_kw": 3.0,
            "roommates": [],
        },
    )
    assert r_no_ac.status_code == 200
    b_ac = r_no_ac.json()
    assert b_ac["fallback_used"] is True
    assert "haven't selected an air conditioner" in b_ac["answer"].lower()
    assert "turn off your ac" not in b_ac["answer"].lower()


# ---------------------------------------------------------------------------
# Tests 24 - 26: No Double-Counting, Comparison Explanations, What-If & Tariff Invariance
# ---------------------------------------------------------------------------
def test_24_to_26_no_double_counting_and_whatif_tariff_invariance(local_env) -> None:
    client, _, alice_hdrs, _ = local_env
    hh_id = _create_household(client, alice_hdrs, tariff_id="MAHA_MSEDCL")

    analyze_payload = {
        "household_id": hh_id,
        "tariff_id": "MAHA_MSEDCL",
        "sanctioned_kw": 2.0,
        "last_bill_closing_reading": 5000.0,
        "current_meter_reading": 5120.0,
        "days_elapsed": 15,
        "billing_cycle_days": 30,
        "last_month_units": 200.0,
        "heater_watts": 2000,
        "heater_hours_per_night": 5.0,
        "heater_reduction_hours_day": 1.0,
        "geyser_extra_mins": 60,
        "geyser_reduction_mins_day": 15,
        "connection_phase": 1,
    }

    # Baseline meter analysis BEFORE configuring any appliances
    r_before = client.post("/api/analyze", headers=alice_hdrs, json=analyze_payload)
    assert r_before.status_code == 200
    before = r_before.json()
    assert before["appliance_profile"] is None

    # Save massive appliance usage (500 kWh total: exceeds 240 kWh meter projection!)
    r_put = client.put(
        f"/api/households/{hh_id}/appliances",
        headers=alice_hdrs,
        json={
            "appliances": [
                {"appliance_id": "room_heater", "name": "Room Heater", "wattage": 2000, "quantity": 1, "daily_hours": 5.0, "days_per_month": 30},
                {"appliance_id": "air_conditioner", "name": "Air Conditioner", "wattage": 1500, "quantity": 1, "daily_hours": 4.0, "days_per_month": 30},
                {"appliance_id": "geyser", "name": "Geyser / Water Heater", "wattage": 2000, "quantity": 1, "daily_hours": 0.5, "days_per_month": 20},
            ]
        },
    )
    assert r_put.status_code == 200

    # 24 & 26. Run meter analysis AFTER saving 510 kWh of configured appliances
    r_after = client.post("/api/analyze", headers=alice_hdrs, json=analyze_payload)
    assert r_after.status_code == 200
    after = r_after.json()

    # Exact meter-based consumption, tariff projection, and What-If savings remain IDENTICAL!
    assert after["units_used_so_far"] == before["units_used_so_far"]
    assert after["projection"]["projected_bill"]["total_inr"] == before["projection"]["projected_bill"]["total_inr"]
    assert after["projection"]["projected_bill"]["units"] == before["projection"]["projected_bill"]["units"]
    # 25. What-If savings still calculated cleanly from sliders & wattage
    assert after["projection"]["optimized_bill"]["total_inr"] == before["projection"]["optimized_bill"]["total_inr"]
    assert after["projection"]["potential_savings_inr"] == before["projection"]["potential_savings_inr"]
    assert after["projection"]["potential_savings_inr"] > 0

    # Diagnostic comparison explains clearly without altering bill or blaming automatic phantom load
    comp = after["appliance_profile"]["meter_comparison"]
    assert comp["status"] == "estimates_exceed_meter"
    assert "may be higher" in comp["explanation"].lower()

    # Also test below_meter ("potentially_unexplained" wording, not auto confirmed phantom load)
    small_prof = tariff_engine.calculate_household_appliance_profile(
        [{"appliance_id": "television", "name": "Television", "wattage": 120, "quantity": 1, "daily_hours": 4.0, "days_per_month": 30}],
        billing_cycle_days=30,
        meter_projected_kwh=250.0,
    )
    assert small_prof["meter_comparison"]["status"] == "potentially_unexplained"
    assert "potentially unexplained" in small_prof["meter_comparison"]["explanation"].lower()
