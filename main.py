"""
JarvisCopiato1 entrypoint.

Differences vs Mark-XXXIX/main.py:
- Centralized logger replaces ad-hoc prints.
- API key lives in an encrypted vault (config/api_keys.enc); legacy
  config/api_keys.json is migrated on first run.
- Reconnect uses core.retry.with_reconnect (exponential backoff + jitter)
  instead of a bare `await asyncio.sleep(3)` loop.
- Tool dispatch goes through `actions.REGISTRY` (populated by the Builder
  Actions). The 20 TOOL_DECLARATIONS below stay byte-identical to the
  originals to keep the system prompt compatible.
"""
from __future__ import annotations

import asyncio
import atexit
import re
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

import sounddevice as sd
from google import genai
from google.genai import types

from core.logger import get_logger
from core.retry import with_reconnect, ABORT_ERRORS
from config import get_settings
from config.keys import ensure_keys
from config.preferences import get_voice
from memory.memory_manager import (
    load_memory,
    update_memory,
    format_memory_for_prompt,
)
from ui import JarvisUI
import actions as _actions  # populates actions.REGISTRY at import time


logger = get_logger("main")


# -------------------------------------------------------------------
# Paths and constants
# -------------------------------------------------------------------

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


BASE_DIR     = _base_dir()
PROMPT_PATH  = BASE_DIR / "core" / "prompt.txt"

CHANNELS = 1


def _resolve_under_base(p: Path) -> Path:
    """Settings paths may be relative; anchor them under BASE_DIR."""
    return p if p.is_absolute() else (BASE_DIR / p)


def _load_system_prompt() -> str:
    try:
        return PROMPT_PATH.read_text(encoding="utf-8")
    except Exception as e:
        logger.warning("Could not read core/prompt.txt: %s", e)
        return (
            "You are JARVIS, Tony Stark's AI assistant. "
            "Be concise, direct, and always use the provided tools to complete tasks. "
            "Never simulate or guess results — always call the appropriate tool."
        )


_CTRL_RE = re.compile(r"<ctrl\d+>", re.IGNORECASE)


def _clean_transcript(text: str) -> str:
    text = _CTRL_RE.sub("", text)
    text = re.sub(r"[\x00-\x08\x0b-\x1f]", "", text)
    return text.strip()


# -------------------------------------------------------------------
# Tool declarations (VERBATIM from Mark-XXXIX main.py:73-480).
# Do not change names or parameter schemas — the system prompt depends
# on these exact identifiers.
# -------------------------------------------------------------------

TOOL_DECLARATIONS = [
    {
        "name": "open_app",
        "description": (
            "Opens any application on the computer. "
            "Use this whenever the user asks to open, launch, or start any app, "
            "website, or program. Always call this tool — never just say you opened it."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "app_name": {
                    "type": "STRING",
                    "description": "Exact name of the application (e.g. 'WhatsApp', 'Chrome', 'Spotify')"
                }
            },
            "required": ["app_name"]
        }
    },
    {
        "name": "web_search",
        "description": "Searches the web for any information.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "query":  {"type": "STRING", "description": "Search query"},
                "mode":   {"type": "STRING", "description": "search (default) or compare"},
                "items":  {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Items to compare"},
                "aspect": {"type": "STRING", "description": "price | specs | reviews"}
            },
            "required": ["query"]
        }
    },
    {
        "name": "weather_report",
        "description": "Gives the weather report to user",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "city": {"type": "STRING", "description": "City name"}
            },
            "required": ["city"]
        }
    },
    {
        "name": "send_message",
        "description": "Sends a text message via WhatsApp, Telegram, or other messaging platform.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "receiver":     {"type": "STRING", "description": "Recipient contact name"},
                "message_text": {"type": "STRING", "description": "The message to send"},
                "platform":     {"type": "STRING", "description": "Platform: WhatsApp, Telegram, etc."}
            },
            "required": ["receiver", "message_text", "platform"]
        }
    },
    {
        "name": "reminder",
        "description": "Sets a timed reminder using Task Scheduler.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "date":    {"type": "STRING", "description": "Date in YYYY-MM-DD format"},
                "time":    {"type": "STRING", "description": "Time in HH:MM format (24h)"},
                "message": {"type": "STRING", "description": "Reminder message text"}
            },
            "required": ["date", "time", "message"]
        }
    },
    {
        "name": "youtube_video",
        "description": (
            "Controls YouTube. Use for: playing videos, summarizing a video's content, "
            "getting video info, or showing trending videos."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "play | summarize | get_info | trending (default: play)"},
                "query":  {"type": "STRING", "description": "Search query for play action"},
                "save":   {"type": "BOOLEAN", "description": "Save summary to Notepad (summarize only)"},
                "region": {"type": "STRING", "description": "Country code for trending e.g. TR, US"},
                "url":    {"type": "STRING", "description": "Video URL for get_info action"},
            },
            "required": []
        }
    },
    {
        "name": "screen_process",
        "description": (
            "Captures and analyzes the screen or webcam image. "
            "MUST be called when user asks what is on screen, what you see, "
            "analyze my screen, look at camera, etc. "
            "You have NO visual ability without this tool. "
            "After calling this tool, stay SILENT — the vision module speaks directly."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "angle": {"type": "STRING", "description": "'screen' to capture display, 'camera' for webcam. Default: 'screen'"},
                "text":  {"type": "STRING", "description": "The question or instruction about the captured image"}
            },
            "required": ["text"]
        }
    },
    {
        "name": "computer_settings",
        "description": (
            "Controls the computer: volume, brightness, window management, keyboard shortcuts, "
            "typing text on screen, closing apps, fullscreen, dark mode, WiFi, restart, shutdown, "
            "scrolling, tab management, zoom, screenshots, lock screen, refresh/reload page. "
            "Use for ANY single computer control command. NEVER route to agent_task."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "The action to perform"},
                "description": {"type": "STRING", "description": "Natural language description of what to do"},
                "value":       {"type": "STRING", "description": "Optional value: volume level, text to type, etc."}
            },
            "required": []
        }
    },
    {
        "name": "browser_control",
        "description": (
            "Controls any web browser. Use for: opening websites, searching the web, "
            "clicking elements, filling forms, scrolling, screenshots, navigation, any web-based task. "
            "Always pass the 'browser' parameter when the user specifies a browser (e.g. 'open in Edge', "
            "'use Firefox', 'open Chrome'). Multiple browsers can run simultaneously."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "go_to | search | click | type | scroll | fill_form | smart_click | smart_type | get_text | get_url | press | new_tab | close_tab | screenshot | back | forward | reload | switch | list_browsers | close | close_all"},
                "browser":     {"type": "STRING", "description": "Target browser: chrome | edge | firefox | opera | operagx | brave | vivaldi | safari. Omit to use the currently active browser."},
                "url":         {"type": "STRING", "description": "URL for go_to / new_tab action"},
                "query":       {"type": "STRING", "description": "Search query for search action"},
                "engine":      {"type": "STRING", "description": "Search engine: google | bing | duckduckgo | yandex (default: google)"},
                "selector":    {"type": "STRING", "description": "CSS selector for click/type"},
                "text":        {"type": "STRING", "description": "Text to click or type"},
                "description": {"type": "STRING", "description": "Element description for smart_click/smart_type"},
                "direction":   {"type": "STRING", "description": "up | down for scroll"},
                "amount":      {"type": "INTEGER", "description": "Scroll amount in pixels (default: 500)"},
                "key":         {"type": "STRING", "description": "Key name for press action (e.g. Enter, Escape, F5)"},
                "path":        {"type": "STRING", "description": "Save path for screenshot"},
                "incognito":   {"type": "BOOLEAN", "description": "Open in private/incognito mode"},
                "clear_first": {"type": "BOOLEAN", "description": "Clear field before typing (default: true)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "file_controller",
        "description": "Manages files and folders: list, create, delete, move, copy, rename, read, write, find, disk usage.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "list | create_file | create_folder | delete | move | copy | rename | read | write | find | largest | disk_usage | organize_desktop | info"},
                "path":        {"type": "STRING", "description": "File/folder path or shortcut: desktop, downloads, documents, home"},
                "destination": {"type": "STRING", "description": "Destination path for move/copy"},
                "new_name":    {"type": "STRING", "description": "New name for rename"},
                "content":     {"type": "STRING", "description": "Content for create_file/write"},
                "name":        {"type": "STRING", "description": "File name to search for"},
                "extension":   {"type": "STRING", "description": "File extension to search (e.g. .pdf)"},
                "count":       {"type": "INTEGER", "description": "Number of results for largest"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "desktop_control",
        "description": "Controls the desktop: wallpaper, organize, clean, list, stats.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "wallpaper | wallpaper_url | organize | clean | list | stats | task"},
                "path":   {"type": "STRING", "description": "Image path for wallpaper"},
                "url":    {"type": "STRING", "description": "Image URL for wallpaper_url"},
                "mode":   {"type": "STRING", "description": "by_type or by_date for organize"},
                "task":   {"type": "STRING", "description": "Natural language desktop task"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "code_helper",
        "description": "Writes, edits, explains, runs, or builds code files.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "write | edit | explain | run | build | auto (default: auto)"},
                "description": {"type": "STRING", "description": "What the code should do or what change to make"},
                "language":    {"type": "STRING", "description": "Programming language (default: python)"},
                "output_path": {"type": "STRING", "description": "Where to save the file"},
                "file_path":   {"type": "STRING", "description": "Path to existing file for edit/explain/run/build"},
                "code":        {"type": "STRING", "description": "Raw code string for explain"},
                "args":        {"type": "STRING", "description": "CLI arguments for run/build"},
                "timeout":     {"type": "INTEGER", "description": "Execution timeout in seconds (default: 30)"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "dev_agent",
        "description": "Builds complete multi-file projects from scratch: plans, writes files, installs deps, opens VSCode, runs and fixes errors.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "description":  {"type": "STRING", "description": "What the project should do"},
                "language":     {"type": "STRING", "description": "Programming language (default: python)"},
                "project_name": {"type": "STRING", "description": "Optional project folder name"},
                "timeout":      {"type": "INTEGER", "description": "Run timeout in seconds (default: 30)"},
            },
            "required": ["description"]
        }
    },
    {
        "name": "agent_task",
        "description": (
            "Executes complex multi-step tasks requiring multiple different tools. "
            "Examples: 'research X and save to file', 'find and organize files'. "
            "DO NOT use for single commands. NEVER use for Steam/Epic — use game_updater."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "goal":     {"type": "STRING", "description": "Complete description of what to accomplish"},
                "priority": {"type": "STRING", "description": "low | normal | high (default: normal)"}
            },
            "required": ["goal"]
        }
    },
    {
        "name": "computer_control",
        "description": "Direct computer control: type, click, hotkeys, scroll, move mouse, screenshots, find elements on screen.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":      {"type": "STRING", "description": "type | smart_type | click | double_click | right_click | hotkey | press | scroll | move | copy | paste | screenshot | wait | clear_field | focus_window | screen_find | screen_click | random_data | user_data"},
                "text":        {"type": "STRING", "description": "Text to type or paste"},
                "x":           {"type": "INTEGER", "description": "X coordinate"},
                "y":           {"type": "INTEGER", "description": "Y coordinate"},
                "keys":        {"type": "STRING", "description": "Key combination e.g. 'ctrl+c'"},
                "key":         {"type": "STRING", "description": "Single key e.g. 'enter'"},
                "direction":   {"type": "STRING", "description": "up | down | left | right"},
                "amount":      {"type": "INTEGER", "description": "Scroll amount (default: 3)"},
                "seconds":     {"type": "NUMBER",  "description": "Seconds to wait"},
                "title":       {"type": "STRING",  "description": "Window title for focus_window"},
                "description": {"type": "STRING",  "description": "Element description for screen_find/screen_click"},
                "type":        {"type": "STRING",  "description": "Data type for random_data"},
                "field":       {"type": "STRING",  "description": "Field for user_data: name|email|city"},
                "clear_first": {"type": "BOOLEAN", "description": "Clear field before typing (default: true)"},
                "path":        {"type": "STRING",  "description": "Save path for screenshot"},
            },
            "required": ["action"]
        }
    },
    {
        "name": "game_updater",
        "description": (
            "THE ONLY tool for ANY Steam or Epic Games request. "
            "Use for: installing, downloading, updating games, listing installed games, "
            "checking download status, scheduling updates. "
            "ALWAYS call directly for any Steam/Epic/game request. "
            "NEVER use agent_task, browser_control, or web_search for Steam/Epic."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action":    {"type": "STRING",  "description": "update | install | list | download_status | schedule | cancel_schedule | schedule_status (default: update)"},
                "platform":  {"type": "STRING",  "description": "steam | epic | both (default: both)"},
                "game_name": {"type": "STRING",  "description": "Game name (partial match supported)"},
                "app_id":    {"type": "STRING",  "description": "Steam AppID for install (optional)"},
                "hour":      {"type": "INTEGER", "description": "Hour for scheduled update 0-23 (default: 3)"},
                "minute":    {"type": "INTEGER", "description": "Minute for scheduled update 0-59 (default: 0)"},
                "shutdown_when_done": {"type": "BOOLEAN", "description": "Shut down PC when download finishes"},
            },
            "required": []
        }
    },
    {
        "name": "flight_finder",
        "description": "Searches Google Flights and speaks the best options.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "origin":      {"type": "STRING",  "description": "Departure city or airport code"},
                "destination": {"type": "STRING",  "description": "Arrival city or airport code"},
                "date":        {"type": "STRING",  "description": "Departure date (any format)"},
                "return_date": {"type": "STRING",  "description": "Return date for round trips"},
                "passengers":  {"type": "INTEGER", "description": "Number of passengers (default: 1)"},
                "cabin":       {"type": "STRING",  "description": "economy | premium | business | first"},
                "save":        {"type": "BOOLEAN", "description": "Save results to Notepad"},
            },
            "required": ["origin", "destination", "date"]
        }
    },
    {
        "name": "shutdown_jarvis",
        "description": (
            "Shuts down the assistant completely. "
            "Call this when the user expresses intent to end the conversation, "
            "close the assistant, say goodbye, or stop Jarvis. "
            "The user can say this in ANY language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {},
        }
    },
    {
        "name": "file_processor",
        "description": (
            "Processes any file that the user has uploaded or dropped onto the interface. "
            "Use this when the user refers to an uploaded file and wants an action on it. "
            "Supports: images (describe/ocr/resize/compress/convert), "
            "PDFs (summarize/extract_text/to_word), "
            "Word docs & text files (summarize/fix/reformat/translate), "
            "CSV/Excel (analyze/stats/filter/sort/convert), "
            "JSON/XML (validate/format/analyze), "
            "code files (explain/review/fix/optimize/run/document/test), "
            "audio (transcribe/trim/convert/info), "
            "video (trim/extract_audio/extract_frame/compress/transcribe/info), "
            "archives (list/extract), "
            "presentations (summarize/extract_text). "
            "ALWAYS call this tool when a file has been uploaded and the user gives a command about it. "
            "If the user's command is ambiguous, pick the most logical action for that file type."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "file_path": {
                    "type": "STRING",
                    "description": "Full path to the uploaded file. Leave empty to use the currently uploaded file."
                },
                "action": {
                    "type": "STRING",
                    "description": (
                        "What to do with the file. Examples by type:\n"
                        "image: describe | ocr | resize | compress | convert | info\n"
                        "pdf: summarize | extract_text | to_word | info\n"
                        "docx/txt: summarize | fix | reformat | translate_hint | word_count | to_bullet\n"
                        "csv/excel: analyze | stats | filter | sort | convert | info\n"
                        "json: validate | format | analyze | to_csv\n"
                        "code: explain | review | fix | optimize | run | document | test\n"
                        "audio: transcribe | trim | convert | info\n"
                        "video: trim | extract_audio | extract_frame | compress | transcribe | info | convert\n"
                        "archive: list | extract\n"
                        "pptx: summarize | extract_text | analyze"
                    )
                },
                "instruction": {
                    "type": "STRING",
                    "description": "Free-form instruction if action doesn't cover it. E.g. 'translate this to Turkish', 'find all email addresses'"
                },
                "format": {
                    "type": "STRING",
                    "description": "Target format for conversion. E.g. 'mp3', 'pdf', 'csv', 'png'"
                },
                "width":     {"type": "INTEGER", "description": "Target width for image resize"},
                "height":    {"type": "INTEGER", "description": "Target height for image resize"},
                "scale":     {"type": "NUMBER",  "description": "Scale factor for image resize (e.g. 0.5)"},
                "quality":   {"type": "INTEGER", "description": "Quality 1-100 for image/video compress"},
                "start":     {"type": "STRING",  "description": "Start time for trim: seconds or HH:MM:SS"},
                "end":       {"type": "STRING",  "description": "End time for trim: seconds or HH:MM:SS"},
                "timestamp": {"type": "STRING",  "description": "Timestamp for video frame extraction HH:MM:SS"},
                "column":    {"type": "STRING",  "description": "Column name for CSV filter/sort"},
                "value":     {"type": "STRING",  "description": "Filter value for CSV filter"},
                "condition": {"type": "STRING",  "description": "Filter condition: equals|contains|gt|lt"},
                "ascending": {"type": "BOOLEAN", "description": "Sort order for CSV sort (default: true)"},
                "save":      {"type": "BOOLEAN", "description": "Save result to file (default: true)"},
                "destination": {"type": "STRING", "description": "Output folder for archive extract"},
            },
            "required": []
        }
    },
    {
        "name": "save_memory",
        "description": (
            "Save an important personal fact about the user to long-term memory. "
            "Call this silently whenever the user reveals something worth remembering: "
            "name, age, city, job, preferences, hobbies, relationships, projects, or future plans. "
            "Do NOT call for: weather, reminders, searches, or one-time commands. "
            "Do NOT announce that you are saving — just call it silently. "
            "Values must be in English regardless of the conversation language."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "category": {
                    "type": "STRING",
                    "description": (
                        "identity — name, age, birthday, city, job, language, nationality | "
                        "preferences — favorite food/color/music/film/game/sport, hobbies | "
                        "projects — active projects, goals, things being built | "
                        "relationships — friends, family, partner, colleagues | "
                        "wishes — future plans, things to buy, travel dreams | "
                        "notes — habits, schedule, anything else worth remembering"
                    )
                },
                "key":   {"type": "STRING", "description": "Short snake_case key (e.g. name, favorite_food, sister_name)"},
                "value": {"type": "STRING", "description": "Concise value in English (e.g. Fatih, pizza, older sister)"},
            },
            "required": ["category", "key", "value"]
        }
    },
    {
        "name": "esegui_compito",
        "description": (
            "Esegue un COMPITO OPERATIVO tramite il motore Groq. "
            "USA SEMPRE questo strumento quando l'utente chiede di: "
            "creare un file o una cartella; creare un documento Word (.docx) o PDF; "
            "mettere o riprodurre una canzone (o cambiarla/metterne un'altra), "
            "fermare la musica ('stop') o riavviarla da capo ('da capo'); aprire un'applicazione; "
            "riassumere un file (PDF, Word o testo); organizzare il desktop per tipo; "
            "regolare il volume o la luminosita'; impostare un promemoria; "
            "spostare, copiare, rinominare, eliminare (nel cestino) o cercare file. "
            "Passa il compito completo in italiano, con tutti i dettagli (cosa fare, "
            "nome del file, contenuto, dove salvarlo) e scegli il modello Groq adatto. "
            "NON usare gli altri strumenti per questi compiti."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "task": {
                    "type": "STRING",
                    "description": "Il compito completo da eseguire, in italiano, con tutti i dettagli."
                },
                "groq_model": {
                    "type": "STRING",
                    "description": (
                        "Modello Groq (questi compiti usano strumenti, quindi NON usare l'8b): "
                        "'llama-3.3-70b-versatile' per quasi tutto (default); "
                        "'meta-llama/llama-4-scout-17b-16e-instruct' solo per documenti lunghi o riassunti."
                    )
                }
            },
            "required": ["task"]
        }
    },
]


# I compiti operativi affidabili passano TUTTI dal motore Groq tramite
# 'esegui_compito'. Rimuoviamo i vecchi tool doppioni di Mark-XXXIX cosi'
# Gemini non ha alternative e usa sempre la strada affidabile. Restano solo
# i tool "fragili" (visione, browser, automazione…), piu' i casi speciali
# (shutdown, save_memory) ed esegui_compito. Le info passano dalla ricerca
# Google integrata.
_TOOLS_DISMESSI = {
    "open_app", "web_search", "weather_report", "reminder", "youtube_video",
    "computer_settings", "file_controller", "desktop_control", "agent_task",
    "file_processor",
}
TOOL_DECLARATIONS = [t for t in TOOL_DECLARATIONS if t["name"] not in _TOOLS_DISMESSI]


# -------------------------------------------------------------------
# Live session
# -------------------------------------------------------------------

class JarvisLive:
    def __init__(self, ui: JarvisUI, api_key: str):
        self.ui             = ui
        self.api_key        = api_key
        self.session        = None
        self.audio_in_queue = None
        self.out_queue      = None
        self._loop          = None
        self._is_speaking   = False
        self._speaking_lock = threading.Lock()
        self.ui.on_text_command = self._on_text_command
        self._turn_done_event: asyncio.Event | None = None
        # Async lock that guards mutations of the turn-done event so two
        # coroutines never race on set/clear during overlapping turns.
        self._turn_done_lock: asyncio.Lock | None = None
        self._settings = get_settings()
        # Task in corso per l'esecuzione dei tool (Groq in sottofondo): tenerne
        # un riferimento evita che vengano garbage-collected prima di finire.
        self._tool_tasks: set = set()

    def _on_text_command(self, text: str):
        if not self._loop or not self.session:
            return
        asyncio.run_coroutine_threadsafe(
            self.session.send_client_content(
                turns={"parts": [{"text": text}]},
                turn_complete=True
            ),
            self._loop
        )

    def set_speaking(self, value: bool):
        with self._speaking_lock:
            self._is_speaking = value
        if value:
            self.ui.set_state("SPEAKING")
        elif not self.ui.muted:
            self.ui.set_state("LISTENING")

    def speak(self, text: str):
        if not self._loop or not self.session:
            return
        asyncio.run_coroutine_threadsafe(
            self.session.send_client_content(
                turns={"parts": [{"text": text}]},
                turn_complete=True
            ),
            self._loop
        )

    def speak_error(self, tool_name: str, error: str):
        short = str(error)[:120]
        self.ui.write_log(f"ERR: {tool_name} — {short}")
        self.speak(f"Sir, {tool_name} encountered an error. {short}")

    def _build_config(self) -> types.LiveConnectConfig:
        memory     = load_memory()
        mem_str    = format_memory_for_prompt(memory)
        sys_prompt = _load_system_prompt()

        now      = datetime.now()
        time_str = now.strftime("%A, %B %d, %Y — %I:%M %p")
        time_ctx = (
            f"[CURRENT DATE & TIME]\n"
            f"Right now it is: {time_str}\n"
            f"Use this to calculate exact times for reminders.\n\n"
        )

        routing_ctx = (
            "[ROUTING — HOW TO WORK]\n"
            "You are the VOICE of the JarvisOrange assistant. ALWAYS reply in the "
            "SAME LANGUAGE the user is speaking (Italian to an Italian user, English "
            "to an English user, and so on).\n"
            "- INFORMATION QUESTIONS (weather, prices, news, facts, recent events): "
            "answer YOURSELF using the built-in GOOGLE SEARCH to give up-to-date "
            "information. Do NOT use 'esegui_compito' for information.\n"
            "- SMALL TALK and general explanations: answer directly by voice.\n"
            "- OPERATIONAL TASKS (create files or folders, Word/PDF documents, play "
            "or change/stop music, open apps, set reminders, manage files): ALWAYS "
            "call the tool 'esegui_compito'. In the 'task' field include ALL the "
            "details of the user's request WITHOUT shortening (exact topic, requested "
            "length or number of pages, tone/style, file name and where to save it), "
            "written in the user's language. Example: instead of 'make a history "
            "pdf', pass 'create a detailed 3-page PDF about ancient Roman history, "
            "well written, save it on the desktop as roman_history.pdf'. "
            "Use the model 'meta-llama/llama-4-scout-17b-16e-instruct' for long "
            "documents or summaries, otherwise 'llama-3.3-70b-versatile'. Then report "
            "the result by voice.\n"
            "- IMPORTANT: to play/open songs or videos on YouTube ALWAYS use "
            "'esegui_compito'. NEVER use 'browser_control' for YouTube (it would open "
            "a wrong search page). Call only ONE tool per request.\n\n"
        )

        parts = [time_ctx, routing_ctx]
        if mem_str:
            parts.append(mem_str)
        parts.append(sys_prompt)

        return types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            output_audio_transcription={},
            input_audio_transcription={},
            system_instruction="\n".join(parts),
            tools=[
                {"function_declarations": TOOL_DECLARATIONS},
                {"google_search": {}},
            ],
            session_resumption=types.SessionResumptionConfig(),
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=get_voice()
                    )
                )
            ),
        )

    async def _execute_tool(self, fc) -> types.FunctionResponse:
        name = fc.name
        args = dict(fc.args or {})

        logger.info("[JARVIS] tool=%s args=%s", name, args)
        self.ui.set_state("THINKING")

        # save_memory is handled inline because it has no side effects beyond
        # the local JSON store.
        if name == "save_memory":
            category = args.get("category", "notes")
            key      = args.get("key", "")
            value    = args.get("value", "")
            if key and value:
                update_memory({category: {key: {"value": value}}})
                logger.info("[Memory] save_memory: %s/%s = %s", category, key, value)
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": "ok", "silent": True}
            )

        if name == "shutdown_jarvis":
            self.ui.write_log("SYS: Shutdown requested.")
            self.speak("Goodbye, sir.")

            def _shutdown():
                import os, time
                time.sleep(1)
                try:
                    from groq_engine.tools import pulisci_musica
                    pulisci_musica()
                except Exception:
                    pass
                os._exit(0)

            threading.Thread(target=_shutdown, daemon=True).start()
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": "Shutdown initiated."}
            )

        # esegui_compito: smista il compito al motore Groq (Groq fa).
        if name == "esegui_compito":
            task  = (args.get("task") or "").strip()
            model = (args.get("groq_model") or "").strip() or "llama-3.3-70b-versatile"
            if not task:
                result = "Empty task."
            else:
                try:
                    from groq_engine import esegui_compito as _run_groq
                    loop = asyncio.get_event_loop()
                    result = await loop.run_in_executor(
                        None, lambda: _run_groq(task, model)
                    )
                except Exception as e:
                    result = f"Groq engine error: {e}"
                    logger.exception("[JARVIS] esegui_compito failed")
            if not self.ui.muted:
                self.ui.set_state("LISTENING")
            logger.info("[JARVIS] esegui_compito -> %s", str(result)[:80])
            return types.FunctionResponse(
                id=fc.id, name=name,
                response={"result": result}
            )

        handler = _actions.REGISTRY.get(name)
        result = "Done."
        if handler is None:
            result = f"Unknown tool: {name}"
            logger.error("[JARVIS] %s", result)
        else:
            try:
                # Handlers are sync; run on a worker thread to avoid blocking
                # the event loop. They receive a kwargs bundle so individual
                # signatures can pick what they need.
                loop = asyncio.get_event_loop()
                result = await loop.run_in_executor(
                    None,
                    lambda: handler(
                        parameters=args,
                        player=self.ui,
                        speak=self.speak,
                    )
                ) or "Done."
            except Exception as e:
                result = f"Tool '{name}' failed: {e}"
                logger.exception("[JARVIS] tool '%s' failed", name)
                self.speak_error(name, e)

        if not self.ui.muted:
            self.ui.set_state("LISTENING")

        logger.info("[JARVIS] %s -> %s", name, str(result)[:80])
        return types.FunctionResponse(
            id=fc.id, name=name,
            response={"result": result}
        )

    async def _send_realtime(self):
        while True:
            msg = await self.out_queue.get()
            await self.session.send_realtime_input(media=msg)

    async def _listen_audio(self):
        logger.info("[JARVIS] Mic started")
        loop = asyncio.get_event_loop()

        def callback(indata, frames, time_info, status):
            with self._speaking_lock:
                jarvis_speaking = self._is_speaking
            if not jarvis_speaking and not self.ui.muted:
                data = indata.tobytes()
                loop.call_soon_threadsafe(
                    self.out_queue.put_nowait,
                    {"data": data, "mime_type": "audio/pcm"}
                )

        try:
            with sd.InputStream(
                samplerate=self._settings.audio_tx_rate,
                channels=CHANNELS,
                dtype="int16",
                blocksize=self._settings.audio_chunk_bytes,
                callback=callback,
            ):
                logger.info("[JARVIS] Mic stream open")
                while True:
                    await asyncio.sleep(0.1)
        except Exception as e:
            logger.exception("[JARVIS] Mic failure: %s", e)
            raise

    async def _receive_audio(self):
        logger.info("[JARVIS] Recv started")
        out_buf, in_buf = [], []

        try:
            while True:
                async for response in self.session.receive():

                    if response.data:
                        async with self._turn_done_lock:
                            if self._turn_done_event and self._turn_done_event.is_set():
                                self._turn_done_event.clear()
                        self.audio_in_queue.put_nowait(response.data)

                    if response.server_content:
                        sc = response.server_content

                        if sc.output_transcription and sc.output_transcription.text:
                            txt = _clean_transcript(sc.output_transcription.text)
                            if txt:
                                out_buf.append(txt)

                        if sc.input_transcription and sc.input_transcription.text:
                            txt = _clean_transcript(sc.input_transcription.text)
                            if txt:
                                in_buf.append(txt)

                        if sc.turn_complete:
                            async with self._turn_done_lock:
                                if self._turn_done_event:
                                    self._turn_done_event.set()

                            full_in = " ".join(in_buf).strip()
                            if full_in:
                                self.ui.write_log(f"You: {full_in}")
                            in_buf = []

                            full_out = " ".join(out_buf).strip()
                            if full_out:
                                self.ui.write_log(f"Jarvis: {full_out}")
                            out_buf = []

                    if response.tool_call:
                        # Esegui i tool in un task SEPARATO: cosi' questo loop
                        # continua a leggere la sessione e la voce non si blocca
                        # durante un compito lungo del motore Groq.
                        fcs = list(response.tool_call.function_calls)
                        for fc in fcs:
                            logger.info("[JARVIS] tool_call %s", fc.name)
                        t = asyncio.create_task(self._handle_tool_calls(fcs))
                        self._tool_tasks.add(t)
                        t.add_done_callback(self._tool_tasks.discard)
        except Exception as e:
            logger.exception("[JARVIS] Recv loop failure: %s", e)
            raise

    async def _handle_tool_calls(self, function_calls):
        """Esegue i tool fuori dal loop di ricezione e poi invia le risposte."""
        fn_responses = []
        for fc in function_calls:
            try:
                fr = await self._execute_tool(fc)
            except Exception as e:
                logger.exception("[JARVIS] tool '%s' crashed", fc.name)
                fr = types.FunctionResponse(
                    id=fc.id, name=fc.name,
                    response={"result": f"Error during the task: {e}"}
                )
            fn_responses.append(fr)
        try:
            await self.session.send_tool_response(function_responses=fn_responses)
        except Exception as e:
            logger.exception("[JARVIS] send_tool_response failed: %s", e)

    async def _play_audio(self):
        logger.info("[JARVIS] Play started")

        stream = sd.RawOutputStream(
            samplerate=self._settings.audio_rx_rate,
            channels=CHANNELS,
            dtype="int16",
            blocksize=self._settings.audio_chunk_bytes,
        )
        stream.start()

        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(
                        self.audio_in_queue.get(),
                        timeout=0.1
                    )
                except asyncio.TimeoutError:
                    async with self._turn_done_lock:
                        turn_done = (
                            self._turn_done_event is not None
                            and self._turn_done_event.is_set()
                        )
                    if turn_done and self.audio_in_queue.empty():
                        self.set_speaking(False)
                        async with self._turn_done_lock:
                            if self._turn_done_event:
                                self._turn_done_event.clear()
                    continue
                self.set_speaking(True)
                await asyncio.to_thread(stream.write, chunk)
        except Exception as e:
            logger.exception("[JARVIS] Play loop failure: %s", e)
            raise
        finally:
            self.set_speaking(False)
            stream.stop()
            stream.close()

    async def _connect_once(self):
        """Open a Live session and run all four tasks until it drops."""
        client = genai.Client(
            api_key=self.api_key,
            http_options={"api_version": "v1beta"}
        )

        logger.info("[JARVIS] Connecting to Gemini Live")
        self.ui.set_state("THINKING")
        config = self._build_config()

        async with (
            client.aio.live.connect(model=self._settings.gemini_model, config=config) as session,
            asyncio.TaskGroup() as tg,
        ):
            self.session          = session
            self._loop            = asyncio.get_event_loop()
            self.audio_in_queue   = asyncio.Queue()
            self.out_queue        = asyncio.Queue(maxsize=10)
            self._turn_done_event = asyncio.Event()
            self._turn_done_lock  = asyncio.Lock()

            logger.info("[JARVIS] Connected.")
            self.ui.set_state("LISTENING")
            self.ui.write_log("SYS: JARVIS online.")

            tg.create_task(self._send_realtime())
            tg.create_task(self._listen_audio())
            tg.create_task(self._receive_audio())
            tg.create_task(self._play_audio())

    async def run(self):
        settings = self._settings
        # Use core.retry.with_reconnect for backoff. We pass a connect_fn
        # that runs one full session; if it returns or raises a transient
        # error, with_reconnect handles backoff and reissues.
        async def _connect():
            await self._connect_once()

        async for _ in with_reconnect(
            _connect,
            max_attempts=settings.max_reconnect_attempts,
            base=settings.reconnect_backoff_base,
            cap=settings.reconnect_backoff_cap,
        ):
            # _connect runs until the session drops; once it returns we
            # rely on with_reconnect to back off and retry.
            self.set_speaking(False)
            self.ui.set_state("THINKING")
            logger.info("[JARVIS] Session ended; reconnect handled by with_reconnect.")


# -------------------------------------------------------------------
# Boot
# -------------------------------------------------------------------

# Le chiavi API (Gemini + Groq) sono gestite da config/keys.py:
# alla prima accensione vengono chieste nel terminale e salvate in
# chiaro in config/keys.json. Niente master password, niente cifratura.


def main():
    logger.info("JarvisOrange boot")
    settings = get_settings()
    logger.info("Settings: model=%s voice=%s", settings.gemini_model, settings.gemini_voice)

    gemini_key, groq_key = ensure_keys()
    from core.api_key import set_api_key, set_groq_key
    set_api_key(gemini_key)
    set_groq_key(groq_key)
    api_key = gemini_key
    logger.info("Chiavi API caricate (Gemini + Groq). Avvio thread UI.")

    # Allo spegnimento (chiusura finestra / uscita normale) cancella i brani
    # audio scaricati. Per il comando "spegniti" (os._exit) la pulizia viene
    # chiamata esplicitamente nel gestore di shutdown_jarvis.
    from groq_engine.tools import pulisci_musica
    atexit.register(pulisci_musica)

    ui = JarvisUI("face.png")

    def runner():
        ui.wait_for_api_key()
        jarvis = JarvisLive(ui, api_key=api_key)
        try:
            asyncio.run(jarvis.run())
        except KeyboardInterrupt:
            logger.info("Shutting down (KeyboardInterrupt)")
        except ABORT_ERRORS as exc:
            logger.error("Fatal Gemini error, exiting: %s", exc)
        except Exception:
            logger.exception("Live runner crashed")

    threading.Thread(target=runner, daemon=True).start()
    ui.root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logger.exception("Fatal error in main()")
        traceback.print_exc()
        sys.exit(1)
