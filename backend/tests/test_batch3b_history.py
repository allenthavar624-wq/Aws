"""Regression tests for Batch 3B DynamoDB historical meter reading retention."""

from __future__ import annotations

import base64
import time
from unittest.mock import MagicMock

import jwt
import pytest
from botocore.exceptions import ClientError
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

import app as app_module
import auth as auth_module
import aws_services


@pytest.fixture
def local_client(monkeypatch) -> TestClient:
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("AWS_EXECUTION_ENV", raising=False)
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch3b_test_local_secret_minimum_32chars")
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    ctx = aws_services.AWSContext()
    monkeypatch.setattr(app_module, "aws", ctx)
    tokens = auth_module.issue_local_tokens(user_sub="local_b3b", email="b3b@example.com", username="B3B", live_mode_override=False)
    client = TestClient(app_module.app)
    client.headers.update({"Authorization": f"Bearer {tokens['access_token']}"})
    return client


def _create_owned_hh(client: TestClient) -> str:
    r = client.post("/api/households", json={"tariff_id": "DELHI_BSES", "sanctioned_kw": 3.0})
    assert r.status_code == 201, r.text
    return r.json()["household_id"]


def test_1_and_2_and_3_save_multiple_readings_chronologically_without_overwriting(local_client: TestClient) -> None:
    hh_id = _create_owned_hh(local_client)
    # First reading on Day 10
    r1 = local_client.post(
        "/api/analyze",
        json={
            "household_id": hh_id,
            "tariff_id": "DELHI_BSES",
            "sanctioned_kw": 3.0,
            "last_bill_closing_reading": 14380,
            "last_month_units": 155,
            "current_meter_reading": 14460,
            "days_elapsed": 10,
            "billing_cycle_days": 30,
        },
    )
    assert r1.status_code == 200
    assert r1.json()["persistence_status"] == "saved"
    key1 = r1.json()["history_record_key"]
    assert key1.startswith("READING#")

    # Second reading on Day 14
    r2 = local_client.post(
        "/api/analyze",
        json={
            "household_id": hh_id,
            "tariff_id": "DELHI_BSES",
            "sanctioned_kw": 3.0,
            "last_bill_closing_reading": 14380,
            "last_month_units": 155,
            "current_meter_reading": 14502,
            "days_elapsed": 14,
            "billing_cycle_days": 30,
        },
    )
    assert r2.status_code == 200
    assert r2.json()["persistence_status"] == "saved"
    key2 = r2.json()["history_record_key"]
    assert key2 != key1

    # Chronological retrieval preserves both readings
    rh = local_client.get(f"/api/households/{hh_id}/history")
    assert rh.status_code == 200
    body = rh.json()
    assert body["order"] == "chronological"
    assert body["count"] == 2
    assert [it["meter_reading"] for it in body["items"]] == [14460, 14502]
    assert body["items"][0]["units_consumed"] == 80  # 14460 - 14380
    assert body["items"][1]["units_consumed"] == 42  # 14502 - 14460 (delta since previous reading!)
    assert body["items"][1]["units_since_closing"] == 122
    assert body["items"][1]["projected_bill_inr"] is not None
    assert body["items"][1]["analysis"] is not None

    # Explicit newest_first ordering works only when requested
    rh_desc = local_client.get(f"/api/households/{hh_id}/history?newest_first=true")
    assert rh_desc.status_code == 200
    assert rh_desc.json()["order"] == "newest_first"
    assert [it["meter_reading"] for it in rh_desc.json()["items"]] == [14502, 14460]


def test_4_empty_household_history_returns_empty_list(local_client: TestClient) -> None:
    hh_empty = _create_owned_hh(local_client)
    r = local_client.get(f"/api/households/{hh_empty}/history")
    assert r.status_code == 200
    data = r.json()
    assert data["count"] == 0
    assert data["items"] == []
    assert data["next_token"] is None
    assert data["has_more"] is False
    # Unowned / nonexistent household returns uniform 403
    assert local_client.get("/api/households/hh_never_used/history").status_code == 403


def test_5_pagination_across_multiple_records(local_client: TestClient) -> None:
    hh_id = _create_owned_hh(local_client)
    readings = [(5, 14410), (10, 14450), (14, 14490), (18, 14530), (22, 14575)]
    for day, val in readings:
        res = local_client.post(
            "/api/analyze",
            json={
                "household_id": hh_id,
                "tariff_id": "DELHI_BSES",
                "last_bill_closing_reading": 14380,
                "last_month_units": 155,
                "current_meter_reading": val,
                "days_elapsed": day,
                "billing_cycle_days": 30,
            },
        )
        assert res.status_code == 200

    collected: list[float] = []
    token = None
    pages = 0
    while True:
        url = f"/api/households/{hh_id}/history?limit=2" + (f"&next_token={token}" if token else "")
        page = local_client.get(url)
        assert page.status_code == 200
        pdata = page.json()
        collected.extend(it["meter_reading"] for it in pdata["items"])
        pages += 1
        token = pdata["next_token"]
        if not pdata["has_more"]:
            assert token is None
            break

    assert pages == 3  # 2 + 2 + 1
    assert collected == [14410, 14450, 14490, 14530, 14575]


def test_6_duplicate_submission_and_whatif_sliders_do_not_create_duplicate_readings(local_client: TestClient) -> None:
    hh_id = _create_owned_hh(local_client)
    payload = {
        "household_id": hh_id,
        "tariff_id": "DELHI_BSES",
        "last_bill_closing_reading": 14380,
        "last_month_units": 155,
        "current_meter_reading": 14502,
        "days_elapsed": 14,
        "billing_cycle_days": 30,
        "heater_reduction_hours_day": 0.0,
    }
    first = local_client.post("/api/analyze", json=payload)
    assert first.json()["persistence_status"] == "saved"

    # Accidental repeated submit
    second = local_client.post("/api/analyze", json=payload)
    assert second.json()["persistence_status"] == "deduplicated"
    assert second.json()["history_record_key"] == first.json()["history_record_key"]

    # What-If slider change on the same meter reading also avoids spamming duplicate reading rows
    payload["heater_reduction_hours_day"] = 1.5
    third = local_client.post("/api/analyze", json=payload)
    assert third.json()["persistence_status"] == "deduplicated"

    hist = local_client.get(f"/api/households/{hh_id}/history").json()
    assert hist["count"] == 1


def test_7_invalid_pagination_token_returns_400(local_client: TestClient) -> None:
    hh_alpha = _create_owned_hh(local_client)
    hh_beta = _create_owned_hh(local_client)

    r_bad = local_client.get(f"/api/households/{hh_alpha}/history?next_token=not-valid-base64!!!")
    assert r_bad.status_code == 400
    assert "Invalid pagination token" in r_bad.json()["detail"]

    # Cross-household token must also be rejected
    local_client.post(
        "/api/analyze",
        json={
            "household_id": hh_alpha,
            "tariff_id": "DELHI_BSES",
            "last_bill_closing_reading": 14380,
            "last_month_units": 155,
            "current_meter_reading": 14450,
            "days_elapsed": 10,
            "billing_cycle_days": 30,
        },
    )
    local_client.post(
        "/api/analyze",
        json={
            "household_id": hh_alpha,
            "tariff_id": "DELHI_BSES",
            "last_bill_closing_reading": 14380,
            "last_month_units": 155,
            "current_meter_reading": 14502,
            "days_elapsed": 14,
            "billing_cycle_days": 30,
        },
    )
    page1 = local_client.get(f"/api/households/{hh_alpha}/history?limit=1").json()
    alpha_token = page1["next_token"]
    assert alpha_token is not None

    r_mismatch = local_client.get(f"/api/households/{hh_beta}/history?next_token={alpha_token}")
    assert r_mismatch.status_code == 400


def test_8_and_9_dynamodb_access_denied_live_mode_never_falls_back_to_moto(monkeypatch) -> None:
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "BijliGuardFunction")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "0")
    monkeypatch.setenv("BILLS_BUCKET", "prod-bills")
    monkeypatch.setenv("HOUSEHOLDS_TABLE", "prod-households")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:prod-alerts")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_Batch3BPool")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "batch3bclientid")

    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nums = priv.public_key().public_numbers()
    b64u = lambda v: base64.urlsafe_b64encode(v.to_bytes((v.bit_length() + 7) // 8, "big")).rstrip(b"=").decode("ascii")
    jwk = {"kty": "RSA", "kid": "b3b-kid", "use": "sig", "alg": "RS256", "n": b64u(nums.n), "e": b64u(nums.e)}
    auth_module.seed_jwks_cache_for_test("ap-south-1", "ap-south-1_Batch3BPool", [jwk])
    cog_tok = jwt.encode(
        {
            "sub": "cog_b3b_user",
            "email": "b3bcog@example.com",
            "iss": "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_Batch3BPool",
            "client_id": "batch3bclientid",
            "token_use": "access",
            "exp": int(time.time()) + 600,
        },
        key=priv,
        algorithm="RS256",
        headers={"kid": "b3b-kid"},
    )

    fake_table = MagicMock()
    fake_table.get_item.return_value = {
        "Item": {
            "household_id": "HOUSEHOLD#hh_prod",
            "record_key": "PROFILE",
            "owner_sub": "cog_b3b_user",
            "payload_json": "{}",
        }
    }
    fake_table.query.side_effect = ClientError(
        {"Error": {"Code": "AccessDeniedException", "Message": "Query denied"}},
        "Query",
    )
    fake_table.put_item.side_effect = ClientError(
        {"Error": {"Code": "AccessDeniedException", "Message": "PutItem denied"}},
        "PutItem",
    )
    fake_ddb = MagicMock()
    fake_ddb.Table.return_value = fake_table
    monkeypatch.setattr("aws_services.boto3.client", lambda service, **kwargs: MagicMock())
    monkeypatch.setattr("aws_services.boto3.resource", lambda service, **kwargs: fake_ddb)

    ctx = aws_services.AWSContext()
    monkeypatch.setattr(app_module, "aws", ctx)
    client = TestClient(app_module.app)
    client.headers.update({"Authorization": f"Bearer {cog_tok}"})

    # History endpoint surfaces 403 cleanly and never falls back to Moto
    rh = client.get("/api/households/hh_prod/history")
    assert rh.status_code == 403
    assert "AccessDeniedException" in rh.json()["detail"]

    # Analyze preserves calculation while reporting DynamoDB persistence warning
    ra = client.post(
        "/api/analyze",
        json={
            "tariff_id": "DELHI_BSES",
            "last_bill_closing_reading": 14380,
            "last_month_units": 155,
            "current_meter_reading": 14502,
            "days_elapsed": 14,
            "billing_cycle_days": 30,
        },
    )
    assert ra.status_code == 200
    assert ra.json()["persistence_status"] == "error"
    assert "AccessDeniedException" in ra.json()["persistence_warning"]


def test_10_failed_analysis_does_not_create_historical_reading(local_client: TestClient) -> None:
    hh_id = _create_owned_hh(local_client)
    # Invalid reading lower than closing -> 422
    r_bad = local_client.post(
        "/api/analyze",
        json={
            "household_id": hh_id,
            "tariff_id": "DELHI_BSES",
            "last_bill_closing_reading": 14380,
            "last_month_units": 155,
            "current_meter_reading": 14000,
            "days_elapsed": 14,
            "billing_cycle_days": 30,
        },
    )
    assert r_bad.status_code == 422

    hist = local_client.get(f"/api/households/{hh_id}/history").json()
    assert hist["count"] == 0
    assert hist["items"] == []


def test_11_existing_household_profile_remains_intact_after_analyses(local_client: TestClient) -> None:
    with open(r"c:\Users\HP\Pictures\aws\demo_bills\delhi_bses_nov_2026.txt", "rb") as f:
        ru = local_client.post(
            "/api/upload-bill",
            files={"file": ("delhi_bses_nov_2026.txt", f, "text/plain")},
        )
    assert ru.status_code == 200
    hh_id = ru.json()["household_id"]
    assert "s3_key" not in ru.json()["parsed"]
    orig_profile = app_module.aws.get_household(hh_id)
    assert orig_profile is not None
    orig_s3_key = orig_profile["bill_documents"][0]["s3_key"]

    # Record two analyses for this household
    for day, val in ((10, 18660), (16, 18745)):
        ra = local_client.post(
            "/api/analyze",
            json={
                "household_id": hh_id,
                "tariff_id": "DELHI_BSES",
                "sanctioned_kw": 3.0,
                "last_bill_closing_reading": 18595,
                "last_month_units": 175,
                "current_meter_reading": val,
                "days_elapsed": day,
                "billing_cycle_days": 30,
            },
        )
        assert ra.status_code == 200

    # Profile fields from original upload (filename, bill_documents s3_key, prev_bill_reading) remain intact!
    profile = app_module.aws.get_household(hh_id)
    assert profile is not None
    assert profile["filename"] == "delhi_bses_nov_2026.txt"
    assert profile["bill_documents"][0]["s3_key"] == orig_s3_key
    assert profile["prev_bill_reading"] == 18420
    assert profile["latest_reading"] == 18745
    assert profile["latest_analysis"] is not None

    hist = local_client.get(f"/api/households/{hh_id}/history").json()
    assert hist["count"] == 2
