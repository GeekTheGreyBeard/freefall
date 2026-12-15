"""What Freefall tells people it sends, and to whom.

The wording matches the macOS disclosure (app/Sources/FreefallCore/Disclosure.swift)
with "this computer" in place of "this Mac".
"""

from __future__ import annotations

PROVIDERS = (
    {
        "name": "OpenRouter",
        "vendor": "openrouter",
        "key": "OPENROUTER_API_KEY",
        "model": "google/gemini-3.1-flash-lite",
        "hint": "One key for many models: openrouter.ai/keys",
    },
    {
        "name": "OpenAI",
        "vendor": "openai",
        "key": "OPENAI_API_KEY",
        "model": "gpt-6-luna",
        "hint": "platform.openai.com/api-keys",
    },
    {
        "name": "Anthropic",
        "vendor": "anthropic",
        "key": "ANTHROPIC_API_KEY",
        "model": "claude-haiku-5-5",
        "hint": "console.anthropic.com/settings/keys",
    },
    {
        "name": "Gemini",
        "vendor": "gemini",
        "key": "GEMINI_API_KEY",
        "model": "gemini-3.1-flash-lite",
        "hint": "aistudio.google.com/apikey",
    },
    {
        "name": "Local",
        "vendor": "ollama",
        "key": None,
        "model": "qwen2.5vl:7b",
        "hint": "Runs on this computer with Ollama, no key needed",
    },
    {
        "name": "ChatGPT plan",
        "vendor": "chatgpt",
        "key": None,
        "model": "default",
        "hint": "Uses the Codex CLI you signed in with. No API key.",
    },
    {
        "name": "Demo",
        "vendor": "fake",
        "key": None,
        "model": "demo",
        "hint": "A scripted model for a first look: no key, no network",
    },
)

MODES = ("dry-run", "background", "drive")

MODE_NOTE = {
    "dry-run": "Shows what it would do. Nothing is clicked.",
    "background": "Acts in your apps while you keep working. Your pointer stays put.",
    "drive": "Uses your real mouse and keyboard. Move to take over.",
}

TALK_SHORTCUT = "Ctrl+Space"
TALK_WORDS = "hold Ctrl and Space"

PRIVATE_HINT = "Private mode sends only the windows of one app you pick."


def provider_named(name: str) -> dict:
    for item in PROVIDERS:
        if item["name"].lower() == (name or "").lower():
            return item
    return PROVIDERS[0]


def company(vendor: str) -> str | None:
    return {
        "openrouter": "OpenRouter",
        "openai": "OpenAI",
        "openai-realtime": "OpenAI",
        "realtime": "OpenAI",
        "chatgpt": "OpenAI",
        "codex": "OpenAI",
        "anthropic": "Anthropic",
        "gemini": "Google",
        "gemini-live": "Google",
        "gemini-computer-use": "Google",
        "dashscope": "Alibaba Cloud",
        "qwen": "Alibaba Cloud",
        "qwen-omni": "Alibaba Cloud",
    }.get((vendor or "").lower())


def model_company(model: str) -> str | None:
    if not model or "/" not in model:
        return None
    prefix = model.split("/", 1)[0].lower()
    return {
        "google": "Google",
        "openai": "OpenAI",
        "anthropic": "Anthropic",
        "meta-llama": "Meta",
        "meta": "Meta",
        "mistralai": "Mistral",
        "mistral": "Mistral",
        "qwen": "Alibaba Cloud",
        "x-ai": "xAI",
        "xai": "xAI",
        "deepseek": "DeepSeek",
        "moonshotai": "Moonshot AI",
        "z-ai": "Zhipu AI",
        "amazon": "Amazon",
        "microsoft": "Microsoft",
        "cohere": "Cohere",
    }.get(prefix)


def planner_name(provider: str, model: str | None) -> str | None:
    vendor = provider_named(provider)["vendor"]
    who = company(vendor)
    if who is None:
        return None
    routed = model_company(model or "")
    if routed and routed != who:
        return f"{who} ({routed} model)"
    return who


def is_loopback(host: str) -> bool:
    h = (host or "").lower().strip("[]")
    if h in {"localhost", "::1", "0:0:0:0:0:0:0:1"}:
        return True
    parts = h.split(".")
    if len(parts) != 4 or parts[0] != "127":
        return False
    try:
        return all(0 <= int(p) <= 255 for p in parts)
    except ValueError:
        return False


def local_server(base_url: str | None) -> str | None:
    raw = (base_url or "").strip()
    if not raw:
        return None
    host = ""
    if "://" in raw:
        rest = raw.split("://", 1)[1]
        host = rest.split("/", 1)[0].split("@")[-1].split(":")[0]
    if not host:
        return f"the Ollama server at {raw}"
    if is_loopback(host):
        return None
    return f"the Ollama server at {host}"


def recipients(
    provider: str,
    model: str | None = None,
    live_provider: str | None = None,
    openai_key: bool = False,
    local_base_url: str | None = None,
) -> list[str]:
    out: list[str] = []

    def add(name: str | None) -> None:
        if name and name not in out:
            out.append(name)

    add(planner_name(provider, model))
    if provider_named(provider)["vendor"] == "ollama":
        add(local_server(local_base_url))
    if live_provider:
        vendor = live_provider.split(":", 1)[0]
        add(company(vendor))
    if openai_key:
        add("OpenAI")
    return out


def name_list(names: list[str]) -> str:
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " and " + names[-1]


def first_run(names: list[str]) -> str:
    if not names:
        return (
            "Freefall reads your screen, your voice and the text of the app you are using "
            "on this computer only, while it is running."
        )
    return (
        "Freefall sends your screen, your voice and the text of the app you are using to "
        f"{name_list(names)}, while it is running."
    )


def new_recipients_line(new: list[str]) -> str | None:
    if not new:
        return None
    return f"New since you last agreed: {name_list(new)}."


class Consent:
    """Companies named in a disclosure the user has accepted."""

    def __init__(self, accepted: set[str] | None = None) -> None:
        self.accepted = accepted

    def unaccepted(self, names: list[str]) -> list[str]:
        have = self.accepted or set()
        return [name for name in names if name not in have]

    def covers(self, names: list[str]) -> bool:
        return self.accepted is not None and not self.unaccepted(names)

    def accept(self, names: list[str]) -> None:
        self.accepted = (self.accepted or set()).union(names)


def indicator(capture: str, target_app: str | None, names: list[str], active: bool = True) -> str:
    if capture == "app":
        app = (target_app or "").strip()
        if not app:
            return "Private mode: pick an app to share in Settings"
        if not names:
            return f"Private: only {app}, and it stays on this computer"
        if active:
            return f"Private: sending only {app} to {name_list(names)}"
        return f"Private: {app} only, shared with {name_list(names)} when you ask"
    if not names:
        return "Your screen, voice and app text stay on this computer"
    if active:
        return f"Sending your screen, voice and app text to {name_list(names)}"
    return f"Shared with {name_list(names)} when you ask: your screen, voice and app text"
