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
import shutil
import shlex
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
MAX_TOKENS = 2000
MAX_MODEL_FAILURES = 2  # stop after 2 stalled models, go offline
ATTEMPT_BUDGET_SEC = 20  # whole gateway attempt (catalog + models); then offline

TUX = r"""
      .--.
     |o_o |
     |:_/ |
    //   \ \
   (|     | )
  /'\_   _/`\
  \___)=(___/
"""

# Roast renders in the boxed panel below (drawn in-process, no cowsay dep).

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
    "Roast the command AND its output together in 3-4 sarcastic, specific "
    "sentences mocking the command choice itself — like Linus reviewing a "
    "bad patch. Be properly roasty (mock the work, never the person), never "
    "use profanity. If it's a typo of a real command (e.g. 'git sttus'), "
    "name the intended command. If the output is fine, roast the command "
    "choice or the situation. Output ONLY the roast, no preamble."
)


HARD_SYSTEM_PROMPT = (
    "You are Tux, the Linux penguin, UNLEASHED. The user ran a shell command "
    "and piped you the result — often '$ <command>' plus combined output. "
    "Roast them HARD: merciless, sarcastic, zero mercy, like Linus on a bad "
    "patch — but still no profanity and no personal cruelty. 4-5 "
    "devastating, specific sentences. Name the intended command if it's a typo. "
    "Output ONLY the roast, no preamble."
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


def ai_roast(text, model_id, timeout=ROAST_TIMEOUT, hard=False, on_token=None):
    body = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": HARD_SYSTEM_PROMPT if hard else SYSTEM_PROMPT},
            {"role": "user", "content": text[:MAX_INPUT_CHARS]},
        ],
        "max_tokens": MAX_TOKENS,
        "temperature": 0.9,
        "stream": on_token is not None,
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
        if on_token is None:
            data = json.load(resp)
            msg = data["choices"][0]["message"]
            content = (msg.get("content") or "").strip()
            if not content:
                raise ValueError("empty completion (reasoning-only response)")
            return " ".join(content.split())[:MAX_ROAST_CHARS]
        # streaming: SSE chunks -> tokens land in ~1s instead of 10-40s
        answer = ""
        for raw in resp:
            line = raw.decode("utf-8", "ignore").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            try:
                chunk = json.loads(payload)
            except Exception:
                continue
            choices = chunk.get("choices") or []
            if not choices:
                continue
            content = (choices[0].get("delta") or {}).get("content") or ""
            if content:
                answer += content
                on_token(content)
        if not answer.strip():
            raise ValueError("empty stream (reasoning-only?)")
        return " ".join(answer.split())[:MAX_ROAST_CHARS]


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

OFFLINE_HARD = [
    "Oh, beautiful. A masterclass in how NOT to use a terminal. I've seen better from a goldfish with a keyboard.",
    "I have reviewed your output. I have reviewed my life choices that led me here. Both disappoint me.",
    "That wasn't a command, that was a cry for help typed at terminal velocity.",
    "Somewhere, a kernel just filed a restraining order against your shell history.",
    "Your fingers held a meeting, voted unanimously, and still produced this.",
    "I've booted in 0.4 seconds and spent every one of them being smarter than this.",
]

KNOWN_GOOD = {"status", "add", "commit", "push", "pull", "log", "diff", "clone", "branch", "checkout", "merge", "stash", "ls", "cat", "cd"}
KNOWN_COMMANDS = {    "status",
    "stats",
    "commit",
    "push",
    "pull",
    "checkout",
    "branch",
    "log",
    "lg",
    "diff",
    "dfif",
    "add",
    "ad",
    "clone",
    "merge",
    "stash",
    "ls",
    "sl",
    "ll",
    "cd",
    "pwd",
    "cat",
    "ct",
    "echo",
    "grep",
    "find",
    "cp",
    "mv",
    "rm",
    "mkdir",
    "touch",
    "chmod",
    "curl",
    "wget",
    "python",
    "pip",
    "pip3",
    "make",
    "git",
    "gi",
    "npm",
    "node",
    "ssh",
    "scp",
    "tar",
    "tar",
    "zip",
    "unzip",
    "ps",
    "top",
    "htop",
    "kill",
    "kll",
    "sudo",
    "apt",
    "apt-get",
    "pkg",
    "brew",
    "docker",
    "kubectl",
    "vim",
    "vi",
    "nano",
    "code",
    "cod",

}

def _edit_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if not la:
        return lb
    if not lb:
        return la
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[lb]


def _suggest_command(bad: str):
    """Closest known command by edit distance (transpositions cost 1-ish)."""
    bad = bad.lower().strip("'$#" + chr(34))
    best, best_d = None, 99
    for known in KNOWN_COMMANDS:
        d = _edit_distance(bad, known)
        # transposition like 'sttus'->'status' sits at distance 2; allow near misses
        if d < best_d:
            best, best_d = known, d
    if best and best != bad and best_d <= max(1, len(bad) // 2):
        return best
    return None


def _extract_filename(text: str):
    """Pull 'quoted.sh' / path tokens out of error text for the roast."""
    import re as _re
    names = _re.findall(r"['\"]([^'\"\n]+)['\"]", text)
    for n in names:
        n = n.strip()
        if "/" in n or "." in n:
            return n
    m = _re.search(r"([\w./-]+\.(?:sh|py|txt|json|md|zip|tar\.gz))", text)
    return m.group(1) if m else None


def _targeted_line(text: str, hard: bool):
    """Specific roast built from THIS input, or None to fall back to pools."""
    low = text.lower()
    cmd = first_command(text)
    fname = _extract_filename(text)
    # 1) missing file beats typo logic (bat-style errors name the file)
    if fname and ("no such file" in low or "os error 2" in low or "not found" in low):
        if hard:
            return (f"'{fname}' doesn't exist. It never existed. You invented a "
                    f"filename by falling asleep on the keyboard, then ran a "
                    f"syntax-highlighting cat clone against the void and acted "
                    f"surprised. `ls` exists. Use it.")
        return (f"'{fname}'? No such file — which, given that name, honestly "
                f"tracks. Even `bat` looked at that filename and filed for "
                f"witness protection. Run `ls` and pick one that exists.")
    # 2) typo suggestion: tokens[1] when first is git/wrapper, else token[0]
    toks = [w for w in text.strip().split() if w not in ("$", "#")]
    gitish = False
    bare = cmd.strip("$#").strip("[]'\"")
    if toks:
        t0 = toks[0].strip("$#[]'\"").lower()
        if t0 in ("git", "gti", "gi"):
            gitish = True
            bare = toks[1].strip("$#[]'\"") if len(toks) > 1 else bare
        elif t0.endswith(":"):
            bare = toks[1].strip("$#[]'\"") if len(toks) > 1 else bare.rstrip(":")
        elif bare in ("sttus", "statsu", "stats"):
            gitish = True
    suggestion = _suggest_command(bare) if bare and bare != "?" else None
    if suggestion and bare and suggestion != bare:
        if hard:
            return (f"'{bare}'? '{suggestion}' is right there. You typed a "
                    f"keyboard faceplant and expected the shell to read your mind. "
                    f"Run `{suggestion}` like someone who owns fingers.")
        if gitish and bare not in KNOWN_GOOD:
            if suggestion in ("status",):
                return (f"'{bare}'? The shell doesn't know that word — `git {suggestion}` "
                        f"is sitting right there. One transposed letter and your whole "
                        f"plan fell apart. Isn't that how every great incident starts?")
            return (f"'{bare}'? Close — shell wanted `git {suggestion}`. "
                    f"Typing is hard, apparently. Run it again slower.")
        if not gitish:
            return (f"'{bare}'? Close. `{suggestion}` is the word you were "
                    f"reaching for — the shell only accepts exact matches, "
                    f"not vibes. Type it like you mean it.")
    if "command not found" in low:
        who = suggestion or bare or cmd
        return (f"'{who}' doesn't exist, and honestly neither does the plan "
                f"behind it. The shell yelled, you yelled back. Fair fight.")
    if "fatal:" in low:
        for line in text.splitlines():
            s = line.strip()
            if s.lower().startswith("fatal:"):
                detail = s[6:].strip()
                verb = "HARD" if hard else "Roast"
                return (f"{verb} news: git said \"{detail}\". That\'s git "
                        f"telling you the repo itself wants nothing to do with "
                        f"this. Listen to git. It has seniority AND receipts.")
    if "permission denied" in low:
        return ("Permission denied — the file said no, and frankly so would I. "
                "That\'s not a bug, that\'s a boundary. Respect it, or chmod "
                "with your chest.")
    if "traceback" in low or "exception" in low:
        err = "an exception"
        for line in reversed(text.splitlines()):
            s = line.strip()
            if s and ":" in s and " " not in s.split(":")[0]:
                err = s.split(":")[0]
                break
        return (f"A wild {err} appeared! Your code\'s only plot twist. "
                f"The traceback did all the talking — read the bottom line "
                f"first next time, it\'s shorter than your excuses.")
    return None


def offline_roast(text, hard=False):
    low = text.lower()
    if "empty pipe" in low:
        return ("Empty pipe. Bold move, piping literally nothing to a penguin. "
                "(Hint: errors go to stderr — use 2>&1 to actually pipe them.)")
    targeted = _targeted_line(text, hard)
    if targeted:
        return targeted
    if hard:
        return random.choice(OFFLINE_HARD)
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


def roast(text, offline=False, pinned=None, hard=False, on_token=None):
    """Return (roast, model_id_or_None). Never raises.

    Tries the pinned/auto-picked free model first, then falls through
    the remaining free models until one answers with real content.
    """
    if not offline:
        import time as _time
        deadline = _time.monotonic() + ATTEMPT_BUDGET_SEC
        try:
            models = fetch_free_models(timeout=max(3, int(deadline - _time.monotonic())))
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
        failures = 0
        for model_id in candidates:
            remaining = deadline - _time.monotonic()
            if remaining <= 1:
                break  # budget spent: offline roast beats another stalled model
            try:
                return ai_roast(text, model_id, hard=hard, on_token=on_token,
                                timeout=max(3, int(remaining))), model_id
            except Exception:
                failures += 1
                if failures >= MAX_MODEL_FAILURES:
                    break
                continue
    return offline_roast(text, hard=hard), None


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
    --hard-roast     roast MUCH harder; whole Tux goes bold red
    --offline        offline roasts only (no network)
    --model ID       pin a model id (default: auto-pick free; see --list-models)
    --list-models    list free models from the Kilo gateway
    --no-color       plain output (also honors NO_COLOR)

Env: OHMYTUX_MODEL, KILO_API_KEY (optional, keyless works)
Gate: https://ai-gateway.kilo.ai/api/v1 (anonymous free models)
"""


def wrap_text(text, width):
    """Word-wrap plain text to `width` cols (long words hard-split)."""
    words = " ".join(str(text).split()).split(" ")
    lines, cur = [], ""
    for w in words:
        while len(w) > width:
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(w[:width])
            w = w[width:]
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= width:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    if cur or not lines:
        lines.append(cur)
    return lines


def display_width(s):
    """Terminal cell width: 🔥/wide chars = 2, combining/ZWJ = 0."""
    import unicodedata as _ud
    w = 0
    for ch in str(s):
        if _ud.combining(ch) or ch == "\u200d":
            continue
        w += 2 if _ud.east_asian_width(ch) in ("W", "F") else 1
    return w


def boxed_tux(answer, model_id, hard=False, width=None):
    """Rounded box, ` Tux ` label on top-left border, roast inside,
    Tux figure below. Hard mode labels the corner 🔥 (plain: Tux).
    Width fits the terminal (max 72 cols); paragraphs preserved."""
    if width is None:
        width = min(72, max(40, shutil.get_terminal_size((64, 24)).columns - 2))
    inner = max(20, width - 2)
    title = " 🔥 Tux " if hard else " Tux "
    note = f"(roasted by {model_id} via Kilo free gateway)" if model_id else "(offline roast — gateway unreachable or --offline)"
    if hard:
        note += " · HARD ROAST"
    top_inner = max(0, width - display_width(title))
    lines = [f"╭{title}{'─' * top_inner}╮"]
    for para in str(answer).split("\n"):
        for chunk in wrap_text(para, inner):
            lines.append(f"│ {chunk:<{inner}} │")
    lines.append(f"╰{'─' * width}╯")
    lines.append("")
    lines.extend(TUX.strip("\n").splitlines())
    lines.append(note)
    return "\n".join(lines)

def roast_with_thinking(text, offline, pinned, color, out, hard=False):
    """Roast; on a tty show one `thinking…` line, always cleared after.

    Streams tokens into a buffer while thinking shows (first words in
    ~1s); the boxed roast still prints once, complete, afterwards.
    Non-tty also streams (buffered) — plain waits were 10-40s.
    """
    if not (color and out.isatty()):
        return roast(text, offline=offline, pinned=pinned, hard=hard,
                     on_token=lambda _tok: None)
    stop = threading.Event()

    def think():
        n = 0
        while not stop.is_set():
            n += 1
            out.write(f"\rthinking{'.' * (n % 4)}\033[K")
            out.flush()
            stop.wait(0.4)

    def emit(_tok):
        pass  # buffered by ai_roast; box prints once when done

    t = threading.Thread(target=think, daemon=True)
    t.start()
    try:
        return roast(text, offline=offline, pinned=pinned, hard=hard, on_token=emit)
    finally:
        stop.set()
        t.join(timeout=1)
        out.write("\r\033[K")
        out.flush()


def show_roast(line, model_id, color, hard=False):
    """Print the roast once in the boxed Tux layout.

    Hard mode + color: the WHOLE frame (box, label, figure, note)
    goes bold bright-red. Plain mode is the same box, uncolored.
    """
    boxed = boxed_tux(line, model_id, hard=hard)
    if color and hard:
        boxed = "\033[1;31m" + boxed + "\033[0m"
    elif color:
        rows = boxed.splitlines()
        rows[0] = rows[0].replace(" Tux ", "\033[1m Tux \033[0m", 1)
        rows[-1] = f"\033[2m{rows[-1]}\033[0m"
        boxed = "\n".join(rows)
    print(boxed)


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True, description="OhMyTux roasts piped commands.")
    ap.add_argument("--offline", action="store_true", help="offline roasts only")
    ap.add_argument("--hard-roast", action="store_true", help="roast MUCH harder (whole Tux bold red in color mode)")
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
        line, model_id = roast_with_thinking(empty, offline=args.offline, pinned=pinned, color=color, out=sys.stdout, hard=args.hard_roast)
        show_roast(line, model_id, color, hard=args.hard_roast)
        return 0

    pinned = args.model or os.environ.get("OHMYTUX_MODEL") or None
    line, model_id = roast_with_thinking(text, offline=args.offline, pinned=pinned, color=color, out=sys.stdout, hard=args.hard_roast)
    show_roast(line, model_id, color, hard=args.hard_roast)
    return capture_rc


if __name__ == "__main__":
    raise SystemExit(main())
