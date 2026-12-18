"""Batch 3D regression tests for AWS SAM deployment readiness, security, and packaging."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import yaml
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import agent_detective
import app as app_module
import auth as auth_module
import aws_services


class _CFNLoader(yaml.SafeLoader):
    """YAML loader that preserves CloudFormation intrinsic tags cleanly for static inspection."""


def _cfn_tag(loader: yaml.SafeLoader, tag_suffix: str, node: yaml.Node):
    if isinstance(node, yaml.ScalarNode):
        return {tag_suffix: loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {tag_suffix: loader.construct_sequence(node)}
    if isinstance(node, yaml.MappingNode):
        return {tag_suffix: loader.construct_mapping(node)}
    return None


_CFNLoader.add_multi_constructor("!", _cfn_tag)


def test_template_yaml_security_iam_and_schema() -> None:
    template_path = REPO_ROOT / "template.yaml"
    assert template_path.exists()
    data = yaml.load(template_path.read_text(encoding="utf-8"), Loader=_CFNLoader)

    env_vars = data["Globals"]["Function"]["Environment"]["Variables"]
    for required_var in ("AWS_MODE", "BILLS_BUCKET", "HOUSEHOLDS_TABLE", "ALERTS_TOPIC_ARN", "ALLOWED_ORIGINS", "BEDROCK_MODEL_ID"):
        assert required_var in env_vars
    assert env_vars["AWS_MODE"] == "live"
    assert data["Globals"]["Function"]["Runtime"] == "python3.12"

    resources = data["Resources"]

    # S3 Public Access Block + Encryption
    bucket_props = resources["BillsBucket"]["Properties"]
    pab = bucket_props["PublicAccessBlockConfiguration"]
    assert pab["BlockPublicAcls"] is True
    assert pab["BlockPublicPolicy"] is True
    assert pab["IgnorePublicAcls"] is True
    assert pab["RestrictPublicBuckets"] is True
    assert "BucketEncryption" in bucket_props

    # DynamoDB Composite Single-Table Keys
    ddb_props = resources["HouseholdsTable"]["Properties"]
    assert ddb_props["BillingMode"] == "PAY_PER_REQUEST"
    key_schema = {k["KeyType"]: k["AttributeName"] for k in ddb_props["KeySchema"]}
    assert key_schema == {"HASH": "household_id", "RANGE": "record_key"}

    # Handlers & Least-Privilege IAM
    api_fn = resources["BijliGuardFunction"]["Properties"]
    watchdog_fn = resources["DailyColdWaveWatchdog"]["Properties"]
    assert api_fn["Handler"] == "lambda_handler.handler"
    assert api_fn["CodeUri"] == "backend/"
    assert watchdog_fn["Handler"] == "watchdog_handler.check_all_households"
    assert watchdog_fn["CodeUri"] == "backend/"

    for fn_props in (api_fn, watchdog_fn):
        stmts = fn_props["Policies"][0]["Statement"]
        for stmt in stmts:
            if stmt["Resource"] == "*":
                assert stmt["Action"] == ["textract:DetectDocumentText"]

    outputs = data["Outputs"]
    for key in ("ApiUrl", "BillsBucketName", "HouseholdsTableName", "SlabAlertsTopicArn", "ApiFunctionName", "WatchdogFunctionName"):
        assert key in outputs


def test_packaging_files_and_env_example_contain_no_secrets() -> None:
    samignore = (BACKEND_DIR / ".samignore").read_text(encoding="utf-8")
    for entry in (".venv/", "tests/", ".pytest_cache/", "__pycache__/", ".env", ".git/"):
        assert entry in samignore

    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    for entry in (".env", "!.env.example", ".aws-sam/", "frontend/dist/", "backend/.venv/"):
        assert entry in gitignore

    env_example = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    for var in (
        "AWS_REGION=",
        "AWS_DEFAULT_REGION=",
        "AWS_MODE=",
        "BILLS_BUCKET=",
        "HOUSEHOLDS_TABLE=",
        "ALERTS_TOPIC_ARN=",
        "ALLOWED_ORIGINS=",
        "BEDROCK_MODEL_ID=",
        "VITE_API_BASE_URL=",
    ):
        assert var in env_example
    assert "AKIA" not in env_example

    samconfig = (REPO_ROOT / "samconfig.toml").read_text(encoding="utf-8")
    assert 'region = "ap-south-1"' in samconfig
    assert "resolve_s3 = true" in samconfig
    assert "AKIA" not in samconfig
    assert "aws_secret_access_key" not in samconfig.lower()

    reqs = (BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8")
    assert "mangum>=" in reqs
    assert "moto" not in reqs


def test_upload_bill_validates_type_size_and_filename(monkeypatch) -> None:
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "1")
    monkeypatch.setenv("LOCAL_AUTH_ENABLED", "true")
    monkeypatch.setenv("LOCAL_AUTH_SECRET", "batch3d_test_local_secret_minimum_32chars")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    ctx = aws_services.AWSContext()
    monkeypatch.setattr(app_module, "aws", ctx)
    tokens = auth_module.issue_local_tokens(user_sub="local_b3d", email="b3d@example.com", username="B3D", live_mode_override=False)
    client = TestClient(app_module.app)
    client.headers.update({"Authorization": f"Bearer {tokens['access_token']}"})

    # Unsupported extension
    r_bad_ext = client.post(
        "/api/upload-bill",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
    )
    assert r_bad_ext.status_code == 400
    assert "Unsupported file type" in r_bad_ext.json()["detail"]

    # Disallowed Content-Type even with .txt extension
    r_bad_mime = client.post(
        "/api/upload-bill",
        files={"file": ("bill.txt", b"<script>alert(1)</script>", "text/html")},
    )
    assert r_bad_mime.status_code == 400
    assert "Unsupported Content-Type" in r_bad_mime.json()["detail"]

    # Empty upload
    r_empty = client.post(
        "/api/upload-bill",
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert r_empty.status_code == 400
    assert "empty" in r_empty.json()["detail"].lower()

    # Oversized upload (> 5 MB)
    oversized = b"A" * (5 * 1024 * 1024 + 1)
    r_big = client.post(
        "/api/upload-bill",
        files={"file": ("huge.txt", oversized, "text/plain")},
    )
    assert r_big.status_code == 413
    assert "5 MB" in r_big.json()["detail"]

    # Valid upload with path-traversal filename is sanitized and raw S3 key is omitted
    r_ok = client.post(
        "/api/upload-bill",
        files={"file": ("../../punjab_bill.txt", b"PSPCL\nClosing Reading: 18500", "text/plain")},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["parsed"]["filename"] == "punjab_bill.txt"
    assert "s3_key" not in body["parsed"]
    hh_id = body["household_id"]
    stored_key = ctx.get_household(hh_id)["bill_documents"][0]["s3_key"]
    assert ".." not in stored_key
    assert stored_key.startswith(f"households/{hh_id}/bills/")
    url_resp = client.get(f"/api/households/{hh_id}/bills/{body['doc_id']}/url")
    assert url_resp.status_code == 200
    assert ".." not in url_resp.json()["download_url"]


def test_aws_mode_controls_local_vs_live_without_silent_fallback(monkeypatch) -> None:
    # AWS_MODE=local wins even when dummy creds exist
    monkeypatch.setenv("AWS_MODE", "local")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "0")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIATESTDUMMY123")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "dummy-secret")
    local_ctx = aws_services.AWSContext()
    assert local_ctx.live_mode is False

    # AWS_MODE=live enforces live mode even without creds and surfaces missing env vars clearly
    monkeypatch.setenv("AWS_MODE", "live")
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    monkeypatch.delenv("BILLS_BUCKET", raising=False)
    monkeypatch.delenv("HOUSEHOLDS_TABLE", raising=False)
    monkeypatch.delenv("ALERTS_TOPIC_ARN", raising=False)
    live_ctx = aws_services.AWSContext()
    assert live_ctx.live_mode is True
    assert set(live_ctx.missing_live_env_vars()) == {"BILLS_BUCKET", "HOUSEHOLDS_TABLE", "ALERTS_TOPIC_ARN"}

    # Invalid AWS_MODE does not raise at import/init, only at ensure_ready()
    monkeypatch.setenv("AWS_MODE", "broken_mode")
    bad_ctx = aws_services.AWSContext()
    with pytest.raises(aws_services.AWSServiceError, match="Invalid AWS_MODE"):
        bad_ctx.ensure_ready()


def test_cors_and_safe_error_handling(monkeypatch) -> None:
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    assert app_module._resolve_allowed_origins(False) == ["http://localhost:5173", "http://127.0.0.1:5173"]
    assert app_module._resolve_allowed_origins(True) == []

    monkeypatch.setenv("ALLOWED_ORIGINS", "https://app.bijliguard.in/, https://staging.bijliguard.in")
    assert app_module._resolve_allowed_origins(True) == [
        "https://app.bijliguard.in",
        "https://staging.bijliguard.in",
    ]

    cors_mw = [m for m in app_module.app.user_middleware if "CORSMiddleware" in str(m.cls)]
    assert len(cors_mw) == 1
    assert cors_mw[0].kwargs["allow_credentials"] is False

    # Unhandled internal errors return generic 500 without stack trace details
    monkeypatch.setattr(app_module, "list_tariffs", MagicMock(side_effect=RuntimeError("INTERNAL_SECRET_TRACE_MARKER")))
    client = TestClient(app_module.app, raise_server_exceptions=False)
    r_err = client.get("/api/tariffs")
    assert r_err.status_code == 500
    assert "INTERNAL_SECRET_TRACE_MARKER" not in r_err.text
    assert "Traceback" not in r_err.text


def test_agent_detective_passes_bedrock_model_id_when_configured(monkeypatch) -> None:
    from types import SimpleNamespace
    from strands.models.bedrock import BedrockModel

    captured_kwargs: dict[str, object] = {}

    class FakeAgent:
        def __init__(self, **kwargs):
            captured_kwargs.update(kwargs)

        def __call__(self, prompt: str, **kwargs):
            return SimpleNamespace(
                stop_reason="end_turn",
                metrics=SimpleNamespace(tool_metrics={"calculate_what_if_savings": object()}),
                __str__=lambda self: "Trim heater use by 30 mins/day to save ₹350.",
            )

    monkeypatch.setenv("AWS_MODE", "live")
    monkeypatch.setenv("BIJLIGUARD_FORCE_LOCAL", "0")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "anthropic.claude-3-5-sonnet-20241022-v2:0")
    monkeypatch.setenv("AWS_BEARER_TOKEN_BEDROCK", "test-bedrock-token")
    monkeypatch.setattr(agent_detective, "Agent", FakeAgent)

    res = agent_detective.run_energy_detective(
        extra_daily_kwh=3.0,
        projected_units=240.0,
        tariff_id="DELHI_BSES",
        sanctioned_kw=3.0,
        target_limit_units=200.0,
        remaining_days=16,
        heater_hours_per_night=2.0,
        heater_watts=1500,
        geyser_extra_mins=15,
        kettle_or_iron_uses_per_day=1,
        ac_switched_off=True,
    )
    model_arg = captured_kwargs.get("model")
    assert isinstance(model_arg, BedrockModel)
    assert model_arg.get_config().get("model_id") == "anthropic.claude-3-5-sonnet-20241022-v2:0"
    assert res["mode"] == "bedrock_agent"
    assert res["fallback_used"] is False
