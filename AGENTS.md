# AGENTS.md — OhMyTux

## Project

Tiny Python CLI (stdlib only, no deps, no build): pipe anything into `ohmytux` and Tux roasts it via a keyless Kilo gateway free model; `ohmytux <cmd>` (also `--capture` / `tuxrun`) runs a command, show its output, then roast command+output+exit code together in the chosen style (`--style`: classic/gentle/brutal/poet; `--hard-roast` is the legacy alias for brutal). Termux + Linux. Two files ship: `ohmytux.py` (roaster, incl. `--capture`) and `tuxrun.py` (runner wrapper). Tests in `tests/test_ohmytux.py` (pure helpers + mocked-gateway behavior + pipe behavior + live-gateway smoke that skips when offline).

## Termux Notes

- Working dir: `~/repos/OhMyTux` (/data/data/com.termux/files/home/repos/OhMyTux)
- Use `TMPDIR=/data/data/com.termux/files/usr/tmp` for any temp work.
- Shebangs are Termux: `#!/data/data/com.termux/files/usr/bin/env python3`. Never `/usr/bin/env`.
- Install target is `$PREFIX/bin` (`make install`); no sudo, no FHS paths.

## Invariants

- **Stdlib only.** No `pip install`, no virtualenv tricks. `urllib` + `json` + `sys.stdin.isatty()` is the whole stack.
- **Keyless by default.** Anonymous gateway access works only for free models (`:free` suffix or `isFree: true`). Zero pricing alone is NOT enough (some paid ids price prompt at 0 but still 401 keyless). `KILO_API_KEY` is optional opt-in.
- **Never hardcode a free model.** Free availability churns (`meta/muse-ember-1.1:free` may stop being free). Auto-pick follows the gateway `/models` catalog order / `preferredIndex`; fall through remaining free models on empty/failed replies. If every candidate fails, raise `GatewayUnavailable` — no canned fallback. `--list-models` is the live source of truth.
- **Pipe semantics:** help shows ONLY on a bare terminal run. Any piped input — typos, errors, valid output, prose, even an empty pipe — gets roasted. Pipes carry stdout only; `cat missing | ohmytux` roasts the empty pipe and explains `2>&1`. Do not re-add help-on-empty.
- **`ohmytux <cmd>` / `tuxrun` exit code is the wrapped command's**, the roast never changes it. Both capture combined stdout+stderr themselves, so no `2>&1` needed there. Plain pipes can never carry the command itself — `--capture`/`tuxrun` exist for that.
- **Exit-code reaction:** capture mode sends `(exit code: N)` to the model via `build_capture_payload`; `tuxrun.py` builds the same payload shape — keep the two in sync. A failing command also gets an `── exit N ──` marker between output and roast (never on success, never in plain pipes).
- **Roast styles:** `--style classic|gentle|brutal|poet` picks the system prompt (`ROAST_STYLES`); `--hard-roast` is the legacy alias for `brutal` (unleashed prompt; color mode paints the whole boxed frame bold red, 🔥 corner). Keep profanity out in every style.
- **Tokens:** `max_tokens` is 2000 (reasoning models burn tokens thinking; 120/300 produced empty roasts). Roast output capped at `MAX_ROAST_CHARS`; input capped at `MAX_INPUT_CHARS`. Keep caps — they bound prompt-injection blast radius from piped text.
- **`make check` is the gate**: py_compile + full test suite incl. live-gateway smoke (skips cleanly offline). It must stay fast and green. Gateway-dependent logic (prompt pick, streaming, fallback chain, `main` flows) is tested mocked — patch `urllib.request.urlopen` or `fetch_free_models`/`ai_roast`; only the smoke test makes live calls.
- Piped input is sent to the gateway model. Never log/store it anywhere. If the gateway is unreachable, the roast is skipped with a clear error.

## Commands

```bash
make check
make install                      # -> $PREFIX/bin/{ohmytux,tuxrun}
echo "git sttus" | python3 ohmytux.py
python3 ohmytux.py git sttus
python3 ohmytux.py --style poet git sttus
python3 tuxrun.py git sttus
python3 tuxrun.py --hard-roast git sttus
python3 ohmytux.py --list-models
```

## Tasks

- Model picking change: `is_free_model` / `pick_free_model` are pure — test them with fake catalogs first.
- Gateway change: base URL is `https://ai-gateway.kilo.ai/api/v1` (OpenAI-compatible `/models`, `/chat/completions`). Verify against live docs before changing; free = `:free` or `isFree`, 200 req/h/IP anonymous.
