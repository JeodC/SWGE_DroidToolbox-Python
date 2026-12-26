#!/usr/bin/env python3
"""
keyboard.py - On-screen keyboard for naming droids
"""

from dicts import UI_STRINGS
from ui import FONT_SIZE


class Keyboard:
    # The font draws lower case as capitals, doesn't have _ ! # | * < > [ ], and its & and ? look like 3 and 7
    ROWS = ("1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM", "()-.,:'/+\"")
    ACTIONS = ("KEYBOARD_SPACE", "KEYBOARD_CANCEL", "KEYBOARD_DONE")
    MAX_LENGTH = 32
    KEY_HEIGHT = 44
    ROW_HEIGHT = 48

    def __init__(self, ui, text: str = "") -> None:
        self.ui = ui
        self.text = text
        self.row, self.col = 1, 0

    def draw(self) -> None:
        ui = self.ui
        ui.row_list(self.text, (20, 50), ui.screen_width - 40, 36, color=ui.c_text)
        ui.draw_rectangle((34 + ui.get_text_width(self.text), 58, 2, FONT_SIZE), fill=ui.c_text)
        w = (ui.screen_width - 40) // 10
        for r, keys in enumerate(self.ROWS):
            x = 20 + (10 - len(keys)) * w // 2
            for c, key in enumerate(keys):
                self._draw_key(key, x + c * w, 100 + r * self.ROW_HEIGHT, w - 4, (r, c))
        w = (ui.screen_width - 40) // len(self.ACTIONS)
        y = 100 + len(self.ROWS) * self.ROW_HEIGHT
        for c, action in enumerate(self.ACTIONS):
            self._draw_key(UI_STRINGS[action], 20 + c * w, y, w - 4, (len(self.ROWS), c))

    def _draw_key(self, label: str, x: int, y: int, w: int, at: tuple) -> None:
        ui = self.ui
        selected = at == (self.row, self.col)
        ui.draw_rectangle((x, y, w, self.KEY_HEIGHT), fill=ui.c_row_sel if selected else ui.c_row_bg)
        ui.draw_text(
            (x + (w - ui.get_text_width(label)) // 2, y + (self.KEY_HEIGHT - FONT_SIZE) // 2),
            label,
            ui.c_text if selected else ui.c_header_bg,
        )

    def update(self, inp):
        """Handles this frame's input; returns "done" or "cancel" when the keyboard closes"""
        if inp.ui_key("A"):
            return self._press()
        if inp.ui_key("B", repeat=bool(self.text)):
            if not self.text:
                return "cancel"
            self.text = self.text[:-1]
        elif inp.ui_key("Y", repeat=True):
            self._type(" ")
        elif inp.ui_key("START"):
            return "done"
        else:
            self._navigate(inp)
        return None

    def _navigate(self, inp) -> None:
        rows = len(self.ROWS) + 1
        columns = [len(keys) for keys in self.ROWS] + [len(self.ACTIONS)]
        for key, step in (("DY+", 1), ("DY-", -1)):
            if inp.ui_key(key, repeat=True):
                row = (self.row + step) % rows
                self.col = self.col * columns[row] // columns[self.row]
                self.row = row
        for key, step in (("DX+", 1), ("DX-", -1)):
            if inp.ui_key(key, repeat=True):
                self.col = (self.col + step) % columns[self.row]

    def _type(self, char: str) -> None:
        if len(self.text) < self.MAX_LENGTH:
            self.text += char

    def _press(self):
        if self.row < len(self.ROWS):
            self._type(self.ROWS[self.row][self.col])
        elif self.ACTIONS[self.col] == "KEYBOARD_SPACE":
            self._type(" ")
        elif self.ACTIONS[self.col] == "KEYBOARD_CANCEL":
            return "cancel"
        else:
            return "done"
        return None
