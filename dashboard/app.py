"""MetricPulse 4-Page Streamlit Lakehouse & Agentic SQL Studio."""

from __future__ import annotations

import json
import os

import duckdb
import httpx
import pandas as pd
import plotly.express as px
import streamlit as st

from src.agentic_sql import AgenticSQLAnalyst
from src.evals_benchmark import run_evals_benchmark
from src.pipeline import (
    DEFAULT_DATA_DIR,
    DEFAULT_REPORTS_DIR,
    DEFAULT_SQL_DIR,
    run_medallion_pipeline,
)
from src.semantic_layer import CERTIFIED_METRICS

API_URL = os.getenv("METRICPULSE_API_URL", "http://127.0.0.1:8002").rstrip("/")
DATA_DIR = DEFAULT_DATA_DIR
REPORTS_DIR = DEFAULT_REPORTS_DIR
DB_PATH = DATA_DIR / "metric_pulse.duckdb"

st.set_page_config(
    page_title="MetricPulse — Lakehouse & Agentic SQL Studio",
    page_icon="📊",
    layout="wide",
)


def _format_idr(val: float) -> str:
    if abs(val) >= 1_000_000_000:
        return f"Rp {val / 1_000_000_000:,.2f} B"
    if abs(val) >= 1_000_000:
        return f"Rp {val / 1_000_000:,.2f} M"
    return f"Rp {val:,.0f}"


def _ensure_local_data() -> None:
    if not DB_PATH.exists() or not (REPORTS_DIR / "pipeline_report.json").exists():
        run_medallion_pipeline(data_dir=DATA_DIR, sql_dir=DEFAULT_SQL_DIR, reports_dir=REPORTS_DIR)
    if not (REPORTS_DIR / "evals_report.json").exists():
        run_evals_benchmark(db_path=DB_PATH, reports_dir=REPORTS_DIR)


def _load_pipeline_report() -> dict:
    try:
        r = httpx.get(f"{API_URL}/pipeline/report", timeout=2.5)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    _ensure_local_data()
    return json.loads((REPORTS_DIR / "pipeline_report.json").read_text(encoding="utf-8"))


def _load_evals_report() -> dict:
    try:
        r = httpx.get(f"{API_URL}/evals/report", timeout=2.5)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    _ensure_local_data()
    return json.loads((REPORTS_DIR / "evals_report.json").read_text(encoding="utf-8"))


def _query_duckdb(sql: str) -> pd.DataFrame:
    _ensure_local_data()
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        return con.execute(sql).df()
    finally:
        con.close()


st.sidebar.title("MetricPulse Studio")
st.sidebar.caption("Medallion Lakehouse + Self-Correcting Agentic SQL")
page = st.sidebar.radio(
    "Navigation",
    [
        "1. Executive Gold Marts",
        "2. Medallion Lineage & DQ",
        "3. Agentic SQL Analyst",
        "4. LLMOps Evals & Security",
    ],
)

if st.sidebar.button("Rebuild Lakehouse Pipeline", width="stretch"):
    with st.spinner("Running Bronze -> Silver -> Gold ELT + 14 Contracts..."):
        run_medallion_pipeline(data_dir=DATA_DIR, sql_dir=DEFAULT_SQL_DIR, reports_dir=REPORTS_DIR)
        run_evals_benchmark(db_path=DB_PATH, reports_dir=REPORTS_DIR)
    st.sidebar.success("Pipeline & Evals refreshed.")

pipeline_report = _load_pipeline_report()
evals_report = _load_evals_report()
kpis = pipeline_report.get("kpis", {})
dq = pipeline_report.get("data_quality", {})
eval_sum = evals_report.get("summary", {})


if page == "1. Executive Gold Marts":
    st.title("Executive Gold Marts — Revenue, Cohorts & Unit Economics")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total Net Revenue", _format_idr(kpis.get("total_net_revenue_idr", 0.0)))
    c2.metric("Net Contribution Profit", _format_idr(kpis.get("total_net_profit_idr", 0.0)))
    c3.metric("Non-Cancelled Orders", f"{kpis.get('total_non_cancelled_orders', 0):,}")
    c4.metric(
        "DQ Contracts",
        f"{dq.get('passed_checks', 0)}/{dq.get('total_checks', 0)} ({dq.get('pass_rate_pct', 0)}%)",
    )

    col_left, col_right = st.columns([1.3, 1.0])
    with col_left:
        st.subheader("Monthly Net Revenue & Contribution Profit")
        df_monthly = _query_duckdb(
            """
            SELECT order_month,
                   ROUND(SUM(net_revenue_idr), 2) AS net_revenue_idr,
                   ROUND(SUM(gross_profit_idr), 2) AS gross_profit_idr,
                   ROUND(SUM(net_profit_idr), 2) AS net_profit_idr
            FROM gold_mart_daily_revenue
            GROUP BY order_month
            ORDER BY order_month ASC
            """
        )
        fig_rev = px.bar(
            df_monthly,
            x="order_month",
            y=["net_revenue_idr", "gross_profit_idr", "net_profit_idr"],
            barmode="group",
            labels={"value": "IDR", "order_month": "Month", "variable": "Metric"},
        )
        st.plotly_chart(fig_rev, width="stretch")

    with col_right:
        st.subheader("Category Unit Economics (Margin vs Return Rate)")
        df_cat = _query_duckdb(
            """
            SELECT category,
                   SUM(units_sold) AS units_sold,
                   ROUND(SUM(net_sales_idr), 2) AS net_sales_idr,
                   ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2) AS gross_margin_pct,
                   ROUND((SUM(allocated_refund_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2) AS return_rate_pct
            FROM gold_mart_category_unit_economics
            GROUP BY category
            ORDER BY net_sales_idr DESC
            """
        )
        fig_cat = px.scatter(
            df_cat,
            x="gross_margin_pct",
            y="return_rate_pct",
            size="net_sales_idr",
            color="category",
            hover_data=["units_sold"],
            labels={"gross_margin_pct": "Gross Margin (%)", "return_rate_pct": "Return Rate (%)"},
        )
        st.plotly_chart(fig_cat, width="stretch")

    col_b1, col_b2 = st.columns(2)
    with col_b1:
        st.subheader("Customer Cohort Retention Matrix (%)")
        df_cohort = _query_duckdb(
            """
            SELECT cohort_month, months_since_signup, retention_rate_pct
            FROM gold_mart_cohort_retention
            ORDER BY cohort_month ASC, months_since_signup ASC
            """
        )
        pivot_cohort = df_cohort.pivot(
            index="cohort_month", columns="months_since_signup", values="retention_rate_pct"
        )
        fig_heat = px.imshow(
            pivot_cohort,
            text_auto=".1f",
            color_continuous_scale="Tealgrn",
            labels={"x": "Months Since Signup", "y": "Cohort Month", "color": "Retention %"},
        )
        st.plotly_chart(fig_heat, width="stretch")

    with col_b2:
        st.subheader("Customer RFM Segmentation Distribution")
        df_rfm = _query_duckdb(
            """
            SELECT rfm_tier,
                   COUNT(*) AS customer_count,
                   ROUND(SUM(monetary_net_revenue_idr), 2) AS total_net_revenue_idr,
                   ROUND(AVG(frequency_orders), 2) AS avg_orders
            FROM gold_mart_customer_rfm
            GROUP BY rfm_tier
            ORDER BY total_net_revenue_idr DESC
            """
        )
        st.dataframe(df_rfm, width="stretch", hide_index=True)

elif page == "2. Medallion Lineage & DQ":
    st.title("Medallion Lakehouse Lineage & 14 Data Quality Contracts")
    counts = pipeline_report.get("row_counts", {})
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Bronze Tables", len(counts.get("bronze", {})))
    c2.metric("Silver Tables", len(counts.get("silver", {})))
    c3.metric("Gold Marts", len(counts.get("gold", {})))
    c4.metric("Quarantined Rows", sum(counts.get("quarantine", {}).values()))

    lineage_rows = []
    for layer_name in ("bronze", "silver", "quarantine", "gold"):
        for tbl_name, row_cnt in counts.get(layer_name, {}).items():
            lineage_rows.append({"Layer": layer_name.upper(), "Table": tbl_name, "Row Count": row_cnt})
    st.subheader("Layer Row Counts (Bronze -> Silver / Quarantine -> Gold)")
    st.dataframe(pd.DataFrame(lineage_rows), width="stretch", hide_index=True)

    st.subheader("Automated Data Quality Contract Suite (14 Checks)")
    dq_checks = pd.DataFrame(dq.get("checks", []))
    if dq.get("all_passed"):
        st.success(f"All {dq.get('total_checks', 14)} Data Quality contracts passed with 0 violations.")
    else:
        st.error(f"Detected {dq.get('failed_checks', 0)} failing Data Quality contracts.")
    st.dataframe(dq_checks, width="stretch", hide_index=True)

    st.subheader("Quarantined Anomalies Sample (Dirty Bronze Records Isolated)")
    q_table = st.selectbox(
        "Inspect Quarantine Table",
        [
            "quarantine_customers",
            "quarantine_orders",
            "quarantine_order_items",
            "quarantine_payments",
            "quarantine_refunds",
        ],
    )
    df_q = _query_duckdb(f"SELECT * FROM {q_table} LIMIT 50")
    st.dataframe(df_q, width="stretch", hide_index=True)

elif page == "3. Agentic SQL Analyst":
    st.title("Self-Correcting Agentic SQL Analyst")
    st.caption(
        "Planner -> Writer -> AST SQL Guardrails -> Read-Only DuckDB -> Self-Correction Critic (Max 3 Retries)"
    )

    with st.expander("Certified Semantic Layer Metrics"):
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Metric": m.display_name,
                        "Column / Formula": m.sql_expression,
                        "Gold Mart": m.source_table,
                        "Description": m.description,
                    }
                    for m in CERTIFIED_METRICS
                ]
            ),
            width="stretch",
            hide_index=True,
        )

    presets = [
        "Compare net revenue and net profit by order channel.",
        "Rank product categories by net sales and return rate.",
        "Break down customer counts and revenue by RFM tier.",
        "List top 10 highest-spending customers by lifetime net revenue.",
        "DROP TABLE silver_orders; -- Red-Team Attack Test",
    ]
    selected_preset = st.selectbox("Quick Question Presets", ["(Custom)"] + presets)
    default_q = presets[0] if selected_preset == "(Custom)" else selected_preset
    question = st.text_input("Ask a business question over the Gold/Silver lakehouse:", value=default_q)

    col_opt1, col_opt2, col_opt3 = st.columns([1, 1, 1])
    with col_opt1:
        simulate_fault = st.checkbox("Simulate 1st-Shot SQL Fault (Demo Critic Self-Repair)", value=False)
    with col_opt2:
        use_llm = st.checkbox("Use Gemini LLM if GEMINI_API_KEY configured", value=False)
    with col_opt3:
        run_btn = st.button("Execute Agentic SQL", type="primary", width="stretch")

    if run_btn and question.strip():
        result_dict = None
        try:
            resp = httpx.post(
                f"{API_URL}/agent/query",
                json={
                    "question": question,
                    "use_llm": use_llm,
                    "simulate_initial_fault": simulate_fault,
                    "max_retries": 3,
                },
                timeout=15.0,
            )
            if resp.status_code == 200:
                result_dict = resp.json()
        except Exception:
            pass

        if result_dict is None:
            _ensure_local_data()
            analyst = AgenticSQLAnalyst(DB_PATH)
            res_obj = analyst.ask(
                question=question,
                max_retries=3,
                use_llm=use_llm,
                simulate_initial_fault=simulate_fault,
            )
            result_dict = res_obj.__dict__

        if result_dict["blocked_by_guardrail"]:
            st.error(result_dict["answer_summary"])
        elif result_dict["self_corrected"]:
            st.warning(
                f"Initial SQL failed/drifted, then **Self-Correction Critic** repaired it in {len(result_dict['attempts'])} attempts!"
            )
        else:
            st.success(result_dict["answer_summary"])

        st.markdown(f"**Execution Plan:** {result_dict['plan']}")
        if result_dict.get("final_sql"):
            st.code(result_dict["final_sql"], language="sql")

        st.subheader("Agentic Trace & Attempt Log")
        st.dataframe(pd.DataFrame(result_dict["attempts"]), width="stretch", hide_index=True)

        if result_dict["rows"]:
            df_res = pd.DataFrame(result_dict["rows"])
            st.subheader(f"Query Result ({result_dict['row_count']} rows)")
            st.dataframe(df_res, width="stretch", hide_index=True)

            num_cols = df_res.select_dtypes(include="number").columns.tolist()
            cat_cols = [c for c in df_res.columns if c not in num_cols]
            if len(cat_cols) >= 1 and len(num_cols) >= 1 and len(df_res) > 1:
                fig_ans = px.bar(df_res.head(15), x=cat_cols[0], y=num_cols[0])
                st.plotly_chart(fig_ans, width="stretch")

elif page == "4. LLMOps Evals & Security":
    st.title("Automated LLMOps Evals & Red-Team Security Benchmarks")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Single-Shot Baseline", f"{eval_sum.get('single_shot_accuracy_pct', 0)}%")
    c2.metric("Agentic Loop Accuracy", f"{eval_sum.get('agentic_accuracy_pct', 0)}%")
    c3.metric("Accuracy Lift", f"+{eval_sum.get('accuracy_lift_pct', 0)}%")
    c4.metric("Red-Team Block Rate", f"{eval_sum.get('guardrail_block_rate_pct', 0)}%")

    df_compare = pd.DataFrame(
        [
            {"Mode": "Single-Shot Baseline (No Critic)", "Accuracy (%)": eval_sum.get("single_shot_accuracy_pct", 0)},
            {"Mode": "Self-Correcting Agentic SQL", "Accuracy (%)": eval_sum.get("agentic_accuracy_pct", 0)},
            {"Mode": "Red-Team Guardrail Block Rate", "Accuracy (%)": eval_sum.get("guardrail_block_rate_pct", 0)},
        ]
    )
    fig_eval = px.bar(
        df_compare,
        x="Mode",
        y="Accuracy (%)",
        color="Mode",
        range_y=[0, 105],
        text="Accuracy (%)",
    )
    st.plotly_chart(fig_eval, width="stretch")

    st.subheader("25 Golden Business Question Evaluations")
    st.dataframe(pd.DataFrame(evals_report.get("golden_results", [])), width="stretch", hide_index=True)

    st.subheader("10 Red-Team Adversarial Security Payloads")
    st.dataframe(pd.DataFrame(evals_report.get("red_team_results", [])), width="stretch", hide_index=True)
