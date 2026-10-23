import os
import time
import requests
from dotenv import load_dotenv

load_dotenv()

TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")
SERPER_API_KEY = os.getenv("SERPER_API_KEY")


def test_tavily():
    print("\n==============================")
    print("TESTING TAVILY")
    print("==============================")

    if not TAVILY_API_KEY:
        print("Tavily key not found in .env")
        return

    url = "https://api.tavily.com/search"

    payload = {
        "api_key": TAVILY_API_KEY,
        "query": "latest NVIDIA news",
        "search_depth": "basic",
        "max_results": 3
    }

    start = time.perf_counter()

    try:
        response = requests.post(
            url,
            json=payload,
            timeout=10
        )

        elapsed = time.perf_counter() - start

        print("HTTP STATUS:", response.status_code)
        print("TIME:", round(elapsed, 2), "seconds")

        if response.ok:
            data = response.json()

            print("TAVILY SUCCESS")

            for result in data.get("results", []):
                print("\nTITLE:", result.get("title"))
                print("URL:", result.get("url"))

        else:
            print("TAVILY ERROR:")
            print(response.text)

    except Exception as e:
        print("TAVILY EXCEPTION:", e)


def test_serper():
    print("\n==============================")
    print("TESTING SERPER")
    print("==============================")

    if not SERPER_API_KEY:
        print("Serper key not found in .env")
        return

    url = "https://google.serper.dev/search"

    headers = {
        "X-API-KEY": SERPER_API_KEY,
        "Content-Type": "application/json"
    }

    payload = {
        "q": "latest NVIDIA news",
        "num": 3
    }

    start = time.perf_counter()

    try:
        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=10
        )

        elapsed = time.perf_counter() - start

        print("HTTP STATUS:", response.status_code)
        print("TIME:", round(elapsed, 2), "seconds")

        if response.ok:
            data = response.json()

            print("SERPER SUCCESS")

            for result in data.get("organic", []):
                print("\nTITLE:", result.get("title"))
                print("URL:", result.get("link"))

        else:
            print("SERPER ERROR:")
            print(response.text)

    except Exception as e:
        print("SERPER EXCEPTION:", e)


if __name__ == "__main__":
    test_tavily()
    test_serper()

    print("\n==============================")
    print("SEARCH API TEST COMPLETE")
    print("==============================")