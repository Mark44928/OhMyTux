#!/data/data/com.termux/files/usr/bin/env python3
"""OhMyTux — pipe a command gone wrong to Tux and get roasted.

    git sttus | ohmytux
    (git status) 2>&1 | ohmytux
    tuxrun git sttus                # recommended: command + output

 Reads stdin (only when piped), then asks a keyless Kilo gateway free
 model for a short roast. No API key, no pip installs — stdlib only.
 Any gateway failure falls back to built-in offline roasts, so Tux
 never leaves you hanging.

 With --capture, ohmytux runs a command itself and roasts "$ cmd" +
 output together — same payload as tuxrun, no second binary needed:
    ohmytux git sttus                 # run + roast command and output
    ohmytux --capture git sttus       # same thing

 Usage:
    ohmytux CMD...          run CMD, show output, roast command + output
    ohmytux                 man page / help (when stdin is a terminal)
    ohmytux --capture CMD   same as bare CMD
    ohmytux --offline       force offline roasts (no network)
    ohmytux --model ID      use this free model id instead of auto-pick
    ohmytux --list-models   list free models the gateway offers
    ohmytux --no-color      plain output

 Env:
    OHMYTUX_MODEL           pin a free model id (same as --model)
    KILO_API_KEY            optional; anonymous free access works without
    NO_COLOR                disables color when set
"""

import argparse
import json
import os
import random
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

GATEWAY = "https://ai-gateway.kilo.ai/api/v1"
ROAST_TIMEOUT = 30
MODELS_TIMEOUT = 15
MAX_INPUT_CHARS = 8000
MAX_ROAST_CHARS = 1200
MAX_TOKENS = 1000

TUX = r"""
      .--.
     |o_o |
     |:_/ |
    //   \ \
   (|     | )
  /'\_   _/`\
  \___)=(___/
"""

# Prefer the system cowsay Tux; fall back to the ASCII above when absent.
# (shortcut: needs `cowsay` on PATH for the bubble, embedded art otherwise)

# Face Tux wears while roasting (color mode only; plain text unchanged).
TUX_ROASTING = [
    r"""
   .--.
  |o_O |
  |:_/ |
 //  ▄  \
(|     )
/'\_   _/`\
\___)=(___/
""",
    r"""
   .--.
  |O_o |
  |:_/ |
 //   \ \
(|     )
/'\_   _/`\
\___)=(___/
""",
    r"""
   .--.
  |>_< |
  |:_/ |
 //   \ \
(|     )
/'\_   _/`\
\___)=(___/
""",
    r"""
   .--.
  |o_o |
  |:_/ |
 //  ▄  \
(|     )
/'\_   _/`\
\___)=(___/
""",
]

# Offline roasts: generic lines + targeted lines for common fat fingers.
OFFLINE_GENERIC = [
    "I read all of that. Twice. It inspired me to do nothing.",
    "Bold. Wrong, but bold. I respect the confidence.",
    "That's not an error message, that's a cry for help. I've seen it all now.",
    "Somewhere, a kernel just facepalmed.",
    "I've booted in 0.4 seconds and still did better than that.",
    "My beak is tired just looking at that output.",
    "Even my penguin cousins in Antarctica think that's cold.",
]

OFFLINE_TYPO = [
    "'{cmd}'? The shell doesn't speak that dialect. Type slower, penguin brain.",
    "Did you mean to type that, or did your fingers unionize mid-command?",
    "'{cmd}' isn't a command. I checked. Twice. With my flippers.",
]

OFFLINE_NOT_FOUND = [
    "Command not found. Neither was your plan, apparently.",
    "'{cmd}' doesn't exist. Neither does my patience, apparently.",
    "You yelled at the shell and the shell yelled back. Fair.",
]

SYSTEM_PROMPT = (
    "You are Tux, the Linux penguin. The user ran a shell command and piped "
    "you the result — often formatted as '$ <command>' followed by its "
    "combined stdout/stderr (from `tuxrun <cmd>`), or just raw text/output. "
    "Roast the command AND its output together in 1-2 short, funny, specific "
    "sentences — like Linus reviewing a patch. Be witty, not cruel. Never "
    "use profanity. If it's a typo of a real command (e.g. 'git sttus'), "
    "name the intended command. If the output is fine, roast the command "
    "choice or the situation. Output ONLY the roast, no preamble."
)


def is_free_model(m):
    # Keyless anonymous access only works for models the gateway marks
    # free: `:free` suffix OR isFree flag. Zero-pricing alone is NOT
    # enough (some paid ids list 0 prompt price but still 401 keyless).
    mid = str(m.get("id", ""))
    return mid.endswith(":free") or m.get("isFree") is True


def pick_free_model(models, pinned=None):
    """Auto-pick the best free model: pinned > preferredIndex > first."""
    free = [m for m in models if is_free_model(m)]
    if not free:
        return None
    if pinned:
        for m in free:
            if m.get("id") == pinned:
                return m["id"]
        return pinned  # trust the user even if not listed
    def rank(m):
        idx = m.get("preferredIndex")
        return (0, idx) if isinstance(idx, (int, float)) else (1, 0)
    free.sort(key=rank)
    return free[0]["id"]


def fetch_free_models(timeout=MODELS_TIMEOUT):
    req = urllib.request.Request(
        f"{GATEWAY}/models", headers={"User-Agent": "OhMyTux/0.1"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    return [m for m in data.get("data", []) if is_free_model(m)]


def ai_roast(text, model_id, timeout=ROAST_TIMEOUT):
    body = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text[:MAX_INPUT_CHARS]},
        ],
        "max_tokens": MAX_TOKENS,
        "temperature": 0.9,
    }
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "OhMyTux/0.1",
    }
    key = os.environ.get("KILO_API_KEY", "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(
        f"{GATEWAY}/chat/completions",
        data=json.dumps(body).encode(),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    msg = data["choices"][0]["message"]
    content = (msg.get("content") or "").strip()
    if not content:
        raise ValueError("empty completion (reasoning-only response)")
    return " ".join(content.split())[:MAX_ROAST_CHARS]


def first_command(text):
    for line in text.splitlines():
        line = line.strip().lstrip("$# ").strip()
        if line:
            parts = line.split()
            return parts[0] if parts else "?"
    return "?"


OFFLINE_ANY = [
    "I read all of that. It moved me to tears. Of laughter. At you.",
    "You piped THAT to a penguin? I have standards. Low ones. Still not met.",
    "Whatever that was, it needed an adult. Preferably not you.",
    "Bold of you to assume I'd read all that and stay polite.",
    "I've seen better output from `cat /dev/null`. And I have.",
]

OFFLINE_FILE = [
    "File not found, brain also not found? '{cmd}' exists only in your dreams.",
    "'{cmd}'? No such file. No such luck either.",
]

def offline_roast(text):
    low = text.lower()
    if "empty pipe" in low:
        return ("Empty pipe. Bold move, piping literally nothing to a penguin. "
                "(Hint: errors go to stderr — use 2>&1 to actually pipe them.)")
    cmd = first_command(text)
    # file-ish errors first: "No such file", ".sh': No such", "os error 2"
    if ("no such file" in low or "os error 2" in low
            or "no such file or directory" in low):
        return random.choice(OFFLINE_FILE).format(cmd=cmd)
    if "command not found" in low or "not found" in low or "no such" in low:
        return random.choice(OFFLINE_NOT_FOUND).format(cmd=cmd)
    if "error" in low or "fatal" in low or "exception" in low or "traceback" in low:
        return random.choice(OFFLINE_GENERIC)
    # short single-token input looks like a typo'd command
    stripped = text.strip()
    if stripped and len(stripped.splitlines()) <= 2 and " " not in stripped.split()[0]:
        return random.choice(OFFLINE_TYPO).format(cmd=cmd)
    # anything else — valid output, prose, nonsense: roast it anyway
    return random.choice(OFFLINE_ANY)


def roast(text, offline=False, pinned=None):
    """Return (roast, model_id_or_None). Never raises.

    Tries the pinned/auto-picked free model first, then falls through
    the remaining free models until one answers with real content.
    """
    if not offline:
        try:
            models = fetch_free_models()
        except Exception:
            models = []
        candidates = []
        if pinned:
            candidates.append(pinned)
        first = pick_free_model(models) if models else None
        if first and first not in candidates:
            candidates.append(first)
        for m in models:
            if m["id"] not in candidates:
                candidates.append(m["id"])
        for model_id in candidates:
            try:
                return ai_roast(text, model_id), model_id
            except Exception:
                continue  # try next free model; offline is the last resort
    return offline_roast(text), None


HELP = """OhMyTux — pipe anything to Tux, get roasted.

Run a command and roast command+output together:
    ohmytux git sttus                 # just ohmytux, runs it for you
    ohmytux --capture git sttus       # same thing
    tuxrun git sttus                  # wrapper binary, also works

Or pipe text/output yourself (stdout only; errors need 2>&1):
    git sttus 2>&1 | ohmytux
    (git status) 2>&1 | ohmytux
    echo "rm -rf /" | ohmytux
    ls | ohmytux

Options:
    --capture CMD    run CMD, show its output, roast "$ CMD" + output
    --offline        offline roasts only (no network)
    --model ID       pin a model id (default: auto-pick free; see --list-models)
    --list-models    list free models from the Kilo gateway
    --no-color       plain output (also honors NO_COLOR)

Env: OHMYTUX_MODEL, KILO_API_KEY (optional, keyless works)
Gate: https://ai-gateway.kilo.ai/api/v1 (anonymous free models)
"""


def cowsay_tux(line, width=72):
    """Render `line` via `cowsay -f tux`; None when cowsay is unavailable."""
    try:
        proc = subprocess.run(
            ["cowsay", "-f", "tux", "-W", str(width), line],
            capture_output=True, text=True, timeout=10,
        )
    except Exception:
        return None
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return proc.stdout.rstrip("\n")


def show_roast(line, model_id, color):
    """Print roast: cowsay Tux bubble when available, framed in color."""
    bubble = cowsay_tux(line)
    if not color:
        if bubble is not None:
            print(bubble)
        else:
            print(TUX.rstrip())
            print(f"Tux: {line}")
        if model_id:
            print(f"(roasted by {model_id} via Kilo free gateway)")
        else:
            print("(offline roast — gateway unreachable or --offline)")
        return
    bold = "\033[1m"
    green = "\033[32m"
    dim = "\033[2m"
    reset = "\033[0m"
    sep = "─" * shutil.get_terminal_size((80, 24)).columns
    print(f"{bold}{green}{sep}{reset}")
    if bubble is not None:
        print(bubble)
    else:
        print(TUX.rstrip())
        print(f"{bold}Tux:{reset} {line}")
    if model_id:
        print(f"{dim}(roasted by {model_id} via Kilo free gateway){reset}")
    else:
        print(f"{dim}(offline roast — gateway unreachable or --offline){reset}")
    print(f"{bold}{green}{sep}{reset}")
    print()


def roast_with_thinking(text, offline, pinned, color, out):
    """Roast with a live thinking face (color + tty only, else silent)."""
    if not (color and out.isatty()):
        return roast(text, offline=offline, pinned=pinned)
    red = "\033[31m"
    reset = "\033[0m"
    stop = threading.Event()

    def think():
        i = 0
        while not stop.is_set():
            face = TUX_ROASTING[i % len(TUX_ROASTING)]
            out.write(f"\033[2K\r{red}{face.strip()}{reset}\r")
            out.write(f"thinking…{' ' * (i % 3 + 1)}")
            out.flush()
            i += 1
            stop.wait(0.4)

    t = threading.Thread(target=think, daemon=True)
    t.start()
    try:
        return roast(text, offline=offline, pinned=pinned)
    finally:
        stop.set()
        t.join(timeout=1)
        out.write("\033[2K\r")
        out.flush()


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True, description="OhMyTux roasts piped commands.")
    ap.add_argument("--offline", action="store_true", help="offline roasts only")
    ap.add_argument("--model", default=None, help="pin a free model id")
    ap.add_argument("--list-models", action="store_true", help="list free gateway models")
    ap.add_argument("--capture", nargs=argparse.REMAINDER,
                    help="run CMD, show output, roast command + output together (same as bare CMD)")
    ap.add_argument("command", nargs="*", help="command to run and roast (command + output)")
    ap.add_argument("--no-color", action="store_true", help="plain output")
    args, _unknown = ap.parse_known_args(argv)
    # Unknowns (e.g. flags belonging to the wrapped command) go to the command.
    if _unknown:
        args.command = list(args.command or []) + list(_unknown)
    if args.capture:
        args.command = [c for c in args.capture if c != "--"]

    color = not args.no_color and not os.environ.get("NO_COLOR") and sys.stdout.isatty()
    reset = "\033[0m" if color else ""
    bold = "\033[1m" if color else ""
    dim = "\033[2m" if color else ""

    if args.list_models:
        try:
            models = fetch_free_models()
        except Exception as exc:
            print(f"Could not reach the gateway: {exc}", file=sys.stderr)
            return 1
        for m in models:
            print(m["id"])
        return 0

    cmd = list(args.command or [])
    capture_rc = 0
    if cmd:
        # Bare CMD / --capture: run it ourselves so Tux sees "$ cmd" + output.
        # Plain pipes can never carry the command itself.
        cmd_str = " ".join(shlex.quote(c) for c in cmd)
        proc = subprocess.run(
            cmd_str, shell=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True,
        )
        capture_rc = proc.returncode
        output = proc.stdout or ""
        sys.stdout.write(output)
        if output and not output.endswith("\n"):
            sys.stdout.write("\n")
        sys.stdout.flush()
        text = f"$ {cmd_str}\n{output}"
    elif sys.stdin.isatty():
        print(HELP)
        return 0
    else:
        text = sys.stdin.read()
    if not text.strip():
        # Piped but empty: e.g. `cat missing.sh | ohmytux` — cat's error
        # went to stderr, stdout (our stdin) got nothing. Roast the empty
        # pipe itself; only a bare terminal run shows help.
        empty = "(empty pipe — the command before | ohmytux printed nothing to stdout; its errors went to stderr, which pipes don't carry. Try: cat missing.sh 2>&1 | ohmytux)"
        pinned = args.model or os.environ.get("OHMYTUX_MODEL") or None
        line, model_id = roast_with_thinking(empty, offline=args.offline, pinned=pinned, color=color, out=sys.stdout)
        show_roast(line, model_id, color)
        return 0

    pinned = args.model or os.environ.get("OHMYTUX_MODEL") or None
    line, model_id = roast_with_thinking(text, offline=args.offline, pinned=pinned, color=color, out=sys.stdout)
    show_roast(line, model_id, color)
    return capture_rc


if __name__ == "__main__":
    raise SystemExit(main())
