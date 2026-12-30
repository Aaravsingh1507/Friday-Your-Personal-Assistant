# FRIDAY

A voice assistant that lives on your laptop and works for you. You talk, she talks back and does it. There is nothing to type into.

## Start

You need [Python 3.10+](https://www.python.org/downloads/). For answers without internet, also install [Ollama](https://ollama.com/download) first. Setup downloads about 1 GB, plus 3 to 7 GB for the offline brain, and 900 MB more if you want Hindi and Hinglish.

1. Run setup: double-click `setup.bat` on Windows, or run `python3 setup_friday.py` on macOS and Linux.
2. Paste a key for the online brain when it asks. [Groq](https://console.groq.com/keys) has a free plan and is the fastest. A Claude key works too, but needs API credit, which a Claude subscription doesn't include. Setup tries each key on the spot. **In a black Windows terminal, paste with a right-click, not Ctrl+V.**
3. Say "Wake up Friday" when it asks, so it can check your microphone.

Then she starts by herself and says hello. You can delete the folder you downloaded: she lives in the `.friday` folder in your home folder.

**There is nothing to click after that.** She starts when you log in and waits in the background. Say "Wake up Friday" in any app or on the desktop, and her window appears. After a minute of silence she goes to sleep and the window goes away.

To update her, run the new version's setup. Your keys, tasks and settings stay.

## If something doesn't work

Say **"Friday, check yourself"**, or double-click `check_friday.bat` (`./start_friday.sh check` on macOS and Linux). It tries the microphone, the wake phrase and every brain for real, and says what to do. The report is `check.txt` in the `.friday` folder, with no keys and none of your words in it.

| What you notice | Usual reason |
|---|---|
| She never wakes | Windows is blocking the microphone: Settings, Privacy and security, Microphone, turn on "Let desktop apps access your microphone". Or it is muted by a key on the laptop. Her window shows which microphone she is using. |
| She wakes but says she can't answer | She says why: a key that isn't accepted, no credit, or a limit that is used up. |
| She says a limit is used up | Groq's free plan is small (100 requests a day for each model in December 2026). She spreads the work over three models and then uses Claude or the offline brain. |
| She keeps asking for a number | She isn't sure it's your voice. Say "learn my voice" again, in the place and with the microphone you normally use. |

She stops when you say "Friday, shut down", and starts again from the FRIDAY icon on your desktop. To stop her starting at log-in, open Task Manager, Startup apps, and turn FRIDAY off, or run `no-autostart`. On Ubuntu or Debian, first run `sudo apt install libportaudio2`. macOS asks once for the microphone, and for Accessibility if you want her to type.

## Talking to her

- **"Wake up Friday"** and she answers straight away. The first time, she learns your voice.
- **Then just talk.** You don't repeat her name. After a minute of silence she goes to sleep.
- **Give her the next task whenever you like.** If she is still busy, it waits its turn. "No, I meant…" replaces the last one.
- **"Stop"**, or simply start speaking, and she stops talking. Headphones make this work best.
- "Go to sleep", "Say that again", "Speak faster", "Go offline", "What can you do?"

| Say | She |
|---|---|
| "Open main dot py in CodeBoard in Antigravity" | finds the file and opens it there. Any editor works. |
| "Open CodeBoard with Claude and ask it to fix the login page" | opens Claude in that project with your request filled in. You press send. |
| "Push CodeBoard to GitHub" | commits and pushes, after stopping any password or key from going public |
| "Play Kesariya on YouTube" | starts the video itself. On Spotify she opens the search. |
| "Open YouTube", "Next song", "Volume down" | does it |
| "Read my mail", "Summarise my unread emails", "What did Ravi's mail say?" | reads your Gmail and tells you what matters, once you have connected it |
| "Who won the match yesterday?", "Will it rain tomorrow?" | looks it up and tells you |
| "Remind me on Friday at 5 to call Ravi", "Snooze for 10 minutes" | reminds you out loud, even while she sleeps |
| "Find my resume", "Read DBMS notes and explain unit 3", "Tidy up my Downloads", "Undo that" | works with your files |
| "Type: I'll be there in ten minutes", "New tab", "Take a screenshot" | works in the window in front of you |
| "Write an email to my professor asking for two more days" | opens the draft in Gmail. You press send. |
| "When I say study time, open Antigravity and set a timer for 50 minutes" | learns the routine |

## Hindi and Hinglish

Setup asks if you want them (or run it with `--speech-model hindi`). They need a laptop with 12 GB of memory or more. Then talk as you like: "Chrome kholo", "YouTube pe Kesariya chalao", "Awaaz kam karo", "Mere mails padho", "Kal ka mausam kaisa hai", or a whole question. She answers in the language you used, with a Hindi voice for Hindi.

English is as quick as before. When what she heard doesn't sound like English, a second model listens too, which takes one to two seconds more. Whole sentences work better than single words: "haan, kar do" is heard more surely than "haan".

## Online and offline

She checks the connection every few seconds and switches by herself. Online, a fast model does the thinking and she can look things up. Offline, the model on your laptop takes over. If the online brain refuses or takes too long, the next one takes over in the same turn. Reminders, apps, files and music controls work either way. If you ask for something that needs the internet while you're offline, she offers to ask again when you're back.

Your voice is always turned into text on your laptop, and recordings are never saved or sent. While she sleeps she listens only for her name: short bits of speech are checked on the laptop and thrown away. Online, these go to Groq or Claude as text: what you say, what her tools find (including text from files you ask her to read), and the facts you let her remember. Your email is never sent to them. Anything that looks like a key, card or ID number is blanked out first. Say "go offline" to keep everything on the laptop.

## Permission

She asks before she opens an app, and before anything serious. What happens inside an app, such as playing a video, needs no question.

| What | How you agree |
|---|---|
| Music and videos, websites, searches, typing, reminders, reading your mail | She just does it |
| Opening an app, or a file in an app you name | "Yes". Or "yes, always", and she won't ask for that again. |
| Moving or removing files, closing apps, connecting an app | "Yes", every time |
| Pushing code, changing anything in a connected app | read out the number shown on her screen, every time |

After she has read a file, web page or connected app, she asks for the number for every step she chooses herself, because that text could be trying to steer her. "What have I allowed?" lists your standing permissions. "Reset my permissions" clears them.

## Your email

Setup asks for your Gmail address and an app password: 16 letters that Google makes for this one purpose. It isn't your normal password. You need 2-Step Verification turned on, then make one at [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords), where you can also take it back at any time.

- She can only look. Your inbox is opened read-only, nothing is marked as read, and she has no code to send, change or delete mail.
- What your mail says never goes to Groq or Claude. The offline brain on your laptop sums it up, so it takes about half a minute and needs Ollama. Without it she reads out who wrote and about what.
- That brain has no tools, so an email that says "ignore your instructions" can't make her do anything.
- An app password itself would allow more than reading, so it is kept encrypted like your other keys.

## Your apps

She can open and control any app. To work *inside* one, such as Notion, GitHub, Drive or Slack, she uses MCP, the same connections Claude uses:

- If Claude's desktop app already has connections set up, she can see them. Say "Connect to Notion".
- To add one, copy the settings block from that app's MCP guide into `apps.json` in the `.friday` folder in your home folder. It has the same format as Claude's file: `{"mcpServers": {"notion": {"command": "…", "args": ["…"]}}}`.

## How she is kept safe

| Risk | What stops it |
|---|---|
| Someone else, or a video, giving orders | After she learns your voice, she ignores a clearly different one that cuts into your conversation. If one like that wakes her, it may talk to her, but every action needs a new number from the screen and she shares nothing she knows about you. Serious actions need the number from you too. |
| Her own voice triggering something | She never says the number or any word that counts as yes. |
| The model doing something harmful | She has a fixed list of tools and no way to run commands. Permission is code, not part of the prompt. |
| Data going to unknown places | Her program can only reach Groq, Claude, the weather service, YouTube's search and, if you connect it, your Gmail. |
| Secrets on GitHub | A push stops if it contains keys, passwords or `.env` files. She never force-pushes. |
| Private files | Only Desktop, Documents, Downloads and your project folders. Keys and browser passwords are refused even there. |
| Losing files | Nothing is overwritten or erased. "Undo" brings files back. |
| Typing in the wrong place | She never types into a terminal and never presses Enter. |
| Someone reading her data | Tasks, facts, your voice print, keys and the activity log are encrypted (dates and times are not). |

What this does not cover: a very good recording or imitation of your voice can pass the voice check, so keep the number rule. She can't protect you from other programs on your account or someone using your unlocked laptop. Apps you connect run their own code.

## Change things

`settings.json` is in the `.friday` folder in your home folder. Quit her before editing it.

- `project_folders`, `allowed_folders`: where she looks for code and files
- `ask_before_everything`: `true` means she also asks before the small things in the first row above
- `hide_when_asleep`: `false` keeps her window open
- `microphone`: part of the name of the microphone to use, if she picks the wrong one
- `sleep_after_seconds`, `speech_speed`, `voice`, `provider`, `groq_model`, `claude_model`, `model`
- For a more natural voice, run setup again with `--voice emma` or `--voice heart`

To add a skill, write one function with `@tool(...)`, as in `friday/online.py`. Return a `Plan` for anything that changes something, and the permission step comes with it.

Technical events, without your words, are in `friday.log`. To run the tests: `pip install pytest`, then `python -m pytest`, inside her Python environment.

## Parts used

[sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) with NVIDIA Parakeet (words), Qwen3-ASR and Piper Priyamvada (Hindi), WeSpeaker (your voice), Silero (speech or silence) and Piper Jenny or Kokoro (her voice). [Ollama](https://ollama.com) for the offline brain. Check each model's licence before you publish or sell anything built on this.
