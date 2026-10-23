import os
import requests
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("JINA_API_KEY")

if not api_key:
    raise RuntimeError("JINA_API_KEY missing from .env")

target_url = "https://www.nature.com/articles/s41467-026-78129-0"

reader_url = f"https://r.jina.ai/http://{target_url.replace('https://', '')}"

headers = {
    "Authorization": f"Bearer {api_key}",
    "Accept": "text/plain"
}

response = requests.get(
    reader_url,
    headers=headers,
    timeout=60
)

print("STATUS:", response.status_code)

if response.ok:
    print("\nCONTENT PREVIEW:\n")
    print(response.text[:4000])
else:
    print(response.text)