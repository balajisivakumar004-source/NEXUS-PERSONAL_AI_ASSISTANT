import sys
import webbrowser
import subprocess
import urllib.parse

class BrowserController:
    def open_url(self, url):
        secure_url = url if url.startswith('http') else f"https://{url}"
        try:
            webbrowser.open(secure_url)
            return f"Opened website URL: {secure_url}"
        except Exception as e:
            return f"Failed to open URL: {e}"

    def search_web(self, query):
        url = f"https://www.google.com/search?q={urllib.parse.quote(query)}"
        return self.open_url(url)

browser_controller = BrowserController()
