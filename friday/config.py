"""Settings and folders. Security settings live only in settings.json: neither the
language model, nor a voice command, nor the window can loosen them."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from urllib.parse import urlsplit

DATA_DIR = Path(os.environ.get("FRIDAY_HOME") or Path.home() / ".friday").resolve()
MODELS_DIR = DATA_DIR / "models"
WORKSPACE = DATA_DIR / "workspace"
TRASH = DATA_DIR / "trash"
SETTINGS_FILE = DATA_DIR / "settings.json"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
VERSION = 4


def _existing(names: list[str]) -> list[str]:
    """Windows often moves Desktop and Documents into OneDrive, so look there too."""
    found = []
    for name in names:
        for base in (Path.home(), Path.home() / "OneDrive"):
            if (base / name).is_dir() and str(base / name) not in found:
                found.append(str(base / name))
    return found


def default_folders() -> list[str]:
    return _existing(["Desktop", "Documents", "Downloads"])


def default_projects() -> list[str]:
    """Where code usually lives. Downloads is left out on purpose: a downloaded folder is not your project."""
    return _existing(["projects", "code", "dev", "Developer", "repos", "source/repos", "GitHub", "Documents/GitHub", "workspace", "Desktop", "Documents"])


@dataclass
class Settings:
    version: int = VERSION
    user_name: str = "boss"
    city: str = ""
    location: str = ""                  # where you live, for forms. It goes into your own details, where you can change it
    # The brain. Online is used when there is internet and a key; otherwise the local model.
    online: bool = True
    provider: str = "auto"              # auto | groq | nvidia | claude
    groq_model: str = "openai/gpt-oss-120b"
    nvidia_model: str = "nvidia/nemotron-3.5-lightning-30b-a3b"
    claude_model: str = "claude-haiku-5-5"
    model: str = "auto"                 # the offline model, run by Ollama on this laptop
    ollama_url: str = "http://127.0.0.1:11434"
    context_tokens: int = 8192
    # The voice and ears.
    voice: str = "jenny"                # jenny | emma | heart | system
    speech_speed: float = 1.2
    answer_in: str = "english"          # english | hindi. She understands both either way. "Speak in Hindi" and "speak in English" change it
    speech_model: str = "parakeet"      # parakeet | light (for laptops with little memory) | hindi (Hindi, Hinglish and English)
    sleep_after_seconds: int = 60       # of silence
    hide_when_asleep: bool = True       # her window goes away when she sleeps and comes back when you call
    microphone: str = ""                # empty = system default
    # Safety. Edit these here, with FRIDAY closed.
    allowed_folders: list[str] = field(default_factory=default_folders)
    project_folders: list[str] = field(default_factory=default_projects)
    ask_before_everything: bool = False  # False: she asks before opening an app and before anything serious. True: before small things too
    voice_lock: bool = True             # after she has learned your voice, only you can give orders
    learn: bool = True
    remember_talk: bool = True          # she keeps a few words of what you two said in the last week, so she can go on from there
    news: bool = True                   # she reads science, tech and world headlines in the background
    speak_up: bool = True               # she tells you by herself about important new mail and a laptop in trouble
    approval_timeout_seconds: int = 45
    port: int = 4774

    def check(self) -> "Settings":
        url = urlsplit(self.ollama_url)
        if url.scheme != "http" or url.hostname not in LOOPBACK:
            raise ValueError("ollama_url must point at this laptop, for example http://127.0.0.1:11434")
        if is_cloud_model(self.model):
            raise ValueError(f"{self.model} is a cloud model. The offline model must run on this laptop.")
        if self.provider not in ("auto", "groq", "nvidia", "claude"):
            raise ValueError("provider must be auto, groq, nvidia or claude")
        if not 1024 <= int(self.port) <= 65535:
            raise ValueError("port must be between 1024 and 65535")
        self.answer_in = "hindi" if str(self.answer_in).lower() in ("hindi", "hinglish") else "english"
        self.sleep_after_seconds = min(600, max(10, int(self.sleep_after_seconds)))
        self.speech_speed = min(1.6, max(0.7, float(self.speech_speed)))
        return self

    def save(self) -> None:
        ensure_dirs()
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(tmp, SETTINGS_FILE)


def is_cloud_model(name: str) -> bool:
    """Ollama tags its hosted models ':cloud' or '-cloud'."""
    return name.lower().endswith((":cloud", "-cloud"))


def ensure_dirs() -> None:
    for folder in (DATA_DIR, MODELS_DIR, WORKSPACE, TRASH):
        folder.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(DATA_DIR, 0o700)
    except OSError:
        pass


def load_settings() -> Settings:
    ensure_dirs()
    if not SETTINGS_FILE.exists():
        s = Settings()
        s.save()
        return s.check()
    raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    if raw.get("version", 1) < 2:  # settings from the first FRIDAY: keep yours, take the new voice speed and hearing
        for old in ("speech_speed", "speech_model", "approval_timeout_seconds"):
            raw.pop(old, None)
    if raw.get("version", 1) < 4:  # until then this was on for everybody, and nobody had chosen it
        raw.pop("ask_before_everything", None)
    raw["version"] = VERSION
    known = {f.name for f in fields(Settings)}
    s = Settings(**{k: v for k, v in raw.items() if k in known}).check()
    if set(raw) != known:
        s.save()
    return s


def pick_model(total_ram_bytes: int) -> str:
    return "qwen3.5:9b" if total_ram_bytes >= 14 * 1024**3 else "qwen3.5:4b"
