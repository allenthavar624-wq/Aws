"""AWS SDK (boto3) integration layer supporting Live AWS and local Moto emulation."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import BotoCoreError, ClientError
from PIL import Image, ImageDraw, ImageFont

BILLS_BUCKET = os.getenv("BILLS_BUCKET", "bijliguard-bills-winterhacks")
HOUSEHOLDS_TABLE = os.getenv("HOUSEHOLDS_TABLE", "bijliguard-households")
ALERTS_TOPIC_NAME = os.getenv("ALERTS_TOPIC_NAME", "bijliguard-slab-alerts")
AWS_REGION = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "ap-south-1"))


class AWSServiceError(RuntimeError):
    """Raised when live AWS configuration or an AWS SDK operation fails."""

    def __init__(self, message: str, status_code: int = 503) -> None:
        super().__init__(message)
        self.status_code = status_code


class InvalidPaginationTokenError(ValueError):
    """Raised when a client supplies a malformed or mismatched pagination token."""


def _household_pk(household_id: str) -> str:
    clean = household_id.strip()
    return clean if clean.startswith("HOUSEHOLD#") else f"HOUSEHOLD#{clean}"


def _raw_household_id(pk: str) -> str:
    return pk[len("HOUSEHOLD#") :] if pk.startswith("HOUSEHOLD#") else pk


def _to_dynamo_value(obj: Any) -> Any:
    """Recursively convert Python floats into Decimals for DynamoDB compatibility."""
    if isinstance(obj, float):
        return Decimal(str(obj))
    if isinstance(obj, dict):
        return {k: _to_dynamo_value(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_to_dynamo_value(v) for v in obj]
    return obj


def _from_dynamo_value(obj: Any) -> Any:
    """Recursively convert DynamoDB Decimals back into Python floats/ints."""
    if isinstance(obj, Decimal):
        return int(obj) if obj == int(obj) else float(obj)
    if isinstance(obj, dict):
        return {k: _from_dynamo_value(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_dynamo_value(v) for v in obj]
    return obj


def _encode_next_token(last_evaluated_key: dict[str, Any] | None) -> str | None:
    if not last_evaluated_key:
        return None
    raw = json.dumps(last_evaluated_key, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def _decode_next_token(token: str, expected_pk: str) -> dict[str, str]:
    try:
        padded = token + "=" * (-len(token) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        obj = json.loads(decoded)
    except Exception as exc:
        raise InvalidPaginationTokenError("Invalid pagination token format.") from exc

    if not isinstance(obj, dict):
        raise InvalidPaginationTokenError("Invalid pagination token payload.")
    if set(obj.keys()) != {"household_id", "record_key"}:
        raise InvalidPaginationTokenError("Pagination token keys do not match table key schema.")
    if obj.get("household_id") != expected_pk or not str(obj.get("record_key", "")).startswith("READING#"):
        raise InvalidPaginationTokenError("Pagination token does not belong to this household's readings.")
    return {"household_id": str(obj["household_id"]), "record_key": str(obj["record_key"])}


class AWSContext:
    """Manages S3, DynamoDB, SNS, EventBridge, and Textract via boto3."""

    def __init__(self) -> None:
        is_lambda = bool(os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("AWS_EXECUTION_ENV"))
        has_live_creds = bool(os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"))
        aws_mode_env = os.getenv("AWS_MODE", "").strip().lower()
        self._invalid_aws_mode: str | None = None
        if aws_mode_env and aws_mode_env not in ("local", "moto", "live", "auto"):
            self._invalid_aws_mode = aws_mode_env

        if os.getenv("BIJLIGUARD_FORCE_LOCAL", "0") == "1" or aws_mode_env in ("local", "moto"):
            self.live_mode = False
        elif aws_mode_env == "live":
            self.live_mode = True
        else:
            self.live_mode = has_live_creds or is_lambda

        self.region = os.getenv("AWS_REGION", os.getenv("AWS_DEFAULT_REGION", "ap-south-1"))

        if self.live_mode:
            self.bills_bucket = (os.getenv("BILLS_BUCKET") or "").strip()
            self.households_table = (os.getenv("HOUSEHOLDS_TABLE") or "").strip()
            self.topic_arn = (os.getenv("ALERTS_TOPIC_ARN") or "").strip()
            self.topic_name = (os.getenv("ALERTS_TOPIC_NAME") or "").strip()
        else:
            self.bills_bucket = (os.getenv("BILLS_BUCKET") or "bijliguard-bills-winterhacks").strip()
            self.households_table = (os.getenv("HOUSEHOLDS_TABLE") or "bijliguard-households").strip()
            self.topic_arn = (os.getenv("ALERTS_TOPIC_ARN") or "").strip()
            self.topic_name = (os.getenv("ALERTS_TOPIC_NAME") or "bijliguard-slab-alerts").strip()

        self._mock = None
        self._initialized = False
        self.s3 = None
        self.dynamodb = None
        self.sns = None
        self.events = None
        self.textract = None
        self.activity_log: list[dict[str, str]] = []
        self._last_ts_by_household: dict[str, str] = {}

    def missing_live_env_vars(self) -> list[str]:
        """Return names of required resource env vars missing in live AWS mode."""
        if not self.live_mode:
            return []
        missing: list[str] = []
        if not self.bills_bucket:
            missing.append("BILLS_BUCKET")
        if not self.households_table:
            missing.append("HOUSEHOLDS_TABLE")
        if not self.topic_arn:
            missing.append("ALERTS_TOPIC_ARN")
        return missing

    def ensure_ready(self) -> None:
        """Lazily initialize AWS clients (or Moto local resources) on first use."""
        if self._invalid_aws_mode:
            raise AWSServiceError(
                f"Invalid AWS_MODE='{self._invalid_aws_mode}'. Expected 'local', 'live', or 'auto'.",
                status_code=500,
            )
        if self._initialized:
            return

        if not self.live_mode:
            try:
                from moto import mock_aws
            except ImportError as exc:
                raise AWSServiceError(
                    "Local AWS mock mode requires the 'moto' package to be installed.",
                    status_code=500,
                ) from exc
            self._mock = mock_aws()
            self._mock.start()

        self.s3 = boto3.client("s3", region_name=self.region)
        self.dynamodb = boto3.resource("dynamodb", region_name=self.region)
        self.sns = boto3.client("sns", region_name=self.region)
        self.events = None if self.live_mode else boto3.client("events", region_name=self.region)
        self.textract = boto3.client("textract", region_name=self.region) if self.live_mode else None

        if not self.live_mode:
            self._bootstrap_local_moto_resources()

        self._initialized = True

    def log_event(self, service: str, operation: str, detail: str) -> None:
        """Record an AWS SDK call for live architecture telemetry."""
        self.activity_log.insert(
            0,
            {
                "timestamp": datetime.now(timezone.utc).strftime("%H:%M:%S UTC"),
                "service": service,
                "operation": operation,
                "detail": detail,
                "mode": "Live AWS" if self.live_mode else "Local AWS (boto3 + Moto)",
            },
        )
        self.activity_log = self.activity_log[:40]

    def _bootstrap_local_moto_resources(self) -> None:
        """Create local Moto-backed resources; never executed in live AWS mode."""
        if self.live_mode:
            return

        try:
            self.s3.head_bucket(Bucket=self.bills_bucket)
        except Exception:
            if self.region == "us-east-1":
                self.s3.create_bucket(Bucket=self.bills_bucket)
            else:
                self.s3.create_bucket(
                    Bucket=self.bills_bucket,
                    CreateBucketConfiguration={"LocationConstraint": self.region},
                )
            self.log_event("Amazon S3", "CreateBucket", f"Initialized bucket '{self.bills_bucket}'")

        existing_tables = self.dynamodb.meta.client.list_tables().get("TableNames", [])
        if self.households_table not in existing_tables:
            table = self.dynamodb.create_table(
                TableName=self.households_table,
                KeySchema=[
                    {"AttributeName": "household_id", "KeyType": "HASH"},
                    {"AttributeName": "record_key", "KeyType": "RANGE"},
                ],
                AttributeDefinitions=[
                    {"AttributeName": "household_id", "AttributeType": "S"},
                    {"AttributeName": "record_key", "AttributeType": "S"},
                ],
                BillingMode="PAY_PER_REQUEST",
            )
            table.wait_until_exists()
            self.log_event("Amazon DynamoDB", "CreateTable", f"Initialized table '{self.households_table}'")

        if not self.topic_arn:
            topic = self.sns.create_topic(Name=self.topic_name)
            self.topic_arn = topic["TopicArn"]
            self.log_event("Amazon SNS", "CreateTopic", f"Initialized topic '{self.topic_name}'")

        if self.events is not None:
            self.events.put_rule(
                Name="BijliGuardDailyColdWaveWatchdog",
                ScheduleExpression="rate(1 day)",
                State="ENABLED",
                Description="Daily Open-Meteo cold wave vs slab cliff monitor",
            )
            self.log_event("Amazon EventBridge", "PutRule", "Enabled daily cold-wave watchdog rule")

    def _raise_boto_error(self, service: str, operation: str, exc: Exception) -> None:
        """Log and convert botocore ClientError/BotoCoreError into AWSServiceError without Moto fallback."""
        if isinstance(exc, ClientError):
            err = exc.response.get("Error", {})
            code = err.get("Code", "ClientError")
            msg = err.get("Message", str(exc))
            status = (
                403
                if "AccessDenied" in code
                else (400 if "ValidationException" in code else (404 if "NotFound" in code or "NoSuch" in code else 502))
            )
            full_msg = f"{service} {operation} failed ({code}): {msg}"
        else:
            status = 503
            full_msg = f"{service} {operation} failed: {exc}"
        self.log_event(service, f"{operation}Error", full_msg)
        raise AWSServiceError(full_msg, status_code=status) from exc

    def _require_dynamo_table(self) -> Any:
        self.ensure_ready()
        if not self.households_table:
            msg = "Missing required environment variable in live AWS mode: HOUSEHOLDS_TABLE"
            self.log_event("Amazon DynamoDB", "ConfigError", msg)
            raise AWSServiceError(msg, status_code=500)
        return self.dynamodb.Table(self.households_table)

    def _next_utc_timestamp(self, pk: str, latest_existing_ts: str | None = None) -> str:
        """Return a strictly increasing UTC ISO-8601 timestamp string for sort-key uniqueness."""
        now_dt = datetime.now(timezone.utc)
        floor_ts = max(
            [t for t in (self._last_ts_by_household.get(pk), latest_existing_ts) if t],
            default=None,
        )
        if floor_ts:
            try:
                floor_dt = datetime.fromisoformat(floor_ts.replace("Z", "+00:00"))
                if now_dt <= floor_dt:
                    now_dt = floor_dt + timedelta(microseconds=1)
            except ValueError:
                pass
        ts = now_dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        self._last_ts_by_household[pk] = ts
        return ts

    def upload_bill_to_s3(self, filename: str, content: bytes, content_type: str = "image/png") -> str:
        """Store uploaded electricity bill or meter photo in Amazon S3."""
        self.ensure_ready()
        if not self.bills_bucket:
            msg = "Missing required environment variable in live AWS mode: BILLS_BUCKET"
            self.log_event("Amazon S3", "ConfigError", msg)
            raise AWSServiceError(msg, status_code=500)

        key = f"bills/{uuid.uuid4().hex[:10]}_{filename}"
        try:
            self.s3.put_object(Bucket=self.bills_bucket, Key=key, Body=content, ContentType=content_type)
        except (ClientError, BotoCoreError) as exc:
            self._raise_boto_error("Amazon S3", "PutObject", exc)

        self.log_event("Amazon S3", "PutObject", f"s3://{self.bills_bucket}/{key} ({len(content)} bytes)")
        return key

    def parse_bill_bytes(self, s3_key: str, content: bytes, filename: str) -> dict[str, Any]:
        """Extract key billing numbers using Amazon Textract (live images) or structured text parser."""
        self.ensure_ready()
        is_text_file = filename.lower().endswith((".txt", ".csv", ".json"))
        raw_text = ""

        if is_text_file:
            raw_text = content.decode("utf-8", errors="ignore")
            engine = "Structured Text Bill Parser"
        elif self.live_mode and self.textract is not None:
            if not self.bills_bucket:
                raise AWSServiceError("Missing required environment variable in live AWS mode: BILLS_BUCKET", status_code=500)
            try:
                resp = self.textract.detect_document_text(
                    Document={"S3Object": {"Bucket": self.bills_bucket, "Name": s3_key}}
                )
                lines = [b["Text"] for b in resp.get("Blocks", []) if b.get("BlockType") == "LINE"]
                raw_text = "\n".join(lines)
                engine = "Amazon Textract (DetectDocumentText)"
                self.log_event("Amazon Textract", "DetectDocumentText", f"Extracted {len(lines)} lines from {s3_key}")
            except (ClientError, BotoCoreError) as exc:
                self._raise_boto_error("Amazon Textract", "DetectDocumentText", exc)
        else:
            engine = "Local Fallback (Image OCR requires Live Amazon Textract)"

        extracted = _extract_fields_from_text(raw_text, filename)
        extracted["ocr_engine"] = engine
        extracted["s3_key"] = s3_key
        return extracted

    def save_household(self, household_id: str, payload: dict[str, Any]) -> None:
        """Persist or update the household PROFILE item without overwriting historical readings."""
        table = self._require_dynamo_table()
        pk = _household_pk(household_id)
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        # Merge with existing profile so analysis updates do not erase uploaded bill profile fields
        existing_profile: dict[str, Any] = {}
        try:
            resp = table.get_item(Key={"household_id": pk, "record_key": "PROFILE"})
            if resp.get("Item"):
                existing_profile = _from_dynamo_value(resp["Item"].get("profile") or json.loads(resp["Item"].get("payload_json", "{}")))
        except (ClientError, BotoCoreError) as exc:
            self._raise_boto_error("Amazon DynamoDB", "GetItem", exc)

        merged_profile = {**existing_profile, **payload}
        item = {
            "household_id": pk,
            "record_key": "PROFILE",
            "record_type": "PROFILE",
            "raw_household_id": _raw_household_id(pk),
            "updated_at": now_iso,
            "profile": _to_dynamo_value(merged_profile),
            "payload_json": json.dumps(merged_profile),
        }
        try:
            table.put_item(Item=item)
        except (ClientError, BotoCoreError) as exc:
            self._raise_boto_error("Amazon DynamoDB", "PutItem", exc)
        self.log_event("Amazon DynamoDB", "PutItem", f"Saved household profile '{_raw_household_id(pk)}'")

    def get_household(self, household_id: str) -> dict[str, Any] | None:
        """Retrieve a household PROFILE record from Amazon DynamoDB."""
        table = self._require_dynamo_table()
        pk = _household_pk(household_id)
        try:
            resp = table.get_item(Key={"household_id": pk, "record_key": "PROFILE"})
        except (ClientError, BotoCoreError) as exc:
            self._raise_boto_error("Amazon DynamoDB", "GetItem", exc)

        item = resp.get("Item")
        if not item:
            return None
        self.log_event("Amazon DynamoDB", "GetItem", f"Loaded household profile '{_raw_household_id(pk)}'")
        if "profile" in item:
            return _from_dynamo_value(item["profile"])
        return json.loads(item["payload_json"])

    def record_reading_and_analysis(
        self,
        household_id: str,
        request_data: dict[str, Any],
        projection: dict[str, Any],
        weather: dict[str, Any],
    ) -> dict[str, Any]:
        """Preserve PROFILE and append non-duplicate READING# and ANALYSIS# historical records."""
        table = self._require_dynamo_table()
        pk = _household_pk(household_id)
        raw_id = _raw_household_id(pk)

        current_reading = float(request_data["current_meter_reading"])
        last_closing = float(request_data["last_bill_closing_reading"])
        units_since_closing = round(current_reading - last_closing, 2)

        # Fingerprint core meter/cycle/tariff fields so accidental repeats or What-If slider drags do not spam duplicates
        fingerprint_payload = {
            "household_id": raw_id,
            "tariff_id": request_data.get("tariff_id"),
            "household_mode": request_data.get("household_mode"),
            "sanctioned_kw": request_data.get("sanctioned_kw"),
            "last_bill_closing_reading": last_closing,
            "last_month_units": request_data.get("last_month_units"),
            "current_meter_reading": current_reading,
            "days_elapsed": request_data.get("days_elapsed"),
            "billing_cycle_days": request_data.get("billing_cycle_days"),
            "away_days": request_data.get("away_days"),
            "flat_rate_override": request_data.get("flat_rate_override"),
            "budget_cap_units": request_data.get("budget_cap_units"),
        }
        fingerprint = hashlib.sha256(
            json.dumps(fingerprint_payload, sort_keys=True).encode("utf-8")
        ).hexdigest()[:24]

        # Inspect latest saved READING# item to detect consecutive duplicates & compute delta since previous reading
        latest_reading_item: dict[str, Any] | None = None
        try:
            q_resp = table.query(
                KeyConditionExpression=Key("household_id").eq(pk) & Key("record_key").begins_with("READING#"),
                ScanIndexForward=False,
                Limit=1,
            )
            items = q_resp.get("Items", [])
            if items:
                latest_reading_item = items[0]
        except (ClientError, BotoCoreError) as exc:
            self._raise_boto_error("Amazon DynamoDB", "Query", exc)

        projected_units = float(projection["projected_bill"]["units"])
        projected_bill_inr = float(projection["projected_bill"]["total_inr"])
        analysis_summary = {
            "actual_daily_kwh": projection["actual_daily_kwh"],
            "baseline_daily_kwh": projection["baseline_daily_kwh"],
            "extra_winter_daily_kwh": projection["extra_winter_daily_kwh"],
            "cliff_limit_units": projection["cliff_limit_units"],
            "cliff_day_projected": projection["cliff_day_projected"],
            "projected_units": projected_units,
            "projected_bill_inr": projected_bill_inr,
            "optimized_units": float(projection["optimized_bill"]["units"]),
            "optimized_bill_inr": float(projection["optimized_bill"]["total_inr"]),
            "potential_savings_inr": float(projection["potential_savings_inr"]),
            "weather_source": weather.get("source"),
            "weather_city": weather.get("city"),
            "cold_wave_alert": weather.get("cold_wave_alert"),
        }

        if latest_reading_item and latest_reading_item.get("submission_fingerprint") == fingerprint:
            reading_sk = str(latest_reading_item["record_key"])
            analysis_sk = str(latest_reading_item.get("analysis_record_key") or reading_sk.replace("READING#", "ANALYSIS#", 1))
            ts = str(latest_reading_item["timestamp"])
            self.save_household(
                raw_id,
                {
                    "request": request_data,
                    "units_used_so_far": units_since_closing,
                    "projected_bill_inr": projected_bill_inr,
                    "latest_reading": current_reading,
                    "latest_reading_at": ts,
                    "latest_analysis": analysis_summary,
                },
            )
            self.log_event("Amazon DynamoDB", "Deduplicate", f"Skipped duplicate reading {current_reading:g} kWh for '{raw_id}'")
            return {
                "persistence_status": "deduplicated",
                "reading_record_key": reading_sk,
                "analysis_record_key": analysis_sk,
                "timestamp": ts,
                "duplicate_skipped": True,
            }

        prev_reading_val = (
            float(_from_dynamo_value(latest_reading_item["meter_reading"]))
            if latest_reading_item and "meter_reading" in latest_reading_item
            else None
        )
        units_consumed = (
            round(max(0.0, current_reading - prev_reading_val), 2)
            if prev_reading_val is not None
            else units_since_closing
        )

        ts = self._next_utc_timestamp(pk, str(latest_reading_item["timestamp"]) if latest_reading_item else None)
        reading_sk = f"READING#{ts}"
        analysis_sk = f"ANALYSIS#{ts}"

        reading_item = {
            "household_id": pk,
            "record_key": reading_sk,
            "record_type": "READING",
            "raw_household_id": raw_id,
            "timestamp": ts,
            "submission_fingerprint": fingerprint,
            "meter_reading": _to_dynamo_value(current_reading),
            "previous_meter_reading": _to_dynamo_value(prev_reading_val if prev_reading_val is not None else last_closing),
            "last_bill_closing_reading": _to_dynamo_value(last_closing),
            "units_consumed": _to_dynamo_value(units_consumed),
            "units_since_closing": _to_dynamo_value(units_since_closing),
            "billing_cycle_days": int(request_data["billing_cycle_days"]),
            "days_elapsed": int(request_data["days_elapsed"]),
            "tariff_id": str(request_data["tariff_id"]),
            "projected_units": _to_dynamo_value(projected_units),
            "projected_bill_inr": _to_dynamo_value(projected_bill_inr),
            "analysis_record_key": analysis_sk,
            "analysis": _to_dynamo_value(analysis_summary),
        }

        analysis_item = {
            "household_id": pk,
            "record_key": analysis_sk,
            "record_type": "ANALYSIS",
            "raw_household_id": raw_id,
            "timestamp": ts,
            "reading_record_key": reading_sk,
            "tariff_id": str(request_data["tariff_id"]),
            "request": _to_dynamo_value(request_data),
            "analysis": _to_dynamo_value(analysis_summary),
        }

        try:
            table.put_item(Item=reading_item)
            table.put_item(Item=analysis_item)
        except (ClientError, BotoCoreError) as exc:
            self._raise_boto_error("Amazon DynamoDB", "PutItem", exc)

        # Update household PROFILE while preserving prior bill/profile metadata
        self.save_household(
            raw_id,
            {
                "tariff_id": request_data.get("tariff_id"),
                "household_mode": request_data.get("household_mode"),
                "sanctioned_kw": request_data.get("sanctioned_kw"),
                "last_bill_closing_reading": last_closing,
                "last_month_units": request_data.get("last_month_units"),
                "billing_cycle_days": request_data.get("billing_cycle_days"),
                "request": request_data,
                "units_used_so_far": units_since_closing,
                "projected_bill_inr": projected_bill_inr,
                "latest_reading": current_reading,
                "latest_reading_at": ts,
                "latest_analysis": analysis_summary,
            },
        )
        self.log_event("Amazon DynamoDB", "PutItem", f"Saved {reading_sk} & {analysis_sk} for '{raw_id}'")
        return {
            "persistence_status": "saved",
            "reading_record_key": reading_sk,
            "analysis_record_key": analysis_sk,
            "timestamp": ts,
            "duplicate_skipped": False,
        }

    def get_household_history(
        self,
        household_id: str,
        limit: int = 20,
        next_token: str | None = None,
        newest_first: bool = False,
    ) -> dict[str, Any]:
        """Query historical READING# items for a household in chronological or reverse order."""
        table = self._require_dynamo_table()
        pk = _household_pk(household_id)
        raw_id = _raw_household_id(pk)

        exclusive_start_key = _decode_next_token(next_token, pk) if next_token else None

        query_kwargs: dict[str, Any] = {
            "KeyConditionExpression": Key("household_id").eq(pk) & Key("record_key").begins_with("READING#"),
            "ScanIndexForward": not newest_first,
            "Limit": limit,
        }
        if exclusive_start_key:
            query_kwargs["ExclusiveStartKey"] = exclusive_start_key

        try:
            resp = table.query(**query_kwargs)
        except (ClientError, BotoCoreError) as exc:
            self._raise_boto_error("Amazon DynamoDB", "Query", exc)

        items = []
        for raw_item in resp.get("Items", []):
            item = _from_dynamo_value(raw_item)
            items.append(
                {
                    "record_key": item["record_key"],
                    "timestamp": item["timestamp"],
                    "household_id": raw_id,
                    "meter_reading": item["meter_reading"],
                    "previous_meter_reading": item.get("previous_meter_reading"),
                    "last_bill_closing_reading": item.get("last_bill_closing_reading"),
                    "units_consumed": item["units_consumed"],
                    "units_since_closing": item.get("units_since_closing"),
                    "billing_cycle_days": item.get("billing_cycle_days"),
                    "days_elapsed": item.get("days_elapsed"),
                    "tariff_id": item.get("tariff_id"),
                    "projected_units": item.get("projected_units"),
                    "projected_bill_inr": item.get("projected_bill_inr"),
                    "analysis_record_key": item.get("analysis_record_key"),
                    "analysis": item.get("analysis"),
                }
            )

        out_token = _encode_next_token(resp.get("LastEvaluatedKey"))
        self.log_event(
            "Amazon DynamoDB",
            "Query",
            f"Fetched {len(items)} reading(s) for '{raw_id}' ({'newest_first' if newest_first else 'chronological'})",
        )
        return {
            "household_id": raw_id,
            "order": "newest_first" if newest_first else "chronological",
            "count": len(items),
            "items": items,
            "next_token": out_token,
            "has_more": out_token is not None,
        }

    def publish_slab_alert(self, subject: str, message: str, contact: str | None = None) -> dict[str, Any]:
        """Publish a proactive slab-jump alert to Amazon SNS."""
        self.ensure_ready()
        if not self.topic_arn:
            msg = "Missing required environment variable in live AWS mode: ALERTS_TOPIC_ARN"
            self.log_event("Amazon SNS", "ConfigError", msg)
            raise AWSServiceError(msg, status_code=500)

        subscription_status = "not_requested"
        subscription_warning: str | None = None
        if contact and "@" in contact:
            try:
                sub_resp = self.sns.subscribe(TopicArn=self.topic_arn, Protocol="email", Endpoint=contact)
                sub_arn = sub_resp.get("SubscriptionArn", "pending confirmation")
                subscription_status = "pending_confirmation" if sub_arn == "pending confirmation" else "subscribed"
                self.log_event("Amazon SNS", "Subscribe", f"Subscribed {contact} ({subscription_status})")
            except (ClientError, BotoCoreError) as exc:
                subscription_status = "error"
                if isinstance(exc, ClientError):
                    err = exc.response.get("Error", {})
                    subscription_warning = f"SNS Subscribe failed ({err.get('Code', 'ClientError')}): {err.get('Message', str(exc))}"
                else:
                    subscription_warning = f"SNS Subscribe failed: {exc}"
                self.log_event("Amazon SNS", "SubscribeError", subscription_warning)

        try:
            resp = self.sns.publish(TopicArn=self.topic_arn, Subject=subject[:100], Message=message)
        except (ClientError, BotoCoreError) as exc:
            self._raise_boto_error("Amazon SNS", "Publish", exc)

        msg_id = resp.get("MessageId", "local-msg")
        self.log_event("Amazon SNS", "Publish", f"Sent '{subject}' (MessageId: {msg_id[:12]}...)")
        return {
            "message_id": msg_id,
            "topic_arn": self.topic_arn,
            "subject": subject,
            "message": message,
            "subscription_status": subscription_status,
            "subscription_warning": subscription_warning,
        }


def _extract_fields_from_text(raw_text: str, filename: str) -> dict[str, Any]:
    """Parse Indian bill fields cleanly from Textract lines or text uploads."""
    lower = raw_text.lower()
    tariff_id: str | None = None
    if any(tok in lower for tok in ("bses", "tpddl", "delhi", "brpl", "bypl")):
        tariff_id = "DELHI_BSES"
    elif any(tok in lower for tok in ("uppcl", "pvvnl", "noida", "lucknow", "uttar pradesh")):
        tariff_id = "UP_UPPCL"
    elif any(tok in lower for tok in ("pspcl", "punjab", "chandigarh", "ludhiana")):
        tariff_id = "PUNJAB_PSPCL"
    elif any(tok in lower for tok in ("msedcl", "maharashtra", "mahavitaran", "pune", "nagpur")):
        tariff_id = "MAHA_MSEDCL"
    elif any(tok in lower for tok in ("submeter", "sub-meter", "pg ", "paying guest")):
        tariff_id = "PG_SUBMETER"

    discom_detected = tariff_id is not None

    prev_match = re.search(r"(?:prev(?:ious)?\s*reading|prev\.?)\s*[:\-]?\s*(\d{4,6})", lower)
    curr_match = re.search(r"(?:curr(?:ent)?\s*reading|closing\s*reading)\s*[:\-]?\s*(\d{4,6})", lower)
    units_match = re.search(r"(?:units\s*consumed|total\s*units|billed\s*units)\s*[:\-]?\s*(\d{2,4})", lower)
    load_match = re.search(r"(?:sanctioned\s*load|load)\s*[:\-]?\s*(\d+(?:\.\d+)?)\s*kw", lower)

    prev_reading = int(prev_match.group(1)) if prev_match else 14210
    curr_reading = int(curr_match.group(1)) if curr_match else 14380
    units = int(units_match.group(1)) if units_match else max(50, curr_reading - prev_reading)
    sanctioned_kw = float(load_match.group(1)) if load_match else 2.0

    return {
        "filename": filename,
        "tariff_id": tariff_id,
        "discom_detected": discom_detected,
        "prev_bill_reading": prev_reading,
        "last_bill_closing_reading": curr_reading,
        "last_month_units": units,
        "sanctioned_kw": sanctioned_kw,
        "billing_cycle_days": 30,
        "raw_lines_detected": len([l for l in raw_text.splitlines() if l.strip()]),
    }


def generate_sample_bill_png(title: str, discom: str, lines: list[str]) -> bytes:
    """Create a realistic sample Indian electricity bill image stored in S3."""
    img = Image.new("RGB", (760, 480), color=(248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([(0, 0), (760, 72)], fill=(15, 23, 42))
    font = ImageFont.load_default()
    draw.text((24, 18), f"{discom} - MONTHLY ELECTRICITY BILL", fill=(255, 255, 255), font=font)
    draw.text((24, 42), title, fill=(148, 163, 184), font=font)

    y = 96
    for line in lines:
        draw.text((28, y), line, fill=(30, 41, 59), font=font)
        y += 28

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
