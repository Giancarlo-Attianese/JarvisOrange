# 🟠 JarvisOrange

A personal voice assistant for Windows. **Gemini** listens and talks, **Groq**
gets things done. Orange "cockpit" interface with an animated spherical
constellation.

It creates Word/PDF documents, manages files and folders, plays music, sets
reminders, looks up up-to-date information on the web, and more — by voice or
text. **It replies in whatever language you speak.**

---

## ✅ Requirements
- **Windows 10 / 11**
- **Python 3.11 or newer** (3.12 recommended) — [get it here](https://www.python.org/downloads/) (tick *"Add python.exe to PATH"*)
- A **microphone** (for voice commands)
- 2 free API keys:
  - **Gemini** → https://aistudio.google.com/apikey
  - **Groq** → https://console.groq.com/keys (starts with `gsk_`)

---<img width="1919" height="984" alt="Screenshot 2026-06-05 151031" src="https://github.com/user-attachments/assets/a463a305-bb8e-443c-b3e9-23433be8b236" />


## ⬇️ Install (one command)
Open **PowerShell** and paste:

```powershell
irm https://raw.githubusercontent.com/Giancarlo-Attianese/JarvisOrange/main/bootstrap.ps1 | iex
```

This downloads the project to your Desktop, creates the environment and installs
all the libraries. (The first time it downloads a few hundred MB, so it takes a
few minutes.)

> Alternatively: download the project ZIP, extract it, then right-click
> **`install.ps1`** → *Run with PowerShell*.

---

## ▶️ Run
1. Open the `JarvisOrange` folder on your Desktop.
2. Double-click **`Start.bat`**.
3. **On first launch** you'll be asked for the 2 API keys (Gemini + Groq):
   paste them and press Enter. They're saved locally and never asked again.

---

## 🗣️ Things you can say
- *"Create a 3-page PDF about ancient Roman history on the desktop"*
- *"Play Bohemian Rhapsody"* · *"stop"* · *"restart"* · *"play another one"*
- *"Organize the desktop"* · *"create a folder called Projects"*
- *"What's the weather in Rome?"* · *"Who won the game yesterday?"* (live info from the web)
- *"Remind me tomorrow at 3pm to call Luca"*
- *"Set the volume to 40%"*

---

## 🔒 Privacy
Your API keys stay **only on your computer** (in `config/keys.json`, excluded
from the repository). No keys are included in the project.

---

## 🛠️ Built with
Python 3.12 · Google Gemini Live API · Groq (Llama) · PyQt6 · yt-dlp
