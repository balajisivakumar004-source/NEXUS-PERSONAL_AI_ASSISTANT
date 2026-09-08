import os
import sys
import subprocess
import webbrowser

class LaptopController:
    def open_app(self, app_name):
        app = app_name.lower().strip()
        if app == 'youtube':
            return self.open_url('https://youtube.com')

        cmd_map = {
            'code': 'code',
            'vscode': 'code',
            'notepad': 'notepad',
            'calc': 'calc',
            'calculator': 'calc',
            'explorer': 'explorer',
            'cmd': 'cmd',
            'powershell': 'powershell',
            'chrome': 'chrome',
            'spotify': 'spotify:'
        }
        target = cmd_map.get(app, app)
        try:
            if sys.platform == 'win32':
                subprocess.Popen(f'start "" {target}', shell=True)
            else:
                subprocess.Popen(f'xdg-open "{target}"', shell=True)
            return f'Opened application "{app_name}" successfully.'
        except Exception as e:
            return f'Failed to open application "{app_name}": {e}'

    def open_url(self, url):
        secure_url = url if (url.startswith('http') or url.startswith('spotify:')) else f"https://{url}"
        try:
            webbrowser.open(secure_url)
            return f"Opened website URL: {secure_url}"
        except Exception as e:
            return f"Failed to open URL: {e}"

    def toggle_media(self):
        if sys.platform == 'win32':
            ps_cmd = 'powershell -Command "$w = New-Object -ComObject wscript.shell; $w.SendKeys([char]179)"'
            subprocess.run(ps_cmd, shell=True)
        return "Toggled play/pause media playback."

laptop_controller = LaptopController()
