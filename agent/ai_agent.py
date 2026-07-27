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

def get_local_chart_config(intent: QueryIntent, kpis: dict, sector_perf: pd.DataFrame) -> dict:
    """
    Generates a default chart configuration for local rule execution fallbacks.
    """
    if intent.sector:
        sec_data = sector_perf[sector_perf['sector'].str.lower() == intent.sector.lower()]
        if not sec_data.empty:
            return {
                "type": "bar",
                "title": f"{intent.sector.title()} Sector Financial Overview",
                "labels": ["Expected Pipeline", "Delivered Revenue"],
                "values": [float(sec_data['pipeline_value'].iloc[0]), float(sec_data['delivered_revenue'].iloc[0])],
                "x_label": "Metric",
                "y_label": "Lakhs"
            }
    if intent.metric == "pipeline":
        return {
            "type": "pie",
            "title": "Pipeline Share by Sector",
            "labels": list(sector_perf["sector"]),
            "values": [float(x) for x in sector_perf["pipeline_value"]],
            "x_label": "Sector",
            "y_label": "Lakhs"
        }
    if intent.metric == "revenue" or intent.metric == "leadership":
        return {
            "type": "bar",
            "title": "Delivered Revenue by Sector",
            "labels": list(sector_perf["sector"]),
            "values": [float(x) for x in sector_perf["delivered_revenue"]],
            "x_label": "Sector",
            "y_label": "Lakhs"
        }
    return None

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
