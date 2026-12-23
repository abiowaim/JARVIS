# JARVIS User Guide

J.A.R.V.I.S. AI Desktop Assistant, version 2.1.0, by ClickLytics.
A friendly guide for everyday use. No technical knowledge needed.

## What is JARVIS?

JARVIS is an AI assistant that lives on your Windows PC. You can talk to it or
type to it. It can answer questions using an AI model that runs on your own
computer, open apps and websites, control volume and music, tell you the
weather, remember things for you, set reminders and timers, and show live
information about your PC (processor, memory, battery, network).

Your information stays on your computer. JARVIS does not need an account.

## Before you start

You need:

- A Windows 10 or 11 PC (64-bit). 8 GB of RAM or more is recommended for the
  AI model; more RAM means faster answers.
- About 5 GB of free disk space for JARVIS and the AI model.
- An internet connection for the first setup (to download the AI model).
  After that, most things work offline.
- Optional: a microphone for voice commands, and a webcam for hand gestures.

## Installing JARVIS

1. Download **JARVIS-Setup.exe** from the official ClickLytics release page.
2. Double-click the file to start the installer.
3. Read and accept the license, choose the install location if you like
   (the default is fine), and click **Install**.
4. When it finishes, tick **Run JARVIS** or use the new **JARVIS** shortcut
   on your desktop or Start menu.

JARVIS installs just for your Windows user account, so it does not ask for an
administrator password.

### The Windows SmartScreen warning

When you first run the installer, Windows may show a blue screen saying
**"Windows protected your PC"**. Do not panic. This happens because JARVIS is
new software from a small publisher and the installer is not yet digitally
signed with an expensive certificate. Windows shows this warning for almost
all unsigned software, even safe software.

If you downloaded JARVIS-Setup.exe from the official ClickLytics release:

1. Click **More info** on the blue screen.
2. Click **Run anyway**.
3. Continue with the installation.

Only do this for files from a source you trust. If a SHA-256 checksum is
published next to the download, advanced users can verify the file matches it.
Never run a JARVIS installer sent by a stranger.

## First run: the setup wizard

The first time JARVIS opens, a short wizard helps you get ready:

1. **Your name.** Tell JARVIS what to call you (for example, your name or
   "boss"). You can change this later in Settings.
2. **AI engine (Ollama).** JARVIS uses a free program called Ollama to run
   the AI model on your PC. If Ollama is not installed, the wizard offers a
   button to open its download page. Install Ollama, then come back to JARVIS.
3. **AI model download.** JARVIS downloads its default model, **qwen3.5:4b**
   (a few gigabytes). This needs internet and can take a while on slow
   connections. You can skip this and download later from Settings, but chat
   answers will not work until a model is downloaded. Simple commands like
   opening apps still work without the model.
4. **Permissions.** Choose whether JARVIS may use your microphone (voice),
   camera (gestures), and desktop automation (opening apps and files for
   you). Everything is off until you turn it on, and you can change your
   mind any time in Settings.

## Talking and typing to JARVIS

- **Type:** click the command box at the bottom, type, and press Enter.
- **Voice:** if voice is enabled, say **"Jarvis"**, wait for the listening
  indicator, then speak your command. Or click the microphone button and
  speak. JARVIS replies on screen and, if voice replies are on, out loud.

Try these to start:

- "Hello Jarvis, what can you do?"
- "What time is it?"
- "Open Notepad"
- "What's the weather today?"
- "Remind me in 10 minutes to stretch"

## Voice and typed commands

You can say or type any of these. Wording is flexible; JARVIS understands
variations.

**Everyday help**

- "What time is it?" / "What's the date today?"
- "What's the weather?" / "Weather in Lahore tomorrow"
- "Search the web for best budget laptops"
- "Tell me a joke" / "Explain photosynthesis simply" (AI chat)
- "Help" — shows what JARVIS can do

**Opening things** (needs desktop automation permission)

- "Open Notepad" / "Open Chrome" / "Open Calculator"
- "Open youtube.com" / "Open the ClickLytics website"
- "Close Notepad" — JARVIS may ask you to confirm first

**Music and volume**

- "Play music" / "Pause" / "Next track"
- "Volume up" / "Volume down" / "Mute" / "Set volume to 50 percent"

**Your PC**

- "How is my PC doing?" — processor, memory, disk, battery
- "Take a screenshot"
- "How much battery is left?"

**Memory, notes, reminders, timers**

- "Remember that my passport is in the blue drawer"
- "What do you remember?" / "Show my notes"
- "Remind me at 6 pm to call Ahmed"
- "Remind me in 30 minutes to check the oven"
- "Set a timer for 5 minutes"
- "Show my reminders" / "Cancel my timer"

**AI chat**

Ask anything: writing help, explanations, ideas, summaries, translations.
Remember that AI can make mistakes, so double-check important facts.
Answers are generated on your PC; the first answer after starting may be
slow while the model loads.

## Hand gestures (optional)

If you enabled the camera and gestures in Settings, hold your hand up to the
webcam. JARVIS recognises these gestures:

| Gesture | What it does |
|---|---|
| Open palm (show your hand) | Wake / get JARVIS's attention, pause media |
| Fist | Stop / mute |
| Point (index finger up) | Select / confirm |
| Victory (two fingers, V sign) | Next track / next item |
| Thumbs up | Yes / approve |
| Pinch (thumb and finger together) | Adjust volume (move hand up or down) |

Tips: good lighting helps a lot. Keep your hand about an arm's length from
the camera, inside the frame. Gestures only work while the camera feature is
on; you can turn it off instantly in Settings. Camera images are processed on
your PC and are not saved or sent anywhere.

## Memory and reminders

- Say **"Remember that ..."** and JARVIS saves the fact on your PC.
- Ask **"What do you remember about ...?"** to recall it.
- Reminders pop up at the time you asked, even if the JARVIS window is
  minimised, as long as JARVIS is running.
- Everything is stored in your user folder: **%LOCALAPPDATA%\JARVIS**.
  Deleting that folder erases JARVIS's memory, settings, and reminders.

## Settings

Open Settings from the gear icon. Main options:

- **Profile:** your name and how JARVIS addresses you.
- **AI model:** see the current model (default qwen3.5:4b), download or
  switch models. Bigger models are smarter but slower and need more RAM.
- **Voice:** turn voice on/off, wake word, microphone, spoken replies,
  language.
- **Camera and gestures:** turn the camera feature on/off, choose the camera.
- **Appearance:** theme, accent colour, animations.
- **Weather:** your city and units (Celsius or Fahrenheit).
- **Privacy and permissions:** desktop automation, microphone, and camera
  permissions. Turn anything off here and JARVIS stops using it immediately.

## Troubleshooting

**JARVIS says "backend offline" or panels stay empty**
The part of JARVIS that does the work (the "backend") did not start. Close
JARVIS completely (check the system tray near the clock), then open it again.
If it keeps happening, restart your PC. Antivirus software sometimes blocks
new programs on first run; allow JARVIS if your antivirus asks. Still stuck?
Open **Settings, Diagnostics** and note what it reports before asking for
support.

**Chat answers do not work / "model not found"**
Ollama or the model is missing. Open Settings and check the AI section:
install Ollama if needed, then download the model (qwen3.5:4b). Make sure you
are connected to the internet for the download and have a few gigabytes free.

**Answers are very slow**
The model is loading, or your PC is busy. The first answer is always the
slowest. Close heavy programs, or switch to a smaller model in Settings.

**JARVIS cannot hear me**
Check Windows microphone permission: **Windows Settings, Privacy and
security, Microphone** — allow desktop apps. In JARVIS Settings, confirm
voice is on and the correct microphone is selected. Speak after the listening
indicator appears, in a quiet room if possible.

**Gestures do not work**
Check Windows camera permission (**Privacy and security, Camera**), confirm
the camera is enabled in JARVIS Settings, and improve the lighting. Close
other apps that may be using the camera (video calls, camera app).

**"Open ..." commands do nothing**
Desktop automation permission is probably off. Turn it on in Settings,
Privacy. JARVIS will still ask before anything destructive.

**Weather is blank**
Weather needs internet and a location. Set your city in Settings, Weather,
and check your connection.

**The installer will not run**
See the SmartScreen section above. Also check the download finished fully;
download again if the file is very small. JARVIS needs 64-bit Windows 10/11.

**Diagnostics**
Settings includes a Diagnostics page that checks the backend, AI engine,
model, microphone, camera, and optional components, and explains in plain
language what is missing. Run it first whenever something feels broken.

## Privacy

- JARVIS runs on your PC. Settings, memory, reminders, and logs are stored
  locally in **%LOCALAPPDATA%\JARVIS**.
- The AI model runs locally through Ollama. Your chats are not sent to
  ClickLytics or any cloud AI.
- Internet is used only for things you ask for: downloading the model,
  weather, web searches, and websites you open.
- Microphone and camera are used only when you enable them, and processed
  on your PC. There are no ads and no tracking.
- JARVIS asks before destructive actions, and desktop automation is off
  until you turn it on.

## Uninstalling

1. Open **Windows Settings, Apps, Installed apps**.
2. Find **JARVIS** and choose **Uninstall**.
3. Optional: delete **%LOCALAPPDATA%\JARVIS** to erase settings, memory, and
   reminders. Ollama and downloaded models are separate; uninstall Ollama
   from the same Apps list if you no longer want it.

## Getting help

Run Diagnostics first and note any warnings. Then contact ClickLytics through
the channel where you downloaded JARVIS, and include your Windows version,
what you tried, and the Diagnostics result. Never share passwords or private
files when asking for help.

Thank you for using JARVIS. At your service.


## New in v2.0.8 — mouse, email & WhatsApp drafts, SEO and content

Turn on **Settings → Privacy → Full control** first. Normal tasks JARVIS
does immediately; confidential things (sending, passwords, money, deleting)
he always asks you first.

- **Mouse & screen:** "move my mouse", "move mouse to center", "click the
  Play button", "scroll down", "type hello", "what's on my screen".
  Emergency stop: say "stop task", press Ctrl+Alt+J, or push the mouse
  into a screen corner.
- **Email:** "read my emails", then "draft a reply to Ahmed's email saying
  admission is open" (or "agreeing" / "declining"). JARVIS shows the draft
  and only sends after you confirm. Setup: Settings → Accounts with a
  Gmail app password (myaccount.google.com/apppasswords).
- **WhatsApp:** WhatsApp has no desktop API, so JARVIS reads it from your
  screen: "read my WhatsApp" opens WhatsApp Web and summarises the chats
  visible on screen (scan the QR code once with your phone if asked).
  "Draft a reply to Ahmed on WhatsApp saying…" prepares the message in the
  chat — you press send yourself. JARVIS never sends WhatsApp messages.
- **SEO & content:** "SEO audit hajverycollege.com" (score + fixes, report
  saved in Documents → JARVIS Content), "write a blog post about digital
  marketing for my website", "keyword ideas for computer courses in
  Lahore", "write a social post about admissions open". Files are saved
  locally; JARVIS does not publish anything without you.
- **Teaching:** "explain digital marketing to my students" or "teach SEO
  to my students" starts Lecture Mode with board, examples and quiz.


## New in v2.0.9 — cinematic HUD interface & Crimson Mode

The home screen is redesigned around a living AI core. The orb reacts to
what JARVIS is doing: calm breathing on standby, expanding rings when
listening to you, fast spin while thinking, waveform while speaking, and a
special state while a task (chess, meeting, research) is executing.

- **Crimson Mode (red/black):** say **"activate crimson mode"**, click
  **CRIMSON** in the top bar, or use Settings → Appearance. Say
  **"jarvis mode"** to return to classic cyan. Your choice is remembered.
- **Quick action chips** under the core: Lecture, Chess, Email, WhatsApp,
  SEO Audit, Screen, Meeting. Chips that need details (Lecture, SEO,
  Meeting) fill the command box first so you can edit before sending.
- **Command pill:** type or use the mic at the bottom centre.
- **Earth hologram:** the small **Earth** button on the core stage shows
  the rotating Earth behind the core; off by default for a clean look.
- Hand Tracking moved to the **Activity** tab. Everything else — lecture
  board, settings, memory, desktop control, email/WhatsApp drafts, SEO —
  works exactly as before, in both colour modes.

### Always available (v2.0.9)

JARVIS is designed to stay ready like part of your system:

- **Start with Windows** is ON for new installs (Settings → General to
  change it; your existing choice is always respected on upgrade).
- **Minimize/close hides to the tray** — JARVIS keeps listening. Quit
  fully from the tray icon menu (right-click → Quit JARVIS).
- **Wake-word listening resumes automatically** after restart and after
  the PC wakes from sleep (microphone permission / Full control needed).
- If the backend ever crashes, JARVIS **restarts it automatically** with
  a short delay — no need to relaunch the app.
- Launching JARVIS again just brings the existing window to front.
- Optional: Settings → General → **Say "Jarvis is ready" on launch**
  (off by default).
- All settings are preserved across shutdown and upgrades.


## New in v2.1.0 — Urdu, concise, Execution Mode, mini logo

- **Urdu:** JARVIS now speaks Roman Urdu + English by default and
  understands Urdu/Roman Urdu commands: "chrome kholo", "whatsapp parho",
  "Ahmed ko WhatsApp par message likho ke class kal 10 baje hai",
  "kal subah 7 baje alarm lagao", "mouse ghumao", "yeh kya hai screen par".
  Settings → General → Language: Roman Urdu / Urdu script / English.
  Settings → Voice → **Download Urdu voice** (offline, ~65MB) and the
  Urdu+English speech model (small multilingual, ~460MB first use).
- **Concise (anti-yapper):** short 1-2 sentence replies by default.
  Say "detail mein batao ..." when you want the long answer.
  Settings → General → Reply length.
- **Execution Mode:** JARVIS performs multi-step tasks with your cursor —
  WhatsApp message (types the draft, stops, asks before sending),
  "Chrome mein Hajvery College search karo aur pehla result kholo",
  YouTube play, Notepad/Word dictation, open file/folder, screenshot,
  clipboard, window snap, brightness. Say "execution mode on/off" or
  "stop task" anytime. Confidential actions still ask first.
- **WhatsApp fixed/hardened:** prefers the WhatsApp Desktop app, else
  WhatsApp Web; finds the chat by search, types, verifies on screen,
  asks, then presses send. If a QR code is showing, scan it once.
- **Mini floating logo:** a small glowing orb stays on your screen over
  other apps/tabs. Click = open JARVIS, double-click = talk,
  right-click = menu (mute mic / hide / quit), drag = move it.
  Voice: "mini mode on/off". Settings → General.

### 100% Free — no API key, no credits

Everything runs on your PC: brain (Ollama local models — try Smart
qwen2.5:7b in Settings → AI for a bigger brain), Urdu voice (offline
Piper or free Edge voice), tasveer/image (local Stable Diffusion Turbo,
one-time ~2.5GB model download, CPU par 1-3 minute), screen reading
(bundled Tesseract OCR). Cloud brain exists only as an optional Advanced
setting, default OFF — you never need it.

- **"Jarvis, go to Gmail by using mouse"** / "gmail kholo cursor se" —
  cursor opens the browser, types gmail.com, verifies the inbox.
  "Meri Gmail check karo" reads and summarises mail; replies are drafted
  and sent only after your confirmation.
- **"Ahmed ko WhatsApp call karo"** — opens the chat, finds the call
  button, asks, then calls. Message bhi isi tarah confirm ke baad.
- **Screen Watch** ("screen watch on") — JARVIS continuously understands
  your screen context, local-only. "Yeh likho ..." types anywhere.
- **General tasks:** Execution Mode agent observes the screen, plans one
  step at a time, and does it — only hard limits: confidential confirm,
  passwords/OTP/payment never, "stop task" anytime.

### Security + noise (v2.1.0)

Settings → Security: **PIN lock** (start par PIN, idle lock, "lock
jarvis" voice; 5 ghalat koshishon par 1 minute rukawat; recovery data
folder config.json se "security" delete), **voice authorization**
(Adnan + walid sahab har ek 3 jumlay record karein; sirf enrolled
aawazein command dengi, unknown aawaz ignore + log; profile sirf PC par,
kabhi upload nahi), **noise control** (mic sensitivity slider, noise
test, wake-word + enrolled speaker se TV/doosri aawazein ignore).
Mini logo locked state mein 🔒 dikhata hai.
