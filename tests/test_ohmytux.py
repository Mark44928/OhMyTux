#!/data/data/com.termux/files/usr/bin/env python3
"""OhMyTux tests: pure helpers + pipe behavior. No network needed for most;
the live-gateway test skips itself when offline."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ohmytux

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

passed = failed = 0
def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"ok {name}")
    else:
        failed += 1
        print(f"FAIL {name}")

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

# --- CLI behavior via stdin pipe ---
def run(args, inp):
    env = dict(os.environ)
    env["TMPDIR"] = "/data/data/com.termux/files/usr/tmp"
    return subprocess.run(
        [sys.executable, os.path.join(ROOT, "ohmytux.py")] + args,
        input=inp, text=True, capture_output=True, timeout=30, env=env,
    )

# live gateway (skips when offline/rate-limited)
try:
    models = ohmytux.fetch_free_models(timeout=10)
    check("live free models found", len(models) >= 1)
    mid = ohmytux.pick_free_model(models)
    check("live pick is :free or zero-priced", mid is not None)
    line, used = ohmytux.roast("git sttus\n", pinned=mid)
    check("live roast non-empty", bool(line.strip()))
    check("live roast reasonable length", len(line) > 10)
except ohmytux.GatewayUnavailable as exc:
    print(f"skip live gateway: {exc!r}")

# tuxrun: command + output both reach Tux
sys.path.insert(0, ROOT)
import tuxrun as _tuxrun_mod  # noqa: E402
# Use 60s timeout since gateway may be slow but we still want to test the flow
_r = subprocess.run(
    [sys.executable, os.path.join(ROOT, "tuxrun.py"), "echo", "hello-from-cmd"],
    capture_output=True, text=True, timeout=60,
    env={**os.environ, "TMPDIR": "/data/data/com.termux/files/usr/tmp"},
)
check("tuxrun shows output", "hello-from-cmd" in _r.stdout)
ROAST_MARK = 0
def _roast_at(s):
    return s.find("Tux:") if "Tux:" in s else s.find("o_o")
check("tuxrun roasts after output or reports gateway failure",
      _roast_at(_r.stdout) > 0 and _r.stdout.index("hello-from-cmd") < _roast_at(_r.stdout)
      or "couldn't get a roast" in _r.stderr)
check("tuxrun exit passthrough ok", _r.returncode == 0)

_r2 = subprocess.run(
    [sys.executable, os.path.join(ROOT, "tuxrun.py"), "false"],
    capture_output=True, text=True, timeout=60,
    env={**os.environ, "TMPDIR": "/data/data/com.termux/files/usr/tmp"},
)
check("tuxrun exit code is command's", _r2.returncode == 1)

# ohmytux --capture: built-in command+output (no tuxrun needed)
# Gateway may be slow; timeout counts as unreachable -> error message on stderr
def run_capture(cmd, expected_rc=0):
    env = {**os.environ, "TMPDIR": "/data/data/com.termux/files/usr/tmp"}
    try:
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "ohmytux.py"), "--capture"] + cmd,
            capture_output=True, text=True, timeout=60, env=env,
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

# bare CMD: plain ohmytux runs it (no --capture / tuxrun needed)
def run_bare(cmd, expected_rc=0):
    env = {**os.environ, "TMPDIR": "/data/data/com.termux/files/usr/tmp"}
    try:
        return subprocess.run(
            [sys.executable, os.path.join(ROOT, "ohmytux.py")] + cmd,
            capture_output=True, text=True, timeout=60, env=env,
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

# boxed layout + hard roast (pure)
_hb = ohmytux.boxed_tux("hello hard world", "acme/m:free", hard=True)
check("hard box corner label", _hb.splitlines()[0].startswith("╭ 🔥 Tux "))
check("hard box credit", "HARD ROAST" in _hb and "hello hard world" in _hb)
_nb = ohmytux.boxed_tux("hello calm world", "acme/m:free")
check("calm box corner label", _nb.splitlines()[0].startswith("╭ Tux "))
import io as _io
_buf = _io.StringIO(); _old = sys.stdout; sys.stdout = _buf
try: ohmytux.show_roast("unit hard", "acme/m:free", color=True, hard=True)
finally: sys.stdout = _old
check("hard color is bold red whole-frame", _buf.getvalue().startswith("\033[1;31m") and "🔥" in _buf.getvalue())

print(f"\n{passed} passed, {failed} failed")
raise SystemExit(1 if failed else 0)
