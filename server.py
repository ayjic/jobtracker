"""
job-tracker MCP Server
----------------------
A lightweight Model Context Protocol (MCP) server that lets Antigravity
manage your job applications using natural language, backed by SQLite.

Run directly with stdio transport:
    python server.py
"""

from __future__ import annotations

import csv
import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

# In mcp 2.x, FastMCP was renamed to MCPServer.
# This try/except keeps the server compatible with both mcp 1.x and 2.x.
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

# Store the SQLite database right next to server.py so it works regardless
# of which working directory Antigravity launches the server from.
DEFAULT_DB_PATH = Path(__file__).resolve().parent / "jobs.db"

VALID_STATUSES = ("applied", "interviewing", "offer", "rejected", "withdrawn")
ACTIVE_STATUSES = ("applied", "interviewing")

mcp = MCPServer("job-tracker")


def get_db_path() -> Path:
    """Return the active database path (supports JOB_TRACKER_DB override for tests)."""
    override = os.environ.get("JOB_TRACKER_DB")
    return Path(override) if override else DEFAULT_DB_PATH


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with Row factory and ensure the schema exists."""
    target = db_path or get_db_path()
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company TEXT NOT NULL,
            role TEXT NOT NULL,
            status TEXT NOT NULL,
            applied_date TEXT NOT NULL,
            last_contact TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.commit()
    return conn


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    """Convert a sqlite3.Row into a plain dictionary for JSON serialization."""
    return {
        "id": row["id"],
        "company": row["company"],
        "role": row["role"],
        "status": row["status"],
        "applied_date": row["applied_date"],
        "last_contact": row["last_contact"],
        "notes": row["notes"],
    }


def _validate_status(status: str) -> tuple[str | None, str | None]:
    """Normalize and validate an application status. Returns (normalized, error)."""
    if not isinstance(status, str):
        return None, f"Invalid status: must be a string from {VALID_STATUSES}."
    normalized = status.strip().lower()
    if normalized not in VALID_STATUSES:
        return None, (
            f"Invalid status '{status}'. Must be one of: {', '.join(VALID_STATUSES)}."
        )
    return normalized, None


def _validate_date(date_str: str) -> tuple[str | None, str | None]:
    """Validate YYYY-MM-DD format. Returns (normalized_date, error)."""
    if not isinstance(date_str, str):
        return None, "Invalid date: expected a string in YYYY-MM-DD format."
    cleaned = date_str.strip()
    try:
        parsed = datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError:
        return None, f"Invalid date '{date_str}'. Expected YYYY-MM-DD format."
    return parsed.isoformat(), None


def _validate_app_id(application_id: int) -> str | None:
    """Validate that application_id is a positive integer. Returns an error string or None."""
    if isinstance(application_id, bool) or not isinstance(application_id, int) or application_id <= 0:
        return "application_id must be a positive integer."
    return None


@mcp.tool()
def add_application(
    company: str,
    role: str,
    status: str = "applied",
    applied_date: str | None = None,
) -> dict[str, Any]:
    """Add a new job application to the tracker.

    Use this when the user says they applied to a job, received an interview/offer,
    or wants to record a new application (e.g. "Add an application: Siemens, Working Student").

    Args:
        company: Name of the company (e.g., "Siemens").
        role: Job title or role (e.g., "Working Student").
        status: Application status. Must be one of: applied, interviewing, offer, rejected, withdrawn. Defaults to "applied".
        applied_date: Date applied in YYYY-MM-DD format. Defaults to today's date.
    """
    if not isinstance(company, str) or not company.strip():
        return {"error": "Company name must be a non-empty string."}
    if not isinstance(role, str) or not role.strip():
        return {"error": "Role must be a non-empty string."}

    clean_status, status_err = _validate_status(status)
    if status_err:
        return {"error": status_err}

    if applied_date is None:
        clean_date = date.today().isoformat()
    else:
        clean_date, date_err = _validate_date(applied_date)
        if date_err:
            return {"error": date_err}

    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO applications (company, role, status, applied_date, last_contact, notes)
            VALUES (?, ?, ?, ?, ?, '')
            """,
            (company.strip(), role.strip(), clean_status, clean_date, clean_date),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()

    return {"application": _row_to_dict(row)}


@mcp.tool()
def list_applications(status: str | None = None) -> dict[str, Any]:
    """List job applications ordered newest first, with an optional status filter.

    Use this when the user asks to see their applications, check how many jobs
    they applied to, or filter by a specific status (e.g., "show my interviews").

    Args:
        status: Optional status filter (applied, interviewing, offer, rejected, withdrawn).
    """
    clean_status: str | None = None
    if status is not None:
        clean_status, status_err = _validate_status(status)
        if status_err:
            return {"error": status_err}

    with get_connection() as conn:
        if clean_status is not None:
            rows = conn.execute(
                """
                SELECT * FROM applications
                WHERE status = ?
                ORDER BY applied_date DESC, id DESC
                """,
                (clean_status,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM applications
                ORDER BY applied_date DESC, id DESC
                """
            ).fetchall()

    apps = [_row_to_dict(row) for row in rows]
    return {"count": len(apps), "applications": apps}


@mcp.tool()
def update_status(application_id: int, status: str) -> dict[str, Any]:
    """Update the status of an existing job application and set last_contact to today.

    Use this when an application moves forward or closes (e.g., "I got an interview
    at Siemens", "Mark application 3 as rejected", "They made me an offer").

    Args:
        application_id: Numeric ID of the application to update.
        status: New status. Must be one of: applied, interviewing, offer, rejected, withdrawn.
    """
    id_err = _validate_app_id(application_id)
    if id_err:
        return {"error": id_err}

    clean_status, status_err = _validate_status(status)
    if status_err:
        return {"error": status_err}

    today = date.today().isoformat()
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM applications WHERE id = ?", (application_id,)
        ).fetchone()
        if existing is None:
            return {"error": f"No application found with id {application_id}."}

        conn.execute(
            """
            UPDATE applications
            SET status = ?, last_contact = ?
            WHERE id = ?
            """,
            (clean_status, today, application_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (application_id,)
        ).fetchone()

    return {"application": _row_to_dict(row)}


@mcp.tool()
def stale_applications(days: int = 14) -> dict[str, Any]:
    """Find active applications with no contact in the last N days, oldest first.

    Use this whenever the user asks who they haven't followed up with, which
    applications need a nudge, or which active applications have gone quiet.
    Only checks active statuses ("applied" and "interviewing").

    Args:
        days: Minimum number of days since last_contact. Defaults to 14.
    """
    if isinstance(days, bool) or not isinstance(days, int) or days < 0:
        return {"error": "days must be a non-negative integer."}

    today = date.today()
    cutoff = (today - timedelta(days=days)).isoformat()

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM applications
            WHERE status IN ('applied', 'interviewing')
              AND last_contact <= ?
            ORDER BY last_contact ASC, id ASC
            """,
            (cutoff,),
        ).fetchall()

    results = []
    for row in rows:
        item = _row_to_dict(row)
        last_dt = date.fromisoformat(row["last_contact"])
        item["days_since_contact"] = (today - last_dt).days
        results.append(item)

    return {"days_threshold": days, "count": len(results), "applications": results}


@mcp.tool()
def log_followup(application_id: int, note: str) -> dict[str, Any]:
    """Append a dated follow-up note to an application and reset last_contact to today.

    Use this when the user says they sent a follow-up email, had a call with a
    recruiter, or wants to record an update on an existing application.

    Args:
        application_id: Numeric ID of the application.
        note: Summary of the follow-up or interaction to record.
    """
    id_err = _validate_app_id(application_id)
    if id_err:
        return {"error": id_err}
    if not isinstance(note, str) or not note.strip():
        return {"error": "note must be a non-empty string."}

    today = date.today().isoformat()
    dated_entry = f"[{today}] {note.strip()}"

    with get_connection() as conn:
        existing = conn.execute(
            "SELECT notes FROM applications WHERE id = ?", (application_id,)
        ).fetchone()
        if existing is None:
            return {"error": f"No application found with id {application_id}."}

        prev_notes = existing["notes"].strip()
        new_notes = f"{prev_notes}\n{dated_entry}" if prev_notes else dated_entry

        conn.execute(
            """
            UPDATE applications
            SET notes = ?, last_contact = ?
            WHERE id = ?
            """,
            (new_notes, today, application_id),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (application_id,)
        ).fetchone()

    return {"application": _row_to_dict(row)}


@mcp.tool()
def search_applications(query: str) -> dict[str, Any]:
    """Search job applications by company name, role, or notes (case-insensitive).

    Use this when the user asks about a specific company, keyword, or role
    (e.g., "Did I apply to Siemens?", "Find all Python roles").

    Args:
        query: Search keyword or phrase to match against company, role, or notes.
    """
    if not isinstance(query, str) or not query.strip():
        return {"error": "query must be a non-empty string."}

    pattern = f"%{query.strip()}%"
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT * FROM applications
            WHERE company LIKE ? OR role LIKE ? OR notes LIKE ?
            ORDER BY applied_date DESC, id DESC
            """,
            (pattern, pattern, pattern),
        ).fetchall()

    apps = [_row_to_dict(row) for row in rows]
    return {"query": query.strip(), "count": len(apps), "applications": apps}


@mcp.tool()
def application_stats() -> dict[str, Any]:
    """Return summary counts by status and overall response rate.

    Use this when the user asks for an overview, metrics, or progress report
    (e.g., "How is my job search going?", "Show my application stats").
    Response rate is the share of applications that reached interviewing or offer.
    """
    counts = {status: 0 for status in VALID_STATUSES}
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM applications GROUP BY status"
        ).fetchall()

    for row in rows:
        if row["status"] in counts:
            counts[row["status"]] = row["cnt"]

    total = sum(counts.values())
    active = counts["applied"] + counts["interviewing"]
    responded = counts["interviewing"] + counts["offer"]
    response_rate = round((responded / total) * 100, 1) if total > 0 else 0.0

    return {
        "total": total,
        "active": active,
        "by_status": counts,
        "response_rate_percent": response_rate,
    }


@mcp.tool()
def delete_application(application_id: int) -> dict[str, Any]:
    """Delete a job application by ID.

    Use this only when the user wants to remove a mistaken or duplicate entry
    (e.g., "Delete application 4", "Remove the duplicate Siemens entry").

    Args:
        application_id: Numeric ID of the application to delete.
    """
    id_err = _validate_app_id(application_id)
    if id_err:
        return {"error": id_err}

    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM applications WHERE id = ?", (application_id,)
        ).fetchone()
        if row is None:
            return {"error": f"No application found with id {application_id}."}

        conn.execute("DELETE FROM applications WHERE id = ?", (application_id,))
        conn.commit()

    return {"deleted": _row_to_dict(row)}


@mcp.tool()
def export_csv() -> dict[str, Any]:
    """Export all job applications to a CSV file next to server.py.

    Use this when the user asks to export, back up, or download their
    applications as a spreadsheet or CSV file.
    """
    export_path = get_db_path().resolve().parent / "applications_export.csv"
    fieldnames = ["id", "company", "role", "status", "applied_date", "last_contact", "notes"]

    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM applications ORDER BY applied_date DESC, id DESC"
        ).fetchall()

    with export_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(_row_to_dict(row))

    return {"file_path": str(export_path), "count": len(rows)}


if __name__ == "__main__":
    # Initialize the database table on first run before starting the stdio loop.
    get_connection().close()
    mcp.run(transport="stdio")
