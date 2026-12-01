"""Simple Windows auto clicker with click sequences.

Run with:  python autoclicker.py

- Build a sequence of one or more click steps. Each step has a screen
  location and a "wait before" delay (seconds after the previous click, or
  after the cycle starts for step 1).
- Set a step's location: select it (the radio button on its row) and press
  F7 while hovering over the target, or click its "Pick" button and move the
  mouse there within 3 seconds.
- Choose how often the whole sequence runs: 1/sec, 10/sec, or every X seconds.
- Start/stop with the button or the F6 hotkey (works even when this window
  isn't focused, which you need because the clicker takes over your mouse).

Settings are saved to autoclicker_settings.json next to this script.

No third-party packages needed: uses tkinter + the Win32 API via ctypes.
"""

import ctypes
import json
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path
from tkinter import ttk

user32 = ctypes.windll.user32

# Use real pixel coordinates even when Windows display scaling is not 100%.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except (AttributeError, OSError):
    user32.SetProcessDPIAware()

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
VK_F6 = 0x75
VK_F7 = 0x76
SETTINGS_FILE = Path(__file__).with_name("autoclicker_settings.json")


def get_cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def click_at(x, y):
    user32.SetCursorPos(x, y)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def key_pressed(vk):
    """True once each time the key goes down (edge-triggered via the low bit)."""
    return bool(user32.GetAsyncKeyState(vk) & 0x0001)


class AutoClicker(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Auto Clicker")
        self.resizable(False, False)
        self.attributes("-topmost", True)

        self.stop_event = threading.Event()
        self.worker = None
        self.click_count = 0
        self.cycle_count = 0

        self.steps = []  # list of dicts: frame, num_label, x, y, delay (StringVars)
        self.next_step_id = 0
        self.selected_var = tk.IntVar(value=0)
        self.mode_var = tk.StringVar(value="1")
        self.custom_var = tk.StringVar(value="5")
        self.status_var = tk.StringVar(value="Set a location for each step, then press Start (F6).")

        self._build_ui()
        self._load_settings()
        # Clear any stale key presses before polling hotkeys.
        key_pressed(VK_F6)
        key_pressed(VK_F7)
        self.after(50, self._poll_hotkeys)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- UI ----------
    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}
        root = ttk.Frame(self, padding=10)
        root.grid()

        seq = ttk.LabelFrame(root, text="Click sequence", padding=8)
        seq.grid(row=0, column=0, sticky="ew", **pad)
        header = ttk.Frame(seq)
        header.grid(row=0, column=0, sticky="w")
        for col, (text, width) in enumerate(
            [("", 3), ("Step", 5), ("X", 7), ("Y", 7), ("Wait before (s)", 14)]
        ):
            ttk.Label(header, text=text, width=width).grid(row=0, column=col, padx=2)
        self.steps_frame = ttk.Frame(seq)
        self.steps_frame.grid(row=1, column=0, sticky="w")
        ttk.Button(seq, text="+ Add step", command=self._add_step).grid(
            row=2, column=0, sticky="w", pady=(6, 0))
        ttk.Label(seq, text="Tip: select a step, hover over the target, press F7.",
                  foreground="gray").grid(row=3, column=0, sticky="w", pady=(6, 0))

        spd = ttk.LabelFrame(root, text="Run the sequence", padding=8)
        spd.grid(row=1, column=0, sticky="ew", **pad)
        ttk.Radiobutton(spd, text="1 time / second", variable=self.mode_var,
                        value="1").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(spd, text="10 times / second", variable=self.mode_var,
                        value="10").grid(row=1, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(spd, text="Every", variable=self.mode_var,
                        value="custom").grid(row=2, column=0, sticky="w")
        ttk.Entry(spd, textvariable=self.custom_var, width=6).grid(row=2, column=1, padx=4)
        ttk.Label(spd, text="seconds").grid(row=2, column=2, sticky="w")

        self.start_btn = ttk.Button(root, text="Start (F6)", command=self.toggle)
        self.start_btn.grid(row=2, column=0, sticky="ew", **pad)
        ttk.Label(root, textvariable=self.status_var, wraplength=360).grid(row=3, column=0, **pad)

    def _add_step(self, x="", y="", delay=None):
        if delay is None:
            delay = "0" if not self.steps else "0.5"
        if x == "" and self.steps:  # default to the previous step's location
            x, y = self.steps[-1]["x"].get(), self.steps[-1]["y"].get()

        step_id = self.next_step_id
        self.next_step_id += 1
        frame = ttk.Frame(self.steps_frame)
        frame.grid(row=step_id, column=0, sticky="w", pady=1)
        step = {
            "id": step_id,
            "frame": frame,
            "x": tk.StringVar(value=str(x)),
            "y": tk.StringVar(value=str(y)),
            "delay": tk.StringVar(value=str(delay)),
        }
        ttk.Radiobutton(frame, variable=self.selected_var, value=step_id).grid(row=0, column=0)
        step["num_label"] = ttk.Label(frame, width=5, anchor="center")
        step["num_label"].grid(row=0, column=1, padx=2)
        ttk.Entry(frame, textvariable=step["x"], width=7).grid(row=0, column=2, padx=2)
        ttk.Entry(frame, textvariable=step["y"], width=7).grid(row=0, column=3, padx=2)
        ttk.Entry(frame, textvariable=step["delay"], width=8).grid(row=0, column=4, padx=(2, 30))
        pick = ttk.Button(frame, text="Pick (3s)", width=9)
        pick.config(command=lambda s=step, b=pick: self._pick_countdown(s, b))
        pick.grid(row=0, column=5, padx=2)
        ttk.Button(frame, text="✕", width=3,
                   command=lambda s=step: self._remove_step(s)).grid(row=0, column=6, padx=2)

        self.steps.append(step)
        self.selected_var.set(step_id)
        self._renumber()

    def _remove_step(self, step):
        if len(self.steps) == 1:
            self.status_var.set("The sequence needs at least one step.")
            return
        step["frame"].destroy()
        self.steps.remove(step)
        if self.selected_var.get() == step["id"]:
            self.selected_var.set(self.steps[-1]["id"])
        self._renumber()

    def _renumber(self):
        for i, step in enumerate(self.steps, start=1):
            step["num_label"].config(text=str(i))

    def _selected_step(self):
        for step in self.steps:
            if step["id"] == self.selected_var.get():
                return step
        return None

    # ---------- location picking ----------
    def _set_location(self, step, x, y):
        step["x"].set(str(x))
        step["y"].set(str(y))
        num = self.steps.index(step) + 1
        self.status_var.set(f"Step {num} location set to ({x}, {y}).")

    def _pick_countdown(self, step, button, remaining=3):
        if step not in self.steps:
            return  # step was removed during the countdown
        if remaining == 0:
            self._set_location(step, *get_cursor_pos())
            button.config(state="normal")
            return
        button.config(state="disabled")
        num = self.steps.index(step) + 1
        self.status_var.set(f"Move your mouse to step {num}'s target... {remaining}")
        self.after(1000, self._pick_countdown, step, button, remaining - 1)

    # ---------- hotkeys ----------
    def _poll_hotkeys(self):
        if key_pressed(VK_F6):
            self.toggle()
        if key_pressed(VK_F7) and not self.running:
            step = self._selected_step()
            if step:
                self._set_location(step, *get_cursor_pos())
        self.after(50, self._poll_hotkeys)

    # ---------- clicking ----------
    @property
    def running(self):
        return self.worker is not None and self.worker.is_alive()

    def _period(self):
        mode = self.mode_var.get()
        if mode == "1":
            return 1.0
        if mode == "10":
            return 0.1
        value = float(self.custom_var.get())
        if value <= 0:
            raise ValueError
        return value

    def _parse_steps(self):
        parsed = []
        for i, step in enumerate(self.steps, start=1):
            try:
                x, y = int(step["x"].get()), int(step["y"].get())
            except ValueError:
                raise ValueError(f"Step {i} needs a location (select it and press F7).")
            try:
                delay = float(step["delay"].get())
                if delay < 0:
                    raise ValueError
            except ValueError:
                raise ValueError(f"Step {i}'s wait must be 0 or more seconds.")
            parsed.append((x, y, delay))
        return parsed

    def toggle(self):
        if self.running:
            self.stop()
        else:
            self.start()

    def start(self):
        try:
            steps = self._parse_steps()
        except ValueError as e:
            self.status_var.set(str(e))
            return
        try:
            period = self._period()
        except ValueError:
            self.status_var.set("Enter a positive number of seconds.")
            return

        self._save_settings()
        self.stop_event.clear()
        self.click_count = 0
        self.cycle_count = 0
        self.worker = threading.Thread(target=self._click_loop, args=(steps, period), daemon=True)
        self.worker.start()
        self.start_btn.config(text="Stop (F6)")
        what = "Clicking" if len(steps) == 1 else f"Running {len(steps)}-step sequence"
        self.status_var.set(f"{what} every {period:g}s. Press F6 to stop.")
        total = sum(d for _, _, d in steps)
        if total > period:
            self.status_var.set(self.status_var.get() + f"\nNote: the steps' waits add up to "
                                f"{total:g}s, longer than {period:g}s, so cycles run back to back.")
        self._refresh_count()

    def stop(self):
        self.stop_event.set()
        self.start_btn.config(text="Start (F6)")
        self.status_var.set(f"Stopped after {self.click_count} clicks ({self.cycle_count} cycles).")

    def _wait_until(self, t):
        """Sleep until perf_counter() reaches t. Returns True if stopped meanwhile."""
        delay = t - time.perf_counter()
        if delay > 0:
            return self.stop_event.wait(delay)
        return self.stop_event.is_set()

    def _click_loop(self, steps, period):
        cycle_start = time.perf_counter()
        while True:
            t = cycle_start
            for x, y, delay in steps:
                t += delay
                if self._wait_until(t):
                    return
                click_at(x, y)
                self.click_count += 1
            self.cycle_count += 1
            # Schedule against a fixed clock so timing doesn't drift; if we
            # fell behind (or the sequence is longer than the period), start
            # the next cycle right away instead of bursting to catch up.
            cycle_start = max(cycle_start + period, time.perf_counter())

    def _refresh_count(self):
        if self.running:
            self.title(f"Auto Clicker - {self.click_count} clicks")
            self.after(200, self._refresh_count)
        else:
            self.title("Auto Clicker")

    # ---------- settings ----------
    def _load_settings(self):
        try:
            data = json.loads(SETTINGS_FILE.read_text())
            for s in data["steps"]:
                self._add_step(s["x"], s["y"], s["delay"])
            self.mode_var.set(data.get("mode", "1"))
            self.custom_var.set(data.get("custom", "5"))
            if self.steps:
                self.selected_var.set(self.steps[0]["id"])
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if not self.steps:
            self._add_step()

    def _save_settings(self):
        data = {
            "steps": [{"x": s["x"].get(), "y": s["y"].get(), "delay": s["delay"].get()}
                      for s in self.steps],
            "mode": self.mode_var.get(),
            "custom": self.custom_var.get(),
        }
        try:
            SETTINGS_FILE.write_text(json.dumps(data, indent=2))
        except OSError:
            pass

    def _on_close(self):
        self.stop_event.set()
        self._save_settings()
        self.destroy()


if __name__ == "__main__":
    AutoClicker().mainloop()
