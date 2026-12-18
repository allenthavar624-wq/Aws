"""Genuine Strands Agents SDK + Amazon Bedrock integration for BijliGuard Energy Detective."""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import logging
import os
import re
import threading
from typing import Any, Callable

from botocore.config import Config as BotocoreConfig
from botocore.exceptions import BotoCoreError, ClientError, ConnectTimeoutError, ReadTimeoutError
from strands import Agent, tool
from strands.models.bedrock import BedrockModel
from strands.models.model import Model
from strands.types.agent import Limits
from strands.types.exceptions import ModelThrottledException

from tariff_engine import (
    TARIFF_REGISTRY,
    calculate_bill,
    evaluate_tariff_cliff_risk as engine_evaluate_tariff_cliff_risk,
    project_monthly_curve,
)
from weather import fetch_cold_wave_forecast

logger = logging.getLogger(__name__)

DEFAULT_BEDROCK_TIMEOUT_SECONDS = 12.0
DEFAULT_MAX_OUTPUT_TOKENS = 512
MAX_AGENT_TURNS = 6
MAX_AGENT_TOTAL_TOKENS = 4500
MAX_HISTORY_ITEMS_FOR_LLM = 5

_BEDROCK_MODEL_CACHE: dict[tuple[Any, ...], BedrockModel] = {}
_CACHE_LOCK = threading.Lock()


def _run_coro_sync(coro_factory: Callable[[], Any]) -> Any:
    """Execute an async coroutine cleanly whether or not the caller thread has an event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro_factory())

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(lambda: asyncio.run(coro_factory())).result(timeout=8.0)


@tool
def reconcile_appliance_budget(
    extra_daily_kwh: float,
    heater_hours_per_night: float,
    heater_watts: int,
    geyser_extra_mins: int,
    kettle_or_iron_uses_per_day: int,
    ac_switched_off: bool,
    ac_hours_per_day: float = 0.0,
    ac_watts: int = 1500,
) -> dict[str, Any]:
    """Reconcile mid-month daily kWh spike against household heater, geyser, kettle/iron, and AC usage."""
    if heater_watts <= 0 or ac_watts < 0:
        raise ValueError("Appliance wattage must be positive.")
    if heater_hours_per_night < 0 or geyser_extra_mins < 0 or kettle_or_iron_uses_per_day < 0 or ac_hours_per_day < 0:
        raise ValueError("Appliance usage duration/counts cannot be negative.")

    extra_daily = max(0.0, float(extra_daily_kwh))
    heater_kwh = (heater_watts / 1000.0) * float(heater_hours_per_night)
    # 2000W standard Indian storage geyser
    geyser_kwh = 2.0 * (float(geyser_extra_mins) / 60.0)
    # 1500W kettle/iron ~8 mins per use
    misc_kwh = 1.5 * (8.0 / 60.0) * float(kettle_or_iron_uses_per_day)
    # Include AC only when user reports active AC usage
    ac_kwh = ((ac_watts / 1000.0) * float(ac_hours_per_day)) if (not ac_switched_off and ac_hours_per_day > 0) else 0.0

    explained_total = max(0.0, heater_kwh + geyser_kwh + misc_kwh + ac_kwh)
    gap = max(0.0, extra_daily - explained_total)
    denom = max(0.1, explained_total if explained_total > extra_daily else extra_daily)

    breakdown = [
        {"appliance": "Room Heater / Blower", "kwh_day": round(heater_kwh, 2), "share_pct": round((heater_kwh / denom) * 100)},
        {"appliance": "Geyser / Immersion Rod", "kwh_day": round(geyser_kwh, 2), "share_pct": round((geyser_kwh / denom) * 100)},
        {"appliance": "Kettle / Iron / Misc", "kwh_day": round(misc_kwh, 2), "share_pct": round((misc_kwh / denom) * 100)},
    ]
    if ac_kwh > 0:
        breakdown.append(
            {
                "appliance": "Air Conditioner (AC)",
                "kwh_day": round(ac_kwh, 2),
                "share_pct": round((ac_kwh / denom) * 100),
            }
        )
    if gap >= 1.2:
        breakdown.append(
            {
                "appliance": "Unexplained Phantom Load",
                "kwh_day": round(gap, 2),
                "share_pct": round((gap / denom) * 100),
            }
        )

    phantom_warning = None
    if gap >= 1.2:
        phantom_warning = (
            f"{round(gap, 1)} units/day ({round((gap / max(0.1, extra_daily)) * 100)}% of your spike) "
            "is NOT explained by your heater or geyser answers. Check for a faulty geyser thermostat stuck ON, "
            "an ageing fridge compressor seal, or a shared water motor."
        )

    return {
        "extra_daily_kwh": round(extra_daily, 2),
        "explained_daily_kwh": round(explained_total, 2),
        "unexplained_daily_kwh": round(gap, 2),
        "phantom_load_warning": phantom_warning,
        "culprit_breakdown": breakdown,
    }


@tool
def simulate_tariff_saving(
    projected_units: float,
    tariff_id: str,
    sanctioned_kw: float,
    heater_watts: int,
    target_limit_units: float,
    remaining_days: int,
    flat_rate_override: float | None = None,
    billing_cycle_days: int = 30,
    connection_phase: int | None = None,
    fac_per_unit: float | None = None,
) -> dict[str, Any]:
    """Compute exact daily heater minutes to trim so household stays below the tariff cliff."""
    if projected_units < 0 or sanctioned_kw <= 0 or heater_watts <= 0 or target_limit_units <= 0:
        raise ValueError("Invalid tariff saving simulation parameters.")
    current_bill = calculate_bill(
        projected_units,
        sanctioned_kw,
        tariff_id,
        flat_rate_override=flat_rate_override,
        billing_cycle_days=billing_cycle_days,
        connection_phase=connection_phase,
        fac_per_unit=fac_per_unit,
    )
    safe_bill = calculate_bill(
        min(projected_units, target_limit_units),
        sanctioned_kw,
        tariff_id,
        flat_rate_override=flat_rate_override,
        billing_cycle_days=billing_cycle_days,
        connection_phase=connection_phase,
        fac_per_unit=fac_per_unit,
    )

    excess_units = max(0.0, projected_units - target_limit_units)
    daily_kwh_to_save = excess_units / max(1, remaining_days)
    heater_kw = max(0.5, heater_watts / 1000.0)
    mins_to_cut_heater = int(round((daily_kwh_to_save / heater_kw) * 60))

    return {
        "excess_units_over_cliff": round(excess_units, 1),
        "daily_kwh_to_cut": round(daily_kwh_to_save, 2),
        "heater_minutes_to_cut_per_day": mins_to_cut_heater,
        "projected_bill_inr": current_bill["total_inr"],
        "safe_target_bill_inr": safe_bill["total_inr"],
        "potential_rupee_saving": round(max(0.0, current_bill["total_inr"] - safe_bill["total_inr"]), 2),
        "variable_charges_unavailable": current_bill.get("variable_charges_unavailable", []),
        "is_estimate": current_bill.get("is_estimate", False),
    }


def _build_registered_tools(
    context_snapshot: dict[str, Any],
    history_reader: Callable[[str, int], dict[str, Any]] | None = None,
) -> list[Any]:
    """Build deterministic, read-only Strands tools strictly scoped to the active household."""
    scoped_hh_id = str(context_snapshot.get("household_id") or "").strip() or None
    default_tariff_id = str(context_snapshot.get("tariff_id") or "DELHI_BSES")
    default_sanctioned_kw = float(context_snapshot.get("sanctioned_kw") or 2.0)
    default_flat_rate = context_snapshot.get("flat_rate_override")
    default_budget_cap = context_snapshot.get("budget_cap_units")
    default_cycle_days = int(context_snapshot.get("billing_cycle_days") or 30)
    default_phase = context_snapshot.get("connection_phase")
    default_fac = context_snapshot.get("fac_per_unit")

    def _check_household_scope(requested_hh_id: str | None) -> str | None:
        if requested_hh_id and requested_hh_id.strip():
            if not scoped_hh_id or requested_hh_id.strip() != scoped_hh_id:
                return "Access denied: cannot inspect another household's records."
        return None

    def _validate_tariff(tid: str) -> str | None:
        if tid not in TARIFF_REGISTRY:
            return f"Unknown tariff_id '{tid}'. Valid DISCOM IDs: {', '.join(sorted(TARIFF_REGISTRY.keys()))}."
        return None

    @tool
    def calculate_appliance_consumption(
        extra_daily_kwh: float,
        heater_hours_per_night: float,
        heater_watts: int,
        geyser_extra_mins: int,
        kettle_or_iron_uses_per_day: int,
        ac_switched_off: bool,
        ac_hours_per_day: float = 0.0,
        ac_watts: int = 1500,
    ) -> dict[str, Any]:
        """Calculate daily appliance kWh breakdown and detect unexplained phantom loads deterministically."""
        try:
            return reconcile_appliance_budget(
                extra_daily_kwh=extra_daily_kwh,
                heater_hours_per_night=heater_hours_per_night,
                heater_watts=heater_watts,
                geyser_extra_mins=geyser_extra_mins,
                kettle_or_iron_uses_per_day=kettle_or_iron_uses_per_day,
                ac_switched_off=ac_switched_off,
                ac_hours_per_day=ac_hours_per_day,
                ac_watts=ac_watts,
            )
        except Exception as exc:
            return {"error": str(exc)}

    @tool
    def analyze_tariff_slab(
        units: float,
        tariff_id: str | None = None,
        sanctioned_kw: float | None = None,
        flat_rate_override: float | None = None,
        billing_cycle_days: int | None = None,
        connection_phase: int | None = None,
        fac_per_unit: float | None = None,
    ) -> dict[str, Any]:
        """Compute exact DISCOM progressive slab energy charge, wheeling, fixed charge, FAC (if given), taxes, and subsidy for kWh units."""
        tid = (tariff_id or default_tariff_id).strip()
        err = _validate_tariff(tid)
        if err:
            return {"error": err}
        try:
            u = float(units)
            kw = float(sanctioned_kw if sanctioned_kw is not None else default_sanctioned_kw)
            c_days = int(billing_cycle_days if billing_cycle_days is not None else default_cycle_days)
            phase = int(connection_phase) if connection_phase is not None else default_phase
            fac = float(fac_per_unit) if fac_per_unit is not None else default_fac
            if u < 0 or u > 50000:
                return {"error": "units must be between 0 and 50000."}
            if kw <= 0 or kw > 200:
                return {"error": "sanctioned_kw must be between 0.1 and 200."}
            if c_days < 1 or c_days > 65:
                return {"error": "billing_cycle_days must be between 1 and 65."}
            if phase is not None and phase not in (1, 3):
                return {"error": "connection_phase must be 1 or 3."}
            rate_ov = flat_rate_override if flat_rate_override is not None else default_flat_rate
            if rate_ov is not None and float(rate_ov) <= 0:
                return {"error": "flat_rate_override must be positive."}
            return calculate_bill(
                units=u,
                sanctioned_kw=kw,
                tariff_id=tid,
                flat_rate_override=rate_ov,
                billing_cycle_days=c_days,
                connection_phase=phase,
                fac_per_unit=fac,
            )
        except Exception as exc:
            return {"error": str(exc)}

    @tool
    def evaluate_tariff_cliff_risk(
        units_used_so_far: float | None = None,
        projected_units: float | None = None,
        tariff_id: str | None = None,
        sanctioned_kw: float | None = None,
        flat_rate_override: float | None = None,
        budget_cap_units: float | None = None,
        billing_cycle_days: int | None = None,
        connection_phase: int | None = None,
        fac_per_unit: float | None = None,
    ) -> dict[str, Any]:
        """Check whether projected monthly units cross an uncrossed subsidy cliff or higher DISCOM slab threshold."""
        if not context_snapshot.get("has_measured_reading") and (units_used_so_far is None or projected_units is None):
            return {
                "has_measured_reading": False,
                "error": "No current meter reading provided yet. Enter today's meter reading to evaluate cliff risk.",
            }
        tid = (tariff_id or default_tariff_id).strip()
        err = _validate_tariff(tid)
        if err:
            return {"error": err}
        try:
            used = float(units_used_so_far if units_used_so_far is not None else context_snapshot.get("units_used_so_far") or 0.0)
            proj = float(projected_units if projected_units is not None else context_snapshot.get("projected_units") or 0.0)
            kw = float(sanctioned_kw if sanctioned_kw is not None else default_sanctioned_kw)
            c_days = int(billing_cycle_days if billing_cycle_days is not None else default_cycle_days)
            phase = int(connection_phase) if connection_phase is not None else default_phase
            fac = float(fac_per_unit) if fac_per_unit is not None else default_fac
            if used < 0 or proj < 0 or kw <= 0:
                return {"error": "Consumption and sanctioned_kw must be valid non-negative numbers."}
            return engine_evaluate_tariff_cliff_risk(
                tariff_id=tid,
                units_used_so_far=used,
                projected_units=proj,
                sanctioned_kw=kw,
                flat_rate_override=flat_rate_override if flat_rate_override is not None else default_flat_rate,
                budget_cap_units=budget_cap_units if budget_cap_units is not None else default_budget_cap,
                billing_cycle_days=c_days,
                connection_phase=phase,
                fac_per_unit=fac,
            )
        except Exception as exc:
            return {"error": str(exc)}

    @tool
    def calculate_what_if_savings(
        heater_reduction_hours_day: float = 0.0,
        geyser_reduction_mins_day: int = 0,
        heater_watts: int | None = None,
    ) -> dict[str, Any]:
        """Simulate verified monthly rupee and unit savings if heater hours/day or geyser minutes/day are reduced."""
        if not context_snapshot.get("has_measured_reading"):
            return {
                "has_measured_reading": False,
                "error": "Cannot compute What-If household savings without a current meter reading.",
            }
        try:
            h_cut = float(heater_reduction_hours_day)
            g_cut = int(geyser_reduction_mins_day)
            h_watts = int(heater_watts if heater_watts is not None else context_snapshot.get("heater_watts") or 1500)
            if h_cut < 0 or g_cut < 0 or h_watts <= 0:
                return {"error": "Reduction amounts must be >= 0 and heater_watts must be > 0."}
            cycle_days = int(context_snapshot.get("billing_cycle_days") or 30)
            days_elapsed = int(context_snapshot.get("days_elapsed") or 1)
            units_used = float(context_snapshot.get("units_used_so_far") or 0.0)
            baseline_daily = float(context_snapshot.get("baseline_daily_kwh") or 0.5)
            multipliers = list(context_snapshot.get("cold_wave_multipliers") or [])
            res = project_monthly_curve(
                cycle_days=cycle_days,
                days_elapsed=days_elapsed,
                units_used_so_far=units_used,
                baseline_daily_units=baseline_daily,
                cold_wave_multipliers=multipliers,
                tariff_id=default_tariff_id,
                sanctioned_kw=default_sanctioned_kw,
                heater_watts=h_watts,
                heater_hours_per_night=context_snapshot.get("heater_hours_per_night"),
                geyser_extra_mins=context_snapshot.get("geyser_extra_mins"),
                heater_reduction_hours_day=h_cut,
                geyser_reduction_mins_day=g_cut,
                flat_rate_override=default_flat_rate,
                budget_cap_units=default_budget_cap,
                connection_phase=default_phase,
                fac_per_unit=default_fac,
            )
            return {
                "projected_units": res["projected_bill"]["units"],
                "projected_bill_inr": res["projected_bill"]["total_inr"],
                "optimized_units": res["optimized_bill"]["units"],
                "optimized_bill_inr": res["optimized_bill"]["total_inr"],
                "potential_savings_inr": res["potential_savings_inr"],
                "cliff_day_projected": res["cliff_day_projected"],
                "cliff_day_optimized": res["cliff_day_optimized"],
                "whatif": res["whatif"],
            }
        except Exception as exc:
            return {"error": str(exc)}

    @tool
    def get_weather_impact(tariff_id: str | None = None) -> dict[str, Any]:
        """Get recent observed night temperature baseline, 7-day forecast, and heating multiplier impact."""
        tid = (tariff_id or default_tariff_id).strip()
        err = _validate_tariff(tid)
        if err:
            return {"error": err}
        cached_weather = context_snapshot.get("weather_summary")
        if isinstance(cached_weather, dict) and tid == default_tariff_id and cached_weather:
            return {
                "city": cached_weather.get("city"),
                "source": cached_weather.get("source"),
                "observed_avg_min_c": cached_weather.get("observed_avg_min_c"),
                "avg_night_min_c": cached_weather.get("avg_night_min_c"),
                "cold_wave_alert": cached_weather.get("cold_wave_alert"),
                "days": (cached_weather.get("days") or [])[:5],
            }
        try:
            d_el = int(context_snapshot.get("days_elapsed") or 14)
            w = _run_coro_sync(lambda: fetch_cold_wave_forecast(tid, days_elapsed=d_el))
            return {
                "city": w.get("city"),
                "source": w.get("source"),
                "observed_avg_min_c": w.get("observed_avg_min_c"),
                "avg_night_min_c": w.get("avg_night_min_c"),
                "cold_wave_alert": w.get("cold_wave_alert"),
                "days": (w.get("days") or [])[:5],
            }
        except Exception as exc:
            return {"error": f"Weather fetch failed: {exc}"}

    @tool
    def get_household_bill_summary(household_id: str | None = None) -> dict[str, Any]:
        """Read the current household's verified meter consumption, billing cycle, projected bill, and What-If context."""
        scope_err = _check_household_scope(household_id)
        if scope_err:
            return {"error": scope_err}
        if not context_snapshot.get("has_measured_reading"):
            return {
                "has_measured_reading": False,
                "tariff_id": default_tariff_id,
                "household_mode": context_snapshot.get("household_mode", "OWN_HOME"),
                "billing_cycle_days": context_snapshot.get("billing_cycle_days", 30),
                "message": "No current meter reading has been entered yet. Enter today's actual reading to calculate consumption and projected bill.",
            }
        return {
            "has_measured_reading": True,
            "tariff_id": default_tariff_id,
            "household_mode": context_snapshot.get("household_mode", "OWN_HOME"),
            "billing_cycle_days": context_snapshot.get("billing_cycle_days"),
            "days_elapsed": context_snapshot.get("days_elapsed"),
            "units_used_so_far": context_snapshot.get("units_used_so_far"),
            "projected_units": context_snapshot.get("projected_units"),
            "projected_bill_inr": context_snapshot.get("projected_bill_inr"),
            "cliff_limit_units": context_snapshot.get("cliff_limit_units"),
            "potential_savings_inr": context_snapshot.get("potential_savings_inr"),
            "whatif_summary": context_snapshot.get("whatif_summary"),
        }

    @tool
    def get_flatmate_bill_split(
        projected_units: float | None = None,
        billing_cycle_days: int | None = None,
    ) -> dict[str, Any]:
        """Compute fair electricity bill split across shared flatmates using individual heater wattage and cycle days."""
        roommates = context_snapshot.get("roommates") or []
        if not roommates:
            return {"error": "No flatmate / roommate list configured for this household."}
        if not context_snapshot.get("has_measured_reading") and projected_units is None:
            return {"error": "Cannot compute flatmate split without a current meter reading or projected_units."}
        try:
            proj = float(projected_units if projected_units is not None else context_snapshot.get("projected_units") or 0.0)
            cycle = int(billing_cycle_days if billing_cycle_days is not None else context_snapshot.get("billing_cycle_days") or 30)
            return _compute_fair_flatmate_split(
                projected_units=proj,
                tariff_id=default_tariff_id,
                sanctioned_kw=default_sanctioned_kw,
                roommates=roommates,
                cycle_days=cycle,
                flat_rate_override=default_flat_rate,
                connection_phase=default_phase,
                fac_per_unit=default_fac,
            )
        except Exception as exc:
            return {"error": str(exc)}

    @tool
    def get_historical_meter_readings(
        limit: int = 5,
        household_id: str | None = None,
    ) -> dict[str, Any]:
        """Read up to the 5 most recent saved DynamoDB meter readings for the active household (read-only)."""
        scope_err = _check_household_scope(household_id)
        if scope_err:
            return {"error": scope_err}
        if not scoped_hh_id or history_reader is None:
            return {"count": 0, "items": [], "note": "Historical reader not attached in this context."}
        try:
            bounded_limit = max(1, min(MAX_HISTORY_ITEMS_FOR_LLM, int(limit)))
            data = history_reader(scoped_hh_id, bounded_limit)
            compact_items = [
                {
                    "timestamp": item.get("timestamp"),
                    "days_elapsed": item.get("days_elapsed"),
                    "meter_reading": item.get("meter_reading"),
                    "units_consumed": item.get("units_consumed"),
                    "projected_units": item.get("projected_units"),
                    "projected_bill_inr": item.get("projected_bill_inr"),
                    "tariff_id": item.get("tariff_id"),
                }
                for item in (data.get("items") or [])[:bounded_limit]
            ]
            return {"count": len(compact_items), "items": compact_items}
        except Exception as exc:
            return {"error": f"Unable to fetch historical readings: {exc}"}

    return [
        calculate_appliance_consumption,
        analyze_tariff_slab,
        evaluate_tariff_cliff_risk,
        calculate_what_if_savings,
        get_weather_impact,
        get_household_bill_summary,
        get_flatmate_bill_split,
        get_historical_meter_readings,
    ]


def _has_llm_credentials() -> bool:
    """Check if an LLM provider key/AWS credential is configured for live Bedrock reasoning."""
    return any(
        os.getenv(k)
        for k in ("AWS_BEARER_TOKEN_BEDROCK", "AWS_ACCESS_KEY_ID", "AWS_LAMBDA_FUNCTION_NAME", "AWS_EXECUTION_ENV")
    )


def _resolve_bedrock_model(
    model_id_override: str | None = None,
    region_override: str | None = None,
    timeout_seconds: float | None = None,
) -> tuple[BedrockModel | None, str | None, str, str | None]:
    """Build or reuse a configured Strands BedrockModel; return fallback reason if disabled/unconfigured."""
    aws_mode = (os.getenv("AWS_MODE") or "").strip().lower()
    force_local = aws_mode in ("local", "moto") or os.getenv("BIJLIGUARD_FORCE_LOCAL", "0") == "1"

    model_id = (model_id_override if model_id_override is not None else (os.getenv("BEDROCK_MODEL_ID") or "")).strip()
    region = (region_override or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-south-1").strip()

    raw_timeout = timeout_seconds if timeout_seconds is not None else os.getenv("BEDROCK_TIMEOUT_SECONDS", str(DEFAULT_BEDROCK_TIMEOUT_SECONDS))
    try:
        resolved_timeout = max(1.0, min(60.0, float(raw_timeout)))
    except (TypeError, ValueError):
        resolved_timeout = DEFAULT_BEDROCK_TIMEOUT_SECONDS

    if not model_id:
        return None, None, region, "missing_model_configuration"
    if force_local:
        return None, model_id, region, "local_mode"

    bearer = (os.getenv("AWS_BEARER_TOKEN_BEDROCK") or "").strip()
    has_creds = bool(
        bearer
        or (os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"))
        or os.getenv("AWS_LAMBDA_FUNCTION_NAME")
        or os.getenv("AWS_EXECUTION_ENV")
    )
    if not has_creds:
        return None, model_id, region, "missing_aws_credentials"

    ak = (os.getenv("AWS_ACCESS_KEY_ID") or "").strip()
    sk = (os.getenv("AWS_SECRET_ACCESS_KEY") or "").strip()
    cred_fp = hashlib.sha256(f"{bearer}|{ak}|{sk}".encode("utf-8")).hexdigest()[:12]
    cache_key = (model_id, region, resolved_timeout, cred_fp)

    with _CACHE_LOCK:
        cached = _BEDROCK_MODEL_CACHE.get(cache_key)
        if cached is not None:
            return cached, model_id, region, None

        model = BedrockModel(
            region_name=region,
            model_id=model_id,
            api_key=bearer or None,
            boto_client_config=BotocoreConfig(
                connect_timeout=min(5.0, resolved_timeout),
                read_timeout=resolved_timeout,
                retries={"max_attempts": 1},
            ),
            max_tokens=DEFAULT_MAX_OUTPUT_TOKENS,
            temperature=0.1,
            streaming=True,
        )
        _BEDROCK_MODEL_CACHE[cache_key] = model
        return model, model_id, region, None


def _contains_financial_or_unit_claims(text: str) -> bool:
    """Detect whether an answer cites rupee amounts, bills, or kWh/unit figures."""
    return bool(re.search(r"(?:₹|rs\.?|inr)\s*\d|\b\d+(?:\.\d+)?\s*(?:kwh|units?|hrs?|hours?|mins?|minutes?)\b", text, re.IGNORECASE))


def _requires_tool_grounding(question: str | None) -> bool:
    """Check if the natural-language question asks about bills, slabs, savings, weather, or readings."""
    if not question:
        return True
    return bool(
        re.search(
            r"(bill|rupee|cost|tariff|slab|subsidy|cliff|unit|kwh|save|saving|heater|geyser|split|roommate|flatmate|weather|temp|history|reading|spike|why)",
            question,
            re.IGNORECASE,
        )
    )


def _validate_agent_output(
    answer: str,
    tools_used: list[str],
    has_structured_metrics: bool,
    stop_reason: str | None,
    question: str | None,
    scoped_household_id: str | None,
) -> tuple[bool, str | None]:
    """Reject malformed, off-scope, or ungrounded quantitative LLM responses."""
    cleaned = (answer or "").strip()
    if not cleaned or len(cleaned) < 8:
        return False, "malformed_response"
    if len(cleaned) > 3000:
        return False, "malformed_response"
    if stop_reason in ("guardrail_intervened", "content_filtered"):
        return False, "malformed_response"
    if any(tok in cleaned for tok in ("Traceback (most recent", "<script", "AWS_SECRET_ACCESS_KEY")):
        return False, "malformed_response"

    # Cross-household leak guard
    mentioned_hh = re.findall(r"\bhh_[a-zA-Z0-9_-]+\b", cleaned)
    for hh in mentioned_hh:
        if not scoped_household_id or hh != scoped_household_id:
            return False, "cross_household_leak_blocked"

    # Prevent LLM from inventing tariffs, unit projections, or rupee savings without calling deterministic tools
    if has_structured_metrics and not tools_used:
        if _contains_financial_or_unit_claims(cleaned) or _requires_tool_grounding(question):
            return False, "ungrounded_response_rejected"

    return True, None


def _classify_bedrock_exception(exc: Exception) -> str:
    """Map Strands/Botocore exceptions cleanly into non-sensitive fallback reason codes."""
    if isinstance(exc, ModelThrottledException):
        return "bedrock_throttled"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError, concurrent.futures.TimeoutError, ReadTimeoutError, ConnectTimeoutError)):
        return "model_timeout"
    if isinstance(exc, ClientError):
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if "Throttling" in code or "TooManyRequests" in code:
            return "bedrock_throttled"
        if "Timeout" in code:
            return "model_timeout"
        return "bedrock_error"
    msg = str(exc).lower()
    if "throttl" in msg or "rate limit" in msg or "too many requests" in msg:
        return "bedrock_throttled"
    if "timed out" in msg or "timeout" in msg:
        return "model_timeout"
    if isinstance(exc, BotoCoreError):
        return "bedrock_error"
    return "bedrock_error"


def _build_deterministic_fallback_answer(
    *,
    has_measured_reading: bool,
    tariff_id: str,
    target_limit_units: float,
    extra_daily_kwh: float,
    reconciliation: dict[str, Any] | None,
    saving_plan: dict[str, Any] | None,
    flatmate_split: dict[str, Any] | None,
    weather_summary: dict[str, Any] | None,
    question: str | None,
    fallback_reason: str | None,
) -> str:
    """Compose a strictly deterministic, grounded fallback response without any LLM claims."""
    if not has_measured_reading:
        tariff_info = calculate_bill(units=target_limit_units, tariff_id=tariff_id)
        return (
            f"No current meter reading has been entered yet, so BijliGuard cannot calculate your monthly "
            f"consumption pace or projected bill. Once you enter today's 5-digit meter reading, Energy Detective "
            f"will model your {tariff_info['tariff_name']} trajectory against the {int(target_limit_units)}-unit threshold."
        )

    assert reconciliation is not None and saving_plan is not None
    q_lower = (question or "").lower()
    top_culprit = max(reconciliation["culprit_breakdown"], key=lambda x: x["kwh_day"])

    parts: list[str] = []
    if any(k in q_lower for k in ("weather", "cold", "temp")) and isinstance(weather_summary, dict):
        city = weather_summary.get("city") or "your city"
        obs = weather_summary.get("observed_avg_min_c")
        fc = weather_summary.get("avg_night_min_c")
        cold_flag = "Cold-wave alert active" if weather_summary.get("cold_wave_alert") else "Normal seasonal trend"
        parts.append(
            f"Weather check for {city}: {cold_flag} (forecast night min {fc}°C vs recent baseline {obs}°C)."
        )
    elif any(k in q_lower for k in ("split", "roommate", "flatmate")) and flatmate_split:
        top_rm = max(flatmate_split["members"], key=lambda m: m["fair_total_inr"])
        parts.append(
            f"Fair-split total is ₹{flatmate_split['total_projected_bill_inr']:.2f}: "
            f"{top_rm['name']}'s share is ₹{top_rm['fair_total_inr']:.2f} vs ₹{top_rm['naive_equal_inr']:.2f} equal split."
        )
    else:
        if extra_daily_kwh > 0:
            parts.append(
                f"Primary spike driver: {top_culprit['appliance']} (~{top_culprit['kwh_day']} kWh/day)."
            )
        else:
            parts.append("Your burn rate is currently within your baseline budget.")

        if saving_plan["excess_units_over_cliff"] > 0:
            parts.append(
                f"You are pacing {saving_plan['excess_units_over_cliff']} units above the {int(target_limit_units)}-unit cliff "
                f"(projected bill ₹{saving_plan['projected_bill_inr']:.2f}). "
                f"Cutting heater usage by ~{saving_plan['heater_minutes_to_cut_per_day']} mins/day "
                f"saves ₹{int(round(saving_plan['potential_rupee_saving']))} this cycle."
            )
        else:
            parts.append(
                f"At this pace (₹{saving_plan['projected_bill_inr']:.2f} projected), you stay safely below the {int(target_limit_units)}-unit threshold."
            )

    if reconciliation.get("phantom_load_warning") and "weather" not in q_lower:
        parts.append(f"Alert: {reconciliation['phantom_load_warning']}")
    if saving_plan.get("variable_charges_unavailable"):
        missing_str = ", ".join(saving_plan["variable_charges_unavailable"])
        parts.append(
            f"Note: Bill is an estimate because variable charge(s) [{missing_str}] are unavailable without the latest notified circular rate."
        )

    reason_labels = {
        "missing_model_configuration": "Bedrock model ID not configured",
        "local_mode": "local Moto offline mode",
        "missing_aws_credentials": "AWS credentials unavailable locally",
        "model_timeout": "Bedrock request timed out",
        "bedrock_throttled": "Bedrock rate limit throttled",
        "malformed_response": "model response failed safety check",
        "ungrounded_response_rejected": "unverified model figures rejected",
        "cross_household_leak_blocked": "cross-household check blocked",
        "bedrock_error": "Bedrock service unavailable",
    }
    if fallback_reason:
        label = reason_labels.get(fallback_reason, fallback_reason)
        parts.append(f"[Deterministic Fallback — {label}]")

    return " ".join(parts)


def run_energy_detective(
    extra_daily_kwh: float = 0.0,
    projected_units: float | None = 0.0,
    tariff_id: str = "DELHI_BSES",
    sanctioned_kw: float = 2.0,
    target_limit_units: float = 200.0,
    remaining_days: int = 16,
    heater_hours_per_night: float = 0.0,
    heater_watts: int = 1500,
    geyser_extra_mins: int = 0,
    kettle_or_iron_uses_per_day: int = 0,
    ac_switched_off: bool = True,
    ac_hours_per_day: float = 0.0,
    ac_watts: int = 1500,
    household_mode: str = "OWN_HOME",
    roommates: list[dict[str, Any]] | None = None,
    billing_cycle_days: int = 30,
    flat_rate_override: float | None = None,
    *,
    household_id: str | None = None,
    question: str | None = None,
    has_measured_reading: bool = True,
    units_used_so_far: float | None = None,
    days_elapsed: int | None = None,
    baseline_daily_kwh: float | None = None,
    projected_bill_inr: float | None = None,
    potential_savings_inr: float | None = None,
    weather_summary: dict[str, Any] | None = None,
    whatif_summary: dict[str, Any] | None = None,
    cold_wave_multipliers: list[float] | None = None,
    history_reader: Callable[[str, int], dict[str, Any]] | None = None,
    model_override: Model | None = None,
    timeout_seconds: float | None = None,
    connection_phase: int | None = None,
    fac_per_unit: float | None = None,
) -> dict[str, Any]:
    """Run BijliGuard's Strands Agent with registered deterministic tools & safe Bedrock fallback."""
    reconciliation: dict[str, Any] | None = None
    saving_plan: dict[str, Any] | None = None
    flatmate_split: dict[str, Any] | None = None

    if has_measured_reading and projected_units is not None:
        reconciliation = reconcile_appliance_budget(
            extra_daily_kwh=extra_daily_kwh,
            heater_hours_per_night=heater_hours_per_night,
            heater_watts=heater_watts,
            geyser_extra_mins=geyser_extra_mins,
            kettle_or_iron_uses_per_day=kettle_or_iron_uses_per_day,
            ac_switched_off=ac_switched_off,
            ac_hours_per_day=ac_hours_per_day,
            ac_watts=ac_watts,
        )
        saving_plan = simulate_tariff_saving(
            projected_units=projected_units,
            tariff_id=tariff_id,
            sanctioned_kw=sanctioned_kw,
            heater_watts=heater_watts,
            target_limit_units=target_limit_units,
            remaining_days=remaining_days,
            flat_rate_override=flat_rate_override,
            billing_cycle_days=billing_cycle_days,
            connection_phase=connection_phase,
            fac_per_unit=fac_per_unit,
        )
        if household_mode == "SHARED_FLAT" and roommates:
            flatmate_split = _compute_fair_flatmate_split(
                projected_units=projected_units,
                tariff_id=tariff_id,
                sanctioned_kw=sanctioned_kw,
                roommates=roommates,
                cycle_days=billing_cycle_days,
                flat_rate_override=flat_rate_override,
                connection_phase=connection_phase,
                fac_per_unit=fac_per_unit,
            )

    context_snapshot: dict[str, Any] = {
        "household_id": (household_id or "").strip() or None,
        "tariff_id": tariff_id,
        "household_mode": household_mode,
        "sanctioned_kw": sanctioned_kw,
        "billing_cycle_days": billing_cycle_days,
        "days_elapsed": days_elapsed,
        "has_measured_reading": has_measured_reading and (projected_units is not None),
        "units_used_so_far": units_used_so_far,
        "projected_units": projected_units if has_measured_reading else None,
        "projected_bill_inr": (
            projected_bill_inr
            if projected_bill_inr is not None
            else (saving_plan["projected_bill_inr"] if saving_plan else None)
        ),
        "cliff_limit_units": target_limit_units,
        "potential_savings_inr": (
            potential_savings_inr
            if potential_savings_inr is not None
            else (saving_plan["potential_rupee_saving"] if saving_plan else None)
        ),
        "baseline_daily_kwh": baseline_daily_kwh,
        "extra_daily_kwh": extra_daily_kwh,
        "heater_watts": heater_watts,
        "heater_hours_per_night": heater_hours_per_night,
        "geyser_extra_mins": geyser_extra_mins,
        "kettle_or_iron_uses_per_day": kettle_or_iron_uses_per_day,
        "ac_switched_off": ac_switched_off,
        "flat_rate_override": flat_rate_override,
        "roommates": roommates,
        "weather_summary": weather_summary,
        "whatif_summary": whatif_summary,
        "cold_wave_multipliers": cold_wave_multipliers,
        "connection_phase": connection_phase,
        "fac_per_unit": fac_per_unit,
    }

    tools = _build_registered_tools(context_snapshot, history_reader=history_reader)

    if model_override is not None:
        model_instance: Model | BedrockModel | None = model_override
        model_cfg = getattr(model_override, "get_config", lambda: {})()
        model_id = str(model_cfg.get("model_id") or getattr(model_override, "model_id", "mocked-strands-model"))
        fallback_reason: str | None = None
    else:
        model_instance, model_id, _region, fallback_reason = _resolve_bedrock_model(timeout_seconds=timeout_seconds)

    tools_used: list[str] = []
    mode = "deterministic_fallback"
    fallback_used = True
    answer = ""

    if model_instance is not None:
        system_prompt = (
            "You are BijliGuard Energy Detective, a practical Indian electricity bill advisor built with Strands Agents. "
            "CRITICAL RULES: "
            "1. You MUST call the registered tools to obtain every kWh, tariff slab, wheeling charge, fixed charge, "
            "electricity duty, FAC, cliff risk, What-If savings, weather, history, and flatmate split figure. "
            "NEVER compute or invent rupee amounts, variable FAC rates, unit projections, or tariff rates yourself. "
            "2. If a tool reports variable_charges_unavailable (e.g., Maharashtra FAC cannot be determined without the latest monthly circular), "
            "clearly explain that the bill excludes that unavailable variable charge and is an estimate. "
            "3. If has_measured_reading is false, explicitly state that a current meter reading is needed before predicting units or bills "
            "(you may still look up general DISCOM tariff rules via analyze_tariff_slab if asked). "
            "4. Only discuss the active household's data returned by tools. Do not generate code or attempt writes. "
            "5. Respond concisely (2-4 crisp sentences using ₹ and kWh units)."
        )
        agent = Agent(
            model=model_instance,
            tools=tools,
            system_prompt=system_prompt,
            callback_handler=None,
            retry_strategy=None,
        )

        # Build concise household context (never sending raw full meter history)
        compact_context = {
            k: v
            for k, v in context_snapshot.items()
            if k not in ("cold_wave_multipliers", "roommates") and v is not None
        }
        if roommates:
            compact_context["roommate_count"] = len(roommates)
        user_question = (question or "").strip() or (
            "Explain my mid-month consumption spike, key appliance drivers, tariff cliff risk, and practical savings steps."
        )
        prompt = (
            f"Household Verified Context: {compact_context}\n\n"
            f"User Question: {user_question}\n"
            "Call relevant registered tools first, then answer clearly using only tool-verified numbers."
        )

        resolved_timeout = float(timeout_seconds or os.getenv("BEDROCK_TIMEOUT_SECONDS", DEFAULT_BEDROCK_TIMEOUT_SECONDS))
        cancel_event = threading.Event()
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        try:
            future = pool.submit(
                agent,
                prompt,
                limits=Limits(turns=MAX_AGENT_TURNS, total_tokens=MAX_AGENT_TOTAL_TOKENS, output_tokens=768),
                cancel_signal=cancel_event,
            )
            result = future.result(timeout=max(0.1, resolved_timeout))

            candidate_answer = str(result).strip()
            has_structured_metrics = hasattr(result, "metrics")
            if has_structured_metrics and getattr(result.metrics, "tool_metrics", None):
                tools_used = list(result.metrics.tool_metrics.keys())
            stop_reason = getattr(result, "stop_reason", None)

            is_valid, guard_reason = _validate_agent_output(
                answer=candidate_answer,
                tools_used=tools_used,
                has_structured_metrics=has_structured_metrics,
                stop_reason=stop_reason,
                question=question,
                scoped_household_id=household_id,
            )
            if is_valid:
                answer = candidate_answer
                mode = "bedrock_agent"
                fallback_used = False
                fallback_reason = None
            else:
                fallback_reason = guard_reason
                tools_used = []
        except Exception as exc:
            cancel_event.set()
            fallback_reason = _classify_bedrock_exception(exc)
            logger.warning("Strands Bedrock agent fell back (%s: %s)", fallback_reason, type(exc).__name__)
            tools_used = []
        finally:
            cancel_event.set()
            pool.shutdown(wait=False, cancel_futures=True)

    if fallback_used:
        answer = _build_deterministic_fallback_answer(
            has_measured_reading=has_measured_reading and (projected_units is not None),
            tariff_id=tariff_id,
            target_limit_units=target_limit_units,
            extra_daily_kwh=extra_daily_kwh,
            reconciliation=reconciliation,
            saving_plan=saving_plan,
            flatmate_split=flatmate_split,
            weather_summary=weather_summary,
            question=question,
            fallback_reason=fallback_reason,
        )

    strands_mode = (
        f"Strands Agents + Amazon Bedrock ({model_id})"
        if mode == "bedrock_agent"
        else "Deterministic Fallback (Strands Offline)"
    )

    return {
        "answer": answer,
        "coach_summary": answer,
        "mode": mode,
        "strands_mode": strands_mode,
        "tools_used": tools_used,
        "model_id": model_id if not fallback_used else None,
        "fallback_used": fallback_used,
        "fallback_reason": fallback_reason,
        "reconciliation": reconciliation,
        "saving_plan": saving_plan,
        "flatmate_split": flatmate_split,
    }


def _compute_fair_flatmate_split(
    projected_units: float,
    tariff_id: str,
    sanctioned_kw: float,
    roommates: list[dict[str, Any]],
    cycle_days: int = 30,
    flat_rate_override: float | None = None,
    connection_phase: int | None = None,
    fac_per_unit: float | None = None,
) -> dict[str, Any]:
    """Separate baseline shared units equally and allocate individual winter appliance spike fairly."""
    if not roommates:
        raise ValueError("At least one roommate is required for Shared Flatmate Fair-Split.")
    if cycle_days < 1:
        raise ValueError("Billing cycle days must be at least 1.")

    bill_info = calculate_bill(
        projected_units,
        sanctioned_kw,
        tariff_id,
        flat_rate_override=flat_rate_override,
        billing_cycle_days=cycle_days,
        connection_phase=connection_phase,
        fac_per_unit=fac_per_unit,
    )
    total_bill = float(bill_info["total_inr"])
    n = len(roommates)

    individual_units: list[float] = []
    parsed_roommates: list[dict[str, Any]] = []
    for idx, rm in enumerate(roommates):
        name = str(rm.get("name", "")).strip() or f"Roommate {idx + 1}"
        if "heater_hours" not in rm or rm["heater_hours"] is None:
            raise ValueError(f"Missing heater_hours for roommate '{name}'.")
        hours = float(rm["heater_hours"])
        if hours < 0:
            raise ValueError(f"Heater hours for roommate '{name}' cannot be negative.")

        if hours > 0:
            if "heater_watts" not in rm or rm["heater_watts"] is None:
                raise ValueError(f"Missing heater_watts for roommate '{name}' with {hours:g}h usage.")
            watts = int(rm["heater_watts"])
            if watts <= 0:
                raise ValueError(f"Heater wattage for roommate '{name}' must be greater than 0.")
        else:
            watts = int(rm.get("heater_watts") or 0)
            if watts < 0:
                raise ValueError(f"Heater wattage for roommate '{name}' cannot be negative.")

        extra_app_kwh_day = float(rm.get("extra_kwh_day") or 0.0)
        if extra_app_kwh_day < 0:
            raise ValueError(f"Extra appliance kWh/day for roommate '{name}' cannot be negative.")

        heater_kwh_cycle = (watts / 1000.0) * hours * float(cycle_days)
        rm_total_kwh = heater_kwh_cycle + (extra_app_kwh_day * float(cycle_days))
        individual_units.append(rm_total_kwh)
        parsed_roommates.append(
            {
                "name": name,
                "heater_hours": hours,
                "heater_watts": watts,
                "individual_kwh": round(rm_total_kwh, 1),
            }
        )

    total_individual_units = sum(individual_units)

    shared_units = max(0.0, float(projected_units) - total_individual_units)
    baseline_bill = float(
        calculate_bill(
            shared_units,
            sanctioned_kw,
            tariff_id,
            flat_rate_override=flat_rate_override,
            billing_cycle_days=cycle_days,
            connection_phase=connection_phase,
            fac_per_unit=fac_per_unit,
        )["total_inr"]
    )
    individual_pool_bill = max(0.0, total_bill - baseline_bill)
    equal_base_share = baseline_bill / n
    naive_equal = total_bill / n

    rows: list[dict[str, Any]] = []
    for idx, rm in enumerate(parsed_roommates):
        share_ratio = (individual_units[idx] / total_individual_units) if total_individual_units > 0 else (1.0 / n)
        extra_share = individual_pool_bill * share_ratio
        fair_total = equal_base_share + extra_share
        rows.append(
            {
                "name": rm["name"],
                "heater_hours": rm["heater_hours"],
                "heater_watts": rm["heater_watts"],
                "individual_kwh": rm["individual_kwh"],
                "base_share_inr": round(equal_base_share, 2),
                "heater_spike_share_inr": round(extra_share, 2),
                "fair_total_inr": round(fair_total, 2),
                "naive_equal_inr": round(naive_equal, 2),
                "difference_inr": round(fair_total - naive_equal, 2),
            }
        )

    target_total = round(total_bill, 2)
    rounded_sum = round(sum(r["fair_total_inr"] for r in rows), 2)
    residual = round(target_total - rounded_sum, 2)
    if residual != 0.0 and rows:
        adjust_idx = max(range(len(rows)), key=lambda i: rows[i]["fair_total_inr"])
        rows[adjust_idx]["fair_total_inr"] = round(rows[adjust_idx]["fair_total_inr"] + residual, 2)
        rows[adjust_idx]["heater_spike_share_inr"] = round(
            rows[adjust_idx]["heater_spike_share_inr"] + residual, 2
        )
        rows[adjust_idx]["difference_inr"] = round(
            rows[adjust_idx]["fair_total_inr"] - rows[adjust_idx]["naive_equal_inr"], 2
        )

    rate_desc = (
        f"flat sub-meter rate ₹{flat_rate_override:.2f}/kWh"
        if (tariff_id == "PG_SUBMETER" and flat_rate_override is not None)
        else bill_info["tariff_name"]
    )
    allocation_method = (
        f"Calculated over a {cycle_days}-day cycle using {rate_desc}. "
        f"Shared household baseline ({round(shared_units, 1)} kWh = ₹{baseline_bill:.2f}) is split equally across {n} flatmates "
        f"(₹{equal_base_share:.2f} each). Individual heater consumption ({round(total_individual_units, 1)} kWh from each "
        f"roommate's watts/1000 × hours × {cycle_days} days) + resulting slab/cost pool (₹{individual_pool_bill:.2f}) "
        f"is allocated proportionally by individual kWh usage."
    )

    return {
        "total_projected_bill_inr": target_total,
        "shared_units_kwh": round(shared_units, 1),
        "individual_units_kwh": round(total_individual_units, 1),
        "baseline_shared_inr": round(baseline_bill, 2),
        "heater_spike_pool_inr": round(individual_pool_bill, 2),
        "cycle_days": cycle_days,
        "allocation_method": allocation_method,
        "members": rows,
    }
