"""Provider conventions shared by team authoring, import and launch."""

import os
import shutil
from dataclasses import dataclass


def _setting(options, flag):
    values = []
    for i, arg in enumerate(options):
        if arg == flag:
            if i + 1 == len(options):
                raise ValueError(f"Missing value for {flag}")
            values.append(options[i + 1])
        elif arg.startswith(flag + "="):
            values.append(arg.split("=", 1)[1])
    return values


@dataclass(frozen=True)
class AIProvider:
    cli: str
    wrapper: str
    destination: str
    efforts: tuple[str, ...]
    bin_dir: str = ""
    stock_templates: tuple[str, ...] = ()

    def executable(self, *, exe_only=False):
        search = os.pathsep.join(filter(None, (os.path.expandvars(self.bin_dir), os.getenv("PATH"))))
        suffix = ".exe" if exe_only and os.name == "nt" else ""
        return shutil.which(self.cli + suffix, path=search)

    def effort_arguments(self, value):
        return ["--effort", value]

    def effort_values(self, options):
        return _setting(options, "--effort")

    def recipe(self, agent, template=None):
        stock = template in self.stock_templates
        result = {"template_type": template if stock else self.wrapper + "_wrapper"}
        if self.bin_dir:
            result["pathPrepend"] = [self.bin_dir]
        args = []
        if "model" in agent:
            args.extend(["--model", agent["model"]])
        if agent.get("effort"):
            args.extend(self.effort_arguments(agent["effort"]))
        if args:
            result["argsAppend"] = args if stock else ["--", *args]
        return result

    def import_settings(self, pane, template):
        command = pane["command"]
        args = command[command.index("--") + 1:] if "--" in command else []
        if template in self.stock_templates:
            args = args[4:]  # The layout round trip verifies stock flags and scratch directory.
        settings = {"ai": self.cli}
        if len(args) % 2:
            raise ValueError(f"{pane['title']}: incomplete argsAppend.")
        for i in range(0, len(args), 2):
            flag, value = args[i:i + 2]
            if flag == "--model":
                settings["model"] = value
            elif ((efforts := self.effort_values([flag, value]))
                  and self.effort_arguments(efforts[0]) == [flag, value]):
                settings["effort"] = efforts[0]
            else:
                raise ValueError(f"{pane['title']}: unsupported argsAppend flag {flag!r}.")
        return settings

    def display_settings(self, command):
        options = command[command.index("--") + 1:] if "--" in command else []
        models = _setting(options, "--model")
        efforts = self.effort_values(options)
        return {"model": models[-1] if models else "Default model",
                "effort": efforts[-1] if efforts else "Default effort"}

    def validate_options(self, member, agent, options):
        # Unlike import, a live layout can also contain unrelated CLI options.
        for key, values in (("model", _setting(options, "--model")), ("effort", self.effort_values(options))):
            if values != ([agent[key]] if key in agent else []):
                raise ValueError(f"Stale {key} for {member!r}. Regenerate the launch profile.")


class CodexProvider(AIProvider):
    def effort_arguments(self, value):
        return ["--config", f'model_reasoning_effort="{value}"']

    def effort_values(self, options):
        return [arg.split("=", 1)[1].strip('"') for arg in _setting(options, "--config")
                if arg.startswith("model_reasoning_effort=")]


PROVIDERS = {provider.cli: provider for provider in (
    AIProvider("claude", "claude", "CLAUDE.md", ("low", "medium", "high", "max"), "${USERPROFILE}/.local/bin"),
    CodexProvider("codex", "codex", "AGENTS.md", ("low", "medium", "high", "xhigh"),
                  stock_templates=("codex_leader", "codex_worker")),
    AIProvider("agy", "antigravity", "GEMINI.md", (), "${LOCALAPPDATA}/agy/bin"),
)}
TEMPLATES = {kind: provider for provider in PROVIDERS.values()
             for kind in (provider.wrapper + "_wrapper", *provider.stock_templates)}
EFFORTS = {key: provider.efforts for key, provider in PROVIDERS.items()}
