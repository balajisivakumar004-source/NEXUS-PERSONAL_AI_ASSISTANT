import os
import json
import time
import uuid
import threading
import subprocess
import html
from datetime import datetime, date, timedelta
from typing import Dict, Any, List, Optional

EVENTS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "calendar_events.json")


def send_windows_desktop_notification(title: str, message: str) -> bool:
    """
    Sends a native Windows Toast/Balloon notification using PowerShell.
    Runs in a non-blocking background thread.
    """
    def _run_ps():
        escaped_title = title.replace('"', '`"').replace("'", "''")
        escaped_msg = message.replace('"', '`"').replace("'", "''")
        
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
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=8
            )
        except Exception as e:
            print(f"[NEXUS CalendarService] Windows notification error: {e}")

    threading.Thread(target=_run_ps, daemon=True).start()
    return True


def format_time_12hr(iso_or_time: str) -> str:
    """
    Converts 24h ISO/time string (e.g. '2026-09-30T19:00' or '19:00' or '07:00')
    strictly and accurately into 12-hour AM/PM format (e.g. '7:00 PM' or '7:00 AM').
    """
    if not iso_or_time:
        return ""
    try:
        t_part = iso_or_time.split("T")[1] if "T" in iso_or_time else iso_or_time
        t_part = t_part.split(" ")[0].split(".")[0]
        parts = t_part.split(":")
        if len(parts) >= 2:
            h = int(parts[0])
            m = parts[1][:2]
            ampm = "PM" if h >= 12 else "AM"
            dh = 12 if h % 12 == 0 else h % 12
            return f"{dh}:{m.zfill(2)} {ampm}"
        return iso_or_time
    except Exception:
        return iso_or_time


def parse_event_start_datetime(start_str: str, all_day: bool = False) -> Optional[datetime]:
    """
    Parses start string into a local datetime object without UTC shifting.
    """
    if not start_str:
        return None
    try:
        s = start_str.strip()
        if "T" in s:
            date_part, time_part = s.split("T")
            y, m, d = [int(p) for p in date_part.split("-")]
            time_clean = time_part.split(" ")[0].split(".")[0]
            t_parts = [int(p) for p in time_clean.split(":")[:2]]
            hh = t_parts[0]
            mm = t_parts[1] if len(t_parts) > 1 else 0
            return datetime(y, m, d, hh, mm)
        else:
            # Date only (all-day event) -> trigger at 9:00 AM on that day
            parts = [int(p) for p in s.split("-")]
            if len(parts) == 3:
                return datetime(parts[0], parts[1], parts[2], 9, 0)
    except Exception as e:
        print(f"[NEXUS CalendarService] Datetime parse error for '{start_str}': {e}")
    return None


class CalendarService:
    """
    NEXUS Calendar & Schedule Management Service with Live Reminder Engine.
    Thread-safe, persistent event storage and proactive Windows/In-App reminder dispatch.
    """

    def __init__(self, filepath: Optional[str] = None):
        if filepath:
            self.filepath = filepath
        elif os.environ.get("NEXUS_CALENDAR_FILE"):
            self.filepath = os.environ["NEXUS_CALENDAR_FILE"]
        elif os.environ.get("NEXUS_TEST_MODE") == "1":
            raise RuntimeError(
                "NEXUS_TEST_MODE is active but NEXUS_CALENDAR_FILE is not configured. "
                "Failing closed to protect calendar storage."
            )
        else:
            self.filepath = EVENTS_FILE

        self._lock = threading.Lock()
        self._pending_notifications: List[Dict[str, Any]] = []
        os.makedirs(os.path.dirname(self.filepath), exist_ok=True)
        if not os.path.exists(self.filepath):
            self._save_raw([])

        # Start background reminder monitor daemon only when not in test mode
        self._monitor_running = os.environ.get("NEXUS_TEST_MODE") != "1"
        if self._monitor_running:
            self._monitor_thread = threading.Thread(target=self._reminder_monitor_loop, daemon=True)
            self._monitor_thread.start()
            print("[NEXUS CalendarService] Background Reminder Engine initialized & monitoring.")

    def _load_raw(self) -> List[Dict[str, Any]]:
        try:
            if not os.path.exists(self.filepath):
                return []
            with open(self.filepath, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if not content:
                    return []
                return json.loads(content)
        except Exception as e:
            print(f"[NEXUS CalendarService] Load error: {e}")
            return []

    def _save_raw(self, events: List[Dict[str, Any]]):
        try:
            temp_path = self.filepath + ".tmp"
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(events, f, indent=2, ensure_ascii=False)
            if os.path.exists(self.filepath):
                os.replace(temp_path, self.filepath)
            else:
                os.rename(temp_path, self.filepath)
        except Exception as e:
            print(f"[NEXUS CalendarService] Save error: {e}")

    def _reminder_monitor_loop(self):
        """
        Periodically checks events for due reminders.
        """
        while self._monitor_running:
            try:
                self.check_and_trigger_reminders()
            except Exception as e:
                print(f"[NEXUS CalendarService] Reminder loop check error: {e}")
            time.sleep(5)

    def check_and_trigger_reminders(self) -> List[Dict[str, Any]]:
        """
        Core Reminder Engine:
        Evaluates all stored events against current local time.
        Dispatches in-app and Windows desktop reminders for events reaching reminder time.
        """
        now = datetime.now()
        now_iso = now.isoformat()
        fired_reminders = []
        modified = False

        with self._lock:
            events = self._load_raw()
            for ev in events:
                # If already notified, skip
                if ev.get("notificationSent") is True:
                    continue

                start_str = ev.get("start", "")
                all_day = bool(ev.get("allDay", False))
                start_dt = parse_event_start_datetime(start_str, all_day)
                if not start_dt:
                    continue

                reminder_mins = int(ev.get("reminderMinutes", 0))
                trigger_dt = start_dt - timedelta(minutes=reminder_mins)

                # Check if reminder time has arrived
                if now >= trigger_dt:
                    diff_seconds = (now - trigger_dt).total_seconds()
                    
                    # Grace window: within 15 minutes of trigger time
                    if 0 <= diff_seconds <= 15 * 60:
                        # Event is actively due!
                        ev["notificationSent"] = True
                        ev["notificationSentAt"] = now_iso
                        ev["notificationDeliveredToUI"] = False
                        modified = True

                        start_12h = format_time_12hr(start_str)
                        end_12h = format_time_12hr(ev.get("end", ""))
                        time_range = f"{start_12h} – {end_12h}" if (end_12h and end_12h != start_12h) else start_12h

                        mins_ago = int(diff_seconds // 60)
                        if mins_ago > 0:
                            timing_label = f"Started {mins_ago} minute{'s' if mins_ago > 1 else ''} ago"
                        else:
                            timing_label = "Starting now"

                        msg_content = f"{timing_label} ({time_range})"
                        if ev.get("location"):
                            msg_content += f" @ {ev['location']}"

                        notification_payload = {
                            "id": ev["id"],
                            "title": ev.get("title", "Untitled Event"),
                            "start": start_str,
                            "end": ev.get("end", ""),
                            "timeRange": time_range,
                            "timingLabel": timing_label,
                            "location": ev.get("location", ""),
                            "description": ev.get("description", ""),
                            "allDay": all_day,
                            "message": msg_content,
                            "firedAt": now_iso
                        }

                        fired_reminders.append(notification_payload)

                        # Trigger Windows Native Desktop Notification
                        desktop_title = "NEXUS Calendar"
                        desktop_msg = f"{ev.get('title', 'Scheduled Event')}: {timing_label} ({time_range})"
                        send_windows_desktop_notification(desktop_title, desktop_msg)

                        print(f"[NEXUS CalendarService] REMINDER FIRED: '{ev.get('title')}' at {now.strftime('%H:%M:%S')}")

                    elif diff_seconds > 15 * 60:
                        # Old event that passed outside grace window -> mark sent without alerting
                        ev["notificationSent"] = True
                        ev["notificationSentAt"] = now_iso
                        ev["notificationDeliveredToUI"] = True
                        modified = True
                        print(f"[NEXUS CalendarService] Old event '{ev.get('title')}' passed grace window; marked as resolved.")

            if modified:
                self._save_raw(events)

        return fired_reminders

    def get_pending_reminders(self) -> List[Dict[str, Any]]:
        """
        Returns list of unacknowledged in-app notifications directly from persistent store.
        """
        with self._lock:
            events = self._load_raw()
            pending = []
            now = datetime.now()

            for ev in events:
                if ev.get("notificationSent") is True and ev.get("notificationDeliveredToUI") is not True:
                    start_str = ev.get("start", "")
                    start_12h = format_time_12hr(start_str)
                    end_12h = format_time_12hr(ev.get("end", ""))
                    time_range = f"{start_12h} – {end_12h}" if (end_12h and end_12h != start_12h) else start_12h
                    
                    start_dt = parse_event_start_datetime(start_str, ev.get("allDay", False))
                    timing_label = "Starting now"
                    if start_dt:
                        diff_sec = (now - start_dt).total_seconds()
                        if diff_sec > 60:
                            mins_ago = int(diff_sec // 60)
                            timing_label = f"Started {mins_ago} min ago"

                    msg_content = f"{timing_label} ({time_range})"
                    if ev.get("location"):
                        msg_content += f" @ {ev['location']}"

                    pending.append({
                        "id": ev["id"],
                        "title": ev.get("title", "Untitled Event"),
                        "start": start_str,
                        "end": ev.get("end", ""),
                        "timeRange": time_range,
                        "timingLabel": timing_label,
                        "location": ev.get("location", ""),
                        "description": ev.get("description", ""),
                        "allDay": bool(ev.get("allDay", False)),
                        "message": msg_content,
                        "firedAt": ev.get("notificationSentAt") or now.isoformat()
                    })

            return pending

    def acknowledge_reminders(self, reminder_ids: List[str]) -> bool:
        """
        Marks delivered notifications as acknowledged in the persistent store.
        """
        if not reminder_ids:
            return True
        with self._lock:
            events = self._load_raw()
            id_set = set(reminder_ids)
            modified = False
            for ev in events:
                if ev.get("id") in id_set:
                    ev["notificationDeliveredToUI"] = True
                    modified = True
            if modified:
                self._save_raw(events)
        return True

    def get_events(self, filter_type: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            events = self._load_raw()

        # Sort chronologically by start date/time
        def sort_key(e):
            s = e.get("start", "")
            return s if s else "9999-99-99"
        
        events.sort(key=sort_key)
        
        today_str = date.today().isoformat()
        now = datetime.now()
        now_date_str = now.strftime("%Y-%m-%d")
        now_time_str = now.strftime("%H:%M")
        now_full_iso = f"{now_date_str}T{now_time_str}"

        today_events = [e for e in events if (e.get("start") or "").startswith(today_str)]
        
        # Upcoming events (start >= now or (end >= now and start <= now))
        upcoming_events = []
        for e in events:
            s = e.get("start", "")
            end_val = e.get("end", "") or s
            if s >= now_full_iso or end_val >= now_full_iso or (e.get("allDay") and s.startswith(today_str)):
                upcoming_events.append(e)

        next_event = upcoming_events[0] if upcoming_events else None

        filtered = events
        if filter_type:
            ft = filter_type.lower().strip()
            if ft == "today":
                filtered = today_events
            elif ft == "upcoming":
                filtered = upcoming_events

        return {
            "success": True,
            "events": filtered,
            "total_count": len(events),
            "today_count": len(today_events),
            "upcoming_count": len(upcoming_events),
            "next_event": next_event,
            "today_date": today_str
        }

    def create_event(
        self,
        title: str,
        start: str,
        end: Optional[str] = None,
        all_day: bool = False,
        description: str = "",
        location: str = "",
        reminder_minutes: int = 0
    ) -> Dict[str, Any]:
        clean_title = (title or "").strip()
        if not clean_title:
            return {"success": False, "error": "Event title cannot be empty."}

        clean_start = (start or "").strip()
        if not clean_start:
            return {"success": False, "error": "Event start date/time is required."}

        clean_end = (end or "").strip()
        if not clean_end and not all_day:
            clean_end = clean_start

        if clean_end and clean_start and clean_end < clean_start:
            return {"success": False, "error": "End time cannot be earlier than start time."}

        now_iso = datetime.now().isoformat()
        event_id = f"event_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"

        new_event = {
            "id": event_id,
            "title": clean_title,
            "start": clean_start,
            "end": clean_end,
            "allDay": bool(all_day),
            "description": (description or "").strip(),
            "location": (location or "").strip(),
            "reminderMinutes": int(reminder_minutes),
            "notificationSent": False,
            "notificationSentAt": None,
            "createdAt": now_iso,
            "updatedAt": now_iso
        }

        with self._lock:
            events = self._load_raw()
            # Prevent immediate duplicate submission
            if events and events[-1].get("title") == clean_title and events[-1].get("start") == clean_start and (time.time() * 1000 - int(events[-1]["id"].split("_")[1])) < 2000:
                return {"success": True, "event": events[-1], "message": "Event already created."}

            events.append(new_event)
            self._save_raw(events)

        print(f"[NEXUS CalendarService] Created event: id={event_id} title='{clean_title}' start={clean_start}")
        return {
            "success": True,
            "event": new_event,
            "message": "Event scheduled successfully."
        }

    def update_event(self, event_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        if not event_id:
            return {"success": False, "error": "Missing event ID."}

        with self._lock:
            events = self._load_raw()
            found = False
            updated_event = None

            for e in events:
                if e.get("id") == event_id:
                    found = True
                    time_changed = False

                    if "title" in data:
                        t = str(data["title"]).strip()
                        if not t:
                            return {"success": False, "error": "Event title cannot be empty."}
                        e["title"] = t

                    if "start" in data:
                        s = str(data["start"]).strip()
                        if s and s != e.get("start"):
                            e["start"] = s
                            time_changed = True

                    if "end" in data:
                        e["end"] = str(data["end"]).strip()

                    if "allDay" in data or "all_day" in data:
                        new_ad = bool(data.get("allDay", data.get("all_day")))
                        if new_ad != e.get("allDay"):
                            e["allDay"] = new_ad
                            time_changed = True

                    if "description" in data:
                        e["description"] = str(data["description"]).strip()

                    if "location" in data:
                        e["location"] = str(data["location"]).strip()

                    if "reminderMinutes" in data or "reminder_minutes" in data:
                        rm = int(data.get("reminderMinutes", data.get("reminder_minutes", 0)))
                        if rm != e.get("reminderMinutes", 0):
                            e["reminderMinutes"] = rm
                            time_changed = True

                    # Reschedule reminder if time/date was changed to a future timestamp
                    if time_changed:
                        start_dt = parse_event_start_datetime(e.get("start", ""), e.get("allDay", False))
                        if start_dt:
                            trigger_dt = start_dt - timedelta(minutes=int(e.get("reminderMinutes", 0)))
                            if trigger_dt > datetime.now():
                                e["notificationSent"] = False
                                e["notificationSentAt"] = None
                                print(f"[NEXUS CalendarService] Rescheduled reminder for event '{e.get('title')}'")

                    e["updatedAt"] = datetime.now().isoformat()
                    updated_event = e
                    break

            if not found:
                return {"success": False, "error": f"Event '{event_id}' not found."}

            self._save_raw(events)

        print(f"[NEXUS CalendarService] Updated event: id={event_id}")
        return {
            "success": True,
            "event": updated_event,
            "message": "Event updated successfully."
        }

    def delete_event(self, event_id: str) -> Dict[str, Any]:
        if not event_id:
            return {"success": False, "error": "Missing event ID."}

        with self._lock:
            events = self._load_raw()
            init_len = len(events)
            events = [e for e in events if e.get("id") != event_id]
            if len(events) == init_len:
                return {"success": False, "error": f"Event '{event_id}' not found."}

            # Cancel any pending unacknowledged notifications for this event
            self._pending_notifications = [n for n in self._pending_notifications if n.get("id") != event_id]

            self._save_raw(events)

        print(f"[NEXUS CalendarService] Deleted event: id={event_id}")
        return {
            "success": True,
            "message": "Event deleted successfully."
        }


# Singleton instance
calendar_service = CalendarService()
