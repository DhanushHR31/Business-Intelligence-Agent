import os
import requests
import json
import re
import pandas as pd
from dotenv import load_dotenv
from agent.query_parser import QueryIntent
from services.data_cleaner import clean_and_sync_all
from services.analytics import compute_kpis, get_sector_performance, get_deals_closing_this_month
from services.leadership import generate_deterministic_leadership_update
from services.database import get_user_settings

load_dotenv()

# Configuration
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3")
DEFAULT_LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").lower() # gemini, ollama, local

# Check if google-generativeai is installed
try:
    import google.generativeai as genai
    GEMINI_LIB_AVAILABLE = True
except ImportError:
    GEMINI_LIB_AVAILABLE = False

def extract_chart_config(text: str) -> tuple[str, dict]:
    """
    Finds and extracts a ```json ... ``` block at the end of the text.
    Returns (cleaned_text, chart_config_dict).
    """
    cleaned_text = text
    chart_config = None
    
    # Match json code block
    pattern = r"```json\s*(\{.*?\})\s*```"
    match = re.search(pattern, text, re.DOTALL | re.IGNORECASE)
    if match:
        try:
            chart_config = json.loads(match.group(1))
            # Remove the match from the text
            cleaned_text = text[:match.start()] + text[match.end():]
        except Exception as e:
            print(f"Error parsing generated chart JSON: {e}")
            
    # Also match null block
    null_pattern = r"```json\s*null\s*```"
    null_match = re.search(null_pattern, text, re.DOTALL | re.IGNORECASE)
    if null_match:
        cleaned_text = text[:null_match.start()] + text[null_match.end():]
        
    return cleaned_text.strip(), chart_config

def get_local_chart_config(intent: QueryIntent, kpis: dict, sector_perf: pd.DataFrame,
                           deals_df: pd.DataFrame = None, wo_df: pd.DataFrame = None) -> dict:
    """
    Returns the best chart config for the given intent using real data.
    """
    sp = sector_perf.copy()
    for col in ['pipeline_value', 'delivered_revenue']:
        sp[col] = pd.to_numeric(sp[col], errors='coerce').fillna(0.0)

    if intent.metric == "top_deals" and deals_df is not None and not deals_df.empty:
        d = deals_df.copy()
        d['value_lakhs'] = pd.to_numeric(d['value_lakhs'], errors='coerce').fillna(0.0)
        top = d.nlargest(intent.top_n, 'value_lakhs')
        return {
            "type": "bar",
            "title": f"Top {intent.top_n} Deals by Value",
            "labels": list(top['deal_name'].fillna('Unknown')),
            "values": [float(v) for v in top['value_lakhs']],
            "x_label": "Deal Name",
            "y_label": "Value (Lakhs)"
        }

    if intent.metric == "top_sectors":
        return {
            "type": "bar",
            "title": "Pipeline vs Revenue by Sector",
            "labels": list(sp["sector"]),
            "values": [float(v) for v in sp["pipeline_value"]],
            "values2": [float(v) for v in sp["delivered_revenue"]],
            "x_label": "Sector",
            "y_label": "Lakhs"
        }

    if intent.metric == "stage_breakdown" and deals_df is not None and not deals_df.empty:
        stage_counts = deals_df['stage'].value_counts()
        return {
            "type": "pie",
            "title": "Deal Stage Distribution",
            "labels": list(stage_counts.index),
            "values": [int(v) for v in stage_counts.values],
            "x_label": "Stage",
            "y_label": "Count"
        }

    if intent.metric == "owner_perf" and deals_df is not None and not deals_df.empty:
        d = deals_df.copy()
        d['value_lakhs'] = pd.to_numeric(d['value_lakhs'], errors='coerce').fillna(0.0)
        owner_grp = d.groupby('owner')['value_lakhs'].sum().sort_values(ascending=False).head(10)
        return {
            "type": "bar",
            "title": "Pipeline Value by Sales Owner",
            "labels": list(owner_grp.index),
            "values": [float(v) for v in owner_grp.values],
            "x_label": "Owner",
            "y_label": "Pipeline Value (Lakhs)"
        }

    if intent.metric == "delayed" and wo_df is not None and not wo_df.empty:
        wo = wo_df.copy()
        wo['revenue_lakhs'] = pd.to_numeric(wo['revenue_lakhs'], errors='coerce').fillna(0.0)
        delayed = wo[wo['status'].str.lower() == 'delayed']
        sec_counts = delayed['sector'].value_counts()
        return {
            "type": "bar",
            "title": "Delayed Projects by Sector",
            "labels": list(sec_counts.index),
            "values": [int(v) for v in sec_counts.values],
            "x_label": "Sector",
            "y_label": "Number of Delayed Projects"
        }

    if intent.metric == "completed" and wo_df is not None and not wo_df.empty:
        wo = wo_df.copy()
        wo['revenue_lakhs'] = pd.to_numeric(wo['revenue_lakhs'], errors='coerce').fillna(0.0)
        completed = wo[wo['status'].str.lower() == 'completed']
        rev_by_sec = completed.groupby('sector')['revenue_lakhs'].sum().sort_values(ascending=False)
        return {
            "type": "bar",
            "title": "Delivered Revenue from Completed Projects by Sector",
            "labels": list(rev_by_sec.index),
            "values": [float(v) for v in rev_by_sec.values],
            "x_label": "Sector",
            "y_label": "Revenue (Lakhs)"
        }

    if intent.metric in ("pipeline", "closing_soon"):
        return {
            "type": "pie",
            "title": "Pipeline Share by Sector",
            "labels": list(sp["sector"]),
            "values": [float(x) for x in sp["pipeline_value"]],
            "x_label": "Sector",
            "y_label": "Lakhs"
        }

    if intent.metric in ("revenue", "leadership", "combined"):
        return {
            "type": "bar",
            "title": "Pipeline vs Delivered Revenue by Sector",
            "labels": list(sp["sector"]),
            "values": [float(x) for x in sp["pipeline_value"]],
            "values2": [float(x) for x in sp["delivered_revenue"]],
            "x_label": "Sector",
            "y_label": "Lakhs"
        }

    if intent.sector:
        sec_data = sp[sp['sector'].str.lower() == intent.sector.lower()]
        if not sec_data.empty:
            return {
                "type": "bar",
                "title": f"{intent.sector.title()} Sector: Pipeline vs Revenue",
                "labels": ["Expected Pipeline", "Delivered Revenue"],
                "values": [float(sec_data['pipeline_value'].iloc[0]),
                           float(sec_data['delivered_revenue'].iloc[0])],
                "x_label": "Metric",
                "y_label": "Lakhs"
            }

    return None


def run_local_rules_agent(intent: QueryIntent, kpis: dict, sector_perf: pd.DataFrame,
                           warnings: list, deals_df: pd.DataFrame = None,
                           wo_df: pd.DataFrame = None) -> str:
    """
    Improved local agent: fetches the real dataset, analyses it, and returns
    clear plain-English answers for 15+ query types.
    """
    # ── Helper: safe numeric coerce ──────────────────────────────────────────
    def to_float(series):
        return pd.to_numeric(series, errors='coerce').fillna(0.0)

    # ── Warning summary ──────────────────────────────────────────────────────
    if warnings:
        warn_lines = [f"- [{w.get('warning_type','?')}] {w.get('description','')}" for w in warnings[:4]]
        if len(warnings) > 4:
            warn_lines.append(f"- ...and {len(warnings)-4} more minor data issues.")
        warning_sec = "\n".join(warn_lines)
    else:
        warning_sec = "- No data issues found. All records are clean."

    # Ensure dataframes exist
    if deals_df is None:
        deals_df = pd.DataFrame()
    if wo_df is None:
        wo_df = pd.DataFrame()

    sp = sector_perf.copy()
    for col in ['pipeline_value', 'delivered_revenue']:
        sp[col] = to_float(sp[col])

    # ════════════════════════════════════════════════════════════════════════
    # 1. TOP DEALS
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "top_deals":
        d = deals_df.copy()
        if d.empty:
            return "No deals data available."
        d['value_lakhs'] = to_float(d['value_lakhs'])
        if intent.sector:
            d = d[d['sector'].str.lower() == intent.sector.lower()]
        top = d.nlargest(intent.top_n, 'value_lakhs')
        sector_note = f" in **{intent.sector}** sector" if intent.sector else ""
        lines = []
        for i, (_, row) in enumerate(top.iterrows(), 1):
            close = row.get('expected_close_date', 'N/A') or 'N/A'
            lines.append(
                f"**{i}. {row.get('deal_name','Unknown')}** — ₹{row['value_lakhs']:.1f} Lakhs "
                f"| Stage: {row.get('stage','?')} | Owner: {row.get('owner','?')} | Close: {close}"
            )
        total = top['value_lakhs'].sum()
        avg = top['value_lakhs'].mean()
        return f"""### Top {intent.top_n} Deals by Value{sector_note}

Here are your **{intent.top_n} highest-value deals** currently in the pipeline:

{chr(10).join(lines)}

---
**Quick Stats:**
- Combined value of top {intent.top_n} deals: **₹{total:.1f} Lakhs**
- Average deal size: **₹{avg:.1f} Lakhs**
- These {intent.top_n} deals represent **{(total/kpis.get('pipeline_value_lakhs',1)*100):.1f}%** of your total pipeline.

**Recommendation:** Prioritise follow-up on deals at *Negotiation* or *Proposal Sent* stage to accelerate closures.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 2. TOP SECTORS / SECTOR COMPARISON
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "top_sectors":
        if sp.empty:
            return "No sector data available."
        top_pipe_sec = sp.sort_values('pipeline_value', ascending=False).iloc[0]
        top_rev_sec  = sp.sort_values('delivered_revenue', ascending=False).iloc[0]
        lines = []
        for _, row in sp.iterrows():
            pipe_pct = (row['pipeline_value'] / sp['pipeline_value'].sum() * 100) if sp['pipeline_value'].sum() > 0 else 0
            rev_pct  = (row['delivered_revenue'] / sp['delivered_revenue'].sum() * 100) if sp['delivered_revenue'].sum() > 0 else 0
            lines.append(
                f"- **{row['sector']}** — Pipeline: ₹{row['pipeline_value']:.1f}L ({pipe_pct:.0f}%) | "
                f"Revenue Delivered: ₹{row['delivered_revenue']:.1f}L ({rev_pct:.0f}%) | "
                f"Deals: {int(row.get('active_deals',0))} | Projects: {int(row.get('completed_projects',0))}"
            )
        return f"""### Sector-wise Business Performance Breakdown

Your company operates across **{len(sp)} sectors**. Here is how each is performing:

{chr(10).join(lines)}

---
**Key Findings:**
- **Highest pipeline sector**: {top_pipe_sec['sector']} with ₹{top_pipe_sec['pipeline_value']:.1f} Lakhs in open deals.
- **Highest revenue sector**: {top_rev_sec['sector']} has delivered ₹{top_rev_sec['delivered_revenue']:.1f} Lakhs in completed projects.
- Total company pipeline: **₹{kpis.get('pipeline_value_lakhs',0):.1f} Lakhs** across {kpis.get('active_deals',0)} deals.
- Total delivered revenue: **₹{kpis.get('delivered_revenue_lakhs',0):.1f} Lakhs** from {kpis.get('completed_projects',0)} projects.

**Recommendation:** Focus sales effort on {top_pipe_sec['sector']} to convert high-value pipeline into revenue.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 3. DELAYED PROJECTS
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "delayed":
        wo = wo_df.copy()
        if wo.empty:
            return "No work orders data available."
        wo['revenue_lakhs'] = to_float(wo['revenue_lakhs'])
        delayed = wo[wo['status'].str.lower() == 'delayed']
        if delayed.empty:
            return "Great news! There are **no delayed projects** in your current work orders. All projects are on track."
        delayed_rev = delayed['revenue_lakhs'].sum()
        by_sector = delayed.groupby('sector').size().sort_values(ascending=False)
        lines = []
        for _, row in delayed.head(10).iterrows():
            lines.append(
                f"- **{row.get('project_name','Unknown')}** ({row.get('sector','?')}) | "
                f"Customer: {row.get('customer_name','?')} | "
                f"Revenue at Risk: ₹{row['revenue_lakhs']:.1f}L | "
                f"Due: {row.get('delivery_date','N/A')}"
            )
        sec_lines = [f"  - {sec}: {cnt} project(s)" for sec, cnt in by_sector.items()]
        return f"""### Delayed Projects Report

You currently have **{len(delayed)} delayed project(s)** that need immediate attention.

**Delayed Projects List:**
{chr(10).join(lines)}{"" if len(delayed) <= 10 else f"{chr(10)}  ...and {len(delayed)-10} more."}

---
**Impact Analysis:**
- Total revenue at risk from delays: **₹{delayed_rev:.1f} Lakhs**
- Delays by sector:
{chr(10).join(sec_lines)}

**Data Quality:**
{warning_sec}

**Recommendation:** Immediately escalate the top 3 delayed projects to the operations lead. Set a 48-hour resolution review.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 4. COMPLETED PROJECTS
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "completed":
        wo = wo_df.copy()
        if wo.empty:
            return "No work orders data available."
        wo['revenue_lakhs'] = to_float(wo['revenue_lakhs'])
        completed = wo[wo['status'].str.lower() == 'completed']
        if completed.empty:
            return "No completed projects found in the current dataset."
        total_rev = completed['revenue_lakhs'].sum()
        avg_rev   = completed['revenue_lakhs'].mean()
        best = completed.nlargest(5, 'revenue_lakhs')
        by_sec = completed.groupby('sector')['revenue_lakhs'].sum().sort_values(ascending=False)
        lines = []
        for _, row in best.iterrows():
            lines.append(
                f"- **{row.get('project_name','Unknown')}** ({row.get('sector','?')}) | "
                f"Revenue: ₹{row['revenue_lakhs']:.1f}L | Customer: {row.get('customer_name','?')}"
            )
        sec_lines = [f"  - {sec}: ₹{rev:.1f}L" for sec, rev in by_sec.items()]
        return f"""### Completed Projects & Revenue Delivery

Your team has successfully completed **{len(completed)} work orders**, generating real revenue for the company.

**Top 5 Revenue-Generating Completed Projects:**
{chr(10).join(lines)}

---
**Revenue Summary:**
- Total delivered revenue: **₹{total_rev:.1f} Lakhs**
- Average revenue per completed project: **₹{avg_rev:.1f} Lakhs**
- Revenue by sector:
{chr(10).join(sec_lines)}

**Comparison with Pipeline:**
- Current open pipeline: ₹{kpis.get('pipeline_value_lakhs',0):.1f}L (potential future revenue)
- Already delivered: ₹{total_rev:.1f}L (confirmed)

**Recommendation:** Replicate the processes of your top-performing sectors in others to increase delivery speed.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 5. ACTIVE PROJECTS
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "active_projects":
        wo = wo_df.copy()
        if wo.empty:
            return "No work orders data available."
        wo['revenue_lakhs'] = to_float(wo['revenue_lakhs'])
        active = wo[wo['status'].str.lower().isin(['in progress', 'pending', 'active', 'ongoing'])]
        if active.empty:
            return "No active (in-progress) projects found in your current work orders."
        total_active_rev = active['revenue_lakhs'].sum()
        by_sec = active.groupby('sector').size().sort_values(ascending=False)
        lines = []
        for _, row in active.head(10).iterrows():
            lines.append(
                f"- **{row.get('project_name','Unknown')}** ({row.get('sector','?')}) | "
                f"Status: {row.get('status','?')} | Revenue: ₹{row['revenue_lakhs']:.1f}L | "
                f"Due: {row.get('delivery_date','N/A')}"
            )
        return f"""### Active & In-Progress Projects

You currently have **{len(active)} active project(s)** under execution.

**Project List (Top 10):**
{chr(10).join(lines)}{"" if len(active)<=10 else f"{chr(10)}  ...and {len(active)-10} more."}

---
**Summary:**
- Total revenue to be delivered from active projects: **₹{total_active_rev:.1f} Lakhs**
- Active projects by sector: {", ".join([f"{s} ({c})" for s, c in by_sec.items()])}
- Delayed projects (needing attention): **{kpis.get('delayed_projects', 0)}**

**Recommendation:** Review delivery timelines weekly and ensure no active project crosses into "delayed" status.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 6. CLOSING SOON
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "closing_soon":
        d = deals_df.copy()
        if d.empty:
            return "No deals data available."
        d['value_lakhs'] = to_float(d['value_lakhs'])
        # filter open deals with close date this month
        from datetime import datetime
        now = datetime.now()
        closing = []
        for _, row in d.iterrows():
            try:
                dt_str = str(row.get('expected_close_date','') or '')
                if not dt_str or dt_str.lower() in ['none','nan','']:
                    continue
                dt = datetime.strptime(dt_str[:10], '%Y-%m-%d')
                if dt.month == now.month and dt.year == now.year:
                    closing.append(row)
            except Exception:
                continue
        if not closing:
            return f"No deals are scheduled to close this month ({now.strftime('%B %Y')}). Consider following up with prospects to set expected close dates."
        closing_df = pd.DataFrame(closing)
        total_val = closing_df['value_lakhs'].sum()
        lines = []
        for _, row in closing_df.iterrows():
            lines.append(
                f"- **{row.get('deal_name','Unknown')}** ({row.get('sector','?')}) | "
                f"₹{row['value_lakhs']:.1f}L | Stage: {row.get('stage','?')} | Owner: {row.get('owner','?')}"
            )
        return f"""### Deals Closing This Month — {now.strftime("%B %Y")}

You have **{len(closing_df)} deal(s)** scheduled to close this month with a combined value of **₹{total_val:.1f} Lakhs**.

**Closing Deals:**
{chr(10).join(lines)}

---
**Action Required:**
- Deals at *Negotiation* stage are closest to closing — prioritise these.
- Deals at *Lead* or *Proposal Sent* stage may need extra effort to close on time.
- If any deal misses this month's close, update the expected close date in Monday.com immediately.

**Recommendation:** Assign a dedicated closer to each deal this week to hit the monthly revenue target.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 7. OWNER / SALES PERSON PERFORMANCE
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "owner_perf":
        d = deals_df.copy()
        if d.empty:
            return "No deals data available."
        d['value_lakhs'] = to_float(d['value_lakhs'])
        grp = d.groupby('owner').agg(
            total_value=('value_lakhs', 'sum'),
            deal_count=('deal_name', 'count')
        ).sort_values('total_value', ascending=False).head(10)
        lines = []
        for rank, (owner, row) in enumerate(grp.iterrows(), 1):
            avg = row['total_value'] / row['deal_count'] if row['deal_count'] > 0 else 0
            lines.append(
                f"**{rank}. {owner}** — ₹{row['total_value']:.1f}L across "
                f"{int(row['deal_count'])} deals (avg ₹{avg:.1f}L per deal)"
            )
        top_owner = grp.index[0]
        top_val   = grp['total_value'].iloc[0]
        return f"""### Sales Owner Performance Ranking

Here is how your sales team is performing by total pipeline value:

{chr(10).join(lines)}

---
**Key Insights:**
- **Top performer**: {top_owner} is leading with ₹{top_val:.1f} Lakhs in pipeline value.
- Total sales team pipeline: **₹{kpis.get('pipeline_value_lakhs',0):.1f} Lakhs** across {kpis.get('active_deals',0)} deals.
- Consider sharing {top_owner}'s approach with lower-performing team members.

**Recommendation:** Run a weekly pipeline review session. Focus coaching on owners with high deal counts but low values — they may need deal qualification training.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 8. STAGE BREAKDOWN
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "stage_breakdown":
        d = deals_df.copy()
        if d.empty:
            return "No deals data available."
        d['value_lakhs'] = to_float(d['value_lakhs'])
        stage_grp = d.groupby('stage').agg(
            count=('deal_name', 'count'),
            total_value=('value_lakhs', 'sum')
        ).sort_values('total_value', ascending=False)
        lines = []
        for stage, row in stage_grp.iterrows():
            pct = (row['total_value'] / d['value_lakhs'].sum() * 100) if d['value_lakhs'].sum() > 0 else 0
            lines.append(
                f"- **{stage}**: {int(row['count'])} deals | ₹{row['total_value']:.1f}L ({pct:.0f}% of pipeline)"
            )
        return f"""### Deal Stage Distribution (Sales Funnel)

Your **{len(d)} active deals** are spread across the following pipeline stages:

{chr(10).join(lines)}

---
**Funnel Health Insights:**
- Total pipeline value: **₹{kpis.get('pipeline_value_lakhs',0):.1f} Lakhs**
- Risk-adjusted (weighted) pipeline: **₹{kpis.get('weighted_pipeline_lakhs',0):.1f} Lakhs**
- Pipeline Health Score: **{kpis.get('pipeline_health_score',0)}/100**

**Recommendation:** If too many deals are stuck at "Lead" stage, run a qualification sweep. Deals at "Negotiation" stage are highest priority for closure this week.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 9. CUSTOMER ANALYSIS
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "customer":
        wo = wo_df.copy()
        if wo.empty:
            return "No work orders data available."
        wo['revenue_lakhs'] = to_float(wo['revenue_lakhs'])
        cust_grp = wo.groupby('customer_name').agg(
            project_count=('project_name', 'count'),
            total_revenue=('revenue_lakhs', 'sum')
        ).sort_values('total_revenue', ascending=False).head(10)
        lines = []
        for cust, row in cust_grp.iterrows():
            lines.append(
                f"- **{cust}** — {int(row['project_count'])} project(s) | Revenue: ₹{row['total_revenue']:.1f}L"
            )
        top_cust = cust_grp.index[0]
        top_rev  = cust_grp['total_revenue'].iloc[0]
        return f"""### Customer Analysis — Work Orders

Your top **{len(cust_grp)} customers** by revenue delivered:

{chr(10).join(lines)}

---
**Key Insights:**
- **Top customer**: {top_cust} has generated ₹{top_rev:.1f} Lakhs in project revenue.
- Total customers in database: {wo['customer_name'].nunique()}
- Average revenue per customer: ₹{wo.groupby('customer_name')['revenue_lakhs'].sum().mean():.1f}L

**Recommendation:** Focus account management on your top 3 customers — they likely drive 70%+ of your revenue. Explore upsell or renewal opportunities with them.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 10. DATA QUALITY
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "data_quality":
        d_missing_dates = deals_df['expected_close_date'].isna().sum() if not deals_df.empty and 'expected_close_date' in deals_df.columns else 0
        d_missing_val   = (pd.to_numeric(deals_df['value_lakhs'], errors='coerce').isna().sum()) if not deals_df.empty else 0
        wo_missing_rev  = (pd.to_numeric(wo_df['revenue_lakhs'], errors='coerce').isna().sum()) if not wo_df.empty else 0
        total_deals     = len(deals_df)
        total_wo        = len(wo_df)
        return f"""### Data Quality Report

Here is a full audit of your current dataset:

**Deals Board ({total_deals} records):**
- Missing expected close dates: **{d_missing_dates} deal(s)** — these cannot be forecast accurately.
- Missing or zero deal values: **{d_missing_val} deal(s)** — pipeline value may be understated.

**Work Orders Board ({total_wo} records):**
- Missing or zero revenue values: **{wo_missing_rev} work order(s)** — revenue reporting may be understated.
- Delayed projects: **{kpis.get('delayed_projects',0)}** requiring status update.

**Detected Warnings:**
{warning_sec}

**Overall Data Health Score:** {"Good (>90% complete)" if (d_missing_dates + d_missing_val + wo_missing_rev) < 20 else "Needs Attention (>20 issues found)"}

**Recommendation:** Ask your sales team to update all expected close dates in Monday.com within the next 48 hours. Missing data causes forecast errors that impact business planning.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 11. PIPELINE
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "pipeline":
        sector_lines = []
        for _, row in sp.sort_values('pipeline_value', ascending=False).iterrows():
            pct = (row['pipeline_value'] / sp['pipeline_value'].sum() * 100) if sp['pipeline_value'].sum() > 0 else 0
            sector_lines.append(f"  - **{row['sector']}**: ₹{row['pipeline_value']:.1f}L ({pct:.0f}%) across {int(row.get('active_deals',0))} deals")
        return f"""### Sales Pipeline Analysis

Your company has a total sales pipeline of **₹{kpis.get('pipeline_value_lakhs',0):.1f} Lakhs** across **{kpis.get('active_deals',0)} active deals**.

**Pipeline by Sector:**
{chr(10).join(sector_lines)}

**Pipeline Health Metrics:**
- Risk-adjusted (weighted) pipeline: **₹{kpis.get('weighted_pipeline_lakhs',0):.1f} Lakhs**
  *(Weighted by stage probability: Lead=15%, Proposal=40%, Negotiation=70%, Contract=100%)*
- If all open deals close: estimated total revenue = **₹{kpis.get('revenue_forecast_lakhs',0):.1f} Lakhs**
- Pipeline Health Score: **{kpis.get('pipeline_health_score',0)}/100**

**Data Quality:**
{warning_sec}

**Recommendation:** Focus immediately on deals in *Negotiation* stage — they have the highest probability of closing and boosting near-term revenue.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 12. REVENUE
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "revenue":
        wo = wo_df.copy()
        wo['revenue_lakhs'] = to_float(wo['revenue_lakhs']) if not wo.empty else wo.get('revenue_lakhs', pd.Series())
        sector_lines = []
        for _, row in sp.sort_values('delivered_revenue', ascending=False).iterrows():
            pct = (row['delivered_revenue'] / sp['delivered_revenue'].sum() * 100) if sp['delivered_revenue'].sum() > 0 else 0
            sector_lines.append(f"  - **{row['sector']}**: ₹{row['delivered_revenue']:.1f}L ({pct:.0f}%) — {int(row.get('completed_projects',0))} projects")
        return f"""### Revenue & Project Delivery Summary

Your company has delivered **₹{kpis.get('delivered_revenue_lakhs',0):.1f} Lakhs** in revenue from **{kpis.get('completed_projects',0)} completed work orders**.

**Revenue by Sector:**
{chr(10).join(sector_lines)}

**Operational Status:**
- Active projects currently being executed: **{kpis.get('active_projects',0)}**
- Delayed projects requiring attention: **{kpis.get('delayed_projects',0)}**
- Revenue forecast (pipeline + delivered): **₹{kpis.get('revenue_forecast_lakhs',0):.1f} Lakhs**

**Comparison:**
- Open Sales Pipeline (not yet delivered): ₹{kpis.get('pipeline_value_lakhs',0):.1f}L
- Already delivered: ₹{kpis.get('delivered_revenue_lakhs',0):.1f}L
- Delivery ratio: {(kpis.get('delivered_revenue_lakhs',0)/kpis.get('revenue_forecast_lakhs',1)*100):.0f}% of total forecast already realised

**Recommendation:** Push operations team to clear the {kpis.get('delayed_projects',0)} delayed project(s) — they directly reduce delivered revenue totals.
"""

    # ════════════════════════════════════════════════════════════════════════
    # 13. SECTOR-SPECIFIC
    # ════════════════════════════════════════════════════════════════════════
    if intent.sector:
        d_sec = deals_df[deals_df['sector'].str.lower() == intent.sector.lower()] if not deals_df.empty else pd.DataFrame()
        w_sec = wo_df[wo_df['sector'].str.lower() == intent.sector.lower()] if not wo_df.empty else pd.DataFrame()
        if not d_sec.empty:
            d_sec = d_sec.copy()
            d_sec['value_lakhs'] = to_float(d_sec['value_lakhs'])
        if not w_sec.empty:
            w_sec = w_sec.copy()
            w_sec['revenue_lakhs'] = to_float(w_sec['revenue_lakhs'])

        sec_data = sp[sp['sector'].str.lower() == intent.sector.lower()]
        pipe_val  = float(sec_data['pipeline_value'].iloc[0])   if not sec_data.empty else 0.0
        del_rev   = float(sec_data['delivered_revenue'].iloc[0]) if not sec_data.empty else 0.0
        tot_pipe  = kpis.get('pipeline_value_lakhs', 1.0)
        pct       = (pipe_val / tot_pipe * 100) if tot_pipe > 0 else 0

        delayed_in_sector = len(w_sec[w_sec['status'].str.lower() == 'delayed']) if not w_sec.empty else 0
        completed_in_sec  = len(w_sec[w_sec['status'].str.lower() == 'completed']) if not w_sec.empty else 0
        deal_owners = d_sec['owner'].value_counts().head(3).to_dict() if not d_sec.empty else {}
        owner_str = ", ".join([f"{o} ({c} deals)" for o, c in deal_owners.items()]) or "N/A"

        return f"""### {intent.sector} Sector — Business Intelligence Report

**Sales Pipeline:**
- {int(sec_data['active_deals'].iloc[0]) if not sec_data.empty else 0} active deals in the {intent.sector} sector.
- Total expected pipeline value: **₹{pipe_val:.1f} Lakhs** — this is **{pct:.1f}%** of the company's overall pipeline.
- Top sales owners in this sector: {owner_str}

**Operations & Delivery:**
- Completed projects: **{completed_in_sec}** — delivering ₹{del_rev:.1f} Lakhs in revenue.
- Active in-progress projects: **{len(w_sec[w_sec['status'].str.lower().isin(['in progress','pending','active'])]) if not w_sec.empty else 0}**
- Delayed projects needing attention: **{delayed_in_sector}**

**Financial Position:**
- Pipeline (expected): ₹{pipe_val:.1f}L
- Revenue delivered: ₹{del_rev:.1f}L
- Conversion ratio: {(del_rev/pipe_val*100):.0f}% of pipeline already delivered {"✅" if del_rev > 0 else "⚠️"}

**Data Quality:**
{warning_sec}

**Recommendation:** {"Focus on clearing delayed projects immediately to protect the sector's revenue reputation." if delayed_in_sector > 0 else f"Good operational health! Push sales team to move {intent.sector} deals from Proposal to Negotiation stage."}
"""

    # ════════════════════════════════════════════════════════════════════════
    # 14. LEADERSHIP UPDATE
    # ════════════════════════════════════════════════════════════════════════
    if intent.metric == "leadership":
        return generate_deterministic_leadership_update(kpis, sp, warnings)

    # ════════════════════════════════════════════════════════════════════════
    # 15. COMBINED / GENERAL OVERVIEW (default)
    # ════════════════════════════════════════════════════════════════════════
    top_sec_pipe = sp.sort_values('pipeline_value', ascending=False).iloc[0]['sector'] if not sp.empty else "N/A"
    top_sec_rev  = sp.sort_values('delivered_revenue', ascending=False).iloc[0]['sector'] if not sp.empty else "N/A"
    return f"""### Business Intelligence Overview

Here is your company's complete business snapshot based on the latest data from Monday.com:

**Sales Pipeline (Deals Board):**
- Total open deals: **{kpis.get('active_deals',0)}** with a combined value of **₹{kpis.get('pipeline_value_lakhs',0):.1f} Lakhs**
- Risk-adjusted forecast: **₹{kpis.get('weighted_pipeline_lakhs',0):.1f} Lakhs**
- Pipeline health score: **{kpis.get('pipeline_health_score',0)}/100**
- Leading sector by pipeline: **{top_sec_pipe}**

**Operations & Revenue (Work Orders Board):**
- Completed projects: **{kpis.get('completed_projects',0)}** delivering **₹{kpis.get('delivered_revenue_lakhs',0):.1f} Lakhs** in revenue
- Active in-progress projects: **{kpis.get('active_projects',0)}**
- Delayed projects (requiring attention): **{kpis.get('delayed_projects',0)}**
- Leading revenue sector: **{top_sec_rev}**

**Financial Forecast:**
- If all open deals close: expected revenue = **₹{kpis.get('revenue_forecast_lakhs',0):.1f} Lakhs**
- Already delivered: ₹{kpis.get('delivered_revenue_lakhs',0):.1f}L ({(kpis.get('delivered_revenue_lakhs',0)/kpis.get('revenue_forecast_lakhs',1)*100):.0f}% of total forecast)

**Data Quality:**
{warning_sec}

**Recommendations:**
1. Focus on deals in the *Negotiation* stage — they are closest to closing.
2. Resolve the {kpis.get('delayed_projects',0)} delayed project(s) to protect revenue.
3. Ensure all open deals have expected close dates set for accurate forecasting.
"""

def run_local_rules_agent(intent: QueryIntent, kpis: dict, sector_perf: pd.DataFrame, warnings: list) -> str:
    """
    Fallback agent that uses deterministic templates and metrics to build the response.
    """
    warning_sec = ""
    if warnings:
        warn_lines = []
        for w in warnings[:5]:
            warn_lines.append(f"- [{w['warning_type']}] {w['description']}")
        if len(warnings) > 5:
            warn_lines.append(f"- ... and {len(warnings) - 5} more issues identified.")
        warning_sec = "\n".join(warn_lines)
    else:
        warning_sec = "- No critical data issues identified. Database is fully clean."

    if intent.sector:
        sec_data = sector_perf[sector_perf['sector'].str.lower() == intent.sector.lower()]
        active_deals = int(sec_data['active_deals'].iloc[0]) if not sec_data.empty else 0
        pipeline_val = sec_data['pipeline_value'].iloc[0] if not sec_data.empty else 0.0
        completed_proj = int(sec_data['completed_projects'].iloc[0]) if not sec_data.empty else 0
        delivered_rev = sec_data['delivered_revenue'].iloc[0] if not sec_data.empty else 0.0
        
        total_pipe = kpis.get("pipeline_value_lakhs", 1.0)
        percentage = (pipeline_val / total_pipe * 100) if total_pipe > 0 else 0
        
        return f"""### {intent.sector.title()} Sector Business Performance Summary

**Pipeline Status:**
- {active_deals} active deals in progress.
- Total expected sales pipeline value is **₹{pipeline_val:.1f} Lakhs**.

**Operational Delivery:**
- {completed_proj} completed work orders delivered.
- Actual generated revenue stands at **₹{delivered_rev:.1f} Lakhs**.

**Sector Assessment:**
- {intent.sector.title()} sector represents **{percentage:.1f}%** of the overall company sales pipeline.
- Cross-referencing records found some warnings that are listed in the logs.

**Data Issues & Warnings:**
{warning_sec}

**Next Steps:**
- Follow up on open proposals in {intent.sector.title()} to close pipeline.
- Verify expected close dates on all open deals.
"""

    if intent.metric == "leadership":
        return generate_deterministic_leadership_update(kpis, sector_perf, warnings)
        
    if intent.metric == "pipeline":
        return f"""### Sales Pipeline Performance Analysis

- **Total Pipeline Value**: ₹{kpis['pipeline_value_lakhs']:.1f} Lakhs across **{kpis['active_deals']} open deals**.
- **Risk-Adjusted (Weighted) Value**: ₹{kpis['weighted_pipeline_lakhs']:.1f} Lakhs.
- **Pipeline Health Score**: **{kpis['pipeline_health_score']}/100**
- **Forecast Status**: If current open proposals close as expected, total revenue will expand to **₹{kpis['revenue_forecast_lakhs']:.1f} Lakhs**.

**Data Quality Notice:**
{warning_sec}
"""

    if intent.metric == "revenue":
        return f"""### Revenue and Project Delivery Audit

- **Delivered Revenue**: ₹{kpis['delivered_revenue_lakhs']:.1f} Lakhs from **{kpis['completed_projects']} completed work orders**.
- **Active Operations**: {kpis['active_projects']} active project(s) currently under execution.
- **Project Delays**: {kpis['delayed_projects']} delayed project(s) requiring immediate intervention.

**Operational Data Quality warnings:**
{warning_sec}
"""

    return f"""### General Corporate Intelligence Summary

- **Pipeline Value**: ₹{kpis['pipeline_value_lakhs']:.1f} Lakhs ({kpis['active_deals']} open deals)
- **Delivered Revenue**: ₹{kpis['delivered_revenue_lakhs']:.1f} Lakhs ({kpis['completed_projects']} completed projects)
- **Weighted Forecast**: ₹{kpis['revenue_forecast_lakhs']:.1f} Lakhs
- **Delayed Operations**: {kpis['delayed_projects']} projects currently delayed

**Data Quality notice:**
{warning_sec}
"""

def query_gemini_api(prompt: str, api_key: str = None) -> str:
    if not GEMINI_LIB_AVAILABLE:
        return "Gemini library is not installed."
        
    api_key_use = api_key or os.getenv("GEMINI_API_KEY")
    if not api_key_use:
        return "Gemini API key is missing. Please configure it in the User Profile or .env file."
        
    try:
        genai.configure(api_key=api_key_use)
        model_name = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
        model = genai.GenerativeModel(
            model_name=model_name,
            system_instruction="You are an elite Business Intelligence AI Agent assisting a CEO/Founder. Summarize data points, outline risks, identify and call out missing/messy data issues, and provide recommendations."
        )
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        return f"Error calling Gemini API: {e}"

def query_ollama_api(prompt: str) -> str:
    payload = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "system": "You are a CEO-level AI Business Intelligence Agent. Analyze the data, point out missing values or risks, and output formatted insights.",
        "stream": False
    }
    
    try:
        response = requests.post(OLLAMA_URL, json=payload, timeout=20)
        if response.status_code == 200:
            return response.json().get("response", "No response content.")
        else:
            return f"Ollama API returned error code {response.status_code}: {response.text}"
    except Exception as e:
        return f"Error connecting to local Ollama LLM: {e}. Ensure Ollama is running on {OLLAMA_URL}."

def process_founder_query(query: str, provider: str = None, username: str = "admin") -> dict:
    """
    Main entry point for processing the CEO's query.
    """
    # 1. Parse query
    intent = QueryIntent(query)
    
    # 2. Clean data & sync
    cleaned_deals, cleaned_wo, warnings = clean_and_sync_all()
    
    # Force numeric types (sanitize_df from SQLite may return strings)
    for col in ['value_lakhs']:
        if col in cleaned_deals.columns:
            cleaned_deals[col] = pd.to_numeric(cleaned_deals[col], errors='coerce').fillna(0.0)
    for col in ['revenue_lakhs']:
        if col in cleaned_wo.columns:
            cleaned_wo[col] = pd.to_numeric(cleaned_wo[col], errors='coerce').fillna(0.0)
    
    # 3. Compute metrics
    kpis = compute_kpis(cleaned_deals, cleaned_wo)
    sector_perf = get_sector_performance(cleaned_deals, cleaned_wo)
    closing_deals = get_deals_closing_this_month(cleaned_deals)
    
    # Filter datasets for context
    filtered_deals = cleaned_deals
    filtered_wo = cleaned_wo
    if intent.sector:
        filtered_deals = cleaned_deals[cleaned_deals['sector'].str.lower() == intent.sector.lower()]
        filtered_wo = cleaned_wo[cleaned_wo['sector'].str.lower() == intent.sector.lower()]
        
    # Get user settings (containing gemini_api_key and preferred provider)
    settings = get_user_settings(username)
    user_gemini_key = settings.get("gemini_api_key") or os.getenv("GEMINI_API_KEY")
    active_provider = (provider or settings.get("llm_provider") or DEFAULT_LLM_PROVIDER).lower()
    
    # 4. Formulate LLM prompt (instructing it to generate a rich summary + chart config)
    # Compute a sector summary string for context
    sector_summary_lines = []
    for _, row in sector_perf.iterrows():
        delayed = int(row.get('delayed_projects', 0))
        sector_summary_lines.append(
            f"  - {row['sector']}: Pipeline=₹{row['pipeline_value']:.1f}L ({int(row['active_deals'])} deals), "
            f"Delivered=₹{row['delivered_revenue']:.1f}L ({int(row['completed_projects'])} completed, {delayed} delayed)"
        )
    sector_summary_str = "\n".join(sector_summary_lines)
    
    # Top 5 deals for context — ensure numeric sorting works
    filtered_deals = filtered_deals.copy()
    filtered_deals['value_lakhs'] = pd.to_numeric(filtered_deals['value_lakhs'], errors='coerce').fillna(0.0)
    top_deals_str = (
        filtered_deals.nlargest(min(5, len(filtered_deals)), 'value_lakhs')[
            ['deal_name', 'sector', 'value_lakhs', 'stage', 'expected_close_date', 'status']
        ].to_string(index=False)
        if not filtered_deals.empty else "No deals in this filter."
    )
    # Delayed work orders
    filtered_wo = filtered_wo.copy()
    filtered_wo['revenue_lakhs'] = pd.to_numeric(filtered_wo['revenue_lakhs'], errors='coerce').fillna(0.0)
    delayed_wo = filtered_wo[filtered_wo['status'].str.lower().str.contains('delay|overdue|stuck', na=False)]
    delayed_wo_str = (
        delayed_wo[['work_order_id', 'project_name', 'sector', 'revenue_lakhs', 'delivery_date', 'customer_name']].to_string(index=False)
        if not delayed_wo.empty else "No explicitly delayed work orders found."
    )
    
    prompt = f"""
You are an elite Business Intelligence AI Agent advising a CEO/Founder of a growing company.
Answer the following question with a comprehensive, plain-English summary first, followed by a chart.

FOUNDER QUERY: "{query}"

====== KEY BUSINESS METRICS ======
- Total Sales Pipeline: ₹{kpis['pipeline_value_lakhs']:.1f} Lakhs ({kpis['active_deals']} active deals)
- Risk-Adjusted (Weighted) Pipeline: ₹{kpis['weighted_pipeline_lakhs']:.1f} Lakhs
- Revenue Delivered (Completed Projects): ₹{kpis['delivered_revenue_lakhs']:.1f} Lakhs ({kpis['completed_projects']} projects)
- Revenue Forecast (if all open deals close): ₹{kpis['revenue_forecast_lakhs']:.1f} Lakhs
- Delayed Projects Needing Attention: {kpis['delayed_projects']}
- Active In-Progress Projects: {kpis['active_projects']}
- Pipeline Health Score: {kpis['pipeline_health_score']}/100

====== SECTOR-WISE PERFORMANCE ======
{sector_summary_str}

====== TOP DEALS IN SCOPE ({len(filtered_deals)} total) ======
{top_deals_str}

====== DEALS CLOSING THIS MONTH ======
{closing_deals[['deal_name', 'value_lakhs', 'expected_close_date', 'stage', 'owner']].to_string(index=False) if not closing_deals.empty else 'None closing this month.'}

====== DELAYED / AT-RISK PROJECTS ======
{delayed_wo_str}

====== DATA QUALITY ISSUES (Count: {len(warnings)}) ======
{chr(10).join([f"- [{w['warning_type']}] {w['table_name']}.{w['column_name']}: {w['description']}" for w in warnings[:8]])}{'...' if len(warnings) > 8 else ''}

INSTRUCTIONS — RESPOND WITH THESE EXACT SECTIONS IN ORDER:

## Executive Summary
In 3-5 plain-English sentences, directly answer the founder's question using the numbers above. Be specific: name sectors, values, and counts.

## Key Highlights
Bullet points (5-8 bullets) with the most important facts:
- Use ₹ values in Lakhs
- Call out the top-performing and bottom-performing sector
- Note how many deals are closing this month and their combined value
- Mention if any projects are delayed and which sectors are affected

## Financial Snapshot
A short table or bullet list comparing:
- Expected (Pipeline) vs Delivered (Revenue) by top 3-4 sectors
- Total company-wide gap between pipeline and delivered revenue

## Risks & Data Quality
Identify:
- Top 2-3 risks from the data (delayed projects, missing close dates, low health score, etc.)
- How many records had data quality issues and what was normalized automatically

## Strategic Recommendations
3-4 actionable bullet-point recommendations for the CEO based on the data.

At the VERY END of your response (after all sections), output ONE JSON block with a chart to visualize the most relevant data for this query. Choose bar, pie, or line chart. Use real numbers from the data above.
```json
{{
  "type": "bar",
  "title": "<Descriptive Chart Title>",
  "labels": ["<Sector or Category 1>", "<Sector or Category 2>"],
  "values": [<number>, <number>],
  "x_label": "<X Axis>",
  "y_label": "<Y Axis>"
}}
```
If truly no chart is applicable, output:
```json
null
```
"""

    insight_text = ""
    if active_provider == "gemini" and GEMINI_LIB_AVAILABLE:
        insight_text = query_gemini_api(prompt, api_key=user_gemini_key)
    elif active_provider == "ollama":
        insight_text = query_ollama_api(prompt)
        
    chart_config = None
    if insight_text and not ("Error" in insight_text or "missing" in insight_text.lower() or "not available" in insight_text.lower()):
        insight_text, chart_config = extract_chart_config(insight_text)
        
    # Fallback or explicit local rules provider
    if not insight_text or active_provider == "local" or ("Error" in insight_text or "missing" in insight_text.lower() or "not available" in insight_text.lower()):
        insight_text = run_local_rules_agent(intent, kpis, sector_perf, warnings)
        chart_config = get_local_chart_config(intent, kpis, sector_perf)
        active_provider = "local (fallback)"
        
    return {
        "query": query,
        "intent": {
            "metric": intent.metric,
            "sector": intent.sector,
            "timeframe": intent.timeframe,
            "boards": intent.boards
        },
        "kpis": kpis,
        "warnings": warnings,
        "insights": insight_text,
        "chart_config": chart_config,
        "provider": active_provider
    }
