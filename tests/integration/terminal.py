"""Live terminal and fake BBS shared by the tests and demo."""

from __future__ import annotations

import os
import subprocess
from contextlib import contextmanager

import screen as scr
from server import FakeServer
from vice_driver import (
    BinMon,
    DiskMount,
    ViceContainer,
    chord_to_keys,
    wait_for_state,
)
from vice_driver.binmon import CHECK_LOAD
from vice_driver.keys import text_to_chords

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
D64 = os.path.join(REPO, "ulytiterm.d64")
IMAGE = os.environ.get("VICE_IMAGE", "anarkiwi/asid-vice:latest")
GATEWAY_FALLBACK = "172.17.0.1"
BOOT_TIMEOUT = 120.0
# The 6551's data register: acia.c's REG_DATA, at the ACIA base ($de00).
ACIA_DATA = 0xDE00


def _docker(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _gateway() -> str:
    """Address the container reaches a host listener on. ULYTITERM_SERVER
    overrides it, e.g. when the tests themselves run in a container."""
    if os.environ.get("ULYTITERM_SERVER"):
        return os.environ["ULYTITERM_SERVER"]
    try:
        gw = _docker(
            "network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}"
        )
    except (subprocess.CalledProcessError, OSError):
        return GATEWAY_FALLBACK
    return gw or GATEWAY_FALLBACK


GETIN = 0xFFE4
SCAN_DONE = 0xEB42
LAST_KEY = 0xC5
QUEUE_SIZE = 0xC6
NO_KEY = 0x40


def wait_for_input(bm: BinMon, timeout: float = 120) -> None:
    """Wait for the terminal to call GETIN."""
    if not bm.run_until(GETIN, timeout=timeout):
        raise TimeoutError("Terminal did not call GETIN")
    bm.exit()


def press(bm: BinMon, *names: str) -> None:
    """Hold through enqueue, then let the scanner observe release."""
    keys = chord_to_keys(*names)
    with bm.halted():
        bm.keymatrix_set([(row, col, 1) for row, col in keys])
        try:
            wait_for_state(
                bm,
                lambda: bm.mem_get(QUEUE_SIZE, QUEUE_SIZE)[0],
                bool,
                checkpoint=SCAN_DONE,
            )
        finally:
            bm.keymatrix_set([(row, col, 0) for row, col in keys])
        wait_for_state(
            bm,
            lambda: bm.mem_get(LAST_KEY, QUEUE_SIZE),
            lambda state: state == bytes((NO_KEY, 0)),
            checkpoint=SCAN_DONE,
        )
    bm.exit()


class Term:
    """The running terminal: binary monitor plus the fake BBS it dialled."""

    def __init__(self, bm: BinMon, server: FakeServer) -> None:
        self.bm = bm
        self.server = server
        self._acia_checknum: int | None = None

    def screen(self) -> scr.Screen:
        """Read the display after the application flushes it before GETIN."""
        wait_for_input(self.bm)
        return scr.read(self.bm)

    def key(self, *names: str) -> None:
        """Send a single chord."""
        press(self.bm, *names)

    def type(self, text: str) -> None:
        """Send each character through the KERNAL scanner."""
        for chord in text_to_chords(text):
            self.key(*chord)

    def send(self, data: bytes) -> None:
        """Gate each byte on the emulated ACIA data register read."""
        if self._acia_checknum is None:
            self._acia_checknum = self.bm.checkpoint_set(
                ACIA_DATA, op=CHECK_LOAD, stop_when_hit=True, enabled=False
            ).checknum
        checknum = self._acia_checknum
        self.bm.checkpoint_toggle(checknum, True)
        try:
            for byte in data:
                self.server.send(bytes([byte]))
                self.bm.wait_for_checkpoint(checknum)
        finally:
            self.bm.checkpoint_toggle(checknum, False)


@contextmanager
def session():
    """Boot a terminal with an isolated loopback BBS."""
    assert os.path.exists(D64), f"{D64} missing; run make first"
    server = FakeServer()
    container = ViceContainer(
        image=IMAGE,
        warp=True,
        autostart="/work/ulytiterm.d64",
        mounts=[DiskMount(D64, "/work/ulytiterm.d64", read_only=True)],
        extra_args=[
            "-reu",
            "-reusize",
            "16384",
            "-acia1",
            "-acia1base",
            "0xde00",
            "-acia1irq",
            "0",
            "-acia1mode",
            "1",
            "-myaciadev",
            "0",
            "-rsdev1",
            f"{_gateway()}:{server.port}",
            "-rsdev1baud",
            "38400",
        ],
    )
    container.start()
    bm = None
    try:
        bm = BinMon(*container.binmon_address())
        bm.connect()
        bm.exit()
        t = Term(bm, server)
        wait_for_input(bm, BOOT_TIMEOUT)
        yield t
    finally:
        if bm is not None:
            bm.close()
        container.stop()
        server.close()
