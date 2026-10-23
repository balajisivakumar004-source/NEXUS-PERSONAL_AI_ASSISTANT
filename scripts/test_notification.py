import subprocess
import html

def send_windows_notification(title, message):
    escaped_title = title.replace('"', '`"').replace("'", "''")
    escaped_msg = message.replace('"', '`"').replace("'", "''")
    
    # Try Windows 10/11 Toast via XML Runtime
    ps_cmd = f"""
try {{
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
    $xml = [Windows.Data.Xml.Dom.XmlDocument]::new()
    $template = "<toast><visual><binding template='ToastGeneric'><text>{html.escape(title)}</text><text>{html.escape(message)}</text></binding></visual></toast>"
    $xml.LoadXml($template)
    $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("NEXUS Personal AI")
    $notifier.Show($toast)
}} catch {{
    Add-Type -AssemblyName System.Windows.Forms
    $notify = New-Object System.Windows.Forms.NotifyIcon
    $notify.Icon = [System.Drawing.SystemIcons]::Information
    $notify.BalloonTipTitle = "{escaped_title}"
    $notify.BalloonTipText = "{escaped_msg}"
    $notify.Visible = $True
    $notify.ShowBalloonTip(5000)
    Start-Sleep -Seconds 1
    $notify.Dispose()
}}
"""
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=8
        )
        print("Notification output:", res.returncode, res.stdout, res.stderr)
        return res.returncode == 0
    except Exception as e:
        print("Notification error:", e)
        return False

if __name__ == "__main__":
    send_windows_notification("NEXUS Calendar", "NEXUS Reminder Test: starts now.")
