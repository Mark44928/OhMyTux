#!/data/data/com.termux/files/usr/bin/env python3
"""tuxrun — run a command, show its output, then roast the whole thing.

    tuxrun git status
    tuxrun git sttus

Runs your command exactly as typed, prints its combined stdout+stderr,
THEN pipes '$ <your command>' + that output + '(exit code: N)' to
ohmytux for a roast — Tux reacts to the command's exit status too.
A failing command also gets an `── exit N ──` marker between the output
and the roast (like `ohmytux <cmd>`); on success there is none.
Exit code is your command's, not Tux's — scripts keep working.

Extra flags after the command go to the command. Flags before it are
tuxrun's own and get passed on to the roaster:
    tuxrun --no-color ls -la
    tuxrun --style poet ls -la        # classic, gentle, brutal, poet
    tuxrun --hard-roast git sttus     # alias for --style brutal

Each argument is shell-quoted, so argv words stay whole even when they
contain spaces; shell syntax inside one argument is passed as a literal
word. For pipelines/redirection, hand them to a shell:
    tuxrun sh -c 'ls | wc -l'
"""

import shlex
import subprocess
import sys
import os


def build_payload(cmd_str, output, returncode):
    """Capture payload for the roaster: command as typed, combined output,
    then its exit code. Must stay in sync with ohmytux.build_capture_payload
    (a regression test enforces this)."""
    lines = [f"$ {cmd_str}"]
    if output:
        lines.append(output.rstrip("\n"))
    lines.append(f"(exit code: {returncode})")
    return "\n".join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    no_color = False
    style_args = []  # forwarded to ohmytux (--style / --hard-roast)
    i = 0
    while i < len(argv):
        if argv[i] == "--no-color":
            no_color = True
            i += 1
        elif argv[i] == "--hard-roast":
            style_args.append("--hard-roast")
            i += 1
        elif argv[i] == "--style":
            if i + 1 >= len(argv):
                print("error: --style needs a value (classic, gentle, brutal, poet)",
                      file=sys.stderr)
                return 2
            style_args += ["--style", argv[i + 1]]
            i += 2
        elif argv[i].startswith("--style="):
            style_args.append(argv[i])  # --style=NAME form; argparse reads it
            i += 1
        elif argv[i] in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        else:
            break
    cmd = argv[i:]
    if not cmd:
        print("Usage: tuxrun [--no-color] [--style NAME | --hard-roast] <command...>",
              file=sys.stderr)
        print("Example: tuxrun git sttus", file=sys.stderr)
        return 2

    # Run the user's command via the shell. Each argv word is shell-quoted
    # so it stays one argument; shell syntax inside a single word is passed
    # literally (use `tuxrun sh -c 'ls | wc'` for pipelines).
    cmd_str = " ".join(shlex.quote(c) for c in cmd)
    proc = subprocess.run(
        cmd_str, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace",
    )
    output = proc.stdout or ""
    sys.stdout.write(output)
    if output and not output.endswith("\n"):
        sys.stdout.write("\n")
    if proc.returncode != 0:
        # Same failure marker ohmytux --capture prints: keeps the status
        # visible when output scrolls by. Never on success, never in plain
        # pipes (tuxrun always knows the command's rc, so this is capture).
        mark = f"── exit {proc.returncode} ──"
        color = (not no_color and not os.environ.get("NO_COLOR")
                 and sys.stdout.isatty())
        sys.stdout.write(("\033[1;31m" + mark + "\033[0m") if color else mark)
        sys.stdout.write("\n")
    sys.stdout.flush()  # show output BEFORE the roast, even when piped

    # Keep this payload shape in sync with ohmytux.build_capture_payload:
    # command as typed, combined output, then its exit code.
    payload = build_payload(cmd_str, output, proc.returncode)
    here = os.path.dirname(os.path.abspath(__file__))
    ohmytux = os.path.join(here, "ohmytux.py")
    if not os.path.isfile(ohmytux):
        # installed layout: ohmytux sits next to tuxrun in $PREFIX/bin
        ohmytux = os.path.join(here, "ohmytux")
    if not os.path.isfile(ohmytux):
        # broken install: say so instead of raising FileNotFoundError
        print("tuxrun: cannot find the ohmytux roaster next to tuxrun — "
              "reinstall with `make install`", file=sys.stderr)
        return proc.returncode
    roast_args = [sys.executable, ohmytux]
    if no_color:
        roast_args.append("--no-color")
    roast_args += style_args
    subprocess.run(roast_args, input=payload, text=True)
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
