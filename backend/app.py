"""BijliGuard FastAPI backend powering Bill OCR, Cold-Wave Slab Projection, Strands Detective, and AWS SDK services."""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from agent_detective import run_energy_detective
from aws_services import AWSContext, AWSServiceError, InvalidPaginationTokenError, generate_sample_bill_png
from tariff_engine import TARIFF_REGISTRY, calculate_bill, list_tariffs, project_monthly_curve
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
    allow_methods=["GET", "POST", "OPTIONS"],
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

    @model_validator(mode="after")
    def validate_meter_and_cycle(self) -> "AnalyzeRequest":
        if not self.tariff_id or not self.tariff_id.strip():
            raise ValueError("Please select your DISCOM / State Tariff Rule before analyzing.")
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

    @model_validator(mode="after")
    def validate_detective_request(self) -> "DetectiveRequest":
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
    household_id: str = "demo-household"
    contact_email: str | None = None
    tariff_name: str
    projected_units: float
    cliff_limit_units: float
    cliff_day: int | None = None
    projected_bill_inr: float
    potential_savings_inr: float


@app.get("/api/health")
def health() -> dict[str, Any]:
    aws.ensure_ready()
    missing_env = aws.missing_live_env_vars()
    return {
        "status": "degraded" if missing_env else "ok",
        "aws_mode": "Live AWS" if aws.live_mode else "Local AWS (boto3 + Moto + Strands Agents)",
        "missing_env_vars": missing_env,
        "resources": {
            "s3_bucket": aws.bills_bucket or None,
            "dynamodb_table": aws.households_table or None,
            "sns_topic_arn": aws.topic_arn or None,
            "eventbridge_rule": "BijliGuardDailyColdWaveWatchdog",
        },
        "recent_aws_logs": aws.activity_log[:12],
    }


@app.get("/api/tariffs")
def tariffs() -> dict[str, Any]:
    return {"tariffs": list_tariffs()}


@app.get("/api/sample-bills")
def get_sample_bills() -> dict[str, Any]:
    return {"samples": list(SAMPLE_BILLS.values())}


@app.post("/api/sample-bills/{sample_id}/load")
def load_sample_bill(sample_id: str) -> dict[str, Any]:
    sample = SAMPLE_BILLS.get(sample_id, SAMPLE_BILLS["delhi_200_cliff"])
    png_bytes = generate_sample_bill_png(sample["title"], sample["discom"], sample["bill_lines"])
    try:
        s3_key = aws.upload_bill_to_s3(f"{sample_id}.png", png_bytes, "image/png")
        aws.log_event(
            "Amazon Textract",
            "AnalyzeDocument",
            f"Parsed {sample['discom']} bill: closing={sample['last_bill_closing_reading']} kWh, units={sample['last_month_units']}",
        )
        household_id = f"hh_{sample_id}"
        aws.save_household(household_id, sample)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {
        "household_id": household_id,
        "sample": sample,
        "s3_key": s3_key,
        "bill_preview_base64": base64.b64encode(png_bytes).decode("ascii"),
        "ocr_engine": "Amazon Textract (Sample Bill Pipeline)" if aws.live_mode else "S3 + Textract Pipeline (Local)",
    }


@app.post("/api/upload-bill")
async def upload_bill(
    file: UploadFile = File(...),
    tariff_id: str | None = Form(None),
    user_selected_tariff: bool = Form(False),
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

    filename = raw_filename
    try:
        s3_key = aws.upload_bill_to_s3(filename, content, content_type or "application/octet-stream")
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

    household_id = f"hh_{uuid.uuid4().hex[:8]}"
    try:
        aws.save_household(household_id, parsed)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    preview_b64 = base64.b64encode(content).decode("ascii") if filename.lower().endswith((".png", ".jpg", ".jpeg", ".webp")) else None
    return {
        "household_id": household_id,
        "parsed": parsed,
        "bill_preview_base64": preview_b64,
    }


@app.post("/api/analyze")
async def analyze(req: AnalyzeRequest) -> dict[str, Any]:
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
    )

    hh_id = req.household_id or f"hh_{req.tariff_id.lower()}"
    persistence_status = "saved"
    persistence_warning: str | None = None
    history_record_key: str | None = None
    try:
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

    return {
        "household_id": hh_id,
        "units_used_so_far": round(units_used_so_far, 1),
        "weather": weather,
        "projection": projection,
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
) -> dict[str, Any]:
    try:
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
async def detective(req: DetectiveRequest) -> dict[str, Any]:
    scoped_hh_id = (req.household_id or f"hh_{req.tariff_id.lower()}").strip()

    def _read_scoped_history(requested_hh: str, limit: int) -> dict[str, Any]:
        if requested_hh.strip() != scoped_hh_id:
            return {"error": "Cross-household history access denied.", "items": []}
        try:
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
            roommates=req.roommates,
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
            history_reader=_read_scoped_history,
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
def trigger_alert(req: AlertRequest) -> dict[str, Any]:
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
    aws.log_event("Amazon EventBridge", "InvokeWatchdog", f"Evaluated cold-wave trigger for {req.household_id}")
    try:
        sns_res = aws.publish_slab_alert(subject=subject, message=message, contact=req.contact_email)
    except AWSServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    return {"status": "sent", "alert": sns_res}


@app.get("/api/aws-logs")
def aws_logs() -> dict[str, Any]:
    aws.ensure_ready()
    return {
        "aws_mode": "Live AWS" if aws.live_mode else "Local AWS (boto3 + Moto + Strands Agents)",
        "logs": aws.activity_log,
    }


@app.get("/api/bill-calc")
def quick_bill_calc(units: float, tariff_id: str = "DELHI_BSES", sanctioned_kw: float = 2.0) -> dict[str, Any]:
    return calculate_bill(units=units, sanctioned_kw=sanctioned_kw, tariff_id=tariff_id)
