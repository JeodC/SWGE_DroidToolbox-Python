#!/usr/bin/env python3
"""
toolbox.py - Backend logic manager for navigation and actions
"""

import asyncio
import os
import random
import time
import threading
from typing import List

import sdl2
import sdl2.ext

# ----------------------------------------------------------------------
# Local imports
# ----------------------------------------------------------------------
from bluetoothctl import BluetoothCtl
from input import Input
from keyboard import Keyboard
from scan import ScanManager
from beacon import BeaconManager
from connect import ConnectionManager
from options import OptionsManager
from remote import RemoteControl
from ui import UserInterface

from dicts import (
    FAVORITES,
    LOCATIONS,
    FACTIONS,
    DROIDS,
    COMMANDS,
    CONTROLLER_PROFILES,
    AUDIO_GROUPS,
    SCRIPTS,
    SCRIPT_NAMES,
    OTHER_BODY_CHIPS,
    UI_STRINGS,
    UI_BUTTONS,
    UI_THEMES
)

# ----------------------------------------------------------------------
# DroidToolbox class
# ----------------------------------------------------------------------
class DroidToolbox:
    def __init__(self) -> None:
        self.input = Input()
        self.ui = UserInterface()
        self.bt = BluetoothCtl()
        self._lock = threading.Lock()

        # Managers
        self.options_mgr = OptionsManager(self.ui)
        self.scan_mgr = ScanManager(
            self.bt, lock=self._lock, favorites=self.options_mgr.get_favorites_dict(), progress_callback=self._show_progress
        )
        self.beacon_mgr = BeaconManager(self.bt)
        self.conn_mgr = ConnectionManager()
        self.remote = RemoteControl(self.conn_mgr)
        self.conn_mgr.remote_control = self.remote
        self.active_profile = None

        # Menu Map
        self.view_map = {
            "main": (self._render_main, self._update_main),
            "options": (self._render_options, self._update_options),
            "scan": (self._render_scan, self._update_scan),
            "beacon": (self._render_beacon, self._update_beacon),
            "connect": (self._render_connect, self._update_connect),
            "connected": (self._render_connected, self._update_connected),
            "audio": (self._render_audio_menu, self._update_audio_menu),
            "script": (self._render_script_menu, self._update_script_menu),
            "remote": (self._render_remote_menu, self._update_remote_menu),
            "keyboard": (self._render_keyboard, self._update_keyboard)
        }

        # Indexes
        self.idx = 0
        self.main_idx = 0
        self.beacon_idx = 0
        self.connect_idx = 0
        self.connected_idx = 0
        self.options_idx = 0
        self.audio_group_idx = 0
        self.audio_clip_idx = 0
        self.script_idx = 0
        
        self.beacon_selection = []
        self.options_selection = []
        self.audio_group_selected = None
        self.current_view = "main"
        self.submenu = None
        self.keyboard = None
        self._rename_mac = None
        self.running = True

        self.last_progress_msg = None
        self.last_progress_time = 0.0
        self.PROGRESS_STICKY_SECONDS = 2.0

        # Apply theme
        self.wireframe = f"droid{random.randint(1, 3)}_wireframe"
        current_theme = self.options_mgr.get_theme()
        self.ui.apply_theme(current_theme)

    # ----------------------------------------------------------------------
    # Helpers
    # ----------------------------------------------------------------------
    def _set_buttons(self, *btn_keys):
        self.ui.buttons_config = []
        
        color_map = {
            "a": self.ui.c_btn_a,
            "b": self.ui.c_btn_b,
            "x": self.ui.c_btn_x,
            "y": self.ui.c_btn_y,
            "s": self.ui.c_btn_s
        }

        for key in btn_keys:
            cfg = UI_BUTTONS.get(key)
            if cfg:
                self.ui.buttons_config.append({
                    "key": cfg["btn"],
                    "label": cfg["label"],
                    "color": color_map.get(cfg["color_ref"], self.ui.c_text)
                })

    def _bt_ready(self) -> bool:
        if self.bt.power_on():
            return True
        self._show_progress(UI_STRINGS["BT_UNAVAILABLE"])
        return False

    def _reset_bluetooth_adapter(self):
        if self.conn_mgr.is_connecting or self.conn_mgr.is_connected:
                    return
        self.scan_mgr.stop_scan()
        self.beacon_mgr.stop()

    def _monitor_input(self) -> None:
        while self.running:
            try:
                for ev in sdl2.ext.get_events():
                    self.input.check_event(ev)
                    if ev.type == sdl2.SDL_QUIT:
                        continue
            except Exception as e:
                print(f"[INPUT THREAD ERROR] {e}")
                self.running = False
            time.sleep(0.005)

    def _change_view(self, target: str):
        self._reset_bluetooth_adapter()
        self.current_view = target
        self.submenu = None
        self.idx = 0
        
        if target == "scan":
            self.scan_mgr.start_scan()
        elif target == "beacon":
            self.beacon_selection = []
            self.beacon_idx = 0
        elif target == "exit":
            self.running = False

    def _reset_to_main(self, show_msg: str = None):
        self._reset_bluetooth_adapter()
        self.current_view = "main"
        self.submenu = None
        self.idx = 0
        self.main_idx = 0
        self.connect_idx = 0
        self.connected_idx = 0
        self.audio_group_idx = 0
        self.audio_clip_idx = 0
        self.audio_group_selected = None
        self.script_idx = 0
        if show_msg:
            self._show_progress(show_msg)

    def _show_progress(self, msg: str):
        self.last_progress_msg = msg
        self.last_progress_time = time.time()

    def _render_menu_list(self, items: list, current_idx: int, start_y: int = 60, scroll_limit: int = 12):
        if not items:
            return 0

        current_idx = max(0, min(current_idx, len(items) - 1))
        start_view = max(0, current_idx - (scroll_limit - 1))

        for i, item in enumerate(items[start_view:start_view + scroll_limit]):
            actual_idx = start_view + i
            sel = (actual_idx == current_idx)
            y_pos = start_y + i * 30

            if isinstance(item, tuple):
                mac, data = item
                display_name = data.get("nickname") or data.get("personality") or "Droid"
                profile_name = data.get("controller_profile", "R-Arcade")
                label = f"{display_name} :: Profile: {profile_name}"
            
            elif isinstance(item, dict):
                mac = item.get("mac", "??:??")
                identity = item.get("identity", "Unknown")
                personality = item.get("personality", "")
                
                if personality:
                    label = f"[{personality}] {identity} ({mac[-5:]})"
                else:
                    label = f"{identity} ({mac[-5:]})"
            
            else:
                label = str(item)

            self.ui.row_list(
                label,
                (20, y_pos),
                self.ui.screen_width // 2,
                28,
                sel,
                color=self.ui.c_text if sel else self.ui.c_header_bg
            )

        if self.current_view == "main" and self.submenu is None:
            self.ui.draw_image(self.wireframe)

        return start_view
        
    def _get_active_status(self, default_msg: str) -> str:
        if self.last_progress_msg:
            elapsed = time.time() - self.last_progress_time
            if elapsed < self.PROGRESS_STICKY_SECONDS:
                if self.conn_mgr.is_connecting:
                    self.ui.spin()
                    return f"{self.last_progress_msg} {self.ui.spinner_frame}"
                return self.last_progress_msg
            else:
                self.last_progress_msg = None

        if self.scan_mgr.scanning:
            self.ui.spin()
            return f"{default_msg} {self.ui.spinner_frame}"

        return default_msg

    # ----------------------------------------------------------------------
    # Main Menu
    # ----------------------------------------------------------------------
    def _render_main(self):
        self.ui.draw_header(UI_STRINGS["MAIN_HEADER"])
        status = self._get_active_status(UI_STRINGS["MAIN_FOOTER"])
        self.ui.draw_status_footer(status)
        menu_items = [UI_STRINGS["MAIN_SCAN"], UI_STRINGS["MAIN_BEACON"], UI_STRINGS["MAIN_CONNECT"], UI_STRINGS["MAIN_OPTIONS"], UI_STRINGS["MAIN_EXIT"]]
        
        self._render_menu_list(menu_items, self.main_idx)

        self._set_buttons("SELECT", "EXIT")
        self.ui.draw_buttons()

    def _update_main(self):
        menu_items = [UI_STRINGS["MAIN_SCAN"], UI_STRINGS["MAIN_BEACON"], 
                          UI_STRINGS["MAIN_CONNECT"], UI_STRINGS["MAIN_OPTIONS"], UI_STRINGS["MAIN_EXIT"]]
            
        self.main_idx = self.input.ui_handle_navigation(self.main_idx, 1, len(menu_items))

        if self.input.ui_key("A"):
            views = ["scan", "beacon", "connect", "options", "exit"]
            self._change_view(views[self.main_idx])
        elif self.input.ui_key("B"):
            self.running = False

    # ----------------------------------------------------------------------
    # Options Menu
    # ----------------------------------------------------------------------
    def _render_options(self):
        category = None
        if not self.options_selection:
            header = UI_STRINGS["OPTIONS_HEADER"]
            items = [
                UI_STRINGS["OPTIONS_THEME"],
                UI_STRINGS["OPTIONS_MAPPINGS"]
            ]
        else:
            category = self.options_selection[0]
            header = f"--- {category.upper()} ---"

            if category == UI_STRINGS["OPTIONS_THEME"]:
                items = list(UI_THEMES.keys())
            elif category == UI_STRINGS["OPTIONS_MAPPINGS"]:
                if not hasattr(self, "_selected_favorite_for_profile") or self._selected_favorite_for_profile is None:
                    items = self.options_mgr.get_favorites_list() or []
                else:
                    items = list(CONTROLLER_PROFILES.keys())

        self.ui.draw_header(header)
        status = self._get_active_status(UI_STRINGS["MAIN_FOOTER"])
        self.ui.draw_status_footer(status)
        
        self._render_menu_list(items, self.options_idx)
        self._set_buttons("SELECT", "BACK")
        self.ui.draw_buttons()
        self._options_items_cache = items

    def _update_options(self):
        items = getattr(self, "_options_items_cache", [])
        if not items:
            return

        category = self.options_selection[0] if self.options_selection else None
        self.options_idx = self.input.ui_handle_navigation(self.options_idx, 1, len(items))

        # Selection / actions
        if self.input.ui_key("A"):
            selected = items[self.options_idx]
            if not self.options_selection:
                # Enter submenu
                self.options_selection.append(selected)
                self.options_idx = 0
            else:
                category = self.options_selection[0]

                if category == UI_STRINGS["OPTIONS_THEME"]:
                    self.options_mgr.set_theme(selected)
                    self.ui.apply_theme(selected)

                elif category == UI_STRINGS["OPTIONS_MAPPINGS"]:
                    if not hasattr(self, "_selected_favorite_for_profile") or self._selected_favorite_for_profile is None:
                        # Pick favorite
                        if isinstance(selected, tuple):
                            mac, _ = selected
                            self._selected_favorite_for_profile = mac
                            self.options_idx = 0
                    else:
                        # Pick profile
                        profile_name = selected
                        mac = self._selected_favorite_for_profile
                        self.options_mgr.set_controller_profile(mac, profile_name)
                        self._show_progress(f"Profile '{profile_name}' assigned to favorite")
                        # Reset back to pick favorite
                        self._selected_favorite_for_profile = None
                        self.options_idx = 0

        # Delete favorite
        elif self.input.ui_key("X"):
            if self.options_selection and self.options_selection[0] == UI_STRINGS["OPTIONS_FAVORITES"]:
                selected = items[self.options_idx]
                if isinstance(selected, tuple):
                    mac, data = selected
                    self.options_mgr.delete_favorite(mac)
                    self._show_progress(UI_STRINGS["FAVORITES_DELCONF"])
                    # Update items and clamp index
                    items = self.options_mgr.get_favorites_list() or []
                    self._options_items_cache = items
                    self.options_idx = max(0, min(self.options_idx, len(items) - 1))

        # Back
        elif self.input.ui_key("B"):
            if category == UI_STRINGS["OPTIONS_MAPPINGS"] and getattr(self, "_selected_favorite_for_profile", None):
                # Go back to favorite selection
                self._selected_favorite_for_profile = None
                self.options_idx = 0
            elif self.options_selection:
                self.options_selection.pop()
                self.options_idx = 0
            else:
                self._reset_to_main()

    # ----------------------------------------------------------------------
    # Scan Menu
    # ----------------------------------------------------------------------
    def _render_scan(self):
        self.ui.draw_header(UI_STRINGS["SCAN_HEADER"])
        items = self.scan_mgr.get_results()

        if self.scan_mgr.scanning:
            self.ui.spin()
            status_msg = UI_STRINGS['SCAN_MSG']
        elif self.scan_mgr.error:
            status_msg = self.scan_mgr.error
        else:
            status_msg = UI_STRINGS["SCAN_PROMPT"] if items else UI_STRINGS["SCAN_NONE"]
        
        # Apply the helper here
        status = self._get_active_status(status_msg)
        self.ui.draw_status_footer(status)

        if items:
            self.idx = min(self.idx, len(items) - 1)
            self._render_menu_list(items, self.idx)

        self._set_buttons("SELECT", "FAV", "SCAN", "BACK")
        self.ui.draw_buttons()

    def _update_scan(self):
        items = self.scan_mgr.get_results()
        selected = items[self.idx] if items else None

        if selected:
            self.idx = self.input.ui_handle_navigation(self.idx, 1, len(items))
            mac = selected["mac"]
            nickname = selected.get("nickname") or selected.get("identity") or "Droid"
            personality = selected.get("personality", "Default")
            controller_profile = selected.get("controller_profile")

            if self.input.ui_key("Y"):
                if self.options_mgr.has_favorite(mac):
                    self.options_mgr.delete_favorite(mac)
                    self._show_progress(UI_STRINGS["FAVORITES_DELCONF"])
                else:
                    self.options_mgr.save_favorite(mac, nickname, personality, controller_profile)
                    self._show_progress(UI_STRINGS["FAVORITES_SAVED"])

            elif self.input.ui_key("A") and self._bt_ready():
                self._show_progress(UI_STRINGS["CONN_CONNECTING"].format(name=nickname))
                # Launch connection in background to prevent UI stutter
                threading.Thread(
                    target=self.conn_mgr.connect_droid,
                    args=(mac, nickname),
                    daemon=True
                ).start()

        if self.input.ui_key("X"):
            self.scan_mgr.start_scan()
            self._show_progress(UI_STRINGS["SCAN_MSG"])

        elif self.input.ui_key("B"):
            self._reset_to_main()

    # ----------------------------------------------------------------------
    # Beacon Menu
    # ----------------------------------------------------------------------
    def _render_beacon(self):
        if not self.beacon_selection:
            items = ["Location Beacons"] + list(FACTIONS.keys())
            header = UI_STRINGS["BEACON_HEADER_MAIN"]
        elif self.beacon_selection[0] == "Location Beacons":
            items = [v[1] for v in LOCATIONS.values()]
            header = UI_STRINGS["BEACON_HEADER_LOCATIONS"]
        else:
            faction = self.beacon_selection[0]
            items = [d["name"] for d in DROIDS[faction].values()]
            header = UI_STRINGS["BEACON_HEADER_DROIDS"].format(faction=faction.upper())

        self.ui.draw_header(header)
        
        status_msg = UI_STRINGS["BEACON_FOOTER"].format(status=self.beacon_mgr.current_active)
        status = self._get_active_status(status_msg)
        self.ui.draw_status_footer(status)
            
        self._render_menu_list(items, self.beacon_idx)
        self._set_buttons("SELECT", "BACK", "STOP")
        self.ui.draw_buttons()
        self._beacon_items_cache = items

    def _update_beacon(self):
        if self.input.ui_key("B"):
            if self.beacon_selection:
                self.beacon_selection.pop()
                self.beacon_idx = 0
            else:
                self._reset_to_main()
            return

        if self.input.ui_key("X"):
            self.beacon_mgr.stop()
            self._show_progress("Beacon Stopped")
            return

        items = getattr(self, "_beacon_items_cache", [])
        self.beacon_idx = self.input.ui_handle_navigation(self.beacon_idx, 1, len(items))

        if self.input.ui_key("A") and items:
            selected = items[self.beacon_idx]
            if not self.beacon_selection:
                self.beacon_selection.append(selected)
                self.beacon_idx = 0
            elif self._bt_ready():
                self._reset_bluetooth_adapter()
                self._start_beacon(selected)

    def _start_beacon(self, selected_name):
        if self.beacon_selection[0] == "Location Beacons":
            loc_id = next(k for k, v in LOCATIONS.items() if v[1] == selected_name)
            self.beacon_mgr.start_location(loc_id, selected_name)
        else:
            faction = self.beacon_selection[0]
            droid_id = next(i for i, d in DROIDS[faction].items() if d["name"] == selected_name)
            self.beacon_mgr.start_droid(faction, droid_id, selected_name)

    # ----------------------------------------------------------------------
    # Connect Menu (Select a Favorite)
    # ----------------------------------------------------------------------
    def _render_connect(self, on_select=None):
        """
        Renders the favorites list. 
        on_select: callable(mac:str, data:dict) -> None
                   Called when user presses A on a favorite.
                   Defaults to connecting to droid.
        """
        self.ui.draw_header(UI_STRINGS["MAIN_CONNECT"])

        fav_items = self.options_mgr.get_favorites_list()

        if not fav_items:
            status_msg = UI_STRINGS["FAVORITES_EMPTY"]
        else:
            status_msg = UI_STRINGS["FAVORITES_PROMPT"]
            self._render_menu_list(
                fav_items, 
                self.connect_idx
            )

        status = self._get_active_status(status_msg)
        self.ui.draw_status_footer(status)

        # Buttons
        self._set_buttons("SELECT", "RENAME", "DELETE", "BACK")
        self.ui.draw_buttons()
        self._connect_items_cache = fav_items
        self._connect_select_callback = on_select

    def _update_connect(self):
        fav_items = getattr(self, "_connect_items_cache", [])

        # Always allow backing out
        if self.input.ui_key("B"):
            self._reset_to_main()
            return

        # If no favorites or currently connecting, nothing else to do
        if not fav_items or self.conn_mgr.is_connecting:
            return

        # Navigation
        self.connect_idx = self.input.ui_handle_navigation(self.connect_idx, 1, len(fav_items))
        mac, data = fav_items[self.connect_idx]

        # Rename favorite
        if self.input.ui_key("Y"):
            self._rename_mac = mac
            self.keyboard = Keyboard(self.ui, data.get("nickname") or "")
            self.current_view = "keyboard"
            return

        # Delete favorite
        if self.input.ui_key("X"):
            self.options_mgr.delete_favorite(mac)
            self.connect_idx = max(0, self.connect_idx - 1)
            self._show_progress(UI_STRINGS["FAVORITES_DELCONF"])
            return

        # Select favorite
        if self.input.ui_key("A") and self._bt_ready():
            name = data.get("nickname", "Droid")
            self._show_progress(UI_STRINGS["CONN_CONNECTING"].format(name=name))
            threading.Thread(
                target=self.conn_mgr.connect_droid,
                args=(mac, name),
                daemon=True
            ).start()

    # ----------------------------------------------------------------------
    # Keyboard (Rename a Favorite)
    # ----------------------------------------------------------------------
    def _render_keyboard(self):
        self.ui.draw_header(UI_STRINGS["RENAME_HEADER"])
        self.keyboard.draw()
        self.ui.draw_status_footer(UI_STRINGS["RENAME_FOOTER"])
        self._set_buttons("TYPE", "ERASE", "SPACE")
        self.ui.draw_buttons()

    def _update_keyboard(self):
        result = self.keyboard.update(self.input)
        name = self.keyboard.text.strip()
        if result == "done" and name:
            self.options_mgr.rename_favorite(self._rename_mac, name)
            self.scan_mgr.favorites = self.options_mgr.get_favorites_dict()
            self._show_progress(UI_STRINGS["FAVORITES_RENAMED"])
        if result:
            self.keyboard = None
            self.current_view = "connect"

    # ----------------------------------------------------------------------
    # Connected Menu (Connected to Droid)
    # ----------------------------------------------------------------------
    def _render_connected(self):
        self.ui.draw_header(UI_STRINGS["CONNECTED_HEADER"].format(name=self.conn_mgr.active_name))
        options = [
            UI_STRINGS["CONNECTED_PLAY_AUDIO"],
            UI_STRINGS["CONNECTED_RUN_SCRIPT"],
            UI_STRINGS["CONNECTED_REMOTE_CONTROL"],
            UI_STRINGS["CONNECTED_DISCONNECT"]
        ]
        self._render_menu_list(options, self.connected_idx)
        
        self._set_buttons("SELECT", "BACK")
        self.ui.draw_buttons()
        self.ui.draw_status_footer(UI_STRINGS["CONNECTED_FOOTER"])

    def _update_connected(self):
        self.connected_idx = self.input.ui_handle_navigation(self.connected_idx, 1, 4)
        
        if self.input.ui_key("B"):
            self._handle_disconnect()

        elif self.input.ui_key("A"):
            choices = ["audio", "script", "remote", "disconnect"]
            choice = choices[self.connected_idx]

            if choice == "disconnect":
                self._handle_disconnect()
            else:
                self.submenu = choice

    def _handle_disconnect(self):
        print(f"[CONN] Initiating disconnect from: {self.conn_mgr.active_name}")
        self.conn_mgr.is_connecting = False
        
        if self.conn_mgr.is_connected and self.conn_mgr.conn:
            def perform_disconnect():
                try:
                    loop = self.conn_mgr.conn.loop
                    if loop and loop.is_running():
                        future = asyncio.run_coroutine_threadsafe(
                            self.conn_mgr.conn.disconnect(), 
                            loop
                        )
                        future.result(timeout=2.0)
                except Exception as e:
                    print(f"Disconnect error: {e}")

            threading.Thread(target=perform_disconnect, daemon=True).start()

        self.conn_mgr.active_mac = None
        self.conn_mgr.active_name = None
        self._reset_to_main(UI_STRINGS["CONN_DISCONNECTED"])

    # ----------------------------------------------------------------------
    # Audio Menu
    # ----------------------------------------------------------------------
    def _audio_groups(self):
        """(group, clips) for each group the droid has audio in; groups count from 0"""
        counts = self.conn_mgr.audio_clips or (8,) * len(AUDIO_GROUPS)
        return [(group, clips) for group, clips in enumerate(counts) if clips]

    def _render_audio_menu(self):
        self.ui.draw_header(UI_STRINGS["AUDIO_HEADER"])
        groups = self._audio_groups()

        if self.audio_group_selected is None:
            items = [f"G{group + 1}: {AUDIO_GROUPS[group + 1]}" for group, _ in groups]
            idx = self.audio_group_idx
            self.ui.draw_status_footer(UI_STRINGS["AUDIO_FOOTER1"])
        else:
            items = [f"Clip {i + 1}" for i in range(dict(groups)[self.audio_group_selected])]
            idx = self.audio_clip_idx
            self.ui.draw_status_footer(UI_STRINGS["AUDIO_FOOTER2"])

        self._render_menu_list(items, idx)
        self._set_buttons("SELECT", "BACK")
        self.ui.draw_buttons()

    def _update_audio_menu(self):
        groups = self._audio_groups()
        if self.audio_group_selected is None:
            self.audio_group_idx = self.input.ui_handle_navigation(self.audio_group_idx, 1, len(groups))
            if self.input.ui_key("B"): self.submenu = None
            elif self.input.ui_key("A"):
                self.audio_group_selected = groups[self.audio_group_idx][0]
                self.audio_clip_idx = 0
        else:
            clips = dict(groups)[self.audio_group_selected]
            self.audio_clip_idx = self.input.ui_handle_navigation(self.audio_clip_idx, 1, clips)
            if self.input.ui_key("B"): self.audio_group_selected = None
            elif self.input.ui_key("A"):
                self.conn_mgr.run_action(f"G{self.audio_group_selected}C{self.audio_clip_idx}", "Audio")

    # ----------------------------------------------------------------------
    # Script Menu
    # ----------------------------------------------------------------------
    def _scripts(self):
        """Script IDs for the droid's body, or all of them if the body is unknown"""
        chip = self.conn_mgr.chip_id
        if chip is None or chip in OTHER_BODY_CHIPS:
            return list(range(0x01, 0x13))
        profile = self.options_mgr.get_controller_profile(self.conn_mgr.active_mac)
        return SCRIPTS["BB-Series" if chip == 0x02 or profile.startswith("BB") else "R-Series"]

    def _render_script_menu(self):
        self.ui.draw_header(UI_STRINGS["SCRIPTS_HEADER"])
        items = [f"Script {script}: {SCRIPT_NAMES[script]}" for script in self._scripts()]

        self._render_menu_list(items, self.script_idx)
        self.ui.draw_status_footer(UI_STRINGS["SCRIPTS_FOOTER"])
        self._set_buttons("SELECT", "BACK")
        self.ui.draw_buttons()

    def _update_script_menu(self):
        scripts = self._scripts()
        self.script_idx = self.input.ui_handle_navigation(self.script_idx, 1, len(scripts))
        if self.input.ui_key("B"): self.submenu = None
        elif self.input.ui_key("A"):
            self.conn_mgr.run_action(f"Script {scripts[self.script_idx]}", "Scripts")

    # ----------------------------------------------------------------------
    # Remote Menu
    # ----------------------------------------------------------------------
    def _render_remote_menu(self):
        self.ui.draw_header(UI_STRINGS["REMOTE_HEADER"])
        self._draw_controller_telemetry()
        self.ui.draw_status_footer(UI_STRINGS["REMOTE_FOOTER"])
        self.active_profile = self.options_mgr.get_controller_profile(self.conn_mgr.active_mac) or "R-Arcade"
        self._set_buttons("SOUND", "ACC", "BACK")
        self.ui.draw_buttons()

    def _update_remote_menu(self):
        if self.input.ui_key("B"):
            threading.Thread(target=self.conn_mgr.remote_stop, daemon=True).start()
            self.submenu = None
            return

        if not self.active_profile:
            self.active_profile = self.options_mgr.get_controller_profile(self.conn_mgr.active_mac) or "R-Arcade"
            print(f"[REMOTE] Active Profile Set: {self.active_profile}")

        try:
            self.remote.process(self.active_profile, self.input)
        except Exception as e:
            print(f"CRITICAL: Remote Logic Crash: {e}")
            threading.Thread(target=self.conn_mgr.remote_stop, daemon=True).start()

    def _draw_controller_telemetry(self):
        self.input.update_smoothing()
        
        hints = self.remote.get_hints(self.active_profile)

        lx = self.input.get_axis_float("DX")
        ly = self.input.get_axis_float("DY")
        rx = self.input.get_axis_float("RX")
        ry = self.input.get_axis_float("RY")
        l2 = self.input.get_axis_float("L2")
        r2 = self.input.get_axis_float("R2")

        rad = 50
        spacing = 160
        base_y = self.ui.screen_height // 2

        has_triggers = any(k in hints for k in ["R2/L2", "L2", "R2", "THROTTLE_L", "THROTTLE_R"])

        if has_triggers:
            start_x = (self.ui.screen_width - (spacing + 180)) // 2
        else:
            start_x = (self.ui.screen_width - spacing) // 2

        l_hint = f"{hints.get('DX', '')}/{hints.get('DY', '')}".strip("/")
        self.ui.draw_joystick_monitor((start_x, base_y), rad, lx, ly, l_hint or "L")
        
        r_hint = f"{hints.get('RX', '')}/{hints.get('RY', '')}".strip("/")
        self.ui.draw_joystick_monitor((start_x + spacing, base_y), rad, rx, ry, r_hint or "R")

        if has_triggers:
            trigger_w, trigger_h = 25, 100
            trigger_gap = 100
            trigger_base_x = start_x + spacing + 100
            t_hint = hints.get("R2/L2", hints.get("L2", "Throttle"))
            
            self.ui.draw_trigger_gauge(
                (trigger_base_x, base_y - (trigger_h // 2)), 
                (trigger_w, trigger_h), 
                l2, f"L2: {t_hint}"
            )
            self.ui.draw_trigger_gauge(
                (trigger_base_x + trigger_gap, base_y - (trigger_h // 2)), 
                (trigger_w, trigger_h), 
                r2, f"R2: {t_hint}"
            )

    def start(self):
        threading.Thread(target=self._monitor_input, name="InputThread", daemon=True).start()

    def update(self):
        # Handle Auto-Transition to Connected View
        # A disconnect clears active_mac before the link drops
        if self.conn_mgr.is_connected and not self.conn_mgr.is_connecting and self.conn_mgr.active_mac:
            # We check if we are NOT in the connected view yet
            if self.current_view != "connected":
                print(f"[UI] Connection confirmed to {self.conn_mgr.active_name}. Switching views.")
                self.current_view = "connected"
                self.submenu = None
                self.idx = 0
                self.connected_idx = 0

        # Handle Auto-Revert on Connection Loss
        # Only revert if we aren't currently trying to connect
        if (self.current_view == "connected" or self.submenu) and not self.conn_mgr.is_connected:
            if not self.conn_mgr.is_connecting:
                self._reset_to_main(UI_STRINGS["CONN_LOST"])

        # Error Handling
        if self.conn_mgr.last_error:
            err = self.conn_mgr.last_error
            self.conn_mgr.last_error = None
            self.conn_mgr.is_connecting = False
            self._show_progress(err)

        # Render Logic
        target = self.submenu if self.submenu else self.current_view
        render, update_func = self.view_map.get(target, (None, None))

        if render: render()
        if update_func: update_func()

    def cleanup(self) -> None:
        self.running = False
        self.beacon_mgr.stop()
        if self.conn_mgr.is_connected:
            threading.Thread(target=self.conn_mgr.disconnect_droid, daemon=True).start()