"""Capture docs/demo.png: the terminal dialling a scripted BBS inside VICE.

Run from the repository root after `make`:

    python3 tools/demo.py
"""

import sys
from pathlib import Path

from apng import write_apng
from vice_driver.display import parse_display_response, parse_palette_response
from vice_driver.keys import text_to_chords

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests" / "integration"))
from terminal import session, wait_for_input  # pylint: disable=wrong-import-position

OUT = "docs/demo.png"

ESC = "\x1b"
GFX, ASCII = ESC + "(0", ESC + "(B"


def sgr(*n):
    """Encode ANSI character attributes."""
    return ESC + "[" + ";".join(str(i) for i in n) + "m"


SCRIPT = [
    "\r\n",
    sgr(1, 36) + GFX + "lqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqk" + ASCII + "\r\n",
    GFX
    + "x"
    + ASCII
    + sgr(1, 37)
    + "     t h e   n i g h t   o w l      "
    + sgr(1, 36)
    + GFX
    + "x"
    + ASCII
    + "\r\n",
    GFX
    + "x"
    + ASCII
    + sgr(36)
    + "      40 columns  ~  8 bits         "
    + sgr(1, 36)
    + GFX
    + "x"
    + ASCII
    + "\r\n",
    GFX + "mqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqj" + ASCII + sgr(0) + "\r\n",
    "\r\n",
    "".join(sgr(30 + c) + sgr(7) + "  " + sgr(0) for c in range(8)) + "\r\n",
    "\r\n",
    sgr(1, 33) + "login: " + sgr(0),
]

MENU = [
    "\r\n\r\n",
    sgr(1, 32) + "  welcome back, commodore.\r\n" + sgr(0),
    "\r\n",
    sgr(36)
    + "  [1]"
    + sgr(0)
    + " messages     "
    + sgr(36)
    + "[4]"
    + sgr(0)
    + " doors\r\n",
    sgr(36)
    + "  [2]"
    + sgr(0)
    + " files        "
    + sgr(36)
    + "[5]"
    + sgr(0)
    + " chat\r\n",
    sgr(36)
    + "  [3]"
    + sgr(0)
    + " news         "
    + sgr(36)
    + "[q]"
    + sgr(0)
    + " logoff\r\n",
    "\r\n",
    sgr(1, 30) + "  last 5 callers:\r\n" + sgr(0),
] + [f"  {n:02d}. caller from node {n}\r\n" for n in range(1, 9)]

IAC, SB, SE, WILL, DO = 255, 250, 240, 251, 253
OPT_TTYPE, OPT_NAWS, OPT_SGA = 24, 31, 3


def main():
    """Capture the terminal after each protocol event and application update."""
    frames = []
    with session() as term:
        bm = term.bm
        palette = parse_palette_response(bm.palette_get())

        def grab(copies=1):
            wait_for_input(bm)
            snap = parse_display_response(bm.display_get())
            frames.extend([(snap.debug_width, snap.debug_height, snap.bitmap)] * copies)

        grab(5)
        term.key("RETURN")
        grab(4)
        term.key("RETURN")
        term.server.wait(0, lambda data: data.endswith(b"\r"), "dial string")
        term.send(b"\r\nCONNECT 38400\r\n")
        grab(4)
        mark = term.server.mark()
        term.send(bytes([IAC, DO, OPT_TTYPE, IAC, DO, OPT_NAWS, IAC, WILL, OPT_SGA]))
        term.server.wait(mark, lambda data: bytes([IAC, DO, OPT_SGA]) in data, "SGA")
        term.send(bytes([IAC, SB, OPT_TTYPE, 1, IAC, SE]))
        reply = bytes([IAC, SB, OPT_TTYPE, 0]) + b"VT102" + bytes([IAC, SE])
        term.server.wait(mark, lambda data: reply in data, "terminal type")
        for line in SCRIPT:
            term.send(line.encode("latin-1"))
            grab()
        mark = term.server.mark()
        for chord in text_to_chords("commodore"):
            term.key(*chord)
            grab()
        term.key("RETURN")
        term.server.wait(mark, lambda data: data.endswith(b"commodore\r\x00"), "login")
        for line in MENU:
            term.send(line.encode("latin-1"))
            grab()
        grab(8)

    width, height, _ = frames[0]
    write_apng(OUT, [f[2] for f in frames], palette, width, height, delay=(3, 10))
    print(f"{OUT}: {len(frames)} frames, {width}x{height}")


if __name__ == "__main__":
    main()
