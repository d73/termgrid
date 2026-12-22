"""Provision independent aiChat installations for managed DTU profiles."""

from pathlib import Path
import shutil
import tempfile

from backend.paths import managed_team, profile_data_dir, team_folder


def initialize(home, chat):
    (home / "config").mkdir(parents=True)
    (home / "data/uploads").mkdir(parents=True)
    (home / "logs").mkdir()
    shutil.copyfile(chat / "config/config.toml", home / "config/config.toml")
    (home / "config/settings.json").write_bytes(b"{}")


def provision(root, parent):
    home = parent / "aiChat"
    if not home.exists():
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as staging:
            candidate = Path(staging) / "aiChat"
            initialize(candidate, root.parent / "aiChat")
            try:
                candidate.rename(home)
            except FileExistsError:
                pass  # Another picker finished provisioning first.
    return home


def chat_environment(root, profile):
    team = managed_team(root, profile.resolve())
    if not team:
        raise ValueError("Select a managed DTU team profile")
    from backend.layout_config import load_layout_identity

    _, profile_id = load_layout_identity(profile)
    identity = profile_data_dir(root, profile_id).name
    parent = team_folder(root, team, identity)
    if profile.resolve().parent != parent:
        raise ValueError("The team folder and launch profile have different IDs")
    home = provision(root, parent.parent)
    return {
        "DTU_CHAT_ID": identity, "DTU_CHAT_TEAM": team, "DTU_CHAT_HOME": str(home),
        "AICHAT_DATA_DIR": str(home / "data"),
        "AICHAT_UPLOAD_DIR": str(home / "data/uploads"),
    }
