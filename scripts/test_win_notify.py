import subprocess
import base64
import json
import time

def send_windows_notification_sync(title: str, message: str) -> dict:
    t0 = time.perf_counter()
    payload = json.dumps({"title": title, "message": message}, ensure_ascii=False)
    b64_payload = base64.b64encode(payload.encode("utf-8")).decode("ascii")

    ps_script = f"""
$b64 = '{b64_payload}'
$bytes = [System.Convert]::FromBase64String($b64)
$json = [System.Text.Encoding]::UTF8.GetString($bytes)
$obj = ConvertFrom-Json $json

$title = $obj.title
$msg = $obj.message
$delivered = $false
$backend = 'none'
$err = ''

try {{
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    [Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
    $xml = [Windows.Data.Xml.Dom.XmlDocument]::new()
    $template = [string]::Format('<toast><visual><binding template="ToastGeneric"><text>{0}</text><text>{1}</text></binding></visual></toast>', [System.Security.SecurityElement]::Escape($title), [System.Security.SecurityElement]::Escape($msg))
    $xml.LoadXml($template)
    $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
    $notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('NEXUS')
    $notifier.Show($toast)
    $delivered = $true
    $backend = 'windows_toast'
}} catch {{
    $err = $_.Exception.Message
    try {{
        Add-Type -AssemblyName System.Windows.Forms | Out-Null
        Add-Type -AssemblyName System.Drawing | Out-Null
        $notify = New-Object System.Windows.Forms.NotifyIcon
        $notify.Icon = [System.Drawing.SystemIcons]::Information
        $notify.BalloonTipTitle = $title
        $notify.BalloonTipText = $msg
        $notify.Visible = $True
        $notify.ShowBalloonTip(3000)
        Start-Sleep -Milliseconds 600
        $notify.Dispose()
        $delivered = $true
        $backend = 'notify_icon'
    }} catch {{
        $err = $err + ' | Balloon: ' + $_.Exception.Message
        $backend = 'failed'
    }}
}}

[PSCustomObject]@{{
    delivered = $delivered
    backend = $backend
    error = $err
}} | ConvertTo-Json -Compress
"""

    encoded_command = base64.b64encode(ps_script.encode("utf-16le")).decode("ascii")
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded_command],
            capture_output=True,
            text=True,
            timeout=10
        )
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        out_text = proc.stdout.strip()
        if out_text.startswith("{") and out_text.endswith("}"):
            res_obj = json.loads(out_text)
            return {
                "success": bool(res_obj.get("delivered")),
                "backend": res_obj.get("backend"),
                "duration_ms": duration_ms,
                "error": res_obj.get("error") or (proc.stderr.strip() if proc.returncode != 0 else None)
            }
        else:
            return {
                "success": False,
                "backend": "failed",
                "duration_ms": duration_ms,
                "error": proc.stderr.strip() or out_text
            }
    except Exception as e:
        duration_ms = round((time.perf_counter() - t0) * 1000, 2)
        return {
            "success": False,
            "backend": "failed",
            "duration_ms": duration_ms,
            "error": str(e)
        }

if __name__ == "__main__":
    # Test with standard title
    res1 = send_windows_notification_sync("⏰ NEXUS Reminder", "Test notification delivery!")
    print("Test 1 Result:", res1)

    # Test with quotes, special chars, emojis, and newlines
    res2 = send_windows_notification_sync("📋 \"Urgent\" Task & 'Meeting' ⏰", "Line 1: Special $var & <tag>\nLine 2: 100% works!")
    print("Test 2 Result:", res2)
