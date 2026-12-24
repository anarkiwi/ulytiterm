"""Drives ulytiterm.d64 in VICE and asserts terminal behaviour end to end.

The emulator gets an REU and a SwiftLink whose modem line is a TCP connection
back to :mod:`server`, so the C64 dials the fake BBS. One container serves the
whole module and the tests run in order, each leaving the state the next wants.
"""

from __future__ import annotations

import pytest
import screen as scr
from terminal import session


@pytest.fixture(scope="module", name="term")
def terminal_session():
    """Share a single connected session across ordered protocol tests."""
    with session() as terminal:
        yield terminal


DIAL = b"ATDTbbs.fozztexx.com:23\r"

IAC, SE, SB, WILL, DO = 0xFF, 0xF0, 0xFA, 0xFB, 0xFD
OPT_SGA, OPT_TTYPE, OPT_NAWS = 3, 24, 31
SUB_IS, SUB_SEND = 0, 1


def test_connect_screen(term):
    """Check device and memory detection."""
    snap = term.screen()
    assert "ulytiterm" in snap.row(0)
    assert snap.has("device  swiftlink")
    assert snap.has("reu     16384k")
    assert snap.has("host: bbs.fozztexx.com")


def test_dial(term):
    """Verify the exact modem command."""
    mark = term.server.mark()
    term.key("RETURN")
    assert term.screen().has("port: 23")
    term.key("RETURN")
    got = term.server.wait(mark, lambda b: b.endswith(b"\r"), "the dial string")
    assert got == DIAL


def test_telnet_negotiation(term):
    """Check Telnet options and the VT102 reply."""
    mark = term.server.mark()
    term.send(bytes([IAC, DO, OPT_TTYPE, IAC, DO, OPT_NAWS, IAC, WILL, OPT_SGA]))
    want = [
        bytes([IAC, WILL, OPT_TTYPE]),
        bytes([IAC, WILL, OPT_NAWS]),
        bytes([IAC, SB, OPT_NAWS, 0, 40, 0, 25, IAC, SE]),
        bytes([IAC, DO, OPT_SGA]),
    ]
    term.server.wait(
        mark, lambda b: all(w in b for w in want), "the negotiation replies"
    )

    mark = term.server.mark()
    term.send(bytes([IAC, SB, OPT_TTYPE, SUB_SEND, IAC, SE]))
    ttype = bytes([IAC, SB, OPT_TTYPE, SUB_IS]) + b"VT102" + bytes([IAC, SE])
    term.server.wait(mark, lambda b: ttype in b, "the terminal type reply")


def test_text_and_ansi(term):
    """Check ANSI colours and reverse video."""
    term.send(
        b"\x1b[2J\x1b[H"
        b"\x1b[31mred\x1b[0m\r\n"
        b"\x1b[1;32mgreen\x1b[0m\r\n"
        b"\x1b[7mrev\x1b[0m\r\n"
        b"plain\r\n"
    )
    snap = term.screen()
    assert snap.row(3).startswith("plain")
    assert snap.row(0).startswith("red")
    assert snap.row(1).startswith("green")
    assert snap.row(2).startswith("rev")
    assert [snap.colour(0, c) for c in range(3)] == [2, 2, 2]
    assert [snap.colour(1, c) for c in range(5)] == [13] * 5
    assert [snap.colour(3, c) for c in range(5)] == [15] * 5
    assert all(snap.code(2, c) & 0x80 for c in range(3))
    assert not snap.code(0, 0) & 0x80


def test_dec_special_graphics(term):
    """Check DEC line drawing codes."""
    term.send(b"\x1b[2J\x1b[H\x1b(0lqk\r\nx x\r\nmqj\r\n\x1b(Babc\r\n")
    snap = term.screen()
    assert snap.row(3).startswith("abc")
    assert [snap.code(0, c) for c in range(3)] == [
        scr.GFX_UL,
        scr.GFX_HORIZ,
        scr.GFX_UR,
    ]
    assert [snap.code(1, c) for c in range(3)] == [scr.GFX_VERT, 0x20, scr.GFX_VERT]
    assert [snap.code(2, c) for c in range(3)] == [
        scr.GFX_LL,
        scr.GFX_HORIZ,
        scr.GFX_LR,
    ]
    assert [snap.code(3, c) for c in range(3)] == [0x01, 0x02, 0x03]


def test_scroll(term):
    """Verify the scroll region contents."""
    lines = 40
    term.send(
        b"\x1b[2J\x1b[H" + b"".join(b"line %d\r\n" % n for n in range(1, lines + 1))
    )
    snap = term.screen()
    assert snap.row(scr.ROWS - 2).startswith(f"line {lines}")
    first = lines - (scr.ROWS - 1) + 1
    got = [snap.row(r).rstrip() for r in range(scr.ROWS - 1)]
    assert got == [f"line {n}" for n in range(first, lines + 1)]


def test_keyboard(term):
    """Check outgoing text and Telnet line endings."""
    mark = term.server.mark()
    term.type("hello")
    term.server.wait(mark, lambda b: b == b"hello", "the typed text")
    mark = term.server.mark()
    term.key("RETURN")
    term.server.wait(
        mark, lambda b: b == b"\r\x00", "carriage return with the telnet NUL"
    )


def test_scrollback(term):
    """Round-trip the live screen through scrollback."""
    live = term.screen()
    scrolled = f"line {40 - (scr.ROWS - 1)}"
    term.key("F5")
    back = term.screen()
    assert back.row(0).startswith(scrolled)
    assert back.row(scr.ROWS - 1).startswith("scrollback")
    assert all(back.code(scr.ROWS - 1, c) & 0x80 for c in range(10))
    term.key("CRSRUD")
    restored = term.screen()
    assert restored.masked() == live.masked()
    assert restored.colours == live.colours


def test_80_columns(term):
    """Verify NAWS and horizontal panning."""
    mark = term.server.mark()
    term.key("LSHIFT", "F7")  # f8
    naws80 = bytes([IAC, SB, OPT_NAWS, 0, 80, 0, 25, IAC, SE])
    term.server.wait(mark, lambda b: naws80 in b, "the 80 column window size")
    term.send(b"a" * 39)
    snap = term.screen()
    assert snap.row(0).startswith("a" * 39)
    assert not snap.has("panned")
    term.send(b"panned")
    snap = term.screen()
    assert snap.has("panned")
    assert snap.row(0).startswith("a" * 31 + "panned")


def test_disconnect(term):
    """Return to the connection form after hangup."""
    term.key("F7")
    assert term.screen().has("connection closed")
    term.key("RETURN")
    snap = term.screen()
    assert snap.has("host:")
    assert "ulytiterm" in snap.row(0)
