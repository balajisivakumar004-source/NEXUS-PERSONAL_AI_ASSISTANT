"""
NEXUS Recurrence Engine
Standard iCalendar RRULE parser, generator, and occurrence calculator.
Supports Daily, Weekdays, Weekly, Monthly, Yearly, multi-day, intervals,
month-end clamping, and leap years.
"""

from __future__ import annotations
import calendar
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Set, Tuple


# Mapping of iCalendar day abbreviations to weekday indices (Monday=0 ... Sunday=6)
DAY_MAP = {
    "MO": 0,
    "TU": 1,
    "WE": 2,
    "TH": 3,
    "FR": 4,
    "SA": 5,
    "SU": 6,
}
REV_DAY_MAP = {v: k for k, v in DAY_MAP.items()}


def parse_rrule_string(rrule_str: str) -> Dict[str, Any]:
    """
    Parses an iCalendar RRULE string into component dictionary.
    Example: 'FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE'
    """
    if not rrule_str:
        return {}
    clean = rrule_str.strip()
    if clean.upper().startswith("RRULE:"):
        clean = clean[6:].strip()

    parts = clean.split(";")
    result: Dict[str, Any] = {
        "interval": 1,
        "by_day": [],
        "by_month_day": None,
        "count": None,
        "until": None,
    }

    for part in parts:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip().upper()
        v = v.strip().upper()

        if k == "FREQ":
            result["freq"] = v
        elif k == "INTERVAL":
            try:
                result["interval"] = max(1, int(v))
            except ValueError:
                result["interval"] = 1
        elif k == "BYDAY":
            days = [d.strip() for d in v.split(",") if d.strip() in DAY_MAP]
            result["by_day"] = days
        elif k == "BYMONTHDAY":
            try:
                result["by_month_day"] = int(v)
            except ValueError:
                pass
        elif k == "COUNT":
            try:
                result["count"] = int(v)
            except ValueError:
                pass
        elif k == "UNTIL":
            result["until"] = v

    return result


def natural_to_rrule(text: str) -> Optional[str]:
    """
    Translates common natural language recurrence phrases to standard iCalendar RRULE.
    """
    if not text:
        return None
    lower = text.lower().strip()

    # Weekdays: Mon-Fri
    if any(p in lower for p in ["every weekday", "weekdays", "on weekdays"]):
        return "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"

    # Multi-weekday patterns, e.g. "every monday and wednesday", "every mon, wed, fri"
    multi_days = []
    weekday_names = [
        ("monday", "MO"), ("mon", "MO"),
        ("tuesday", "TU"), ("tue", "TU"),
        ("wednesday", "WE"), ("wed", "WE"),
        ("thursday", "TH"), ("thu", "TH"),
        ("friday", "FR"), ("fri", "FR"),
        ("saturday", "SA"), ("sat", "SA"),
        ("sunday", "SU"), ("sun", "SU"),
    ]
    # Check if "every X and Y" or "every X, Y"
    if "every" in lower:
        after_every = lower[lower.find("every"):]
        seen_days = set()
        for name, code in weekday_names:
            if re.search(r'\b' + name + r'\b', after_every):
                if code not in seen_days:
                    seen_days.add(code)
                    multi_days.append(code)
        if len(multi_days) > 1:
            return f"FREQ=WEEKLY;BYDAY={','.join(multi_days)}"
        if len(multi_days) == 1:
            # Check for intervals, e.g. "every 2 weeks on monday"
            m_int = re.search(r'every\s+(\d+)\s+weeks?', lower)
            if m_int:
                return f"FREQ=WEEKLY;INTERVAL={m_int.group(1)};BYDAY={multi_days[0]}"
            return f"FREQ=WEEKLY;BYDAY={multi_days[0]}"

    # Specific single day: "every monday"
    single_match = re.search(r'\bevery\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b', lower)
    if single_match:
        day_code = DAY_MAP[single_match.group(1)[:2].upper()]
        return f"FREQ=WEEKLY;BYDAY={REV_DAY_MAP[day_code]}"

    # Interval weeks: "every 2 weeks", "biweekly"
    if "biweekly" in lower or "every other week" in lower:
        return "FREQ=WEEKLY;INTERVAL=2"
    m_weeks = re.search(r'every\s+(\d+)\s+weeks?', lower)
    if m_weeks:
        return f"FREQ=WEEKLY;INTERVAL={m_weeks.group(1)}"

    # Daily: "daily", "every day"
    if any(p in lower for p in ["daily", "every day", "each day", "every single day"]):
        return "FREQ=DAILY"

    # Monthly: "monthly", "every month", "every month on the 31st"
    m_monthday = re.search(r'every\s+month\s+on\s+the\s+(\d+)(?:st|nd|rd|th)?', lower)
    if m_monthday:
        return f"FREQ=MONTHLY;BYMONTHDAY={m_monthday.group(1)}"
    if any(p in lower for p in ["monthly", "every month"]):
        return "FREQ=MONTHLY"

    # Yearly: "yearly", "annually", "every year"
    if any(p in lower for p in ["yearly", "annually", "every year"]):
        return "FREQ=YEARLY"

    # Already valid RRULE
    if "FREQ=" in text.upper():
        return text.strip()

    return None


def _days_in_month(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def compute_next_occurrence(
    rrule_str: str,
    base_dt: datetime,
    after_dt: Optional[datetime] = None
) -> Optional[datetime]:
    """
    Given an RRULE string and base start datetime, computes the next occurrence
    strictly greater than after_dt (or base_dt if after_dt is None).
    Preserves timezone information and original clock time (hour, minute, second).
    """
    if not rrule_str:
        return None

    rule = parse_rrule_string(rrule_str)
    freq = rule.get("freq")
    if not freq:
        return None

    interval = rule.get("interval", 1)
    by_day = rule.get("by_day", [])
    by_month_day = rule.get("by_month_day")

    reference_dt = after_dt if after_dt is not None else base_dt
    tz = base_dt.tzinfo or timezone.utc

    # Make sure reference_dt has same tz
    if reference_dt.tzinfo is None:
        reference_dt = reference_dt.replace(tzinfo=tz)
    else:
        reference_dt = reference_dt.astimezone(tz)

    target_hour = base_dt.hour
    target_minute = base_dt.minute
    target_second = base_dt.second

    if freq == "DAILY":
        candidate = reference_dt.date()
        # candidate datetime with target time
        cand_dt = datetime(candidate.year, candidate.month, candidate.day,
                           target_hour, target_minute, target_second, tzinfo=tz)
        if cand_dt <= reference_dt:
            candidate += timedelta(days=interval)
            cand_dt = datetime(candidate.year, candidate.month, candidate.day,
                               target_hour, target_minute, target_second, tzinfo=tz)
        return cand_dt

    elif freq == "WEEKLY":
        # Target weekdays
        if by_day:
            target_weekdays = sorted([DAY_MAP[d] for d in by_day if d in DAY_MAP])
        else:
            target_weekdays = [base_dt.weekday()]

        current_date = reference_dt.date()
        # Check next 365 days
        for day_offset in range(0, 365):
            candidate_date = current_date + timedelta(days=day_offset)
            if candidate_date.weekday() in target_weekdays:
                # Check interval if interval > 1
                if interval > 1:
                    weeks_diff = (candidate_date - base_dt.date()).days // 7
                    if weeks_diff % interval != 0:
                        continue

                cand_dt = datetime(candidate_date.year, candidate_date.month, candidate_date.day,
                                   target_hour, target_minute, target_second, tzinfo=tz)
                if cand_dt > reference_dt:
                    return cand_dt

        # Fallback 1 year out
        return datetime(current_date.year + 1, current_date.month, current_date.day,
                        target_hour, target_minute, target_second, tzinfo=tz)

    elif freq == "MONTHLY":
        target_day = by_month_day if by_month_day is not None else base_dt.day
        year = reference_dt.year
        month = reference_dt.month

        for step in range(0, 120):  # Search up to 10 years
            cur_month = (month - 1 + step * interval) % 12 + 1
            cur_year = year + (month - 1 + step * interval) // 12

            max_days = _days_in_month(cur_year, cur_month)
            # Clamp to month-end if target_day exceeds month days (e.g. 31 in April -> 30)
            actual_day = min(target_day, max_days)

            cand_dt = datetime(cur_year, cur_month, actual_day,
                               target_hour, target_minute, target_second, tzinfo=tz)
            if cand_dt > reference_dt:
                return cand_dt

    elif freq == "YEARLY":
        year = reference_dt.year
        for step in range(0, 50):
            cur_year = year + step * interval
            # Leap year safety for Feb 29
            target_month = base_dt.month
            target_day = base_dt.day
            if target_month == 2 and target_day == 29:
                if not calendar.isleap(cur_year):
                    target_day = 28

            cand_dt = datetime(cur_year, target_month, target_day,
                               target_hour, target_minute, target_second, tzinfo=tz)
            if cand_dt > reference_dt:
                return cand_dt

    return None
