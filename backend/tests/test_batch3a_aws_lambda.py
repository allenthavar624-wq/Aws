"""Regression tests for Batch 3A AWS Lambda cold-start, env validation, IAM policy checks, and error handling."""

from __future__ import annotations

import base64
import time
from pathlib import Path
from unittest.mock import MagicMock

import jwt
import pytest
from botocore.exceptions import ClientError
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import app as app_module
import auth as auth_module
import aws_services
import watchdog_handler


def _live_cognito_headers(monkeypatch: pytest.MonkeyPatch, sub: str = "cognito_user_3a", email: str = "b3a@example.com") -> dict[str, str]:
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_Batch3APool")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "batch3aclientid")
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nums = priv.public_key().public_numbers()
    b64u = lambda v: base64.urlsafe_b64encode(v.to_bytes((v.bit_length() + 7) // 8, "big")).rstrip(b"=").decode("ascii")
    jwk = {"kty": "RSA", "kid": "b3a-kid", "use": "sig", "alg": "RS256", "n": b64u(nums.n), "e": b64u(nums.e)}
    auth_module.seed_jwks_cache_for_test("ap-south-1", "ap-south-1_Batch3APool", [jwk])
    tok = jwt.encode(
        {
            "sub": sub,
            "email": email,
            "iss": "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_Batch3APool",
            "client_id": "batch3aclientid",
            "token_use": "access",
            "exp": int(time.time()) + 600,
        },
        key=priv,
        algorithm="RS256",
        headers={"kid": "b3a-kid"},
    )
    return {"Authorization": f"Bearer {tok}"}


def test_live_mode_init_makes_zero_bootstrap_aws_calls(monkeypatch) -> None:
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "BijliGuardFunction")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIATESTLIVEKEY12345")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testsecretlivekey12345")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "0")
    monkeypatch.setenv("BILLS_BUCKET", "prod-bills-bucket")
    monkeypatch.setenv("HOUSEHOLDS_TABLE", "prod-households-table")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:prod-alerts")

    fake_s3 = MagicMock()
    fake_ddb = MagicMock()
    fake_sns = MagicMock()
    fake_textract = MagicMock()

    def fake_client(service, **kwargs):
        if service == "s3":
            return fake_s3
        if service == "sns":
            return fake_sns
        if service == "textract":
            return fake_textract
        raise AssertionError(f"Unexpected boto3.client({service}) call in live mode")

    monkeypatch.setattr("aws_services.boto3.client", fake_client)
    monkeypatch.setattr("aws_services.boto3.resource", lambda service, **kwargs: fake_ddb)

    ctx = aws_services.AWSContext()
    assert ctx.live_mode is True
    assert ctx.missing_live_env_vars() == []
    # Initialization at module import / constructor must make zero AWS calls
    assert fake_s3.method_calls == []
    assert fake_ddb.method_calls == []
    assert fake_sns.method_calls == []

    # First ensure_ready() in live mode must NOT call create_bucket, list_tables, create_table, create_topic, or put_rule
    ctx.ensure_ready()
    fake_s3.head_bucket.assert_not_called()
    fake_s3.create_bucket.assert_not_called()
    fake_ddb.meta.client.list_tables.assert_not_called()
    fake_ddb.create_table.assert_not_called()
    fake_sns.create_topic.assert_not_called()


def test_live_mode_missing_env_vars_reports_clearly_without_crashing_unrelated_routes(monkeypatch) -> None:
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "BijliGuardFunction")
    monkeypatch.delenv("BILLS_BUCKET", raising=False)
    monkeypatch.delenv("HOUSEHOLDS_TABLE", raising=False)
    monkeypatch.delenv("ALERTS_TOPIC_ARN", raising=False)
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "0")
    headers = _live_cognito_headers(monkeypatch)

    ctx = aws_services.AWSContext()
    monkeypatch.setattr(app_module, "aws", ctx)
    client = TestClient(app_module.app)

    # Unrelated routes continue working cleanly
    r_tariffs = client.get("/api/tariffs")
    assert r_tariffs.status_code == 200
    assert len(r_tariffs.json()["tariffs"]) >= 4

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    h = r_health.json()
    assert h["status"] == "degraded"
    assert h["aws_mode"] == "Live AWS"
    assert set(h["missing_env_vars"]) == {"BILLS_BUCKET", "HOUSEHOLDS_TABLE", "ALERTS_TOPIC_ARN"}

    # Dependent AWS routes fail loudly with clear env message (no silent Moto fallback)
    r_upload = client.post(
        "/api/upload-bill",
        headers=headers,
        files={"file": ("delhi.txt", b"BSES RAJDHANI\nClosing Reading: 18595", "text/plain")},
    )
    assert r_upload.status_code == 500
    assert "BILLS_BUCKET" in r_upload.json()["detail"]

    r_alert_ddb = client.post(
        "/api/alerts/trigger",
        headers=headers,
        json={
            "household_id": "hh_x",
            "tariff_name": "Delhi BSES",
            "projected_units": 240.0,
            "cliff_limit_units": 200.0,
            "projected_bill_inr": 500.0,
            "potential_savings_inr": 500.0,
        },
    )
    assert r_alert_ddb.status_code == 500
    assert "HOUSEHOLDS_TABLE" in r_alert_ddb.json()["detail"]

    # When household ownership passes, missing ALERTS_TOPIC_ARN is surfaced clearly
    monkeypatch.setattr(ctx, "require_household_access", lambda hh, sub: {"owner_sub": sub})
    r_alert = client.post(
        "/api/alerts/trigger",
        headers=headers,
        json={
            "household_id": "hh_x",
            "tariff_name": "Delhi BSES",
            "projected_units": 240.0,
            "cliff_limit_units": 200.0,
            "projected_bill_inr": 500.0,
            "potential_savings_inr": 500.0,
        },
    )
    assert r_alert.status_code == 500
    assert "ALERTS_TOPIC_ARN" in r_alert.json()["detail"]


def test_live_aws_access_denied_does_not_fallback_to_moto_or_crash_analyze(monkeypatch) -> None:
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "BijliGuardFunction")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "0")
    monkeypatch.setenv("BILLS_BUCKET", "prod-bills")
    monkeypatch.setenv("HOUSEHOLDS_TABLE", "prod-households")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:prod-alerts")
    headers = _live_cognito_headers(monkeypatch)

    denied_err = ClientError(
        {"Error": {"Code": "AccessDeniedException", "Message": "User is not authorized"}},
        "PutItem",
    )
    fake_table = MagicMock()
    fake_table.query.return_value = {"Items": []}
    fake_table.get_item.return_value = {}
    fake_table.put_item.side_effect = denied_err
    fake_ddb = MagicMock()
    fake_ddb.Table.return_value = fake_table

    fake_s3 = MagicMock()
    fake_s3.put_object.side_effect = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "S3 PutObject denied"}},
        "PutObject",
    )

    monkeypatch.setattr("aws_services.boto3.client", lambda service, **kwargs: fake_s3 if service == "s3" else MagicMock())
    monkeypatch.setattr("aws_services.boto3.resource", lambda service, **kwargs: fake_ddb)

    ctx = aws_services.AWSContext()
    monkeypatch.setattr(app_module, "aws", ctx)
    client = TestClient(app_module.app)

    # S3 AccessDenied surfaces cleanly as 403 without Moto fallback
    r_upload = client.post(
        "/api/upload-bill",
        headers=headers,
        files={"file": ("delhi.txt", b"BSES RAJDHANI\nClosing Reading: 18595", "text/plain")},
    )
    assert r_upload.status_code == 403
    assert "AccessDenied" in r_upload.json()["detail"]

    # Analyze calculation still succeeds while clearly reporting DynamoDB persistence error
    r_analyze = client.post(
        "/api/analyze",
        headers=headers,
        json={
            "tariff_id": "DELHI_BSES",
            "last_bill_closing_reading": 14380,
            "last_month_units": 155,
            "current_meter_reading": 14502,
            "days_elapsed": 14,
            "billing_cycle_days": 30,
        },
    )
    assert r_analyze.status_code == 200
    body = r_analyze.json()
    assert body["persistence_status"] == "error"
    assert "AccessDeniedException" in body["persistence_warning"]
    assert body["projection"]["projected_bill"]["units"] > 0


def test_local_moto_mode_works_end_to_end(monkeypatch) -> None:
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch3a_test_local_secret_minimum_32chars")
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)

    ctx = aws_services.AWSContext()
    monkeypatch.setattr(app_module, "aws", ctx)
    tokens = auth_module.issue_local_tokens(user_sub="local_b3a", email="b3a@example.com", username="B3A", live_mode_override=False)
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    client = TestClient(app_module.app)

    h = client.get("/api/health").json()
    assert h["status"] == "ok"
    assert "Local AWS (boto3 + Moto" in h["aws_mode"]

    rs = client.post("/api/sample-bills/delhi_200_cliff/load", headers=headers)
    assert rs.status_code == 200

    ra = client.post(
        "/api/analyze",
        headers=headers,
        json={
            "household_id": rs.json()["household_id"],
            "tariff_id": "DELHI_BSES",
            "last_bill_closing_reading": 14380,
            "last_month_units": 155,
            "current_meter_reading": 14502,
            "days_elapsed": 14,
            "billing_cycle_days": 30,
        },
    )
    assert ra.status_code == 200
    assert ra.json()["persistence_status"] == "saved"


def test_watchdog_validates_required_env_vars(monkeypatch) -> None:
    monkeypatch.delenv("HOUSEHOLDS_TABLE", raising=False)
    monkeypatch.delenv("ALERTS_TOPIC_ARN", raising=False)
    with pytest.raises(RuntimeError, match="HOUSEHOLDS_TABLE"):
        watchdog_handler.check_all_households({}, None)


def test_template_yaml_least_privilege_iam_and_structure() -> None:
    import yaml

    template_path = Path(__file__).resolve().parents[2] / "template.yaml"
    text = template_path.read_text(encoding="utf-8")

    # Parse YAML ignoring CloudFormation custom !tags safely
    class CFNLoader(yaml.SafeLoader):
        pass

    for tag in ("!Ref", "!Sub", "!GetAtt"):
        CFNLoader.add_constructor(tag, lambda loader, node: f"{node.tag}:{loader.construct_scalar(node)}")

    parsed = yaml.load(text, Loader=CFNLoader)
    resources = parsed["Resources"]

    api_policies = resources["BijliGuardFunction"]["Properties"]["Policies"]
    api_actions = [act for stmt in api_policies[0]["Statement"] for act in stmt["Action"]]
    assert set(api_actions) == {
        "s3:PutObject",
        "s3:GetObject",
        "dynamodb:PutItem",
        "dynamodb:GetItem",
        "dynamodb:Query",
        "sns:Publish",
        "sns:Subscribe",
        "bedrock:InvokeModel",
        "bedrock:InvokeModelWithResponseStream",
        "textract:DetectDocumentText",
    }
    assert "textract:AnalyzeDocument" not in api_actions
    assert "dynamodb:ListTables" not in api_actions

    watchdog_policies = resources["DailyColdWaveWatchdog"]["Properties"]["Policies"]
    watchdog_actions = [act for stmt in watchdog_policies[0]["Statement"] for act in stmt["Action"]]
    assert set(watchdog_actions) == {
        "dynamodb:Scan",
        "dynamodb:Query",
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "sns:Publish",
    }

    samignore_path = Path(__file__).resolve().parents[1] / ".samignore"
    assert samignore_path.exists()
    assert ".venv/" in samignore_path.read_text(encoding="utf-8")
