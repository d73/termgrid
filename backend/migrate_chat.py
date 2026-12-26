"""One-time channel split of the bundled DTU room. Run with both teams offline."""

import json
from pathlib import Path
import shutil
import tempfile

from backend.chat_profile import initialize
from backend.jsonc import Document
from backend.team_store import TeamStore
from backend.paths import INSTALL_ROOT


TEAMS = {"X-Men": ["dtu", "decoflow"],
         "Social media team": ["social-media", "sm-website", "sm-youtube"]}


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def migrate(root, team, channels):
    folder = TeamStore(root).profile_folder(team)
    layout = Document(folder / "start.jsonc").object_value()
    members = {pane["name"].casefold() for space in layout["workspaces"] for pane in space.get("panes", [])}
    chat = root.parent / "aiChat"
    source = chat / "data"
    target = folder.parent / "aiChat"
    if target.exists():
        raise FileExistsError(f"Refusing to overwrite {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        home = Path(temp) / "aiChat"
        initialize(home, chat)
        data = home / "data"
        settings = json.loads((chat / "config/settings.json").read_bytes())
        settings["channels"] = ["general", "system", *channels]
        settings["archived_channels"] = []
        settings["work_folder"] = {k: v for k, v in settings["work_folder"].items() if k in channels}
        for key in ("agent_pill_order_names", "agent_colors"):
            settings[key] = {k: v for k, v in settings[key].items()
                             if (v if key == "agent_pill_order_names" else k).casefold() in members}
        settings["agent_pill_order"] = [k for k in settings["agent_pill_order"]
                                        if k in settings["agent_pill_order_names"] or k.casefold() in members]
        save(home / "config/settings.json", settings)
        registry = json.loads((source / "registry.json").read_bytes())
        profiles = {provider: {slot: row for slot, row in slots.items() if row["name"].casefold() in members}
                    for provider, slots in registry["profiles"].items()}
        save(data / "registry.json", dict(instances={}, reclaimable={}, profiles=profiles))
        jobs = [job for job in json.loads((source / "jobs.json").read_bytes()) if job["channel"] in channels]
        save(data / "jobs.json", jobs)
        messages = [line for line in (source / "messages.jsonl").read_bytes().splitlines()
                    if line and json.loads(line)["channel"] in channels]
        (data / "messages.jsonl").write_bytes(b"".join(line + b"\n" for line in messages))
        for name in ("jobs.json.next-id", "messages.jsonl.next-id", "rules.json"):
            shutil.copyfile(source / name, data / name)
        if not (root.parent / "themes/pre-installed").is_dir() and (source / "theme-packs").exists():
            shutil.copytree(source / "theme-packs", data / "theme-packs")
        records = (data / "jobs.json").read_bytes() + (data / "messages.jsonl").read_bytes()
        for upload in (source / "uploads").iterdir():
            if upload.is_file() and upload.name.encode() in records:
                shutil.copyfile(upload, data / "uploads" / upload.name)
        home.rename(target)
        print(team, target, len(jobs), "jobs,", len(messages), "messages")


if __name__ == "__main__":
    for name, channels in TEAMS.items():
        migrate(INSTALL_ROOT, name, channels)
