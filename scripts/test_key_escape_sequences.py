"""Terminal escape sequences must not act as an Esc keypress.

Regression: the key readers took any ESC byte as "Esc". Mouse-wheel scrolling
(alternate-scroll mode), arrow keys and focus in/out reports are ESC-prefixed
sequences, so touching the driver's terminal could halt a healthy run and
answer its follow-up prompts in the same second; at the purge prompt a stray
Enter deletes every artifact.
"""
from __future__ import annotations

import os
import sys
import threading
import time

import pytest

import plamen_display as PD

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX pty")


@pytest.fixture()
def pty_pair():
    import pty
    import tty
    master, slave = pty.openpty()
    tty.setcbreak(slave)
    yield master, slave
    os.close(master)
    os.close(slave)


@pytest.mark.parametrize("data,expected", [
    (b"\x1b", "esc"),
    (b"\r", "enter"),
    (b"\n", "enter"),
    (b"s", "s"),
    (b"\x1b[A", None),            # arrow up / wheel scroll
    (b"\x1bOA", None),            # application-mode arrow
    (b"\x1b[I\x1b[O", None),      # focus in + out
    (b"\x1b[<64;10;5M", None),    # SGR mouse wheel
    (b"\x1b[200~purge\r\x1b[201~", None),  # bracketed paste
    (b"abc\r", None),             # pasted text with a newline
])
def test_read_posix_key(pty_pair, data, expected):
    master, slave = pty_pair
    os.write(master, data)
    time.sleep(0.02)
    assert PD._read_posix_key(slave) == expected


def test_sequence_split_across_reads_is_not_esc(pty_pair):
    # The tail of a sequence can arrive a few ms after the ESC byte.
    master, slave = pty_pair
    os.write(master, b"\x1b")
    threading.Timer(0.01, lambda: os.write(master, b"[B")).start()
    time.sleep(0.002)
    assert PD._read_posix_key(slave) is None
