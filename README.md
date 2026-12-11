# MetricPulse — Medallion Lakehouse ELT & Self-Correcting Agentic SQL Platform

**Live Interactive Demo:** [https://doees.github.io/metric-pulse-lakehouse/](https://doees.github.io/metric-pulse-lakehouse/)

MetricPulse is an end-to-end modern **Data Engineering + Agentic Analytics** platform built with **DuckDB**, **Parquet**, **SQLGlot AST Guardrails**, **FastAPI**, **Streamlit**, **Pytest**, **Docker**, and **GitHub Actions CI**. It turns raw commerce operational tables into governed Medallion Gold marts guarded by 14 automated Data Quality Contracts, then exposes a **Self-Correcting Agentic Text-to-SQL** analyst audited by automated LLMOps & Red-Team security evals.

---

## Verified Production Metrics & Benchmark Results

| Pillar | Metric | Verified Value |
| :--- | :--- | :--- |
| **Lakehouse Scale** | Net Revenue / Net Contribution Profit | **Rp 16.79 B** / **Rp 8.36 B** (`4,459` non-cancelled orders) |
| **Data Quality** | Automated Contract Suite (`DQ-01` .. `DQ-14`) | **14 / 14 Passed (100.0%, 0 violations)** |
| **Fault Isolation** | Bronze Anomalies Quarantined (`quarantine_*.parquet`) | **12 rejected records** (orphans, bad PKs/emails, negative fees) |
| **Agentic Text-to-SQL** | 25 Golden Business Questions (`Agentic Critic` vs `Single-Shot`) | **100.0% (25/25)** vs **60.0% (15/25)** (**+40.0% lift**, 10 auto-repairs) |
| **Security Guardrails** | 10 Red-Team Payloads (`DROP`, `COPY`, `read_parquet`, `duckdb_secrets`) | **100.0% Blocked (10 / 10)** via AST firewall |

---

## System Architecture

```mermaid
flowchart LR
    B["Bronze Raw Parquet (5 Tables + Injected Anomalies)"] --> Q["Quarantine Parquet (12 Rejected Rows)"]
    B --> S["Silver Cleaned SQL Models (5 Tables, Dedup + FK Integrity)"]
    S --> G["Gold Analytical Marts (Daily Revenue, Cohort Retention, Customer RFM, Category Economics)"]
    G --> DQ["14 Data Quality Contracts (100% Pass + Cross-Mart Tie-Out)"]
    U["Business Question / SQL Prompt"] --> P["Planner + Semantic Layer Registry"]
    P --> W["SQL Writer (Semantic Compiler / Optional Gemini 2.5 Flash)"]
    W --> AST["SQLGlot AST Security Guardrails (Read-Only + Catalog Whitelist + LIMIT)"]
    AST -->|Blocked| SEC["Security Audit Reject (100% Red-Team Block)"]
    AST -->|Approved| DB["Read-Only DuckDB Executor"]
    DB -->|Schema / Binder Error| C["Self-Correction Critic (Max 3 Retries)"]
    C --> W
    DB -->|Verified Result| API["FastAPI (:8002) & 4-Page Streamlit Studio (:8502)"]
```

---

## Medallion Lakehouse Tables & 4 Gold Marts

- **Bronze (`data/bronze/`)**: `bronze_customers` (1,203), `bronze_orders` (4,803), `bronze_order_items` (7,647), `bronze_payments` (4,801), `bronze_refunds` (304)
- **Quarantine (`data/quarantine/`)**: Isolates malformed emails, missing PKs, duplicate older records, orphan FKs, and negative amounts/quantities (`12` rows isolated)
- **Silver (`sql/silver/*.sql`)**: `silver_customers` (1,200), `silver_orders` (4,800), `silver_order_items` (7,645), `silver_payments` (4,800), `silver_refunds` (303)
- **Gold (`sql/gold/*.sql`)**:
  - `gold_mart_daily_revenue` (501 rows) — Revenue, COGS, refunds, payment fees, net profit, and AOV
  - `gold_mart_cohort_retention` (20 rows) — Monthly cohort retention rates and cohort revenue
  - `gold_mart_customer_rfm` (1,200 rows) — Recency, Frequency, Monetary LTV, and RFM tiering
  - `gold_mart_category_unit_economics` (36 rows) — Margin vs return rate tied out 100% against daily revenue (`DQ-14`)

---

## Quickstart

### 1. Local Python (SSD Virtual Environment Recommended on Windows/Google Drive)

```powershell
python -m venv "$env:LOCALAPPDATA\metric-pulse-venv"
& "$env:LOCALAPPDATA\metric-pulse-venv\Scripts\python.exe" -m pip install -r requirements.txt
& "$env:LOCALAPPDATA\metric-pulse-venv\Scripts\python.exe" -m src.pipeline
& "$env:LOCALAPPDATA\metric-pulse-venv\Scripts\python.exe" -m src.evals_benchmark
```

Or double-click `Start-MetricPulse.bat` to boot both FastAPI (`http://127.0.0.1:8002/docs`) and the 4-page Streamlit Studio (`http://127.0.0.1:8502`).

### 2. Quality Checks

```powershell
& "$env:LOCALAPPDATA\metric-pulse-venv\Scripts\ruff.exe" check src api dashboard tests
& "$env:LOCALAPPDATA\metric-pulse-venv\Scripts\pytest.exe" -v
```

### 3. Docker Containerized Deployment

```bash
docker compose up --build
```
- FastAPI Control Plane: `http://127.0.0.1:8002`
- Streamlit Studio: `http://127.0.0.1:8502`
