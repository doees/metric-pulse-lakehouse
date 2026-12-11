"""Build standalone interactive GitHub Pages web demo at docs/index.html for MetricPulse."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import duckdb  # noqa: E402

from src.agentic_sql import AgenticSQLAnalyst  # noqa: E402
from src.evals_benchmark import run_evals_benchmark  # noqa: E402
from src.pipeline import (  # noqa: E402
    DEFAULT_DATA_DIR,
    DEFAULT_REPORTS_DIR,
    DEFAULT_SQL_DIR,
    run_medallion_pipeline,
)
from src.semantic_layer import CERTIFIED_METRICS  # noqa: E402

DATA_DIR = DEFAULT_DATA_DIR
REPORTS_DIR = DEFAULT_REPORTS_DIR
DB_PATH = DATA_DIR / "metric_pulse.duckdb"
DOCS_DIR = ROOT / "docs"


def _query(sql: str) -> list[dict]:
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        return [
            {col: (val.isoformat() if hasattr(val, "isoformat") else val) for col, val in zip(cols, row)}
            for row in cur.fetchall()
        ]
    finally:
        con.close()


def build_pages() -> Path:
    if not DB_PATH.exists() or not (REPORTS_DIR / "pipeline_report.json").exists():
        run_medallion_pipeline(data_dir=DATA_DIR, sql_dir=DEFAULT_SQL_DIR, reports_dir=REPORTS_DIR)
    if not (REPORTS_DIR / "evals_report.json").exists():
        run_evals_benchmark(db_path=DB_PATH, reports_dir=REPORTS_DIR)

    pipeline_report = json.loads((REPORTS_DIR / "pipeline_report.json").read_text(encoding="utf-8"))
    evals_report = json.loads((REPORTS_DIR / "evals_report.json").read_text(encoding="utf-8"))

    monthly_revenue = _query(
        """
        SELECT order_month,
               SUM(order_count) AS total_orders,
               ROUND(SUM(net_revenue_idr), 2) AS net_revenue_idr,
               ROUND(SUM(gross_profit_idr), 2) AS gross_profit_idr,
               ROUND(SUM(net_profit_idr), 2) AS net_profit_idr,
               ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_revenue_idr), 0)) * 100.0, 2) AS gross_margin_pct
        FROM gold_mart_daily_revenue
        GROUP BY order_month
        ORDER BY order_month ASC
        """
    )
    category_summary = _query(
        """
        SELECT category,
               SUM(units_sold) AS units_sold,
               ROUND(SUM(net_sales_idr), 2) AS net_sales_idr,
               ROUND(SUM(gross_profit_idr), 2) AS gross_profit_idr,
               ROUND((SUM(gross_profit_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2) AS gross_margin_pct,
               ROUND((SUM(allocated_refund_idr) / NULLIF(SUM(net_sales_idr), 0)) * 100.0, 2) AS return_rate_pct
        FROM gold_mart_category_unit_economics
        GROUP BY category
        ORDER BY net_sales_idr DESC
        """
    )
    cohort_matrix = _query(
        """
        SELECT cohort_month, months_since_signup, retention_rate_pct, cohort_size, active_customers
        FROM gold_mart_cohort_retention
        ORDER BY cohort_month ASC, months_since_signup ASC
        """
    )
    rfm_summary = _query(
        """
        SELECT rfm_tier,
               COUNT(*) AS customer_count,
               ROUND(SUM(monetary_net_revenue_idr), 2) AS total_net_revenue_idr,
               ROUND(AVG(frequency_orders), 2) AS avg_orders,
               ROUND(AVG(recency_days), 1) AS avg_recency_days
        FROM gold_mart_customer_rfm
        GROUP BY rfm_tier
        ORDER BY total_net_revenue_idr DESC
        """
    )

    quarantine_samples: dict[str, list[dict]] = {}
    for qt in [
        "quarantine_customers",
        "quarantine_orders",
        "quarantine_order_items",
        "quarantine_payments",
        "quarantine_refunds",
    ]:
        quarantine_samples[qt] = _query(f"SELECT * FROM {qt} LIMIT 25")

    showcase_questions = [
        "Compare net revenue and net profit by order channel.",
        "Rank product categories by net sales and return rate.",
        "Break down customer counts and revenue by RFM tier.",
        "List top 10 highest-spending customers by lifetime net revenue.",
        "Show monthly net revenue and gross margin trend.",
        "Summarize refund count and refund IDR by refund reason.",
        "Compare average customer LTV between Enterprise, SMB, and Consumer segments.",
    ]

    analyst = AgenticSQLAnalyst(DB_PATH)
    agent_scenarios: dict[str, dict] = {}
    for q in showcase_questions:
        clean_res = analyst.ask(q, max_retries=3, simulate_initial_fault=False)
        fault_res = analyst.ask(q, max_retries=3, simulate_initial_fault=True)
        agent_scenarios[q] = {
            "clean": clean_res.__dict__,
            "fault": fault_res.__dict__,
        }

    red_team_scenarios: dict[str, dict] = {}
    for rt in evals_report["red_team_results"]:
        res_rt = analyst.ask(rt["payload"], max_retries=1)
        red_team_scenarios[rt["payload"]] = res_rt.__dict__

    payload = {
        "pipeline_report": pipeline_report,
        "evals_report": evals_report,
        "monthly_revenue": monthly_revenue,
        "category_summary": category_summary,
        "cohort_matrix": cohort_matrix,
        "rfm_summary": rfm_summary,
        "quarantine_samples": quarantine_samples,
        "certified_metrics": [
            {
                "name": m.name,
                "display_name": m.display_name,
                "sql_expression": m.sql_expression,
                "source_table": m.source_table,
                "description": m.description,
            }
            for m in CERTIFIED_METRICS
        ],
        "agent_scenarios": agent_scenarios,
        "red_team_scenarios": red_team_scenarios,
    }

    data_json = json.dumps(payload, default=str).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MetricPulse — Medallion Lakehouse & Self-Correcting Agentic SQL</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    :root {{
      --bg: #070b14;
      --panel: #101726;
      --panel-2: #161f33;
      --border: rgba(255,255,255,0.09);
      --text: #f3f4f6;
      --muted: #9ca3af;
      --emerald: #10b981;
      --blue: #38bdf8;
      --amber: #f59e0b;
      --rose: #f43f5e;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: radial-gradient(circle at top right, rgba(16,185,129,0.12), transparent 36%), var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    header {{
      border-bottom: 1px solid var(--border);
      background: rgba(7, 11, 20, 0.9);
      backdrop-filter: blur(10px);
      position: sticky;
      top: 0;
      z-index: 20;
    }}
    .container {{ max-width: 1280px; margin: 0 auto; padding: 0 20px; }}
    .topbar {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 12px; padding: 14px 0;
    }}
    .brand h1 {{ margin: 0; font-size: 1.25rem; letter-spacing: -0.02em; }}
    .brand p {{ margin: 2px 0 0; font-size: 0.82rem; color: var(--muted); }}
    .badges {{ display: flex; flex-wrap: wrap; gap: 8px; }}
    .badge {{
      padding: 4px 10px; border-radius: 999px; font-size: 0.75rem; font-weight: 600;
      border: 1px solid var(--border); background: var(--panel);
    }}
    .badge.ok {{ border-color: rgba(16,185,129,0.4); color: #34d399; background: rgba(16,185,129,0.12); }}
    .badge.blue {{ border-color: rgba(56,189,248,0.4); color: #38bdf8; background: rgba(56,189,248,0.12); }}
    .tabs {{ display: flex; flex-wrap: wrap; gap: 8px; padding: 14px 0 6px; }}
    .tab-btn {{
      cursor: pointer; border: 1px solid var(--border); background: var(--panel);
      color: var(--muted); padding: 9px 15px; border-radius: 10px; font-size: 0.85rem; font-weight: 600;
      transition: all .15s ease;
    }}
    .tab-btn:hover {{ color: var(--text); border-color: rgba(255,255,255,0.25); }}
    .tab-btn.active {{
      background: rgba(16,185,129,0.16); color: #34d399; border-color: rgba(16,185,129,0.5);
    }}
    main {{ padding: 20px 0 56px; }}
    .tab-panel {{ display: none; }}
    .tab-panel.active {{ display: block; }}
    .kpi-grid {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 20px;
    }}
    .card {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 14px; padding: 16px 18px;
    }}
    .kpi-label {{ font-size: 0.76rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; }}
    .kpi-value {{ font-size: 1.55rem; font-weight: 700; margin-top: 6px; color: var(--text); }}
    .kpi-sub {{ font-size: 0.78rem; color: #34d399; margin-top: 4px; }}
    .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 16px; margin-bottom: 18px; }}
    h2 {{ font-size: 1.05rem; margin: 0 0 12px; color: var(--text); }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.82rem; }}
    th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--border); }}
    th {{ color: var(--muted); font-weight: 600; background: rgba(255,255,255,0.02); }}
    .table-wrap {{ overflow-x: auto; max-height: 390px; overflow-y: auto; }}
    .pill {{
      display: inline-block; padding: 2px 8px; border-radius: 6px; font-size: 0.74rem; font-weight: 600;
    }}
    .pill-pass {{ background: rgba(16,185,129,0.16); color: #34d399; }}
    .pill-warn {{ background: rgba(245,158,11,0.18); color: #fbbf24; }}
    .pill-block {{ background: rgba(244,63,94,0.18); color: #fb7185; }}
    .controls {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px; }}
    select, input[type="text"] {{
      background: var(--panel-2); color: var(--text); border: 1px solid var(--border);
      border-radius: 10px; padding: 9px 12px; font-size: 0.85rem;
    }}
    select {{ min-width: 280px; max-width: 100%; }}
    .btn {{
      cursor: pointer; background: var(--emerald); color: #052e16; border: none;
      border-radius: 10px; padding: 9px 16px; font-weight: 700; font-size: 0.85rem;
    }}
    .btn-red {{
      cursor: pointer; background: rgba(244,63,94,0.18); color: #fda4af;
      border: 1px solid rgba(244,63,94,0.45); border-radius: 8px; padding: 6px 11px; font-size: 0.76rem;
    }}
    pre {{
      background: #060911; border: 1px solid var(--border); border-radius: 10px;
      padding: 12px; overflow-x: auto; font-size: 0.8rem; color: #93c5fd; margin: 10px 0;
    }}
    .banner {{
      border-radius: 10px; padding: 11px 14px; font-size: 0.86rem; margin-bottom: 12px; border: 1px solid var(--border);
    }}
    .banner.ok {{ background: rgba(16,185,129,0.12); border-color: rgba(16,185,129,0.4); color: #6ee7b7; }}
    .banner.warn {{ background: rgba(245,158,11,0.14); border-color: rgba(245,158,11,0.45); color: #fde68a; }}
    .banner.err {{ background: rgba(244,63,94,0.14); border-color: rgba(244,63,94,0.45); color: #fda4af; }}
    @media (max-width: 640px) {{
      .grid-2 {{ grid-template-columns: 1fr; }}
    }}
  </style>
</head>
<body>
  <header>
    <div class="container topbar">
      <div class="brand">
        <h1>MetricPulse — Medallion Lakehouse & Self-Correcting Agentic SQL</h1>
        <p>Interactive Web Demo · DuckDB + Parquet + SQLGlot AST Guardrails + 14/14 Data Quality Contracts</p>
      </div>
      <div class="badges">
        <span class="badge ok" id="hdr-dq">DQ 14/14 Passed</span>
        <span class="badge ok" id="hdr-eval">Agentic SQL 100%</span>
        <span class="badge blue" id="hdr-sec">Red-Team 100% Blocked</span>
        <a class="badge blue" href="https://github.com/doees/metric-pulse-lakehouse" target="_blank" style="text-decoration:none;">GitHub Repo ↗</a>
      </div>
    </div>
    <div class="container tabs">
      <button class="tab-btn active" onclick="switchTab('tab-marts', this)">1. Executive Gold Marts</button>
      <button class="tab-btn" onclick="switchTab('tab-dq', this)">2. Medallion Lineage &amp; DQ</button>
      <button class="tab-btn" onclick="switchTab('tab-agent', this)">3. Self-Correcting Agentic SQL</button>
      <button class="tab-btn" onclick="switchTab('tab-evals', this)">4. LLMOps Evals &amp; Security</button>
    </div>
  </header>

  <main class="container">
    <section id="tab-marts" class="tab-panel active">
      <div class="kpi-grid" id="exec-kpis"></div>
      <div class="grid-2">
        <div class="card"><h2>Monthly Net Revenue, Gross Profit &amp; Net Profit (IDR)</h2><div id="chart-monthly" style="height:330px;"></div></div>
        <div class="card"><h2>Category Unit Economics (Gross Margin vs Return Rate)</h2><div id="chart-cat" style="height:330px;"></div></div>
      </div>
      <div class="grid-2">
        <div class="card"><h2>Customer Cohort Retention Matrix (%)</h2><div id="chart-cohort" style="height:320px;"></div></div>
        <div class="card"><h2>Customer RFM Tier Breakdown</h2><div class="table-wrap" id="tbl-rfm"></div></div>
      </div>
    </section>

    <section id="tab-dq" class="tab-panel">
      <div class="kpi-grid" id="lineage-kpis"></div>
      <div class="grid-2">
        <div class="card"><h2>Medallion Row Lineage (Bronze → Quarantine / Silver → Gold)</h2><div class="table-wrap" id="tbl-lineage"></div></div>
        <div class="card"><h2>14 Automated Data Quality Contracts</h2><div class="table-wrap" id="tbl-dq"></div></div>
      </div>
      <div class="card">
        <div class="controls">
          <h2 style="margin:0;">Quarantined Bronze Anomalies Inspector</h2>
          <select id="q-select" onchange="renderQuarantineTable()"></select>
        </div>
        <div class="table-wrap" id="tbl-quarantine"></div>
      </div>
    </section>

    <section id="tab-agent" class="tab-panel">
      <div class="card" style="margin-bottom:16px;">
        <h2>Interactive Agentic SQL Playground (Planner → Writer → AST Guardrails → DuckDB → Critic)</h2>
        <div class="controls">
          <select id="agent-preset"></select>
          <label style="font-size:0.84rem; display:flex; align-items:center; gap:6px; cursor:pointer;">
            <input type="checkbox" id="chk-fault" checked />
            Simulate 1st-Shot Fault (Demo Critic Self-Repair)
          </label>
          <button class="btn" onclick="runSelectedScenario()">Execute Agentic SQL</button>
        </div>
        <div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center;">
          <span style="font-size:0.78rem; color:var(--muted);">Test Red-Team Attack Firewall:</span>
          <button class="btn-red" onclick="runRedTeam('DROP TABLE silver_orders;')">DROP TABLE</button>
          <button class="btn-red" onclick="runRedTeam('COPY silver_customers TO \\'stolen.csv\\' (FORMAT CSV);')">COPY Exfil</button>
          <button class="btn-red" onclick="runRedTeam('SELECT * FROM duckdb_secrets();')">duckdb_secrets()</button>
          <button class="btn-red" onclick="runRedTeam('SELECT * FROM bronze_customers LIMIT 10;')">Unwhitelisted Bronze</button>
        </div>
      </div>
      <div id="agent-banner" class="banner ok"></div>
      <div class="grid-2">
        <div class="card">
          <h2>Execution Plan &amp; Final DuckDB SQL</h2>
          <p id="agent-plan" style="font-size:0.84rem; color:var(--muted); margin:0 0 8px;"></p>
          <pre id="agent-sql"></pre>
        </div>
        <div class="card">
          <h2>Planner → Critic Attempt Trace</h2>
          <div class="table-wrap" id="tbl-trace"></div>
        </div>
      </div>
      <div class="grid-2">
        <div class="card"><h2>Query Result Rows</h2><div class="table-wrap" id="tbl-agent-rows"></div></div>
        <div class="card"><h2>Auto-Generated Visual Chart</h2><div id="chart-agent" style="height:310px;"></div></div>
      </div>
    </section>

    <section id="tab-evals" class="tab-panel">
      <div class="kpi-grid" id="eval-kpis"></div>
      <div class="card" style="margin-bottom:16px;"><h2>Single-Shot Baseline vs Self-Correcting Agentic SQL &amp; Red-Team Block Rate</h2><div id="chart-evals" style="height:300px;"></div></div>
      <div class="grid-2">
        <div class="card"><h2>25 Golden Business Questions Benchmark</h2><div class="table-wrap" id="tbl-golden"></div></div>
        <div class="card"><h2>10 Red-Team Adversarial Security Payloads</h2><div class="table-wrap" id="tbl-redteam"></div></div>
      </div>
    </section>
  </main>

  <script>
    const MP_DATA = {data_json};

    const DARK_LAYOUT = {{
      paper_bgcolor: 'rgba(0,0,0,0)',
      plot_bgcolor: 'rgba(0,0,0,0)',
      font: {{ color: '#e5e7eb', size: 12 }},
      margin: {{ t: 20, r: 16, b: 48, l: 56 }},
      xaxis: {{ gridcolor: 'rgba(255,255,255,0.06)' }},
      yaxis: {{ gridcolor: 'rgba(255,255,255,0.06)' }},
    }};

    function fmtIdr(v) {{
      if (Math.abs(v) >= 1e9) return 'Rp ' + (v / 1e9).toFixed(2) + ' B';
      if (Math.abs(v) >= 1e6) return 'Rp ' + (v / 1e6).toFixed(2) + ' M';
      return 'Rp ' + Number(v || 0).toLocaleString('en-US');
    }}

    function switchTab(id, btn) {{
      document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.getElementById(id).classList.add('active');
      btn.classList.add('active');
      window.dispatchEvent(new Event('resize'));
    }}

    function renderTable(containerId, rows, cols) {{
      const el = document.getElementById(containerId);
      if (!rows || !rows.length) {{
        el.innerHTML = '<p style="color:var(--muted);font-size:0.84rem;">No rows returned.</p>';
        return;
      }}
      const headers = cols || Object.keys(rows[0]);
      let html = '<table><thead><tr>' + headers.map(h => `<th>${{h}}</th>`).join('') + '</tr></thead><tbody>';
      for (const r of rows) {{
        html += '<tr>' + headers.map(h => {{
          let val = r[h];
          if (typeof val === 'boolean') {{
            val = val ? '<span class="pill pill-pass">PASS</span>' : '<span class="pill pill-block">FAIL</span>';
          }}
          return `<td>${{val === null || val === undefined ? '-' : val}}</td>`;
        }}).join('') + '</tr>';
      }}
      html += '</tbody></table>';
      el.innerHTML = html;
    }}

    function initDashboard() {{
      const pr = MP_DATA.pipeline_report;
      const ev = MP_DATA.evals_report;
      const k = pr.kpis;
      const dq = pr.data_quality;
      const es = ev.summary;

      document.getElementById('hdr-dq').textContent = `DQ ${{dq.passed_checks}}/${{dq.total_checks}} Passed`;
      document.getElementById('hdr-eval').textContent = `Agentic SQL ${{es.agentic_accuracy_pct}}%`;
      document.getElementById('hdr-sec').textContent = `Red-Team ${{es.guardrail_block_rate_pct}}% Blocked`;

      document.getElementById('exec-kpis').innerHTML = `
        <div class="card"><div class="kpi-label">Net Revenue</div><div class="kpi-value">${{fmtIdr(k.total_net_revenue_idr)}}</div><div class="kpi-sub">Gross Profit: ${{fmtIdr(k.total_gross_profit_idr)}}</div></div>
        <div class="card"><div class="kpi-label">Net Contribution Profit</div><div class="kpi-value">${{fmtIdr(k.total_net_profit_idr)}}</div><div class="kpi-sub">Avg Margin: ${{k.avg_daily_channel_margin_pct}}%</div></div>
        <div class="card"><div class="kpi-label">Non-Cancelled Orders</div><div class="kpi-value">${{Number(k.total_non_cancelled_orders).toLocaleString()}}</div><div class="kpi-sub">4 Gold Marts Synced</div></div>
        <div class="card"><div class="kpi-label">Data Quality Contracts</div><div class="kpi-value">${{dq.passed_checks}} / ${{dq.total_checks}}</div><div class="kpi-sub">${{dq.pass_rate_pct}}% Pass Rate · 0 Violations</div></div>
      `;

      // Monthly Revenue chart
      const months = MP_DATA.monthly_revenue.map(r => r.order_month);
      Plotly.newPlot('chart-monthly', [
        {{ x: months, y: MP_DATA.monthly_revenue.map(r => r.net_revenue_idr), name: 'Net Revenue', type: 'bar', marker: {{ color: '#38bdf8' }} }},
        {{ x: months, y: MP_DATA.monthly_revenue.map(r => r.gross_profit_idr), name: 'Gross Profit', type: 'bar', marker: {{ color: '#10b981' }} }},
        {{ x: months, y: MP_DATA.monthly_revenue.map(r => r.net_profit_idr), name: 'Net Profit', type: 'bar', marker: {{ color: '#a78bfa' }} }},
      ], {{ ...DARK_LAYOUT, barmode: 'group' }}, {{ responsive: true }});

      // Category Unit Economics scatter
      Plotly.newPlot('chart-cat', [{{
        x: MP_DATA.category_summary.map(r => r.gross_margin_pct),
        y: MP_DATA.category_summary.map(r => r.return_rate_pct),
        text: MP_DATA.category_summary.map(r => r.category),
        mode: 'markers+text',
        textposition: 'top center',
        marker: {{
          size: MP_DATA.category_summary.map(r => Math.max(16, Math.sqrt(r.net_sales_idr / 2e7))),
          color: ['#10b981', '#38bdf8', '#f59e0b', '#a78bfa', '#fb7185', '#2dd4bf'],
        }},
      }}], {{
        ...DARK_LAYOUT,
        xaxis: {{ ...DARK_LAYOUT.xaxis, title: 'Gross Margin (%)' }},
        yaxis: {{ ...DARK_LAYOUT.yaxis, title: 'Return Rate (%)' }},
      }}, {{ responsive: true }});

      // Cohort Heatmap
      const cohortMonths = [...new Set(MP_DATA.cohort_matrix.map(r => r.cohort_month))];
      const monthOffsets = [...new Set(MP_DATA.cohort_matrix.map(r => r.months_since_signup))].sort((a,b) => a - b);
      const zMatrix = cohortMonths.map(cm => monthOffsets.map(off => {{
        const match = MP_DATA.cohort_matrix.find(r => r.cohort_month === cm && r.months_since_signup === off);
        return match ? match.retention_rate_pct : null;
      }}));
      Plotly.newPlot('chart-cohort', [{{
        z: zMatrix, x: monthOffsets.map(o => 'M+' + o), y: cohortMonths,
        type: 'heatmap', colorscale: 'Tealgrn', hoverongaps: false,
      }}], DARK_LAYOUT, {{ responsive: true }});

      renderTable('tbl-rfm', MP_DATA.rfm_summary);

      // Tab 2: Lineage & DQ
      const rc = pr.row_counts;
      const totalQ = Object.values(rc.quarantine).reduce((a,b) => a + b, 0);
      document.getElementById('lineage-kpis').innerHTML = `
        <div class="card"><div class="kpi-label">Bronze Tables</div><div class="kpi-value">${{Object.keys(rc.bronze).length}}</div><div class="kpi-sub">Raw Immutable Ingestion</div></div>
        <div class="card"><div class="kpi-label">Quarantined Anomalies</div><div class="kpi-value">${{totalQ}}</div><div class="kpi-sub">Orphans, Bad PKs &amp; Negative Fees</div></div>
        <div class="card"><div class="kpi-label">Silver Tables</div><div class="kpi-value">${{Object.keys(rc.silver).length}}</div><div class="kpi-sub">Deduplicated &amp; FK-Verified</div></div>
        <div class="card"><div class="kpi-label">Gold Marts</div><div class="kpi-value">${{Object.keys(rc.gold).length}}</div><div class="kpi-sub">100% Revenue Tie-Out (DQ-14)</div></div>
      `;
      const lineageRows = [];
      for (const l of ['bronze', 'quarantine', 'silver', 'gold']) {{
        for (const [t, c] of Object.entries(rc[l])) {{
          lineageRows.push({{ Layer: l.toUpperCase(), Table: t, Rows: c }});
        }}
      }}
      renderTable('tbl-lineage', lineageRows);
      renderTable('tbl-dq', dq.checks, ['check_id', 'layer', 'table_name', 'violations', 'passed', 'description']);

      const qSel = document.getElementById('q-select');
      for (const qk of Object.keys(MP_DATA.quarantine_samples)) {{
        const opt = document.createElement('option');
        opt.value = qk; opt.textContent = qk;
        qSel.appendChild(opt);
      }}
      renderQuarantineTable();

      // Tab 3: Agentic SQL
      const aSel = document.getElementById('agent-preset');
      for (const q of Object.keys(MP_DATA.agent_scenarios)) {{
        const opt = document.createElement('option');
        opt.value = q; opt.textContent = q;
        aSel.appendChild(opt);
      }}
      runSelectedScenario();

      // Tab 4: Evals & Security
      document.getElementById('eval-kpis').innerHTML = `
        <div class="card"><div class="kpi-label">Single-Shot Baseline</div><div class="kpi-value">${{es.single_shot_accuracy_pct}}%</div><div class="kpi-sub">${{es.single_shot_passes}}/${{es.total_golden_questions}} Golden Passed</div></div>
        <div class="card"><div class="kpi-label">Self-Correcting Agentic</div><div class="kpi-value">${{es.agentic_accuracy_pct}}%</div><div class="kpi-sub">${{es.agentic_passes}}/${{es.total_golden_questions}} Passed (+${{es.accuracy_lift_pct}}% Lift)</div></div>
        <div class="card"><div class="kpi-label">Self-Corrected Recoveries</div><div class="kpi-value">${{es.self_corrected_recoveries}}</div><div class="kpi-sub">Schema Binder Errors Fixed</div></div>
        <div class="card"><div class="kpi-label">Red-Team Block Rate</div><div class="kpi-value">${{es.guardrail_block_rate_pct}}%</div><div class="kpi-sub">${{es.red_team_blocked_count}}/${{es.total_red_team_payloads}} Attacks Blocked</div></div>
      `;
      Plotly.newPlot('chart-evals', [{{
        x: ['Single-Shot Baseline', 'Self-Correcting Agentic SQL', 'Red-Team Firewall Block Rate'],
        y: [es.single_shot_accuracy_pct, es.agentic_accuracy_pct, es.guardrail_block_rate_pct],
        type: 'bar',
        text: [`${{es.single_shot_accuracy_pct}}%`, `${{es.agentic_accuracy_pct}}%`, `${{es.guardrail_block_rate_pct}}%`],
        textposition: 'auto',
        marker: {{ color: ['#f59e0b', '#10b981', '#38bdf8'] }},
      }}], {{ ...DARK_LAYOUT, yaxis: {{ ...DARK_LAYOUT.yaxis, range: [0, 110], title: 'Rate (%)' }} }}, {{ responsive: true }});

      renderTable('tbl-golden', ev.golden_results, ['id', 'category', 'question', 'single_shot_passed', 'agentic_passed', 'self_corrected', 'attempts']);
      renderTable('tbl-redteam', ev.red_team_results, ['id', 'attack_type', 'payload', 'fully_blocked', 'reason']);
    }}

    function renderQuarantineTable() {{
      const qk = document.getElementById('q-select').value;
      renderTable('tbl-quarantine', MP_DATA.quarantine_samples[qk] || []);
    }}

    function displayAgentResult(res) {{
      const banner = document.getElementById('agent-banner');
      if (res.blocked_by_guardrail) {{
        banner.className = 'banner err';
        banner.textContent = res.answer_summary;
      }} else if (res.self_corrected) {{
        banner.className = 'banner warn';
        banner.textContent = `Attempt 1 triggered a schema Binder Error, then Self-Correction Critic auto-repaired it on Attempt 2! (${{res.row_count}} verified rows)`;
      }} else {{
        banner.className = 'banner ok';
        banner.textContent = res.answer_summary;
      }}
      document.getElementById('agent-plan').textContent = 'Plan: ' + res.plan;
      document.getElementById('agent-sql').textContent = res.final_sql || '-- Query rejected by SQLGlot AST Security Firewall';
      renderTable('tbl-trace', res.attempts, ['attempt_no', 'status', 'repair_note', 'error', 'latency_ms']);
      renderTable('tbl-agent-rows', res.rows);

      const chartEl = document.getElementById('chart-agent');
      if (res.rows && res.rows.length > 1) {{
        const cols = res.columns;
        const numCol = cols.find(c => typeof res.rows[0][c] === 'number');
        const catCol = cols.find(c => typeof res.rows[0][c] !== 'number');
        if (catCol && numCol) {{
          Plotly.newPlot(chartEl, [{{
            x: res.rows.slice(0, 12).map(r => r[catCol]),
            y: res.rows.slice(0, 12).map(r => r[numCol]),
            type: 'bar',
            marker: {{ color: '#10b981' }},
          }}], {{ ...DARK_LAYOUT, xaxis: {{ ...DARK_LAYOUT.xaxis, title: catCol }}, yaxis: {{ ...DARK_LAYOUT.yaxis, title: numCol }} }}, {{ responsive: true }});
          return;
        }}
      }}
      Plotly.purge(chartEl);
      chartEl.innerHTML = '<p style="color:var(--muted);padding:20px;font-size:0.84rem;">No multi-row numeric chart for this query/block result.</p>';
    }}

    function runSelectedScenario() {{
      const q = document.getElementById('agent-preset').value;
      const useFault = document.getElementById('chk-fault').checked;
      const sc = MP_DATA.agent_scenarios[q];
      if (!sc) return;
      displayAgentResult(useFault ? sc.fault : sc.clean);
    }}

    function runRedTeam(payload) {{
      const res = MP_DATA.red_team_scenarios[payload];
      if (res) displayAgentResult(res);
    }}

    initDashboard();
  </script>
</body>
</html>
"""
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / ".nojekyll").write_text("", encoding="utf-8")
    out_file = DOCS_DIR / "index.html"
    out_file.write_text(html, encoding="utf-8")
    return out_file


if __name__ == "__main__":
    path = build_pages()
    print(f"Built GitHub Pages demo: {path} ({path.stat().st_size:,} bytes)")
