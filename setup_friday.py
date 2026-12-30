"""Installs Friday, or updates her. Needs the internet; after this she works with or without it.

    python setup_friday.py                 install with the default voice, Jenny
    python setup_friday.py --voice emma    a more natural voice that needs a faster laptop

She is copied to the .friday folder in your home folder and runs from there, so you can delete the
folder you downloaded. Your keys, tasks and settings stay as they are."""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
WINDOWS = os.name == "nt"
ASK = sys.stdin is not None and sys.stdin.isatty()
PARTS = ("friday", "friday_background.pyw", "requirements.txt", "setup_friday.py", "setup.bat", "start_friday.bat", "start_friday.sh", "check_friday.bat", "README.md")


def ask(question):
    try:
        return input(question).strip()
    except EOFError:
        return ""


def step(n, text):
    print(f"\n[{n}/6] {text}", flush=True)


def settle(home):
    """Stop the Friday that is running, then put this version in its place."""
    from friday import remote

    if not remote.stop():
        sys.exit("An older Friday is still running. Say \"Friday, shut down\", or restart the laptop, then run setup again.")
    if HERE == home:
        return
    home.mkdir(parents=True, exist_ok=True)
    fresh = home / "friday.new"
    shutil.rmtree(fresh, ignore_errors=True)
    shutil.copytree(HERE / "friday", fresh, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.rmtree(home / "friday", ignore_errors=True)
    fresh.rename(home / "friday")
    for name in PARTS[1:]:
        if (HERE / name).exists():
            shutil.copy2(HERE / name, home / name)


def main():
    if sys.version_info < (3, 10):
        sys.exit("FRIDAY needs Python 3.10 or newer: https://www.python.org/downloads/")
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", choices=["jenny", "emma", "heart", "system"])
    parser.add_argument("--speech-model", choices=["parakeet", "light", "hindi"], help="light is for laptops with under 6 GB of memory, hindi understands Hindi, Hinglish and English")
    parser.add_argument("--model", help="an Ollama model, instead of the one picked for this laptop")
    parser.add_argument("--no-start", action="store_true", help="install only: don't start her, and don't start her at log-in")
    options = parser.parse_args()

    from friday import remote

    data = remote.data_dir()
    home = data / "app"
    env = home / ".venv"
    python = str(env / ("Scripts/python.exe" if WINDOWS else "bin/python"))
    background = str(env / ("Scripts/pythonw.exe" if WINDOWS else "bin/python"))

    step(1, "Putting her in place")
    settle(home)
    print(f"  {home}")

    step(2, "Installing Python packages into a private folder")
    if not Path(python).exists() or subprocess.call([python, "-c", "pass"]):
        shutil.rmtree(env, ignore_errors=True)
        subprocess.check_call([sys.executable, "-m", "venv", str(env)])
    pip = [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    subprocess.check_call([*pip, "-r", str(home / "requirements.txt")])
    if sys.platform.startswith("linux") and subprocess.call([*pip, "pynput"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
        print("  She won't be able to type for you on this system. Everything else works.")

    step(3, "Downloading her voice and hearing (skipped when they are here already)")
    gigabytes = int(subprocess.check_output([python, "-c", "import psutil; print(psutil.virtual_memory().total >> 30)"], text=True))
    script = ("import sys, psutil; from friday.config import SETTINGS_FILE, load_settings, pick_model; new = not SETTINGS_FILE.exists(); s = load_settings();"
              "s.voice = sys.argv[1] or s.voice; s.speech_model = sys.argv[2] or (sys.argv[3] if new else s.speech_model); s.user_name = sys.argv[4] or s.user_name; s.model = sys.argv[5] or s.model;"
              "s.check().save(); print(s.voice, s.speech_model, s.model if s.model != 'auto' else pick_model(psutil.virtual_memory().total), s.user_name, sep='|')")

    def settings(name=""):
        return subprocess.check_output([python, "-c", script, options.voice or "", options.speech_model or "", "light" if gigabytes < 6 else "parakeet", name, options.model or ""], cwd=home, text=True).strip().split("|")
    voice, speech, model, known = settings()
    if ASK and speech == "parakeet" and not options.speech_model and gigabytes >= 12:
        print("  She understands English. She can learn Hindi and Hinglish too: 900 MB more to download, and about 2.5 GB more memory while you speak Hindi.")
        if ask("  Do you want that? (y/n) ").strip().lower()[:1] in ("y", "h"):  # yes, or haan
            options.speech_model = "hindi"
            voice, speech, model, known = settings()
    if subprocess.call([python, "-m", "friday.models", voice, speech], cwd=home):
        sys.exit("\nThe speech files didn't finish downloading. Check the internet connection and run setup again.")

    step(4, "You, and her online brains")
    if ASK:
        if known == "boss" and (name := ask("  What should she call you? ").replace("|", "")):
            settings(name)
        subprocess.call([python, "-m", "friday", "keys"], cwd=home)
    else:
        print("  Skipped. Add keys later with the keys command.")

    step(5, "Offline brain")
    if shutil.which("ollama"):
        if subprocess.call(["ollama", "pull", model]):
            print(f"  That didn't finish. Open the Ollama app, then run: ollama pull {model}")
    else:
        print(f"  Not installed, so she needs the internet to answer questions. Commands like opening apps still work without it.\n  To add one: https://ollama.com/download, then run: ollama pull {model}")

    step(6, "Checking that she hears you and can answer")
    if ASK:
        subprocess.call([python, "-m", "friday", "check"], cwd=home)

    if options.no_start:
        print("\nInstalled. Start her with the start_friday file.")
        return
    print("\n" + subprocess.run([python, "-m", "friday", "autostart"], cwd=home, capture_output=True, text=True).stdout.strip())
    if subprocess.call([python, "-m", "friday", "shortcut"], cwd=home) == 0:
        print("There is a FRIDAY icon on your desktop too, for the days you have told her to quit.")
    quiet = {"creationflags": 0x00000008} if WINDOWS else {"start_new_session": True}
    subprocess.Popen([background, str(home / "friday_background.pyw"), "--hello"], cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **quiet)
    print("\nDone. She is starting now and will say hello in a few seconds. You can close this window and delete the folder you downloaded.\nFrom now on, just say \"Wake up Friday\".")


if __name__ == "__main__":
    main()
