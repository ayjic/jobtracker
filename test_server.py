"""
Unit tests for job-tracker MCP server and installer config logic.
Uses a temporary SQLite database so the real database is never modified.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

import install
import server


@pytest.fixture(autouse=True)
def temp_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point JOB_TRACKER_DB to a fresh temporary SQLite file for every test."""
    db_file = tmp_path / "test_jobs.db"
    monkeypatch.setenv("JOB_TRACKER_DB", str(db_file))
    return db_file


def test_add_application_defaults_to_today() -> None:
    today = date.today().isoformat()
    result = server.add_application("Siemens", "Working Student")

    assert "error" not in result
    app = result["application"]
    assert app["id"] == 1
    assert app["company"] == "Siemens"
    assert app["role"] == "Working Student"
    assert app["status"] == "applied"
    assert app["applied_date"] == today
    assert app["last_contact"] == today
    assert app["notes"] == ""


def test_add_application_custom_date_and_status() -> None:
    result = server.add_application(
        company="Bosch",
        role="Backend Intern",
        status="INTERVIEWING",
        applied_date="2026-11-01",
    )

    assert "error" not in result
    app = result["application"]
    assert app["status"] == "interviewing"
    assert app["applied_date"] == "2026-11-01"
    assert app["last_contact"] == "2026-11-01"


@pytest.mark.parametrize(
    ("company", "role", "status", "applied_date"),
    [
        ("", "Intern", "applied", None),
        ("   ", "Intern", "applied", None),
        ("Siemens", "", "applied", None),
        ("Siemens", "Intern", "ghosted", None),
        ("Siemens", "Intern", "applied", "12-06-2026"),
        ("Siemens", "Intern", "applied", "not-a-date"),
    ],
)
def test_add_application_bad_input_returns_error(
    company: str,
    role: str,
    status: str,
    applied_date: str | None,
) -> None:
    result = server.add_application(company, role, status=status, applied_date=applied_date)
    assert "error" in result


def test_list_applications_newest_first_and_filtered() -> None:
    server.add_application("OldCo", "Intern", status="applied", applied_date="2026-10-01")
    server.add_application("NewCo", "Engineer", status="interviewing", applied_date="2026-11-15")
    server.add_application("MidCo", "Analyst", status="applied", applied_date="2026-11-01")

    all_apps = server.list_applications()
    assert all_apps["count"] == 3
    assert [a["company"] for a in all_apps["applications"]] == ["NewCo", "MidCo", "OldCo"]

    applied_only = server.list_applications(status="applied")
    assert applied_only["count"] == 2
    assert [a["company"] for a in applied_only["applications"]] == ["MidCo", "OldCo"]

    bad_filter = server.list_applications(status="invalid")
    assert "error" in bad_filter


def test_update_status_updates_last_contact() -> None:
    created = server.add_application("SAP", "Working Student", applied_date="2026-10-01")
    app_id = created["application"]["id"]

    updated = server.update_status(app_id, "offer")
    assert "error" not in updated
    assert updated["application"]["status"] == "offer"
    assert updated["application"]["last_contact"] == date.today().isoformat()


def test_update_status_errors() -> None:
    assert "error" in server.update_status(999, "interviewing")
    assert "error" in server.update_status(0, "interviewing")
    assert "error" in server.update_status(1, "unknown_status")


def test_stale_applications_logic() -> None:
    today = date.today()
    d20 = (today - timedelta(days=20)).isoformat()
    d14 = (today - timedelta(days=14)).isoformat()
    d5 = (today - timedelta(days=5)).isoformat()

    # Should appear (active + >= 14 days old), oldest first
    server.add_application("VeryOldCo", "Dev", status="applied", applied_date=d20)
    server.add_application("BoundaryCo", "QA", status="interviewing", applied_date=d14)
    # Should NOT appear: too recent
    server.add_application("RecentCo", "Dev", status="applied", applied_date=d5)
    # Should NOT appear: inactive statuses even if old
    server.add_application("RejectedCo", "Dev", status="rejected", applied_date=d20)
    server.add_application("OfferCo", "Dev", status="offer", applied_date=d20)
    server.add_application("WithdrawnCo", "Dev", status="withdrawn", applied_date=d20)

    stale = server.stale_applications(days=14)
    assert "error" not in stale
    assert stale["count"] == 2
    assert [a["company"] for a in stale["applications"]] == ["VeryOldCo", "BoundaryCo"]
    assert stale["applications"][0]["days_since_contact"] == 20
    assert stale["applications"][1]["days_since_contact"] == 14

    assert "error" in server.stale_applications(days=-1)


def test_log_followup_appends_dated_note_and_resets_last_contact() -> None:
    old_date = (date.today() - timedelta(days=20)).isoformat()
    created = server.add_application("BMW", "ML Intern", applied_date=old_date)
    app_id = created["application"]["id"]

    # Initially stale
    assert server.stale_applications(14)["count"] == 1

    first = server.log_followup(app_id, "Sent follow-up email to recruiter")
    assert "error" not in first
    today = date.today().isoformat()
    assert first["application"]["last_contact"] == today
    assert f"[{today}] Sent follow-up email to recruiter" in first["application"]["notes"]

    # No longer stale after follow-up
    assert server.stale_applications(14)["count"] == 0

    second = server.log_followup(app_id, "Scheduled phone screen")
    notes_lines = second["application"]["notes"].splitlines()
    assert len(notes_lines) == 2
    assert notes_lines[1] == f"[{today}] Scheduled phone screen"


def test_log_followup_errors() -> None:
    assert "error" in server.log_followup(999, "Hello")
    created = server.add_application("Audi", "Intern")
    assert "error" in server.log_followup(created["application"]["id"], "   ")


def test_search_applications() -> None:
    a1 = server.add_application("Siemens", "Working Student")["application"]["id"]
    server.add_application("Bosch", "Python Developer")
    server.log_followup(a1, "Spoke with Munich recruiter")

    by_company = server.search_applications("siemens")
    assert by_company["count"] == 1
    assert by_company["applications"][0]["company"] == "Siemens"

    by_role = server.search_applications("python")
    assert by_role["count"] == 1
    assert by_role["applications"][0]["company"] == "Bosch"

    by_note = server.search_applications("Munich")
    assert by_note["count"] == 1
    assert by_note["applications"][0]["id"] == a1

    assert "error" in server.search_applications("   ")


def test_application_stats() -> None:
    empty = server.application_stats()
    assert empty["total"] == 0
    assert empty["active"] == 0
    assert empty["response_rate_percent"] == 0.0

    server.add_application("Siemens", "Working Student", status="applied")
    server.add_application("Bosch", "Intern", status="interviewing")
    server.add_application("SAP", "Developer", status="offer")
    server.add_application("Allianz", "Analyst", status="rejected")

    stats = server.application_stats()
    assert stats["total"] == 4
    assert stats["active"] == 2
    assert stats["by_status"]["offer"] == 1
    assert stats["by_status"]["rejected"] == 1
    assert stats["response_rate_percent"] == 50.0


def test_delete_application() -> None:
    created = server.add_application("DuplicateCo", "Intern")["application"]
    app_id = created["id"]

    deleted = server.delete_application(app_id)
    assert "error" not in deleted
    assert deleted["deleted"]["company"] == "DuplicateCo"
    assert server.list_applications()["count"] == 0

    assert "error" in server.delete_application(app_id)
    assert "error" in server.delete_application(0)


def test_export_csv(tmp_path: Path) -> None:
    server.add_application("Siemens", "Working Student")
    server.add_application("Bosch", "Intern", status="interviewing")

    result = server.export_csv()
    assert "error" not in result
    assert result["count"] == 2
    csv_path = Path(result["file_path"])
    assert csv_path.exists()
    assert csv_path.parent == tmp_path
    lines = csv_path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "id,company,role,status,applied_date,last_contact,notes"
    assert len(lines) == 3


def test_install_preserves_other_servers_and_creates_backup(tmp_path: Path) -> None:
    config_file = tmp_path / "mcp_config.json"
    existing_data = {
        "mcpServers": {
            "other-server": {
                "command": "node",
                "args": ["index.js"],
            }
        }
    }
    config_file.write_text(json.dumps(existing_data), encoding="utf-8")

    fake_python = tmp_path / "python"
    fake_server = tmp_path / "server.py"
    backup = install.register_server(config_file, fake_python, fake_server)

    assert backup is not None and backup.exists()
    updated = json.loads(config_file.read_text(encoding="utf-8"))
    assert "other-server" in updated["mcpServers"]
    assert "job-tracker" in updated["mcpServers"]
    assert updated["mcpServers"]["job-tracker"]["command"] == str(fake_python.resolve())
    assert updated["mcpServers"]["job-tracker"]["args"] == [str(fake_server.resolve())]
