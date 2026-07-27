import pandas as pd
from datetime import datetime

def generate_deterministic_leadership_update(kpis: dict, sector_perf: pd.DataFrame, warnings: list) -> str:
    """
    Generates a structured CEO-level leadership update report. 
    Can be used directly as a fallback, or supplied to LLM for styling and refining.
    """
    now_str = datetime.now().strftime("%B %d, %Y")
    
    # Format Sector breakdown
    sector_rows = []
    for _, row in sector_perf.iterrows():
        sector_rows.append(
            f"- **{row['sector']}**: Pipeline Value: ₹{row['pipeline_value']:.1f}L ({int(row['active_deals'])} active), "
            f"Delivered Revenue: ₹{row['delivered_revenue']:.1f}L ({int(row['completed_projects'])} completed)"
        )
    sector_details = "\n".join(sector_rows)
    
    # Calculate risks
    delayed = kpis.get("delayed_projects", 0)
    missing_dates = sum(1 for w in warnings if w.get("column_name") == "expected_close_date")
    missing_values = sum(1 for w in warnings if w.get("column_name") == "value" or w.get("column_name") == "revenue")
    
    # Generate recommendations
    recommendations = []
    # Identify top sector
    if not sector_perf.empty:
        top_sector_row = sector_perf.iloc[0]
        recommendations.append(f"Focus on **{top_sector_row['sector']}** sector as it commands the largest total value (₹{top_sector_row['total_value']:.1f}L).")
    
    if delayed > 0:
        recommendations.append(f"Immediately follow up on the **{delayed} delayed projects** in Work Orders to prevent contract penalties and secure delivery revenues.")
        
    if missing_dates > 0 or missing_values > 0:
        recommendations.append(f"Instruct sales and operations leads to clean up the **{missing_dates + missing_values} incomplete fields** (missing expected close dates / deal values) to improve forecast accuracy.")
        
    if kpis.get("pipeline_health_score", 100) < 80:
        recommendations.append("Pipeline health is below optimal levels. Implement a weekly pipeline scrub with account executives.")
    else:
        recommendations.append("Pipeline health is strong. Maintain the current operational cadence and push negotiation-stage deals to contract signature.")

    rec_details = "\n".join([f"- {r}" for r in recommendations])

    report = f"""# Weekly Leadership Update — {now_str}

## Executive Summary
Our operations are moving steadily with **₹{kpis['delivered_revenue_lakhs']:.1f} Lakhs** in delivered revenue. The sales pipeline stands at **₹{kpis['pipeline_value_lakhs']:.1f} Lakhs** across **{kpis['active_deals']} active deals**, yielding an overall weighted forecast of **₹{kpis['revenue_forecast_lakhs']:.1f} Lakhs** for this cycle. The overall **Pipeline Health Score is {kpis['pipeline_health_score']}/100**.

---

## 1. Sales & Pipeline Performance
- **Active Pipeline**: ₹{kpis['pipeline_value_lakhs']:.1f} Lakhs across {kpis['active_deals']} open deals.
- **Weighted Forecast**: ₹{kpis['weighted_pipeline_lakhs']:.1f} Lakhs (risk-adjusted value based on deal stage).
- **Target Closures**: Multiple deals are in the *Negotiation* or *Proposal Sent* stages.

---

## 2. Operations & Execution
- **Revenue Delivered**: ₹{kpis['delivered_revenue_lakhs']:.1f} Lakhs across {kpis['completed_projects']} completed work orders.
- **Active Work**: {kpis['active_projects']} projects currently in progress or pending.
- **Execution Delivery**: Delivery team has met targets, but close monitoring is required to secure remaining milestones.

---

## 3. Sector Breakdown
{sector_details}

---

## 4. Key Risks Identified
- **Delayed Operations**: {delayed} work order(s) currently marked as `Delayed`.
- **Data Resilience Issues**:
  - {missing_dates} deal(s) missing expected close dates.
  - {missing_values} record(s) missing deal value or work order revenue.
  - *Note: Pipeline estimates and scheduling forecasts may vary due to incomplete records.*

---

## 5. Strategic Recommendations
{rec_details}
"""
    return report
