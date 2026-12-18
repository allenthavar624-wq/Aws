"""Data-driven Indian DISCOM tariff engine and winter slab-jump projector."""

from __future__ import annotations

import json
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


def calculate_bill(
    units: float,
    sanctioned_kw: float = 2.0,
    tariff_id: str = "DELHI_BSES",
    custom_tariff: dict[str, Any] | None = None,
    flat_rate_override: float | None = None,
) -> dict[str, Any]:
    """Calculate an electricity bill under any registered or custom DISCOM rule."""
    tariff = get_tariff(tariff_id, custom_tariff)
    slabs = tariff["slabs"]
    if flat_rate_override is not None and tariff_id == "PG_SUBMETER":
        slabs = [{"up_to": None, "rate": float(flat_rate_override)}]

    units_clamped = round(max(0.0, float(units)), 1)
    energy_charge, slab_lines = _compute_slab_energy(units_clamped, slabs)
    fixed_charge = float(tariff.get("fixed_charge_per_kw", 0.0)) * float(sanctioned_kw)
    surcharge = energy_charge * (float(tariff.get("surcharge_pct", 0.0)) / 100.0)
    duty = energy_charge * (float(tariff.get("duty_pct", 0.0)) / 100.0)

    gross_total = energy_charge + fixed_charge + surcharge + duty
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

    # Estimate cliff jump penalty if user crosses limit_units by +1 unit
    bill_at_limit = 0.0 if sub_type == "cliff_zero_up_to" else gross_total
    if sub_type == "cliff_zero_up_to":
        over_energy, _ = _compute_slab_energy(limit_units + 1.0, slabs)
        over_gross = over_energy + fixed_charge + over_energy * (
            (float(tariff.get("surcharge_pct", 0.0)) + float(tariff.get("duty_pct", 0.0))) / 100.0
        )
        partial_max = float(subsidy.get("partial_subsidy_max_inr") or 0.0)
        partial_limit = subsidy.get("partial_subsidy_up_to")
        if partial_limit and (limit_units + 1.0) <= float(partial_limit):
            cliff_penalty = max(0.0, over_gross - min(over_gross * 0.5, partial_max))
        else:
            cliff_penalty = over_gross
    else:
        # Compare effective marginal cost jump above limit_units
        base_e, _ = _compute_slab_energy(limit_units, slabs)
        above_e, _ = _compute_slab_energy(limit_units + 50.0, slabs)
        cliff_penalty = max(0.0, (above_e - base_e) - (bill_at_limit * 0.0))

    return {
        "tariff_id": tariff["id"],
        "tariff_name": tariff["name"],
        "units": round(units_clamped, 1),
        "energy_charge_inr": round(energy_charge, 2),
        "fixed_charge_inr": round(fixed_charge, 2),
        "duty_and_surcharge_inr": round(surcharge + duty, 2),
        "subsidy_saved_inr": round(subsidy_saved, 2),
        "total_inr": round(total_inr, 2),
        "effective_rate": round(total_inr / units_clamped, 2) if units_clamped > 0 else 0.0,
        "cliff_limit_units": limit_units,
        "cliff_label": subsidy.get("label", "Tariff Slab Threshold"),
        "cliff_jump_penalty_inr": round(cliff_penalty, 2),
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

    baseline_bill = calculate_bill(final_baseline_kwh, sanctioned_kw, tariff_id, custom_tariff, flat_rate_override)
    projected_bill = calculate_bill(final_projected_kwh, sanctioned_kw, tariff_id, custom_tariff, flat_rate_override)
    optimized_bill = calculate_bill(final_optimized_kwh, sanctioned_kw, tariff_id, custom_tariff, flat_rate_override)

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
    )
    bill_at_projected = calculate_bill(
        units=proj_units,
        sanctioned_kw=sanctioned_kw,
        tariff_id=tariff_id,
        custom_tariff=custom_tariff,
        flat_rate_override=flat_rate_override,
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
    }
