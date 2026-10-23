"""
NEXUS Deterministic DateTime Parser
Precision date/time parsing for natural language scheduling commands.
Zero-dependency, timezone-aware, handles relative offsets, dayparts,
ambiguous times, and past-time detection.
"""

from __future__ import annotations
import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Optional, Tuple
import zoneinfo


MONTH_MAP = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

WEEKDAY_MAP = {
    "monday": 0, "mon": 0,
    "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4,
    "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}

# Configurable Dayparts
DAYPART_HOURS = {
    "morning": (8, 0),      # 8:00 AM
    "afternoon": (15, 0),   # 3:00 PM
    "evening": (19, 0),     # 7:00 PM
    "tonight": (21, 0),     # 9:00 PM
    "night": (21, 0),       # 9:00 PM
    "noon": (12, 0),        # 12:00 PM
    "midnight": (0, 0),     # 12:00 AM
}

DEFAULT_DATE_ONLY_HOUR = 9
DEFAULT_DATE_ONLY_MINUTE = 0


@dataclass
class ParsedDateTime:
    target_dt_utc: datetime
    target_dt_local: datetime
    timezone_name: str
    time_precision: str          # "minute", "date_only", "approximate"
    duration_minutes: int
    is_past_time: bool
    suggested_alternative: Optional[str]
    matched_text: str
    clean_title: str


def get_timezone_obj(tz_name: str) -> zoneinfo.ZoneInfo:
    try:
        return zoneinfo.ZoneInfo(tz_name)
    except Exception:
        return zoneinfo.ZoneInfo("Asia/Kolkata")


def parse_clock_time(text: str) -> Optional[Tuple[int, int, str]]:
    """
    Finds and extracts clock time from string: (hour, minute, matched_substring).
    Handles: '8 PM', '8:30 PM', '20:00', '7:15 AM', '3pm', '12 PM', '12 AM'.
    """
    # 1. Matches like '8:30 PM', '8:30am', '14:30', '8:00'
    m1 = re.search(r'\b(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(am|pm)?\b', text, re.I)
    if m1:
        hh = int(m1.group(1))
        mm = int(m1.group(2))
        ampm = m1.group(4)
        if ampm:
            ampm_u = ampm.upper()
            if ampm_u == "PM" and hh < 12:
                hh += 12
            elif ampm_u == "AM" and hh == 12:
                hh = 0
        if 0 <= hh < 24 and 0 <= mm < 60:
            return (hh, mm, m1.group(0))

    # 2. Matches like '8 PM', '8pm', '7 AM', '12 AM', '12 PM'
    m2 = re.search(r'\b(\d{1,2})\s*(am|pm)\b', text, re.I)
    if m2:
        hh = int(m2.group(1))
        ampm = m2.group(2).upper()
        if ampm == "PM" and hh < 12:
            hh += 12
        elif ampm == "AM" and hh == 12:
            hh = 0
        if 0 <= hh < 24:
            return (hh, 0, m2.group(0))

    return None


def parse_duration_minutes(text: str) -> Tuple[int, str]:
    """Extracts duration e.g. 'for 45 minutes', 'for 1 hour', 'for 2.5 hours'."""
    m = re.search(r'\bfor\s+(\d+(?:\.\d+)?)\s*(minutes?|mins?|hours?|hrs?)\b', text, re.I)
    if m:
        val = float(m.group(1))
        unit = m.group(2).lower()
        if "h" in unit:
            mins = int(val * 60)
        else:
            mins = int(val)
        return mins, m.group(0)
    return 0, ""


class DateTimeParser:
    """
    Deterministic Natural Language Date/Time Parser.
    """

    @classmethod
    def parse(
        cls,
        text: str,
        user_timezone: str = "Asia/Kolkata",
        reference_dt: Optional[datetime] = None
    ) -> Optional[ParsedDateTime]:
        """
        Parses scheduling expressions from user command into a timezone-correct UTC target.
        """
        if not text:
            return None

        tz = get_timezone_obj(user_timezone)
        if reference_dt is None:
            now_local = datetime.now(tz)
        else:
            if reference_dt.tzinfo is None:
                now_local = reference_dt.replace(tzinfo=tz)
            else:
                now_local = reference_dt.astimezone(tz)

        raw = text.strip()
        lower = raw.lower()

        duration_mins, duration_match = parse_duration_minutes(raw)

        # -------------------------------------------------------------
        # 1. RELATIVE OFFSETS: "in 20 minutes", "in 3 hours", "after 2 hours", "3 days from now"
        # -------------------------------------------------------------
        # e.g. "in 30 minutes to check the oven", "in 2 hours", "3 days from now"
        m_rel = re.search(
            r'\b(?:in|after)\s+(\d+)\s*(minutes?|mins?|hours?|hrs?|days?|seconds?|secs?)\b',
            lower
        )
        if not m_rel:
            m_rel = re.search(
                r'\b(\d+)\s*(minutes?|mins?|hours?|hrs?|days?)\s+from\s+now\b',
                lower
            )

        if m_rel:
            val = int(m_rel.group(1))
            unit = m_rel.group(2).lower()
            delta = timedelta()

            if "min" in unit:
                delta = timedelta(minutes=val)
            elif "hour" in unit or "hr" in unit:
                delta = timedelta(hours=val)
            elif "day" in unit:
                delta = timedelta(days=val)
            elif "sec" in unit:
                delta = timedelta(seconds=val)

            target_local = now_local + delta
            target_utc = target_local.astimezone(timezone.utc)

            # Strip the relative phrase from text to isolate title
            clean_title = raw
            matched_str = m_rel.group(0)
            clean_title = re.sub(re.escape(matched_str), "", clean_title, flags=re.I)
            if duration_match:
                clean_title = re.sub(re.escape(duration_match), "", clean_title, flags=re.I)

            # Strip conversational lead-ins
            clean_title = re.sub(r'^(?:remind\s+me|create\s+a\s+task|schedule|add\s+a\s+task|set\s+a\s+reminder|to)\s+', '', clean_title.strip(), flags=re.I)
            clean_title = re.sub(r'\bto\s+', '', clean_title.strip(), flags=re.I)
            clean_title = clean_title.strip().rstrip('.?!')

            return ParsedDateTime(
                target_dt_utc=target_utc,
                target_dt_local=target_local,
                timezone_name=user_timezone,
                time_precision="minute",
                duration_minutes=duration_mins,
                is_past_time=False,
                suggested_alternative=None,
                matched_text=matched_str,
                clean_title=clean_title or "Reminder"
            )

        # -------------------------------------------------------------
        # 2. TARGET DATE IDENTIFICATION
        # -------------------------------------------------------------
        target_date: Optional[date] = None
        date_matched_str = ""
        time_precision = "minute"

        # (a) "today" / "tonight"
        if re.search(r'\b(today|tonight)\b', lower):
            target_date = now_local.date()
            date_matched_str = re.search(r'\b(today|tonight)\b', lower).group(0)

        # (b) "tomorrow"
        elif re.search(r'\btomorrow\b', lower):
            target_date = now_local.date() + timedelta(days=1)
            date_matched_str = "tomorrow"

        # (c) "this weekend" (next upcoming Saturday)
        elif "this weekend" in lower or "the weekend" in lower:
            days_to_sat = (5 - now_local.weekday()) % 7
            if days_to_sat == 0:
                days_to_sat = 7
            target_date = now_local.date() + timedelta(days=days_to_sat)
            date_matched_str = "this weekend"

        # (d) "next week" (next Monday)
        elif "next week" in lower:
            days_to_next_mon = (7 - now_local.weekday()) % 7
            if days_to_next_mon == 0:
                days_to_next_mon = 7
            target_date = now_local.date() + timedelta(days=days_to_next_mon)
            date_matched_str = "next week"

        # (e) "next Monday", "next Tuesday", etc.
        m_next_day = re.search(r'\bnext\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b', lower)
        if m_next_day:
            day_name = m_next_day.group(1)
            target_w = WEEKDAY_MAP[day_name]
            cur_w = now_local.weekday()
            days_ahead = target_w - cur_w
            if days_ahead <= 0:
                days_ahead += 7
            # "next <weekday>" usually means the one in the following week if >4 days or always next week
            if days_ahead < 7:
                days_ahead += 7
            target_date = now_local.date() + timedelta(days=days_ahead)
            date_matched_str = m_next_day.group(0)

        # (f) "this Monday", "on Monday", "by Friday", or plain weekday name "Friday"
        if target_date is None:
            m_weekday = re.search(
                r'\b(?:this|on|by)?\s*(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b',
                lower
            )
            if m_weekday:
                day_name = m_weekday.group(1)
                target_w = WEEKDAY_MAP[day_name]
                cur_w = now_local.weekday()
                days_ahead = target_w - cur_w
                if days_ahead <= 0:
                    days_ahead += 7
                target_date = now_local.date() + timedelta(days=days_ahead)
                date_matched_str = m_weekday.group(0)

        # (g) Month + Day: "October 25", "Oct 25", "Oct 25 at 3 PM", "25th October", "2026-10-25"
        if target_date is None:
            m_iso = re.search(r'\b(\d{4})-(\d{2})-(\d{2})\b', lower)
            if m_iso:
                try:
                    target_date = date(int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3)))
                    date_matched_str = m_iso.group(0)
                except ValueError:
                    pass

        if target_date is None:
            m_mday = re.search(
                r'\b(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\s+(\d{1,2})(?:st|nd|rd|th)?\b',
                lower
            )
            if m_mday:
                month_name = m_mday.group(1)
                day_num = int(m_mday.group(2))
                m_num = MONTH_MAP[month_name]
                y = now_local.year
                max_d = calendar.monthrange(y, m_num)[1]
                if day_num <= max_d:
                    cand = date(y, m_num, day_num)
                    if cand < now_local.date():
                        cand = date(y + 1, m_num, day_num)
                    target_date = cand
                    date_matched_str = m_mday.group(0)

        if target_date is None:
            m_daym = re.search(
                r'\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:of\s+)?(january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b',
                lower
            )
            if m_daym:
                day_num = int(m_daym.group(1))
                month_name = m_daym.group(2)
                m_num = MONTH_MAP[month_name]
                y = now_local.year
                max_d = calendar.monthrange(y, m_num)[1]
                if day_num <= max_d:
                    cand = date(y, m_num, day_num)
                    if cand < now_local.date():
                        cand = date(y + 1, m_num, day_num)
                    target_date = cand
                    date_matched_str = m_daym.group(0)

        # Default to today if clock time is specified but no date
        clock_res = parse_clock_time(raw)
        if target_date is None and clock_res:
            target_date = now_local.date()

        if target_date is None:
            # Could not identify any date or time
            return None

        # -------------------------------------------------------------
        # 3. TARGET CLOCK TIME IDENTIFICATION
        # -------------------------------------------------------------
        target_hour = DEFAULT_DATE_ONLY_HOUR
        target_minute = DEFAULT_DATE_ONLY_MINUTE
        time_matched_str = ""

        if clock_res:
            target_hour, target_minute, time_matched_str = clock_res
            time_precision = "minute"
        else:
            # Check for Dayparts: morning, afternoon, evening, tonight, noon, midnight
            found_daypart = False
            for part, (dh, dm) in DAYPART_HOURS.items():
                if re.search(r'\b' + part + r'\b', lower):
                    target_hour = dh
                    target_minute = dm
                    time_matched_str = part
                    found_daypart = True
                    time_precision = "approximate"
                    break

            if not found_daypart:
                # No time specified at all: date_only mode, default to 09:00
                time_precision = "date_only"
                target_hour = DEFAULT_DATE_ONLY_HOUR
                target_minute = DEFAULT_DATE_ONLY_MINUTE

        # Construct target local datetime
        target_local = datetime(
            target_date.year, target_date.month, target_date.day,
            target_hour, target_minute, 0, tzinfo=tz
        )
        target_utc = target_local.astimezone(timezone.utc)

        # -------------------------------------------------------------
        # 4. PAST TIME VALIDATION (Section 45)
        # -------------------------------------------------------------
        is_past = False
        suggested_alt = None

        if target_local <= now_local:
            # If user explicitly specified a time today that has passed
            if target_date == now_local.date() and clock_res:
                is_past = True
                tomorrow_dt = target_local + timedelta(days=1)
                suggested_alt = f"tomorrow at {tomorrow_dt.strftime('%I:%M %p').lstrip('0')}"
            elif target_local < now_local:
                is_past = True
                tomorrow_dt = target_local + timedelta(days=1)
                suggested_alt = f"tomorrow at {tomorrow_dt.strftime('%I:%M %p').lstrip('0')}"

        # -------------------------------------------------------------
        # 5. CLEAN TITLE EXTRACTION
        # -------------------------------------------------------------
        clean_title = raw
        for substr in [date_matched_str, time_matched_str, duration_match]:
            if substr:
                clean_title = re.sub(re.escape(substr), "", clean_title, flags=re.I)

        # Strip prefixes
        clean_title = re.sub(
            r'^(?:remind\s+me|create\s+a\s+task|schedule|add\s+a\s+task|set\s+a\s+reminder|task|reminder|event)\s+',
            '',
            clean_title.strip(),
            flags=re.I
        )
        # Strip common prepositions left dangling
        clean_title = re.sub(r'\b(?:at|on|for|by|to)\s*$', '', clean_title.strip(), flags=re.I)
        clean_title = re.sub(r'^(?:at|on|for|by|to)\s+', '', clean_title.strip(), flags=re.I)
        clean_title = clean_title.strip().rstrip('.?!')

        all_matched = f"{date_matched_str} {time_matched_str}".strip()

        return ParsedDateTime(
            target_dt_utc=target_utc,
            target_dt_local=target_local,
            timezone_name=user_timezone,
            time_precision=time_precision,
            duration_minutes=duration_mins,
            is_past_time=is_past,
            suggested_alternative=suggested_alt,
            matched_text=all_matched,
            clean_title=clean_title or "Task"
        )
