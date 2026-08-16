"""Daily leaderboard storage.

Primary backend: a Google Sheet (survives Streamlit Cloud restarts).
Fallback: local JSON files under leaderboard_data/ (used automatically when
Google Sheets credentials are not configured - handy for local development).

Sheet layout (worksheet "leaderboard"): date | name | steps | updated_at
One row per (date, name); resubmissions overwrite the existing row.
"""

import json
import os
from datetime import datetime, date as date_type

DATA_DIR = "leaderboard_data"
WORKSHEET_NAME = "leaderboard"
HEADER = ["date", "name", "steps", "updated_at"]


def _get_worksheet(secrets):
    """Return the gspread worksheet, or None if Sheets isn't configured."""
    if "gcp_service_account" not in secrets or "SHEET_URL" not in secrets:
        return None

    import gspread
    from google.oauth2.service_account import Credentials

    creds = Credentials.from_service_account_info(
        dict(secrets["gcp_service_account"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets"],
    )
    spreadsheet = gspread.authorize(creds).open_by_url(secrets["SHEET_URL"])
    try:
        ws = spreadsheet.worksheet(WORKSHEET_NAME)
    except gspread.WorksheetNotFound:
        ws = spreadsheet.add_worksheet(title=WORKSHEET_NAME, rows=1000, cols=4)
        ws.append_row(HEADER)
    return ws


def _sheet_load(ws, day: str) -> dict[str, int]:
    scores = {}
    for row in ws.get_all_records():
        if str(row.get("date")) == day:
            try:
                scores[str(row["name"])] = int(row["steps"])
            except (KeyError, ValueError, TypeError):
                continue
    return scores


def _sheet_load_all(ws) -> dict[str, dict[str, int]]:
    all_scores: dict[str, dict[str, int]] = {}
    for row in ws.get_all_records():
        try:
            day, name, steps = str(row["date"]), str(row["name"]), int(row["steps"])
        except (KeyError, ValueError, TypeError):
            continue
        all_scores.setdefault(day, {})[name] = steps
    return all_scores


def _sheet_save(ws, day: str, name: str, steps: int) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # Upsert: update the existing (date, name) row if present, else append.
    for i, row in enumerate(ws.get_all_records(), start=2):  # row 1 = header
        if str(row.get("date")) == day and str(row.get("name")) == name:
            ws.update(f"C{i}:D{i}", [[steps, now]])
            return
    ws.append_row([day, name, steps, now])


def _json_path(day: str) -> str:
    return os.path.join(DATA_DIR, f"{day}.json")


def _json_load(day: str) -> dict[str, int]:
    path = _json_path(day)
    if not os.path.exists(path):
        return {}
    try:
        with open(path) as f:
            data = json.load(f)
        return {str(k): int(v) for k, v in data.items()}
    except (json.JSONDecodeError, ValueError, OSError):
        return {}


def _json_save(day: str, name: str, steps: int) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    scores = _json_load(day)
    scores[name] = steps
    with open(_json_path(day), "w") as f:
        json.dump(scores, f, indent=2)


def _json_load_all() -> dict[str, dict[str, int]]:
    all_scores: dict[str, dict[str, int]] = {}
    if not os.path.isdir(DATA_DIR):
        return all_scores
    for fname in os.listdir(DATA_DIR):
        if fname.endswith(".json"):
            day = fname[:-5]
            scores = _json_load(day)
            if scores:
                all_scores[day] = scores
    return all_scores


def _normalize_day(day) -> str:
    if isinstance(day, (date_type, datetime)):
        return day.strftime("%Y-%m-%d")
    return str(day)


def using_google_sheets(secrets) -> bool:
    return "gcp_service_account" in secrets and "SHEET_URL" in secrets


def load_scores(day, secrets) -> dict[str, int]:
    """Return {name: steps} for the given date."""
    day = _normalize_day(day)
    ws = _get_worksheet(secrets)
    return _sheet_load(ws, day) if ws is not None else _json_load(day)


def save_score(day, name: str, steps: int, secrets) -> None:
    """Save (or overwrite) a person's steps for the given date."""
    day = _normalize_day(day)
    ws = _get_worksheet(secrets)
    if ws is not None:
        _sheet_save(ws, day, name, steps)
    else:
        _json_save(day, name, steps)


def _sheet_delete_day(ws, day: str) -> None:
    # Collect matching row numbers, then delete bottom-up so indices stay valid.
    rows = [i for i, row in enumerate(ws.get_all_records(), start=2)
            if str(row.get("date")) == day]
    for i in reversed(rows):
        ws.delete_rows(i)


def _sheet_delete_all(ws) -> None:
    ws.clear()
    ws.append_row(HEADER)


def _json_delete_day(day: str) -> None:
    path = _json_path(day)
    if os.path.exists(path):
        os.remove(path)


def _json_delete_all() -> None:
    if not os.path.isdir(DATA_DIR):
        return
    for fname in os.listdir(DATA_DIR):
        if fname.endswith(".json"):
            os.remove(os.path.join(DATA_DIR, fname))


def delete_day(day, secrets) -> None:
    """Remove every submission for one date."""
    day = _normalize_day(day)
    ws = _get_worksheet(secrets)
    if ws is not None:
        _sheet_delete_day(ws, day)
    else:
        _json_delete_day(day)


def delete_all(secrets) -> None:
    """Remove ALL submissions (full competition reset)."""
    ws = _get_worksheet(secrets)
    if ws is not None:
        _sheet_delete_all(ws)
    else:
        _json_delete_all()


def load_all_scores(secrets) -> dict[str, dict[str, int]]:
    """Return every submission: {date: {name: steps}}."""
    ws = _get_worksheet(secrets)
    return _sheet_load_all(ws) if ws is not None else _json_load_all()


def aggregate(all_scores: dict[str, dict[str, int]], days: set[str] | None = None) -> dict[str, dict]:
    """Sum steps per person across the given days (or all days if None).

    Returns {name: {"steps": total, "days": days_logged}}.
    """
    totals: dict[str, dict] = {}
    for day, scores in all_scores.items():
        if days is not None and day not in days:
            continue
        for name, steps in scores.items():
            entry = totals.setdefault(name, {"steps": 0, "days": 0})
            entry["steps"] += steps
            entry["days"] += 1
    return totals


def ranked(scores: dict[str, int]) -> list[tuple[int, str, int]]:
    """[(rank, name, steps), ...] sorted by steps descending. Ties share a rank."""
    ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    result = []
    prev_steps, prev_rank = None, 0
    for i, (name, steps) in enumerate(ordered, start=1):
        rank = prev_rank if steps == prev_steps else i
        result.append((rank, name, steps))
        prev_steps, prev_rank = steps, rank
    return result
