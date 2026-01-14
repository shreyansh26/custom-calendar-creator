import argparse
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, Optional


@dataclass
class CalEvent:
    summary: str
    dt_start_raw: str
    dt_start: Optional[str]
    all_day: bool
    description: str
    tzid: Optional[str]


def _unfold_lines(lines: Iterable[str]) -> list[str]:
    unfolded: list[str] = []
    for line in lines:
        if line.startswith((" ", "\t")) and unfolded:
            unfolded[-1] += line[1:].rstrip("\n")
        else:
            unfolded.append(line.rstrip("\n"))
    return unfolded


def _parse_dt(value: str) -> Optional[str]:
    value = value.strip()
    if not value:
        return None
    if len(value) == 8 and value.isdigit():
        return datetime.strptime(value, "%Y%m%d").strftime("%Y-%m-%d")
    if value.endswith("Z"):
        value = value[:-1]
    for fmt in ("%Y%m%dT%H%M%S", "%Y%m%dT%H%M"):
        try:
            return datetime.strptime(value, fmt).strftime("%Y-%m-%d %H:%M")
        except ValueError:
            continue
    return None


def parse_cal(path: str) -> list[CalEvent]:
    with open(path, "r", encoding="utf-8") as f:
        lines = _unfold_lines(f.readlines())

    events: list[CalEvent] = []
    current: dict[str, str] = {}
    in_event = False

    for line in lines:
        if line == "BEGIN:VEVENT":
            in_event = True
            current = {}
            continue
        if line == "END:VEVENT":
            if in_event:
                dt_raw = current.get("DTSTART", "")
                tzid = current.get("TZID")
                all_day = current.get("DTSTART_VALUE") == "DATE"
                events.append(
                    CalEvent(
                        summary=current.get("SUMMARY", ""),
                        dt_start_raw=dt_raw,
                        dt_start=_parse_dt(dt_raw),
                        all_day=all_day,
                        description=current.get("DESCRIPTION", ""),
                        tzid=tzid,
                    )
                )
            in_event = False
            continue

        if not in_event or ":" not in line:
            continue

        head, value = line.split(":", 1)
        parts = head.split(";")
        key = parts[0]
        params = parts[1:]

        if key == "DTSTART":
            current["DTSTART"] = value
            for p in params:
                if p.startswith("TZID="):
                    current["TZID"] = p.split("=", 1)[1]
                if p == "VALUE=DATE":
                    current["DTSTART_VALUE"] = "DATE"
        elif key == "SUMMARY":
            current["SUMMARY"] = value
        elif key == "DESCRIPTION":
            current["DESCRIPTION"] = value

    return events


def main() -> None:
    parser = argparse.ArgumentParser(description="Parse a .cal/.ics file and list events.")
    parser.add_argument("path", help="Path to .cal/.ics file")
    args = parser.parse_args()

    events = parse_cal(args.path)
    if not events:
        print("No events found.")
        return

    for ev in events:
        when = ev.dt_start or ev.dt_start_raw or "unknown"
        tz = f" {ev.tzid}" if ev.tzid else ""
        all_day = " (all-day)" if ev.all_day else ""
        print(f"- {ev.summary} | {when}{tz}{all_day}")
        if ev.description:
            print(f"  {ev.description}")


if __name__ == "__main__":
    main()
