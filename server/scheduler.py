import os
import json
import uuid
import re
import time
import threading
from datetime import datetime, timedelta, timezone

IST_OFFSET = timedelta(hours=5, minutes=30)
IST = timezone(IST_OFFSET)

DATA_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data"))
REMINDERS_FILE = os.path.join(DATA_DIR, "reminders.json")
LOG_FILE = os.path.join(DATA_DIR, "pc_bridge.log")

# Ensure data directory exists
os.makedirs(DATA_DIR, exist_ok=True)

def log_event(event_type, message):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"[{timestamp}] [{event_type}] {message}\n"
    print(log_line.strip())
    try:
        with open(LOG_FILE, "a") as f:
            f.write(log_line)
    except Exception as e:
        print(f"Failed to write to bridge log: {e}")

def get_current_time_ist():
    return datetime.now(IST)

def load_reminders():
    if not os.path.exists(REMINDERS_FILE):
        return []
    try:
        with open(REMINDERS_FILE, "r") as f:
            return json.load(f)
    except Exception as e:
        log_event("SCHEDULER_ERROR", f"Failed to load reminders: {e}")
        return []

def save_reminders(reminders):
    try:
        with open(REMINDERS_FILE, "w") as f:
            json.dump(reminders, f, indent=4)
    except Exception as e:
        log_event("SCHEDULER_ERROR", f"Failed to save reminders: {e}")

def parse_time_str(time_str):
    time_str = time_str.strip().upper()
    match = re.match(r'^(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?\s*(AM|PM)?$', time_str)
    if match:
        hours = int(match.group(1))
        minutes = int(match.group(2)) if match.group(2) else 0
        seconds = int(match.group(3)) if match.group(3) else 0
        ampm = match.group(4)
        
        if ampm:
            if ampm == "PM" and hours < 12:
                hours += 12
            elif ampm == "AM" and hours == 12:
                hours = 0
                
        if 0 <= hours < 24 and 0 <= minutes < 60 and 0 <= seconds < 60:
            from datetime import time as dt_time
            return dt_time(hours, minutes, seconds)
    return None

def get_next_weekday_date(now_ist, weekday_str, parsed_time):
    days = {
        "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
        "friday": 4, "saturday": 5, "sunday": 6
    }
    target_day_idx = days[weekday_str.lower()]
    current_day_idx = now_ist.weekday()
    
    days_ahead = target_day_idx - current_day_idx
    if days_ahead < 0:
        days_ahead += 7
    elif days_ahead == 0:
        target_datetime = datetime.combine(now_ist.date(), parsed_time)
        if target_datetime <= now_ist:
            days_ahead = 7
            
    return now_ist.date() + timedelta(days=days_ahead)

def parse_reminder_command(text, now_ist):
    text = text.strip()
    lower = text.lower()
    
    # 1. Handle relative offset: "in X minutes/hours/seconds to Y"
    offset_match = re.search(r'\bin\s+(\d+)\s*(minute|min|hour|hr|second|sec)s?\s+to\s+(.+)', lower)
    if offset_match:
        val = int(offset_match.group(1))
        unit = offset_match.group(2)
        title_start = offset_match.start(3)
        title = text[title_start:].strip().rstrip('.?!')
        
        target_time = now_ist
        if 'minute' in unit or 'min' in unit:
            target_time += timedelta(minutes=val)
        elif 'hour' in unit or 'hr' in unit:
            target_time += timedelta(hours=val)
        elif 'second' in unit or 'sec' in unit:
            target_time += timedelta(seconds=val)
            
        return title, target_time.strftime("%Y-%m-%d"), target_time.strftime("%H:%M:%S"), "none"

    # 2. Handle weekday recurrence: "every Monday at 8 PM to study."
    weekday_match = re.search(r'\bevery\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\s+at\s+([^to]+?)(?:\s+to\s+(.+))?$', lower)
    if weekday_match:
        weekday = weekday_match.group(1)
        time_part = weekday_match.group(2).strip()
        title_part = weekday_match.group(3)
        if title_part:
            title_start = weekday_match.start(3)
            title = text[title_start:].strip().rstrip('.?!')
        else:
            title = "Reminder"
            
        parsed_time = parse_time_str(time_part)
        if not parsed_time:
            return None
            
        target_date = get_next_weekday_date(now_ist, weekday, parsed_time)
        return title, target_date.strftime("%Y-%m-%d"), parsed_time.strftime("%H:%M:%S"), weekday

    # 3. Handle daily recurrence: "every day at 8 PM to study."
    daily_match = re.search(r'\bevery\s+day\s+at\s+([^to]+?)(?:\s+to\s+(.+))?$', lower)
    if daily_match:
        time_part = daily_match.group(1).strip()
        title_part = daily_match.group(2)
        if title_part:
            title_start = daily_match.start(2)
            title = text[title_start:].strip().rstrip('.?!')
        else:
            title = "Reminder"
            
        parsed_time = parse_time_str(time_part)
        if not parsed_time:
            return None
            
        target_datetime = datetime.combine(now_ist.date(), parsed_time)
        if target_datetime <= now_ist:
            target_datetime += timedelta(days=1)
            
        return title, target_datetime.strftime("%Y-%m-%d"), parsed_time.strftime("%H:%M:%S"), "daily"

    # 4. Handle tomorrow: "tomorrow at 8 AM to submit my assignment."
    tomorrow_match = re.search(r'\btomorrow\s+at\s+([^to:]+?)(?:\s*(?:to|:)\s*(.+))?$', lower)
    if tomorrow_match:
        time_part = tomorrow_match.group(1).strip()
        title_part = tomorrow_match.group(2)
        if title_part:
            title_start = tomorrow_match.start(2)
            title = text[title_start:].strip().rstrip('.?!')
        else:
            title = "Reminder"
            
        parsed_time = parse_time_str(time_part)
        if not parsed_time:
            return None
            
        target_date = now_ist.date() + timedelta(days=1)
        return title, target_date.strftime("%Y-%m-%d"), parsed_time.strftime("%H:%M:%S"), "none"

    # 5. Handle standard: "at 7 PM to study"
    today_match = re.search(r'\bat\s+([^to]+?)\s+to\s+(.+)$', lower)
    if today_match:
        time_part = today_match.group(1).strip()
        title_start = today_match.start(2)
        title = text[title_start:].strip().rstrip('.?!')
        
        parsed_time = parse_time_str(time_part)
        if not parsed_time:
            return None
            
        target_datetime = datetime.combine(now_ist.date(), parsed_time)
        if target_datetime <= now_ist:
            target_datetime += timedelta(days=1)
            
        return title, target_datetime.strftime("%Y-%m-%d"), parsed_time.strftime("%H:%M:%S"), "none"
        
    return None

def create_reminder(title, date_str, time_str, recurrence, device="pc", schedule_id=None):
    reminders = load_reminders()
    
    # Duplicate prevention (same title, date, time, recurrence with pending status)
    for r in reminders:
        if (r.get("status") == "pending" and
            r.get("title", "").lower() == title.lower() and
            r.get("date") == date_str and
            r.get("time") == time_str and
            r.get("recurrence") == recurrence):
            log_event("SCHEDULER", f"Prevented duplicate reminder: '{title}' at {date_str} {time_str}")
            return {"success": False, "reply": f"Reminder '{title}' is already scheduled for that time.", "result": r}
            
    now_ist = get_current_time_ist()
    s_id = schedule_id or str(uuid.uuid4())
    
    try:
        dt_str = f"{date_str} {time_str}"
        dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
        next_trigger = dt.isoformat()
    except:
        next_trigger = None

    task = {
        "schedule_id": s_id,
        "id": s_id, # for legacy compatibility
        "user_id": "authenticated_user",
        "created_by_device": device,
        "title": title,
        "date": date_str,
        "time": time_str,
        "timezone": "Asia/Kolkata",
        "recurrence": recurrence,
        "status": "pending",
        "created_at": now_ist.isoformat(),
        "updated_at": now_ist.isoformat(),
        "next_trigger_at": next_trigger,
        "pending_phone_notification": False
    }
    
    reminders.append(task)
    save_reminders(reminders)
    
    time_display = f"{time_str} ({recurrence})" if recurrence != "none" else f"{date_str} {time_str}"
    log_event("SCHEDULER", f"Created reminder: '{title}' scheduled for {time_display} (ID: {task['schedule_id']})")
    
    return {
        "success": True,
        "reply": f"Reminder created: '{title}' at {time_str} on {date_str} (Recurrence: {recurrence}).",
        "result": task
    }

def create_reminder_from_text(text, device="pc"):
    now_ist = get_current_time_ist()
    parsed = parse_reminder_command(text, now_ist)
    if not parsed:
        log_event("SCHEDULER", f"Failed to parse reminder command: '{text}'")
        return {"success": False, "reply": "I couldn't parse the date or time in your reminder request. Please use formats like 'at 7 PM to study' or 'in 1 minute to test'."}
        
    title, date_str, time_str, recurrence = parsed
    return create_reminder(title, date_str, time_str, recurrence, device)

def cancel_reminder(task_id):
    reminders = load_reminders()
    found = False
    now_ist = get_current_time_ist()
    for r in reminders:
        r_id = r.get("schedule_id") or r.get("id")
        if r_id == task_id or r_id.startswith(task_id):
            r["status"] = "cancelled"
            r["updated_at"] = now_ist.isoformat()
            found = True
            log_event("SCHEDULER", f"Cancelled reminder ID: {r_id} ('{r.get('title')}')")
            break
            
    if found:
        save_reminders(reminders)
        return {"success": True, "reply": "Reminder cancelled successfully."}
    return {"success": False, "reply": "Reminder not found."}

def edit_reminder(task_id, updates):
    reminders = load_reminders()
    found = False
    now_ist = get_current_time_ist()
    for r in reminders:
        r_id = r.get("schedule_id") or r.get("id")
        if r_id == task_id or r_id.startswith(task_id):
            for k, v in updates.items():
                r[k] = v
            # Keep both properties populated
            if "title" in updates:
                r["title"] = updates["title"]
            r["updated_at"] = now_ist.isoformat()
            
            if "date" in updates or "time" in updates:
                try:
                    dt_str = f"{r['date']} {r['time']}"
                    dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
                    r["next_trigger_at"] = dt.isoformat()
                except:
                    pass
                    
            found = True
            log_event("SCHEDULER", f"Edited reminder ID: {r_id} updates: {updates}")
            break
            
    if found:
        save_reminders(reminders)
        return {"success": True, "reply": "Reminder updated successfully."}
    return {"success": False, "reply": "Reminder not found."}

def notified_reminder(task_id):
    reminders = load_reminders()
    found = False
    for r in reminders:
        r_id = r.get("schedule_id") or r.get("id")
        if r_id == task_id or r_id.startswith(task_id):
            r["pending_phone_notification"] = False
            found = True
            break
    if found:
        save_reminders(reminders)
        return {"success": True}
    return {"success": False, "reply": "Reminder not found."}

def sync_reminders(client_schedules):
    reminders = load_reminders()
    reminders_dict = {r.get("schedule_id") or r.get("id"): r for r in reminders}
    
    updated = False
    now_ist = get_current_time_ist()
    for cs in client_schedules:
        cs_id = cs.get("schedule_id") or cs.get("id")
        if not cs_id:
            continue
            
        if "schedule_id" not in cs:
            cs["schedule_id"] = cs_id
        if "id" not in cs:
            cs["id"] = cs_id
            
        if cs_id in reminders_dict:
            existing = reminders_dict[cs_id]
            existing_updated = existing.get("updated_at", "")
            client_updated = cs.get("updated_at", "")
            
            # Conflict resolution: newer wins!
            if client_updated > existing_updated:
                for k, v in cs.items():
                    existing[k] = v
                updated = True
        else:
            # Append new offline reminder
            if "created_at" not in cs:
                cs["created_at"] = now_ist.isoformat()
            if "updated_at" not in cs:
                cs["updated_at"] = now_ist.isoformat()
            reminders.append(cs)
            updated = True
            
    if updated:
        save_reminders(reminders)
        
    return {"success": True, "reminders": reminders}

def show_desktop_notification(title, message):
    import subprocess
    import os
    import uuid
    # Double escape backslashes and double quotes in message to prevent breaking JS/PS string
    safe_message = message.replace('"', '`"').replace('\n', ' ')
    ps_script = f"""
[void] [System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms')
$objNotification = New-Object System.Windows.Forms.NotifyIcon
$objNotification.Icon = [System.Drawing.SystemIcons]::Information
$objNotification.BalloonTipIcon = 'Info'
$objNotification.BalloonTipTitle = "{title}"
$objNotification.BalloonTipText = "{safe_message}"
$objNotification.Visible = $True
$objNotification.ShowBalloonTip(10000)
Start-Sleep -Seconds 3
$objNotification.Dispose()
Remove-Item $MyInvocation.MyCommand.Path -ErrorAction SilentlyContinue
"""
    temp_file = os.path.join(os.environ.get('TEMP', '.'), f'ultron_notify_{uuid.uuid4().hex}.ps1')
    try:
        with open(temp_file, 'w', encoding='utf-8') as f:
            f.write(ps_script)
        
        subprocess.Popen(["powershell", "-ExecutionPolicy", "Bypass", "-File", temp_file],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log_event("NOTIFICATION_ERROR", f"Failed to show desktop notification: {e}")

def trigger_notification(task):
    """
    Modular placeholder for triggering notifications.
    Can be replaced or extended in future steps for Android/WhatsApp.
    """
    log_event("NOTIFICATION_TRIGGER", f"Reminder Triggered: '{task['title']}' (ID: {task['id']})")
    
    # Trigger native PC desktop notification
    title = "🔔 ULTRON"
    message = f"It's time to {task['title']}. Scheduled: {task['time']}"
    show_desktop_notification(title, message)

def update_recurring_reminder(r, current_time_ist):
    recurrence = r["recurrence"]
    target_time_str = r["time"]
    parsed_time = parse_time_str(target_time_str)
    
    if recurrence == "daily":
        new_date = current_time_ist.date() + timedelta(days=1)
    else: # Specific weekday e.g. monday
        new_date = get_next_weekday_date(current_time_ist + timedelta(days=1), recurrence, parsed_time)
        
    r["date"] = new_date.strftime("%Y-%m-%d")
    
    try:
        new_dt = datetime.combine(new_date, parsed_time).replace(tzinfo=IST)
        r["next_trigger_at"] = new_dt.isoformat()
    except:
        pass
        
    r["updated_at"] = current_time_ist.isoformat()
    log_event("SCHEDULER", f"Updated recurring task ID {r.get('schedule_id') or r.get('id')} ('{r.get('title')}') next run: {r['date']} {r['time']}")

def run_scheduler_loop():
    log_event("SCHEDULER", "Background scheduler loop started.")
    while True:
        try:
            now_ist = get_current_time_ist()
            reminders = load_reminders()
            updated = False
            
            for r in reminders:
                if r.get("status") != "pending":
                    continue
                    
                task_dt_str = f"{r['date']} {r['time']}"
                try:
                    task_dt = datetime.strptime(task_dt_str, "%Y-%m-%d %H:%M:%S")
                    task_dt = task_dt.replace(tzinfo=IST)
                except Exception as ex:
                    r_id = r.get("schedule_id") or r.get("id")
                    log_event("SCHEDULER_ERROR", f"Invalid date/time for task ID {r_id}: {task_dt_str}")
                    r["status"] = "error"
                    r["updated_at"] = now_ist.isoformat()
                    updated = True
                    continue
                    
                if now_ist >= task_dt:
                    # Trigger notification
                    trigger_notification(r)
                    
                    # Set phone notification pending and update metadata
                    r["pending_phone_notification"] = True
                    r["updated_at"] = now_ist.isoformat()
                    
                    if r.get("recurrence") == "none":
                        r["status"] = "completed"
                    else:
                        update_recurring_reminder(r, now_ist)
                    
                    updated = True
            
            if updated:
                save_reminders(reminders)
                
        except Exception as e:
            log_event("SCHEDULER_ERROR", f"Error in scheduler loop: {e}")
            
        time.sleep(5)
