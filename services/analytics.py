import pandas as pd
from datetime import datetime
import numpy as np

def compute_kpis(cleaned_deals: pd.DataFrame, cleaned_wo: pd.DataFrame) -> dict:
    """
    Calculate high-level Business Intelligence KPIs for the dashboard and reports.
    """
    # Ensure required columns exist so analytics can run on empty/incomplete datasets.
    cleaned_deals = cleaned_deals.copy()
    cleaned_wo = cleaned_wo.copy()
    if 'status' not in cleaned_deals.columns:
        cleaned_deals['status'] = 'open'
    if 'status' not in cleaned_wo.columns:
        cleaned_wo['status'] = 'pending'
    if 'expected_close_date' not in cleaned_deals.columns:
        cleaned_deals['expected_close_date'] = None
    if 'stage' not in cleaned_deals.columns:
        cleaned_deals['stage'] = 'unknown'

    # 1. Deals KPIs
    total_deals = len(cleaned_deals)
    open_deals_df = cleaned_deals[cleaned_deals['status'].str.lower() == 'open']
    active_deals_count = len(open_deals_df)
    
    pipeline_value = open_deals_df['value_lakhs'].sum()
    
    # 2. Operations KPIs
    total_wos = len(cleaned_wo)
    completed_wo_df = cleaned_wo[cleaned_wo['status'].str.lower() == 'completed']
    completed_wos_count = len(completed_wo_df)
    
    revenue_generated = completed_wo_df['revenue_lakhs'].sum()
    
    delayed_wo_df = cleaned_wo[cleaned_wo['status'].str.lower() == 'delayed']
    delayed_count = len(delayed_wo_df)
    
    active_wo_df = cleaned_wo[cleaned_wo['status'].str.lower().isin(['in progress', 'pending'])]
    active_wo_count = len(active_wo_df)
    
    # 3. Forecast calculations
    # Stage probabilities: Lead: 15%, Proposal Sent: 40%, Negotiation: 70%, Contract Signed: 100%
    stage_probs = {
        'contract signed': 1.0,
        'closed won': 1.0,
        'negotiation': 0.7,
        'proposal sent': 0.4,
        'lead': 0.15,
        'unknown': 0.1
    }
    
    weighted_pipeline = 0.0
    for _, row in open_deals_df.iterrows():
        stage = str(row['stage']).lower()
        val = row['value_lakhs']
        prob = stage_probs.get(stage, 0.1)
        weighted_pipeline += val * prob
        
    revenue_forecast = revenue_generated + weighted_pipeline
    
    # 4. Pipeline Health Score (0-100)
    # Deductions:
    # - 15 pts deduction per delayed project (up to 45 pts)
    # - 2 pts deduction per open deal missing expected close date (up to 20 pts)
    # - 10 pts deduction if target gap is high (e.g. weighted pipeline is less than 50% of total pipeline)
    missing_dates_count = open_deals_df['expected_close_date'].isna().sum()
    
    health_score = 100
    health_score -= min(delayed_count * 15, 45)
    health_score -= min(missing_dates_count * 2, 20)
    
    if pipeline_value > 0 and (weighted_pipeline / pipeline_value) < 0.4:
        health_score -= 10
        
    health_score = max(min(health_score, 100), 0)
    
    return {
        "total_deals": total_deals,
        "active_deals": active_deals_count,
        "pipeline_value_lakhs": round(pipeline_value, 2),
        "weighted_pipeline_lakhs": round(weighted_pipeline, 2),
        "total_work_orders": total_wos,
        "completed_projects": completed_wos_count,
        "delivered_revenue_lakhs": round(revenue_generated, 2),
        "active_projects": active_wo_count,
        "delayed_projects": delayed_count,
        "revenue_forecast_lakhs": round(revenue_forecast, 2),
        "pipeline_health_score": int(health_score)
    }

def get_sector_performance(cleaned_deals: pd.DataFrame, cleaned_wo: pd.DataFrame) -> pd.DataFrame:
    """
    Get side-by-side performance of sectors: expected revenue (pipeline) vs delivered revenue.
    """
    # Active deals pipeline by sector
    open_deals = cleaned_deals[cleaned_deals['status'].str.lower() == 'open']
    sector_deals = open_deals.groupby('sector').agg(
        active_deals=('id', 'count'),
        pipeline_value=('value_lakhs', 'sum')
    ).reset_index()
    
    # Completed work order revenue by sector
    completed_wo = cleaned_wo[cleaned_wo['status'].str.lower() == 'completed']
    sector_wo_completed = completed_wo.groupby('sector').agg(
        completed_projects=('id', 'count'),
        delivered_revenue=('revenue_lakhs', 'sum')
    ).reset_index()
    
    # Delayed work orders by sector
    delayed_wo = cleaned_wo[cleaned_wo['status'].str.lower() == 'delayed']
    sector_wo_delayed = delayed_wo.groupby('sector').agg(
        delayed_projects=('id', 'count')
    ).reset_index()
    
    # Merge all together
    merged = pd.merge(sector_deals, sector_wo_completed, on='sector', how='outer').fillna(0)
    merged = pd.merge(merged, sector_wo_delayed, on='sector', how='left').fillna(0)
    
    # Calculate totals
    merged['total_projects_and_deals'] = merged['active_deals'] + merged['completed_projects']
    merged['total_value'] = merged['pipeline_value'] + merged['delivered_revenue']
    
    # Sort by total value
    merged = merged.sort_values(by='total_value', ascending=False)
    
    # Clean output formatting
    merged['pipeline_value'] = merged['pipeline_value'].round(2)
    merged['delivered_revenue'] = merged['delivered_revenue'].round(2)
    merged['total_value'] = merged['total_value'].round(2)
    merged['delayed_projects'] = merged['delayed_projects'].astype(int)
    
    return merged

def get_deals_closing_this_month(cleaned_deals: pd.DataFrame, current_date_str: str = "2026-07-27") -> pd.DataFrame:
    """
    Identify deals closing in the current month/year based on standard expected_close_date.
    """
    open_deals = cleaned_deals[cleaned_deals['status'].str.lower() == 'open'].copy()
    
    # Filter rows with dates
    open_deals = open_deals[open_deals['expected_close_date'].notna()]
    
    try:
        ref_date = datetime.strptime(current_date_str, "%Y-%m-%d")
    except ValueError:
        ref_date = datetime.now()
        
    current_month = ref_date.month
    current_year = ref_date.year
    
    closing_deals = []
    for _, row in open_deals.iterrows():
        try:
            dt = datetime.strptime(row['expected_close_date'], "%Y-%m-%d")
            if dt.month == current_month and dt.year == current_year:
                closing_deals.append(row)
        except Exception:
            continue
            
    return pd.DataFrame(closing_deals) if closing_deals else pd.DataFrame(columns=cleaned_deals.columns)
