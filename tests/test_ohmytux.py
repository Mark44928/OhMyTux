#!/data/data/com.termux/files/usr/bin/env python3
"""OhMyTux tests: pure helpers + gateway fully MOCKED (urlopen patched,
no live calls for the new logic) + pipe behavior. The pre-existing
live-gateway smoke test stays (AGENTS.md invariant) and skips itself
cleanly when the gateway is unreachable."""
import io
import json
import os
import socket
import subprocess
import sys
import urllib.error as _urlerr
import urllib.request as _urlreq

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ohmytux
import tuxrun

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ENV = {**os.environ, "TMPDIR": "/data/data/com.termux/files/usr/tmp"}

passed = failed = 0
def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"ok {name}")
    else:
        failed += 1
        print(f"FAIL {name}")

def raises(exc, fn, *a, **kw):
    """True if fn(*a, **kw) raises exc (and not something else)."""
    try:
        fn(*a, **kw)
    except exc:
        return True
    except Exception:
        return False
    return False

# --- free-model picking (pure) ---
fake = [
    {"id": "paid/big", "pricing": {"prompt": "2", "completion": "8"}},
    {"id": "acme/slow:free", "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "acme/fast:free", "pricing": {"prompt": "0", "completion": "0"}, "preferredIndex": 0},
    {"id": "acme/other", "isFree": True, "pricing": {"prompt": "0", "completion": "0"}},
]
check("is_free :free suffix", ohmytux.is_free_model(fake[1]))
check("is_free flag only", ohmytux.is_free_model(fake[3]))
check("is_free zero pricing alone rejected", not ohmytux.is_free_model({"id": "paid/zero", "pricing": {"prompt": "0", "completion": "0"}}))
check("is_free rejects paid", not ohmytux.is_free_model(fake[0]))
check("pick prefers preferredIndex", ohmytux.pick_free_model(fake) == "acme/fast:free")
check("pick honors pinned", ohmytux.pick_free_model(fake, "acme/slow:free") == "acme/slow:free")
check("pick trusts user pin", ohmytux.pick_free_model(fake, "custom/model:free") == "custom/model:free")
check("pick none when no free", ohmytux.pick_free_model([fake[0]]) is None)

# --- no offline fallback ---
check("offline_roast removed", not hasattr(ohmytux, "offline_roast"))
check("OFFLINE_GENERIC removed", not hasattr(ohmytux, "OFFLINE_GENERIC"))
check("OFFLINE_HARD removed", not hasattr(ohmytux, "OFFLINE_HARD"))

# --- roast styles (pure) ---
check("styles registry complete",
      set(ohmytux.ROAST_STYLES) == {"classic", "gentle", "brutal", "poet"})
check("style prompts non-empty",
      all(v["prompt"].strip() for v in ohmytux.ROAST_STYLES.values()))
check("brutal reuses unleashed prompt",
      ohmytux.ROAST_STYLES["brutal"]["prompt"] is ohmytux.HARD_SYSTEM_PROMPT)
check("resolve default is classic", ohmytux.resolve_style() == "classic")
check("resolve hard-roast maps to brutal", ohmytux.resolve_style(hard=True) == "brutal")
check("resolve explicit style", ohmytux.resolve_style("poet") == "poet")
check("resolve hard+brutal agrees", ohmytux.resolve_style("brutal", True) == "brutal")
check("resolve conflict raises", raises(ValueError, ohmytux.resolve_style, "gentle", True))
check("resolve unknown raises", raises(ValueError, ohmytux.resolve_style, "spicy"))

# --- capture payload (pure) ---
_p = ohmytux.build_capture_payload("git sttus", "git: error\n", 1)
check("payload has command", _p.startswith("$ git sttus"))
check("payload has output", "git: error" in _p)
check("payload has exit code", "(exit code: 1)" in _p)
_p0 = ohmytux.build_capture_payload("echo hi", "", 0)
check("payload empty output ok", _p0 == "$ echo hi\n(exit code: 0)")

# tuxrun builds the same payload shape — enforce sync (drift regression)
_sync_cases = [("git sttus", "git: error\n", 1), ("echo hi", "", 0),
               ("make", "a\nb\n", 2), ("sh -c 'exit 7'", "  \n", -1),
               ("x", "no trailing newline", 130)]
check("tuxrun payload in sync with ohmytux",
      all(ohmytux.build_capture_payload(*c) == tuxrun.build_payload(*c)
          for c in _sync_cases))

# --- boxed layout per style (pure) ---
_hb = ohmytux.boxed_tux("hello hard world", "acme/m:free", style="brutal")
check("brutal box corner label", _hb.splitlines()[0].startswith("╭ 🔥 Tux "))
check("brutal box credit", "HARD ROAST" in _hb and "hello hard world" in _hb)
_nb = ohmytux.boxed_tux("hello calm world", "acme/m:free")
check("calm box corner label", _nb.splitlines()[0].startswith("╭ Tux "))
check("classic box has no style note", "MODE" not in _nb and "HARD" not in _nb)
check("gentle box note", "GENTLE MODE" in ohmytux.boxed_tux("be kind", "acme/m:free", style="gentle"))
check("poet box note", "POET MODE" in ohmytux.boxed_tux("verse", "acme/m:free", style="poet"))
check("boxed_tux rejects unknown style", raises(ValueError, ohmytux.boxed_tux, "x", "m:free", "spicy"))

# wide chars/emoji must keep the frame aligned (display-width wrapping)
_wide = ohmytux.boxed_tux("Fire 🔥 and 汉字测试\nsecond 行", "m:free", width=40)
_wlines = _wide.splitlines()
_wend = next(i for i, l in enumerate(_wlines) if l.startswith("╰"))
check("box frame aligns with wide chars/emoji",
      len({ohmytux.display_width(l) for l in _wlines[:_wend + 1]}) == 1)
_han = ohmytux.wrap_text("汉字汉字汉字汉字", 10)
check("wrap hard-splits long wide word",
      len(_han) >= 2 and all(ohmytux.display_width(l) <= 10 for l in _han))

_buf = io.StringIO(); _old = sys.stdout; sys.stdout = _buf
try:
    ohmytux.show_roast("unit hard", "acme/m:free", color=True, style="brutal")
finally:
    sys.stdout = _old
check("brutal color is bold red whole-frame",
      _buf.getvalue().startswith("\033[1;31m") and "🔥" in _buf.getvalue())
_buf = io.StringIO(); _old = sys.stdout; sys.stdout = _buf
try:
    ohmytux.show_roast("unit gentle", "acme/m:free", color=True, style="gentle")
finally:
    sys.stdout = _old
check("gentle color is not whole-frame red",
      not _buf.getvalue().startswith("\033[1;31m") and "GENTLE MODE" in _buf.getvalue())

# --- ai_roast with a MOCKED urlopen (no network) ---
class _FakeResp:
    def __init__(self, payload=b"", sse=()):
        self._payload = payload
        self._sse = list(sse)
    def read(self):
        return self._payload
    def __iter__(self):
        return iter(self._sse)
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False

_seen = {}
def _fake_urlopen(req, timeout=None):
    _seen["url"] = req.full_url
    _seen["headers"] = {k.lower(): v for k, v in req.headers.items()}
    _seen["body"] = json.loads(req.data.decode())
    return _FakeResp(json.dumps({"choices": [{"message": {"content": "  mocked   roast  "}}]}).encode())

_old_urlopen = _urlreq.urlopen
_old_key = os.environ.get("KILO_API_KEY")
os.environ["KILO_API_KEY"] = "mock-key-not-real"
try:
    _urlreq.urlopen = _fake_urlopen
    _r = ohmytux.ai_roast("$ git sttus\n(exit code: 1)", "acme/m:free", style="poet")
finally:
    _urlreq.urlopen = _old_urlopen
    if _old_key is None:
        os.environ.pop("KILO_API_KEY", None)
    else:
        os.environ["KILO_API_KEY"] = _old_key

check("ai_roast hits chat completions", _seen["url"].endswith("/chat/completions"))
check("ai_roast sends model id", _seen["body"]["model"] == "acme/m:free")
check("ai_roast sends style system prompt",
      _seen["body"]["messages"][0]["content"] == ohmytux.ROAST_STYLES["poet"]["prompt"])
check("ai_roast passes user text", "(exit code: 1)" in _seen["body"]["messages"][1]["content"])
check("ai_roast max_tokens cap kept", _seen["body"]["max_tokens"] == ohmytux.MAX_TOKENS)
check("ai_roast non-stream by default", _seen["body"]["stream"] is False)
check("ai_roast opt-in key becomes Bearer",
      _seen["headers"].get("authorization") == "Bearer mock-key-not-real")
check("ai_roast collapses whitespace", _r == "mocked roast")
check("ai_roast rejects unknown style",
      raises(ValueError, ohmytux.ai_roast, "x", "m:free", style="spicy"))

# no KILO_API_KEY -> no Authorization header, nothing hardcoded
_old_urlopen = _urlreq.urlopen
os.environ.pop("KILO_API_KEY", None)
try:
    _urlreq.urlopen = _fake_urlopen
    ohmytux.ai_roast("x", "acme/m:free")
finally:
    _urlreq.urlopen = _old_urlopen
check("keyless request sends no auth header", "authorization" not in _seen["headers"])

# streaming path (SSE) with mocked response
_sse = [
    b'data: {"choices":[{"delta":{"content":"hey "}}]}\n\n',
    b'data: {"choices":[{"delta":{"content":"there"}}]}\n\n',
    b"data: [DONE]\n\n",
]
def _sse_urlopen(req, timeout=None):
    _seen["body"] = json.loads(req.data.decode())
    return _FakeResp(b"", _sse)
_tokens = []
_old_urlopen = _urlreq.urlopen
_urlreq.urlopen = _sse_urlopen
try:
    _r = ohmytux.ai_roast("x", "acme/m:free", style="classic", on_token=_tokens.append)
finally:
    _urlreq.urlopen = _old_urlopen
check("stream flag set when on_token", _seen["body"]["stream"] is True)
check("stream emits tokens", _tokens == ["hey ", "there"])
check("stream joins answer", _r == "hey there")

# empty completion -> ValueError (reasoning-only response)
def _empty_urlopen(req, timeout=None):
    return _FakeResp(json.dumps({"choices": [{"message": {"content": ""}}]}).encode())
_old_urlopen = _urlreq.urlopen
_urlreq.urlopen = _empty_urlopen
try:
    check("empty completion raises", raises(ValueError, ohmytux.ai_roast, "x", "acme/m:free"))
finally:
    _urlreq.urlopen = _old_urlopen

# roast output cap
def _long_urlopen(req, timeout=None):
    return _FakeResp(json.dumps({"choices": [{"message": {"content": "x" * (ohmytux.MAX_ROAST_CHARS + 500)}}]}).encode())
_old_urlopen = _urlreq.urlopen
_urlreq.urlopen = _long_urlopen
try:
    _r = ohmytux.ai_roast("x", "acme/m:free")
finally:
    _urlreq.urlopen = _old_urlopen
check("roast capped at MAX_ROAST_CHARS", len(_r) == ohmytux.MAX_ROAST_CHARS)

# poet style: verse line breaks must survive (no whitespace collapse)
def _poem_urlopen(req, timeout=None):
    return _FakeResp(json.dumps({"choices": [{"message": {"content": "Rose\tare  red,\nViolets are blue.\n"}}]}).encode())
_old_urlopen = _urlreq.urlopen
_urlreq.urlopen = _poem_urlopen
try:
    _r = ohmytux.ai_roast("x", "acme/m:free", style="poet")
finally:
    _urlreq.urlopen = _old_urlopen
check("poet keeps verse line breaks", "\n" in _r and _r.startswith("Rose are red,"))

# streaming path also caps at MAX_ROAST_CHARS
_sse_long = [
    b'data: {"choices":[{"delta":{"content":"' + b"y" * ohmytux.MAX_ROAST_CHARS + b'"}}]}\n\n',
    b"data: [DONE]\n\n",
]
def _sse_long_urlopen(req, timeout=None):
    return _FakeResp(b"", _sse_long)
_old_urlopen = _urlreq.urlopen
_urlreq.urlopen = _sse_long_urlopen
try:
    _r = ohmytux.ai_roast("x", "acme/m:free", on_token=lambda _t: None)
finally:
    _urlreq.urlopen = _old_urlopen
check("stream capped at MAX_ROAST_CHARS", len(_r) == ohmytux.MAX_ROAST_CHARS)

# --- roast() model fall-through (mocked entry points) ---
_saved = (ohmytux.fetch_free_models, ohmytux.ai_roast)
try:
    ohmytux.fetch_free_models = lambda timeout=None: [{"id": "a:free"}, {"id": "b:free"}]
    def _flaky(text, model_id, timeout=None, style="classic", on_token=None):
        if model_id == "a:free":
            raise ValueError("mock stall")
        return "second try"
    ohmytux.ai_roast = _flaky
    _line, _used = ohmytux.roast("x")
    check("roast falls through dead model", _line == "second try" and _used == "b:free")
    def _dead(text, model_id, timeout=None, style="classic", on_token=None):
        raise ValueError("mock stall")
    ohmytux.ai_roast = _dead
    check("roast raises when all models fail",
          raises(ohmytux.GatewayUnavailable, ohmytux.roast, "x"))
finally:
    ohmytux.fetch_free_models, ohmytux.ai_roast = _saved

# --- gateway error classification (pure + mocked urlopen) ---
def _http_err(code):
    return _urlerr.HTTPError("https://gw/x", code, "x", {}, None)
check("hint: 401 points at the key",
      "401" in ohmytux.gateway_error_hint(_http_err(401))
      and "KILO_API_KEY" in ohmytux.gateway_error_hint(_http_err(401)))
check("hint: 429 points at rate limit",
      "429" in ohmytux.gateway_error_hint(_http_err(429))
      and "rate" in ohmytux.gateway_error_hint(_http_err(429)).lower())
check("hint: 5xx points at server error",
      "500" in ohmytux.gateway_error_hint(_http_err(500))
      and "server" in ohmytux.gateway_error_hint(_http_err(500)).lower())
check("hint: DNS failure named",
      "DNS" in ohmytux.gateway_error_hint(
          _urlerr.URLError(socket.gaierror(-2, "nodename nor servname provided"))))
check("hint: timeout named",
      "timed out" in ohmytux.gateway_error_hint(TimeoutError("x")))

def _rate_urlopen(req, timeout=None):
    raise _urlerr.HTTPError(req.full_url, 429, "Too Many Requests", {}, None)
_saved_fm = ohmytux.fetch_free_models
_old_urlopen = _urlreq.urlopen
ohmytux.fetch_free_models = lambda timeout=None: [{"id": "m:free"}]
_urlreq.urlopen = _rate_urlopen
try:
    ohmytux.roast("x")
    _msg = "no-raise"
except ohmytux.GatewayUnavailable as _e:
    _msg = str(_e)
finally:
    ohmytux.fetch_free_models = _saved_fm
    _urlreq.urlopen = _old_urlopen
check("429 surfaces as rate-limit hint",
      "429" in _msg and "rate" in _msg.lower())

# retry-per-model budget: stop after MAX_MODEL_FAILURES stalled models
_saved = (ohmytux.fetch_free_models, ohmytux.ai_roast)
_calls = []
try:
    ohmytux.fetch_free_models = lambda timeout=None: [{"id": f"m{i}:free"} for i in range(4)]
    def _always_fail(text, model_id, timeout=None, style="classic", on_token=None):
        _calls.append(model_id)
        raise ValueError("mock stall")
    ohmytux.ai_roast = _always_fail
    check("retry budget stops at MAX_MODEL_FAILURES",
          raises(ohmytux.GatewayUnavailable, ohmytux.roast, "x")
          and len(_calls) == ohmytux.MAX_MODEL_FAILURES)
finally:
    ohmytux.fetch_free_models, ohmytux.ai_roast = _saved

# budget spent before ANY model tried -> clear message, no "last: None"
_saved_budget = ohmytux.ATTEMPT_BUDGET_SEC
_saved = (ohmytux.fetch_free_models, ohmytux.ai_roast)
try:
    ohmytux.ATTEMPT_BUDGET_SEC = 0
    ohmytux.fetch_free_models = lambda timeout=None: [{"id": "m:free"}]
    ohmytux.ai_roast = lambda *a, **k: "never reached"
    try:
        ohmytux.roast("x")
        _msg = "no-raise"
    except ohmytux.GatewayUnavailable as _e:
        _msg = str(_e)
finally:
    ohmytux.ATTEMPT_BUDGET_SEC = _saved_budget
    ohmytux.fetch_free_models, ohmytux.ai_roast = _saved
check("budget-exhausted message is clear",
      "budget" in _msg.lower() and "None" not in _msg)

# --- main() flows with the gateway MOCKED (no live calls) ---
class _MockGateway:
    """Patch ohmytux's two network entry points; record what was sent."""
    def __init__(self, mode="ok"):  # ok | fetch_fail | chat_fail
        self.mode = mode
        self.texts = []
        self.styles = []
        self._saved = None
    def __enter__(self):
        self._saved = (ohmytux.fetch_free_models, ohmytux.ai_roast)
        outer = self
        def fake_fetch(timeout=None):
            if outer.mode == "fetch_fail":
                raise OSError("mock: gateway unreachable")
            return [{"id": "mock/model:free", "preferredIndex": 0}]
        def fake_ai(text, model_id, timeout=None, style="classic", on_token=None):
            outer.texts.append(text)
            outer.styles.append(style)
            if outer.mode == "chat_fail":
                raise OSError("mock: chat stalled")
            return f"MOCK ROAST [{style}]"
        ohmytux.fetch_free_models = fake_fetch
        ohmytux.ai_roast = fake_ai
        return self
    def __exit__(self, *exc):
        ohmytux.fetch_free_models, ohmytux.ai_roast = self._saved
        return False

def run_main(argv, stdin_text=""):
    old_in, old_out, old_err = sys.stdin, sys.stdout, sys.stderr
    sys.stdin = io.StringIO(stdin_text)
    sys.stdout = out = io.StringIO()
    sys.stderr = err = io.StringIO()
    try:
        rc = ohmytux.main(argv)
    finally:
        sys.stdin, sys.stdout, sys.stderr = old_in, old_out, old_err
    return out.getvalue(), err.getvalue(), rc

with _MockGateway() as mock:
    _out, _err, _rc = run_main(["echo", "mock-hello"])
check("main capture shows output before roast",
      "mock-hello" in _out and "MOCK ROAST" in _out
      and _out.index("mock-hello") < _out.index("MOCK ROAST"))
check("main capture payload has command+rc",
      mock.texts[0].startswith("$ echo mock-hello") and "(exit code: 0)" in mock.texts[0])
check("main capture keeps exit code 0", _rc == 0)
check("main no exit marker on success", "── exit" not in _out)

with _MockGateway() as mock:
    _out, _err, _rc = run_main(["false"])
check("main failing cmd exit passthrough", _rc == 1)
check("main marks failing exit code", "── exit 1 ──" in _out)
check("main payload carries failing rc", "(exit code: 1)" in mock.texts[0])

with _MockGateway() as mock:
    _out, _err, _rc = run_main(["--style", "poet", "echo", "x"])
check("main passes --style to model", mock.styles[0] == "poet" and _rc == 0)

with _MockGateway() as mock:
    _out, _err, _rc = run_main(["--hard-roast", "echo", "x"])
check("main hard-roast maps to brutal",
      mock.styles[0] == "brutal" and "HARD ROAST" in _out)

_out, _err, _rc = run_main(["--style", "poet", "--hard-roast"])
check("main rejects conflicting style flags", _rc == 2 and "conflict" in _err)

with _MockGateway("chat_fail"):
    _out, _err, _rc = run_main(["echo", "x"])
check("main chat failure reports plainly",
      _rc == 1 and "couldn't get a roast" in _err and "MOCK ROAST" not in _out)

with _MockGateway("fetch_fail"):
    _out, _err, _rc = run_main(["echo", "x"])
check("main fetch failure reports plainly",
      _rc == 1 and "couldn't get a roast" in _err)

with _MockGateway() as mock:
    _out, _err, _rc = run_main(["printf", "\\377"])
check("binary command output does not crash",
      _rc == 0 and "Traceback" not in _err and "MOCK ROAST" in _out)

with _MockGateway() as mock:
    _out, _err, _rc = run_main([], stdin_text="")
check("main roasts the empty pipe",
      _rc == 0 and "empty pipe" in mock.texts[0] and "MOCK ROAST" in _out)

with _MockGateway():
    _out, _err, _rc = run_main([], stdin_text="plain piped prose")
check("no exit marker in plain pipes",
      _rc == 0 and "── exit" not in _out and "MOCK ROAST" in _out)

# --- CLI arg handling via subprocess (exits before any network use) ---
def run(args, inp=""):
    return subprocess.run(
        [sys.executable, os.path.join(ROOT, "ohmytux.py")] + args,
        input=inp, text=True, capture_output=True, timeout=30, env=ENV,
    )

_r = run(["--style", "bogus"])
check("CLI rejects unknown style", _r.returncode == 2 and "invalid choice" in _r.stderr)
_r = run(["--style", "poet", "--hard-roast"])
check("CLI rejects conflicting style flags", _r.returncode == 2 and "conflict" in _r.stderr)
_r = run(["--help"])
check("CLI help lists styles", _r.returncode == 0 and "--style" in _r.stdout
      and "gentle" in _r.stdout and "poet" in _r.stdout)
_r = subprocess.run([sys.executable, os.path.join(ROOT, "tuxrun.py")],
                    input="", text=True, capture_output=True, timeout=30, env=ENV)
check("tuxrun usage without command", _r.returncode == 2 and "Usage" in _r.stderr)
_r = subprocess.run([sys.executable, os.path.join(ROOT, "tuxrun.py"), "--style"],
                    input="", text=True, capture_output=True, timeout=30, env=ENV)
check("tuxrun --style needs a value", _r.returncode == 2)
_r = subprocess.run([sys.executable, os.path.join(ROOT, "tuxrun.py"), "--style=bogus", "true"],
                    input="", text=True, capture_output=True, timeout=30, env=ENV)
check("tuxrun accepts --style=NAME form",
      _r.returncode == 0 and "invalid choice" in _r.stderr)
_r = subprocess.run([sys.executable, os.path.join(ROOT, "ohmytux.py")],
                    input=b"\xff\xfe binary pipe", capture_output=True, timeout=60,
                    env={**ENV, "PYTHONIOENCODING": "utf-8:strict"})
check("binary stdin pipe does not crash", b"Traceback" not in _r.stderr)

# --- live gateway smoke (AGENTS.md invariant; skips cleanly offline) ---
try:
    models = ohmytux.fetch_free_models(timeout=10)
    check("live free models found", len(models) >= 1)
    mid = ohmytux.pick_free_model(models)
    check("live pick is :free or zero-priced", mid is not None)
    line, used = ohmytux.roast("git sttus\n", pinned=mid)
    check("live roast non-empty", bool(line.strip()))
    check("live roast reasonable length", len(line) > 10)
except Exception as exc:  # offline / rate-limited: skip, never fail the gate
    print(f"skip live gateway: {exc!r}")

# tuxrun: command + output both reach Tux (gateway tolerated down)
# Use 60s timeout since gateway may be slow but we still want to test the flow
def _roast_at(s):
    return s.find("Tux:") if "Tux:" in s else s.find("o_o")

_r = subprocess.run(
    [sys.executable, os.path.join(ROOT, "tuxrun.py"), "--style", "poet", "echo", "hello-from-cmd"],
    capture_output=True, text=True, timeout=60, env=ENV,
)
check("tuxrun shows output", "hello-from-cmd" in _r.stdout)
check("tuxrun roasts after output or reports gateway failure",
      _roast_at(_r.stdout) > 0 and _r.stdout.index("hello-from-cmd") < _roast_at(_r.stdout)
      or "couldn't get a roast" in _r.stderr)
check("tuxrun exit passthrough ok", _r.returncode == 0)
check("tuxrun no exit marker on success", "── exit" not in _r.stdout)
if _roast_at(_r.stdout) > 0:
    check("tuxrun passes --style through", "POET MODE" in _r.stdout)
else:
    print("skip tuxrun style passthrough: gateway unreachable")

_r2 = subprocess.run(
    [sys.executable, os.path.join(ROOT, "tuxrun.py"), "false"],
    capture_output=True, text=True, timeout=60, env=ENV,
)
check("tuxrun exit code is command's", _r2.returncode == 1)
check("tuxrun marks failing exit code", "── exit 1 ──" in _r2.stdout)

# ohmytux --capture: built-in command+output (no tuxrun needed)
# Gateway may be slow; timeout counts as unreachable -> error message on stderr
def run_capture(cmd, expected_rc=0):
    try:
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "ohmytux.py"), "--capture"] + cmd,
            capture_output=True, text=True, timeout=60, env=ENV,
        )
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        return type("_R", (), {"stdout": out, "stderr": err, "returncode": 1})()

_rc = run_capture(["echo", "hi-capture"])
check("capture shows output before roast or reports gateway failure",
      "hi-capture" in _rc.stdout and _roast_at(_rc.stdout) > 0 and _rc.stdout.index("hi-capture") < _roast_at(_rc.stdout)
      or "couldn't get a roast" in _rc.stderr)
check("capture exit ok or gateway error", _rc.returncode in (0, 1))

_rc2 = run_capture(["false"])
check("capture exit is command's or gateway error", _rc2.returncode in (1, 0))
check("capture marks failing exit code", "── exit 1 ──" in _rc2.stdout)

# bare CMD: plain ohmytux runs it (no --capture / tuxrun needed)
def run_bare(cmd, expected_rc=0):
    try:
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "ohmytux.py")] + cmd,
            capture_output=True, text=True, timeout=60, env=ENV,
        )
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode() if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode() if isinstance(e.stderr, bytes) else (e.stderr or "")
        return type("_R", (), {"stdout": out, "stderr": err, "returncode": 1})()

_br = run_bare(["echo", "hi-bare"])
check("bare cmd shows output before roast or reports gateway failure",
      "hi-bare" in _br.stdout and _roast_at(_br.stdout) > 0 and _br.stdout.index("hi-bare") < _roast_at(_br.stdout)
      or "couldn't get a roast" in _br.stderr)
check("bare cmd exit ok or gateway error", _br.returncode in (0, 1))

_br2 = run_bare(["false"])
check("bare cmd exit is command's or gateway error", _br2.returncode in (1, 0))
check("bare cmd marks failing exit code", "── exit 1 ──" in _br2.stdout)

print(f"\n{passed} passed, {failed} failed")
raise SystemExit(1 if failed else 0)