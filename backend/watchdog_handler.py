"""EventBridge scheduled Lambda watchdog checking households against tariff slab thresholds."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import BotoCoreError, ClientError

from aws_services import _from_dynamo_value, _household_pk, _raw_household_id
from tariff_engine import evaluate_tariff_cliff_risk

logger = logging.getLogger(__name__)


def _mask_household_id(raw_id: str) -> str:
    """Return a privacy-conscious household identifier safe for logs and notifications."""
    digest = hashlib.sha256(raw_id.encode("utf-8")).hexdigest()[:6].upper()
    return f"HH-{digest}"


def _derive_billing_cycle_id(req: dict[str, Any], profile_data: dict[str, Any]) -> str:
    """Determine a deterministic billing cycle identifier for duplicate-alert scoping."""
    explicit = req.get("billing_cycle_id") or profile_data.get("billing_cycle_id")
    if explicit:
        return str(explicit).strip()
    closing = float(req.get("last_bill_closing_reading") or profile_data.get("last_bill_closing_reading") or 0.0)
    last_units = float(req.get("last_month_units") or profile_data.get("last_month_units") or 0.0)
    cycle_days = int(req.get("billing_cycle_days") or profile_data.get("billing_cycle_days") or 30)
    return f"cycle_{int(round(closing))}_{int(round(last_units))}_{cycle_days}d"


def _build_alert_fingerprint(
    raw_household_id: str,
    billing_cycle_id: str,
    tariff_id: str,
    threshold_units: float,
) -> str:
    raw = f"{raw_household_id}|{billing_cycle_id}|{tariff_id}|{int(round(threshold_units))}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _extract_household_state(table: Any, profile_item: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve the latest reading and analysis for a household PROFILE item."""
    pk = str(profile_item["household_id"])
    profile_data = _from_dynamo_value(
        profile_item.get("profile") or json.loads(profile_item.get("payload_json", "{}") or "{}")
    )
    req = profile_data.get("request") if isinstance(profile_data.get("request"), dict) else {}
    latest_analysis = profile_data.get("latest_analysis") if isinstance(profile_data.get("latest_analysis"), dict) else {}

    # Prefer the latest historical READING# record when available
    q_resp = table.query(
        KeyConditionExpression=Key("household_id").eq(pk) & Key("record_key").begins_with("READING#"),
        ScanIndexForward=False,
        Limit=1,
    )
    reading_items = q_resp.get("Items", [])
    latest_reading = _from_dynamo_value(reading_items[0]) if reading_items else None

    if latest_reading:
        analysis = latest_reading.get("analysis") if isinstance(latest_reading.get("analysis"), dict) else latest_analysis
        tariff_id = latest_reading.get("tariff_id") or req.get("tariff_id") or profile_data.get("tariff_id")
        units_used = latest_reading.get("units_since_closing")
        if units_used is None:
            units_used = latest_reading.get("units_consumed")
        projected_units = latest_reading.get("projected_units")
        if projected_units is None:
            projected_units = analysis.get("projected_units")
        days_elapsed = latest_reading.get("days_elapsed") or req.get("days_elapsed")
        cycle_days = latest_reading.get("billing_cycle_days") or req.get("billing_cycle_days") or profile_data.get("billing_cycle_days") or 30
    else:
        analysis = latest_analysis
        tariff_id = req.get("tariff_id") or profile_data.get("tariff_id")
        units_used = profile_data.get("units_used_so_far")
        projected_units = analysis.get("projected_units")
        days_elapsed = req.get("days_elapsed")
        cycle_days = req.get("billing_cycle_days") or profile_data.get("billing_cycle_days") or 30

    if projected_units is None or units_used is None:
        return None

    return {
        "pk": pk,
        "raw_id": str(profile_item.get("raw_household_id") or _raw_household_id(pk)),
        "tariff_id": tariff_id,
        "billing_cycle_id": _derive_billing_cycle_id(req, profile_data),
        "sanctioned_kw": float(req.get("sanctioned_kw") or profile_data.get("sanctioned_kw") or 2.0),
        "flat_rate_override": req.get("flat_rate_override") or profile_data.get("flat_rate_override"),
        "budget_cap_units": req.get("budget_cap_units") or profile_data.get("budget_cap_units"),
        "units_used_so_far": float(units_used),
        "projected_units": float(projected_units),
        "days_elapsed": int(days_elapsed or 1),
        "cycle_days": int(cycle_days),
        "heater_watts": int(req.get("heater_watts") or 1500),
        "connection_phase": req.get("connection_phase") or profile_data.get("connection_phase"),
        "fac_per_unit": req.get("fac_per_unit") if req.get("fac_per_unit") is not None else profile_data.get("fac_per_unit"),
    }


def _format_sns_notification(
    masked_id: str,
    billing_cycle_id: str,
    risk: dict[str, Any],
    remaining_days: int,
    heater_watts: int,
) -> tuple[str, str]:
    threshold = int(round(risk["next_threshold_units"]))
    excess = risk["excess_units"]
    proj_units = risk["projected_units"]
    used_units = risk["units_used_so_far"]
    proj_bill = risk["projected_bill_inr"]
    thresh_bill = risk["bill_at_threshold_inr"]
    impact = risk["bill_impact_inr"]

    daily_kwh_cut = round(excess / max(1, remaining_days), 2)
    heater_kw = max(0.5, heater_watts / 1000.0)
    mins_cut = int(round((daily_kwh_cut / heater_kw) * 60))

    subject = f"BijliGuard Alert: Projected to Cross {threshold}u Threshold"
    message = (
        f"BijliGuard Tariff Cliff Watchdog ({masked_id})\n"
        f"Tariff: {risk['tariff_name']} | Cycle: {billing_cycle_id}\n"
        f"Status: Projected to cross {threshold} units (not yet crossed; currently at {used_units}u).\n"
        f"Projected Monthly Consumption: {proj_units} units (+{excess}u over {threshold}u threshold).\n"
        f"Estimated Bill Impact: ₹{proj_bill:.2f} projected vs ₹{thresh_bill:.2f} at {threshold}u (+₹{impact:.2f}).\n"
        f"Recommended Action: Trim ~{daily_kwh_cut} kWh/day (~{mins_cut} mins/day on a {heater_watts}W heater) "
        f"over the remaining {max(1, remaining_days)} day(s) to stay under {threshold} units."
    )
    return subject[:100], message


def check_all_households(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Scan household PROFILE records, evaluate slab threshold crossings, and send deduped SNS alerts."""
    table_name = (os.getenv("HOUSEHOLDS_TABLE") or "").strip()
    topic_arn = (os.getenv("ALERTS_TOPIC_ARN") or "").strip()
    missing = [name for name, val in (("HOUSEHOLDS_TABLE", table_name), ("ALERTS_TOPIC_ARN", topic_arn)) if not val]
    if missing:
        raise RuntimeError(f"Missing required environment variable(s) for watchdog: {', '.join(missing)}")

    region = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "ap-south-1"))
    dynamodb = boto3.resource("dynamodb", region_name=region)
    sns = boto3.client("sns", region_name=region)
    table = dynamodb.Table(table_name)

    items: list[dict[str, Any]] = []
    scan_kwargs: dict[str, Any] = {}
    try:
        while True:
            resp = table.scan(**scan_kwargs)
            items.extend(resp.get("Items", []))
            last_key = resp.get("LastEvaluatedKey")
            if not last_key:
                break
            scan_kwargs["ExclusiveStartKey"] = last_key
    except (ClientError, BotoCoreError) as exc:
        raise RuntimeError(f"Watchdog DynamoDB scan failed on '{table_name}': {exc}") from exc

    profile_items = [it for it in items if it.get("record_key", "PROFILE") == "PROFILE"]
    scanned_profiles = len(profile_items)
    notified = 0
    skipped = 0
    errors: list[str] = []

    for profile_item in profile_items:
        raw_id_for_mask = str(profile_item.get("raw_household_id") or _raw_household_id(str(profile_item.get("household_id", "unknown"))))
        masked_id = _mask_household_id(raw_id_for_mask)

        try:
            state = _extract_household_state(table, profile_item)
            if state is None:
                skipped += 1
                logger.info("Watchdog skipped %s: missing reading or analysis", masked_id)
                continue

            risk = evaluate_tariff_cliff_risk(
                tariff_id=state["tariff_id"],
                units_used_so_far=state["units_used_so_far"],
                projected_units=state["projected_units"],
                sanctioned_kw=state["sanctioned_kw"],
                flat_rate_override=state["flat_rate_override"],
                budget_cap_units=state["budget_cap_units"],
                billing_cycle_days=state["cycle_days"],
                connection_phase=state.get("connection_phase"),
                fac_per_unit=state.get("fac_per_unit"),
            )
            if not risk.get("should_alert"):
                skipped += 1
                logger.info("Watchdog skipped %s: %s", masked_id, risk.get("reason"))
                continue

            threshold = float(risk["next_threshold_units"])
            fingerprint = _build_alert_fingerprint(
                raw_household_id=state["raw_id"],
                billing_cycle_id=state["billing_cycle_id"],
                tariff_id=str(state["tariff_id"]),
                threshold_units=threshold,
            )
            alert_sk = f"ALERT#{fingerprint}"
            pk = _household_pk(state["raw_id"])
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

            # Acquire atomic conditional lock so concurrent or repeated runs cannot double-alert
            try:
                table.put_item(
                    Item={
                        "household_id": pk,
                        "record_key": alert_sk,
                        "record_type": "ALERT",
                        "alert_fingerprint": fingerprint,
                        "billing_cycle_id": state["billing_cycle_id"],
                        "tariff_id": str(state["tariff_id"]),
                        "threshold_units": Decimal(str(threshold)),
                        "status": "PENDING",
                        "updated_at": now_iso,
                    },
                    ConditionExpression="attribute_not_exists(record_key) OR #st = :failed",
                    ExpressionAttributeNames={"#st": "status"},
                    ExpressionAttributeValues={":failed": "FAILED"},
                )
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                    skipped += 1
                    logger.info("Watchdog skipped duplicate/locked alert for %s (%s)", masked_id, alert_sk)
                    continue
                raise

            remaining_days = max(1, state["cycle_days"] - state["days_elapsed"])
            subject, message = _format_sns_notification(
                masked_id=masked_id,
                billing_cycle_id=state["billing_cycle_id"],
                risk=risk,
                remaining_days=remaining_days,
                heater_watts=state["heater_watts"],
            )

            try:
                pub_resp = sns.publish(TopicArn=topic_arn, Subject=subject, Message=message)
                msg_id = pub_resp.get("MessageId", "")
                table.put_item(
                    Item={
                        "household_id": pk,
                        "record_key": alert_sk,
                        "record_type": "ALERT",
                        "alert_fingerprint": fingerprint,
                        "billing_cycle_id": state["billing_cycle_id"],
                        "tariff_id": str(state["tariff_id"]),
                        "threshold_units": Decimal(str(threshold)),
                        "status": "SENT",
                        "sns_message_id": msg_id,
                        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                    }
                )
                notified += 1
                logger.info("Watchdog alerted %s for %su threshold (MessageId=%s)", masked_id, int(threshold), msg_id)
            except (ClientError, BotoCoreError) as sns_exc:
                err_detail = f"{masked_id}: SNS publish failed ({sns_exc})"
                errors.append(err_detail)
                logger.error("Watchdog SNS failure for %s", masked_id)
                try:
                    table.put_item(
                        Item={
                            "household_id": pk,
                            "record_key": alert_sk,
                            "record_type": "ALERT",
                            "alert_fingerprint": fingerprint,
                            "billing_cycle_id": state["billing_cycle_id"],
                            "tariff_id": str(state["tariff_id"]),
                            "threshold_units": Decimal(str(threshold)),
                            "status": "FAILED",
                            "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                        }
                    )
                except (ClientError, BotoCoreError):
                    pass
        except Exception as exc:
            errors.append(f"{masked_id}: {exc}")
            logger.error("Watchdog error processing %s: %s", masked_id, type(exc).__name__)

    return {
        "scanned": scanned_profiles,
        "notified": notified,
        "skipped": skipped,
        "errors": errors,
    }
