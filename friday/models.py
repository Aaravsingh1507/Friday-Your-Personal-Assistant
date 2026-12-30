"""Downloads the speech models once, during setup. After that FRIDAY never needs the internet.

This runs as its own process, before the offline lock is on. Files come from the
sherpa-onnx project's GitHub releases over HTTPS. Their fingerprints are saved on
first download and checked at every start, so a changed file is refused."""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from .config import MODELS_DIR, ensure_dirs

BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
KWS = "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
KOKORO = "kokoro-multi-lang-v1_0"
JENNY = "vits-piper-en_GB-jenny_dioco-medium"

VOICES = {  # name: (model folder, speaker number, description)
    "jenny": (JENNY, 0, "Jenny, British, light and fast"),
    "emma": (KOKORO, 21, "Emma, British, natural but slower"),
    "heart": (KOKORO, 3, "Heart, American, natural but slower"),
    "system": ("", 0, "This laptop's own female voice"),
}
LOCK = MODELS_DIR / "fingerprints.json"


SPEECH = {"parakeet": "sherpa-onnx-nemo-parakeet-unified-en-0.6b-int8-non-streaming", "light": "sherpa-onnx-moonshine-base-en-int8",
          "hindi": "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25"}  # comes on top of parakeet, which stays for English
HINDI_VOICE = "vits-piper-hi_IN-priyamvada-medium"
VOICE_PRINT = "wespeaker_en_voxceleb_resnet34_LM.onnx"


def links(voice: str, speech_model: str) -> dict[str, str]:
    out = {"silero_vad.onnx": f"{BASE}/asr-models/silero_vad.onnx", KWS: f"{BASE}/kws-models/{KWS}.tar.bz2",
           VOICE_PRINT: f"{BASE}/speaker-recongition-models/{VOICE_PRINT}",  # the tag really is spelled this way
           SPEECH[speech_model]: f"{BASE}/asr-models/{SPEECH[speech_model]}.tar.bz2"}
    if speech_model == "hindi":
        out[SPEECH["parakeet"]] = f"{BASE}/asr-models/{SPEECH['parakeet']}.tar.bz2"
        out[HINDI_VOICE] = f"{BASE}/tts-models/{HINDI_VOICE}.tar.bz2"
    if folder := VOICES[voice][0]:
        out[folder] = f"{BASE}/tts-models/{folder}.tar.bz2"
    return out


class OnlyGitHub(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_link(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_link(url: str) -> None:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme != "https" or not (host == "github.com" or host.endswith(".githubusercontent.com")):
        raise RuntimeError(f"Refusing to download from {host or url}")


def unpack(archive: Path, into: Path) -> None:
    """Extract plain files and folders only, and nothing outside the target folder."""
    with tarfile.open(archive) as tar:
        for item in tar:
            name = PurePosixPath(item.name)
            if name.is_absolute() or ".." in name.parts or not (item.isfile() or item.isdir()):
                raise RuntimeError(f"Unsafe entry in {archive.name}: {item.name}")
            target = into.joinpath(*name.parts)
            if item.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(item) as src, target.open("wb") as dst:  # type: ignore[union-attr]
                    shutil.copyfileobj(src, dst)


def fetch(name: str, url: str) -> None:
    target = MODELS_DIR / name
    if target.exists():
        print(f"  {name}: already here")
        return
    check_link(url)
    opener = urllib.request.build_opener(OnlyGitHub)
    with tempfile.TemporaryDirectory(dir=MODELS_DIR) as tmp:
        part = Path(tmp) / url.rsplit("/", 1)[1]
        with opener.open(url, timeout=60) as reply, part.open("wb") as out:
            total, got, shown = int(reply.headers.get("Content-Length") or 0), 0, ""
            while block := reply.read(1 << 18):
                out.write(block)
                got += len(block)
                share = f"{got * 100 // total}%" if total else f"{got >> 20} MB"
                if share != shown and sys.stdout.isatty():
                    print(f"\r  {name}: {share} ", end="", flush=True)
                shown = share
        print(f"\r  {name}: done")
        if total and got != total:
            raise RuntimeError(f"{name} did not download completely. Run setup again.")
        if part.suffix == ".onnx":
            part.replace(target)
        else:
            unpack(part, Path(tmp) / "x")
            (Path(tmp) / "x" / name).replace(target)


def fingerprint(path: Path) -> str:
    total = hashlib.sha256()
    for file in sorted(path.rglob("*")) if path.is_dir() else [path]:
        if file.is_file():
            total.update(str(file.relative_to(path.parent).as_posix()).encode())
            with file.open("rb") as fh:
                while block := fh.read(1 << 20):
                    total.update(block)
    return total.hexdigest()


def verify(name: str) -> Path:
    """The model's path, once its fingerprint matches. Raises if it is missing or changed."""
    path = MODELS_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"{name} isn't downloaded. Run setup again.")
    saved = json.loads(LOCK.read_text()) if LOCK.exists() else {}
    if saved.get(name) != fingerprint(path):
        raise RuntimeError(f"{name} changed since it was downloaded. Delete it from {MODELS_DIR} and run setup again.")
    return path


def speaks_hindi() -> bool:
    return (MODELS_DIR / HINDI_VOICE).exists()


def installed_voices() -> dict[str, str]:
    return {k: about for k, (folder, _, about) in VOICES.items() if not folder or (MODELS_DIR / folder).exists()}


def download(voice: str = "jenny", speech_model: str = "parakeet") -> None:
    ensure_dirs()
    saved = json.loads(LOCK.read_text()) if LOCK.exists() else {}
    for name, url in links(voice, speech_model).items():
        path = MODELS_DIR / name
        if name in saved and path.exists() and fingerprint(path) != saved[name]:
            print(f"  {name}: damaged, downloading it again")
            shutil.rmtree(path) if path.is_dir() else path.unlink()
        fetch(name, url)
        if saved.setdefault(name, fingerprint(path)) != fingerprint(path):
            raise RuntimeError(f"{name} is not the file that was downloaded the first time, so it was not used.")
        LOCK.write_text(json.dumps(saved, indent=2))


if __name__ == "__main__":
    try:
        download(*sys.argv[1:3])
    except (OSError, RuntimeError) as problem:
        sys.exit(f"  Download stopped: {problem}")
