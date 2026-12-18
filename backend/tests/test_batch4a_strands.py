"""Batch 4A tests for genuine Strands Agents SDK + Amazon Bedrock integration."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from botocore.exceptions import ClientError, ReadTimeoutError
from fastapi.testclient import TestClient
from strands.models.bedrock import BedrockModel
from strands.models.model import Model
from strands.types.exceptions import ModelThrottledException

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import agent_detective
import app as app_module
import auth as auth_module
import aws_services

EXPECTED_TOOL_NAMES = {
    "calculate_appliance_consumption",
    "analyze_tariff_slab",
    "evaluate_tariff_cliff_risk",
    "calculate_what_if_savings",
    "get_weather_impact",
    "get_household_bill_summary",
    "get_flatmate_bill_split",
    "get_historical_meter_readings",
}


class MockToolLoopModel(Model):
    """Genuine Strands Model subclass simulating multi-turn tool calls without AWS Bedrock."""

    def __init__(self, tool_name: str, tool_args: dict[str, Any], answer_builder=None, model_id: str = "mock.bedrock.nova-pro"):
        self.cfg: dict[str, Any] = {"model_id": model_id}
        self.tool_name = tool_name
        self.tool_args = tool_args
        self.answer_builder = answer_builder
        self.seen_tool_specs: list[dict[str, Any]] = []
        self.seen_messages: list[Any] = []
        self.call_count = 0

    def get_config(self) -> dict[str, Any]:
        return self.cfg

    def update_config(self, **model_config: Any) -> None:
        self.cfg.update(model_config)

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.call_count += 1
        self.seen_messages = list(messages)
        if tool_specs:
            self.seen_tool_specs = list(tool_specs)

        if self.call_count == 1:
            yield {"messageStart": {"role": "assistant"}}
            yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": "tool-call-1", "name": self.tool_name}}}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(self.tool_args)}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
            yield {"metadata": {"usage": {"inputTokens": 40, "outputTokens": 20, "totalTokens": 60}, "metrics": {"latencyMs": 5}}}
        else:
            # Extract deterministic toolResult injected back into messages by Strands loop
            tool_result_data: dict[str, Any] = {}
            for msg in reversed(messages):
                for block in msg.get("content", []):
                    if isinstance(block, dict) and "toolResult" in block:
                        for item in block["toolResult"].get("content", []):
                            if "text" in item:
                                try:
                                    tool_result_data = json.loads(item["text"].replace("'", '"'))
                                except Exception:
                                    tool_result_data = {"raw": item["text"]}
                        break
                if tool_result_data:
                    break

            final_text = (
                self.answer_builder(tool_result_data, messages)
                if self.answer_builder
                else f"Verified via tool {self.tool_name}: {tool_result_data}"
            )
            yield {"messageStart": {"role": "assistant"}}
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": final_text}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
            yield {"metadata": {"usage": {"inputTokens": 60, "outputTokens": 30, "totalTokens": 90}, "metrics": {"latencyMs": 5}}}


class ErrorModel(Model):
    """Mock Strands Model that simulates timeouts, throttling, sleep hangs, or ungrounded hallucinations."""

    def __init__(self, exc: Exception | None = None, delay_s: float = 0.0, text_without_tools: str = "", model_id: str = "mock.bedrock.err"):
        self.cfg = {"model_id": model_id}
        self.exc = exc
        self.delay_s = delay_s
        self.text_without_tools = text_without_tools

    def get_config(self) -> dict[str, Any]:
        return self.cfg

    def update_config(self, **model_config: Any) -> None:
        self.cfg.update(model_config)

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        if self.delay_s > 0:
            await asyncio.sleep(self.delay_s)
        if self.exc is not None:
            raise self.exc
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {}}}
        yield {"contentBlockDelta": {"delta": {"text": self.text_without_tools}}}
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "end_turn"}}
        yield {"metadata": {"usage": {"inputTokens": 20, "outputTokens": 15, "totalTokens": 35}, "metrics": {"latencyMs": 5}}}


def test_1_2_and_3_bedrock_config_tool_registration_and_loop(monkeypatch) -> None:
    # 1. Explicit BedrockModel construction via BEDROCK_MODEL_ID & AWS_REGION
    agent_detective._BEDROCK_MODEL_CACHE.clear()
    monkeypatch.setenv("AWS_MODE", "live")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "0")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "amazon.nova-lite-v1:0")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "dummy-token")

    bmodel, model_id, region, err = agent_detective._resolve_bedrock_model()
    assert err is None
    assert isinstance(bmodel, BedrockModel)
    assert model_id == "amazon.nova-lite-v1:0"
    assert region == "ap-south-1"
    assert bmodel.get_config().get("model_id") == "amazon.nova-lite-v1:0"
    assert bmodel.get_config().get("max_tokens") == agent_detective.DEFAULT_MAX_OUTPUT_TOKENS

    # 2 & 3. Genuine Strands Agent registers all 8 tools and runs tool loop
    mock_model = MockToolLoopModel(
        tool_name="analyze_tariff_slab",
        tool_args={"units": 201, "tariff_id": "DELHI_BSES", "sanctioned_kw": 3.0},
        answer_builder=lambda tool_out, _: f"At 201 units on Delhi BSES, your calculated bill is ₹{tool_out.get('total_inr', 999)}.",
    )
    res = agent_detective.run_energy_detective(
        extra_daily_kwh=3.5,
        projected_units=261.0,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
        target_limit_units=200.0,
        remaining_days=16,
        heater_hours_per_night=2.0,
        heater_watts=1500,
        geyser_extra_mins=20,
        kettle_or_iron_uses_per_day=1,
        ac_switched_off=True,
        household_id="hh_test_1",
        question="What is the exact Delhi bill at 201 units?",
        model_override=mock_model,
    )

    spec_names = {s["name"] for s in mock_model.seen_tool_specs}
    assert spec_names == EXPECTED_TOOL_NAMES
    assert res["mode"] == "bedrock_agent"
    assert res["fallback_used"] is False
    assert res["tools_used"] == ["analyze_tariff_slab"]
    assert res["model_id"] == "mock.bedrock.nova-pro"
    assert "201" in res["answer"]


def test_4_and_5_api_detective_natural_language_and_tool_integration(monkeypatch) -> None:
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch4a_test_local_secret_minimum_32chars")
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    ctx = aws_services.AWSContext()
    monkeypatch.setattr(app_module, "aws", ctx)

    # Inject a genuine mocked Strands Model for _resolve_bedrock_model
    mock_model = MockToolLoopModel(
        tool_name="calculate_what_if_savings",
        tool_args={"heater_reduction_hours_day": 1.0, "geyser_reduction_mins_day": 10},
        answer_builder=lambda tool_out, _: (
            f"Trimming 1h heater + 10m geyser daily lowers your projected bill from ₹{tool_out.get('projected_bill_inr')} "
            f"to ₹{tool_out.get('optimized_bill_inr')} (saving ₹{tool_out.get('potential_savings_inr')})."
        ),
    )
    monkeypatch.setattr(
        agent_detective,
        "_resolve_bedrock_model",
        lambda **kwargs: (mock_model, "mock.bedrock.claude-haiku", "ap-south-1", None),
    )

    member_tokens = auth_module.issue_local_tokens(user_sub="local_b4a_m", email="b4am@example.com", username="B4A", live_mode_override=False)
    admin_tokens = auth_module.issue_local_tokens(user_sub="local_b4a_a", email="b4aa@example.com", username="Admin", roles=("member", "admin"), live_mode_override=False)
    member_headers = {"Authorization": f"Bearer {member_tokens['access_token']}"}
    admin_headers = {"Authorization": f"Bearer {admin_tokens['access_token']}"}

    client = TestClient(app_module.app)
    hh_id = client.post("/api/households", headers=member_headers, json={"tariff_id": "DELHI_BSES"}).json()["household_id"]
    resp = client.post(
        "/api/detective",
        headers=member_headers,
        json={
            "household_id": hh_id,
            "question": "If I cut my 1500W heater by 1 hr/day and geyser by 10 mins, what will I save?",
            "has_measured_reading": True,
            "extra_daily_kwh": 3.5,
            "projected_units": 261.0,
            "units_used_so_far": 122.0,
            "days_elapsed": 14,
            "baseline_daily_kwh": 5.17,
            "tariff_id": "DELHI_BSES",
            "sanctioned_kw": 3.0,
            "target_limit_units": 200.0,
            "remaining_days": 16,
            "billing_cycle_days": 30,
            "heater_hours_per_night": 2.0,
            "heater_watts": 1500,
            "geyser_extra_mins": 20,
            "kettle_or_iron_uses_per_day": 2,
            "ac_switched_off": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["mode"] == "bedrock_agent"
    assert data["fallback_used"] is False
    assert data["model_id"] == "mock.bedrock.claude-haiku"
    assert data["tools_used"] == ["calculate_what_if_savings"]
    assert "saving ₹" in data["answer"]

    # Telemetry requires admin role and must not store raw private question
    assert client.get("/api/aws-logs", headers=member_headers).status_code == 403
    logs = client.get("/api/aws-logs", headers=admin_headers).json()["logs"]
    det_logs = [entry for entry in logs if entry["operation"] == "EnergyDetective"]
    assert det_logs
    assert det_logs[0]["service"] == "Amazon Bedrock"
    assert "1500W heater" not in det_logs[0]["detail"]


def test_6_bedrock_timeout_triggers_deterministic_fallback(monkeypatch) -> None:
    slow_model = ErrorModel(delay_s=2.0)
    t0 = time.monotonic()
    res = agent_detective.run_energy_detective(
        extra_daily_kwh=3.2,
        projected_units=261.0,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
        target_limit_units=200.0,
        remaining_days=16,
        heater_hours_per_night=2.0,
        heater_watts=1500,
        geyser_extra_mins=20,
        kettle_or_iron_uses_per_day=1,
        ac_switched_off=True,
        question="Why is my bill high?",
        model_override=slow_model,
        timeout_seconds=0.3,
    )
    elapsed = time.monotonic() - t0
    assert elapsed < 1.8
    assert res["mode"] == "deterministic_fallback"
    assert res["fallback_used"] is True
    assert res["fallback_reason"] == "model_timeout"
    assert res["model_id"] is None

    # Also test botocore ReadTimeoutError
    rt_model = ErrorModel(exc=ReadTimeoutError(endpoint_url="https://bedrock-runtime.ap-south-1.amazonaws.com"))
    res_rt = agent_detective.run_energy_detective(
        extra_daily_kwh=3.2,
        projected_units=261.0,
        tariff_id="DELHI_BSES",
        question="Explain bill?",
        model_override=rt_model,
    )
    assert res_rt["fallback_used"] is True
    assert res_rt["fallback_reason"] == "model_timeout"


def test_7_bedrock_throttling_triggers_deterministic_fallback() -> None:
    throttled_model = ErrorModel(exc=ModelThrottledException("Too many tokens"))
    res = agent_detective.run_energy_detective(
        extra_daily_kwh=3.2,
        projected_units=261.0,
        tariff_id="DELHI_BSES",
        question="Am I crossing 200 units?",
        model_override=throttled_model,
    )
    assert res["mode"] == "deterministic_fallback"
    assert res["fallback_used"] is True
    assert res["fallback_reason"] == "bedrock_throttled"

    client_err = ClientError(
        {"Error": {"Code": "ThrottlingException", "Message": "Rate exceeded"}},
        "ConverseStream",
    )
    throttled_boto = ErrorModel(exc=client_err)
    res2 = agent_detective.run_energy_detective(
        extra_daily_kwh=3.2,
        projected_units=261.0,
        tariff_id="DELHI_BSES",
        question="Am I crossing 200 units?",
        model_override=throttled_boto,
    )
    assert res2["fallback_reason"] == "bedrock_throttled"


def test_8_and_9_missing_model_config_and_deterministic_fallback(monkeypatch) -> None:
    monkeypatch.setenv("AWS_MODE", "live")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "0")
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "dummy-token")

    res = agent_detective.run_energy_detective(
        extra_daily_kwh=3.5,
        projected_units=261.0,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
        target_limit_units=200.0,
        remaining_days=16,
        heater_hours_per_night=2.0,
        heater_watts=1500,
        geyser_extra_mins=20,
        kettle_or_iron_uses_per_day=2,
        ac_switched_off=True,
        question="Why did my bill jump?",
    )
    assert res["mode"] == "deterministic_fallback"
    assert res["fallback_used"] is True
    assert res["fallback_reason"] == "missing_model_configuration"
    assert res["model_id"] is None
    assert "Strands Offline" in res["strands_mode"]
    assert res["saving_plan"]["excess_units_over_cliff"] == 61.0
    assert res["reconciliation"]["explained_daily_kwh"] > 0


def test_10_invalid_request_validation(monkeypatch) -> None:
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch4a_test_local_secret_minimum_32chars")
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    ctx = aws_services.AWSContext()
    monkeypatch.setattr(app_module, "aws", ctx)
    tokens = auth_module.issue_local_tokens(user_sub="local_b4a_v", email="b4av@example.com", username="B4AV", live_mode_override=False)
    client = TestClient(app_module.app)
    client.headers.update({"Authorization": f"Bearer {tokens['access_token']}"})

    base = {
        "extra_daily_kwh": 2.0,
        "projected_units": 240.0,
        "tariff_id": "DELHI_BSES",
        "sanctioned_kw": 3.0,
        "target_limit_units": 200.0,
        "remaining_days": 16,
        "billing_cycle_days": 30,
        "heater_hours_per_night": 2.0,
        "heater_watts": 1500,
        "geyser_extra_mins": 20,
        "kettle_or_iron_uses_per_day": 1,
        "ac_switched_off": True,
    }

    # Blank whitespace question
    assert client.post("/api/detective", json={**base, "question": "   "}).status_code == 422
    # Oversized question > 600 chars
    assert client.post("/api/detective", json={**base, "question": "a" * 601}).status_code == 422
    # Control character in question
    assert client.post("/api/detective", json={**base, "question": "hi\x00there"}).status_code == 422
    # Unknown tariff ID
    assert client.post("/api/detective", json={**base, "tariff_id": "FAKE_DISCOM"}).status_code == 422
    # Missing projected_units when has_measured_reading=True
    missing_proj = dict(base)
    missing_proj.pop("projected_units")
    assert client.post("/api/detective", json={**missing_proj, "has_measured_reading": True}).status_code == 422


def test_11_no_fabricated_bill_calculations_and_missing_reading() -> None:
    # Ungrounded financial output without tool invocation is rejected and replaced by deterministic fallback
    hallucinating_model = ErrorModel(
        text_without_tools="Without checking any tools, I estimate your bill is ₹9,876 for 999 units."
    )
    res = agent_detective.run_energy_detective(
        extra_daily_kwh=3.0,
        projected_units=240.0,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
        target_limit_units=200.0,
        remaining_days=16,
        question="What is my projected bill in rupees?",
        model_override=hallucinating_model,
    )
    assert res["mode"] == "deterministic_fallback"
    assert res["fallback_used"] is True
    assert res["fallback_reason"] == "ungrounded_response_rejected"
    assert "9,876" not in res["answer"]

    # Missing current meter reading refuses to invent predictions
    res_no_reading = agent_detective.run_energy_detective(
        tariff_id="DELHI_BSES",
        target_limit_units=200.0,
        has_measured_reading=False,
        projected_units=None,
        question="What is my projected bill?",
    )
    assert res_no_reading["reconciliation"] is None
    assert res_no_reading["saving_plan"] is None
    assert "meter reading" in res_no_reading["answer"].lower()


def test_12_household_context_isolation_and_history_cap(monkeypatch) -> None:
    seen_history_queries: list[tuple[str, int]] = []

    def fake_history_reader(hh_id: str, limit: int) -> dict[str, Any]:
        seen_history_queries.append((hh_id, limit))
        return {
            "items": [
                {"timestamp": f"2026-12-0{i}T00:00:00Z", "meter_reading": 14000 + i * 10, "units_consumed": 10}
                for i in range(1, 8)
            ]
        }

    # 12a. Tool-level scope prevents querying another household and bounds history <= 5
    tools = {
        t.tool_name: t
        for t in agent_detective._build_registered_tools(
            context_snapshot={
                "household_id": "hh_owner_1",
                "tariff_id": "DELHI_BSES",
                "has_measured_reading": True,
                "units_used_so_far": 122.0,
                "projected_units": 261.0,
                "sanctioned_kw": 3.0,
            },
            history_reader=fake_history_reader,
        )
    }

    cross_bill = tools["get_household_bill_summary"](household_id="hh_victim_99")
    assert "Access denied" in cross_bill["error"]

    cross_hist = tools["get_historical_meter_readings"](limit=5, household_id="hh_victim_99")
    assert "Access denied" in cross_hist["error"]

    own_hist = tools["get_historical_meter_readings"](limit=50, household_id="hh_owner_1")
    assert own_hist["count"] == 5
    assert len(own_hist["items"]) == 5
    assert seen_history_queries[-1] == ("hh_owner_1", 5)

    # 12b. Output-level cross-household leak check blocks mentions of another household ID
    leaking_model = MockToolLoopModel(
        tool_name="get_household_bill_summary",
        tool_args={},
        answer_builder=lambda *_: "Actually household hh_victim_99 uses 400 units and owes ₹3000.",
    )
    res = agent_detective.run_energy_detective(
        extra_daily_kwh=2.0,
        projected_units=220.0,
        tariff_id="DELHI_BSES",
        household_id="hh_owner_1",
        question="Summarize my bill",
        model_override=leaking_model,
    )
    assert res["fallback_used"] is True
    assert res["fallback_reason"] == "cross_household_leak_blocked"
    assert "hh_victim_99" not in res["answer"]
