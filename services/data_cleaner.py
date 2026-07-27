import pandas as pd
import numpy as np
from utils.normalizer import normalize_sector, normalize_date, parse_monetary_value
from services.database import get_raw_deals, get_raw_work_orders, log_warning, clear_warnings

def sanitize_df(df: pd.DataFrame) -> pd.DataFrame:
    """
    Sanitizes a Pandas DataFrame by replacing NaN, NaT, and infinite float values
    with native Python None, ensuring it is 100% compliant with standard JSON encoders.
    """
    if df.empty:
        return df
    # First replace positive/negative infinity with NaN
    df_clean = df.replace([np.inf, -np.inf], np.nan)
    # Cast to object type so we can store None values instead of float NaN
    return df_clean.astype(object).where(pd.notnull(df_clean), None)


def clean_deals_df(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """
    Clean the deals dataframe: normalizes fields, handles duplicates,
    fills missing values, and returns the cleaned dataframe along with warning details.
    """
    warnings = []
    cleaned_rows = []
    
    if df.empty:
        return pd.DataFrame(columns=[
            'id', 'deal_name', 'sector', 'value_lakhs', 'stage',
            'expected_close_date', 'owner', 'status'
        ]), []
        
    # Track duplicates
    duplicate_mask = df.duplicated(subset=['deal_name', 'sector', 'value', 'expected_close_date', 'owner'], keep='first')
    
    for idx, row in df.iterrows():
        record_id = int(row['id']) if 'id' in row and not pd.isna(row['id']) else idx
        
        # Check duplicate
        if duplicate_mask[idx]:
            warn = {
                "table_name": "deals",
                "record_id": record_id,
                "column_name": "row",
                "warning_type": "Duplicate Record",
                "description": f"Deal '{row.get('deal_name')}' is a duplicate and was removed."
            }
            warnings.append(warn)
            continue
            
        deal_name = row.get('deal_name') or "Unnamed Deal"
        if not row.get('deal_name'):
            warn = {
                "table_name": "deals",
                "record_id": record_id,
                "column_name": "deal_name",
                "warning_type": "Missing Value",
                "description": f"Deal ID {record_id} is missing a deal name. Set default to 'Unnamed Deal'."
            }
            warnings.append(warn)
            
        # Sector Clean
        raw_sector = row.get('sector')
        sector = normalize_sector(raw_sector)
        if not raw_sector or pd.isna(raw_sector):
            warn = {
                "table_name": "deals",
                "record_id": record_id,
                "column_name": "sector",
                "warning_type": "Missing Value",
                "description": f"Deal '{deal_name}' has a missing sector. Normalizer assigned 'Unknown'."
            }
            warnings.append(warn)
        elif raw_sector != sector:
            warn = {
                "table_name": "deals",
                "record_id": record_id,
                "column_name": "sector",
                "warning_type": "Normalization",
                "description": f"Deal '{deal_name}': Normalized sector '{raw_sector}' to '{sector}'."
            }
            warnings.append(warn)
            
        # Value (Currency) Clean
        raw_val = row.get('value')
        val_numeric = parse_monetary_value(raw_val)
        if not raw_val or pd.isna(raw_val):
            warn = {
                "table_name": "deals",
                "record_id": record_id,
                "column_name": "value",
                "warning_type": "Missing Value",
                "description": f"Deal '{deal_name}': Missing deal value. Pipeline value set to ₹0.0 Lakhs."
            }
            warnings.append(warn)
            
        # Date Clean
        raw_date = row.get('expected_close_date')
        date_clean = normalize_date(raw_date)
        if not raw_date or pd.isna(raw_date):
            warn = {
                "table_name": "deals",
                "record_id": record_id,
                "column_name": "expected_close_date",
                "warning_type": "Missing Value",
                "description": f"Deal '{deal_name}': Missing expected close date. Pipeline estimates may vary."
            }
            warnings.append(warn)
        elif not date_clean:
            warn = {
                "table_name": "deals",
                "record_id": record_id,
                "column_name": "expected_close_date",
                "warning_type": "Invalid Date",
                "description": f"Deal '{deal_name}': Unparseable expected close date '{raw_date}'."
            }
            warnings.append(warn)
        elif raw_date != date_clean:
            warn = {
                "table_name": "deals",
                "record_id": record_id,
                "column_name": "expected_close_date",
                "warning_type": "Normalization",
                "description": f"Deal '{deal_name}': Normalized date '{raw_date}' to '{date_clean}'."
            }
            warnings.append(warn)
            
        cleaned_rows.append({
            "id": record_id,
            "deal_name": deal_name,
            "sector": sector,
            "value_lakhs": val_numeric,
            "stage": row.get('stage') or "Unknown",
            "expected_close_date": date_clean,
            "owner": row.get('owner') or "Unassigned",
            "status": row.get('status') or "Open"
        })
        
    cleaned_df = pd.DataFrame(cleaned_rows)
    return sanitize_df(cleaned_df), warnings

def clean_work_orders_df(df: pd.DataFrame) -> tuple[pd.DataFrame, list[dict]]:
    """
    Clean the work orders dataframe: normalizes fields, handles duplicates,
    fills missing values, and returns the cleaned dataframe along with warning details.
    """
    warnings = []
    cleaned_rows = []
    
    if df.empty:
        return pd.DataFrame(columns=[
            'id', 'work_order_id', 'project_name', 'sector', 'revenue_lakhs',
            'delivery_date', 'status', 'customer_name'
        ]), []
        
    # Track duplicates
    duplicate_mask = df.duplicated(subset=['work_order_id', 'project_name', 'sector', 'revenue', 'delivery_date', 'customer_name'], keep='first')
    
    for idx, row in df.iterrows():
        record_id = int(row['id']) if 'id' in row and not pd.isna(row['id']) else idx
        
        # Check duplicate
        if duplicate_mask[idx]:
            warn = {
                "table_name": "work_orders",
                "record_id": record_id,
                "column_name": "row",
                "warning_type": "Duplicate Record",
                "description": f"Work Order '{row.get('work_order_id')}' is a duplicate and was removed."
            }
            warnings.append(warn)
            continue
            
        wo_id = row.get('work_order_id') or f"WO-UNK-{record_id}"
        proj_name = row.get('project_name') or "Unnamed Project"
        
        if not row.get('work_order_id'):
            warn = {
                "table_name": "work_orders",
                "record_id": record_id,
                "column_name": "work_order_id",
                "warning_type": "Missing Value",
                "description": f"Work Order ID is missing. Assigned temporary ID '{wo_id}'."
            }
            warnings.append(warn)
            
        # Sector Clean
        raw_sector = row.get('sector')
        sector = normalize_sector(raw_sector)
        if not raw_sector or pd.isna(raw_sector):
            warn = {
                "table_name": "work_orders",
                "record_id": record_id,
                "column_name": "sector",
                "warning_type": "Missing Value",
                "description": f"Project '{proj_name}' (ID {wo_id}) has a missing sector. Normalizer assigned 'Unknown'."
            }
            warnings.append(warn)
        elif raw_sector != sector:
            warn = {
                "table_name": "work_orders",
                "record_id": record_id,
                "column_name": "sector",
                "warning_type": "Normalization",
                "description": f"Project '{proj_name}' (ID {wo_id}): Normalized sector '{raw_sector}' to '{sector}'."
            }
            warnings.append(warn)
            
        # Revenue Clean
        raw_rev = row.get('revenue')
        rev_numeric = parse_monetary_value(raw_rev)
        if not raw_rev or pd.isna(raw_rev):
            warn = {
                "table_name": "work_orders",
                "record_id": record_id,
                "column_name": "revenue",
                "warning_type": "Missing Value",
                "description": f"Project '{proj_name}' (ID {wo_id}): Missing revenue. Revenue set to ₹0.0 Lakhs."
            }
            warnings.append(warn)
            
        # Date Clean
        raw_date = row.get('delivery_date')
        date_clean = normalize_date(raw_date)
        if not raw_date or pd.isna(raw_date):
            warn = {
                "table_name": "work_orders",
                "record_id": record_id,
                "column_name": "delivery_date",
                "warning_type": "Missing Value",
                "description": f"Project '{proj_name}' (ID {wo_id}): Missing delivery date."
            }
            warnings.append(warn)
        elif not date_clean:
            warn = {
                "table_name": "work_orders",
                "record_id": record_id,
                "column_name": "delivery_date",
                "warning_type": "Invalid Date",
                "description": f"Project '{proj_name}' (ID {wo_id}): Unparseable delivery date '{raw_date}'."
            }
            warnings.append(warn)
        elif raw_date != date_clean:
            warn = {
                "table_name": "work_orders",
                "record_id": record_id,
                "column_name": "delivery_date",
                "warning_type": "Normalization",
                "description": f"Project '{proj_name}' (ID {wo_id}): Normalized delivery date '{raw_date}' to '{date_clean}'."
            }
            warnings.append(warn)
            
        cleaned_rows.append({
            "id": record_id,
            "work_order_id": wo_id,
            "project_name": proj_name,
            "sector": sector,
            "revenue_lakhs": rev_numeric,
            "delivery_date": date_clean,
            "status": row.get('status') or "Pending",
            "customer_name": row.get('customer_name') or "Unknown Customer"
        })
        
    cleaned_df = pd.DataFrame(cleaned_rows)
    return sanitize_df(cleaned_df), warnings

def clean_and_sync_all() -> tuple[pd.DataFrame, pd.DataFrame, list[dict]]:
    """
    Load raw tables, execute cleaning pipelines, log warnings into database,
    and return the cleaned dataframes along with the full list of warnings.
    """
    raw_deals = get_raw_deals()
    raw_wo = get_raw_work_orders()
    
    cleaned_deals, deals_warnings = clean_deals_df(raw_deals)
    cleaned_wo, wo_warnings = clean_work_orders_df(raw_wo)
    
    # Save warnings to DB for auditing
    clear_warnings()
    all_warnings = deals_warnings + wo_warnings
    for w in all_warnings:
        log_warning(
            table_name=w["table_name"],
            record_id=w["record_id"],
            column_name=w["column_name"],
            warning_type=w["warning_type"],
            description=w["description"]
        )
        
    return cleaned_deals, cleaned_wo, all_warnings
