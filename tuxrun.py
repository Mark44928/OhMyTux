#!/data/data/com.termux/files/usr/bin/env python3
"""tuxrun — run a command, show its output, then roast the whole thing.

    tuxrun git status
    tuxrun git sttus

Runs your command exactly as typed, prints its combined stdout+stderr,
THEN pipes '$ <your command>' + that output to ohmytux for a roast.
Exit code is your command's, not Tux's — scripts keep working.

Extra flags after the command go to the command. Flags before it are
tuxrun's own:
    tuxrun --offline git sttus
    tuxrun --no-color ls -la
"""

import shlex
import subprocess
import sys
import os


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    offline = False
    no_color = False
    i = 0
    while i < len(argv):
        if argv[i] == "--offline":
            offline = True
            i += 1
        elif argv[i] == "--no-color":
            no_color = True
            i += 1
        elif argv[i] in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        else:
            break
    cmd = argv[i:]
    if not cmd:
        print("Usage: tuxrun [--offline] [--no-color] <command...>", file=sys.stderr)
        print("Example: tuxrun git sttus", file=sys.stderr)
        return 2

    # Run the user's command via the shell so pipes/redirection work as typed.
    cmd_str = " ".join(shlex.quote(c) for c in cmd)
    proc = subprocess.run(
        cmd_str, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True,
    )
    output = proc.stdout or ""
    sys.stdout.write(output)
    if output and not output.endswith("\n"):
        sys.stdout.write("\n")
    sys.stdout.flush()  # show output BEFORE the roast, even when piped

    payload = f"$ {cmd_str}\n{output}"
    here = os.path.dirname(os.path.abspath(__file__))
    ohmytux = os.path.join(here, "ohmytux.py")
    if not os.path.isfile(ohmytux):
        # installed layout: ohmytux sits next to tuxrun in $PREFIX/bin
        ohmytux = os.path.join(here, "ohmytux")
    roast_args = [sys.executable, ohmytux]
    if offline:
        roast_args.append("--offline")
    if no_color:
        roast_args.append("--no-color")
    subprocess.run(roast_args, input=payload, text=True)
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
