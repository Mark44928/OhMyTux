# OhMyTux

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Run a command, get roasted for the command *and* its output.** · [**Live page**](https://mark44928.github.io/OhMyTux/)

```bash
ohmytux git sttus
ohmytux git status
ohmytux ls -la
ohmytux --hard-roast git sttus   # merciless mode: whole Tux goes bold red
```

Just `ohmytux <command>` — it runs your command exactly as typed, shows you its output, then hands Tux **both** `$ git sttus` and everything it printed, so Tux roasts the whole situation, not just the text. Exit code stays your command's. (`--capture` is the same thing spelled out; `tuxrun` is the wrapper binary.)

Prefer piping yourself? That still works — Tux roasts whatever text/output you pipe in (typo, error, valid output, prose):

```bash
git sttus 2>&1 | ohmytux
echo "rm -rf / --no-preserv-root" | ohmytux
ls | ohmytux
```

> **Pipes carry stdout only.** `cat missing.sh | ohmytux` gives Tux nothing (cat’s error went to stderr) — Tux roasts the empty pipe and tells you why. To roast the error itself, merge stderr: `cat missing.sh 2>&1 | ohmytux` — or just use `ohmytux cat missing.sh`, which captures both for you.

No API key. No `pip install`. Python standard library only. Works on Termux and Linux.

## How it works

1. Easiest: `ohmytux <your command>` — runs it, shows the output, then roasts command+output together. Or pipe *anything* in yourself: `something | ohmytux` (stdin must be a pipe; a bare `ohmytux` on a terminal just shows help).
2. OhMyTux asks the [Kilo AI Gateway](https://kilo.ai/docs/gateway) for its free models (`GET /api/v1/models`, no auth) and auto-picks one — models tagged `:free` (anonymous access, 200 req/hour/IP). A preferred model wins; otherwise the first free one. Failures fall through to the next free model.
3. It sends your input to that model's chat completion with a “you are Tux, roast them” prompt.
4. **Offline fallback:** if the gateway is unreachable, rate-limited, or you pass `--offline`, Tux roasts from built-in lines instead. Tux never leaves you hanging.
5. **Hard mode (`--hard-roast`):** unleashed prompt (merciless, still no profanity) + harder offline lines; the whole boxed Tux — border, label, figure — renders bold red in color mode.

## Quick start

```bash
python3 ohmytux.py git sttus       # run + roast command and output
python3 ohmytux.py --help          # (or run it bare on a terminal)
echo "git sttus" | python3 ohmytux.py
echo "git sttus" | python3 ohmytux.py --offline
python3 ohmytux.py --list-models   # see what free models are on offer
make install                       # -> $PREFIX/bin/{ohmytux,tuxrun} (Termux default)
```

Optional: `KILO_API_KEY` in the environment unlocks paid models too; without it, only free models are used, keyless. Free availability changes over time (e.g. `meta/muse-ember-1.1:free` may not stay free), so don't hardcode one — run `--list-models` for today's list, or pin with `--model ID` / `OHMYTUX_MODEL=...`. Default auto-pick follows the gateway's `preferredIndex`, then fallthrough order.

## Real output

```
$ echo "git sttus" | ohmytux
      .--.
     |o_o |
     |:_/ |
    //   \ \
   (|     | )
  /'\_   _/`\
  \___)=(___/
Tux: Your fingers found every key except the right ones — `git status` only needs one 't', not a stutter.
(roasted by nvidia/nemotron-3-ultra-550b-a55b:free via Kilo free gateway)
```

(Auto-picked model varies; the roast is generated live.)

## Why Python

JSON, HTTP, pipes and subprocess glue are all stdlib one-liners in Python. C would need a hand-rolled HTTP/JSON client for zero user benefit; C++ would too. Python `urllib` + `sys.stdin.isatty()` does the whole job.

## Privacy

Your piped input is sent to the gateway model you (or auto-pick) chose. Don't pipe secrets, tokens, or private logs. `--offline` sends nothing anywhere.

## Tests

```bash
make check   # compile + unit tests + pipe behavior (live test skips when offline)
```

## Related Mark44928 projects

- [OneShotAITux](https://github.com/Mark44928/OneShotAITux) — one-shot keyless chat (ohaitux)
- [TuxMorph](https://github.com/Mark44928/TuxMorph) — living ASCII Tux that reacts to your system
- [SnakTUI](https://github.com/Mark44928/SnakTUI) — neon terminal Snake
- [KeylessChat](https://github.com/Mark44928/KeylessChat) — free-model browser chat (no login)
- [M3UonWeb](https://github.com/Mark44928/M3UonWeb) — browser playlist player
- Full hub: [Mark44928](https://mark44928.github.io/Mark44928/)
