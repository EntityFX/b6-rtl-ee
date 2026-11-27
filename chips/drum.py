"""Small drum storage block for *70 unit 0..23.

Capacity and addressing are a project hypothesis, not a verified historical
drum controller. Electrical timing, sector headers and rotation are absent.
"""
from __future__ import annotations

WORDS = 32 * 1024
MASK = WORDS - 1


class Drum:
    def __init__(self, words=WORDS):
        if words < 1:
            raise ValueError("Drum capacity must be positive")
        self.words = words
        self.data = [0] * words

    def _index(self, index):
        if not 0 <= index < self.words:
            raise IndexError(index)
        return index

    def read(self, index):
        return self.data[self._index(index)]

    def write(self, index, value):
        if type(value) is not int or not 0 <= value < (1 << 48):
            raise ValueError("Drum word must fit 48 bits")
        self.data[self._index(index)] = value

    def read_block(self, index, count=1024):
        if not 0 <= index <= self.words - count:
            raise IndexError((index, count))
        return self.data[index:index + count]

    def write_block(self, index, values):
        if not 0 <= index <= self.words - len(values):
            raise IndexError((index, len(values)))
        for offset, value in enumerate(values):
            if type(value) is not int or not 0 <= value < (1 << 48):
                raise ValueError("Drum word must fit 48 bits")
            self.data[index + offset] = value
