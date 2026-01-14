# Screenshot to Calendar (.cal) Utility

Turn a screenshot that contains an event/assignment list into a `.cal` file you can import into your calendar.
This uses an OpenAI vision model to read the screenshot, extract events, and generate calendar entries.

## Requirements
- Python 3.11+
- `uv`
- An OpenAI API key (set in `.env` as `OPENAI_API_KEY=...`)

## Setup
```bash
uv sync
```
Create a `.env` file in the project root:
```
OPENAI_API_KEY=your_api_key_here
```

## Usage
```bash
uv run python create_cal.py /path/to/screenshot.png --output events.cal --year 2026
```

## Parse a .cal file
```bash
uv run python cal_parser.py /path/to/events.cal
```

### What it expects from the screenshot
- A clear list/table of events with a **name/title** and **due date/time**.
- If a **Points/Score** column is present, it will only include rows with **non-zero** points.

### Output
- Writes `calendar_files/custom_calendar.cal` by default.
- Prints the list of events it created.

## Notes
- Timezone is fixed to **IST (Asia/Kolkata)**.
- If a time can’t be read, the event is created as an all‑day entry on that date.
- If your screenshot layout is unusual, you may need to re-run or adjust the prompt in `create_cal.py`.

## Example
```bash
uv run python create_cal.py data/screenshot.png --output my_events.cal --year 2026
```
