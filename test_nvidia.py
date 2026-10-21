import os
import requests
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()

API_KEY = os.environ.get("NVIDIA_API_KEY", "")

if not API_KEY:
    print("ERROR: NVIDIA_API_KEY environment variable is not configured.")
    print("Please set NVIDIA_API_KEY in your .env file or environment.")
    exit(1)

url = "https://integrate.api.nvidia.com/v1/chat/completions"

headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json"
}

data = {
    "model": "nvidia/nemotron-3-super-120b-a12b",
    "messages": [
        {
            "role": "user",
            "content": "Hello NEXUS! Reply with exactly: NVIDIA API is working."
        }
    ],
    "temperature": 0.2,
    "max_tokens": 50
}

try:
    response = requests.post(
        url,
        headers=headers,
        json=data,
        timeout=60
    )

    print("HTTP STATUS:", response.status_code)
    print("RESPONSE:")
    print(response.text)

except Exception as e:
    print("ERROR: Request failed without exposing credentials.")
