import re
import pandas as pd
from datetime import datetime

def normalize_sector(sector_str: str) -> str:
    """
    Standardize sector names. Map similar names to canonical sectors:
    Energy, Aerospace, Manufacturing, Technology.
    """
    if not sector_str or pd.isna(sector_str) or not isinstance(sector_str, str):
        return "Unknown"
    
    clean = sector_str.strip().lower()
    
    # Energy sector
    if any(k in clean for k in ["energy", "solar", "wind", "oil", "gas", "power", "tesla solar"]):
        return "Energy"
    
    # Aerospace sector
    if any(k in clean for k in ["aerospace", "aviation", "space", "satellite", "boeing"]):
        return "Aerospace"
    
    # Manufacturing sector
    if any(k in clean for k in ["manufacturing", "factory", "industrial", "steel", "production"]):
        return "Manufacturing"
    
    # Technology sector
    if any(k in clean for k in ["technology", "tech", "software", "it", "digital", "ai", "hardware"]):
        return "Technology"
    
    # Default to Capitalized if it doesn't match the canonical list
    return sector_str.strip().title()

def normalize_date(date_str: str) -> str:
    """
    Normalize dates from messy formats (e.g., '12/08/26', '2026-08-12', 'August 12 2026')
    to standard 'YYYY-MM-DD'. Returns None if unparseable or empty.
    """
    if not date_str or pd.isna(date_str):
        return None
    
    date_str = str(date_str).strip()
    if not date_str or date_str.lower() in ["empty", "null", "none", "nan", "missing", ""]:
        return None
        
    # List of formats to attempt parsing
    formats = [
        "%d/%m/%y", "%d/%m/%Y", "%m/%d/%y", "%m/%d/%Y",
        "%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y", "%d %B %Y",
        "%B %d %Y", "%b %d %Y", "%Y/%m/%d"
    ]
    
    for fmt in formats:
        try:
            dt = datetime.strptime(date_str, fmt)
            # Handle potential 2-digit year interpretation (e.g. 26 -> 2026)
            if dt.year < 100:
                dt = dt.replace(year=2000 + dt.year)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
            
    # Try generic pandas parsing as fallback
    try:
        dt = pd.to_datetime(date_str, errors='coerce')
        if not pd.isna(dt):
            return dt.strftime("%Y-%m-%d")
    except Exception:
        pass
        
    return None

def parse_monetary_value(val_str: str) -> float:
    """
    Parse a monetary string and convert it to a standard float in Lakhs (INR).
    e.g., '₹50 Lakhs' -> 50.0
          '1.5 Cr' -> 150.0
          '35 Lakhs' -> 35.0
          '3500000' -> 35.0
          '3.4 Cr' -> 340.0
    """
    if not val_str or pd.isna(val_str):
        return 0.0
        
    val_str = str(val_str).strip().lower()
    if val_str in ["empty", "null", "none", "nan", "missing", ""]:
        return 0.0
        
    # Remove currency symbols and formatting commas
    val_str = val_str.replace("₹", "").replace("rs", "").replace(",", "").strip()
    
    # Check for Crore (Cr)
    if "cr" in val_str or "crore" in val_str or "crores" in val_str:
        num_str = re.sub(r'[^\d\.]', '', val_str)
        try:
            return float(num_str) * 100.0  # 1 Cr = 100 Lakhs
        except ValueError:
            return 0.0
            
    # Check for Lakhs (L)
    if "lakh" in val_str or "lakhs" in val_str or "l" in val_str:
        # Avoid matching words containing 'l' like 'nil' or 'null'
        if val_str in ["nil", "null"]:
            return 0.0
        num_str = re.sub(r'[^\d\.]', '', val_str)
        try:
            return float(num_str)
        except ValueError:
            return 0.0
            
    # Fallback to numeric digits extraction
    num_str = re.sub(r'[^\d\.]', '', val_str)
    if not num_str:
        return 0.0
        
    try:
        val = float(num_str)
        # If the number is large (e.g. >= 100000), it's probably raw rupees. Convert to Lakhs.
        if val >= 100000:
            return val / 100000.0
        # If it's a small number like 50, and doesn't have suffix, assume it might be Lakhs already if it's typical deal value,
        # or raw value. Let's assume if it is less than 1000 it is in Lakhs (typical dashboard scale), else raw rupees.
        if val < 1000:
            return val
        return val / 100000.0
    except ValueError:
        return 0.0
