#!/usr/bin/env python3
"""
bluetoothctl.py - Communication layer for bluetoothctl / BlueZ
"""

import queue
import subprocess
import threading
import time
import select
import os
import signal

CMD_TIMEOUT = 5.0

class BluetoothCtlError(RuntimeError):
    pass

def bluez_running() -> bool:
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/comm") as f:
                if f.read().strip() == "bluetoothd":
                    return True
        except OSError:
            continue
    return False

class BluetoothCtl:
    def __init__(self):
        self.proc = None
        self._cmd_queue = queue.Queue()
        self._stop_event = threading.Event()
        self._start_process()
        
        # Start a dedicated thread to write to stdin
        self._writer_thread = threading.Thread(target=self._writer, daemon=True)
        self._writer_thread.start()

    # ------------------------------------------------------------------
    # Process lifecycle
    # ------------------------------------------------------------------
    def _start_process(self):
        if self.proc:
            raise BluetoothCtlError("bluetoothctl already running")

        self.proc = subprocess.Popen(
            ["bluetoothctl"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=0,
        )

        self._stop_event.clear()
        self._reader_thread = threading.Thread(
            target=self._reader, daemon=True
        )
        self._reader_thread.start()

        self._send("power on")
        self._send("agent NoInputNoOutput")
        self._send("default-agent")
        self._send("pairable off")
        self._send("discoverable off")

    def close(self):
        self._stop_event.set()
        if not self.proc:
            return

        try:
            self.proc.stdin.write("quit\n")
            self.proc.stdin.flush()
            self.proc.wait(timeout=0.5)
        except Exception:
            try:
                os.kill(self.proc.pid, signal.SIGTERM)
            except Exception:
                pass
        finally:
            self.proc = None

    # ------------------------------------------------------------------
    # Read/Write threads
    # ------------------------------------------------------------------
    def _writer(self):
        """Dedicated thread to prevent the main app from hanging on stdin.write"""
        while not self._stop_event.is_set():
            try:
                cmd = self._cmd_queue.get(timeout=0.1)
                if self.proc and self.proc.poll() is None:
                    self.proc.stdin.write(cmd + "\n")
                    self.proc.stdin.flush()
            except (queue.Empty, BrokenPipeError):
                continue

    def _reader(self):
        """Drains bluetoothctl's output, which would block it once the pipe filled"""
        try:
            fd = self.proc.stdout.fileno()
            while not self._stop_event.is_set():
                r, _, _ = select.select([fd], [], [], 0.2)
                if not r:
                    continue

                if not self.proc.stdout.readline():
                    break
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Command sending
    # ------------------------------------------------------------------
    def _send(self, cmd: str, delay: float = 0.0):
        self._cmd_queue.put(cmd)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def run(self, *args, timeout: float = CMD_TIMEOUT) -> str:
        return subprocess.run(["bluetoothctl", *args], capture_output=True, text=True, timeout=timeout).stdout

    def adapter_state(self) -> str:
        """'on', 'off' or 'missing' (no bluetoothd or no adapter)"""
        if not bluez_running():
            return "missing"
        try:
            output = self.run("show")
        except subprocess.TimeoutExpired:
            return "missing"
        if "Powered: yes" in output:
            return "on"
        return "off" if "Controller" in output else "missing"

    def power_on(self) -> bool:
        """Powers the adapter on if needed; False if Bluetooth is unavailable"""
        state = self.adapter_state()
        if state == "off":
            print("[BT] Adapter is off, powering on...")
            try:
                print(f"[BT] {self.run('power', 'on').strip()}")
            except subprocess.TimeoutExpired:
                pass
            # A freshly started bluetoothd can take a moment to bring the adapter up
            for _ in range(10):
                state = self.adapter_state()
                if state != "off":
                    break
                time.sleep(0.3)

        if state != "on":
            print(f"[BT] Bluetooth unavailable (adapter {state})")
        return state == "on"

    def start_scanning(self):
        self._send("scan on")

    def stop_scanning(self):
        self._send("scan off")

    # ------------------------------------------------------------------
    # Advertising (stable, no clear abuse)
    # ------------------------------------------------------------------
    def broadcast_mfg(self, mfg_id: str, mfg_data: str):
        payload = f"{mfg_id}:{mfg_data}"
        if payload == self.current_mfg_payload:
            return
    
        self._send("advertise off", delay=0.1)
        self._send("menu advertise")
        self._send("clear")
        self._send(f"manufacturer {mfg_id} {mfg_data}")
        self._send("back")
        self._send("advertise on")
        self.current_mfg_payload = payload
        print(f"[BT] Updating Advertisement: ID={mfg_id}, Data={mfg_data}")

    def stop_advertising(self):
        self._send("advertise off")
        self.current_mfg_payload = None
