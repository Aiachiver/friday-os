"""Deterministic commands: run explicitly requested tasks without an AI API."""

from __future__ import annotations

import ast
import operator
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from app.core.privacy import contains_likely_secret

APP_ALIASES = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe",
    "chrome": "chrome", "google chrome": "chrome", "edge": "msedge", "browser": "msedge",
    "spotify": "spotify", "vscode": "code", "vs code": "code", "visual studio code": "code",
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "paint": "mspaint.exe",
    "task manager": "taskmgr.exe", "word": "winword.exe", "excel": "excel.exe",
    "powerpoint": "powerpnt.exe",
}
SITES = {
    "youtube": "https://www.youtube.com/", "google": "https://www.google.com/",
    "github": "https://github.com/", "gmail": "https://mail.google.com/",
    "whatsapp": "https://web.whatsapp.com/", "spotify web": "https://open.spotify.com/",
}
_FOLDER_NAMES = {"desktop": "Desktop", "documents": "Documents", "downloads": "Downloads", "pictures": "Pictures"}
_COMMAND_PREFIX = re.compile(r"^(?:(?:hey|ok|okay)\s+)?(?:friday|फ्राइडे|फ्राईडे)[,\s:]+", re.I)


@dataclass(frozen=True)
class LocalCommand:
    tool: str = ""
    arguments: dict[str, Any] = field(default_factory=dict)
    confirmation: bool = False
    reply: str = ""
    announce: str = ""


def command_text(text: str) -> str:
    raw = _COMMAND_PREFIX.sub("", text.strip())
    return re.sub(r"^please\s+", "", raw, flags=re.I).strip()


def _alias(value: str) -> str:
    return " ".join(value.strip(" .!?।").casefold().split())


def _path(value: str) -> str:
    value = value.strip().strip('"').strip("'")
    if value.casefold() in _FOLDER_NAMES:
        name = _FOLDER_NAMES[value.casefold()]
        local = Path.home() / name
        # Common Windows redirected folders live under OneDrive.
        redirected = Path.home() / "OneDrive" / name
        return str(redirected if not local.exists() and redirected.exists() else local)
    return value


def _web_search(site: str, query: str) -> LocalCommand:
    query = query.strip()
    if not query or len(query) > 500:
        return LocalCommand(reply="Please give a shorter search query.")
    url = {
        "google": lambda: "https://www.google.com/search?" + urlencode({"q": query}),
        "youtube": lambda: "https://www.youtube.com/results?" + urlencode({"search_query": query}),
        "github": lambda: "https://github.com/search?" + urlencode({"q": query}),
        "spotify": lambda: "https://open.spotify.com/search/" + quote(query, safe=""),
    }[site]()
    return LocalCommand("open_web_page", {"url": url}, announce="Opened the search results.")


def _reminder(text: str, amount: str, unit: str, now: datetime) -> LocalCommand:
    n = int(amount)
    minutes = n * (60 if unit.lower().startswith("hour") else 1440 if unit.lower().startswith("day") else 1)
    if not 1 <= minutes <= 525600:
        return LocalCommand(reply="Choose a reminder between one minute and one year from now.")
    due = now + timedelta(minutes=minutes)
    return LocalCommand("add_reminder", {"text": text.strip(), "due_at_iso": due.isoformat()},
                        announce=f"Reminder set for {due.strftime('%I:%M %p')}.")


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}


def _calculate(expression: str) -> str:
    if len(expression) > 100:
        return "That calculation is too long."
    try:
        def walk(node: ast.AST) -> float:
            if isinstance(node, ast.Constant) and type(node.value) in {float, int}:
                value = float(node.value)
            elif isinstance(node, ast.BinOp) and type(node.op) in _OPS:
                value = _OPS[type(node.op)](walk(node.left), walk(node.right))
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
                value = walk(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
            else:
                raise ValueError
            if not -1e15 <= value <= 1e15:
                raise ValueError
            return value
        return f"The answer is {walk(ast.parse(expression, mode='eval').body):.12g}."
    except (SyntaxError, ValueError, OverflowError, ZeroDivisionError, RecursionError):
        return "I can calculate ordinary arithmetic using +, -, *, / and parentheses."


HELP = (
    "Try: open Chrome; open YouTube; search YouTube for Java tutorial; "
    "search Spotify for a song; set volume to 50; brightness 70; battery status; "
    "find resume in Documents; read file C:\\path\\file.txt; "
    "note Study: revise Java; list notes; remind me in 10 minutes to study; "
    "list reminders; calculate 25 * 7; remember my name is Suraj. "
    "These commands work without a cloud AI. For general AI conversation, enable AI voice chat or use Ask AI."
)


def parse_local_command(text: str, *, now: datetime | None = None) -> LocalCommand | None:
    raw = command_text(text)
    if contains_likely_secret(raw) or re.match(
        r"^(?:remember|save|note|add note)\b.*\b(?:password|api key|access token|private key|client secret)\b",
        raw, re.I | re.S,
    ):
        return LocalCommand(reply="I won't store or send a possible credential. Use a password manager.")
    normalized = _alias(raw)
    if normalized in {"help", "local commands", "what can you do", "what can you do privately", "commands"}:
        return LocalCommand(reply=HELP)

    # Accept common English, Hinglish and Hindi launch syntax without
    # allowing arbitrary executable arguments or shell commands.
    opened = re.fullmatch(r"(?:(?:open|launch|start|खोलो)\s+(.+)|(.+?)\s+(?:kholo|khol do|open karo|open kr do|खोलो|खोल दो))", raw, re.I)
    if opened:
        value = (opened.group(1) or opened.group(2)).strip()
        name = re.sub(r"\s+(?:app|application|browser)$", "", _alias(value))
        name = {"क्रोम": "chrome", "यूट्यूब": "youtube", "स्पॉटिफाई": "spotify", "कैलकुलेटर": "calculator"}.get(name, name)
        if name in APP_ALIASES:
            return LocalCommand("open_application", {"name": APP_ALIASES[name]}, announce=f"Opened {name}.")
        if name in SITES:
            return LocalCommand("open_web_page", {"url": SITES[name]}, announce=f"Opened {name}.")
        if name in _FOLDER_NAMES or value.casefold().startswith("folder "):
            return LocalCommand("open_folder", {"path": _path(value[7:] if value.casefold().startswith("folder ") else value)},
                                announce="Opened the folder.")
        try:
            parsed = urlsplit(value)
            if parsed.scheme in {"http", "https"} and parsed.hostname and not (parsed.username or parsed.password):
                return LocalCommand("open_web_page", {"url": value}, announce="Opened the website.")
        except ValueError:
            pass

    search = re.fullmatch(r"(?:open (?:google|youtube|github|spotify) and )?search\s+(google|youtube|github|spotify)\s+(?:for\s+)?(.+)", raw, re.I)
    combined = re.fullmatch(r"open (google|youtube|github|spotify) and (?:search(?: for)?|play) (.+)", raw, re.I)
    if combined:
        return _web_search(combined.group(1).casefold(), combined.group(2))
    if search:
        return _web_search(search.group(1).casefold(), search.group(2))
    search = re.fullmatch(r"(?:search|look up|play)\s+(.+?)\s+(?:on|in)\s+(google|youtube|github|spotify)", raw, re.I)
    if search:
        return _web_search(search.group(2).casefold(), search.group(1))
    search = re.fullmatch(r"(?:google|youtube|spotify)\s+(?:par|pe)\s+(.+?)\s+(?:search karo|search karo please|dhundho|search kro|play karo)", raw, re.I)
    if search:
        return _web_search(raw.split()[0].casefold(), search.group(1))
    search = re.fullmatch(r"(?:google search|search the web for)\s+(.+)", raw, re.I)
    if search and not re.search(r"\s+in\s+", search.group(1), re.I):
        return _web_search("google", search.group(1))
    if normalized in {"play music", "play any music", "music chalao", "play a song"}:
        return _web_search("spotify", "music")

    level = re.fullmatch(
        r"(?:set\s+)?(volume|brightness|वॉल्यूम|ब्राइटनेस)(?:\s+to)?\s+(\d{1,3})(?:\s*(?:percent|%|प्रतिशत))?(?:\s+(?:kar do|karo|kr do|कर दो|करो))?",
        normalized,
    )
    if level:
        value = int(level.group(2))
        if value > 100:
            return LocalCommand(reply="Choose a level from 0 to 100.")
        device = "volume" if level.group(1) in {"volume", "वॉल्यूम"} else "brightness"
        return LocalCommand(f"set_{device}", {"percent": value}, announce=f"{device.capitalize()} set to {value} percent.")
    if normalized in {"mute", "mute volume", "volume mute"}:
        return LocalCommand("set_volume", {"percent": 0}, announce="Muted.")
    if normalized in {"system status", "system report", "battery status", "battery percentage", "how much battery",
                      "cpu usage", "ram usage", "check system", "battery kitni hai", "my system status"}:
        return LocalCommand("get_system_report")
    if normalized in {"running processes", "list processes", "list running processes"}:
        return LocalCommand("list_running_processes")
    power = {
        "lock pc": "lock_pc", "lock computer": "lock_pc", "sleep pc": "sleep_pc",
        "shutdown pc": "shutdown_pc", "shut down computer": "shutdown_pc",
        "restart pc": "restart_pc", "restart computer": "restart_pc",
    }
    if normalized in power:
        return LocalCommand(power[normalized], confirmation=True)
    close = re.fullmatch(r"close\s+(.+)", normalized)
    if close and close.group(1) in APP_ALIASES:
        return LocalCommand("close_application", {"name": APP_ALIASES[close.group(1)]}, confirmation=True)

    found = re.fullmatch(r"(?:find|search for)\s+(.+?)\s+in\s+(.+)", raw, re.I)
    if found:
        return LocalCommand("search_files", {"query": found.group(1).strip('" '), "root": _path(found.group(2))})
    for pattern, tool, announce, confirmation in [
        (r"read (?:file|text file)\s+(.+)", "read_file_content", "", False),
        (r"create folder\s+(.+)", "create_folder", "Created the folder.", False),
        (r"delete file\s+(.+)", "delete_file", "", True),
        (r"git status(?: in)?\s+(.+)", "git_status", "", False),
    ]:
        match = re.fullmatch(pattern, raw, re.I)
        if match:
            return LocalCommand(tool, {"path": _path(match.group(1))}, confirmation, announce=announce)

    if normalized in {"list notes", "show notes", "show my notes", "my notes"}:
        return LocalCommand("list_notes")
    note = re.fullmatch(r"(?:add (?:a )?note|save (?:a )?note|note|take (?:a )?note)\s+(.+)", raw, re.I | re.S)
    if note:
        body = note.group(1).strip()
        title, sep, content = body.partition(":")
        if not sep:
            title, content = body[:55], body
        return LocalCommand("add_note", {"title": title.strip()[:120], "content": content.strip()}, announce="I saved your note locally.")

    if normalized in {"list reminders", "show reminders", "my reminders", "show my reminders"}:
        return LocalCommand("list_reminders")
    remind = re.fullmatch(r"remind me in\s+(\d{1,5})\s+(minutes?|mins?|hours?|days?)\s+(?:to\s+)?(.+)", raw, re.I)
    if remind:
        return _reminder(remind.group(3), remind.group(1), remind.group(2), now or datetime.now())
    remind = re.fullmatch(r"remind me to\s+(.+?)\s+in\s+(\d{1,5})\s+(minutes?|mins?|hours?|days?)", raw, re.I)
    if remind:
        return _reminder(remind.group(1), remind.group(2), remind.group(3), now or datetime.now())

    calc = re.fullmatch(r"(?:calculate|compute|what is)\s+([\d\s()+*/%.\-]+)[?]?", raw, re.I)
    if calc:
        return LocalCommand(reply=_calculate(calc.group(1)))

    remember = re.fullmatch(r"remember(?: that)?\s+(.{1,80}?)\s*(?:=| is )\s*(.{1,2000})", raw, re.I | re.S)
    if remember:
        key, value = remember.groups()
        return LocalCommand("remember_fact", {"category": "personal", "key": key.strip(), "value": value.strip()},
                            announce="I'll remember that locally.")
    forget = re.fullmatch(r"forget\s+(.{1,80})", raw, re.I)
    if forget:
        return LocalCommand("forget_fact", {"category": "personal", "key": forget.group(1).strip()}, announce="Forgotten.")
    if normalized in {"take screenshot", "take a screenshot", "screenshot"}:
        return LocalCommand("take_screenshot", announce="Screenshot saved locally.")
    return None
