import os
import requests
import pandas as pd
from services.database import get_raw_deals, get_raw_work_orders, get_user_settings

MONDAY_API_URL = "https://api.monday.com/v2"

# Integrated Default Monday.com Credentials
INTEGRATED_API_KEY = "eyJhbGciOiJIUzI1NiJ9.eyJ0aWQiOjY4NjY0NzQ3NCwiYWFpIjoxMSwidWlkIjoxMTE1MTA3MzAsImlhZCI6IjIwMjYtMDctMjdUMDU6MTE6MTcuMDAwWiIsInBlciI6Im1lOndyaXRlIiwiYWN0aWQiOjM2MjI0NjIzLCJyZ24iOiJhcHNlMiJ9.11_G1FBojrzyuG27_-yKkqSZElB-nlhVYLmOj7RVOac"
INTEGRATED_DEALS_BOARD_ID = "5030222800"
INTEGRATED_WO_BOARD_ID = "5030222896"

def fetch_board_items_with_columns(board_id: str, api_key: str) -> tuple[list, dict]:
    """
    Fetches all raw items (handling cursor-based pagination), column values,
    and column schema mapping for a single board.
    Returns a tuple of (items, column_id_to_title_map).
    """
    api_key_use = api_key if api_key else INTEGRATED_API_KEY
    if not api_key_use or not board_id:
        return [], {}
        
    headers = {
        "Authorization": api_key_use,
        "Content-Type": "application/json",
        "API-Version": "2024-01"
    }
    
    query_first = """
    query ($boardId: [ID!]) {
      boards(ids: $boardId) {
        name
        columns {
          id
          title
          type
        }
        items_page (limit: 100) {
          cursor
          items {
            id
            name
            column_values {
              id
              text
              type
            }
          }
        }
      }
    }
    """
    
    query_next = """
    query ($cursor: String!) {
      next_items_page (limit: 100, cursor: $cursor) {
        cursor
        items {
          id
          name
          column_values {
            id
            text
            type
          }
        }
      }
    }
    """
    
    variables = {"boardId": [str(board_id).strip()]}
    all_items = []
    col_map = {}
    
    try:
        # Fetch first page
        response = requests.post(
            MONDAY_API_URL,
            json={"query": query_first, "variables": variables},
            headers=headers,
            timeout=15
        )
        if response.status_code != 200:
            print(f"Monday API failed with status {response.status_code}: {response.text}")
            return [], {}
            
        res_json = response.json()
        if "errors" in res_json:
            print(f"Monday API Error for board {board_id}: {res_json['errors']}")
            return [], {}
            
        boards = res_json.get("data", {}).get("boards", [])
        if not boards:
            return [], {}
            
        board = boards[0]
        col_map = {col["id"]: col["title"] for col in board.get("columns", [])}
        items_page = board.get("items_page", {})
        all_items.extend(items_page.get("items", []))
        cursor = items_page.get("cursor")
        
        # Paginate using cursor
        while cursor:
            next_response = requests.post(
                MONDAY_API_URL,
                json={"query": query_next, "variables": {"cursor": cursor}},
                headers=headers,
                timeout=15
            )
            if next_response.status_code != 200:
                print(f"Monday API pagination failed: {next_response.text}")
                break
                
            next_json = next_response.json()
            if "errors" in next_json:
                print(f"Monday API pagination errors: {next_json['errors']}")
                break
                
            next_page = next_json.get("data", {}).get("next_items_page", {})
            all_items.extend(next_page.get("items", []))
            cursor = next_page.get("cursor")
            
        return all_items, col_map
    except Exception as e:
        print(f"Connection to Monday API failed for board {board_id}: {e}")
        return [], {}

def get_deals_data(username: str = "admin") -> pd.DataFrame:
    """
    Fetch deals data. Attempts to read active API key and comma-separated board IDs
    from SQLite user_settings, queries monday.com for all boards, and merges them.
    Falls back to integrated default credentials if no active settings are stored.
    """
    settings = get_user_settings(username)
    api_key = settings.get("monday_api_key") or INTEGRATED_API_KEY
    boards_str = settings.get("monday_deals_boards") or INTEGRATED_DEALS_BOARD_ID
    
    if not api_key or not boards_str:
        return get_raw_deals()
        
    board_ids = [bid.strip() for bid in str(boards_str).split(",") if bid.strip()]
    if not board_ids:
        return get_raw_deals()
        
    all_rows = []
    for bid in board_ids:
        items, col_map = fetch_board_items_with_columns(bid, api_key)
        for item in items:
            deal_name = item.get("name")
            cols = {}
            for cv in item.get("column_values", []):
                cid = cv["id"]
                title = col_map.get(cid, cid).lower().strip()
                text = cv.get("text")
                cols[title] = text
                cols[cid] = text  # fallback key by id
                
            owner = cols.get("owner code") or cols.get("owner") or cols.get("sales person") or cols.get("agent") or cols.get("color_mm5np7q4") or "Unassigned"
            sector = cols.get("sector/service") or cols.get("sector") or cols.get("industry") or cols.get("color_mm5nyz3h")
            value = cols.get("masked deal value") or cols.get("deal value") or cols.get("value") or cols.get("amount") or cols.get("numeric_mm5n8xtv")
            stage = cols.get("deal stage") or cols.get("stage") or cols.get("color_mm5nk1t6") or "Lead"
            expected_close_date = cols.get("tentative close date") or cols.get("close date (a)") or cols.get("expected close date") or cols.get("date_mm5nw2mx")
            status = cols.get("deal status") or cols.get("status") or cols.get("color_mm5ndbfd") or "Open"
            
            all_rows.append({
                "id": f"{bid}_{item.get('id')}",
                "deal_name": deal_name,
                "sector": sector,
                "value": value,
                "stage": stage,
                "expected_close_date": expected_close_date,
                "owner": owner,
                "status": status
            })
            
    if not all_rows:
        return get_raw_deals()
        
    return pd.DataFrame(all_rows)

def get_work_orders_data(username: str = "admin") -> pd.DataFrame:
    """
    Fetch work orders data. Attempts to read active API key and comma-separated board IDs
    from SQLite user_settings, queries monday.com for all boards, and merges them.
    Falls back to integrated default credentials if no active settings are stored.
    """
    settings = get_user_settings(username)
    api_key = settings.get("monday_api_key") or INTEGRATED_API_KEY
    boards_str = settings.get("monday_wo_boards") or INTEGRATED_WO_BOARD_ID
    
    if not api_key or not boards_str:
        return get_raw_work_orders()
        
    board_ids = [bid.strip() for bid in str(boards_str).split(",") if bid.strip()]
    if not board_ids:
        return get_raw_work_orders()
        
    all_rows = []
    for bid in board_ids:
        items, col_map = fetch_board_items_with_columns(bid, api_key)
        for item in items:
            project_name = item.get("name")
            cols = {}
            for cv in item.get("column_values", []):
                cid = cv["id"]
                title = col_map.get(cid, cid).lower().strip()
                text = cv.get("text")
                cols[title] = text
                cols[cid] = text
                
            work_order_id = cols.get("serial #") or cols.get("work order id") or cols.get("wo id") or cols.get("dropdown_mm5nkvxj") or f"WO-{item.get('id')}"
            sector = cols.get("sector") or cols.get("industry") or cols.get("color_mm5n8kkc")
            revenue = cols.get("amount in rupees (excl of gst) (masked)") or cols.get("revenue") or cols.get("value") or cols.get("amount") or cols.get("numeric_mm5nya80")
            delivery_date = cols.get("data delivery date") or cols.get("delivery date") or cols.get("due date") or cols.get("date_mm5ngbxh")
            status = cols.get("execution status") or cols.get("status") or cols.get("color_mm5ngdbc") or "Pending"
            customer_name = cols.get("customer name code") or cols.get("customer name") or cols.get("client") or cols.get("dropdown_mm5n6hmg") or "Unknown"
            
            all_rows.append({
                "id": f"{bid}_{item.get('id')}",
                "work_order_id": work_order_id,
                "project_name": project_name,
                "sector": sector,
                "revenue": revenue,
                "delivery_date": delivery_date,
                "status": status,
                "customer_name": customer_name
            })
            
    if not all_rows:
        return get_raw_work_orders()
        
    return pd.DataFrame(all_rows)
