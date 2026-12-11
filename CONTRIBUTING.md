# Contributing to OhMyTux

Thanks for wanting to improve OhMyTux! A few ground rules before you code.

## Ground rules

1. **Standard library only.** No new dependencies, ever. If it needs a
   package, it doesn't belong in OhMyTux.
2. **Keyless by default.** Anonymous Kilo gateway access must keep working
   for free models (`:free` suffix or `isFree`). Never hardcode a specific
   free model id — availability churns; auto-pick from the live catalog.
3. **Any piped input gets roasted.** Typos, errors, valid output, prose,
   even an empty pipe. Help shows only on a bare terminal run. Don't
   narrow this back to "broken commands only".
4. **Roasts stay kind.** Witty, Linus-review energy, never profane, never
   cruel. The offline fallback lines set the tone.
5. **Match the existing layout**: `ohmytux.py` (roaster + gateway, incl. bare-CMD/`--capture` run-and-roast), `tuxrun.py` (run command, show output,
   roast command+output — same payload as `--capture`), `tests/test_ohmytux.py`.
   Pure helpers (`is_free_model`, `pick_free_model`, `offline_roast`) stay pure and testable headlessly.

## Getting started

1. Clone and run: `python3 ohmytux.py --help`, `echo "git sttus" | python3 ohmytux.py`.
2. Run the tests: `make check` — compile, unit tests, pipe behavior, and
   a live-gateway smoke (skips cleanly offline). All must pass.
3. Optional install: `make install` (-> `$PREFIX/bin`).

## Pull requests

- One feature/fix per PR; keep the diff focused.
- New roast branches need a test case. Gateway/picking changes need fake-catalog tests first.
- Commit style: short imperative subject (`fix: roast empty pipes`, `feat: ...`).

## Reporting issues

Open an issue with your command, what you piped (or `tuxrun` line), your
`python3 --version`, Termux vs Linux, and whether `--offline` reproduces it.
Never paste secrets or private logs — Tux roasts those too, but GitHub keeps them forever.
