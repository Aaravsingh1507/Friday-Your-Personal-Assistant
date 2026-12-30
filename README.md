<div align="center">

# FRIDAY

### Your personal assistant, living on your own laptop

You talk. She talks back, and does it.<br>
There is nothing to type into, and your voice never leaves the machine.

<img alt="Python 3.10 or newer" src="https://img.shields.io/badge/Python-3.10+-5FE3F2?style=flat-square&labelColor=071E2B">
<img alt="Runs on Windows, macOS and Linux" src="https://img.shields.io/badge/Runs_on-Windows_·_macOS_·_Linux-5FE3F2?style=flat-square&labelColor=071E2B">
<img alt="Speaks English, Hindi and Hinglish" src="https://img.shields.io/badge/Speaks-English_·_हिन्दी_·_Hinglish-FFB547?style=flat-square&labelColor=071E2B">
<img alt="Works online and offline" src="https://img.shields.io/badge/Works-online_and_offline-5FE3F2?style=flat-square&labelColor=071E2B">

<br>

<img src="docs/friday-window.png" alt="FRIDAY's window: a glowing ring of the week in the middle, the laptop's health on the left, a timer and task list on the right" width="860">

<br>

[Hear her voice](docs/friday-voice-jenny.mp3) · [Set her up](#set-her-up) · [What you can say](#what-you-can-say) · [How she works](#how-she-works) · [Privacy and safety](#privacy-and-safety) · [Fix a problem](#if-something-doesnt-work)

</div>

---

Say **"Wake up Friday"** in any app and she appears, answers, and gets to work. Then just keep talking: you don't repeat her name. After a minute of silence she goes back to sleep and her window goes away.

<table>
<tr>
<td width="33%" valign="top">
<h3>Does things</h3>
Opens apps, plays the video you asked for, sets timers, tidies folders, types for you and pushes your code to GitHub.
</td>
<td width="33%" valign="top">
<h3>Knows your voice</h3>
She learns how you sound, so other people and videos can't order her around. The most serious actions also need a number from your screen.
</td>
<td width="33%" valign="top">
<h3>Reads your mail</h3>
"Summarise my mails" gets you what matters, out loud. The summing up happens on your laptop and nowhere else.
</td>
</tr>
<tr>
<td valign="top">
<h3>Speaks Hinglish</h3>
"YouTube pe Kesariya chalao" works as well as "Play Kesariya on YouTube". She answers in the language you used.
</td>
<td valign="top">
<h3>Works without internet</h3>
Online she thinks with Groq or Claude. Offline a model on your laptop takes over, by itself.
</td>
<td valign="top">
<h3>Asks first</h3>
Before opening an app, moving files or pushing code. Permission is built into the program, not a polite request to the model.
</td>
</tr>
</table>

## Set her up

**You need** [Python 3.10 or newer](https://www.python.org/downloads/). For answers without internet and for mail summaries, install [Ollama](https://ollama.com/download) first.

```
git clone https://github.com/Aaravsingh1507/Friday-Your-Personal-Assistant.git
cd Friday-Your-Personal-Assistant
```

| | Windows | macOS and Linux |
|---|---|---|
| **1. Run setup** | double-click `setup.bat` | `python3 setup_friday.py` |
| **2. Paste a key when it asks** | with a right-click, not Ctrl+V | as usual |
| **3. Say "Wake up Friday" when it asks** | so it can check your microphone | the same |

Then she starts by herself and says hello. From now on she starts when you log in, and there is nothing to click. You can delete the folder you downloaded: she lives in the `.friday` folder in your home folder.

- **The key** is for her online brain. [Groq](https://console.groq.com/keys) has a free plan and is the fastest. A Claude key works too, but needs API credit, which a Claude subscription doesn't include.
- **Downloads:** about 1 GB, plus 3 to 7 GB for the offline brain, plus 900 MB if you want Hindi and Hinglish.
- **On Ubuntu or Debian**, first run `sudo apt install libportaudio2`. **macOS** asks once for the microphone, and for Accessibility if you want her to type.
- **To update her**, run the new version's setup. Your keys, tasks and settings stay.

## What you can say

| Say | She |
|---|---|
| "Play Kesariya on YouTube" | starts the video itself. On Spotify she opens the search. |
| "Read my mails", "What did Ravi's mail say?" | tells you what matters, once you have connected Gmail |
| "Open main dot py in CodeBoard in Antigravity" | finds the file and opens it there. Any editor works. |
| "Open CodeBoard with Claude and ask it to fix the login page" | opens Claude in that project with your request filled in. You press send. |
| "Push CodeBoard to GitHub" | commits and pushes, after stopping any password or key from going public |
| "Remind me on Friday at 5 to call Ravi", "Snooze for 10 minutes" | reminds you out loud, even while she sleeps |
| "Who won the match yesterday?", "Will it rain tomorrow?" | looks it up and tells you |
| "Find my resume", "Read DBMS notes and explain unit 3", "Tidy up my Downloads", "Undo that" | works with your files |
| "Type: I'll be there in ten minutes", "New tab", "Take a screenshot" | works in the window in front of you |
| "Write an email to my professor asking for two more days" | opens the draft in Gmail. You press send. |
| "When I say study time, open Antigravity and set a timer for 50 minutes" | learns the routine |

**Good to know**

- **"Stop"**, or simply start speaking, and she stops talking. Headphones make this work best.
- Give her the next task whenever you like. If she is busy, it waits its turn. "No, I meant…" replaces the last one.
- "Go to sleep", "Say that again", "Speak faster", "Go offline" and "What can you do?" work too.

### Hindi and Hinglish

| Say | She |
|---|---|
| "Chrome kholo" | opens Chrome |
| "Awaaz kam karo", "Agla gaana" | turns it down, plays the next song |
| "Mere mails padho" | reads your mail |
| "Kal ka mausam kaisa hai?" | tells you tomorrow's weather |

Setup asks if you want this, or run it with `--speech-model hindi`. It needs a laptop with 12 GB of memory or more. English stays as quick as before. Hindi takes one to two seconds more, because a second model listens too, and about three seconds more the first time, while that model loads. After five minutes without Hindi it leaves the memory again. Whole sentences work better than single words: "haan, kar do" is heard more surely than "haan".

## How she works

```mermaid
flowchart TD
    you(["You speak"]) --> ears["Speech becomes text<br/>on your laptop"]
    ears --> known{"Everyday<br/>command?"}
    known -- "yes" --> plan["She makes a plan"]
    known -- "no" --> brain["A brain thinks<br/>Groq, Claude or Ollama"]
    brain -- "something to do" --> plan
    brain -- "just an answer" --> voice(["She speaks"])
    plan --> ask{"Needs<br/>your OK?"}
    ask -- "no" --> act["She does it"]
    ask -- "you agree" --> act
    act --> voice

    classDef cyan fill:#071E2B,stroke:#5FE3F2,color:#DDF8FC
    classDef amber fill:#071E2B,stroke:#FFB547,color:#DDF8FC
    class you,ears,plan,brain,act,voice cyan
    class known,ask amber
```

She checks the connection every few seconds and switches between online and offline by herself. If one brain refuses or takes too long, the next takes over in the same turn. Reminders, apps, files and music controls work either way.

### How much memory she takes

| What | Memory | When |
|---|---|---|
| Her hearing and voice | 1 to 2 GB | always |
| Hindi | up to 2.2 GB more | from the first Hindi sentence until five minutes after the last |
| The offline brain | about 9 GB for the 9B model, less for the 4B one | without internet, and for about two minutes after a mail summary or when no online brain can answer |

If your laptop gets full, close a few browser tabs before asking for a mail summary, or set `model` to `qwen3.5:4b` in her [settings](#make-her-yours) after running `ollama pull qwen3.5:4b`.

### Working inside your apps

She can open any app. To work *inside* one, such as Notion, GitHub, Drive or Slack, she uses MCP, the same connections Claude uses. If Claude's desktop app already has some set up, she can see them: say "Connect to Notion".

<details>
<summary><b>Add a connection yourself</b></summary>

<br>

Copy the settings block from that app's MCP guide into `apps.json` in the `.friday` folder in your home folder. It has the same format as Claude's file:

```json
{"mcpServers": {"notion": {"command": "…", "args": ["…"]}}}
```

</details>

## Privacy and safety

### What stays on your laptop, and what doesn't

| | Where it goes |
|---|---|
| Your voice | Stays. It is turned into text on the laptop, and recordings are never saved. |
| What your email says | Stays. Only the offline brain reads it. |
| Tasks, facts, voice print, keys, activity log | Stay, encrypted (dates and times are not). |
| Your words as text, what her tools find (including text from files you ask her to read), facts you let her remember | Go to Groq or Claude while you are online. Anything that looks like a key, card or ID number is blanked out first. |

Say **"Go offline"** to keep everything on the laptop. While she sleeps she listens only for her name: short bits of speech are checked on the laptop and thrown away.

### When she asks

| What | How you agree |
|---|---|
| Music and videos, websites, searches, typing, reminders, reading your mail | She just does it |
| Opening an app, or a file in an app you name | "Yes". Or "yes, always", and she won't ask for that again. |
| Moving or removing files, closing apps, connecting an app | "Yes", every time |
| Pushing code, changing anything in a connected app | Read out the number shown on her screen, every time |

After she has read a file, web page or connected app, she asks for the number for every step she chooses herself, apart from music and volume, because that text could be trying to steer her. "What have I allowed?" lists your standing permissions, and "Reset my permissions" clears them.

### Reading your email

Setup asks for your Gmail address and an app password: 16 letters that Google makes for this one purpose. It isn't your normal password. Turn on 2-Step Verification, then make one at [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords), where you can also take it back at any time.

- **She can only look.** Your inbox is opened read-only, nothing is marked as read, and she has no code to send, change or delete mail.
- **It is summed up at home** by the offline brain, so it needs Ollama and takes about half a minute. Without Ollama she reads out who wrote and about what.
- **A tricky email can't give orders.** The brain that reads your mail has no tools.
- An app password itself would allow more than reading, so it is kept encrypted like your other keys.

<details>
<summary><b>Every risk, and what stops it</b></summary>

<br>

| Risk | What stops it |
|---|---|
| Someone else, or a video, giving orders | After she learns your voice, she ignores a clearly different one that cuts into your conversation. If one like that wakes her, it may talk to her, but every action needs a new number from the screen and she shares nothing she knows about you. Serious actions need the number from you too. |
| Her own voice triggering something | She never says the number or any word that counts as yes. |
| The model doing something harmful | She has a fixed list of tools and no way to run commands. |
| Data going to unknown places | Her program can only reach Groq, Claude, the weather service, YouTube's search and, if you connect it, your Gmail. |
| Secrets on GitHub | A push stops if it contains keys, passwords or `.env` files. She never force-pushes. |
| Private files | Only Desktop, Documents, Downloads and your project folders. Keys and browser passwords are refused even there. |
| Losing files | Nothing is overwritten or erased. "Undo" brings files back. |
| Typing in the wrong place | She never types into a terminal and never presses Enter. |

</details>

**What this does not cover:** a very good recording or imitation of your voice can pass the voice check, so keep the number rule. She can't protect you from other programs on your account or from someone using your unlocked laptop. Apps you connect run their own code.

## If something doesn't work

Say **"Friday, check yourself"**, or double-click `check_friday.bat` (`./start_friday.sh check` on macOS and Linux). It tries the microphone, the wake phrase and every brain for real, and says what to do. The report is `check.txt` in the `.friday` folder, with no keys and none of your words in it.

| What you notice | Usual reason |
|---|---|
| She never wakes | Windows is blocking the microphone: Settings, Privacy and security, Microphone, turn on "Let desktop apps access your microphone". Or it is muted by a key on the laptop. Her window shows which microphone she is using. |
| She wakes but says she can't answer | She says why: a key that isn't accepted, no credit, or a limit that is used up. |
| She says a limit is used up | Groq's free plan is small (100 requests a day for each model in December 2026). She spreads the work over three models and then uses Claude or the offline brain. |
| She keeps asking for a number | She isn't sure it's your voice. Say "learn my voice" again, in the place and with the microphone you normally use. |

She stops when you say "Friday, shut down", and starts again from the FRIDAY icon on your desktop. To stop her starting at log-in, open Task Manager, Startup apps, and turn FRIDAY off, or run `no-autostart`.

## Make her yours

<details>
<summary><b>Settings</b></summary>

<br>

`settings.json` is in the `.friday` folder in your home folder. Quit her before editing it.

| Setting | What it does |
|---|---|
| `project_folders`, `allowed_folders` | where she looks for code and files |
| `ask_before_everything` | `true` means she also asks before small things like music and timers |
| `hide_when_asleep` | `false` keeps her window open |
| `microphone` | part of the name of the microphone to use, if she picks the wrong one |
| `sleep_after_seconds`, `speech_speed`, `voice` | how long she stays awake, and how she sounds |
| `provider`, `groq_model`, `claude_model`, `model` | which brains she uses |

For a more natural voice, run setup again with `--voice emma` or `--voice heart`.

</details>

<details>
<summary><b>Teach her a new skill in code</b></summary>

<br>

Write one function with `@tool(...)`, as in [`friday/online.py`](friday/online.py). Return a `Plan` for anything that changes something, and the permission step comes with it.

| File | What is in it |
|---|---|
| [`core.py`](friday/core.py) | the conversation and permission |
| [`listen.py`](friday/listen.py), [`ears.py`](friday/ears.py), [`voice.py`](friday/voice.py) | hearing and speaking |
| [`quick.py`](friday/quick.py), [`hindi.py`](friday/hindi.py) | commands she understands without a brain |
| [`brains.py`](friday/brains.py) | Groq, Claude and Ollama |
| [`policy.py`](friday/policy.py), [`netguard.py`](friday/netguard.py) | what she may do, and which addresses she can reach |
| [`web/`](friday/web) | her window |

</details>

<details>
<summary><b>Run the tests</b></summary>

<br>

Inside her Python environment:

```
pip install pytest
python -m pytest
```

Technical events, without your words, are in `friday.log` in the `.friday` folder.

</details>

## Built with

| Part | Made with |
|---|---|
| Speech on the laptop | [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) |
| English and Hindi hearing | NVIDIA Parakeet, Qwen3-ASR |
| Knowing your voice, and speech from silence | WeSpeaker, Silero |
| Her voice | Piper Jenny or Kokoro, and Piper Priyamvada for Hindi |
| Offline brain | [Ollama](https://ollama.com) |

## Licence

The code is under the [MIT licence](LICENSE): use it, change it and share it, as long as you keep the copyright notice.

The speech, voice and brain models are not part of this repo and have their own licences, so check each one before you publish or sell anything built on this. The [Saira font](friday/web/fonts/LICENSE-saira.txt) has its own licence too.

<div align="center">
<br>
<sub>Made by <a href="https://github.com/Aaravsingh1507">Aarav Singh</a></sub>
</div>
