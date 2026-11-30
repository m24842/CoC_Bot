"""Supervise the configured Windows BlueStacks instance while its bot is enabled."""

import os
from pathlib import Path
import shutil
import socket
import subprocess
from time import monotonic

import psutil

from log import logger


class BlueStacksRecovery:
    def __init__(self, display_name, config):
        install = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "BlueStacks_nxt"
        self.player = Path(config.BLUESTACKS_BIN_PATH or install / "HD-Player.exe").resolve(strict=True)
        adb_directory = (getattr(config, "ADB_ABS_DIR", "") or "").strip()
        if adb_directory:
            adb = Path(adb_directory).expanduser() / "adb.exe"
        else:
            discovered = shutil.which("adb")
            adb = Path(discovered) if discovered else self.player.parent / "HD-Adb.exe"
        self.adb = adb.resolve(strict=True)
        config_path = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "BlueStacks_nxt" / "bluestacks.conf"
        settings = dict(line.split("=", 1) for line in config_path.read_text(encoding="utf-8-sig").splitlines() if "=" in line)
        names = [key.split(".")[2] for key, value in settings.items()
                 if key.startswith("bst.instance.") and key.endswith(".display_name")
                 and value.strip('"') == display_name]
        if len(names) != 1:
            raise ValueError(f"Expected one BlueStacks instance named {display_name!r}")
        self.instance = names[0]
        self.port = int(settings[f"bst.instance.{self.instance}.adb_port"].strip('"'))
        self.address = f"127.0.0.1:{self.port}"
        self.next_launch = 0
        self.unready_since = None
        self.connection_lost_since = None

    def _player_process(self):
        for process in psutil.process_iter(["name", "exe", "cmdline"]):
            info = process.info
            if (info["name"] or "").casefold() != self.player.name.casefold():
                continue
            # Another installation can be elevated or otherwise inaccessible.
            # Never terminate a process unless its path AND instance are known.
            if not info["exe"]:
                continue
            try:
                same_player = os.path.samefile(info["exe"], self.player)
            except (OSError, ValueError):
                # Missing or inaccessible paths cannot authorize a restart.
                continue
            # Windows can report an 8.3 alias for the same executable. Compare
            # file identities rather than their differently spelled paths.
            if not same_player:
                continue
            if not info["cmdline"]:
                continue
            args = info["cmdline"]
            if any(flag == "--instance" and name == self.instance for flag, name in zip(args, args[1:])):
                return process
        return None

    def _port_open(self):
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=1):
                return True
        except OSError:
            return False

    def connection_lost(self):
        if self._port_open():
            self.connection_lost_since = None
            return False
        now = monotonic()
        if self.connection_lost_since is None:
            self.connection_lost_since = now
        return now - self.connection_lost_since >= 10

    def _adb_output(self, *args):
        try:
            result = subprocess.run([str(self.adb), *args], capture_output=True, text=True,
                                    timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            return result.stdout.strip() if result.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None

    def ready(self, can_restart, *, before_recovery=None):
        """Wait for the selected guest while no worker is using its ADB connection."""
        now = monotonic()
        player = self._player_process()
        port_open = self._port_open()
        # A readable Windows process is not needed to verify the configured
        # guest. This also permits a healthy elevated player to keep running.
        if port_open:
            if self._adb_output("-s", self.address, "get-state") != "device":
                self._adb_output("connect", self.address)
            if self._adb_output("-s", self.address, "shell", "getprop", "sys.boot_completed") == "1":
                packages = self._adb_output("-s", self.address, "shell", "pm", "list", "packages", "com.supercell.clashofclans")
                if packages is not None:
                    if "package:com.supercell.clashofclans" not in packages.splitlines():
                        raise RuntimeError("Clash of Clans is unavailable on the configured BlueStacks instance")
                    self.unready_since = self.connection_lost_since = None
                    return True
        if player is None:
            self.unready_since = None
            if now >= self.next_launch and not port_open and can_restart():
                if before_recovery is not None and not before_recovery():
                    return False
                self.next_launch = now + 45
                subprocess.Popen([str(self.player), "--instance", self.instance], cwd=self.player.parent,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
                logger.info(f"Opened BlueStacks instance {self.instance}")
            return False

        if self.unready_since is None:
            self.unready_since = now

        if now - self.unready_since >= 120 and now >= self.next_launch and can_restart():
            if before_recovery is not None and not before_recovery():
                return False
            self.next_launch = now + 15
            self.unready_since = now
            logger.warning(f"Restarting BlueStacks instance {self.instance} after Android failed to respond")
            try:
                player.terminate()
            except psutil.NoSuchProcess:
                pass
        return False
