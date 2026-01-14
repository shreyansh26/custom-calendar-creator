import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable, Optional

from dotenv import load_dotenv
from openai import OpenAI


PROMPT = """You are given a screenshot of an events/assignments list.
Extract ONLY the rows that have a NON-ZERO points value in the Score/Points column (if present).

Return JSON only (no markdown), with this shape:
{
  "year": 2026,
  "events": [
    {
      "name": "Assignment name",
      "due_date": "Feb 1",
      "due_time": "11:59pm",
      "points_possible": 5,
      "notes": ""
    }
  ]
}

Rules:
- Include a row only if the Score/Points column shows a non-zero possible points value.
- Prefer the event/assignment name as shown in the Name/Title column.
- Use the Due/Deadline column for due_date and due_time.
- due_date should be month + day as shown (e.g., "Feb 1"). If a year is visible anywhere, set "year" to it.
- due_time should be the time shown (e.g., "11:59pm"). If missing, use null.
- points_possible must be a number.
- notes can be empty string.
"""


MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "sept": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

TZ_NAME = "Asia/Kolkata"
OUTPUT_DIR = "calendar_files"


@dataclass(frozen=True)
class Event:
    name: str
    due_dt: Optional[datetime]
    all_day: bool
    points: int
    notes: str


def _load_json(text: str) -> dict[str, Any]:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise ValueError("Model output did not contain JSON.")
    return json.loads(match.group(0))


def _parse_date(due_date: str, year_hint: Optional[int]) -> tuple[int, int]:
    if not due_date:
        raise ValueError("Missing due_date.")
    tokens = due_date.strip().split()
    if len(tokens) < 2:
        raise ValueError(f"Unrecognized due_date: {due_date}")
    month = MONTHS.get(tokens[0].lower())
    if not month:
        raise ValueError(f"Unrecognized month in due_date: {due_date}")
    day = int(re.sub(r"[^0-9]", "", tokens[1]))
    if not year_hint:
        raise ValueError("Missing year for due_date.")
    return year_hint, month, day


def _parse_time(due_time: Optional[str]) -> Optional[tuple[int, int]]:
    if not due_time:
        return None
    t = due_time.strip().lower().replace(" ", "")
    match = re.match(r"^(\\d{1,2})(?::(\\d{2}))?(am|pm)$", t)
    if not match:
        return None
    hour = int(match.group(1))
    minute = int(match.group(2) or "00")
    meridiem = match.group(3)
    if meridiem == "pm" and hour != 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    return hour, minute


def _dedupe_events(events: Iterable[Event]) -> list[Event]:
    seen = set()
    out: list[Event] = []
    for ev in events:
        key = (ev.name.lower(), ev.due_dt, ev.all_day, ev.points)
        if key in seen:
            continue
        seen.add(key)
        out.append(ev)
    return out


def _events_to_ics(events: Iterable[Event]) -> str:
    now_utc = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//custom-calendar-creator//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for ev in events:
        uid = f"{hash((ev.name, ev.due_dt, ev.points))}@custom-calendar-creator"
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{uid}")
        lines.append(f"DTSTAMP:{now_utc}")
        if ev.all_day or not ev.due_dt:
            dt = ev.due_dt.strftime("%Y%m%d") if ev.due_dt else ""
            lines.append(f"DTSTART;VALUE=DATE:{dt}")
        else:
            dt = ev.due_dt.strftime("%Y%m%dT%H%M%S")
            lines.append(f"DTSTART;TZID={TZ_NAME}:{dt}")
            end = ev.due_dt + timedelta(minutes=30)
            lines.append(f"DTEND;TZID={TZ_NAME}:{end.strftime('%Y%m%dT%H%M%S')}")
        summary = ev.name.replace("\n", " ").strip()
        lines.append(f"SUMMARY:{summary}")
        if ev.notes:
            lines.append(f"DESCRIPTION:{ev.notes}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\n".join(lines) + "\n"


def _extract_events(payload: dict[str, Any], year_override: Optional[int]) -> list[Event]:
    year_hint = year_override if year_override is not None else payload.get("year")
    if year_hint is not None:
        try:
            year_hint = int(year_hint)
        except Exception:
            year_hint = year_override
    events: list[Event] = []
    for item in payload.get("events", []):
        name = str(item.get("name", "")).strip()
        if not name:
            continue
        points = int(float(item.get("points_possible", 0) or 0))
        if points <= 0:
            continue
        due_date = str(item.get("due_date", "")).strip()
        due_time = item.get("due_time")
        notes = str(item.get("notes", "")).strip()

        year, month, day = _parse_date(due_date, year_hint)
        time_parts = _parse_time(due_time)
        if time_parts:
            hour, minute = time_parts
            due_dt = datetime(year, month, day, hour, minute, tzinfo=None)
            all_day = False
        else:
            due_dt = datetime(year, month, day, 0, 0, tzinfo=None)
            all_day = True

        events.append(Event(name=name, due_dt=due_dt, all_day=all_day, points=points, notes=notes))

    return _dedupe_events(events)


def _call_openai(image_path: str, model: str) -> str:
    client = OpenAI()
    with open(image_path, "rb") as f:
        file_id = client.files.create(file=f, purpose="vision").id

    response = client.responses.create(
        model=model,
        input=[
            {
                "role": "user",
                "content": [
                    {"type": "input_text", "text": PROMPT},
                    {"type": "input_image", "file_id": file_id},
                ],
            }
        ],
        temperature=0,
    )
    return response.output_text


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Create a .cal file from a grades screenshot.")
    parser.add_argument("image", help="Path to grades screenshot image")
    parser.add_argument("--output", default="custom_calendar.cal", help="Output .cal file name or path")
    parser.add_argument("--model", default="gpt-5.2", help="OpenAI model to use")
    parser.add_argument("--year", type=int, help="Year to use if not detected in the image")
    # Timezone is fixed to IST (Asia/Kolkata).
    args = parser.parse_args()

    if not os.getenv("OPENAI_API_KEY"):
        print("Missing OPENAI_API_KEY in environment.", file=sys.stderr)
        sys.exit(1)

    raw = _call_openai(args.image, args.model)
    payload = _load_json(raw)
    events = _extract_events(payload, args.year)
    if not events:
        print("No events extracted. Check the image or prompt output.", file=sys.stderr)
        sys.exit(1)

    output_path = args.output
    if not os.path.isabs(output_path) and os.path.dirname(output_path) == "":
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        output_path = os.path.join(OUTPUT_DIR, output_path)

    ics = _events_to_ics(events)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(ics)

    print(f"Wrote {len(events)} events to {output_path}")
    for ev in events:
        when = ev.due_dt.strftime("%Y-%m-%d %H:%M") if ev.due_dt else "unknown"
        print(f"- {ev.name} | {when} | {ev.points} pts")


if __name__ == "__main__":
    main()
