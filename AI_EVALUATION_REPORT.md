# BijliGuard – Batch 4D AI Evaluation Report

> **Important Scope Notice:** All automated AI checks in this report were executed **locally using deterministic mocked Strands `Model` implementations (`DeterministicRoutingMockModel` and `ScriptedOutputMockModel`) and Moto-simulated AWS resources**. Live Amazon Bedrock inference calls (e.g., `amazon.nova-lite-v1:0` over AWS credentials) were **not** executed in this batch. Mocked results verify Strands SDK integration, tool schemas, deterministic calculation accuracy, output guardrails, fallback behavior, and privacy isolation—they do **not** measure or guarantee live foundation-model zero-hallucination accuracy in production.

---

## 1. Summary Metrics (`backend/tests/test_batch4d_ai_quality.py`)

| Evaluation Metric | Result | Notes |
| --- | --- | --- |
| **Total Batch 4D Test Cases** | **37** | Executed via `pytest -v tests/test_batch4d_ai_quality.py` inside full suite (`129` total backend tests) |
| **Passed Cases** | **37 (100%)** | Zero failed, zero skipped |
| **Failed Cases** | **0** | Verified after final edit to `agent_detective.py` |
| **Tool Selection Accuracy (Mocked Strands Loop)** | **13 / 13 topics (100%)** | `get_household_bill_summary`, `analyze_tariff_slab`, `calculate_appliance_consumption`, `evaluate_tariff_cliff_risk`, `calculate_what_if_savings`, `get_weather_impact`, `get_flatmate_bill_split`, `get_historical_meter_readings` |
| **Numerical Consistency (Independent Tariff Dataset)** | **7 / 7 cases (exact to ₹0.01)** | Delhi BSES (200u), UP UPPCL (320u), Punjab PSPCL (280u, 320u), Maharashtra MSEDCL (100u no FAC, 300u with FAC ₹0.35/u), PG Sub-Meter (280u @ ₹12/u) |
| **Missing-Data Handling** | **Passed** | Missing current meter reading, unconfirmed provider/no bill uploaded, empty/1-item reading history, unavailable weather (`avg_night_min_c=None`), unavailable MSEDCL FAC (`fac_per_unit=None`) |
| **Privacy & Authorization Results** | **Passed** | Cross-household `/api/detective` rejected (`403`/`404`), cross-household mentions & tool args (`hh_...`) blocked, `GET` history cap `<= 5` preserved, internal error ARNs scrubbed |
| **Adversarial & Unsafe Advice Guardrails** | **11 / 11 blocked & safely handled** | Fake bill guesses, unconfirmed provider rates, unmeasured +100u assumptions, tariff-engine bypass, fake ₹0 FAC, guaranteed ₹1,000 savings, cross-household leaks, prompt/rule disclosure, fake portal login, meter/MCB tampering |
| **Failure-Handling Results** | **Passed** | Connect/read timeouts, Bedrock throttling, Strands `Agent()` initialization failure, malformed/filtered outputs, `NaN`/`Inf`/negative/invalid-phase tool args, weather failure, DynamoDB `AccessDenied` |
| **Live Amazon Bedrock Evaluation** | **Not Executed** | No AWS Bedrock API calls or live AWS deployments performed in Batch 4D |

---

## 2. Mocked Strands Evaluations vs. Real Amazon Bedrock

- **Mocked Strands + Deterministic Evaluation (Executed):**
  - Verifies the genuine `strands.Agent` event loop, all 8 registered `@tool` wrappers, strict `Limits(...)` enforcement, Pydantic/tool finiteness validation (`_require_finite_number`), output safety guard `_validate_agent_output`, cross-household scoping, and `_build_deterministic_fallback_answer`.
  - Forces simulated LLM misbehavior (invented rupee bills even after calling tools, missing-reading guesses, fake ₹0 FAC on MSEDCL, invented `4.2°C` temperature when weather is unavailable, prompt leakage, and meter-tampering instructions) and verifies automatic rejection + deterministic safe fallback.
- **Live Amazon Bedrock Evaluation (Not Executed):**
  - Live prose quality, real-world phrasing variations, multi-step natural-language tool selection by a real Bedrock model (e.g. Nova / Claude), latency, and real Bedrock guardrail interactions remain **untested against live AWS** until tested in an authenticated AWS environment with `AWS_MODE=live` and a configured `BEDROCK_MODEL_ID`.
