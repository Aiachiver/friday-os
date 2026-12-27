# FRIDAY OS

A production-grade AI desktop operating assistant for Windows — voice-driven,
memory-aware, and built to run quietly in the system tray for years without
turning into unmaintainable spaghetti.

Status: **Phase 1 — Foundation** (architecture, config, logging, GUI shell).
See [`docs/architecture/ARCHITECTURE.md`](docs/architecture/ARCHITECTURE.md)
for the full design and the phase roadmap.

## Quick start (Windows, PowerShell)

```powershell
# 1. Clone and enter the repo
git clone <your-repo-url> friday_os
cd friday_os

# 2. Create a virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1

# 3. Install Phase 1 dependencies
pip install -r requirements.txt

# 4. Create your .env from the template
Copy-Item .env.example .env
# then edit .env and fill in API keys as you reach the phases that need them

# 5. Run
python -m app.main
```

You should see a FRIDAY icon appear in your system tray with a
"Skeleton boot successful" notification, and the dashboard shows a
live status card. Database migrations run automatically on startup —
you don't need to run `alembic upgrade head` by hand.

**To get full functionality**, complete these one-time setups (all
optional — FRIDAY degrades gracefully and stays usable without them):
- `docs/architecture/WAKE_WORD_SETUP.md` — enables voice input ("Friday" wake word)
- `docs/architecture/AI_BRAIN_SETUP.md` — enables real reasoning (one free API key, ~2 minutes)
- `docs/architecture/FINANCE_SETUP.md` — market data, portfolio, and price alerts (no setup needed, just usage examples)
- `docs/architecture/VISION_SETUP.md` — OCR and image/screen understanding
- `docs/architecture/PLUGIN_SYSTEM.md` / `SPOTIFY_SETUP.md` — plugins, including Spotify playback control
- `docs/architecture/CODING_ASSISTANT_SETUP.md` — git/GitHub tools and project scaffolding

Building an installer or shipping this to another machine? Read
`docs/architecture/INSTALLER_GUIDE.md`, then work through
`docs/architecture/WINDOWS_VERIFICATION_CHECKLIST.md` — it covers
everything that depends on real audio hardware, a real Windows API, or a
real network path that this project's own dev/CI environment can't verify.

## Project layout

See `ARCHITECTURE.md` for the full explanation. Short version:

- `app/core/` — orchestrator, event bus, scheduler, config (the spine)
- `app/voice/` — wake word, STT, TTS (Phase 2)
- `app/brain/` — multi-provider LLM router + memory (Phase 3)
- `app/automation/` — desktop + browser + coding automation (Phase 3)
- `app/finance/`, `app/vision/`, `app/research/`, `app/productivity/`
  — domain services (Phases 3-5, plus a follow-up pass); system
  monitoring/threat detection lives in `app/plugins/builtin/system_monitor_plugin.py`
  rather than a separate top-level module, since it's a self-contained
  capability with no other module depending on it
- `app/coding/` — git/GitHub tools and project scaffolding templates
- `app/productivity/` — notes and reminders
- `app/plugins/` — plugin system + built-in plugins (Phase 6)
- `app/gui/` — PySide6 dashboard, tray, settings, plugin manager
- `app/data/` — SQLAlchemy models + repositories
- `installer/` — PyInstaller + Inno Setup packaging (Phase 7)

## Privacy-first assistant (next release)

The dashboard separates ordinary **Private** chat from **Ask AI**.

- **Private** (Enter or the Private button): does not send the text to a
  cloud LLM or online speech service. Common commands (greetings, time,
  open apps, volume/brightness) work locally. Local keyword RAG can show
  matching saved knowledge. A configured loopback Ollama model can reason
  locally; otherwise private generative chat is limited. No extra model
  download is required for basic functions, retrieval or local OCR.
- **Ask AI**: sends the current user message, and optionally earlier
  explicitly approved Ask AI messages from RAM, to configured AI providers.
  Their privacy/retention policies apply. Private chat, saved chat history
  from older versions, photos and local tool results are not included.
  The separate knowledge checkbox grants one-time permission to include
  relevant saved facts and passages. Likely credentials are rejected,
  but detection is best-effort, not a guarantee.
- **Photo**: choose a local image and default to Read locally (dimensions
  and optional Tesseract OCR; no cloud request). For visual scene
  understanding, explicitly choose Send to cloud vision. That sends one
  re-encoded image, with metadata stripped, to a single compatible cloud
  provider, along with the optional question. Image pixels can still
  reveal private information. No photo contents enter later chat context.
- **Actions**: the AI can propose tools; device/data access and mutations
  require a local confirmation with exact arguments and a 90-second expiry.
  Results are displayed locally, not automatically sent back to a cloud
  model. Public-data queries can receive a normal AI follow-up. Some
  previous automatic multi-step workflows now need separate approvals.
- **Clear chat** clears session chat and pending actions; nothing new is
  automatically written to the conversation database. It does not erase
  older database records, saved facts, existing notes, logs, or documents.
- **Settings → Privacy**: enable soft Neerja neural speech for explicitly
  approved cloud answers (this sends the reply to Edge TTS), or opt in to
  saying "ask AI ..." for a cloud voice request. Both are off by default.
  Private speech uses a locally installed female SAPI voice when one is
  available; the sound depends on the Windows voice pack. No private reply
  is sent to Edge TTS. Photo and local tool results are display-only.

### Local knowledge (RAG)

Create the `knowledge` folder in the project directory (source run) or
`%LOCALAPPDATA%\FridayOS\knowledge` (installed app). Add UTF-8 `.txt` or
`.md` notes you want FRIDAY to use. Ask a private question matching the
notes. For explicit persistent facts, type `remember editor = VS Code`;
`forget editor` removes that personal fact.

Retrieval is local BM25 keyword ranking, not semantic embeddings; it
scans up to 24 files of 64 KiB each, detects edits and removals, and
limits selected context. Saved knowledge never joins a cloud prompt unless
you select the one-time knowledge-sharing checkbox. Retrieval settings
are in `config/settings.yaml` or `user_settings.yaml`.

### Security and performance boundaries

New chat is kept in RAM rather than automatically saved. Diagnostic file
logging and external plugins are disabled by default. Common credential
paths are blocked for AI-planned actions, and personal runtime files are
ignored by Git. Existing database/facts, `.env` and knowledge files are
not encrypted or automatically removed. The source folder may be synced
by OneDrive or other OS services. Don't put secrets into knowledge files
or paste credentials into cloud chat. FRIDAY is not an OS-level firewall:
approved web/API tools, existing price alerts and update checks may still
use the network. Installed external plugins run code with your account's
permissions if you explicitly enable them.

Local wake-word silence filtering, reusable offline speech, bounded
context, provider cooldowns, and a configurable overall provider-call
budget reduce work and long waits; exact speed and voice quality depend on
hardware and network. Windows microphone, voice, UI and installer testing
are still required. The published v0.6.1 installer below is unchanged.

## Development

```powershell
pytest                          # run tests (178+ tests, ~10-20s, no network needed)
ruff check .                     # lint
black .                           # format
mypy app                          # type check
```

All four are clean on `main` and run in CI on every push/PR (see
`.github/workflows/ci.yml`). See `CONTRIBUTING.md` for the fuller dev
guide — where new code should go, the house style for testing external
services (always mocked, never real network calls), and the database
migration workflow.

## Building a distributable installer

See `docs/architecture/INSTALLER_GUIDE.md` for the full guide. Short

## 🚀 Latest Release

**FRIDAY OS v0.6.1**

A production-ready Windows AI desktop assistant.

### Download

👉 [Download FRIDAY OS v0.6.1](../../releases/tag/v0.6.1)

### Installation

1. Download `FridayOS-Setup-0.6.1.exe`
2. Run the installer
3. Choose installation location
4. Launch FRIDAY OS

### Features

- 🤖 Multi-provider AI
- 🎙️ Voice commands
- 🔊 Text-to-Speech
- 🧠 Memory system
- 🌐 Browser automation
- ⚙️ Task scheduler
- 🔄 Automatic update checking
- 🖥️ Windows desktop GUI
version: `.\scripts\build_installer.ps1` on Windows produces a real
`FridayOS-Setup-X.Y.Z.exe`. This step is Windows-only (PyInstaller
doesn't cross-compile).

## Philosophy

FRIDAY is not a chatbot wrapper. Domain logic never talks to a specific SDK
directly — it talks to interfaces, with adapters underneath. This is what
lets us swap Gemini for Ollama, or add a new TTS engine, by touching one
file instead of the whole app.


### Voice dashboard and optional neural female speech

The dashboard separates standby, listening (live microphone level), transcription,
processing, and speaking. Click **Start listening** instead of saying the wake word,
or **Finish listening** to complete a command early. **Test voice** plays a short
local sample. Animation can be disabled with `gui.animations_enabled: false`.

Private speech uses an installed local female voice. For more natural-sounding
offline English speech, stop FRIDAY and run this optional setup from the project
folder in PowerShell:

```powershell
.\scripts\setup_neural_voice.ps1
```

This explicitly installs Piper 1.9.0 and downloads the Jenny voice (about 100 MB
combined, excluding additional dependencies). Add `-Hindi` to also download the
Priyamvada model (about 64 MB more); Hindi selection uses Devanagari text, not
automatic transliteration. Restart FRIDAY and try **Test voice**. If the current
engine is `pyttsx3`, change it to `piper` or `edge_tts` in Settings and restart.
The latter still requires the existing independent cloud voice permission before
using online speech; private speech always stays local. If Piper is absent or
fails, Windows speech remains available. The setup is for the source checkout,
not the older frozen installer. Models are ignored by Git; runtime never downloads
them automatically or sends speech text to Piper servers. Piper synthesis plays
PCM directly from memory. Piper and the voice models are separately installed;
review [Piper licensing](https://github.com/OHF-Voice/piper1-gpl) and the individual
[voice model cards](https://huggingface.co/rhasspy/piper-voices/tree/main) before
redistributing them.

### Cinematic mode

Press **F11** or click **Fullscreen** to enter FRIDAY's holographic interface.
The original animated core uses the actual microphone, transcription, processing,
and speaking states. The cyan microphone trace displays measured RMS audio
envelopes; the green speaking animation is a visual status effect, not output
audio capture. No microphone data is sent to an AI provider by the visualizer.

- **Esc / F11:** return to the regular dashboard.
- **Show conversation / Ctrl+L:** open the same conversation, including private
  text input, photo attachments and explicit cloud consent.
- **Start listening / Finish listening:** record a command without the wake word.
- **Test voice:** play a local speech sample; install the optional Piper voice
  described above for neural female speech.
- **Settings → General → Animate the holographic voice core:** turn visual motion
  off for lower CPU usage. Voice and chat remain available.

The conversation is not duplicated or persisted by fullscreen mode. Clearing it
also clears the on-screen response preview. The interface uses native Qt drawing
and requires no additional graphical dependencies or external visual assets.


### Private local commands and microphone recovery

The dashboard starts in **Voice: private** mode. Common requests (open Chrome,
search YouTube or Spotify, set volume, find a file, take notes, set reminders,
check the system, calculate arithmetic) execute directly without an LLM.
Say or type `help` for examples. Spotify search opens search results; playback
is not guaranteed. Explicit web searches send the query to the requested website,
not to an AI provider. Deletion, app closure and power actions require confirmation.

To use general AI conversation by voice, click **Voice: private**, read the consent
dialog and enable AI voice chat. This authorizes spoken requests that cannot be
handled locally to be sent as text to the configured AI providers. Private history,
local tool results, notes and pictures are not automatically included. Say
`private` before a request to keep it local, or turn AI voice chat off. Clear chat
or restart also resets the voice mode. Speech-to-text runs on the PC in either mode.

If listening ends too early, use **Start listening** and speak when the orb says
Listening. FRIDAY now waits up to eight seconds for the first words, then waits
for a pause of at least 1.8 seconds after speech begins. Use **Finish listening**
to submit earlier. If no speech is heard, choose the correct input under
Settings → Voice → Microphone and restart FRIDAY.
