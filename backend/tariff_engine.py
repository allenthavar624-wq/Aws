"""Data-driven Indian DISCOM tariff engine and winter slab-jump projector."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

TARIFFS_PATH = Path(__file__).parent / "tariffs.json"

with TARIFFS_PATH.open("r", encoding="utf-8") as f:
    TARIFF_REGISTRY: dict[str, dict[str, Any]] = json.load(f)


def list_tariffs() -> list[dict[str, Any]]:
    """Return all registered DISCOM tariff configs."""
    return list(TARIFF_REGISTRY.values())


def get_tariff(tariff_id: str, custom_tariff: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve a tariff config by ID or fall back to a custom bill-parsed tariff."""
    if custom_tariff and tariff_id == "CUSTOM":
        return custom_tariff
    return TARIFF_REGISTRY.get(tariff_id, TARIFF_REGISTRY["DELHI_BSES"])


def _compute_slab_energy(units: float, slabs: list[dict[str, Any]]) -> tuple[float, list[dict[str, Any]]]:
    """Compute progressive slab energy charge and per-slab breakdown."""
    remaining = max(0.0, units)
    prev_limit = 0.0
    total_energy = 0.0
    breakdown: list[dict[str, Any]] = []

    for slab in slabs:
        up_to = slab["up_to"]
        rate = float(slab["rate"])
        if remaining <= 0:
            break
        if up_to is None:
            slab_units = remaining
            label = f">{int(prev_limit)}"
        else:
            span = max(0.0, float(up_to) - prev_limit)
            slab_units = min(remaining, span)
            label = f"{int(prev_limit) + 1}-{int(up_to)}"
            prev_limit = float(up_to)

        charge = slab_units * rate
        total_energy += charge
        remaining -= slab_units
        breakdown.append(
            {
                "range": label,
                "units": round(slab_units, 1),
                "rate": rate,
                "charge_inr": round(charge, 2),
            }
        )

    return total_energy, breakdown


def _compute_fixed_charge(
    tariff: dict[str, Any],
    sanctioned_kw: float,
    billing_cycle_days: int,
    connection_phase: int | None,
    is_flat_override: bool,
) -> tuple[float, int | None, list[str]]:
    """Compute DISCOM fixed/demand charge respecting per-kW vs MSEDCL per-connection phase rules."""
    if is_flat_override:
        return 0.0, None, []

    mode = tariff.get("fixed_charge_mode", "per_kw")
    notes: list[str] = []
    if mode == "per_connection_month":
        if connection_phase is not None:
            if int(connection_phase) not in (1, 3):
                raise ValueError("connection_phase must be 1 (Single Phase) or 3 (Three Phase).")
            phase = int(connection_phase)
        else:
            threshold_kw = tariff.get("three_phase_load_threshold_kw")
            phase = 3 if (threshold_kw is not None and float(sanctioned_kw) > float(threshold_kw)) else 1

        monthly_fixed = (
            float(tariff.get("fixed_charge_three_phase", 435.0))
            if phase == 3
            else float(tariff.get("fixed_charge_single_phase", 130.0))
        )
        extra_above_kw = tariff.get("extra_fixed_charge_above_kw")
        extra_per_10kw = float(tariff.get("extra_fixed_charge_per_10kw", 0.0))
        if phase == 3 and extra_above_kw is not None and float(sanctioned_kw) > float(extra_above_kw) and extra_per_10kw > 0:
            blocks = math.ceil((float(sanctioned_kw) - float(extra_above_kw)) / 10.0)
            monthly_fixed += blocks * extra_per_10kw

        if tariff.get("prorate_fixed_by_cycle") and billing_cycle_days != 30:
            fixed_charge = monthly_fixed * (float(billing_cycle_days) / 30.0)
            notes.append(
                f"Fixed charge prorated pro-rata for {billing_cycle_days}-day billing cycle (30-day standard month)."
            )
        else:
            fixed_charge = monthly_fixed

        if float(sanctioned_kw) > 20.0:
            notes.append("LT-I(B) residential energy slab rates apply up to 20 kW load.")
        return fixed_charge, phase, notes

    return float(tariff.get("fixed_charge_per_kw", 0.0)) * float(sanctioned_kw), None, notes


def _compute_fac_charge(
    tariff: dict[str, Any],
    units_clamped: float,
    fac_per_unit: float | None,
    fac_slab_rates: list[dict[str, Any]] | None,
) -> tuple[float, str, list[str], list[str]]:
    """Compute Fuel Adjustment Charge (FAC) when available, or flag it explicitly as unavailable."""
    if fac_slab_rates is not None:
        fac_amt, _ = _compute_slab_energy(units_clamped, fac_slab_rates)
        return fac_amt, "applied", [], []
    if fac_per_unit is not None:
        return units_clamped * float(fac_per_unit), "applied", [], []
    if tariff.get("fac_mode") == "variable_monthly_slab":
        return (
            0.0,
            "unavailable",
            ["FAC (Fuel Adjustment Charge)"],
            [
                "Estimated bill excludes monthly variable Fuel Adjustment Charge (FAC) because the "
                "applicable monthly FAC circular rate is not supplied (16% Electricity Duty also applies on FAC)."
            ],
        )
    return 0.0, "not_applicable", [], []


def calculate_bill(
    units: float,
    sanctioned_kw: float = 2.0,
    tariff_id: str = "DELHI_BSES",
    custom_tariff: dict[str, Any] | None = None,
    flat_rate_override: float | None = None,
    billing_cycle_days: int = 30,
    connection_phase: int | None = None,
    fac_per_unit: float | None = None,
    fac_slab_rates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Calculate an electricity bill under any registered or custom DISCOM rule."""
    tariff = get_tariff(tariff_id, custom_tariff)
    slabs = tariff["slabs"]
    is_flat_override = flat_rate_override is not None and tariff_id == "PG_SUBMETER"
    if is_flat_override:
        slabs = [{"up_to": None, "rate": float(flat_rate_override)}]

    cycle_days_val = max(1, int(billing_cycle_days))
    units_clamped = round(max(0.0, float(units)), 1)
    energy_charge, slab_lines = _compute_slab_energy(units_clamped, slabs)
    fixed_charge, resolved_phase, fixed_notes = _compute_fixed_charge(
        tariff=tariff,
        sanctioned_kw=float(sanctioned_kw),
        billing_cycle_days=cycle_days_val,
        connection_phase=connection_phase,
        is_flat_override=is_flat_override,
    )

    wheeling_rate = 0.0 if is_flat_override else float(tariff.get("wheeling_charge_per_unit", 0.0))
    wheeling_charge = units_clamped * wheeling_rate
    fac_charge, fac_status, unavailable_vars, fac_notes = (
        (0.0, "not_applicable", [], [])
        if is_flat_override
        else _compute_fac_charge(tariff, units_clamped, fac_per_unit, fac_slab_rates)
    )

    duty_pct = float(tariff.get("duty_pct", 0.0))
    surcharge_pct = float(tariff.get("surcharge_pct", 0.0))
    tose_pct = float(tariff.get("tose_pct", 0.0))
    duty_base_mode = tariff.get("duty_base", "energy_charge")

    if duty_base_mode == "fixed_energy_wheeling_fac":
        energy_r = round(energy_charge, 2)
        fixed_r = round(fixed_charge, 2)
        wheeling_r = round(wheeling_charge, 2)
        fac_r = round(fac_charge, 2)
        taxable_base = round(energy_r + fixed_r + wheeling_r + fac_r, 2)
        duty_r = round(taxable_base * (duty_pct / 100.0), 2)
        surcharge_r = round(taxable_base * (surcharge_pct / 100.0), 2)
        tose_r = round(taxable_base * (tose_pct / 100.0), 2)
        gross_total = round(taxable_base + duty_r + surcharge_r + tose_r, 2)
        duty_and_surcharge_r = round(duty_r + surcharge_r + tose_r, 2)
    else:
        energy_r = round(energy_charge, 2)
        fixed_r = round(fixed_charge, 2)
        wheeling_r = round(wheeling_charge, 2)
        fac_r = round(fac_charge, 2)
        surcharge = energy_charge * (surcharge_pct / 100.0)
        duty = energy_charge * (duty_pct / 100.0)
        tose = energy_charge * (tose_pct / 100.0)
        duty_r = round(duty, 2)
        surcharge_r = round(surcharge, 2)
        tose_r = round(tose, 2)
        taxable_base = round(energy_charge + fixed_charge + wheeling_charge + fac_charge, 2)
        gross_total = energy_charge + fixed_charge + wheeling_charge + fac_charge + surcharge + duty + tose
        duty_and_surcharge_r = round(surcharge + duty + tose, 2)

    subsidy_saved = 0.0

    subsidy = tariff.get("subsidy_rule", {}) or {}
    sub_type = subsidy.get("type", "none")
    limit_units = float(subsidy.get("limit_units") or 200)

    if sub_type == "cliff_zero_up_to":
        if units_clamped <= limit_units:
            subsidy_saved = gross_total
            total_inr = 0.0
        else:
            partial_limit = subsidy.get("partial_subsidy_up_to")
            partial_max = float(subsidy.get("partial_subsidy_max_inr") or 0.0)
            if partial_limit and units_clamped <= float(partial_limit):
                subsidy_saved = min(gross_total * 0.5, partial_max)
            total_inr = max(0.0, gross_total - subsidy_saved)
    else:
        total_inr = gross_total

    # Estimate cliff jump penalty if user crosses limit_units
    if sub_type == "cliff_zero_up_to":
        over_energy, _ = _compute_slab_energy(limit_units + 1.0, slabs)
        over_gross = over_energy + fixed_charge + over_energy * ((surcharge_pct + duty_pct) / 100.0)
        partial_max = float(subsidy.get("partial_subsidy_max_inr") or 0.0)
        partial_limit = subsidy.get("partial_subsidy_up_to")
        if partial_limit and (limit_units + 1.0) <= float(partial_limit):
            cliff_penalty = max(0.0, over_gross - min(over_gross * 0.5, partial_max))
        else:
            cliff_penalty = over_gross
    else:
        base_e, _ = _compute_slab_energy(limit_units, slabs)
        above_e, _ = _compute_slab_energy(limit_units + 50.0, slabs)
        delta_var = (above_e - base_e) + (50.0 * wheeling_rate)
        cliff_penalty = delta_var * (1.0 + (duty_pct + surcharge_pct + tose_pct) / 100.0) if duty_base_mode == "fixed_energy_wheeling_fac" else max(0.0, above_e - base_e)

    notes = fixed_notes + fac_notes
    if tariff.get("id") == "MAHA_MSEDCL":
        notes.append("Tax on Sale of Electricity (ToSE): Nil for residential consumers (MSEDCL Circular No. 354).")

    return {
        "tariff_id": tariff["id"],
        "tariff_name": tariff["name"],
        "units": round(units_clamped, 1),
        "energy_charge_inr": energy_r,
        "fixed_charge_inr": fixed_r,
        "wheeling_charge_inr": wheeling_r,
        "fac_charge_inr": fac_r,
        "electricity_duty_inr": duty_r,
        "tose_inr": tose_r,
        "surcharge_inr": surcharge_r,
        "duty_and_surcharge_inr": duty_and_surcharge_r,
        "gross_before_duty_inr": taxable_base,
        "subsidy_saved_inr": round(subsidy_saved, 2),
        "total_inr": round(total_inr, 2),
        "effective_rate": round(total_inr / units_clamped, 2) if units_clamped > 0 else 0.0,
        "cliff_limit_units": limit_units,
        "cliff_label": subsidy.get("label", "Tariff Slab Threshold"),
        "cliff_jump_penalty_inr": round(cliff_penalty, 2),
        "billing_cycle_days": cycle_days_val,
        "connection_phase": resolved_phase,
        "fac_per_unit": round(float(fac_per_unit), 4) if fac_per_unit is not None else None,
        "fac_status": fac_status,
        "variable_charges_unavailable": unavailable_vars,
        "is_estimate": bool(unavailable_vars),
        "tariff_order_ref": tariff.get("tariff_order_ref"),
        "consumer_category": tariff.get("consumer_category"),
        "tariff_notes": notes,
        "slab_lines": slab_lines,
    }


def project_monthly_curve(
    cycle_days: int,
    days_elapsed: int,
    units_used_so_far: float,
    baseline_daily_units: float,
    cold_wave_multipliers: list[float],
    tariff_id: str,
    sanctioned_kw: float = 2.0,
    away_days: int = 0,
    heater_reduction_kwh_day: float = 0.0,
    geyser_reduction_kwh_day: float = 0.0,
    heater_watts: int = 1500,
    heater_hours_per_night: float | None = None,
    geyser_extra_mins: int | None = None,
    heater_reduction_hours_day: float | None = None,
    geyser_reduction_mins_day: int | None = None,
    custom_tariff: dict[str, Any] | None = None,
    flat_rate_override: float | None = None,
    budget_cap_units: float | None = None,
    connection_phase: int | None = None,
    fac_per_unit: float | None = None,
    fac_slab_rates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Simulate Day 1..cycle_days cumulative kWh for baseline, current pace, and optimized plan."""
    days_elapsed = max(1, min(cycle_days, int(days_elapsed)))
    actual_daily = units_used_so_far / days_elapsed
    extra_winter_daily = max(0.0, actual_daily - baseline_daily_units)

    heater_kw = max(0.0, float(heater_watts)) / 1000.0
    requested_heater_cut = (
        heater_kw * max(0.0, float(heater_reduction_hours_day))
        if heater_reduction_hours_day is not None
        else max(0.0, float(heater_reduction_kwh_day))
    )
    requested_geyser_cut = (
        2.0 * (max(0, int(geyser_reduction_mins_day)) / 60.0)
        if geyser_reduction_mins_day is not None
        else max(0.0, float(geyser_reduction_kwh_day))
    )

    max_heater_kwh = (
        heater_kw * max(0.0, float(heater_hours_per_night))
        if heater_hours_per_night is not None
        else None
    )
    max_geyser_kwh = (
        2.0 * (max(0, int(geyser_extra_mins)) / 60.0)
        if geyser_extra_mins is not None
        else None
    )

    effective_heater_cut = (
        min(requested_heater_cut, max_heater_kwh)
        if max_heater_kwh is not None
        else requested_heater_cut
    )
    effective_geyser_cut = (
        min(requested_geyser_cut, max_geyser_kwh)
        if max_geyser_kwh is not None
        else requested_geyser_cut
    )

    tariff = get_tariff(tariff_id, custom_tariff)
    limit_units = float(
        budget_cap_units
        if budget_cap_units is not None
        else (tariff.get("subsidy_rule", {}).get("limit_units") or 200)
    )

    daily_series: list[dict[str, Any]] = []
    cum_projected = units_used_so_far
    cum_optimized = units_used_so_far
    cliff_day_projected: int | None = None
    cliff_day_optimized: int | None = None

    remaining_days = max(0, cycle_days - days_elapsed)
    away_clamped = max(0, min(remaining_days, int(away_days)))
    sample_base_floor = baseline_daily_units

    for day in range(0, cycle_days + 1):
        baseline_cum = baseline_daily_units * day
        actual_val: float | None = None
        predicted_val: float | None = None
        opt_predicted_val: float | None = None

        if day == 0:
            proj_val = 0.0
            opt_val = 0.0
            actual_val = 0.0
            point_type = "actual_start"
            is_measured = True
            label = "Start"
        elif day < days_elapsed:
            proj_val = actual_daily * day
            opt_val = proj_val
            point_type = "elapsed_unmeasured"
            is_measured = False
            label = f"Day {day}"
        elif day == days_elapsed:
            proj_val = units_used_so_far
            opt_val = units_used_so_far
            actual_val = round(units_used_so_far, 1)
            predicted_val = actual_val
            opt_predicted_val = actual_val
            point_type = "transition"
            is_measured = True
            label = f"Day {day} (Today)"
        else:
            future_idx = day - days_elapsed - 1
            is_away = future_idx < away_clamped
            cold_mult = cold_wave_multipliers[future_idx] if future_idx < len(cold_wave_multipliers) else 1.0

            if is_away:
                # Minimal fridge/standby load while household is away
                day_proj_add = min(baseline_daily_units * 0.25, 1.5)
                day_opt_add = day_proj_add
            else:
                winter_surge = extra_winter_daily * cold_mult
                day_proj_add = baseline_daily_units + winter_surge

                # Non-discretionary base load cannot be eliminated by winter heater/geyser sliders
                non_winter_base = min(baseline_daily_units, day_proj_add)
                if max_heater_kwh is not None or max_geyser_kwh is not None:
                    controllable_pool = (max_heater_kwh or 0.0) + (max_geyser_kwh or 0.0)
                    min_daily_floor = max(non_winter_base, max(0.0, day_proj_add - controllable_pool))
                else:
                    min_daily_floor = non_winter_base

                sample_base_floor = min_daily_floor
                reduction = effective_heater_cut + effective_geyser_cut
                day_opt_add = max(min_daily_floor, min(day_proj_add, day_proj_add - reduction))

            cum_projected += day_proj_add
            cum_optimized += day_opt_add
            proj_val = cum_projected
            opt_val = cum_optimized
            predicted_val = round(proj_val, 1)
            opt_predicted_val = round(opt_val, 1)
            point_type = "predicted"
            is_measured = False
            label = f"Day {day}"

        proj_rounded = round(proj_val, 1)
        opt_rounded = round(opt_val, 1)

        if day > 0:
            if cliff_day_projected is None and proj_rounded > limit_units:
                cliff_day_projected = day
            if cliff_day_optimized is None and opt_rounded > limit_units:
                cliff_day_optimized = day

        daily_series.append(
            {
                "day": day,
                "label": label,
                "baseline_kwh": round(baseline_cum, 1),
                "actual_kwh": actual_val,
                "predicted_kwh": predicted_val,
                "optimized_predicted_kwh": opt_predicted_val,
                "projected_kwh": proj_rounded,
                "optimized_kwh": opt_rounded,
                "cliff_kwh": limit_units,
                "point_type": point_type,
                "is_measured": is_measured,
            }
        )

    final_baseline_kwh = baseline_daily_units * cycle_days
    final_projected_kwh = daily_series[-1]["projected_kwh"]
    final_optimized_kwh = daily_series[-1]["optimized_kwh"]

    baseline_bill = calculate_bill(
        final_baseline_kwh,
        sanctioned_kw,
        tariff_id,
        custom_tariff,
        flat_rate_override,
        billing_cycle_days=cycle_days,
        connection_phase=connection_phase,
        fac_per_unit=fac_per_unit,
        fac_slab_rates=fac_slab_rates,
    )
    projected_bill = calculate_bill(
        final_projected_kwh,
        sanctioned_kw,
        tariff_id,
        custom_tariff,
        flat_rate_override,
        billing_cycle_days=cycle_days,
        connection_phase=connection_phase,
        fac_per_unit=fac_per_unit,
        fac_slab_rates=fac_slab_rates,
    )
    optimized_bill = calculate_bill(
        final_optimized_kwh,
        sanctioned_kw,
        tariff_id,
        custom_tariff,
        flat_rate_override,
        billing_cycle_days=cycle_days,
        connection_phase=connection_phase,
        fac_per_unit=fac_per_unit,
        fac_slab_rates=fac_slab_rates,
    )

    actual_heater_hours_cut = (effective_heater_cut / heater_kw) if heater_kw > 0 else 0.0

    return {
        "days_elapsed": days_elapsed,
        "cycle_days": cycle_days,
        "actual_daily_kwh": round(actual_daily, 2),
        "baseline_daily_kwh": round(baseline_daily_units, 2),
        "extra_winter_daily_kwh": round(extra_winter_daily, 2),
        "pace_increase_pct": round(((actual_daily - baseline_daily_units) / baseline_daily_units) * 100, 1)
        if baseline_daily_units > 0
        else 0.0,
        "cliff_limit_units": limit_units,
        "cliff_day_projected": cliff_day_projected,
        "cliff_day_optimized": cliff_day_optimized,
        "baseline_bill": baseline_bill,
        "projected_bill": projected_bill,
        "optimized_bill": optimized_bill,
        "potential_savings_inr": round(max(0.0, projected_bill["total_inr"] - optimized_bill["total_inr"]), 2),
        "whatif": {
            "heater_watts": int(heater_watts),
            "heater_kw": round(heater_kw, 2),
            "heater_reduction_hours_day": round(actual_heater_hours_cut, 2),
            "heater_reduction_kwh_day": round(effective_heater_cut, 2),
            "geyser_reduction_kwh_day": round(effective_geyser_cut, 2),
            "base_load_daily_kwh": round(sample_base_floor, 2),
        },
        "series": daily_series,
    }


def get_tariff_thresholds(
    tariff_id: str,
    custom_tariff: dict[str, Any] | None = None,
    budget_cap_units: float | None = None,
) -> list[float]:
    """Return sorted finite slab and subsidy cliff thresholds (in kWh) for a valid tariff."""
    tariff = custom_tariff if (tariff_id == "CUSTOM" and custom_tariff) else TARIFF_REGISTRY.get(tariff_id)
    if not tariff:
        return []

    thresholds: set[float] = set()
    slabs = tariff.get("slabs") or []
    for idx, slab in enumerate(slabs):
        up_to = slab.get("up_to")
        if up_to is None:
            continue
        next_rate = float(slabs[idx + 1]["rate"]) if idx + 1 < len(slabs) else None
        cur_rate = float(slab["rate"])
        if next_rate is None or next_rate != cur_rate:
            thresholds.add(float(up_to))

    subsidy = tariff.get("subsidy_rule", {}) or {}
    if budget_cap_units is not None and float(budget_cap_units) > 0:
        thresholds.add(float(budget_cap_units))
    else:
        if subsidy.get("limit_units"):
            thresholds.add(float(subsidy["limit_units"]))
        if subsidy.get("partial_subsidy_up_to"):
            thresholds.add(float(subsidy["partial_subsidy_up_to"]))

    return sorted(t for t in thresholds if t > 0)


def evaluate_tariff_cliff_risk(
    tariff_id: str | None,
    units_used_so_far: float,
    projected_units: float,
    sanctioned_kw: float = 2.0,
    flat_rate_override: float | None = None,
    budget_cap_units: float | None = None,
    custom_tariff: dict[str, Any] | None = None,
    billing_cycle_days: int = 30,
    connection_phase: int | None = None,
    fac_per_unit: float | None = None,
    fac_slab_rates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate whether projected usage crosses the next uncrossed slab/subsidy threshold."""
    if not tariff_id or (tariff_id != "CUSTOM" and tariff_id not in TARIFF_REGISTRY) or (
        tariff_id == "CUSTOM" and not custom_tariff
    ):
        return {
            "should_alert": False,
            "reason": "missing_or_invalid_tariff",
            "tariff_id": tariff_id,
        }

    thresholds = get_tariff_thresholds(
        tariff_id=tariff_id,
        custom_tariff=custom_tariff,
        budget_cap_units=budget_cap_units,
    )
    if not thresholds:
        return {
            "should_alert": False,
            "reason": "no_applicable_thresholds",
            "tariff_id": tariff_id,
        }

    units_used = round(max(0.0, float(units_used_so_far)), 1)
    proj_units = round(max(0.0, float(projected_units)), 1)

    # Next threshold that current usage has NOT yet crossed (<= t is still safe)
    uncrossed = [t for t in thresholds if units_used <= t]
    if not uncrossed:
        return {
            "should_alert": False,
            "reason": "already_above_all_thresholds",
            "tariff_id": tariff_id,
            "units_used_so_far": units_used,
            "projected_units": proj_units,
            "next_threshold_units": None,
        }

    next_threshold = uncrossed[0]
    if proj_units <= next_threshold:
        return {
            "should_alert": False,
            "reason": "below_next_threshold",
            "tariff_id": tariff_id,
            "units_used_so_far": units_used,
            "projected_units": proj_units,
            "next_threshold_units": next_threshold,
        }

    bill_at_threshold = calculate_bill(
        units=next_threshold,
        sanctioned_kw=sanctioned_kw,
        tariff_id=tariff_id,
        custom_tariff=custom_tariff,
        flat_rate_override=flat_rate_override,
        billing_cycle_days=billing_cycle_days,
        connection_phase=connection_phase,
        fac_per_unit=fac_per_unit,
        fac_slab_rates=fac_slab_rates,
    )
    bill_at_projected = calculate_bill(
        units=proj_units,
        sanctioned_kw=sanctioned_kw,
        tariff_id=tariff_id,
        custom_tariff=custom_tariff,
        flat_rate_override=flat_rate_override,
        billing_cycle_days=billing_cycle_days,
        connection_phase=connection_phase,
        fac_per_unit=fac_per_unit,
        fac_slab_rates=fac_slab_rates,
    )
    excess_units = round(proj_units - next_threshold, 1)
    bill_impact_inr = round(max(0.0, float(bill_at_projected["total_inr"]) - float(bill_at_threshold["total_inr"])), 2)

    return {
        "should_alert": True,
        "reason": "projected_threshold_crossing",
        "tariff_id": tariff_id,
        "tariff_name": bill_at_projected["tariff_name"],
        "units_used_so_far": units_used,
        "projected_units": proj_units,
        "next_threshold_units": next_threshold,
        "excess_units": excess_units,
        "bill_at_threshold_inr": bill_at_threshold["total_inr"],
        "projected_bill_inr": bill_at_projected["total_inr"],
        "bill_impact_inr": bill_impact_inr,
        "variable_charges_unavailable": bill_at_projected.get("variable_charges_unavailable", []),
        "is_estimate": bill_at_projected.get("is_estimate", False),
    }


# ---------------------------------------------------------------------------
# Household Selectable Appliances Catalog, Validation & Profiling (Batch 5A.1)
# ---------------------------------------------------------------------------

APPLIANCE_CATALOG: list[dict[str, Any]] = [
    {
        "appliance_id": "room_heater",
        "name": "Room Heater",
        "icon": "Flame",
        "default_wattage": 2000,
        "default_quantity": 1,
        "default_daily_hours": 5.0,
        "default_days_per_month": 30,
        "category": "heating",
        "variable_duty_cycle": False,
        "description": "Suggested estimate for room heater / oil-filled radiator. Actual draw varies with thermostat setting.",
    },
    {
        "appliance_id": "geyser",
        "name": "Geyser / Water Heater",
        "icon": "Thermometer",
        "default_wattage": 2000,
        "default_quantity": 1,
        "default_daily_hours": 1.0,
        "default_days_per_month": 30,
        "category": "water_heating",
        "variable_duty_cycle": False,
        "description": "Suggested estimate for storage or instant electric water heater.",
    },
    {
        "appliance_id": "air_conditioner",
        "name": "Air Conditioner",
        "icon": "Snowflake",
        "default_wattage": 1500,
        "default_quantity": 1,
        "default_daily_hours": 6.0,
        "default_days_per_month": 30,
        "category": "cooling",
        "variable_duty_cycle": True,
        "description": "Suggested starting wattage; compressor cycles on and off so actual running power is a simplified estimate.",
    },
    {
        "appliance_id": "refrigerator",
        "name": "Refrigerator",
        "icon": "Refrigerator",
        "default_wattage": 150,
        "default_quantity": 1,
        "default_daily_hours": 8.0,
        "default_days_per_month": 30,
        "category": "kitchen",
        "variable_duty_cycle": True,
        "description": "Simplified duty-cycle estimate using average running wattage (150W) across ~8 equivalent running hours per day.",
    },
    {
        "appliance_id": "washing_machine",
        "name": "Washing Machine",
        "icon": "WashingMachine",
        "default_wattage": 500,
        "default_quantity": 1,
        "default_daily_hours": 1.0,
        "default_days_per_month": 15,
        "category": "laundry",
        "variable_duty_cycle": True,
        "description": "Suggested wash cycle average (higher if using built-in hot water heating).",
    },
    {
        "appliance_id": "induction_cooktop",
        "name": "Induction Cooktop",
        "icon": "CookingPot",
        "default_wattage": 1800,
        "default_quantity": 1,
        "default_daily_hours": 1.5,
        "default_days_per_month": 30,
        "category": "kitchen",
        "variable_duty_cycle": True,
        "description": "Suggested average cooking wattage estimate across active heat settings.",
    },
    {
        "appliance_id": "microwave",
        "name": "Microwave",
        "icon": "Microwave",
        "default_wattage": 1200,
        "default_quantity": 1,
        "default_daily_hours": 0.5,
        "default_days_per_month": 30,
        "category": "kitchen",
        "variable_duty_cycle": False,
        "description": "Suggested reheating and quick-cooking wattage estimate.",
    },
    {
        "appliance_id": "electric_kettle",
        "name": "Electric Kettle",
        "icon": "Coffee",
        "default_wattage": 1500,
        "default_quantity": 1,
        "default_daily_hours": 0.25,
        "default_days_per_month": 30,
        "category": "kitchen",
        "variable_duty_cycle": False,
        "description": "Suggested boiling-water usage estimate (~15 minutes/day).",
    },
    {
        "appliance_id": "electric_iron",
        "name": "Electric Iron",
        "icon": "Zap",
        "default_wattage": 1200,
        "default_quantity": 1,
        "default_daily_hours": 0.5,
        "default_days_per_month": 15,
        "category": "laundry",
        "variable_duty_cycle": True,
        "description": "Suggested clothes-pressing estimate; thermostat cycles off periodically.",
    },
    {
        "appliance_id": "television",
        "name": "Television",
        "icon": "Tv",
        "default_wattage": 120,
        "default_quantity": 1,
        "default_daily_hours": 4.0,
        "default_days_per_month": 30,
        "category": "entertainment",
        "variable_duty_cycle": False,
        "description": "Suggested LED/Smart TV average viewing wattage estimate.",
    },
    {
        "appliance_id": "ceiling_fan",
        "name": "Ceiling Fan",
        "icon": "Fan",
        "default_wattage": 75,
        "default_quantity": 2,
        "default_daily_hours": 10.0,
        "default_days_per_month": 30,
        "category": "cooling",
        "variable_duty_cycle": False,
        "description": "Suggested standard induction fan estimate (~35W for BLDC fans).",
    },
    {
        "appliance_id": "other_appliances",
        "name": "Other Appliances",
        "icon": "Plug",
        "default_wattage": 100,
        "default_quantity": 1,
        "default_daily_hours": 2.0,
        "default_days_per_month": 30,
        "category": "other",
        "variable_duty_cycle": True,
        "description": "Simplified estimate for Wi-Fi router, desktop/laptop, water pump, or small devices.",
    },
]

APPLIANCE_CATALOG_BY_ID: dict[str, dict[str, Any]] = {item["appliance_id"]: item for item in APPLIANCE_CATALOG}


def validate_and_normalize_appliances(
    appliances: list[dict[str, Any]],
    max_days_per_month: int = 31,
) -> list[dict[str, Any]]:
    """Validate user-selected appliance configs and return clean normalized records."""
    if not isinstance(appliances, list):
        raise ValueError("appliances must be a list.")
    if len(appliances) > 40:
        raise ValueError("A household can configure at most 40 appliances.")
    if max_days_per_month < 1 or max_days_per_month > 65:
        raise ValueError("Maximum days per month must be between 1 and 65.")

    normalized: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for idx, raw in enumerate(appliances):
        if not isinstance(raw, dict):
            raise ValueError(f"Appliance entry #{idx + 1} must be an object.")

        app_id = str(raw.get("appliance_id") or "").strip()
        if not app_id or len(app_id) > 64:
            raise ValueError(f"Appliance entry #{idx + 1} has an invalid appliance_id.")
        if app_id in seen_ids:
            raise ValueError(f"Duplicate appliance '{app_id}' in household configuration.")
        seen_ids.add(app_id)

        name = str(raw.get("name") or APPLIANCE_CATALOG_BY_ID.get(app_id, {}).get("name") or "").strip()
        if not name or len(name) > 80:
            raise ValueError(f"Appliance name for '{app_id}' must be 1 to 80 characters.")
        if any(ord(c) < 32 for c in name):
            raise ValueError(f"Appliance name for '{app_id}' contains invalid characters.")

        raw_w = raw.get("wattage")
        if isinstance(raw_w, bool):
            raise ValueError(f"Wattage for '{name}' must be a positive number.")
        try:
            wattage = float(raw_w)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Wattage for '{name}' must be a valid number.") from exc
        if not math.isfinite(wattage) or wattage <= 0 or wattage > 25000:
            raise ValueError(f"Wattage for '{name}' must be greater than 0 and at most 25,000 W.")

        raw_q = raw.get("quantity")
        if isinstance(raw_q, bool):
            raise ValueError(f"Quantity for '{name}' must be a positive whole number.")
        try:
            q_num = float(raw_q)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Quantity for '{name}' must be a positive integer.") from exc
        if not math.isfinite(q_num) or q_num != int(q_num) or int(q_num) < 1 or int(q_num) > 50:
            raise ValueError(f"Quantity for '{name}' must be a positive whole number between 1 and 50.")
        quantity = int(q_num)

        raw_h = raw.get("daily_hours")
        if isinstance(raw_h, bool):
            raise ValueError(f"Daily hours for '{name}' must be a number between 0 and 24.")
        try:
            daily_hours = float(raw_h)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Daily hours for '{name}' must be a valid number.") from exc
        if not math.isfinite(daily_hours) or daily_hours < 0 or daily_hours > 24:
            raise ValueError(f"Daily hours for '{name}' must be between 0 and 24 hours.")

        raw_d = raw.get("days_per_month")
        if isinstance(raw_d, bool):
            raise ValueError(f"Days used per month for '{name}' must be a valid number.")
        try:
            days_per_month = float(raw_d)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Days used per month for '{name}' must be a valid number.") from exc
        if not math.isfinite(days_per_month) or days_per_month < 0 or days_per_month > max_days_per_month:
            raise ValueError(
                f"Days used per month for '{name}' must be between 0 and {max_days_per_month}."
            )

        clean_item: dict[str, Any] = {
            "appliance_id": app_id,
            "name": name,
            "wattage": int(wattage) if wattage == int(wattage) else round(wattage, 2),
            "quantity": quantity,
            "daily_hours": round(daily_hours, 2),
            "days_per_month": int(days_per_month) if days_per_month == int(days_per_month) else round(days_per_month, 1),
        }
        if raw.get("updated_at"):
            clean_item["updated_at"] = str(raw["updated_at"])
        normalized.append(clean_item)

    return normalized


def calculate_household_appliance_profile(
    appliances: list[dict[str, Any]],
    billing_cycle_days: int = 30,
    meter_projected_kwh: float | None = None,
) -> dict[str, Any]:
    """Compute explanatory appliance energy estimates using the exact billing cycle without double-counting bills."""
    cycle_days = max(1, min(65, int(billing_cycle_days)))
    if not appliances:
        return {
            "configured_count": 0,
            "billing_cycle_days": cycle_days,
            "total_daily_kwh": 0.0,
            "total_estimated_kwh": 0.0,
            "highest_consumer": None,
            "appliances": [],
            "meter_comparison": None,
        }

    computed_rows: list[dict[str, Any]] = []
    for raw in appliances:
        app_id = str(raw.get("appliance_id") or "")
        catalog_meta = APPLIANCE_CATALOG_BY_ID.get(app_id, {})
        wattage = float(raw["wattage"])
        quantity = int(raw["quantity"])
        daily_hours = float(raw["daily_hours"])
        configured_days = float(raw["days_per_month"])
        effective_days = min(configured_days, float(cycle_days))

        daily_kwh = round((wattage * quantity * daily_hours) / 1000.0, 2)
        estimated_kwh = round((wattage * quantity * daily_hours * effective_days) / 1000.0, 2)

        computed_rows.append(
            {
                "appliance_id": app_id,
                "name": str(raw.get("name") or catalog_meta.get("name") or app_id),
                "icon": catalog_meta.get("icon", "Plug"),
                "category": catalog_meta.get("category", "other"),
                "variable_duty_cycle": bool(catalog_meta.get("variable_duty_cycle", False)),
                "wattage": int(wattage) if wattage == int(wattage) else round(wattage, 2),
                "quantity": quantity,
                "daily_hours": round(daily_hours, 2),
                "days_per_month": int(configured_days) if configured_days == int(configured_days) else round(configured_days, 1),
                "effective_days": int(effective_days) if effective_days == int(effective_days) else round(effective_days, 1),
                "daily_kwh": daily_kwh,
                "estimated_kwh": estimated_kwh,
                "updated_at": raw.get("updated_at"),
            }
        )

    computed_rows.sort(key=lambda r: (-r["estimated_kwh"], r["name"].lower()))
    total_estimated_kwh = round(sum(r["estimated_kwh"] for r in computed_rows), 2)
    total_daily_kwh = round(sum(r["daily_kwh"] for r in computed_rows), 2)

    for row in computed_rows:
        row["share_pct"] = round((row["estimated_kwh"] / total_estimated_kwh) * 100.0, 1) if total_estimated_kwh > 0 else 0.0

    highest = (
        {
            "appliance_id": computed_rows[0]["appliance_id"],
            "name": computed_rows[0]["name"],
            "estimated_kwh": computed_rows[0]["estimated_kwh"],
            "share_pct": computed_rows[0]["share_pct"],
        }
        if computed_rows and total_estimated_kwh > 0
        else None
    )

    meter_comparison: dict[str, Any] | None = None
    if meter_projected_kwh is not None and math.isfinite(float(meter_projected_kwh)):
        meter_u = round(max(0.0, float(meter_projected_kwh)), 1)
        diff = round(meter_u - total_estimated_kwh, 1)
        if total_estimated_kwh > meter_u + 5.0:
            status = "estimates_exceed_meter"
            explanation = (
                f"Your appliance usage estimate ({total_estimated_kwh} units over {cycle_days} days) is higher than "
                f"your meter-based estimate ({meter_u} units). Your configured hours or wattage assumptions may be higher "
                f"than your actual household usage."
            )
        elif diff > 25.0:
            status = "potentially_unexplained"
            explanation = (
                f"Your meter-based monthly estimate ({meter_u} units) is {diff} units higher than your configured "
                f"appliances ({total_estimated_kwh} units). This difference is potentially unexplained usage from unlisted "
                f"appliances, standby devices, or longer actual run times."
            )
        else:
            status = "aligned"
            explanation = (
                f"Your configured appliance estimate ({total_estimated_kwh} units over {cycle_days} days) aligns "
                f"closely with your meter-based monthly estimate ({meter_u} units)."
            )
        meter_comparison = {
            "meter_projected_kwh": meter_u,
            "appliance_estimated_kwh": total_estimated_kwh,
            "difference_kwh": diff,
            "status": status,
            "explanation": explanation,
        }

    return {
        "configured_count": len(computed_rows),
        "billing_cycle_days": cycle_days,
        "total_daily_kwh": total_daily_kwh,
        "total_estimated_kwh": total_estimated_kwh,
        "highest_consumer": highest,
        "appliances": computed_rows,
        "meter_comparison": meter_comparison,
    }
