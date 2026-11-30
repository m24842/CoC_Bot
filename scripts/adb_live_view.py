"""Display Android screenshots; never send Android touch/key input."""
import argparse
from datetime import datetime
import io
import os
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time
import tkinter as tk

from PIL import Image, ImageTk

class LiveView:
    def __init__(self, adb, serial):
        self.adb, self.serial = str(adb), serial
        self.frames = queue.Queue(maxsize=1)
        self.stop = threading.Event()
        self.last_stamp, self.last_time, self.photo = "never", 0, None
        self.root = tk.Tk()
        self.root.title("Clash of Clans - Live View")
        scale = min(1, (self.root.winfo_screenwidth() - 80) / 960,
                    (self.root.winfo_screenheight() - 160) / 540)
        self.size = (max(1, int(960 * scale)), max(1, int(540 * scale)))
        self.root.geometry(f"{self.size[0]}x{self.size[1] + 48}")
        self.root.resizable(False, False)
        self.display = tk.Label(self.root, background="#111111", foreground="white",
                                text="Connecting to Android...")
        self.display.pack(fill="both", expand=True)
        self.status = tk.Label(self.root, text="Waiting for the first screenshot",
                               wraplength=self.size[0] - 16, anchor="w", justify="left")
        self.status.pack(fill="x", padx=8, pady=4)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.worker = threading.Thread(target=self.capture, daemon=True)
        self.worker.start()
        self.root.after(100, self.refresh)

    def command(self, arguments, timeout=5):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        return subprocess.run([self.adb, *arguments], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=timeout, creationflags=flags)

    def publish(self, item):
        try:
            self.frames.get_nowait()
        except queue.Empty:
            pass
        self.frames.put_nowait(item)

    def capture(self):
        next_connect = 0
        while not self.stop.is_set():
            started = time.monotonic()
            try:
                result = self.command(["-s", self.serial, "exec-out", "screencap", "-p"])
                if result.returncode:
                    raise OSError(result.stderr.decode("utf-8", errors="replace").strip()[:160])
                with Image.open(io.BytesIO(result.stdout)) as image:
                    image = image.convert("RGB")
                    image.thumbnail(self.size, Image.Resampling.LANCZOS)
                self.publish((image, datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                              time.monotonic(), ""))
            except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                self.publish((None, "", 0, str(error)[:160]))
                if not self.stop.is_set() and time.monotonic() >= next_connect:
                    next_connect = time.monotonic() + 5
                    try:
                        self.command(["connect", self.serial], timeout=3)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
            self.stop.wait(max(0, 1 - (time.monotonic() - started)))

    def reconnecting(self, detail=""):
        self.photo = None
        self.display.configure(image="", text="Reconnecting to Android...")
        self.status.configure(text=f"NOT LIVE - Last captured: {self.last_stamp}"
                              + (f"\n{detail}" if detail else ""))

    def refresh(self):
        if self.stop.is_set():
            return
        try:
            image, stamp, captured_at, error = self.frames.get_nowait()
            if image is None:
                self.reconnecting(error)
            elif time.monotonic() - captured_at <= 2.5:
                self.last_stamp, self.last_time = stamp, captured_at
                self.photo = ImageTk.PhotoImage(image)
                self.display.configure(image=self.photo, text="")
                self.status.configure(text=f"LIVE - Captured: {stamp} | View only")
        except queue.Empty:
            pass
        if self.last_time and time.monotonic() - self.last_time > 2.5:
            self.reconnecting("Waiting for a fresh screenshot")
        self.root.after(100, self.refresh)

    def close(self):
        self.stop.set()
        self.root.destroy()

    def run(self):
        try:
            self.root.mainloop()
        finally:
            self.stop.set()
            self.worker.join(timeout=6)

def resolve_adb(explicit=None):
    """Use an explicit executable or the same PATH-based ADB setup as the bot."""
    candidate = explicit if explicit is not None else shutil.which("adb")
    if candidate is None:
        raise FileNotFoundError("ADB not found on PATH; pass --adb /path/to/adb")
    executable = Path(candidate).expanduser()
    if not executable.is_file():
        raise FileNotFoundError(f"ADB executable not found: {executable}")
    return executable.resolve()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", type=Path, help="ADB executable (default: find adb on PATH)")
    parser.add_argument("--serial", default="127.0.0.1:5555")
    args = parser.parse_args()
    try:
        adb = resolve_adb(args.adb)
    except FileNotFoundError as error:
        parser.error(str(error))
    LiveView(adb, args.serial).run()

if __name__ == "__main__":
    main()
