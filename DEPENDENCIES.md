# BijliGuard Installed Dependencies & Packages Manifest

This file lists **every backend Python package and frontend Node.js package** installed and used in BijliGuard so anyone cloning this repository can recreate the exact working environment on their PC.

---

## Quick Reinstall Commands

### Windows PowerShell (Recommended)
```powershell
.\setup.ps1
```

### macOS / Linux
```bash
chmod +x setup.sh
./setup.sh
```

### Or Install Manually Using These Dependency Files
* **Backend (dev + local Moto AWS + tests):** [`backend/requirements-dev.txt`](backend/requirements-dev.txt)
* **Backend exact frozen package versions:** [`backend/requirements-lock.txt`](backend/requirements-lock.txt)
* **Backend Lambda-only production packages:** [`backend/requirements.txt`](backend/requirements.txt)
* **Frontend exact npm packages & lockfile:** [`frontend/package.json`](frontend/package.json) & [`frontend/package-lock.json`](frontend/package-lock.json)

---

## 1. Runtime Versions Used During Development

| Runtime | Version Verified | Notes |
|---|---|---|
| Python (Local PC) | `3.14.5` | `3.10+` works locally; AWS SAM `template.yaml` targets Linux `python3.12` |
| Node.js | `v24.19.0` | `18+` supported |
| npm | `11.17.0` | `npm ci` reproduces exact `frontend/package-lock.json` versions |

---

## 2. Backend Python Packages (`backend/`)

### Direct & Top-Level Dependencies

| Package | Version Constraint (`requirements-dev.txt` / `requirements.txt`) | Installed Locally (`.venv`) | Role in BijliGuard |
|---|---|---|---|
| `fastapi` | `>=0.115.0,<1.0.0` | `0.168.3` | REST API (`/api/health`, `/api/upload-bill`, `/api/analyze`, `/api/detective`, `/api/households/{id}/appliances`, `/api/households/{id}/history`, `/api/alerts/trigger`) |
| `uvicorn` | `>=0.32.0,<1.0.0` | `0.58.0` | Local ASGI web server |
| `boto3` | `>=1.35.0,<2.0.0` | `1.45.3` | AWS SDK for S3, DynamoDB, SNS, EventBridge, Textract |
| `moto[s3,dynamodb,sns,events]` | `>=5.0.0,<6.0.0` | `5.2.7` | Local AWS emulation so project runs with zero AWS credentials |
| `strands-agents` | `>=1.0.0,<2.0.0` | `1.70.0` | Strands Agents SDK (`Agent`, `@tool`, `BedrockModel`, `Limits`) powering Energy Detective |
| `httpx` | `>=0.27.0,<1.0.0` | `0.29.0` | Async client for live Open-Meteo 7-day weather & baseline temperature fetch |
| `python-multipart` | `>=0.0.12,<1.0.0` | `0.0.36` | Multipart form handling for electricity bill file uploads |
| `pydantic` | `>=2.9.0,<3.0.0` | `2.14.4` | Request schema & validator enforcement |
| `pillow` | `>=11.0.0,<14.0.0` | `13.0.0` | Generates demo electricity bill `.png` images |
| `pytest` | `>=8.0.0,<10.0.0` | `9.2.0` | Unit, regression & security test suite (`143` tests across Batches 2A–5A.1) |
| `PyYAML` | `>=6.0,<7.0` | `6.0.5` | Static validation of `template.yaml` in deployment readiness tests |
| `PyJWT` | `>=2.9.0,<3.0.0` | `2.15.1` | Cognito RS256 JWKS JWT verification & opt-in local-dev HS256 JWT tokens |
| `cryptography` | `>=43.0.0,<52.0.0` | `51.0.1` | RSA public-key / JWK signature verification backing `PyJWT` |
| `mangum` *(Lambda deploy)* | `>=0.19.0,<1.0.0` | Declared in `requirements.txt` *(not installed in local Windows `.venv`; packaged during `sam build`)* | ASGI adapter in `lambda_handler.py` for AWS API Gateway + Lambda |

> For the complete frozen list including all 65 transitive Python dependencies (`botocore==1.45.3`, `cryptography==51.0.1`, `mcp==2.3.0`, `opentelemetry-*`, `pydantic_core==2.50.5`, `starlette==1.10.0`, etc.), inspect [`backend/requirements-lock.txt`](backend/requirements-lock.txt).

---

## 3. Frontend Node.js Packages (`frontend/`)

All frontend packages are defined in [`frontend/package.json`](frontend/package.json) and pinned in [`frontend/package-lock.json`](frontend/package-lock.json):

### Production Dependencies (`dependencies`)

| Package | Spec (`package.json`) | Role |
|---|---|---|
| `react` | `^19.3.1` | UI component library |
| `react-dom` | `^19.3.1` | React DOM renderer |
| `recharts` | `^3.11.3` | Actual vs Predicted cumulative kWh curve & Estimated Appliance Consumption charts |
| `lucide-react` | `^1.94.0` | Dashboard icons |

### Build & TypeScript Tooling (`devDependencies`)

| Package | Spec (`package.json`) | Role |
|---|---|---|
| `vite` | `^8.4.3` | Frontend dev server (`:5173`), `/api` proxy, production bundler |
| `@vitejs/plugin-react` | `^6.3.1` | React Fast Refresh + JSX transform |
| `tailwindcss` | `^4.3.5` | Utility CSS styling |
| `@tailwindcss/vite` | `^4.3.5` | Tailwind v4 Vite integration |
| `typescript` | `~7.0.2` | Type checking (`npx tsc --noEmit`) |
| `@types/react` | `^19.3.4` | React TypeScript definitions |
| `@types/react-dom` | `^19.3.0` | React DOM TypeScript definitions |

---

## 4. Optional AWS Deployment Tools (Only Needed to Deploy to AWS Cloud)

Local execution runs completely offline/locally using Moto and Open-Meteo without these tools. Install them only when deploying `template.yaml` to AWS:
* **AWS CLI v2** (`winget install Amazon.AWSCLI`)
* **AWS SAM CLI** (`winget install Amazon.SAMCLI`)
* **Docker Desktop** (for `sam build --use-container` so native Python 3.12 Linux wheels are packaged for AWS Lambda)
