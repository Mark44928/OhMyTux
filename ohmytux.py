#!/data/data/com.termux/files/usr/bin/env python3
"""OhMyTux — pipe a command gone wrong to Tux and get roasted.

    git sttus | ohmytux
    (git status) 2>&1 | ohmytux
    tuxrun git sttus                # recommended: command + output

 Reads stdin (only when piped), then asks a keyless Kilo gateway free
 model for a short roast. No API key, no pip installs — stdlib only.
 If the gateway cannot be reached, Tux says so plainly and exits 1;
 there is no fake offline roast.

 With --capture, ohmytux runs a command itself and roasts "$ cmd" +
 output together — same payload as tuxrun, no second binary needed:
    ohmytux git sttus                 # run + roast command and output
    ohmytux --capture git sttus       # same thing

 Usage:
    ohmytux CMD...          run CMD, show output, roast command + output
    ohmytux                 man page / help (when stdin is a terminal)
    ohmytux --capture CMD   same as bare CMD
    ohmytux --style ID      roast style: classic, gentle, brutal, poet
    ohmytux --hard-roast    legacy alias for --style brutal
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
import shutil
import shlex
import socket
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
MAX_MODEL_FAILURES = 2  # stop after 2 stalled models and report the failure
ATTEMPT_BUDGET_SEC = 20  # whole gateway attempt (catalog + models); then report failure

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

SYSTEM_PROMPT = (
    "You are Tux, the Linux penguin. The user ran a shell command and piped "
    "you the result — often formatted as '$ <command>' followed by its "
    "combined stdout/stderr (from `tuxrun <cmd>`) and, in capture mode, its "
    "exit code as '(exit code: N)', or just raw text/output. "
    "Roast the command AND its output together in 3-4 sarcastic, specific "
    "sentences mocking the command choice itself — like Linus reviewing a "
    "bad patch. React to the exit code: non-zero means it blew up (roast "
    "the failure), zero means it 'worked' — and mock that too if it should "
    "have failed. Be properly roasty (mock the work, never the person), "
    "never use profanity. If it's a typo of a real command (e.g. 'git sttus'), "
    "name the intended command. If the output is fine, roast the command "
    "choice or the situation. Output ONLY the roast, no preamble."
)


HARD_SYSTEM_PROMPT = (
    "You are Tux, the Linux penguin, UNLEASHED. The user ran a shell command "
    "and piped you the result — often '$ <command>' plus combined output and "
    "'(exit code: N)'. Roast them HARD: merciless, sarcastic, zero mercy, "
    "like Linus on a bad patch — but still no profanity and no personal "
    "cruelty. React to the exit code: hammer a non-zero failure, and mock a "
    "'successful' run that shouldn't have worked. 4-5 devastating, specific "
    "sentences. Name the intended command if it's a typo. "
    "Output ONLY the roast, no preamble."
)


GENTLE_SYSTEM_PROMPT = (
    "You are Tux, the Linux penguin, in a kind mood. The user ran a shell "
    "command and you got '$ <command>' plus its output and '(exit code: N)'. "
    "Nudge them gently in 2-3 warm, wry sentences: point out what went wrong "
    "(a non-zero exit means trouble — name the intended command if it's a "
    "typo) and suggest the better way, with one small joke. Encouraging, "
    "never mean, no profanity. Output ONLY the note, no preamble."
)


POET_SYSTEM_PROMPT = (
    "You are Tux, the Linux penguin moonlighting as a poet. The user ran a "
    "shell command and you got '$ <command>' plus its output and "
    "'(exit code: N)'. Write a short rhyming verse (4-8 lines) roasting the "
    "command and its outcome — mock the typo or the failure, name the "
    "intended command if there is one, and work the exit code into the "
    "rhyme. No profanity, no personal cruelty. Output ONLY the poem, no "
    "preamble."
)


# Style registry: name -> prompt sent to the model + note under the box.
# `--hard-roast` is the legacy alias for "brutal".
ROAST_STYLES = {
    "classic": {"prompt": SYSTEM_PROMPT, "note": ""},
    "gentle": {"prompt": GENTLE_SYSTEM_PROMPT, "note": "GENTLE MODE"},
    "brutal": {"prompt": HARD_SYSTEM_PROMPT, "note": "HARD ROAST"},
    "poet": {"prompt": POET_SYSTEM_PROMPT, "note": "POET MODE"},
}


def resolve_style(style=None, hard=False):
    """Map --style / legacy --hard-roast to a style name (pure).

    Raises ValueError on an unknown style or a conflicting pair.
    """
    if hard and style is not None and style != "brutal":
        raise ValueError("--style and --hard-roast conflict; pick one")
    name = style or ("brutal" if hard else "classic")
    if name not in ROAST_STYLES:
        raise ValueError(
            f"unknown style {name!r}; pick from: {', '.join(ROAST_STYLES)}"
        )
    return name


def build_capture_payload(cmd_str, output, returncode):
    """What the model sees in capture mode: the command as typed, its
    combined output, and its exit code so Tux can react to the failure.
    tuxrun.py builds the same shape — keep the two in sync."""
    lines = [f"$ {cmd_str}"]
    if output:
        lines.append(output.rstrip("\n"))
    lines.append(f"(exit code: {returncode})")  # always: Tux reacts to rc
    return "\n".join(lines)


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
        f"{GATEWAY}/models", headers={"User-Agent": "OhMyTux/0.3.0"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    return [m for m in data.get("data", []) if is_free_model(m)]


def normalize_roast(text):
    """Normalize a raw completion: collapse space/tab runs within each line
    but KEEP line breaks (poet style is a verse), trim surrounding blank
    lines, and cap the result at MAX_ROAST_CHARS."""
    lines = [" ".join(ln.split()) for ln in str(text).splitlines()]
    return "\n".join(lines).strip("\n")[:MAX_ROAST_CHARS]


def ai_roast(text, model_id, timeout=ROAST_TIMEOUT, style="classic", on_token=None):
    if style not in ROAST_STYLES:
        raise ValueError(f"unknown roast style {style!r}")
    body = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": ROAST_STYLES[style]["prompt"]},
            {"role": "user", "content": text[:MAX_INPUT_CHARS]},
        ],
        "max_tokens": MAX_TOKENS,
        "temperature": 0.9,
        "stream": on_token is not None,
    }
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "OhMyTux/0.3.0",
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
            return normalize_roast(content)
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
            except ValueError:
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
        return normalize_roast(answer)


class GatewayUnavailable(Exception):
    pass


def gateway_error_hint(exc):
    """Classify a gateway/HTTP exception into a one-line, actionable hint
    (pure). 401/429/5xx/DNS/timeouts each say what actually happened, so
    the CLI never blames the user's network for a key or quota problem."""
    if isinstance(exc, urllib.error.HTTPError):
        code = exc.code
        if code in (401, 403):
            return (f"HTTP {code}: gateway refused our credentials — unset "
                    "KILO_API_KEY to retry anonymously, or fix the key")
        if code == 429:
            return ("HTTP 429: rate limited — anonymous quota is ~200 "
                    "req/hour/IP; wait a bit and retry")
        if code >= 500:
            return f"HTTP {code}: gateway/model server error — retry later"
        return f"HTTP {code}: unexpected gateway response"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "the gateway timed out — retry when the connection steadies"
    if isinstance(exc, urllib.error.URLError):
        if isinstance(exc.reason, socket.gaierror):
            return ("DNS failure: cannot resolve the gateway host — "
                    "check your network")
        return f"cannot reach the gateway ({exc.reason}) — check your network"
    if isinstance(exc, socket.gaierror):
        return ("DNS failure: cannot resolve the gateway host — "
                "check your network")
    if isinstance(exc, OSError):
        return f"network error: {exc}"
    return str(exc) or exc.__class__.__name__


def roast(text, pinned=None, style="classic", on_token=None):
    """Return (roast, model_id). Raises GatewayUnavailable on failure.

    Tries the pinned/auto-picked free model first, then falls through
    the remaining free models until one answers with real content.
    No canned fallback: if every candidate fails, the caller reports it.
    """
    deadline = time.monotonic() + ATTEMPT_BUDGET_SEC
    try:
        models = fetch_free_models(timeout=max(3, int(deadline - time.monotonic())))
    except Exception as exc:
        raise GatewayUnavailable(
            f"could not list free models from the gateway: "
            f"{gateway_error_hint(exc)}"
        ) from exc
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
    last_error = None
    for model_id in candidates:
        remaining = deadline - time.monotonic()
        if remaining <= 1:
            break  # attempt budget spent
        try:
            return ai_roast(text, model_id, style=style, on_token=on_token,
                            timeout=max(3, int(remaining))), model_id
        except Exception as exc:
            last_error = exc
            failures += 1
            if failures >= MAX_MODEL_FAILURES:
                break
            continue
    if not candidates:
        raise GatewayUnavailable("no free models returned by the gateway")
    if last_error is None:
        raise GatewayUnavailable(
            "gateway attempt budget spent before any model answered"
        )
    raise GatewayUnavailable(
        f"every free model tried failed (last: {gateway_error_hint(last_error)})"
    )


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

Roast styles (--style):
    ohmytux --style gentle git sttus    # kind nudges, one small joke
    ohmytux --style poet ls -la         # rhyming verse roast
    ohmytux --style brutal git sttus    # merciless; --hard-roast is an alias

Capture mode also hands Tux the command's exit code and marks failures
with an "── exit N ──" line between the output and the roast.

Options:
    --capture CMD    run CMD, show its output, roast "$ CMD" + output
    --style NAME     classic (default), gentle, brutal, poet
    --hard-roast     legacy alias for --style brutal (bold red frame)
    --model ID       pin a model id (default: auto-pick free; see --list-models)
    --list-models    list free models from the Kilo gateway
    --no-color       plain output (also honors NO_COLOR)

Env: OHMYTUX_MODEL, KILO_API_KEY (optional, keyless works)
Gate: https://ai-gateway.kilo.ai/api/v1 (anonymous free models)
"""


def wrap_text(text, width):
    """Word-wrap plain text to `width` display cols (long words hard-split).

    Measures display cells, not chars, so emoji/CJK roasts keep the box
    aligned; hard-splitting never breaks a wide char in half (a lone char
    wider than `width` may overflow by one cell rather than render a
    broken glyph).
    """
    words = " ".join(str(text).split()).split(" ")
    lines, cur, cur_w = [], "", 0
    for w in words:
        w_w = display_width(w)
        while w_w > width:
            if cur:
                lines.append(cur)
                cur, cur_w = "", 0
            head, hw = "", 0
            for ch in w:
                cw = display_width(ch)
                if head and hw + cw > width:
                    break
                head += ch
                hw += cw
            lines.append(head)
            w = w[len(head):]
            w_w = display_width(w)
        if not cur:
            cur, cur_w = w, w_w
        elif cur_w + 1 + w_w <= width:
            cur += " " + w
            cur_w += 1 + w_w
        else:
            lines.append(cur)
            cur, cur_w = w, w_w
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


def boxed_tux(answer, model_id, style="classic", width=None):
    """Rounded box, ` Tux ` label on top-left border, roast inside,
    Tux figure below. Brutal style labels the corner 🔥 and notes the
    style; other styles just get their note line. Width fits the
    terminal (max 72 cols); paragraphs preserved."""
    if style not in ROAST_STYLES:
        raise ValueError(f"unknown roast style {style!r}")
    if width is None:
        width = min(72, max(40, shutil.get_terminal_size((64, 24)).columns - 2))
    inner = max(20, width - 2)
    title = " 🔥 Tux " if style == "brutal" else " Tux "
    note = f"(roasted by {model_id} via Kilo free gateway)"
    if ROAST_STYLES[style]["note"]:
        note += f" · {ROAST_STYLES[style]['note']}"
    top_inner = max(0, width - display_width(title))
    lines = [f"╭{title}{'─' * top_inner}╮"]
    for para in str(answer).split("\n"):
        for chunk in wrap_text(para, inner):
            pad = " " * max(0, inner - display_width(chunk))
            lines.append(f"│ {chunk}{pad} │")
    lines.append(f"╰{'─' * width}╯")
    lines.append("")
    lines.extend(TUX.strip("\n").splitlines())
    lines.append(note)
    return "\n".join(lines)

def roast_with_thinking(text, pinned, color, out, style="classic"):
    """Roast; on a tty show one `thinking…` line, always cleared after.

    Streams tokens into a buffer while thinking shows (first words in
    ~1s); the boxed roast still prints once, complete, afterwards.
    Non-tty also streams (buffered) — plain waits were 10-40s.
    """
    if not (color and out.isatty()):
        return roast(text, pinned=pinned, style=style,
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
        return roast(text, pinned=pinned, style=style, on_token=emit)
    finally:
        stop.set()
        t.join(timeout=1)
        out.write("\r\033[K")
        out.flush()


def show_roast(line, model_id, color, style="classic"):
    """Print the roast once in the boxed Tux layout.

    Brutal style + color: the WHOLE frame (box, label, figure, note)
    goes bold bright-red. Plain mode is the same box, uncolored.
    """
    boxed = boxed_tux(line, model_id, style=style)
    if color and style == "brutal":
        boxed = "\033[1;31m" + boxed + "\033[0m"
    elif color:
        rows = boxed.splitlines()
        rows[0] = rows[0].replace(" Tux ", "\033[1m Tux \033[0m", 1)
        rows[-1] = f"\033[2m{rows[-1]}\033[0m"
        boxed = "\n".join(rows)
    print(boxed)


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True, description="OhMyTux roasts piped commands.")
    ap.add_argument("--style", default=None, choices=sorted(ROAST_STYLES),
                    help="roast style: classic, gentle, brutal, poet")
    ap.add_argument("--hard-roast", action="store_true", help="legacy alias for --style brutal (whole Tux bold red in color mode)")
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

    try:
        style = resolve_style(args.style, args.hard_roast)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    color = not args.no_color and not os.environ.get("NO_COLOR") and sys.stdout.isatty()

    if args.list_models:
        try:
            models = fetch_free_models()
        except Exception as exc:
            print(f"Could not reach the gateway: {gateway_error_hint(exc)}",
                  file=sys.stderr)
            return 1
        for m in models:
            print(m["id"])
        return 0

    cmd = list(args.command or [])
    capture_rc = 0
    if cmd:
        # Bare CMD / --capture: run it ourselves so Tux sees "$ cmd" + output
        # + exit code. Plain pipes can never carry the command itself.
        cmd_str = " ".join(shlex.quote(c) for c in cmd)
        proc = subprocess.run(
            cmd_str, shell=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors="replace",
        )
        capture_rc = proc.returncode
        output = proc.stdout or ""
        sys.stdout.write(output)
        if output and not output.endswith("\n"):
            sys.stdout.write("\n")
        if capture_rc != 0:
            # Failing command: mark the status so it isn't lost when output
            # scrolls by; Tux gets the same code in the payload.
            mark = f"── exit {capture_rc} ──"
            sys.stdout.write(("\033[1;31m" + mark + "\033[0m") if color else mark)
            sys.stdout.write("\n")
        sys.stdout.flush()
        text = build_capture_payload(cmd_str, output, capture_rc)
    elif sys.stdin.isatty():
        print(HELP)
        return 0
    else:
        # Strict-locale systems would crash on a binary-ish pipe; roast the
        # replacement chars instead. Termux's default surrogateescape is kept.
        if getattr(sys.stdin, "errors", None) == "strict":
            try:
                sys.stdin.reconfigure(errors="replace")
            except (AttributeError, ValueError, OSError):
                pass
        text = sys.stdin.read()
    if not text.strip():
        # Piped but empty: e.g. `cat missing.sh | ohmytux` — cat's error
        # went to stderr, stdout (our stdin) got nothing. Roast the empty
        # pipe itself; only a bare terminal run shows help.
        text = ("(empty pipe — the command before | ohmytux printed nothing "
                "to stdout; its errors went to stderr, which pipes don't "
                "carry. Try: cat missing.sh 2>&1 | ohmytux)")

    pinned = args.model or os.environ.get("OHMYTUX_MODEL") or None
    try:
        line, model_id = roast_with_thinking(text, pinned=pinned, color=color, out=sys.stdout, style=style)
    except GatewayUnavailable as exc:
        # The exception already carries a classified hint (key/quota/network).
        print(f"Tux couldn't get a roast — {exc}", file=sys.stderr)
        return capture_rc if capture_rc else 1
    show_roast(line, model_id, color, style=style)
    return capture_rc


if __name__ == "__main__":
    raise SystemExit(main())
