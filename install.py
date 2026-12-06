"""
install.py
----------
Stdlib-only installer for the job-tracker MCP server.
1. Creates a local .venv (if it does not exist yet).
2. Installs dependencies from requirements.txt into .venv.
3. Registers "job-tracker" in Antigravity's mcp_config.json, backing up any
   existing config file and preserving all other configured MCP servers.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
VENV_DIR = PROJECT_DIR / ".venv"
REQUIREMENTS_FILE = PROJECT_DIR / "requirements.txt"
SERVER_FILE = PROJECT_DIR / "server.py"


def get_venv_python(venv_dir: Path = VENV_DIR) -> Path:
    """Return the path to the Python executable inside .venv for the current OS."""
    if platform.system() == "Windows":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def get_antigravity_config_path() -> Path:
    """Return Antigravity's global mcp_config.json path for macOS, Windows, or Linux."""
    system = platform.system()
    home = Path.home()
    if system == "Darwin":  # macOS
        return home / ".gemini" / "config" / "mcp_config.json"
    if system == "Windows":
        return home / ".gemini" / "config" / "mcp_config.json"
    # Linux and other POSIX systems
    return home / ".gemini" / "config" / "mcp_config.json"


def create_venv(venv_dir: Path = VENV_DIR) -> Path:
    """Create a virtual environment if needed and return its Python executable."""
    venv_python = get_venv_python(venv_dir)
    if not venv_python.exists():
        print(f"Creating virtual environment at {venv_dir}...")
        subprocess.run([sys.executable, "-m", "venv", str(venv_dir)], check=True)
    else:
        print(f"Using existing virtual environment at {venv_dir}.")
    return venv_python


def install_requirements(venv_python: Path, requirements_file: Path = REQUIREMENTS_FILE) -> None:
    """Install Python dependencies into the virtual environment."""
    print(f"Installing dependencies from {requirements_file.name}...")
    subprocess.run(
        [str(venv_python), "-m", "pip", "install", "-r", str(requirements_file)],
        check=True,
    )


def register_server(
    config_path: Path,
    venv_python: Path,
    server_file: Path = SERVER_FILE,
) -> Path | None:
    """Add or update the job-tracker entry in Antigravity's mcp_config.json.

    Backs up any existing config file before writing and preserves other servers.
    Returns the backup path if a backup was created, otherwise None.
    """
    config_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Path | None = None
    data: dict = {}

    if config_path.exists():
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = config_path.with_name(f"{config_path.name}.{timestamp}.bak")
        shutil.copy2(config_path, backup_path)
        print(f"Backed up existing config to {backup_path}")

        raw_text = config_path.read_text(encoding="utf-8").strip()
        if raw_text:
            loaded = json.loads(raw_text)
            if not isinstance(loaded, dict):
                raise ValueError(f"Expected JSON object in {config_path}")
            data = loaded

    mcp_servers = data.get("mcpServers")
    if not isinstance(mcp_servers, dict):
        mcp_servers = {}

    mcp_servers["job-tracker"] = {
        "command": str(venv_python.resolve()),
        "args": [str(server_file.resolve())],
    }
    data["mcpServers"] = mcp_servers

    config_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Registered 'job-tracker' in {config_path}")
    return backup_path


def main() -> None:
    if sys.version_info < (3, 10):
        sys.exit("Python 3.10 or higher is required.")

    venv_python = create_venv()
    install_requirements(venv_python)
    config_path = get_antigravity_config_path()
    register_server(config_path, venv_python)
    print("\nSetup complete! Restart or reload MCP servers in Antigravity to use 'job-tracker'.")


if __name__ == "__main__":
    main()
