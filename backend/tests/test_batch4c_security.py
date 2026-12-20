"""Batch 4C regression & security tests: Cognito JWKS, Local Dev Auth, Household IDOR isolation, S3/DynamoDB/Agent/RBAC security."""

from __future__ import annotations

import base64
import json
import sys
import time
from pathlib import Path
from typing import Any

import boto3
import jwt
import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from moto import mock_aws

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import app as app_module  # noqa: E402
import auth as auth_module  # noqa: E402
import watchdog_handler  # noqa: E402
from agent_detective import _validate_agent_output, run_energy_detective  # noqa: E402
from aws_services import AWSContext, HouseholdAccessDeniedError  # noqa: E402


def _b64url_uint(val: int) -> str:
    raw = val.to_bytes((val.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _generate_rsa_jwk(kid: str = "test-kid-1") -> tuple[Any, dict[str, Any]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_numbers = private_key.public_key().public_numbers()
    jwk_dict = {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": _b64url_uint(pub_numbers.n),
        "e": _b64url_uint(pub_numbers.e),
    }
    return private_key, jwk_dict


@pytest.fixture
def isolated_local_client(monkeypatch: pytest.MonkeyPatch):
    """Fresh Moto AWSContext + opt-in local auth TestClient."""
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch4c_test_local_secret_minimum_32chars")
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    auth_module.clear_jwks_cache()

    fresh_aws = AWSContext()
    fresh_aws.ensure_ready()
    monkeypatch.setattr(app_module, "aws", fresh_aws)
    with TestClient(app_module.app) as client:
        yield client, fresh_aws


def _register_and_headers(client: TestClient, email: str, password: str = "SecurePass#2026!", username: str = "User") -> tuple[dict[str, str], dict[str, Any]]:
    resp = client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "username": username},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    return {"Authorization": f"Bearer {data['access_token']}"}, data


# ---------------------------------------------------------------------------
# 1, 2, 3, 4: Token & Authentication Verification (Missing, Invalid, Expired, Valid)
# ---------------------------------------------------------------------------


def test_1_missing_auth_token_rejected_with_401(isolated_local_client):
    client, _ = isolated_local_client

    # Public routes stay accessible without credentials and never expose sensitive telemetry
    health = client.get("/api/health")
    assert health.status_code == 200
    assert "logs" not in health.json()
    assert "bucket" not in health.json()

    assert client.get("/api/tariffs").status_code == 200
    assert client.get("/api/sample-bills").status_code == 200
    assert client.get("/api/auth/config").status_code == 200
    assert client.get("/api/bill-calc", params={"units": 150, "tariff_id": "DELHI_BSES"}).status_code == 200

    # Protected routes MUST reject unauthenticated requests
    assert client.get("/api/households").status_code == 401
    assert client.post("/api/households", json={"tariff_id": "DELHI_BSES"}).status_code == 401
    assert client.post("/api/sample-bills/delhi_200_cliff/load").status_code == 401
    assert client.get("/api/households/hh_demo123/history").status_code == 401
    assert client.get("/api/households/hh_demo123/bills").status_code == 401
    assert client.get("/api/households/hh_demo123/bills/doc_1/url").status_code == 401
    assert client.get("/api/aws-logs").status_code == 401

    assert client.post(
        "/api/analyze",
        json={
            "tariff_id": "DELHI_BSES",
            "sanctioned_kw": 3.0,
            "last_bill_closing_reading": 1000,
            "current_meter_reading": 1100,
            "days_elapsed": 10,
            "last_month_units": 180,
        },
    ).status_code == 401

    assert client.post(
        "/api/detective",
        json={"has_measured_reading": False, "tariff_id": "DELHI_BSES", "question": "Help?"},
    ).status_code == 401

    assert client.post(
        "/api/alerts/trigger",
        json={
            "household_id": "hh_demo123",
            "tariff_name": "BSES",
            "projected_units": 220,
            "cliff_limit_units": 200,
            "projected_bill_inr": 1500,
            "potential_savings_inr": 400,
        },
    ).status_code == 401

    assert client.post(
        "/api/upload-bill",
        files={"file": ("bill.txt", b"BSES RAJDHANI", "text/plain")},
    ).status_code == 401


def test_2_invalid_and_tampered_jwts_rejected_401(isolated_local_client):
    client, _ = isolated_local_client

    # Malformed token & missing Bearer prefix
    assert client.get("/api/households", headers={"Authorization": "not-a-bearer"}).status_code == 401
    assert client.get("/api/households", headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401

    # Unsigned alg=none JWT forgery attempt
    alg_none = jwt.encode(
        {
            "sub": "attacker_sub",
            "iss": auth_module.LOCAL_TOKEN_ISSUER,
            "aud": auth_module.LOCAL_TOKEN_AUDIENCE,
            "token_use": "access",
            "exp": int(time.time()) + 600,
        },
        key="",
        algorithm="none",
    )
    assert client.get("/api/households", headers={"Authorization": f"Bearer {alg_none}"}).status_code == 401

    # Wrong HMAC secret
    bad_sig = jwt.encode(
        {
            "sub": "attacker_sub",
            "iss": auth_module.LOCAL_TOKEN_ISSUER,
            "aud": auth_module.LOCAL_TOKEN_AUDIENCE,
            "token_use": "access",
            "exp": int(time.time()) + 600,
        },
        key="wrong_secret_0000000000000000000000000",
        algorithm="HS256",
    )
    assert client.get("/api/households", headers={"Authorization": f"Bearer {bad_sig}"}).status_code == 401

    # Refresh token submitted where an access token is required
    _, data = _register_and_headers(client, "refresh_test@example.com")
    refresh_tok = data["refresh_token"]
    assert client.get("/api/households", headers={"Authorization": f"Bearer {refresh_tok}"}).status_code == 401


def test_3_expired_jwts_rejected_both_local_and_cognito(isolated_local_client, monkeypatch: pytest.MonkeyPatch):
    client, _ = isolated_local_client

    # Expired local JWT
    expired_local = jwt.encode(
        {
            "sub": "local_expired",
            "iss": auth_module.LOCAL_TOKEN_ISSUER,
            "aud": auth_module.LOCAL_TOKEN_AUDIENCE,
            "token_use": "access",
            "exp": int(time.time()) - 120,
        },
        key="batch4c_test_local_secret_minimum_32chars",
        algorithm="HS256",
    )
    assert client.get("/api/households", headers={"Authorization": f"Bearer {expired_local}"}).status_code == 401

    # Expired Cognito RS256 JWT
    priv_key, jwk_dict = _generate_rsa_jwk("kid-exp")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_TestPool123")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "testclientid123")
    auth_module.seed_jwks_cache_for_test("ap-south-1", "ap-south-1_TestPool123", [jwk_dict])

    expired_cognito = jwt.encode(
        {
            "sub": "cog-user-1",
            "iss": "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_TestPool123",
            "client_id": "testclientid123",
            "token_use": "access",
            "exp": int(time.time()) - 120,
        },
        key=priv_key,
        algorithm="RS256",
        headers={"kid": "kid-exp"},
    )
    assert client.get("/api/households", headers={"Authorization": f"Bearer {expired_cognito}"}).status_code == 401


def test_4_cognito_rs256_verification_checks_issuer_audience_and_refresh_flow(
    isolated_local_client, monkeypatch: pytest.MonkeyPatch
):
    client, _ = isolated_local_client
    priv_key, jwk_dict = _generate_rsa_jwk("kid-valid")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_ValidPool99")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "validclient99")
    auth_module.seed_jwks_cache_for_test("ap-south-1", "ap-south-1_ValidPool99", [jwk_dict])

    # Valid Cognito access token
    valid_cog = jwt.encode(
        {
            "sub": "cog-sub-alice",
            "email": "alice@cognito.example.com",
            "cognito:groups": ["members"],
            "iss": "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_ValidPool99",
            "client_id": "validclient99",
            "token_use": "access",
            "exp": int(time.time()) + 900,
        },
        key=priv_key,
        algorithm="RS256",
        headers={"kid": "kid-valid"},
    )
    resp = client.get("/api/households", headers={"Authorization": f"Bearer {valid_cog}"})
    assert resp.status_code == 200

    # Wrong client_id rejected
    wrong_client = jwt.encode(
        {
            "sub": "cog-sub-alice",
            "iss": "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_ValidPool99",
            "client_id": "evil_other_client",
            "token_use": "access",
            "exp": int(time.time()) + 900,
        },
        key=priv_key,
        algorithm="RS256",
        headers={"kid": "kid-valid"},
    )
    assert client.get("/api/households", headers={"Authorization": f"Bearer {wrong_client}"}).status_code == 401

    # Wrong issuer rejected
    wrong_iss = jwt.encode(
        {
            "sub": "cog-sub-alice",
            "iss": "https://cognito-idp.us-east-1.amazonaws.com/us-east-1_OtherPool",
            "client_id": "validclient99",
            "token_use": "access",
            "exp": int(time.time()) + 900,
        },
        key=priv_key,
        algorithm="RS256",
        headers={"kid": "kid-valid"},
    )
    assert client.get("/api/households", headers={"Authorization": f"Bearer {wrong_iss}"}).status_code == 401

    # When Cognito is configured locally alongside LOCAL_AUTH_ENABLED=true, local auth must NOT act as fallback
    assert auth_module.is_local_auth_enabled() is False
    assert client.post("/api/auth/login", json={"email": "x@y.com", "password": "Password#123"}).status_code == 403
    forged_hs_while_cognito = jwt.encode(
        {
            "sub": "local_bypass",
            "iss": auth_module.LOCAL_TOKEN_ISSUER,
            "aud": auth_module.LOCAL_TOKEN_AUDIENCE,
            "token_use": "access",
            "exp": int(time.time()) + 600,
        },
        key="batch4c_test_local_secret_minimum_32chars",
        algorithm="HS256",
    )
    assert client.get("/api/households", headers={"Authorization": f"Bearer {forged_hs_while_cognito}"}).status_code == 401

    # Clear Cognito configuration to verify isolated local_dev refresh rotation & logout revocation
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)

    # Local token refresh rotation & logout revocation
    headers_loc, tokens = _register_and_headers(client, "rotator@example.com")
    ref_resp = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert ref_resp.status_code == 200
    rotated = ref_resp.json()
    assert rotated["access_token"] != tokens["access_token"]
    # Reusing the old refresh token MUST fail (rotated out)
    assert client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401

    # Logging out revokes the new refresh token
    out = client.post("/api/auth/logout", json={"refresh_token": rotated["refresh_token"]}, headers=headers_loc)
    assert out.status_code == 200
    assert client.post("/api/auth/refresh", json={"refresh_token": rotated["refresh_token"]}).status_code == 401


# ---------------------------------------------------------------------------
# 5, 6, 7, 8, 9, 10, 11, 12, 13, 14: Two-User Isolation & Ownership Tests
# ---------------------------------------------------------------------------


def test_5_through_14_full_two_user_household_s3_dynamo_agent_isolation(isolated_local_client):
    client, fresh_aws = isolated_local_client
    headers_a, user_a = _register_and_headers(client, "usera@example.com", username="User A")
    headers_b, user_b = _register_and_headers(client, "userb@example.com", username="User B")

    # 5. User A loads sample bill -> owns server-generated household hh_a with private bill doc & roommate record
    load_a = client.post("/api/sample-bills/noida_shared_flat/load", headers=headers_a)
    assert load_a.status_code == 200, load_a.text
    hh_a = load_a.json()["household_id"]
    doc_a = load_a.json()["doc_id"]

    # User A can list only User A's households
    list_a = client.get("/api/households", headers=headers_a)
    assert list_a.status_code == 200
    assert [h["household_id"] for h in list_a.json()["households"]] == [hh_a]

    list_b = client.get("/api/households", headers=headers_b)
    assert list_b.status_code == 200
    assert list_b.json()["households"] == []

    # User A runs analysis on hh_a -> succeeds & records history
    analyze_a = client.post(
        "/api/analyze",
        headers=headers_a,
        json={
            "household_id": hh_a,
            "tariff_id": "UP_UPPCL",
            "household_mode": "SHARED_FLAT",
            "sanctioned_kw": 5.0,
            "last_bill_closing_reading": 21100,
            "current_meter_reading": 21380,
            "days_elapsed": 12,
            "last_month_units": 420,
            "billing_cycle_days": 30,
        },
    )
    assert analyze_a.status_code == 200
    assert analyze_a.json()["household_id"] == hh_a
    assert client.get(f"/api/households/{hh_a}/history", headers=headers_a).json()["count"] == 1

    # 6 & 9. User B accessing User A's household history OR non-existent ID returns uniform 403
    hist_b_on_a = client.get(f"/api/households/{hh_a}/history", headers=headers_b)
    hist_b_nonexistent = client.get("/api/households/hh_doesnotexist999/history", headers=headers_b)
    assert hist_b_on_a.status_code == 403
    assert hist_b_nonexistent.status_code == 403
    assert hist_b_on_a.json()["detail"] == hist_b_nonexistent.json()["detail"]

    # 7. User B cannot modify User A's profile or add themselves as member
    mod_b = client.post(
        f"/api/households/{hh_a}/members",
        headers=headers_b,
        json={"member_sub": user_b["user"]["sub"], "member_email": "userb@example.com"},
    )
    assert mod_b.status_code == 403

    # Conditional save_household rejects non-owner overwrite
    with pytest.raises(HouseholdAccessDeniedError):
        fresh_aws.save_household(hh_a, {"tariff_id": "PUNJAB_PSPCL"}, expected_owner_sub=user_b["user"]["sub"])

    # 8. User B cannot upload a bill into User A's household
    up_b_into_a = client.post(
        "/api/upload-bill",
        headers=headers_b,
        data={"household_id": hh_a},
        files={"file": ("bill.txt", b"BSES RAJDHANI", "text/plain")},
    )
    assert up_b_into_a.status_code == 403

    # Also test file extension validation & path traversal sanitization for User A
    bad_ext = client.post(
        "/api/upload-bill",
        headers=headers_a,
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert bad_ext.status_code == 400

    trav_up = client.post(
        "/api/upload-bill",
        headers=headers_a,
        files={"file": ("../../etc/passwd_bill.txt", b"BSES RAJDHANI\nUnits: 150\nClosing: 12000", "text/plain")},
    )
    assert trav_up.status_code == 200
    trav_hh = trav_up.json()["household_id"]
    trav_doc = trav_up.json()["doc_id"]
    # Internal S3 key should NEVER be returned raw by upload endpoint, and actual S3 key must be scoped safely
    assert "s3_key" not in trav_up.json()["parsed"]
    raw_profile = fresh_aws.get_household(trav_hh)
    stored_key = raw_profile["bill_documents"][0]["s3_key"]
    assert stored_key.startswith(f"households/{trav_hh}/bills/")
    assert ".." not in stored_key

    # 10. User B cannot run /api/analyze targeting hh_a
    an_b_on_a = client.post(
        "/api/analyze",
        headers=headers_b,
        json={
            "household_id": hh_a,
            "tariff_id": "DELHI_BSES",
            "sanctioned_kw": 3.0,
            "last_bill_closing_reading": 21100,
            "current_meter_reading": 21500,
            "days_elapsed": 15,
            "last_month_units": 300,
        },
    )
    assert an_b_on_a.status_code == 403
    assert client.get(f"/api/households/{hh_a}/history", headers=headers_a).json()["count"] == 1  # untouched

    # 11 & 12. User B cannot invoke Energy Detective or inspect flatmates of hh_a
    det_b_on_a = client.post(
        "/api/detective",
        headers=headers_b,
        json={
            "household_id": hh_a,
            "has_measured_reading": False,
            "household_mode": "SHARED_FLAT",
            "tariff_id": "UP_UPPCL",
            "question": "What are my roommates' shares?",
        },
    )
    assert det_b_on_a.status_code == 403

    # 13. S3 object listing & presigned URL isolation + short TTL
    assert client.get(f"/api/households/{hh_a}/bills", headers=headers_a).status_code == 200
    assert client.get(f"/api/households/{hh_a}/bills", headers=headers_b).status_code == 403
    assert client.get(f"/api/households/{hh_a}/bills/{doc_a}/url", headers=headers_b).status_code == 403
    url_a = client.get(f"/api/households/{hh_a}/bills/{doc_a}/url", headers=headers_a)
    assert url_a.status_code == 200
    assert url_a.json()["expires_in_seconds"] <= 300
    assert f"households/{hh_a}/bills/" in url_a.json()["download_url"]
    assert client.get(f"/api/households/{trav_hh}/bills/{trav_doc}/url", headers=headers_b).status_code == 403

    # 14. Path/ID manipulation rejected uniformly
    assert client.get("/api/households/..%2F..%2Fetc/history", headers=headers_b).status_code in (403, 404, 422)
    assert client.get("/api/households/USER%23someone/history", headers=headers_b).status_code == 403

    # Positive authorization: if User A explicitly adds User B as member, B CAN access hh_a (not modify ownership)
    add_mem = client.post(
        f"/api/households/{hh_a}/members",
        headers=headers_a,
        json={"member_sub": user_b["user"]["sub"], "member_email": "userb@example.com"},
    )
    assert add_mem.status_code == 200
    assert client.get(f"/api/households/{hh_a}/history", headers=headers_b).status_code == 200

    # Alerts isolation + cross-email SNS subscription prevention
    # Load fresh household hh_a2 owned solely by User A for alert test
    hh_a2 = client.post("/api/sample-bills/delhi_200_cliff/load", headers=headers_a).json()["household_id"]
    assert (
        client.post(
            "/api/alerts/trigger",
            headers=headers_b,
            json={
                "household_id": hh_a2,
                "tariff_name": "BSES",
                "projected_units": 240,
                "cliff_limit_units": 200,
                "projected_bill_inr": 1500,
                "potential_savings_inr": 350,
            },
        ).status_code
        == 403
    )
    # User A cannot subscribe a third-party email to SNS
    assert (
        client.post(
            "/api/alerts/trigger",
            headers=headers_a,
            json={
                "household_id": hh_a2,
                "contact_email": "victim_stranger@example.com",
                "tariff_name": "BSES",
                "projected_units": 240,
                "cliff_limit_units": 200,
                "projected_bill_inr": 1500,
                "potential_savings_inr": 350,
            },
        ).status_code
        == 403
    )


def test_agent_output_and_history_scope_block_cross_household_leakage():
    # _validate_agent_output rejects any hh_ reference outside caller's scoped household (or when unscoped)
    ok_leak, reason_leak = _validate_agent_output(
        answer="Household hh_otheruser99 used 310 units this month.",
        tools_used=["get_household_bill_summary"],
        has_structured_metrics=True,
        stop_reason="end_turn",
        question="Show summary",
        scoped_household_id="hh_myown11",
    )
    assert ok_leak is False
    assert reason_leak == "cross_household_leak_blocked"

    ok_unscoped_leak, reason_unscoped = _validate_agent_output(
        answer="Checking hh_secret999 units right now.",
        tools_used=[],
        has_structured_metrics=False,
        stop_reason="end_turn",
        question="Hello",
        scoped_household_id=None,
    )
    assert ok_unscoped_leak is False
    assert reason_unscoped == "cross_household_leak_blocked"

    # Deterministic fallback with scoped history_reader never invokes cross-household reader
    called_hh: list[str] = []

    def scoped_reader(req_hh: str, limit: int) -> dict[str, Any]:
        called_hh.append(req_hh)
        if req_hh != "hh_owner1":
            return {"error": "Access denied", "items": []}
        return {"items": []}

    out = run_energy_detective(
        extra_daily_kwh=2.5,
        projected_units=215.0,
        tariff_id="DELHI_BSES",
        household_id="hh_owner1",
        history_reader=scoped_reader,
    )
    assert "hh_other" not in out["answer"]


# ---------------------------------------------------------------------------
# 15: Local Authentication Strictly Disabled in Live/Production Mode
# ---------------------------------------------------------------------------


def test_15_local_auth_disabled_in_live_mode(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("BIJLIGUARD_FORCE_LOCAL", raising=False)
    monkeypatch.setenv("AWS_MODE", "live")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")
    monkeypatch.setenv("BILLS_BUCKET", "prod-bills-bucket")
    monkeypatch.setenv("HOUSEHOLDS_TABLE", "prod-households-table")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:ap-south-1:123456789012:prod-alerts")
    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_ProdPool1")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "prodclientid1")
    # Even if attacker/misconfig flips LOCAL_AUTH_ENABLED=true in live mode, it MUST remain disabled!
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "attempted_local_secret_in_production_mode")

    assert auth_module.is_local_auth_enabled() is False
    with pytest.raises(auth_module.AuthError):
        auth_module.verify_local_jwt("anything")

    live_aws = AWSContext()
    assert live_aws.live_mode is True
    monkeypatch.setattr(app_module, "aws", live_aws)

    with TestClient(app_module.app) as client:
        cfg = client.get("/api/auth/config").json()
        assert cfg["provider"] == "cognito"
        assert cfg["local_auth_enabled"] is False

        assert client.post("/api/auth/register", json={"email": "a@b.com", "password": "Password#123"}).status_code == 403
        assert client.post("/api/auth/login", json={"email": "a@b.com", "password": "Password#123"}).status_code == 403
        assert client.post("/api/auth/refresh", json={"refresh_token": "x" * 20}).status_code == 403

        # HS256 token rejected in live mode!
        forged_hs = jwt.encode(
            {
                "sub": "local_admin",
                "roles": ["member", "admin"],
                "iss": auth_module.LOCAL_TOKEN_ISSUER,
                "aud": auth_module.LOCAL_TOKEN_AUDIENCE,
                "token_use": "access",
                "exp": int(time.time()) + 600,
            },
            key="attempted_local_secret_in_production_mode",
            algorithm="HS256",
        )
        assert client.get("/api/households", headers={"Authorization": f"Bearer {forged_hs}"}).status_code == 401


# ---------------------------------------------------------------------------
# 16 & 17: Watchdog Independence, Legacy Fail-Closed, RBAC on /api/aws-logs, SAM Cognito
# ---------------------------------------------------------------------------


def test_16_watchdog_runs_without_user_auth_and_ignores_auth_records(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("BIJLIGUARD_FORCE_LOCAL", raising=False)
    monkeypatch.setenv("AWS_MODE", "live")
    monkeypatch.setenv("AWS_REGION", "ap-south-1")

    with mock_aws():
        ddb = boto3.resource("dynamodb", region_name="ap-south-1")
        table = ddb.create_table(
            TableName="bg-test-table",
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
        sns = boto3.client("sns", region_name="ap-south-1")
        topic_arn = sns.create_topic(Name="bg-test-alerts")["TopicArn"]

        # Store non-PROFILE items (AUTH_USER, AUTH_REVOKED, USER# membership) plus an authentic PROFILE item
        table.put_item(Item={"household_id": "AUTH_USER#u@e.com", "record_key": "ACCOUNT", "email": "u@e.com"})
        table.put_item(Item={"household_id": "AUTH_REVOKED#jti1", "record_key": "TOKEN", "user_sub": "u1"})
        table.put_item(Item={"household_id": "USER#u1", "record_key": "HOUSEHOLD#hh_w1", "role": "owner"})
        table.put_item(
            Item={
                "household_id": "HOUSEHOLD#hh_w1",
                "record_key": "PROFILE",
                "record_type": "PROFILE",
                "raw_household_id": "hh_w1",
                "owner_sub": "u1",
                "payload_json": json.dumps(
                    {
                        "tariff_id": "DELHI_BSES",
                        "units_used_so_far": 150.0,
                        "request": {"tariff_id": "DELHI_BSES", "days_elapsed": 15, "billing_cycle_days": 30, "sanctioned_kw": 3.0},
                        "latest_analysis": {"projected_units": 300.0, "projected_bill_inr": 1900.0},
                    }
                ),
            }
        )

        monkeypatch.setenv("HOUSEHOLDS_TABLE", "bg-test-table")
        monkeypatch.setenv("ALERTS_TOPIC_ARN", topic_arn)
        res = watchdog_handler.check_all_households({}, {})
        assert res["scanned"] == 1
        assert res["notified"] == 1


def test_17_legacy_unowned_household_fails_closed_and_admin_rbac(isolated_local_client):
    client, fresh_aws = isolated_local_client
    headers_a, user_a = _register_and_headers(client, "member@example.com", username="Regular Member")

    # Regular member cannot read /api/aws-logs (admin-only endpoint) -> 403
    assert client.get("/api/aws-logs", headers=headers_a).status_code == 403

    # Issue a local admin token -> CAN read /api/aws-logs (200)
    admin_tokens = auth_module.issue_local_tokens(
        user_sub="local_admin_1",
        email="admin@example.com",
        username="Admin",
        roles=("member", "admin"),
        live_mode_override=False,
    )
    assert client.get("/api/aws-logs", headers={"Authorization": f"Bearer {admin_tokens['access_token']}"}).status_code == 200

    # Insert legacy unowned household record (pre-4C schema without owner_sub) directly in DynamoDB
    table = fresh_aws.dynamodb.Table(fresh_aws.households_table)
    table.put_item(
        Item={
            "household_id": "HOUSEHOLD#hh_legacy_pre4c",
            "record_key": "PROFILE",
            "record_type": "PROFILE",
            "raw_household_id": "hh_legacy_pre4c",
            "payload_json": json.dumps({"tariff_id": "DELHI_BSES", "units_used_so_far": 180.0}),
        }
    )

    # Interactive user MUST NOT be allowed to claim or read legacy unowned household (fails closed 403)
    with pytest.raises(HouseholdAccessDeniedError):
        fresh_aws.require_household_access("hh_legacy_pre4c", user_a["user"]["sub"])
    assert client.get("/api/households/hh_legacy_pre4c/history", headers=headers_a).status_code == 403


def test_template_yaml_configures_cognito_authorizer_and_private_s3():
    class _CfnLoader(yaml.SafeLoader):
        pass

    for tag in ("!Ref", "!Sub", "!GetAtt"):
        _CfnLoader.add_constructor(tag, lambda loader, node: f"{tag}({loader.construct_scalar(node) if isinstance(node, yaml.ScalarNode) else loader.construct_sequence(node)})")

    tpl = yaml.load((REPO_ROOT / "template.yaml").read_text(encoding="utf-8"), Loader=_CfnLoader)
    res = tpl["Resources"]

    # Cognito Pool, Client, and Admins group exist
    assert res["BijliGuardUserPool"]["Type"] == "AWS::Cognito::UserPool"
    assert res["BijliGuardUserPoolClient"]["Type"] == "AWS::Cognito::UserPoolClient"
    assert res["BijliGuardAdminsGroup"]["Type"] == "AWS::Cognito::UserPoolGroup"
    assert res["BijliGuardAdminsGroup"]["Properties"]["GroupName"] == "admins"

    # API Gateway enforces Cognito authorizer by default with Access Token scope
    api_auth = res["BijliGuardApi"]["Properties"]["Auth"]
    assert api_auth["DefaultAuthorizer"] == "CognitoAuthorizer"
    assert "CognitoAuthorizer" in api_auth["Authorizers"]
    assert "aws.cognito.signin.user.admin" in api_auth["Authorizers"]["CognitoAuthorizer"]["AuthorizationScopes"]

    # Only explicitly public routes bypass Cognito authorizer at API Gateway
    events = res["BijliGuardFunction"]["Properties"]["Events"]
    public_keys = {k for k, v in events.items() if v["Properties"].get("Auth", {}).get("Authorizer") == "NONE"}
    assert public_keys == {"PublicHealth", "PublicAuthConfig", "PublicTariffs", "PublicSampleBills", "PublicBillCalc"}
    assert "Auth" not in events["ApiProxy"]["Properties"]  # inherits DefaultAuthorizer

    # S3 bucket blocks all public access
    pab = res["BillsBucket"]["Properties"]["PublicAccessBlockConfiguration"]
    assert all(pab[k] is True for k in ("BlockPublicAcls", "BlockPublicPolicy", "IgnorePublicAcls", "RestrictPublicBuckets"))

    # Local dev auth defaults strictly to disabled in SAM template globals
    globals_env = tpl["Globals"]["Function"]["Environment"]["Variables"]
    assert globals_env["LOCAL_AUTH_ENABLED"] == "false"


def test_18_two_user_bidirectional_isolation(isolated_local_client):
    """Create separate households for User A and User B and verify strict isolation in both directions."""
    client, _ = isolated_local_client
    headers_a, user_a = _register_and_headers(client, "alice_bi@example.com", username="Alice")
    headers_b, user_b = _register_and_headers(client, "bob_bi@example.com", username="Bob")

    # User A owns Noida shared flat household + reading + bill doc
    load_a = client.post("/api/sample-bills/noida_shared_flat/load", headers=headers_a)
    assert load_a.status_code == 200
    hh_a = load_a.json()["household_id"]
    doc_a = load_a.json()["doc_id"]
    an_a = client.post(
        "/api/analyze",
        headers=headers_a,
        json={
            "household_id": hh_a,
            "tariff_id": "UP_UPPCL",
            "household_mode": "SHARED_FLAT",
            "sanctioned_kw": 5.0,
            "last_bill_closing_reading": 21100,
            "current_meter_reading": 21450,
            "days_elapsed": 14,
            "last_month_units": 420,
            "billing_cycle_days": 30,
        },
    )
    assert an_a.status_code == 200

    # User B owns a completely separate Maharashtra MSEDCL household + reading + bill doc
    up_b = client.post(
        "/api/upload-bill",
        headers=headers_b,
        files={"file": ("bob_msedcl.txt", b"MSEDCL MAHAVITARAN\nPrevious Reading: 10000\nClosing Reading: 10150\nUnits Consumed: 150", "text/plain")},
    )
    assert up_b.status_code == 200
    hh_b = up_b.json()["household_id"]
    doc_b = up_b.json()["doc_id"]
    assert hh_b != hh_a
    an_b = client.post(
        "/api/analyze",
        headers=headers_b,
        json={
            "household_id": hh_b,
            "tariff_id": "MAHA_MSEDCL",
            "sanctioned_kw": 2.0,
            "connection_phase": 1,
            "last_bill_closing_reading": 10150,
            "current_meter_reading": 10280,
            "days_elapsed": 15,
            "last_month_units": 150,
            "billing_cycle_days": 30,
        },
    )
    assert an_b.status_code == 200

    # Each user sees ONLY their own household in /api/households
    list_a_ids = [h["household_id"] for h in client.get("/api/households", headers=headers_a).json()["households"]]
    list_b_ids = [h["household_id"] for h in client.get("/api/households", headers=headers_b).json()["households"]]
    assert list_a_ids == [hh_a]
    assert list_b_ids == [hh_b]

    # Direction 1: User A attempting to access or mutate User B's household (hh_b)
    for resp in (
        client.get(f"/api/households/{hh_b}/history", headers=headers_a),
        client.get(f"/api/households/{hh_b}/bills", headers=headers_a),
        client.get(f"/api/households/{hh_b}/bills/{doc_b}/url", headers=headers_a),
        client.post(f"/api/households/{hh_b}/members", headers=headers_a, json={"member_sub": user_a["user"]["sub"]}),
        client.post("/api/upload-bill", headers=headers_a, data={"household_id": hh_b}, files={"file": ("x.txt", b"DELHI BSES", "text/plain")}),
        client.post("/api/analyze", headers=headers_a, json={"household_id": hh_b, "tariff_id": "MAHA_MSEDCL", "last_bill_closing_reading": 10150, "current_meter_reading": 10999, "days_elapsed": 20, "last_month_units": 150}),
        client.post("/api/detective", headers=headers_a, json={"household_id": hh_b, "has_measured_reading": False, "tariff_id": "MAHA_MSEDCL", "question": "What did Bob use?"}),
        client.post("/api/alerts/trigger", headers=headers_a, json={"household_id": hh_b, "tariff_name": "MSEDCL", "projected_units": 260, "cliff_limit_units": 100, "projected_bill_inr": 2000, "potential_savings_inr": 200}),
    ):
        assert resp.status_code == 403
        assert "10280" not in resp.text

    # Verify User B's data remained untouched
    hist_b = client.get(f"/api/households/{hh_b}/history", headers=headers_b).json()
    assert hist_b["count"] == 1
    assert hist_b["items"][0]["meter_reading"] == 10280

    # Direction 2: User B attempting to access or mutate User A's household (hh_a)
    for resp in (
        client.get(f"/api/households/{hh_a}/history", headers=headers_b),
        client.get(f"/api/households/{hh_a}/bills", headers=headers_b),
        client.get(f"/api/households/{hh_a}/bills/{doc_a}/url", headers=headers_b),
        client.post(f"/api/households/{hh_a}/members", headers=headers_b, json={"member_sub": user_b["user"]["sub"]}),
        client.post("/api/upload-bill", headers=headers_b, data={"household_id": hh_a}, files={"file": ("x.txt", b"UPPCL", "text/plain")}),
        client.post("/api/analyze", headers=headers_b, json={"household_id": hh_a, "tariff_id": "UP_UPPCL", "last_bill_closing_reading": 21100, "current_meter_reading": 21999, "days_elapsed": 20, "last_month_units": 420}),
        client.post("/api/detective", headers=headers_b, json={"household_id": hh_a, "has_measured_reading": False, "household_mode": "SHARED_FLAT", "tariff_id": "UP_UPPCL", "question": "What are Alice's flatmate shares?"}),
        client.post("/api/alerts/trigger", headers=headers_b, json={"household_id": hh_a, "tariff_name": "UPPCL", "projected_units": 500, "cliff_limit_units": 300, "projected_bill_inr": 4000, "potential_savings_inr": 500}),
    ):
        assert resp.status_code == 403
        assert "21450" not in resp.text

    # Verify User A's data remained untouched
    hist_a = client.get(f"/api/households/{hh_a}/history", headers=headers_a).json()
    assert hist_a["count"] == 1
    assert hist_a["items"][0]["meter_reading"] == 21450

    # Also verify /api/bill-calc rejects invalid tariff cleanly with 422 instead of 500
    assert client.get("/api/bill-calc", params={"units": 100, "tariff_id": "FAKE_DISCOM"}).status_code == 422
    assert client.get("/api/bill-calc", params={"units": -10, "tariff_id": "DELHI_BSES"}).status_code == 422
