"""core/clock.py -- the one place the seams read the time, so tests can
move it (tests/fakes.py's `clock` fixture replaces now())."""
import time


def now():
    return time.time()
