import requests
import json

payload = {
    "query": "What is the total revenue generated this quarter?",
    "session_id": "test_fix",
    "provider": "local",
    "username": "admin"
}

try:
    response = requests.post("http://127.0.0.1:8000/api/chat", json=payload, timeout=30)
    if response.status_code == 200:
        data = response.json()
        print("SUCCESS!")
        print("Provider:", data.get("provider"))
        print("Insights (first 500 chars):")
        print(data.get("insights", "")[:500])
        print("\nChart config:", data.get("chart_config"))
    else:
        print(f"ERROR {response.status_code}: {response.text}")
except Exception as e:
    print(f"Connection error: {e}")
