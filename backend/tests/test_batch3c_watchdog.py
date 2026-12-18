"""Comprehensive tests for Batch 3C EventBridge watchdog & tariff cliff alert reliability."""

from __future__ import annotations

import json
import sys
import uuid
from decimal import Decimal
from unittest.mock import MagicMock

import boto3
import pytest
from botocore.exceptions import ClientError
from moto import mock_aws

import watchdog_handler


def _setup_moto_env(monkeypatch, table_name: str | None = None, region="ap-south-1"):
    table_name = table_name or f"bijliguard-watchdog-{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("HOUSEHOLDS_TABLE", table_name)
    monkeypatch.setenv("AWS_REGION", region)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")

    ddb = boto3.resource("dynamodb", region_name=region)
    table = ddb.create_table(
        TableName=table_name,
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

    sns = boto3.client("sns", region_name=region)
    topic_arn = sns.create_topic(Name="bijliguard-watchdog-alerts")["TopicArn"]
    monkeypatch.setenv("ALERTS_TOPIC_ARN", topic_arn)
    return table, sns, topic_arn


def _seed_household(
    table,
    raw_id: str,
    tariff_id: str | None,
    units_used_so_far: float | None,
    projected_units: float | None,
    last_closing: float = 14380.0,
    last_month_units: float = 155.0,
    days_elapsed: int = 14,
    cycle_days: int = 30,
    sanctioned_kw: float = 3.0,
    billing_cycle_id: str | None = None,
    with_reading_record: bool = True,
) -> None:
    pk = f"HOUSEHOLD#{raw_id}"
    req = {
        "tariff_id": tariff_id,
        "sanctioned_kw": sanctioned_kw,
        "last_bill_closing_reading": last_closing,
        "last_month_units": last_month_units,
        "days_elapsed": days_elapsed,
        "billing_cycle_days": cycle_days,
        "heater_watts": 1500,
    }
    if billing_cycle_id:
        req["billing_cycle_id"] = billing_cycle_id

    profile = {
        "tariff_id": tariff_id,
        "sanctioned_kw": sanctioned_kw,
        "last_bill_closing_reading": last_closing,
        "last_month_units": last_month_units,
        "billing_cycle_days": cycle_days,
        "request": req,
    }
    if units_used_so_far is not None:
        profile["units_used_so_far"] = units_used_so_far
    if projected_units is not None:
        profile["latest_analysis"] = {"projected_units": projected_units, "projected_bill_inr": 575.7}

    table.put_item(
        Item={
            "household_id": pk,
            "record_key": "PROFILE",
            "record_type": "PROFILE",
            "raw_household_id": raw_id,
            "payload_json": json.dumps(profile),
        }
    )

    if with_reading_record and units_used_so_far is not None and projected_units is not None:
        table.put_item(
            Item={
                "household_id": pk,
                "record_key": "READING#2026-12-18T10:00:00.000000Z",
                "record_type": "READING",
                "raw_household_id": raw_id,
                "timestamp": "2026-12-18T10:00:00.000000Z",
                "meter_reading": Decimal(str(last_closing + units_used_so_far)),
                "units_consumed": Decimal(str(units_used_so_far)),
                "units_since_closing": Decimal(str(units_used_so_far)),
                "days_elapsed": days_elapsed,
                "billing_cycle_days": cycle_days,
                "tariff_id": tariff_id or "",
                "projected_units": Decimal(str(projected_units)),
                "projected_bill_inr": Decimal("575.7"),
                "analysis": {"projected_units": Decimal(str(projected_units))},
            }
        )


def test_1_projected_consumption_crosses_threshold_sends_useful_sns_alert(monkeypatch) -> None:
    with mock_aws():
        table, _, topic_arn = _setup_moto_env(monkeypatch)
        _seed_household(table, "hh_ananya_verma", "DELHI_BSES", units_used_so_far=122.0, projected_units=263.6)

        published: list[dict[str, str]] = []
        orig_client = boto3.client

        def capture_client(service, **kwargs):
            client = orig_client(service, **kwargs)
            if service == "sns":
                real_pub = client.publish

                def wrapped_pub(**pkwargs):
                    published.append(pkwargs)
                    return real_pub(**pkwargs)

                client.publish = wrapped_pub
            return client

        monkeypatch.setattr("watchdog_handler.boto3.client", capture_client)
        res = watchdog_handler.check_all_households({}, None)

        assert res == {"scanned": 1, "notified": 1, "skipped": 0, "errors": []}
        assert len(published) == 1
        msg = published[0]["Message"]
        assert "263.6 units" in msg
        assert "200" in msg
        assert "Projected to cross 200 units (not yet crossed" in msg
        assert "Estimated Bill Impact:" in msg
        assert "Recommended Action:" in msg
        # Raw household_id / PII must NOT appear in message
        assert "hh_ananya_verma" not in msg
        assert "HH-" in msg
        assert published[0]["TopicArn"] == topic_arn


def test_2_projected_consumption_below_threshold_skips_alert(monkeypatch) -> None:
    with mock_aws():
        table, _, _ = _setup_moto_env(monkeypatch)
        _seed_household(table, "hh_safe", "DELHI_BSES", units_used_so_far=70.0, projected_units=180.0)

        res = watchdog_handler.check_all_households({}, None)
        assert res == {"scanned": 1, "notified": 0, "skipped": 1, "errors": []}


def test_3_already_above_threshold_and_no_new_threshold_crossed_skips(monkeypatch) -> None:
    with mock_aws():
        table, _, _ = _setup_moto_env(monkeypatch)
        # Already at 230u (>200), projected 340u (still <= 400 next threshold) -> should NOT alert
        _seed_household(table, "hh_already_over", "DELHI_BSES", units_used_so_far=230.0, projected_units=340.0)

        res = watchdog_handler.check_all_households({}, None)
        assert res == {"scanned": 1, "notified": 0, "skipped": 1, "errors": []}


def test_4_missing_or_invalid_tariff_safely_skipped(monkeypatch) -> None:
    with mock_aws():
        table, _, _ = _setup_moto_env(monkeypatch)
        _seed_household(table, "hh_no_tariff", None, units_used_so_far=120.0, projected_units=250.0)
        _seed_household(table, "hh_bad_tariff", "INVALID_DISCOM", units_used_so_far=120.0, projected_units=250.0)

        res = watchdog_handler.check_all_households({}, None)
        assert res == {"scanned": 2, "notified": 0, "skipped": 2, "errors": []}


def test_5_missing_household_analysis_safely_skipped(monkeypatch) -> None:
    with mock_aws():
        table, _, _ = _setup_moto_env(monkeypatch)
        _seed_household(
            table,
            "hh_bill_only",
            "DELHI_BSES",
            units_used_so_far=None,
            projected_units=None,
            with_reading_record=False,
        )

        res = watchdog_handler.check_all_households({}, None)
        assert res == {"scanned": 1, "notified": 0, "skipped": 1, "errors": []}


def test_6_duplicate_eventbridge_invocation_does_not_re_alert(monkeypatch) -> None:
    with mock_aws():
        table, _, _ = _setup_moto_env(monkeypatch)
        _seed_household(
            table,
            "hh_dedup",
            "DELHI_BSES",
            units_used_so_far=122.0,
            projected_units=263.6,
            billing_cycle_id="2026-12",
        )

        first = watchdog_handler.check_all_households({}, None)
        second = watchdog_handler.check_all_households({}, None)

        assert first == {"scanned": 1, "notified": 1, "skipped": 0, "errors": []}
        assert second == {"scanned": 1, "notified": 0, "skipped": 1, "errors": []}


def test_7_new_billing_cycle_permits_new_alert(monkeypatch) -> None:
    with mock_aws():
        table, _, _ = _setup_moto_env(monkeypatch)
        _seed_household(
            table,
            "hh_cycles",
            "DELHI_BSES",
            units_used_so_far=122.0,
            projected_units=263.6,
            billing_cycle_id="2026-12",
        )
        run1 = watchdog_handler.check_all_households({}, None)
        assert run1["notified"] == 1

        # Next billing cycle starts (e.g., Jan 2027) -> new alert permitted
        _seed_household(
            table,
            "hh_cycles",
            "DELHI_BSES",
            units_used_so_far=130.0,
            projected_units=275.0,
            last_closing=14650.0,
            billing_cycle_id="2027-01",
        )
        run2 = watchdog_handler.check_all_households({}, None)
        assert run2["notified"] == 1


def test_8_multiple_households_with_one_failing_does_not_abort_run(monkeypatch) -> None:
    with mock_aws():
        table, _, _ = _setup_moto_env(monkeypatch)
        # Corrupt household payload_json + missing reading
        table.put_item(
            Item={
                "household_id": "HOUSEHOLD#hh_corrupt",
                "record_key": "PROFILE",
                "record_type": "PROFILE",
                "raw_household_id": "hh_corrupt",
                "payload_json": "{not-valid-json",
            }
        )
        _seed_household(table, "hh_healthy", "PUNJAB_PSPCL", units_used_so_far=200.0, projected_units=345.0)

        res = watchdog_handler.check_all_households({}, None)
        assert res["scanned"] == 2
        assert res["notified"] == 1
        assert len(res["errors"]) == 1


def test_9_dynamodb_scan_pagination(monkeypatch) -> None:
    monkeypatch.setenv("HOUSEHOLDS_TABLE", "test-table")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:alerts")

    fake_table = MagicMock()
    page1_profile = {
        "household_id": "HOUSEHOLD#hh_p1",
        "record_key": "PROFILE",
        "raw_household_id": "hh_p1",
        "payload_json": json.dumps(
            {
                "tariff_id": "DELHI_BSES",
                "units_used_so_far": 122.0,
                "latest_analysis": {"projected_units": 263.6},
                "request": {"tariff_id": "DELHI_BSES", "billing_cycle_days": 30, "days_elapsed": 14},
            }
        ),
    }
    page2_profile = {
        "household_id": "HOUSEHOLD#hh_p2",
        "record_key": "PROFILE",
        "raw_household_id": "hh_p2",
        "payload_json": json.dumps(
            {
                "tariff_id": "MAHA_MSEDCL",
                "units_used_so_far": 60.0,
                "latest_analysis": {"projected_units": 125.0},
                "request": {"tariff_id": "MAHA_MSEDCL", "billing_cycle_days": 30, "days_elapsed": 14},
            }
        ),
    }
    fake_table.scan.side_effect = [
        {"Items": [page1_profile], "LastEvaluatedKey": {"household_id": "HOUSEHOLD#hh_p1", "record_key": "PROFILE"}},
        {"Items": [page2_profile]},
    ]
    fake_table.query.return_value = {"Items": []}
    fake_ddb = MagicMock()
    fake_ddb.Table.return_value = fake_table
    fake_sns = MagicMock()
    fake_sns.publish.return_value = {"MessageId": "msg-paginated"}

    monkeypatch.setattr("watchdog_handler.boto3.resource", lambda *a, **kw: fake_ddb)
    monkeypatch.setattr("watchdog_handler.boto3.client", lambda *a, **kw: fake_sns)

    res = watchdog_handler.check_all_households({}, None)
    assert fake_table.scan.call_count == 2
    assert res == {"scanned": 2, "notified": 2, "skipped": 0, "errors": []}
    assert fake_sns.publish.call_count == 2


def test_10_sns_failure_marks_failed_and_does_not_abort(monkeypatch) -> None:
    with mock_aws():
        table, _, _ = _setup_moto_env(monkeypatch)
        _seed_household(table, "hh_sns_fail", "DELHI_BSES", units_used_so_far=122.0, projected_units=263.6)

        orig_client = boto3.client

        def failing_sns_client(service, **kwargs):
            client = orig_client(service, **kwargs)
            if service == "sns":
                client.publish = MagicMock(
                    side_effect=ClientError(
                        {"Error": {"Code": "AuthorizationError", "Message": "SNS publish denied"}},
                        "Publish",
                    )
                )
            return client

        monkeypatch.setattr("watchdog_handler.boto3.client", failing_sns_client)
        res = watchdog_handler.check_all_households({}, None)
        assert res["scanned"] == 1
        assert res["notified"] == 0
        assert len(res["errors"]) == 1
        assert "SNS publish failed" in res["errors"][0]

        # When SNS recovers on next invocation, FAILED alert lock permits retry
        monkeypatch.setattr("watchdog_handler.boto3.client", orig_client)
        retry = watchdog_handler.check_all_households({}, None)
        assert retry == {"scanned": 1, "notified": 1, "skipped": 0, "errors": []}


def test_11_conditional_write_conflict_prevents_double_sns_publish(monkeypatch) -> None:
    monkeypatch.setenv("HOUSEHOLDS_TABLE", "test-table")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:alerts")

    fake_table = MagicMock()
    fake_table.scan.return_value = {
        "Items": [
            {
                "household_id": "HOUSEHOLD#hh_race",
                "record_key": "PROFILE",
                "raw_household_id": "hh_race",
                "payload_json": json.dumps(
                    {
                        "tariff_id": "DELHI_BSES",
                        "units_used_so_far": 122.0,
                        "latest_analysis": {"projected_units": 263.6},
                        "request": {"tariff_id": "DELHI_BSES", "billing_cycle_days": 30, "days_elapsed": 14},
                    }
                ),
            }
        ]
    }
    fake_table.query.return_value = {"Items": []}
    fake_table.put_item.side_effect = ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "The conditional request failed"}},
        "PutItem",
    )

    fake_ddb = MagicMock()
    fake_ddb.Table.return_value = fake_table
    fake_sns = MagicMock()

    monkeypatch.setattr("watchdog_handler.boto3.resource", lambda *a, **kw: fake_ddb)
    monkeypatch.setattr("watchdog_handler.boto3.client", lambda *a, **kw: fake_sns)

    res = watchdog_handler.check_all_households({}, None)
    assert res == {"scanned": 1, "notified": 0, "skipped": 1, "errors": []}
    fake_sns.publish.assert_not_called()


def test_12_live_mode_failure_does_not_start_moto(monkeypatch) -> None:
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "DailyColdWaveWatchdog")
    monkeypatch.setenv("HOUSEHOLDS_TABLE", "prod-households")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:prod-alerts")

    # Simulate live AWS failure without Moto loaded in runtime
    monkeypatch.delitem(sys.modules, "moto", raising=False)
    fake_table = MagicMock()
    fake_table.scan.side_effect = ClientError(
        {"Error": {"Code": "AccessDeniedException", "Message": "Scan denied"}},
        "Scan",
    )
    fake_ddb = MagicMock()
    fake_ddb.Table.return_value = fake_table
    monkeypatch.setattr("watchdog_handler.boto3.resource", lambda *a, **kw: fake_ddb)
    monkeypatch.setattr("watchdog_handler.boto3.client", lambda *a, **kw: MagicMock())

    with pytest.raises(RuntimeError, match="AccessDeniedException"):
        watchdog_handler.check_all_households({}, None)

    assert "moto" not in sys.modules
