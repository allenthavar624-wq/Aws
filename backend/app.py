"""BijliGuard FastAPI backend powering Bill OCR, Cold-Wave Slab Projection, Strands Detective, and AWS SDK services."""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from agent_detective import run_energy_detective
from auth import (
    AuthError,
    AuthUser,
    get_public_auth_config,
    hash_password,
    is_local_auth_enabled,
    issue_local_tokens,
    validate_email_and_password,
    verify_bearer_token,
    verify_local_jwt,
    verify_password,
)
from aws_services import (
    AWSContext,
    AWSServiceError,
    HouseholdAccessDeniedError,
    InvalidPaginationTokenError,
    generate_sample_bill_png,
)
from tariff_engine import (
    APPLIANCE_CATALOG,
    TARIFF_REGISTRY,
    calculate_bill,
    calculate_household_appliance_profile,
    list_tariffs,
    project_monthly_curve,
    validate_and_normalize_appliances,
)
from weather import fetch_cold_wave_forecast

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB upload cap
ALLOWED_UPLOAD_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".pdf", ".txt", ".csv", ".json"}
ALLOWED_UPLOAD_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "application/pdf",
    "text/plain",
    "text/csv",
    "application/json",
    "application/octet-stream",
}


def _resolve_allowed_origins(is_live_mode: bool) -> list[str]:
    """Parse ALLOWED_ORIGINS safely without combining wildcard origins with credentials."""
    raw = (os.getenv("ALLOWED_ORIGINS") or "").strip()
    if raw:
        return [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]
    if is_live_mode:
        return []
    return ["http://localhost:5173", "http://127.0.0.1:5173"]


aws = AWSContext()
_allowed_origins = _resolve_allowed_origins(aws.live_mode)

app = FastAPI(title="BijliGuard API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Prevent internal tracebacks from leaking in HTTP 500 error responses."""
    logger.exception("Unhandled error while serving %s %s", request.method, request.url.path, exc_info=exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error. Please check server logs for diagnostics."},
    )

SAMPLE_BILLS: dict[str, dict[str, Any]] = {
    "delhi_200_cliff": {
        "id": "delhi_200_cliff",
        "title": "Delhi Home (BSES) — 200-Unit Free Subsidy Cliff",
        "subtitle": (
            f"Last month: 155 units (₹{int(round(calculate_bill(155, 3.0, 'DELHI_BSES')['total_inr']))} bill). "
            f"Day 14 pace crosses the 200-unit cliff (₹{int(round(calculate_bill(201, 3.0, 'DELHI_BSES')['total_inr']))} "
            f"at 201u; ~₹{int(round(calculate_bill((14502 - 14380) / 14 * 30, 3.0, 'DELHI_BSES')['total_inr']))}+ projected)!"
        ),
        "discom": "BSES RAJDHANI POWER LTD",
        "tariff_id": "DELHI_BSES",
        "household_mode": "OWN_HOME",
        "sanctioned_kw": 3.0,
        "prev_bill_reading": 14225,
        "last_bill_closing_reading": 14380,
        "last_month_units": 155,
        "billing_cycle_days": 30,
        "suggested_days_elapsed": 14,
        "suggested_current_reading": 14502,
        "away_days": 0,
        "default_answers": {
            "heater_hours_per_night": 2.0,
            "heater_watts": 1500,
            "geyser_extra_mins": 20,
            "kettle_or_iron_uses_per_day": 2,
            "ac_switched_off": True,
        },
        "bill_lines": [
            "Consumer: Sharma Residence (Dwarka Sec-12, New Delhi)",
            "Sanctioned Load: 3.0 kW   |   Tariff Category: Domestic",
            "Previous Meter Reading (01 Nov): 14225 kWh",
            "Closing Meter Reading (01 Dec):  14380 kWh",
            "Total Billed Units: 155 kWh  (5.17 units/day)",
            "Net Payable (Delhi <=200 Unit Subsidy): INR 0.00",
        ],
    },
    "noida_shared_flat": {
        "id": "noida_shared_flat",
        "title": "Noida 3BHK Shared Flat (UPPCL) — Heater Dispute",
        "subtitle": "1 roommate runs a 2000W oil heater 6 hrs/night. Fair-split vs equal split!",
        "discom": "UPPCL NOIDA URBAN (PVVNL)",
        "tariff_id": "UP_UPPCL",
        "household_mode": "SHARED_FLAT",
        "sanctioned_kw": 4.0,
        "prev_bill_reading": 22100,
        "last_bill_closing_reading": 22340,
        "last_month_units": 240,
        "billing_cycle_days": 30,
        "suggested_days_elapsed": 15,
        "suggested_current_reading": 22555,
        "away_days": 0,
        "default_answers": {
            "heater_hours_per_night": 6.0,
            "heater_watts": 2000,
            "geyser_extra_mins": 30,
            "kettle_or_iron_uses_per_day": 3,
            "ac_switched_off": True,
        },
        "roommates": [
            {"name": "Aarav (No Heater)", "heater_hours": 0.0, "heater_watts": 0},
            {"name": "Rohan (2000W Heater)", "heater_hours": 6.0, "heater_watts": 2000},
            {"name": "Kabir (Light Blower)", "heater_hours": 1.0, "heater_watts": 1000},
        ],
        "bill_lines": [
            "Consumer: Flat 402, Sector 62, Noida (UPPCL)",
            "Sanctioned Load: 4.0 kW   |   Tariff Category: LMV-1 Domestic",
            "Previous Meter Reading (01 Nov): 22100 kWh",
            "Closing Meter Reading (01 Dec):  22340 kWh",
            "Total Billed Units: 240 kWh  (8.00 units/day)",
            "Last Bill Amount: INR 1,978.00",
        ],
    },
    "pg_submeter_budget": {
        "id": "pg_submeter_budget",
        "title": "Student PG Room — Sub-Meter ₹10/Unit Cap",
        "subtitle": "No DISCOM slabs—flat ₹10/unit landlord rate with ₹2,500 monthly student budget.",
        "discom": "PG SUB-METER (NORTH CAMPUS)",
        "tariff_id": "PG_SUBMETER",
        "household_mode": "PG_SUBMETER",
        "sanctioned_kw": 1.0,
        "flat_rate_override": 10.0,
        "budget_cap_units": 250,
        "prev_bill_reading": 4110,
        "last_bill_closing_reading": 4240,
        "last_month_units": 130,
        "billing_cycle_days": 30,
        "suggested_days_elapsed": 16,
        "suggested_current_reading": 4388,
        "away_days": 4,
        "default_answers": {
            "heater_hours_per_night": 3.0,
            "heater_watts": 1500,
            "geyser_extra_mins": 15,
            "kettle_or_iron_uses_per_day": 4,
            "ac_switched_off": True,
        },
        "bill_lines": [
            "Tenant Room #14 — Sub-Meter Statement (Vijay Nagar)",
            "Rate Agreed with Landlord: INR 10.00 / kWh (Flat)",
            "Previous Reading (01 Nov): 4110 kWh",
            "Closing Reading (01 Dec):  4240 kWh",
            "Total Billed Units: 130 kWh  (INR 1,300.00)",
        ],
    },
}


class AnalyzeRequest(BaseModel):
    household_id: str | None = None
    tariff_id: str = "DELHI_BSES"
    household_mode: str = "OWN_HOME"
    sanctioned_kw: float = Field(3.0, gt=0)
    last_bill_closing_reading: float = Field(14380, ge=0)
    last_month_units: float = Field(155, ge=0)
    current_meter_reading: float = Field(14502, ge=0)
    days_elapsed: int = Field(14, ge=1)
    billing_cycle_days: int = Field(30, ge=1, le=65)
    away_days: int = Field(0, ge=0)
    heater_reduction_kwh_day: float = Field(0.0, ge=0)
    geyser_reduction_kwh_day: float = Field(0.0, ge=0)
    heater_watts: int = Field(1500, gt=0)
    heater_hours_per_night: float | None = Field(None, ge=0)
    geyser_extra_mins: int | None = Field(None, ge=0)
    heater_reduction_hours_day: float | None = Field(None, ge=0)
    geyser_reduction_mins_day: int | None = Field(None, ge=0)
    flat_rate_override: float | None = Field(None, gt=0)
    budget_cap_units: float | None = Field(None, gt=0)
    connection_phase: int | None = Field(None)
    fac_per_unit: float | None = Field(None, ge=-5.0, le=20.0)

    @model_validator(mode="after")
    def validate_meter_and_cycle(self) -> "AnalyzeRequest":
        if not self.tariff_id or not self.tariff_id.strip():
            raise ValueError("Please select your DISCOM / State Tariff Rule before analyzing.")
        if self.connection_phase is not None and self.connection_phase not in (1, 3):
            raise ValueError("Connection phase must be 1 (Single Phase) or 3 (Three Phase).")
        if self.current_meter_reading < self.last_bill_closing_reading:
            raise ValueError(
                f"Current meter reading ({self.current_meter_reading:g} kWh) cannot be lower than "
                f"the previous closing meter reading ({self.last_bill_closing_reading:g} kWh)."
            )
        if self.days_elapsed > self.billing_cycle_days:
            raise ValueError(
                f"Days elapsed ({self.days_elapsed}) cannot exceed billing cycle days ({self.billing_cycle_days})."
            )
        return self


class DetectiveRequest(BaseModel):
    household_id: str | None = Field(None, max_length=100)
    question: str | None = Field(None, max_length=600)
    has_measured_reading: bool = True
    extra_daily_kwh: float = Field(0.0, ge=-100.0, le=500.0)
    projected_units: float | None = Field(None, ge=0, le=50000)
    tariff_id: str = "DELHI_BSES"
    sanctioned_kw: float = Field(3.0, gt=0)
    target_limit_units: float = Field(200.0, gt=0)
    remaining_days: int = Field(16, ge=1, le=65)
    billing_cycle_days: int = Field(30, ge=1, le=65)
    heater_hours_per_night: float = Field(2.0, ge=0)
    heater_watts: int = Field(1500, gt=0)
    geyser_extra_mins: int = Field(20, ge=0)
    kettle_or_iron_uses_per_day: int = Field(2, ge=0)
    ac_switched_off: bool = True
    household_mode: str = "OWN_HOME"
    flat_rate_override: float | None = Field(None, gt=0)
    roommates: list[dict[str, Any]] = Field(default_factory=list)
    units_used_so_far: float | None = Field(None, ge=0, le=50000)
    days_elapsed: int | None = Field(None, ge=1, le=65)
    baseline_daily_kwh: float | None = Field(None, gt=0, le=500)
    projected_bill_inr: float | None = Field(None, ge=0)
    potential_savings_inr: float | None = Field(None, ge=0)
    weather_summary: dict[str, Any] | None = None
    whatif_summary: dict[str, Any] | None = None
    cold_wave_multipliers: list[float] | None = None
    connection_phase: int | None = Field(None)
    fac_per_unit: float | None = Field(None, ge=-5.0, le=20.0)

    @model_validator(mode="after")
    def validate_detective_request(self) -> "DetectiveRequest":
        if self.connection_phase is not None and self.connection_phase not in (1, 3):
            raise ValueError("Connection phase must be 1 (Single Phase) or 3 (Three Phase).")
        if self.question is not None:
            q_clean = self.question.strip()
            if not q_clean:
                raise ValueError("Question cannot be blank.")
            if any(ord(c) < 32 and c not in "\n\r\t" for c in q_clean):
                raise ValueError("Question contains unsupported control characters.")
            self.question = q_clean
        tid = (self.tariff_id or "").strip()
        if not tid:
            raise ValueError("Please provide a valid tariff_id.")
        if tid != "CUSTOM" and tid not in TARIFF_REGISTRY:
            raise ValueError(f"Unknown tariff_id '{tid}'.")
        self.tariff_id = tid
        if self.has_measured_reading and self.projected_units is None:
            raise ValueError("projected_units is required when has_measured_reading is true.")
        return self


class AlertRequest(BaseModel):
    household_id: str = Field(..., min_length=3, max_length=80)
    contact_email: str | None = None
    tariff_name: str
    projected_units: float
    cliff_limit_units: float
    cliff_day: int | None = None
    projected_bill_inr: float
    potential_savings_inr: float


class LocalRegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=8, max_length=128)
    username: str | None = Field(None, max_length=80)


class LocalLoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)


class LocalRefreshRequest(BaseModel):
    refresh_token: str = Field(..., min_length=10, max_length=4096)


class LocalLogoutRequest(BaseModel):
    refresh_token: str | None = Field(None, max_length=4096)


class HouseholdCreateRequest(BaseModel):
    tariff_id: str = "DELHI_BSES"
    household_mode: str = "OWN_HOME"
    sanctioned_kw: float = Field(2.0, gt=0)
    last_bill_closing_reading: float = Field(0.0, ge=0)
    last_month_units: float = Field(0.0, ge=0)
    billing_cycle_days: int = Field(30, ge=1, le=65)


class HouseholdMemberAddRequest(BaseModel):
    member_sub: str = Field(..., min_length=3, max_length=128)
    member_email: str | None = Field(None, max_length=254)


class ApplianceConfigInput(BaseModel):
    appliance_id: str = Field(..., min_length=1, max_length=64)
    name: str | None = Field(None, max_length=80)
    wattage: float
    quantity: int
    daily_hours: float
    days_per_month: float


class AppliancesUpdateRequest(BaseModel):
    appliances: list[ApplianceConfigInput] = Field(default_factory=list, max_length=40)
    billing_cycle_days: int | None = Field(None, ge=1, le=65)


def get_current_user(authorization: str | None = Header(None)) -> AuthUser:
    """Validate Authorization Bearer JWT and return verified caller identity."""
    try:
        return verify_bearer_token(authorization, live_mode_override=aws.live_mode)
    except AuthError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc),
            headers={"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None,
        ) from exc


def require_admin_user(current_user: AuthUser = Depends(get_current_user)) -> AuthUser:
    """Restrict operational telemetry/admin routes to explicit admin role or Cognito admins group."""
    if "admin" not in current_user.roles and "admins" not in current_user.groups:
        raise HTTPException(status_code=403, detail="Administrator role required.")
    return current_user


@app.get("/api/health")
def health() -> dict[str, Any]:
    aws.ensure_ready()
    missing_env = aws.missing_live_env_vars()
    auth_cfg = get_public_auth_config(aws.live_mode)
    return {
        "status": "degraded" if missing_env else "ok",
        "aws_mode": "Live AWS" if aws.live_mode else "Local AWS (boto3 + Moto + Strands Agents)",
        "auth_mode": auth_cfg["provider"],
        "missing_env_vars": missing_env,
    }


@app.get("/api/auth/config")
def auth_config() -> dict[str, Any]:
    """Expose non-secret authentication configuration for Cognito or local dev mode."""
    return get_public_auth_config(aws.live_mode)


@app.post("/api/auth/register")
def local_register(req: LocalRegisterRequest) -> dict[str, Any]:
    """Opt-in local development user registration (blocked unconditionally in live AWS mode)."""
    if not is_local_auth_enabled(aws.live_mode):
        raise HTTPException(
            status_code=403,
            detail="Local registration is disabled. Use Amazon Cognito in live/production mode.",
        )
    try:
        clean_email, password = validate_email_and_password(req.email, req.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    pw_hash = hash_password(password)
    try:
        user_rec = aws.create_local_user(clean_email, pw_hash, req.username)
        tokens = issue_local_tokens(
            user_sub=user_rec["user_sub"],
            email=user_rec["email"],
            username=user_rec["username"],
            roles=("member",),
            live_mode_override=aws.live_mode,
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    tokens.pop("refresh_jti", None)
    return tokens


@app.post("/api/auth/login")
def local_login(req: LocalLoginRequest) -> dict[str, Any]:
    """Opt-in local development login (blocked unconditionally in live AWS mode)."""
    if not is_local_auth_enabled(aws.live_mode):
        raise HTTPException(
            status_code=403,
            detail="Local login is disabled. Use Amazon Cognito in live/production mode.",
        )
    clean_email = (req.email or "").strip().lower()
    try:
        user_rec = aws.get_local_user_by_email(clean_email)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    if not user_rec or not verify_password(req.password, str(user_rec.get("password_hash") or "")):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    roles_list = [str(r) for r in (user_rec.get("roles") or ["member"])]
    try:
        tokens = issue_local_tokens(
            user_sub=str(user_rec["user_sub"]),
            email=str(user_rec["email"]),
            username=str(user_rec.get("username") or user_rec["email"]),
            roles=tuple(roles_list),
            live_mode_override=aws.live_mode,
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    tokens.pop("refresh_jti", None)
    return tokens


@app.post("/api/auth/refresh")
def local_refresh(req: LocalRefreshRequest) -> dict[str, Any]:
    """Issue a new access/refresh pair for a non-revoked local development refresh token."""
    if not is_local_auth_enabled(aws.live_mode):
        raise HTTPException(status_code=403, detail="Local token refresh is disabled in live AWS mode.")
    try:
        user = verify_local_jwt(req.refresh_token, expected_use="refresh", live_mode_override=aws.live_mode)
        if not user.jti or aws.is_local_token_revoked(user.jti):
            raise HTTPException(status_code=401, detail="Refresh token has been revoked or rotated.")
        aws.revoke_local_token(user.jti, user.sub)
        tokens = issue_local_tokens(
            user_sub=user.sub,
            email=user.email or "",
            username=user.username or "",
            roles=user.roles,
            live_mode_override=aws.live_mode,
        )
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    tokens.pop("refresh_jti", None)
    return tokens


@app.post("/api/auth/logout")
def local_logout(
    req: LocalLogoutRequest | None = None,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Revoke local dev refresh token on sign-out."""
    if req and req.refresh_token and is_local_auth_enabled(aws.live_mode):
        try:
            ref_user = verify_local_jwt(req.refresh_token, expected_use="refresh", live_mode_override=aws.live_mode)
            if ref_user.sub == current_user.sub and ref_user.jti:
                aws.revoke_local_token(ref_user.jti, current_user.sub)
        except (AuthError, AWSServiceError):
            pass
    return {"status": "logged_out"}


@app.get("/api/tariffs")
def tariffs() -> dict[str, Any]:
    return {"tariffs": list_tariffs()}


@app.get("/api/sample-bills")
def get_sample_bills() -> dict[str, Any]:
    return {"samples": list(SAMPLE_BILLS.values())}


@app.get("/api/appliances/catalog")
def get_appliances_catalog() -> dict[str, Any]:
    """Return suggested household appliance templates (estimates only, not user state)."""
    return {"catalog": APPLIANCE_CATALOG}


@app.get("/api/households/{household_id}/appliances")
def get_household_appliances_endpoint(
    household_id: str,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Return the authenticated household's saved appliances and computed energy summary."""
    try:
        stored = aws.get_household_appliances(household_id, current_user.sub)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    profile_summary = calculate_household_appliance_profile(
        stored["appliances"],
        billing_cycle_days=stored["billing_cycle_days"],
        meter_projected_kwh=stored.get("meter_projected_units"),
    )
    return {
        "household_id": stored["household_id"],
        "billing_cycle_days": stored["billing_cycle_days"],
        "appliances": stored["appliances"],
        "appliance_profile": profile_summary,
    }


@app.put("/api/households/{household_id}/appliances")
def update_household_appliances_endpoint(
    household_id: str,
    req: AppliancesUpdateRequest,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Validate and save user-selected appliances cleanly on the household PROFILE record."""
    try:
        existing_profile = aws.require_household_access(household_id, current_user.sub)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    profile_cycle = int(existing_profile.get("billing_cycle_days") or 30)
    if req.billing_cycle_days is not None:
        max_allowed_days = int(req.billing_cycle_days)
        effective_cycle_days = int(req.billing_cycle_days)
    else:
        max_allowed_days = max(31, profile_cycle) if profile_cycle > 31 else 31
        effective_cycle_days = profile_cycle

    try:
        clean_appliances = validate_and_normalize_appliances(
            [item.model_dump() for item in req.appliances],
            max_days_per_month=max_allowed_days,
        )
        saved = aws.save_household_appliances(
            household_id=household_id,
            actor_sub=current_user.sub,
            appliances=clean_appliances,
            billing_cycle_days=req.billing_cycle_days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    profile_summary = calculate_household_appliance_profile(
        saved["appliances"],
        billing_cycle_days=effective_cycle_days,
        meter_projected_kwh=saved.get("meter_projected_units"),
    )
    return {
        "household_id": saved["household_id"],
        "billing_cycle_days": saved["billing_cycle_days"],
        "appliances": saved["appliances"],
        "appliance_profile": profile_summary,
    }


@app.get("/api/households")
def list_households(current_user: AuthUser = Depends(get_current_user)) -> dict[str, Any]:
    """List households owned by or shared with the authenticated caller (uses Query, never Scan)."""
    try:
        items = aws.list_user_households(current_user.sub)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"households": items}


@app.post("/api/households", status_code=201)
def create_household_endpoint(
    req: HouseholdCreateRequest,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Explicitly create a new server-assigned household owned by the authenticated caller."""
    try:
        hh_id, profile = aws.create_household(
            owner_sub=current_user.sub,
            owner_email=current_user.email,
            initial_payload={
                "tariff_id": req.tariff_id,
                "household_mode": req.household_mode,
                "sanctioned_kw": req.sanctioned_kw,
                "last_bill_closing_reading": req.last_bill_closing_reading,
                "last_month_units": req.last_month_units,
                "billing_cycle_days": req.billing_cycle_days,
            },
        )
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {
        "household_id": hh_id,
        "tariff_id": profile.get("tariff_id"),
        "household_mode": profile.get("household_mode"),
        "sanctioned_kw": profile.get("sanctioned_kw"),
    }


@app.post("/api/households/{household_id}/members")
def add_member_endpoint(
    household_id: str,
    req: HouseholdMemberAddRequest,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Allow household owner to authorize another authenticated user sub."""
    try:
        return aws.add_household_member(
            household_id=household_id,
            actor_sub=current_user.sub,
            member_sub=req.member_sub,
            member_email=req.member_email,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.get("/api/households/{household_id}/bills")
def list_household_bills_endpoint(
    household_id: str,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """List uploaded bill document metadata for an authorized household."""
    try:
        docs = aws.list_bill_documents(household_id, current_user.sub)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"household_id": household_id, "documents": docs}


@app.get("/api/households/{household_id}/bills/{doc_id}/url")
def get_bill_presigned_url_endpoint(
    household_id: str,
    doc_id: str,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Issue a short-lived private S3 presigned URL strictly after verifying household ownership."""
    try:
        return aws.generate_bill_download_url(household_id, doc_id, current_user.sub, expires_in=300)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/api/sample-bills/{sample_id}/load")
def load_sample_bill(
    sample_id: str,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    sample = SAMPLE_BILLS.get(sample_id, SAMPLE_BILLS["delhi_200_cliff"])
    png_bytes = generate_sample_bill_png(sample["title"], sample["discom"], sample["bill_lines"])
    hh_id = f"hh_{uuid.uuid4().hex[:12]}"
    try:
        s3_key = aws.upload_bill_to_s3(f"{sample_id}.png", png_bytes, "image/png", household_id=hh_id)
        aws.log_event(
            "Amazon Textract",
            "AnalyzeDocument",
            f"Parsed {sample['discom']} bill: closing={sample['last_bill_closing_reading']} kWh, units={sample['last_month_units']}",
        )
        doc_id = f"doc_{uuid.uuid4().hex[:12]}"
        sample_payload = {
            **sample,
            "appliances": [],
            "bill_documents": [
                {
                    "doc_id": doc_id,
                    "s3_key": s3_key,
                    "filename": f"{sample_id}.png",
                    "content_type": "image/png",
                    "size_bytes": len(png_bytes),
                }
            ],
        }
        aws.create_household(
            owner_sub=current_user.sub,
            owner_email=current_user.email,
            initial_payload=sample_payload,
            household_id=hh_id,
        )
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {
        "household_id": hh_id,
        "doc_id": doc_id,
        "sample": sample,
        "bill_preview_base64": base64.b64encode(png_bytes).decode("ascii"),
        "ocr_engine": "Amazon Textract (Sample Bill Pipeline)" if aws.live_mode else "S3 + Textract Pipeline (Local)",
    }


@app.post("/api/upload-bill")
async def upload_bill(
    file: UploadFile = File(...),
    tariff_id: str | None = Form(None),
    user_selected_tariff: bool = Form(False),
    household_id: str | None = Form(None),
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    raw_filename = Path(file.filename or "electricity_bill.png").name
    ext = Path(raw_filename).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file type. Allowed formats: PNG, JPG, JPEG, WEBP, PDF, TXT, CSV, JSON.",
        )

    content_type = (file.content_type or "application/octet-stream").split(";")[0].strip().lower()
    if content_type and content_type not in ALLOWED_UPLOAD_CONTENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported Content-Type '{content_type}'. Allowed formats: image, PDF, TXT, CSV, JSON.",
        )

    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds maximum allowed size of {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )

    target_hh_id: str | None = (household_id or "").strip() or None
    existing_profile: dict[str, Any] | None = None
    if target_hh_id:
        try:
            existing_profile = aws.require_household_access(target_hh_id, current_user.sub)
        except AWSServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    upload_hh_id = target_hh_id or f"hh_{uuid.uuid4().hex[:12]}"
    filename = raw_filename
    try:
        s3_key = aws.upload_bill_to_s3(filename, content, content_type or "application/octet-stream", household_id=upload_hh_id)
        parsed = aws.parse_bill_bytes(s3_key, content, filename)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    requested_tariff = tariff_id.strip() if tariff_id and tariff_id.strip() else None
    if user_selected_tariff and requested_tariff:
        parsed["tariff_id"] = requested_tariff
    elif not parsed.get("discom_detected"):
        parsed["tariff_id"] = requested_tariff if requested_tariff else None

    needs_tariff_selection = parsed.get("tariff_id") is None
    parsed["needs_tariff_selection"] = needs_tariff_selection
    parsed["message"] = (
        "Could not identify DISCOM from the uploaded bill. Please select your DISCOM / State Tariff Rule manually."
        if needs_tariff_selection
        else None
    )

    doc_id = f"doc_{uuid.uuid4().hex[:12]}"
    doc_entry = {
        "doc_id": doc_id,
        "s3_key": s3_key,
        "filename": parsed["filename"],
        "content_type": content_type or "application/octet-stream",
        "size_bytes": len(content),
        "uploaded_by": current_user.sub,
    }

    try:
        if existing_profile is not None:
            docs = list(existing_profile.get("bill_documents") or [])
            docs.append(doc_entry)
            aws.save_household(
                upload_hh_id,
                {**parsed, "bill_documents": docs},
                expected_owner_sub=current_user.sub,
            )
        else:
            aws.create_household(
                owner_sub=current_user.sub,
                owner_email=current_user.email,
                initial_payload={**parsed, "bill_documents": [doc_entry]},
                household_id=upload_hh_id,
            )
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    # Avoid exposing internal S3 object key publicly; clients request short-lived presigned URL via doc_id
    safe_parsed = {k: v for k, v in parsed.items() if k != "s3_key"}
    safe_parsed["doc_id"] = doc_id
    preview_b64 = base64.b64encode(content).decode("ascii") if filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp")) else None
    return {
        "household_id": upload_hh_id,
        "doc_id": doc_id,
        "parsed": safe_parsed,
        "bill_preview_base64": preview_b64,
    }


@app.post("/api/analyze")
async def analyze(
    req: AnalyzeRequest,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    hh_id = (req.household_id or "").strip() or None
    verified_profile: dict[str, Any] | None = None
    if hh_id is not None:
        try:
            verified_profile = aws.require_household_access(hh_id, current_user.sub)
        except HouseholdAccessDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except AWSServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    units_used_so_far = float(req.current_meter_reading) - float(req.last_bill_closing_reading)
    baseline_daily = max(0.5, float(req.last_month_units) / max(1, req.billing_cycle_days))
    weather = await fetch_cold_wave_forecast(req.tariff_id, days_elapsed=req.days_elapsed)

    projection = project_monthly_curve(
        cycle_days=req.billing_cycle_days,
        days_elapsed=req.days_elapsed,
        units_used_so_far=units_used_so_far,
        baseline_daily_units=baseline_daily,
        cold_wave_multipliers=weather["multipliers"],
        tariff_id=req.tariff_id,
        sanctioned_kw=req.sanctioned_kw,
        away_days=req.away_days,
        heater_reduction_kwh_day=req.heater_reduction_kwh_day,
        geyser_reduction_kwh_day=req.geyser_reduction_kwh_day,
        heater_watts=req.heater_watts,
        heater_hours_per_night=req.heater_hours_per_night,
        geyser_extra_mins=req.geyser_extra_mins,
        heater_reduction_hours_day=req.heater_reduction_hours_day,
        geyser_reduction_mins_day=req.geyser_reduction_mins_day,
        flat_rate_override=req.flat_rate_override,
        budget_cap_units=req.budget_cap_units,
        connection_phase=req.connection_phase,
        fac_per_unit=req.fac_per_unit,
    )

    persistence_status = "saved"
    persistence_warning: str | None = None
    history_record_key: str | None = None
    try:
        if hh_id is None:
            hh_id, _ = aws.create_household(
                owner_sub=current_user.sub,
                owner_email=current_user.email,
                initial_payload={
                    "tariff_id": req.tariff_id,
                    "household_mode": req.household_mode,
                    "sanctioned_kw": req.sanctioned_kw,
                    "last_bill_closing_reading": req.last_bill_closing_reading,
                    "last_month_units": req.last_month_units,
                    "billing_cycle_days": req.billing_cycle_days,
                },
            )
        save_res = aws.record_reading_and_analysis(
            household_id=hh_id,
            request_data=req.model_dump(),
            projection=projection,
            weather=weather,
        )
        persistence_status = save_res["persistence_status"]
        history_record_key = save_res["reading_record_key"]
    except AWSServiceError as exc:
        persistence_status = "error"
        persistence_warning = str(exc)

    saved_apps = (
        list(verified_profile.get("appliances"))
        if verified_profile and isinstance(verified_profile.get("appliances"), list)
        else []
    )
    appliance_profile = (
        calculate_household_appliance_profile(
            saved_apps,
            billing_cycle_days=req.billing_cycle_days,
            meter_projected_kwh=projection["projected_bill"]["units"],
        )
        if saved_apps
        else None
    )

    return {
        "household_id": hh_id or f"hh_{uuid.uuid4().hex[:12]}",
        "units_used_so_far": round(units_used_so_far, 1),
        "weather": weather,
        "projection": projection,
        "appliance_profile": appliance_profile,
        "persistence_status": persistence_status,
        "persistence_warning": persistence_warning,
        "history_record_key": history_record_key,
    }


@app.get("/api/households/{household_id}/history")
def household_history(
    household_id: str,
    limit: int = Query(20, ge=1, le=100),
    next_token: str | None = Query(None),
    newest_first: bool = Query(False),
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        aws.require_household_access(household_id, current_user.sub)
        return aws.get_household_history(
            household_id=household_id,
            limit=limit,
            next_token=next_token,
            newest_first=newest_first,
        )
    except InvalidPaginationTokenError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/api/detective")
async def detective(
    req: DetectiveRequest,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    scoped_hh_id = (req.household_id or "").strip() or None
    verified_profile: dict[str, Any] | None = None
    if scoped_hh_id is not None:
        try:
            verified_profile = aws.require_household_access(scoped_hh_id, current_user.sub)
        except AWSServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    # Use stored authorized roommates when client does not supply explicit edits
    effective_roommates = req.roommates
    if not effective_roommates and verified_profile and isinstance(verified_profile.get("roommates"), list):
        effective_roommates = verified_profile["roommates"]

    effective_appliances: list[dict[str, Any]] | None = (
        list(verified_profile.get("appliances") or []) if verified_profile is not None else None
    )

    def _read_scoped_history(requested_hh: str, limit: int) -> dict[str, Any]:
        if not scoped_hh_id or requested_hh.strip() != scoped_hh_id:
            return {"error": "Cross-household history access denied.", "items": []}
        try:
            aws.require_household_access(scoped_hh_id, current_user.sub)
            return aws.get_household_history(
                household_id=scoped_hh_id,
                limit=min(5, max(1, int(limit))),
                newest_first=True,
            )
        except AWSServiceError:
            return {"items": []}

    try:
        result = await asyncio.to_thread(
            run_energy_detective,
            extra_daily_kwh=req.extra_daily_kwh,
            projected_units=req.projected_units,
            tariff_id=req.tariff_id,
            sanctioned_kw=req.sanctioned_kw,
            target_limit_units=req.target_limit_units,
            remaining_days=req.remaining_days,
            heater_hours_per_night=req.heater_hours_per_night,
            heater_watts=req.heater_watts,
            geyser_extra_mins=req.geyser_extra_mins,
            kettle_or_iron_uses_per_day=req.kettle_or_iron_uses_per_day,
            ac_switched_off=req.ac_switched_off,
            household_mode=req.household_mode,
            roommates=effective_roommates,
            billing_cycle_days=req.billing_cycle_days,
            flat_rate_override=req.flat_rate_override,
            household_id=scoped_hh_id,
            question=req.question,
            has_measured_reading=req.has_measured_reading,
            units_used_so_far=req.units_used_so_far,
            days_elapsed=req.days_elapsed,
            baseline_daily_kwh=req.baseline_daily_kwh,
            projected_bill_inr=req.projected_bill_inr,
            potential_savings_inr=req.potential_savings_inr,
            weather_summary=req.weather_summary,
            whatif_summary=req.whatif_summary,
            cold_wave_multipliers=req.cold_wave_multipliers,
            history_reader=_read_scoped_history if scoped_hh_id else None,
            connection_phase=req.connection_phase,
            fac_per_unit=req.fac_per_unit,
            configured_appliances=effective_appliances,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Record sanitized metadata only (never log raw user question or private details)
    aws.log_event(
        "Amazon Bedrock" if result["mode"] == "bedrock_agent" else "Strands Agents SDK",
        "EnergyDetective",
        (
            f"mode={result['mode']}, tools={len(result['tools_used'])}"
            if not result["fallback_used"]
            else f"mode=fallback ({result.get('fallback_reason') or 'offline'})"
        ),
    )
    return result


@app.post("/api/alerts/trigger")
def trigger_alert(
    req: AlertRequest,
    current_user: AuthUser = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        aws.require_household_access(req.household_id, current_user.sub)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    contact = req.contact_email.strip() if req.contact_email and req.contact_email.strip() else None
    if contact:
        is_admin = "admin" in current_user.roles or "admins" in current_user.groups
        if not is_admin and (not current_user.email or contact.lower() != current_user.email.lower()):
            raise HTTPException(
                status_code=403,
                detail="Cannot subscribe an email address belonging to another user.",
            )

    cliff_msg = f"around Day {req.cliff_day}" if req.cliff_day else "soon"
    subject = f"BijliGuard Alert: Slab Jump Risk ({int(req.projected_units)} units projected)"
    message = (
        f"[BijliGuard Watchdog - EventBridge + SNS]\n"
        f"Tariff: {req.tariff_name}\n"
        f"Your current pace + cold-wave forecast projects {req.projected_units:.0f} units, "
        f"crossing the {req.cliff_limit_units:.0f}-unit threshold {cliff_msg}.\n"
        f"Estimated bill: ₹{req.projected_bill_inr:.0f}.\n"
        f"Tip: Use BijliGuard What-If sliders to save up to ₹{req.potential_savings_inr:.0f} before cycle end."
    )
    aws.log_event("Amazon EventBridge", "InvokeWatchdog", f"Evaluated cold-wave trigger for user {_mask_short(current_user.sub)}")
    try:
        sns_res = aws.publish_slab_alert(subject=subject, message=message, contact=contact)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"status": "sent", "alert": sns_res}


def _mask_short(val: str) -> str:
    import hashlib
    return hashlib.sha256(val.encode("utf-8")).hexdigest()[:8].upper()


@app.get("/api/aws-logs")
def aws_logs(_admin_user: AuthUser = Depends(require_admin_user)) -> dict[str, Any]:
    aws.ensure_ready()
    return {
        "aws_mode": "Live AWS" if aws.live_mode else "Local AWS (boto3 + Moto + Strands Agents)",
        "logs": aws.activity_log,
    }


@app.get("/api/bill-calc")
def quick_bill_calc(
    units: float = Query(..., ge=0, le=50000),
    tariff_id: str = "DELHI_BSES",
    sanctioned_kw: float = Query(2.0, gt=0),
    billing_cycle_days: int = Query(30, ge=1, le=65),
    connection_phase: int | None = None,
    fac_per_unit: float | None = None,
) -> dict[str, Any]:
    if tariff_id not in TARIFF_REGISTRY:
        raise HTTPException(status_code=422, detail=f"Unknown tariff_id '{tariff_id}'.")
    try:
        return calculate_bill(
            units=units,
            sanctioned_kw=sanctioned_kw,
            tariff_id=tariff_id,
            billing_cycle_days=billing_cycle_days,
            connection_phase=connection_phase,
            fac_per_unit=fac_per_unit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
