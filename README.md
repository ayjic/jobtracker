# job-tracker MCP Server

A clean, lightweight Model Context Protocol (MCP) server in Python that lets **Antigravity** manage your job applications through natural language—backed by a local SQLite database.

![Demo GIF](docs/demo.gif) <!-- TODO: Replace with a recorded demo GIF of Antigravity using job-tracker -->

## What It Does

`job-tracker` exposes nine focused tools over MCP (`stdio` transport) so you can track applications, update statuses, log follow-up notes, search, view stats, and export to CSV:

- `add_application(company, role, status="applied", applied_date=None)` — Log a new application (defaults to today and sets `last_contact = applied_date`).
- `list_applications(status=None)` — List applications newest first, with an optional status filter (`applied`, `interviewing`, `offer`, `rejected`, `withdrawn`).
- `update_status(application_id, status)` — Update an application's status and refresh `last_contact` to today.
- `stale_applications(days=14)` — Find active (`applied` or `interviewing`) applications with no contact in the last `N` days, ordered oldest first.
- `log_followup(application_id, note)` — Append a dated note (`[YYYY-MM-DD] ...`) and reset `last_contact` to today.
- `search_applications(query)` — Case-insensitive search across company, role, and notes.
- `application_stats()` — Summary counts by status, active count, and response rate.
- `delete_application(application_id)` — Delete a mistaken or duplicate application by ID.
- `export_csv()` — Export all applications to `applications_export.csv` next to `server.py`.

## Setup in 3 Steps

1. **Run the installer** (creates `.venv`, installs `requirements.txt`, and registers `job-tracker` in `~/.gemini/config/mcp_config.json` after backing up your existing config):
   ```bash
   python install.py
   ```
2. **Reload MCP servers in Antigravity** (open **Additional Options (...) > MCP Servers** or restart Antigravity).
3. **Start chatting** using natural language!

## Example Prompts

- *"Add an application: Siemens, Working Student, applied today"*
- *"Who haven't I followed up with?"*
- *"Show me all applications I'm currently interviewing for"*
- *"Update application 1 to interviewing"*
- *"Log a follow-up on application 2: sent a thank-you email to the hiring manager"*
- *"Which active applications have had no contact in the last 7 days?"*
- *"Did I apply to Siemens?"*
- *"How is my job search going? Show my application stats"*
- *"Delete application 4"*
- *"Export my applications to CSV"*

## Design Decisions

- **Why SQLite (stdlib `sqlite3`, no ORM)?**  
  SQLite requires zero external database services, stores everything in a single portable file (`jobs.db`) right next to `server.py`, and is built into Python's standard library. For a single-user personal tracker, raw parameterized SQL is simpler, faster to reason about, and easier to maintain than an ORM.

- **Why is `stale_applications` its own tool instead of a filter on `list_applications`?**  
  An LLM chooses tools based on intent. A dedicated `stale_applications` tool encodes the exact business rule ("active statuses only, no contact in ≥ N days, oldest first") so the model doesn't have to fetch everything and do date arithmetic itself—reducing token usage, latency, and date-math errors.

- **Why do tool docstrings matter?**  
  In MCP, Antigravity reads each tool's name, type hints, and docstring to decide *when* to call it and *what* arguments to pass. Clear docstrings with concrete examples (like *"who haven't I followed up with?"*) directly improve tool-selection accuracy.

## Running Tests

```bash
.venv/Scripts/python -m pytest test_server.py -v   # Windows
.venv/bin/python -m pytest test_server.py -v       # macOS / Linux
```
