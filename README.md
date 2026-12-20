# BijliGuard — Winter Heater & Geyser Slab-Jump Predictor

Built for **Winter Hacks (Event 03 · Bharat Builds Tour — WeMakeDevs × AWS Builder Center)**.

**BijliGuard** helps Indian homeowners, shared flatmates, and PG tenants catch winter electricity bill spikes *mid-month* before they cross expensive DISCOM tariff slabs or lose government subsidies (like Delhi's 200-unit free electricity cliff).

---

## Why BijliGuard?
* **Zero Daily Manual Logging:** Upload last month's electricity bill once (`Amazon S3` + `Amazon Textract`) and enter/check your 5-digit meter reading just 2–3 times a month.
* **Cold-Wave Forecast Modeling:** Fetches live 7-day night temperatures from **Open-Meteo** to forecast extra heater/geyser surge before it hits your bill.
* **User-Selectable "My Appliances" & Consumption Profiling:** Select only the appliances your household actually owns (12 appliance categories with editable wattage, quantity, daily hours, and monthly days), view Recharts **Estimated Appliance Consumption** rankings, and compare estimates against actual meter readings without double-counting bills.
* **AI "Energy Detective" (`Strands Agents` + `Amazon Bedrock`):** Reconciles household electricity spikes against your selected appliances only (never assuming unselected equipment like AC), catches potential unexplained standby loads, enforces household privacy/safety guardrails, and falls back deterministically offline.
* **Data-Driven Indian Tariff Engine:** Supports **Delhi (BSES/TPDDL 200-unit cliff)**, **UP (UPPCL)**, **Punjab (PSPCL)**, **Maharashtra (MSEDCL MERC Case No. 75 of 2025 with separate fixed, energy, wheeling, duty & FAC)**, and **PG Sub-Meter Flat Rates** via declarative JSON rules—plus **Shared Flatmate Fair-Split** over actual billing cycles.
* **Proactive Watchdog (`EventBridge` + `Amazon SNS`):** Automatically alerts households before crossing a tariff cliff.

---

## Dashboard Preview

<table>
  <tr>
    <td width="50%">
      <strong>Home Overview &amp; Usage Forecast</strong><br/>
      <img src="docs/screenshots/home_dashboard.png" alt="BijliGuard Home Dashboard showing estimated bill, units used, and usage projection chart" />
    </td>
    <td width="50%">
      <strong>Save Electricity &amp; Ask BijliGuard</strong><br/>
      <img src="docs/screenshots/save_electricity_ai.png" alt="BijliGuard What-If sliders and grounded Ask BijliGuard assistant" />
    </td>
  </tr>
  <tr>
    <td width="50%">
      <strong>Bill Upload &amp; Breakdown</strong><br/>
      <img src="docs/screenshots/bills_upload.png" alt="BijliGuard My Bills upload card and previous bill summary" />
    </td>
    <td width="50%">
      <strong>Flatmate Fair-Split</strong><br/>
      <img src="docs/screenshots/flatmate_split.png" alt="BijliGuard Shared Flatmate Fair-Split table" />
    </td>
  </tr>
</table>

<p align="center">
  <strong>Mobile Responsive View — My Appliances &amp; Consumption Ranking</strong><br/>
  <img src="docs/screenshots/mobile_appliances.png" alt="BijliGuard Mobile My Appliances and Recharts bar chart" width="320" />
</p>

---

## AWS Architecture

```text
[React + Tailwind + Recharts UI (Auth Session Gate)]
        │
        ▼
[API Gateway (Cognito JWT Authorizer) + AWS Lambda / FastAPI (template.yaml)]
        ├──► [Amazon Cognito]       (User Pool sign-up/login + RS256 JWKS + Admins group)
        ├──► [Amazon S3]            (Private household-scoped bill objects + SSE-AES256 + 300s presigned URLs)
        ├──► [Amazon Textract]      (Extracts DISCOM, readings & units from uploaded bills)
        ├──► [Strands Agents SDK]   (Owner-scoped Energy Detective tools + Bedrock LLM coaching)
        ├──► [Amazon DynamoDB]      (Single-table USER# ownership index, PROFILE, READING#, ANALYSIS#, ALERT#)
        └──► [EventBridge + SNS]    (Daily cold-wave watchdog & proactive slab-jump alerts)
```

* **Local & Live AWS Dual Mode:** Runs seamlessly on any laptop with `boto3` + `Moto` (local S3, DynamoDB, SNS, EventBridge emulation) + **`Strands Agents`** (AWS open-source SDK), and switches automatically to **Live AWS** (`Textract`, `S3`, `DynamoDB`, `SNS`, `Bedrock`) when AWS credentials are configured or deployed via `sam deploy` (`template.yaml`).

---

## Quick Start: Clone & Run on Your PC

> Anyone cloning this repository can run the entire BijliGuard app locally in **Moto offline AWS mode** (no AWS credit card or keys needed). Every installed dependency is listed in [`DEPENDENCIES.md`](DEPENDENCIES.md), [`backend/requirements-dev.txt`](backend/requirements-dev.txt), [`backend/requirements-lock.txt`](backend/requirements-lock.txt), and [`frontend/package.json`](frontend/package.json).

### Prerequisites
* **Git**
* **Python 3.10+** (developed on Python 3.14; Lambda `template.yaml` targets Linux `python3.12`)
* **Node.js 18+** and **npm**

### Option A: One-Command Setup (Recommended)

**Windows (PowerShell):**
```powershell
git clone https://github.com/allenthavar624-wq/Aws.git
cd Aws
.\setup.ps1
.\start.ps1
```

**macOS / Linux:**
```bash
git clone https://github.com/allenthavar624-wq/Aws.git
cd Aws
chmod +x setup.sh
./setup.sh
```
Then run backend and frontend in two terminals (see Option B step 2 & 3), and open **http://localhost:5173**.

---

### Option B: Manual Step-by-Step PC Setup

#### 1. Clone the repository
```bash
git clone https://github.com/allenthavar624-wq/Aws.git
cd Aws
```

#### 2. Install & start Backend (`FastAPI` + `Moto` + `Strands Agents`)
`backend/requirements.txt` holds Lambda production dependencies, [`backend/requirements-dev.txt`](backend/requirements-dev.txt) adds local server/Moto/test packages (`uvicorn`, `moto`, `pytest`, `PyYAML`), and [`backend/requirements-lock.txt`](backend/requirements-lock.txt) contains exact pinned versions.

**Windows PowerShell:**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m uvicorn app:app --reload --port 8000
```

**macOS / Linux:**
```bash
cd backend
python3 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install -r requirements-dev.txt
./.venv/bin/python -m uvicorn app:app --reload --port 8000
```

Backend health check runs at **http://127.0.0.1:8000/api/health**.

#### 3. Install & start Frontend (`React 19` + `Vite` + `Tailwind` + `Recharts`)
Open a second terminal in the repository root:
```powershell
cd frontend
npm ci
npm run dev
```

Open **http://localhost:5173** in your browser (`vite.config.ts` proxies `/api/*` requests directly to `http://127.0.0.1:8000`).

#### 4. Try It Right Away
* Sign in or create a local-dev account (when launched with [`start.ps1`](start.ps1), opt-in local development authentication is automatically enabled; for manual `uvicorn` startup set `$env:LOCAL_AUTH_ENABLED="true"` and `$env:LOCAL_AUTH_SECRET` to a random 32+ character string — disabled unconditionally in live AWS mode where Amazon Cognito handles auth).
* Click any built-in **Sample Bill** preset (Delhi BSES 200-unit cliff, Noida Shared Flat, or PG Sub-Meter), or upload a ready-to-test sample bill from [`demo_bills/`](demo_bills/) — including [`delhi_bses_nov_2026.txt`](demo_bills/delhi_bses_nov_2026.txt) / `.png`, [`punjab_pspcl_nov_2026.txt`](demo_bills/punjab_pspcl_nov_2026.txt), and [`maha_msedcl_nov_2026.txt`](demo_bills/maha_msedcl_nov_2026.txt) — then enter your current 5-digit meter reading and days elapsed.
* Navigate across the 5-tab consumer dashboard (**Home**, **My Usage**, **Save Electricity**, **My Bills**, **Settings**).
* In **My Usage**, select only the appliances you own in **My Appliances**, customize wattage/quantity/hours/days, save them to DynamoDB (`Save Appliances`), and inspect the **Estimated Appliance Consumption** Recharts breakdown alongside your meter chart and saved reading history (persisted across page reloads).
* Ask questions in **Ask BijliGuard** (`Save Electricity` tab — runs in verified Deterministic Fallback mode locally unless `BEDROCK_MODEL_ID` + AWS Bedrock access are configured).
* Adjust **What-If** heater/geyser sliders, test **Shared Flatmate Fair-Split** (with 1-click **Copy WhatsApp summary**), inspect **Saved Meter Reading History**, generate short-lived bill download links, or trigger a simulated **SNS Slab Alert**.

#### 5. Run All Tests & Checks
```powershell
# Backend test suite (143 tests across Batches 2A-5A.1)
cd backend
.\.venv\Scripts\python.exe -m pytest -v tests/

# Frontend TypeScript check & production bundle
cd ..\frontend
npx tsc --noEmit
npm run build
```

* **Local vs Live AWS Mode:** By default locally (without `AWS_LAMBDA_FUNCTION_NAME` or `AWS_MODE=live`), BijliGuard uses **Moto** (`boto3` in-memory emulation) for S3, DynamoDB, SNS, and EventBridge.
* Set `AWS_MODE=local` (or `BIJLIGUARD_FORCE_LOCAL=1`) to force Moto even if AWS CLI credentials exist in your shell.
* Set `AWS_MODE=live` **only** when targeting real provisioned AWS resources; live mode fails explicitly rather than silently falling back to Moto.

### Optional AWS Deployment Tools (Cloud Deploy Only)
* **AWS Account** (with an IAM deployer user/role — avoid root credentials)
* **AWS CLI v2** and **AWS SAM CLI**
* **Docker Desktop** (recommended on Windows so `sam build --use-container` builds Linux-compatible wheels for `pillow` and `pydantic-core` matching Lambda `python3.12`)

#### Installing AWS CLI and SAM CLI on Windows
If `aws` or `sam` is not installed yet:
```powershell
winget install Amazon.AWSCLI
winget install Amazon.SAMCLI
# Verify in a new terminal:
aws --version
sam --version
```
*(Or download the official Windows `.msi` installers from AWS Documentation for AWS CLI v2 and AWS SAM CLI.)*

---

## AWS Deployment Preparation

> **Note:** Follow every step below in your own AWS account when ready to deploy. See **Security & Authorization Blockers** before exposing the stack publicly.

### 1. Recommended AWS Region
* **`ap-south-1` (Mumbai)** — lowest latency for Indian households and Open-Meteo server-side calls; default in `samconfig.toml`.
* Note on **Amazon Bedrock**: if enabling optional `BEDROCK_MODEL_ID` live LLM summaries in `Strands Agents`, verify that your chosen model ID is enabled in your target region or use an allowed cross-region inference profile. Leave `BEDROCK_MODEL_ID` blank to use deterministic Strands tool summaries.

### 2. Environment Variables
Reference placeholders in [`.env.example`](.env.example):

| Variable | Side | Purpose |
|---|---|---|
| `AWS_REGION` / `AWS_DEFAULT_REGION` | Backend | AWS region (e.g. `ap-south-1`) |
| `AWS_MODE` | Backend | `local` (Moto) or `live` (real AWS; set to `live` in `template.yaml`) |
| `BILLS_BUCKET` | Backend | S3 bucket name (`!Ref BillsBucket` in SAM) |
| `HOUSEHOLDS_TABLE` | Backend | DynamoDB single-table name (`!Ref HouseholdsTable` in SAM) |
| `ALERTS_TOPIC_ARN` | Backend | SNS topic ARN (`!Ref SlabAlertsTopic` in SAM) |
| `ALLOWED_ORIGINS` | Backend | Comma-separated allowed frontend origins (no `*` with credentials) |
| `COGNITO_USER_POOL_ID` | Backend | Amazon Cognito User Pool ID (`!Ref BijliGuardUserPool` in SAM) |
| `COGNITO_CLIENT_ID` | Backend | Amazon Cognito App Client ID (`!Ref BijliGuardUserPoolClient` in SAM) |
| `COGNITO_REGION` | Backend | Cognito User Pool region (defaults to `AWS_REGION`) |
| `LOCAL_AUTH_ENABLED` | Backend | `false` in `template.yaml` and unconditionally disabled in live AWS mode; set `true` only locally |
| `LOCAL_AUTH_SECRET` | Backend | Env-provided HMAC secret (>=16 chars) used strictly for local dev tokens |
| `BEDROCK_MODEL_ID` | Backend | Optional Bedrock model ID for Strands Agent |
| `VITE_API_BASE_URL` | Frontend build | Deployed API Gateway base URL without trailing slash (e.g. `https://abc123.execute-api.ap-south-1.amazonaws.com/prod`) |

### 3. DynamoDB Schema & Migration Note
`HouseholdsTable` (`template.yaml`) uses a composite key single-table design:
* **Partition Key (`HASH`):** `household_id` (`String`)
* **Sort Key (`RANGE`):** `record_key` (`String`)
  * `HOUSEHOLD#<id>` + `PROFILE` — household metadata, `owner_sub`, `member_subs`, private `bill_documents`, user-selected `appliances`, & latest snapshot
  * `HOUSEHOLD#<id>` + `READING#<utc_iso_timestamp>` — immutable chronological meter readings
  * `HOUSEHOLD#<id>` + `ANALYSIS#<utc_iso_timestamp>` — linked analysis snapshot
  * `HOUSEHOLD#<id>` + `ALERT#<fingerprint>` — idempotent EventBridge watchdog lock (`PENDING` / `SENT` / `FAILED`)
  * `USER#<sub>` + `HOUSEHOLD#<id>` — per-user household membership index enabling `GET /api/households` via `Query` (zero `Scan`)
  * `AUTH_USER#<email>` / `AUTH_REVOKED#<jti>` — local-dev-only auth accounts and rotated/revoked refresh token JTIs (never populated when `AWS_MODE=live`)

* **Migration warning:**
  1. If you previously deployed an older BijliGuard table without sort key `record_key`, deploy the composite table schema and copy records with `record_key = "PROFILE"`.
  2. Any legacy pre-Batch-4C `PROFILE` item lacking `owner_sub` fails closed (`403`) on interactive API endpoints until an administrator explicitly assigns `owner_sub`, `member_subs`, and a matching `USER#<owner_sub>` membership item; EventBridge `DailyColdWaveWatchdog` continues scanning `PROFILE` records independently without interactive user auth.

### 4. Frontend Hosting Architecture (Recommended)
Static Vite bundles (`frontend/dist`) should be hosted separately on **Amazon S3 + CloudFront** (with Origin Access Control, OAC) or **AWS Amplify Hosting**:
1. Build with the deployed API Gateway URL injected at build time:
   ```powershell
   cd frontend
   $env:VITE_API_BASE_URL="https://<api-id>.execute-api.ap-south-1.amazonaws.com/prod"
   npm ci
   npx tsc --noEmit
   npm run build
   ```
2. Configure **SPA fallback routing** (`403` / `404` -> `/index.html` returning HTTP `200`) on CloudFront or Amplify so direct refreshes on nested paths work cleanly.
3. Pass your CloudFront/Amplify HTTPS origin URL to the SAM `AllowedOrigin` parameter during deploy so both API Gateway CORS and FastAPI `ALLOWED_ORIGINS` match.

### 5. Build & Validate Commands (Run Before Deploying)
From the repository root:
```powershell
# 1. Authenticate AWS CLI
aws configure

# 2. Validate template & lint CloudFormation/SAM rules
sam validate --lint

# 3. Build Lambda package inside Python 3.12 container (recommended on Windows)
sam build --use-container
```

### 6. Manual Deployment Command (Do NOT Run Automated/Unreviewed)
```powershell
sam deploy --guided --parameter-overrides "AllowedOrigin=https://your-frontend.example.com"
```
Subsequent updates using [`samconfig.toml`](samconfig.toml):
```powershell
sam deploy --parameter-overrides "AllowedOrigin=https://your-frontend.example.com"
```

---

## Post-Deployment Verification

Replace `<API_URL>` with the `ApiUrl` output from `sam deploy` (without trailing slash) and `<WATCHDOG_FN>` with `WatchdogFunctionName`:

1. **Health Check**
   ```powershell
   curl.exe -s "<API_URL>/api/health"
   ```
   Expected: HTTP `200` with `"status": "ok"`, `"aws_mode": "Live AWS"`, `"missing_env_vars": []`.

2. **Sample Bills & Tariff Rules**
   ```powershell
   curl.exe -s "<API_URL>/api/sample-bills"
   ```
   Expected: HTTP `200` listing sample DISCOM presets (`delhi_200_cliff`, `noida_shared_flat`, `pg_submeter`).

3. **Bill Upload (S3 + Size/Type Validation + Textract)**
   ```powershell
   curl.exe -s -X POST "<API_URL>/api/upload-bill" -F "file=@sample_bill.txt"
   ```
   Expected: HTTP `200` returning `household_id` and `parsed` fields; invalid file extensions return HTTP `400`; uploads >5 MB return HTTP `413`.

4. **Meter Reading Analysis & DynamoDB History**
   ```powershell
   curl.exe -s -X POST "<API_URL>/api/analyze" -H "Content-Type: application/json" -d "{\"household_id\":\"hh_verify_1\",\"tariff_id\":\"DELHI_BSES\",\"last_bill_closing_reading\":14380,\"last_month_units\":155,\"current_meter_reading\":14502,\"days_elapsed\":14,\"billing_cycle_days\":30}"
   curl.exe -s "<API_URL>/api/households/hh_verify_1/history"
   ```
   Expected: `/api/analyze` returns `"persistence_status": "saved"` and `"history_record_key": "READING#..."`; `/history` returns that saved reading chronologically.

5. **SNS Slab Alert Trigger**
   ```powershell
   curl.exe -s -X POST "<API_URL>/api/alerts/trigger" -H "Content-Type: application/json" -d "{\"household_id\":\"hh_verify_1\",\"tariff_name\":\"Delhi BSES\",\"projected_units\":260,\"cliff_limit_units\":200,\"cliff_day\":23,\"projected_bill_inr\":1150,\"potential_savings_inr\":600}"
   ```
   Expected: HTTP `200` with `"status": "sent"` and an SNS `message_id`.

6. **EventBridge Watchdog Invocation**
   ```powershell
   aws lambda invoke --function-name "<WATCHDOG_FN>" --payload "{}" out.json
   Get-Content out.json
   ```
   Expected: `"statusCode": 200` with `scanned_profiles`, `notified`, `skipped`, and `errors: []`.

### Troubleshooting
* **HTTP 500 `Missing required environment variable`:** Ensure all `BILLS_BUCKET`, `HOUSEHOLDS_TABLE`, `ALERTS_TOPIC_ARN` values come from SAM `Globals.Function.Environment.Variables`.
* **HTTP 403 `AccessDenied`:** Inspect Lambda execution role policies in `template.yaml` and verify stack deployed cleanly with `CAPABILITY_IAM`.
* **Binary import error (`pillow` / `pydantic_core`) on Lambda:** Rebuild using `sam build --use-container` so Linux `x86_64` wheels are compiled instead of Windows binaries.

---

## Authentication, Authorization & Security Architecture (Batch 4C)

* **Production Identity & Access Control:**
  * [`template.yaml`](template.yaml) provisions an **Amazon Cognito User Pool** (`BijliGuardUserPool`), public SPA **UserPoolClient** (`BijliGuardUserPoolClient`), and an `admins` **UserPoolGroup** (`BijliGuardAdminsGroup`), enforced at API Gateway via `CognitoAuthorizer` (with `aws.cognito.signin.user.admin` scope).
  * FastAPI performs defense-in-depth JWT verification in [`backend/auth.py`](backend/auth.py) (`RS256` signature via Cognito JWKS, `exp`, `iss`, `client_id` / `aud`, `token_use`), unconditionally disabling local dev auth in live AWS / Lambda environments.
* **Protected Endpoint Matrix:**
  * **Public (`Authorizer: NONE`):** `GET /api/health` (sanitized; no logs/ARNs), `GET /api/auth/config`, `GET /api/tariffs`, `GET /api/sample-bills`, `GET /api/bill-calc`, plus local-dev-only `/api/auth/{register,login,refresh}` (`403` in live mode).
  * **Authenticated Owner / Member Required (`401` missing/invalid JWT, uniform `403` non-owner/non-existent ID):** `GET/POST /api/households`, `GET /api/appliances/catalog`, `POST /api/households/{id}/members` (owner-only), `GET/PUT /api/households/{id}/appliances`, `GET /api/households/{id}/bills`, `GET /api/households/{id}/bills/{doc_id}/url` (300s presigned S3 GET URL), `GET /api/households/{id}/history`, `POST /api/sample-bills/{id}/load`, `POST /api/upload-bill`, `POST /api/analyze`, `POST /api/detective`, `POST /api/alerts/trigger` (also blocks subscribing another user's email for non-admins).
  * **Admin Role / Cognito `admins` Group Only (`403` for normal users):** `GET /api/aws-logs`.
* **S3, Upload & Agent Safeguards:**
  * S3 `BillsBucket` enforces `PublicAccessBlockConfiguration` and SSE-S3 `AES256` encryption; objects are stored privately under `households/<hh_id>/bills/<uuid>_<sanitized_name>` and never exposed via permanent public URLs.
  * `/api/upload-bill` validates allowed extensions/MIME types, sanitizes path-traversal characters, and enforces a 5 MB upload size limit.
  * Strands Energy Detective scopes `history_reader` and `_validate_agent_output` in Python to the authenticated caller's verified `household_id`.
* **Live AWS Verification Notice:** All Cognito JWT checks (expired tokens, `iss`/`client_id` mismatch, RS256 JWKS verification) and S3/DynamoDB isolation tests are verified via automated tests using mocked RSA JWK keys and Moto; deploy `template.yaml` and verify end-to-end against live Cognito/API Gateway in your AWS account before public launch.

---

## Repository Structure
```text
Aws/
├── template.yaml              # AWS SAM Infrastructure-as-Code template
├── samconfig.toml             # Non-secret SAM CLI build/deploy defaults
├── amplify.yml                # AWS Amplify monorepo frontend build config
├── .env.example               # Safe placeholder environment variables
├── DEPENDENCIES.md            # Complete manifest of all installed Python & npm packages
├── AI_EVALUATION_REPORT.md    # Batch 4D mocked Strands AI quality & safety evaluation summary
├── docs/screenshots/          # Verified desktop & mobile dashboard UI screenshots
├── setup.ps1                  # One-command Windows dependency installer
├── setup.sh                   # One-command macOS/Linux dependency installer
├── start.ps1                  # Portable Windows launcher (starts backend + frontend)
├── demo_bills/                # Ready-to-upload sample bills (Delhi BSES, Punjab PSPCL, Maharashtra MSEDCL)
├── backend/
│   ├── app.py                 # FastAPI API, upload guards, CORS, appliances & /api/detective Q&A
│   ├── auth.py                # Cognito RS256 JWKS verification & opt-in local dev JWTs
│   ├── tariff_engine.py       # Declarative JSON slab projector & appliance consumption profiler
│   ├── tariffs.json           # Verified DISCOM tariff configs + PG sub-meter mode
│   ├── weather.py             # Live Open-Meteo 7-day cold-wave forecast fetcher
│   ├── aws_services.py        # boto3 S3, DynamoDB, Textract, SNS & EventBridge integration
│   ├── agent_detective.py     # Strands Agents SDK + Bedrock Energy Detective & Fair-Split tools
│   ├── lambda_handler.py      # AWS Lambda / Mangum entrypoint
│   ├── watchdog_handler.py    # EventBridge scheduled cold-wave watchdog
│   ├── tests/                 # Automated pytest suite across Batches 2A–5A.1 (143 tests)
│   ├── requirements.txt       # Pinned-range Lambda runtime dependencies
│   ├── requirements-dev.txt   # Local dev & test dependencies (uvicorn, moto, pytest, PyYAML)
│   ├── requirements-lock.txt  # Exact frozen Python environment snapshot
│   └── .samignore             # Excludes venv, tests, git, .env, local DBs from Lambda
└── frontend/                  # Vite + React 19 + TypeScript + Tailwind + Recharts dashboard (5 tabs + My Appliances)
```

---

## AI Tool Disclosure
* **AI Coding Assistant Used:** Antigravity (AI pair programming assistant) was used to help scaffold and audit this repository.
* **Runtime AI SDK:** AWS open-source **`strands-agents`** SDK powers the Energy Detective tool execution and optional Bedrock LLM coaching.
