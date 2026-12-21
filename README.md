# OhMyTux

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Run a command, get roasted for the command *and* its output.** · [**Live page**](https://mark44928.github.io/OhMyTux/)

![OhMyTux (live site)](docs/screenshot-web.png)

```bash
ohmytux git sttus
ohmytux git status
ohmytux ls -la
ohmytux --style poet ls -la        # rhyming-verse roast
ohmytux --style gentle git sttus   # kind nudges instead of insults
ohmytux --hard-roast git sttus     # merciless mode: whole Tux goes bold red
```

Just `ohmytux <command>` — it runs your command exactly as typed, shows you its output, then hands Tux **all three**: `$ git sttus`, everything it printed, *and* its exit code (`(exit code: 1)`), so Tux roasts the whole situation — failures get hammered, suspiciously successful runs get side-eyed. A failing command is also marked with an `── exit N ──` line between the output and the roast. Exit code stays your command's. (`--capture` is the same thing spelled out; `tuxrun` is the wrapper binary.)

Prefer piping yourself? That still works — Tux roasts whatever text/output you pipe in (typo, error, valid output, prose):

```bash
git sttus 2>&1 | ohmytux
echo "rm -rf / --no-preserv-root" | ohmytux
ls | ohmytux
```

> **Pipes carry stdout only.** `cat missing.sh | ohmytux` gives Tux nothing (cat’s error went to stderr) — Tux roasts the empty pipe and tells you why. To roast the error itself, merge stderr: `cat missing.sh 2>&1 | ohmytux` — or just use `ohmytux cat missing.sh`, which captures both for you.

No API key. No `pip install`. Python standard library only. Works on Termux and Linux.

## Roast styles

`--style` picks Tux's mood; every style still reacts to the command, the output, and the exit code:

| Style | Mood | Notes |
|---|---|---|
| `classic` (default) | sarcastic Linus-style review | the standard roast |
| `gentle` | warm, wry nudges | one small joke, points at the fix |
| `brutal` | merciless | whole boxed Tux renders bold red (🔥); `--hard-roast` is an alias |
| `poet` | rhyming verse | 4-8 lines about your command crimes |

```bash
ohmytux --style gentle git sttus
ohmytux --style poet --no-color ls -la
ohmytux --style brutal make errors
```

`tuxrun` passes style flags through too: `tuxrun --style poet git sttus`, `tuxrun --hard-roast git sttus`, `tuxrun --no-color ls -la` (flags *before* the command are tuxrun's; flags after go to the command).

## How it works

1. Easiest: `ohmytux <your command>` — runs it, shows the output, then roasts command+output together. Or pipe *anything* in yourself: `something | ohmytux` (stdin must be a pipe; a bare `ohmytux` on a terminal just shows help).
2. OhMyTux asks the [Kilo AI Gateway](https://kilo.ai/docs/gateway) for its free models (`GET /api/v1/models`, no auth) and auto-picks one — models tagged `:free` (anonymous access, 200 req/hour/IP). A preferred model wins; otherwise the first free one. Failures fall through to the next free model.
3. It sends your input to that model's chat completion with a “you are Tux, roast them” prompt — one prompt per `--style` (classic/gentle/brutal/poet). In capture mode the payload ends with `(exit code: N)`, so the model reacts to how the command actually ended.
4. **Brutal mode (`--style brutal`, alias `--hard-roast`):** unleashed prompt (merciless, still no profanity); the whole boxed Tux — border, label, figure — renders bold red in color mode.

If the gateway cannot be reached, Tux says so plainly and exits 1; there is no fake offline roast.

## Quick start

```bash
python3 ohmytux.py git sttus       # run + roast command and output
python3 ohmytux.py --style poet git sttus
python3 ohmytux.py --help          # (or run it bare on a terminal)
echo "git sttus" | python3 ohmytux.py
python3 ohmytux.py --list-models   # see what free models are on offer
python3 tuxrun.py --hard-roast git sttus   # wrapper binary, flags pass through
make install                       # -> $PREFIX/bin/{ohmytux,tuxrun} (Termux default)
```

Optional: `KILO_API_KEY` in the environment unlocks paid models too; without it, only free models are used, keyless. Free availability changes over time (e.g. `meta/muse-ember-1.1:free` may not stay free), so don't hardcode one — run `--list-models` for today's list, or pin with `--model ID` / `OHMYTUX_MODEL=...`. Default auto-pick follows the gateway's `preferredIndex`, then fallthrough order.

## Real output

```
$ ohmytux git sttus
git: 'sttus' is not a git command. See 'git --help'.

The most similar command is
	status
── exit 1 ──
╭ Tux ───────────────────────────────────────────────────────────╮
│ Your fingers found every key except the right ones — git       │
│ status needs a single t, not a stutter. The repo is fine; your │
│ keyboard muscle memory is the bug.                             │
╰────────────────────────────────────────────────────────────────╯

      .--.
     |o_o |
     |:_/ |
    //   \ \
   (|     | )
  /'\_   _/`\
  \___)=(___/
(roasted by nvidia/nemotron-3-ultra-550b-a55b:free via Kilo free gateway)
```

(Auto-picked model varies; the roast is generated live. The `── exit 1 ──` mark and the exit code in the payload appear in capture mode — `ohmytux <cmd>` / `tuxrun <cmd>` — never in plain pipes.)

## Why Python

JSON, HTTP, pipes and subprocess glue are all stdlib one-liners in Python. C would need a hand-rolled HTTP/JSON client for zero user benefit; C++ would too. Python `urllib` + `sys.stdin.isatty()` does the whole job.

## Privacy

Your piped input is sent to the gateway model you (or auto-pick) chose. Don't pipe secrets, tokens, or private logs.

## Tests

```bash
make check   # compile + unit tests (gateway mocked) + pipe behavior
             # (the live-gateway smoke test skips when it's unreachable)
```

## Related Mark44928 projects

- [OneShotAITux](https://github.com/Mark44928/OneShotAITux) — one-shot keyless chat (ohaitux)
- [TuxMorph](https://github.com/Mark44928/TuxMorph) — living ASCII Tux that reacts to your system
- [SnakTUI](https://github.com/Mark44928/SnakTUI) — neon terminal Snake
- [KeylessChat](https://github.com/Mark44928/KeylessChat) — free-model browser chat (no login)
- [M3UonWeb](https://github.com/Mark44928/M3UonWeb) — browser playlist player
- Full hub: [Mark44928](https://mark44928.github.io/Mark44928/)
