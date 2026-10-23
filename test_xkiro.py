import os
import requests
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("XKIRO_API_KEY")

if not api_key:
    raise RuntimeError("XKIRO_API_KEY not found in .env")

url = "https://api.xkiro.com/v1/fetch"

headers = {
    "Authorization": f"Bearer {api_key}",
    "Content-Type": "application/json",
}

# Use ONE URL first so we don't waste the free daily allowance.
payload = {
    "model": "xkiro/web-fetch",
    "urls": [
        "https://www.cambridgeenertech.com/solid-state-batteries"
    ],
    "max_content_tokens": 5000
}

response = requests.post(
    url,
    headers=headers,
    json=payload,
    timeout=60
)

print("STATUS:", response.status_code)

try:
    data = response.json()

    print("\nFULL RESPONSE:")
    print(data)

    if response.ok:
        for result in data.get("results", []):
            print("\n============================")
            print("TITLE:", result.get("title"))
            print("URL:", result.get("url"))
            print("PUBLISHED:", result.get("publishedDate"))
            print("ERROR:", result.get("error"))

            content = result.get("content", "")
            print("\nCONTENT PREVIEW:")
            print(content[:3000])

        print("\nUSAGE:")
        print(data.get("usage"))

except Exception:
    print(response.text)