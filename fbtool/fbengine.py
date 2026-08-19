# main.py (patched)
# Focus: lower CPU/RAM, robustness, safer inputs, minor bugfixes

import base64
from tkinter import filedialog
import customtkinter as ctk
import threading
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.by import By
from selenium.webdriver import Chrome
import requests, time
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import NoSuchElementException  # FIXED import
import random
import subprocess
import platform
import uuid, re, hashlib, shutil
import tkinter as tk
import sys
import os
import json
import cv2, numpy as np, time
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from contextlib import contextmanager

# AutoTrivo platform login + license (this tool = "AutoTrivo Social", Tool #2).
# One implementation lives in autopost/; importing it here keeps the session file
# and the licence check identical whether this engine runs embedded or standalone.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from autopost import platform_auth as auth

# ---- AutoTrivo Social theme ----
# The host application applies this once at startup (see autopost.theme.apply).
# Applying it here as well would re-theme widgets the dashboard has already built.
_THEME_PATH = os.path.join(
    getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "autotrivo_theme.json")

# ---- Prefer CTkMessagebox; fallback to tkinter.messagebox ----
try:
    from CTkMessagebox import CTkMessagebox
    def show_info(title, message, icon="info"):
        CTkMessagebox(title=title, message=message, icon=icon, option_1="OK")
except Exception:
    from tkinter import messagebox
    def show_info(title, message, icon="info"):
        messagebox.showinfo(title, message)

# ========= Utility =========

def _clean_id(s: str) -> str:
    if not s:
        return ""
    s = str(s).strip().strip('"')
    s = re.sub(r"[^A-Za-z0-9]", "", s)
    bad = {"", "UNKNOWN", "NAA", "TOBEFILLEDBYOEM", "DEFAULTSTRING"}
    return s.upper() if s.upper() not in bad else ""

def _first_nonempty(*vals) -> str:
    for v in vals:
        v = _clean_id(v)
        if v:
            return v
    return ""

def _hash_fallback(*parts) -> str:
    h = hashlib.sha256("|".join(map(str, parts)).encode("utf-8")).hexdigest().upper()
    return h[:24]  # short, stable token
def read_text_list_from_file(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = [ln.strip() for ln in f.readlines()]
            return [ln for ln in lines if ln]  # drop empty lines
    except Exception:
        return []
def get_machine_id() -> str:
    """
    Return a stable machine identifier.
    Tries several OS-specific IDs; falls back to MAC; then to a stable hash.
    """
    # --- Windows strategies ---
    try:
        if platform.system() == "Windows":
            try:
                out = subprocess.check_output(
                    ['powershell','-NoProfile','-Command',
                     '(Get-CimInstance Win32_BaseBoard).SerialNumber'],
                    stderr=subprocess.DEVNULL
                )
                bb = _clean_id(out.decode(errors='ignore'))
            except Exception:
                bb = ""

            try:
                out = subprocess.check_output(
                    ['powershell','-NoProfile','-Command',
                     '(Get-CimInstance Win32_ComputerSystemProduct).UUID'],
                    stderr=subprocess.DEVNULL
                )
                csuuid = _clean_id(out.decode(errors='ignore'))
            except Exception:
                csuuid = ""

            try:
                out = subprocess.check_output(
                    ['powershell','-NoProfile','-Command',
                     '(Get-CimInstance Win32_BIOS).SerialNumber'],
                    stderr=subprocess.DEVNULL
                )
                bios = _clean_id(out.decode(errors='ignore'))
            except Exception:
                bios = ""

            try:
                out = subprocess.check_output(['cmd','/C','wmic csproduct get uuid'],
                                              stderr=subprocess.DEVNULL)
                lines = [l.strip() for l in out.decode(errors='ignore').splitlines() if l.strip()]
                wmic_uuid = _clean_id(lines[-1] if lines else "")
            except Exception:
                wmic_uuid = ""

            try:
                out = subprocess.check_output(['cmd','/C','vol C:'],
                                              stderr=subprocess.DEVNULL)
                m = re.search(r"Serial Number is ([0-9A-F\-]+)",
                              out.decode(errors='ignore'), re.I)
                vol = _clean_id(m.group(1) if m else "")
            except Exception:
                vol = ""

            got = _first_nonempty(bb, csuuid, bios, wmic_uuid, vol)
            if got:
                return got
    except Exception:
        pass

    # --- macOS strategies ---
    try:
        if platform.system() == "Darwin":
            try:
                out = subprocess.check_output(['ioreg','-rd1','-c','IOPlatformExpertDevice'],
                                              stderr=subprocess.DEVNULL)
                m = re.search(r'IOPlatformUUID" = "([A-Fa-f0-9\-]+)"',
                              out.decode(errors='ignore'))
                iouuid = _clean_id(m.group(1) if m else "")
            except Exception:
                iouuid = ""

            try:
                out = subprocess.check_output(['system_profiler','SPHardwareDataType'],
                                              stderr=subprocess.DEVNULL)
                m = re.search(r"Serial Number.*:\s*(\S+)",
                              out.decode(errors='ignore'))
                sp = _clean_id(m.group(1) if m else "")
            except Exception:
                sp = ""

            got = _first_nonempty(iouuid, sp)
            if got:
                return got
    except Exception:
        pass

    # --- Linux/Unix strategies ---
    try:
        if platform.system() not in ("Windows", "Darwin"):
            for path in ("/etc/machine-id",
                         "/var/lib/dbus/machine-id",
                         "/sys/class/dmi/id/product_uuid"):
                try:
                    if os.path.exists(path):
                        with open(path, "r", encoding="utf-8", errors="ignore") as f:
                            got = _clean_id(f.read().strip())
                            if got:
                                return got
                except Exception:
                    pass
    except Exception:
        pass

    # --- MAC address (cross-platform). Use only universally administered MACs. ---
    try:
        mac_int = uuid.getnode()
        if (mac_int >> 40) % 2 == 0:  # universally administered
            mac = ":".join(f"{(mac_int >> ele) & 0xff:02x}" for ele in range(40, -1, -8))
            mac = _clean_id(mac)
            if mac:
                return mac
    except Exception:
        pass

    # --- Last-resort stable hash ---
    try:
        hn = platform.node() or os.environ.get("COMPUTERNAME") or "HOST"
        mac_int = uuid.getnode()
        return _hash_fallback(hn, mac_int)
    except Exception:
        return _hash_fallback(platform.node() or "HOST")

# Disallow virtualenv/root (unchanged logic for other OS)
if hasattr(sys, 'real_prefix') or (hasattr(sys, 'base_prefix') and sys.base_prefix != sys.prefix):
    print("Running in a virtual environment. Please run this script outside of any virtual environment.")
    sys.exit(1)
if platform.system() == "Linux":
    try:
        if os.geteuid() == 0:
            print("Please do not run this script as root. Run it as a normal user.")
            sys.exit(1)
    except Exception:
        pass

# ===== CONFIGURATION =====
# Embedded in the AutoTrivo Social dashboard the host calls set_config_dir() so
# this engine writes into <app root>/data/fbtool alongside everything else, and
# shares the one signed-in session. Run standalone it falls back to a per-user
# folder, which is also what the previous release used.
HOME = os.path.expanduser("~")
if platform.system() == "Windows":
    _DEFAULT_CONFIG_DIR = os.path.join(HOME, "Desktop", "FB_Automation_Pro")
else:
    _DEFAULT_CONFIG_DIR = os.path.join(HOME, ".fb_automation_pro")

CONFIG_DIR = _DEFAULT_CONFIG_DIR
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
CONFIG_PATH1 = os.path.join(CONFIG_DIR, "config1.json")


def set_config_dir(path):
    """Point the engine at the host application's data folder.

    Must be called before build() so the config/session/failure reports all land
    in one place. Falls back to the standalone folder if the path is unusable.
    """
    global CONFIG_DIR, CONFIG_PATH, CONFIG_PATH1
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        path = _DEFAULT_CONFIG_DIR
        os.makedirs(path, exist_ok=True)
    CONFIG_DIR = path
    CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
    CONFIG_PATH1 = os.path.join(CONFIG_DIR, "config1.json")
    return CONFIG_DIR

# ---- lightweight config helpers for persistence ----
def _load_config_dict():
    try:
        with open(CONFIG_PATH1, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}

def _save_config_updates(updates: dict):
    cfg = _load_config_dict()
    cfg.update(updates or {})
    try:
        with open(CONFIG_PATH1, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass

def get_ix_port():
    """ixBrowser local-API port (Settings). Default 53200 — set it to match the
    port configured in ixBrowser after buying the business plan."""
    try:
        return int(_load_config_dict().get("ix_api_port", 53200))
    except Exception:
        return 53200


def ix_api(path):
    """Build an ixBrowser local-API URL using the configured port."""
    return "http://127.0.0.1:%d/api/v2/%s" % (get_ix_port(), str(path).lstrip("/"))


def _set_windows_startup(enable):
    """Add/remove AutoTrivo Social from Windows startup (runs when the PC boots)."""
    try:
        import winreg
    except Exception:
        return
    if getattr(sys, "frozen", False):
        cmd = '"%s"' % sys.executable
    else:
        cmd = '"%s" "%s"' % (sys.executable, os.path.abspath(__file__))
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                         r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
    try:
        if enable:
            winreg.SetValueEx(key, "AutoTrivoSocial", 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, "AutoTrivoSocial")
            except FileNotFoundError:
                pass
    finally:
        winreg.CloseKey(key)


def resource_path(rel_path: str) -> str:
    """Return absolute path to a bundled resource.

    Frozen, everything is unpacked flat into _MEIPASS. From source the assets sit
    next to this module, so look there before falling back to the working
    directory - which is the host app's root, not fbtool/.
    """
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return os.path.join(frozen, rel_path)
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), rel_path)
    if os.path.exists(here):
        return here
    return os.path.join(os.path.abspath("."), rel_path)


# ===== REFERENCE IMAGES =====
# Several Facebook controls have no stable selector, so the engine finds them by
# matching a cropped screenshot. Each entry is (filename, which control it shows).
ASSET_FILES = [
    ("1.png",                  "The composer box on your own timeline (What's on your mind?)"),
    ("2.png",                  "The blue Post / Next button in the composer"),
    ("whats_on_your_mind.png", "The text area inside the open composer"),
    ("photostory1.png",        "The Add to story / photo story tile"),
    ("story_textbox.png",      "The text area on the create-a-story screen"),
    ("story_share.png",        "The Share to story button"),
    ("vidbtn1.png",            "The video button in the composer"),
    ("cross.png",              "The close (X) button on the video dialog"),
    ("like.png",               "The Like button under a page post"),
    ("like_reels.png",         "The Like button on a reel"),
    ("comment_reels.png",      "The Comment button on a reel"),
]

# Which reference images each task needs. Tasks driven purely by selectors -
# Story View, Page Like, Accept Friend Requests - need none and are absent here.
TASK_ASSETS = {
    "pst text":                ["1.png", "whats_on_your_mind.png", "2.png"],
    "page text post":          ["1.png", "whats_on_your_mind.png", "2.png"],
    "upload photo story":      ["photostory1.png", "story_share.png"],
    "upload text story":       ["story_textbox.png", "story_share.png"],
    "post video":              ["vidbtn1.png", "cross.png", "2.png"],
    "video view+like+comment": ["like_reels.png", "comment_reels.png"],
    "page comment":            ["like.png"],
}


def asset_dir():
    """Writable folder for operator-supplied reference images.

    Frozen builds unpack the bundled copies into a temporary read-only folder, so
    anything imported through the Assets page has to live beside the config.
    """
    path = os.path.join(CONFIG_DIR, "assets")
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


def asset_path(name):
    """Locate one reference image: operator's copy first, then the bundled one."""
    mine = os.path.join(CONFIG_DIR, "assets", name)
    if os.path.isfile(mine):
        return mine
    return resource_path(os.path.join("assets", name))


def asset_status():
    """[(filename, description, present, path)] for every expected image."""
    out = []
    for name, desc in ASSET_FILES:
        path = asset_path(name)
        out.append((name, desc, os.path.isfile(path), path))
    return out


def missing_assets_for(tasks):
    """Reference images the chosen tasks need but cannot find, in listed order."""
    needed = []
    for task in tasks:
        for name in TASK_ASSETS.get(task, ()):
            if name not in needed:
                needed.append(name)
    return [n for n in needed if not os.path.isfile(asset_path(n))]
# Core selectors (kept but consider migrating to CSS where stable)
love_xpath = "/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div/div/div[2]/div/div/div[1]/div[1]/div[2]/div/div/div[2]/div/div/div[1]/div/div/div/div[2]/div/div/div/div/div/div[2]/div/div[1]/div/div/canvas"
like_xpath=  "/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div/div/div[2]/div/div/div[1]/div[1]/div[2]/div/div/div[2]/div/div/div[1]/div/div/div/div[2]/div/div/div/div/div/div[1]/div/div[1]/div/div/canvas"
care_xpath=  "/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div/div/div[2]/div/div/div[1]/div[1]/div[2]/div/div/div[2]/div/div/div[1]/div/div/div/div[2]/div/div/div/div/div/div[3]/div/div[1]/div/div/canvas"
haha_xpath=  "/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div/div/div[2]/div/div/div[1]/div[1]/div[2]/div/div/div[2]/div/div/div[1]/div/div/div/div[2]/div/div/div/div/div/div[4]/div/div[1]/div/div/canvas"
wow_xpath=   "/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div/div/div[2]/div/div/div[1]/div[1]/div[2]/div/div/div[2]/div/div/div[1]/div/div/div/div[2]/div/div/div/div/div/div[5]/div/div[1]/div/div/canvas"
okbtn_xpath = "/html/body/div[1]/div/div[1]/div/div[4]/div/div[1]/div[1]/div/div[2]/div/div/div/div[6]/div/div/div/div[1]/div/span/span"
okbtn_xpath1 = "/html/body/div[1]/div/div[1]/div/div[4]/div/div[2]/div[1]/div/div[2]/div/div/div/div[6]"
next_btn_xpath = "/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div/div/div[2]/div/div/div[1]/div[1]/div[1]/div[3]/div/div/div[1]"
story_btn_xpath= "/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div/div/div[2]/div/div/div[1]/div/div/div/div"
page_like_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div[1]/div[2]/div/div/div/div[4]/div/div/div[2]/div/div/div/div/div[1]/div[1]/img"
page_name_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div[1]/div[2]/div/div/div/div[3]/div/div/div[1]/div/div/span/h1"
pst_txt_xml="/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[1]/div/div/div/div[2]/div[1]/div[1]/div[1]/div/div/div[1]/p"
p_pst_txt_xml='/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[1]/div/div/div/div[2]/div[1]/div[1]/div[1]/div/div/div[1]/p'
pst_start_btn_xml="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div[2]/div/div/div/div[2]/div/div[2]/div/div/div/div[1]/div/div[1]/span"
p_pst_start_btn_xml="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div[2]/div/div/div/div[2]/div/div[2]/div/div/div/div[1]/div/div[1]/span"
pst_btn_xml="/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[2]/div/div/div[2]/div[3]/div/div"
p_pst_btn_xml="/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[2]/div/div/div[2]/div[3]/div/div"
p_next_btn_xpath1="/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[1]/div/div/div/div[3]/div[2]/div/div/div"
p_next_btn_xpath="/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[1]/div/div/div/div[3]/div[3]/div/div/div"

comment_find_btn_xml='//*[normalize-space(@aria-label)="Write a comment…"]'  # prefer CSS in future
next_btn_xpath2="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div/div/div/div/div[2]/div/div/div[1]/div[1]/div[1]/div[1]/div/div/div[1]"
page_switch_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div[2]/div/div/div/div/div[4]/div[1]/div/div/div/div/div/div/div/div[2]/div/div"
color_xpath="/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[1]/div/div/div/div[2]/div[1]/div[1]/div[2]/div/div/span/img"
color1_xpath="/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[1]/div/div/div/div[2]/div[1]/div[1]/div[2]/div/div[2]/div/div[3]/div/div"
color2_xpath="/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[1]/div/div/div/div[2]/div[1]/div[1]/div[2]/div/div[2]/div/div[4]/div/div"
color3_xpath="/html/body/div[1]/div/div[1]/div/div[4]/div/div/div[1]/div/div[2]/div/div/div/form/div/div[1]/div/div/div/div[2]/div[1]/div[1]/div[2]/div/div[2]/div/div[6]/div/div"
scolor1_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div[1]/div/div[2]/div[1]/div[2]/div/div[3]/div/div[2]/div[2]/div[2]/div/div/img"
scolor2_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div[1]/div/div[2]/div[1]/div[2]/div/div[3]/div/div[2]/div[2]/div[3]/div/div/img"
scolor3_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div[1]/div/div[2]/div[1]/div[2]/div/div[3]/div/div[2]/div[2]/div[5]/div/div/img"
scolor4_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div[1]/div/div[2]/div[1]/div[2]/div/div[3]/div/div[2]/div[2]/div[6]/div/div/img"
scolor5_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div[1]/div/div[2]/div[1]/div[2]/div/div[3]/div/div[2]/div[2]/div[11]/div/div/img"
scolor6_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div[1]/div/div[2]/div[1]/div[2]/div/div[3]/div/div[2]/div[2]/div[9]/div/div/img"
create_story_xpath="/html/body/div[1]/div/div[1]/div/div[3]/div/div/div[1]/div[1]/div[2]/div/div/div/div/div[2]/div[1]/div/div/div[3]"
share_story_xpath= "/html/body/div[1]/div/div[1]/div/div[5]/div/div/div[3]/div[2]/div[1]/div/div[4]/div[2]/div/div/div[1]/div/span"         
# ========= License =========
def _unhide_and_send_to_any_file_input(driver, file_path, log=lambda s: None):
    try:
        inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='file']")
        if not inputs:
            # wait a bit; some UIs insert the input after the click
            WebDriverWait(driver, 3).until(lambda d: d.find_elements(By.CSS_SELECTOR, "input[type='file']"))
            inputs = driver.find_elements(By.CSS_SELECTOR, "input[type='file']")
    except Exception:
        inputs = []
    ok = False
    for inp in inputs:
        try:
            driver.execute_script("""
                const el = arguments[0];
                try { el.removeAttribute('hidden'); } catch(e){}
                el.style.display = 'block';
                el.style.visibility = 'visible';
                el.style.opacity = 1;
                el.style.pointerEvents = 'auto';
                el.disabled = false;
                el.style.width = '640px';
                el.style.height = '42px';
            """, inp)
            inp.send_keys(file_path)
            # fire change/input just in case
            driver.execute_script("""
                const el = arguments[0];
                el.dispatchEvent(new Event('input', {bubbles:true}));
                el.dispatchEvent(new Event('change', {bubbles:true}));
            """, inp)
            ok = True
            break
        except Exception as e:
            pass
    return ok
def upload_photo_story_here(driver, image_path, story_share_img, log=lambda s: None):
    URL_OK = "/stories/create"
    try:
        if URL_OK not in (driver.current_url or ""):
            driver.get("https://www.facebook.com/stories/create")
            time.sleep(1.2)
    except Exception:
        pass

    # Try to reveal any file inputs and send the file path
    uploaded = False
    #story_box_img= r"C:\\Users\\Buzzin Admin\\Desktop\\photostory1.png"
    story_box_img=asset_path("photostory1.png")

    for _ in range(6):
        try:
            if image_exists_in_viewport(driver, story_box_img, threshold=0.58):
                click_by_image_no_scroll(driver, story_box_img, threshold=0.58)
                _unhide_and_send_to_any_file_input(driver, image_path, log=log)
                uploaded = True
                time.sleep(1.0)
                break
        except Exception as e:
            log(f"[Story] upload error: {e}")
        time.sleep(0.6)

    # Sometimes need to enter the composer tile first
    time.sleep(2)
    if not uploaded:
        log("[PhotoStory] Could not attach image (no usable <input type=file>).")
        return False
    # Share (image first)
    shared = False
    for _ in range(6):
        try:
            if image_exists_in_viewport(driver, story_share_img, threshold=0.58):
                shared = click_by_image_no_scroll(driver, story_share_img, threshold=0.58)
                if shared:
                    break
        except Exception as e:
            log(f"[Story] share image click error: {e}")
        
        if check_exists_by_xpath(driver, share_story_xpath):
            try:
                driver.find_element(By.XPATH, share_story_xpath).click()
                shared = True
                break
            except Exception:
                pass
        time.sleep(0.6)
    return bool(shared)

#----------------------------

def upload_video_here(driver, image_path, log=lambda s: None):
    # Try to reveal any file inputs and send the file path
    story_box_img = asset_path("vidbtn1.png")
    uploaded = False

    for _ in range(6):
        try:
            if image_exists_in_viewport(driver, story_box_img, threshold=0.58):
                click_by_image_no_scroll(driver, story_box_img, threshold=0.58)
                _unhide_and_send_to_any_file_input(driver, image_path, log=log)
                uploaded = True
                time.sleep(1.0)
                break
        except Exception as e:
            log(f"[Story] upload error: {e}")
        time.sleep(0.6)

    # Sometimes need to enter the composer tile first
    time.sleep(2)
    if not uploaded:
        log("[VideoStory] Could not attach video (no usable <input type=file>).")
        return False
    return True

#----------------------------
def read_photo_folder_map(path: str) -> dict:
    m = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or ":" not in line:
                    continue
                pid_str, folder = line.split(":", 1)
                try:
                    pid = int(pid_str.strip())
                except Exception:
                    continue
                folder = folder.strip().strip('"')
                if os.path.isdir(folder):
                    m[pid] = folder
    except Exception:
        pass
    return m

ALLOWED_IMG_EXTS = (".mp4", ".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".jfif")

def list_images(folder: str):
    try:
        names = sorted(os.listdir(folder))
        return [
            os.path.join(folder, n)
            for n in names
            if os.path.splitext(n)[1].lower() in ALLOWED_IMG_EXTS
        ]
    except Exception:
        return []
#----------------------------
def check_exists_by_xpath(driver, xpath):
    try:
        driver.find_element(By.XPATH, xpath)
    except NoSuchElementException:
        return False
    return True
def post_text_story_here(driver, story_msg, story_textbox_img, story_share_img, log=lambda s: None):
    wait = WebDriverWait(driver, 15)
    try:
        wait.until(lambda d: d.execute_script("return document.readyState") == "complete")
    except Exception:
        pass

    try:
        if check_exists_by_xpath(driver, create_story_xpath):
            driver.find_element(By.XPATH, create_story_xpath).click()
            time.sleep(1.0)
    except Exception:
        pass
    typed = False
    for _ in range(6):
        try:
            found, _ = image_in_viewport(driver, story_textbox_img, threshold=0.58)
        except Exception as e:
            log(f"[Story] image_in_viewport error: {e}")
            found = False
        if found:
            try:
                typed = type_text_by_image(driver, story_textbox_img, story_msg, threshold=0.58)
            except Exception as e:
                log(f"[Story] type_text_by_image error: {e}")
            break
        time.sleep(0.7)
    if typed:
        try:
            color_list = [scolor1_xpath, scolor2_xpath, scolor3_xpath, scolor4_xpath, scolor5_xpath, scolor6_xpath]
            rc = random.choice(color_list)
            if check_exists_by_xpath(driver, rc):
                driver.find_element(By.XPATH, rc).click()
                time.sleep(0.8)
        except Exception:
            pass

    # Share (image first)
    shared = False
    for _ in range(6):
        try:
            if image_exists_in_viewport(driver, story_share_img, threshold=0.58):
                shared = click_by_image_no_scroll(driver, story_share_img, threshold=0.58)
                if shared:
                    break
        except Exception as e:
            log(f"[Story] share image click error: {e}")
        if check_exists_by_xpath(driver, share_story_xpath):
            try:
                driver.find_element(By.XPATH, share_story_xpath).click()
                shared = True
                break
            except Exception:
                pass
        time.sleep(0.6)
    return bool(shared)



def close_tabs(driver, handles, *, switch_back_to=None):
    to_close = [h for h in handles if h in driver.window_handles]
    for h in to_close:
        try:
            driver.switch_to.window(h)
            driver.close()
        except Exception:
            pass

    remaining = driver.window_handles
    if not remaining:
        return
    target = switch_back_to if switch_back_to in remaining else remaining[0]
    try:
        driver.switch_to.window(target)
    except Exception:
        # last fallback
        try:
            driver.switch_to.window(remaining[0])
        except Exception:
            pass
def open_tabs_same_url(driver, url, *, count=5, timeout=30, wait_url_contains=None,jitter_range=(0.15, 0.45)):
    handles = []
    for _ in range(int(count)):
        driver.switch_to.new_window('tab')
        h = driver.current_window_handle
        driver.get(url)
        if wait_url_contains:
            WebDriverWait(driver, timeout).until(
                lambda d: wait_url_contains in (d.current_url or "")
            )
        else:
            WebDriverWait(driver, timeout).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
        handles.append(h)
        # small jitter so sites don’t flag burst opens
        time.sleep(random.uniform(*jitter_range))
    return handles

@contextmanager
def switch_temporarily(driver, handle):
    """Switch to `handle` for the block, then come back."""
    prev = driver.current_window_handle
    driver.switch_to.window(handle)
    try:
        yield
    finally:
        try:
            driver.switch_to.window(prev)
        except Exception:
            if driver.window_handles:
                driver.switch_to.window(driver.window_handles[0])
#----------------------------
def image_in_viewport(driver, template_path, *,
                      threshold=0.83,
                      scales=(0.75, 0.9, 1.0, 1.1, 1.25)):
    """
    Check if `template_path` is visible in the CURRENT VIEWPORT (no scrolling).
    Returns (found_bool, info_dict_or_None).

    info_dict = {
        'score': float,               # best match score
        'center_css': (cx, cy),       # center in CSS pixels
        'rect_css': (left, top, w, h) # bounding box in CSS pixels
    }
    """
    # Screenshot in device pixels
    png = driver.get_screenshot_as_png()
    shot = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    tpl  = cv2.imread(template_path, cv2.IMREAD_COLOR)
    if tpl is None:
        # Almost always a missing reference screenshot rather than a bad read -
        # say which one, otherwise this surfaces as an unexplained task failure.
        raise RuntimeError("Reference image not found or unreadable: %s" % template_path)
    if shot is None:
        raise RuntimeError("Could not capture the browser screenshot.")

    gs = cv2.cvtColor(shot, cv2.COLOR_BGR2GRAY)
    gt = cv2.cvtColor(tpl,  cv2.COLOR_BGR2GRAY)

    best_score = -1.0
    best_loc   = None
    best_wh    = None

    for s in scales:
        h, w = int(gt.shape[0]*s), int(gt.shape[1]*s)
        if h < 8 or w < 8:
            continue
        t = cv2.resize(gt, (w, h), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        res = cv2.matchTemplate(gs, t, cv2.TM_CCOEFF_NORMED)
        _, maxVal, _, maxLoc = cv2.minMaxLoc(res)
        if maxVal > best_score:
            best_score, best_loc, best_wh = maxVal, maxLoc, (w, h)

    if best_loc is None or best_score < threshold:
        return False, None

    x, y = best_loc
    w, h = best_wh
    dpr = driver.execute_script("return window.devicePixelRatio || 1;") or 1
    left_css, top_css = x/float(dpr), y/float(dpr)
    cx_css  = (x + w/2.0)/float(dpr)
    cy_css  = (y + h/2.0)/float(dpr)
    info = {
        "score": float(best_score),
        "center_css": (cx_css, cy_css),
        "rect_css": (left_css, top_css, w/float(dpr), h/float(dpr)),
    }
    return True, info

def image_exists_in_viewport(driver, template_path, **kwargs) -> bool:
    """Boolean-only convenience wrapper (no scrolling)."""
    found, _ = image_in_viewport(driver, template_path, **kwargs)
    return found
#----------------------------
def click_by_image_no_scroll(driver, template_path, *,
                             threshold=0.83,
                             scales=(0.75, 0.9, 1.0, 1.15, 1.3),
                             offset=(0, 0),
                             double=False,
                             sleep_after=0.2):
    """
    Find `template_path` inside the CURRENT VIEWPORT and click its center.
    - No scrolling is performed.
    - `offset` adds (dx, dy) CSS pixels to the click point.
    - `double=True` performs a double-click.
    Returns True if a click was fired, else False.
    """
    # Screenshot (device pixels)
    png = driver.get_screenshot_as_png()
    shot = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    tpl  = cv2.imread(template_path, cv2.IMREAD_COLOR)
    if shot is None or tpl is None:
        raise RuntimeError("Failed to load screenshot or template image.")

    gs = cv2.cvtColor(shot, cv2.COLOR_BGR2GRAY)
    gt = cv2.cvtColor(tpl,  cv2.COLOR_BGR2GRAY)

    # Multi-scale template match
    best_score, best = -1.0, None
    for s in scales:
        h, w = int(gt.shape[0]*s), int(gt.shape[1]*s)
        if h < 8 or w < 8:
            continue
        t = cv2.resize(gt, (w, h), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        res = cv2.matchTemplate(gs, t, cv2.TM_CCOEFF_NORMED)
        _, maxVal, _, maxLoc = cv2.minMaxLoc(res)
        if maxVal > best_score:
            best_score, best = maxVal, (maxLoc, (w, h))

    if best_score < threshold or best is None:
        return False  # not visible in this viewport

    (x, y), (w, h) = best
    # device pixels -> CSS pixels
    dpr = driver.execute_script("return window.devicePixelRatio || 1;") or 1
    cx = (x + w/2.0) / float(dpr) + float(offset[0])
    cy = (y + h/2.0) / float(dpr) + float(offset[1])

    ok = driver.execute_script("""
        const x=arguments[0], y=arguments[1];
        const el = document.elementFromPoint(x, y);
        if (!el) return false;
        const opts = {bubbles:true, cancelable:true, view:window, clientX:x, clientY:y};
        const fire = (t)=>el.dispatchEvent(new MouseEvent(t, opts));
        fire('pointerdown'); fire('mousedown'); fire('mouseup'); fire('click');
        return true;
    """, float(cx), float(cy))
    if not ok:
        return False

    if double:
        time.sleep(0.08)
        driver.execute_script("""
            const x=arguments[0], y=arguments[1];
            const el = document.elementFromPoint(x, y);
            if (!el) return false;
            const opts = {bubbles:true, cancelable:true, view:window, clientX:x, clientY:y, detail:2};
            const fire = (t)=>el.dispatchEvent(new MouseEvent(t, opts));
            fire('pointerdown'); fire('mousedown'); fire('mouseup'); fire('click'); fire('dblclick');
            return true;
        """, float(cx), float(cy))

    if sleep_after:
        time.sleep(sleep_after)
    return True
#--------------------------------

def _find_image_center_in_viewport(driver, template_path, threshold=0.83,
                                   scales=(0.75, 0.9, 1.0, 1.1, 1.25)):
    """Return (cx_css, cy_css) of template center in CSS pixels, or None."""
    png = driver.get_screenshot_as_png()
    shot = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    tpl  = cv2.imread(template_path, cv2.IMREAD_COLOR)
    if shot is None or tpl is None:
        raise RuntimeError("Could not load screenshot or template image.")

    gs = cv2.cvtColor(shot, cv2.COLOR_BGR2GRAY)
    gt = cv2.cvtColor(tpl,  cv2.COLOR_BGR2GRAY)

    best_score = -1.0
    best_loc   = None
    best_wh    = None
    for s in scales:
        h, w = int(gt.shape[0]*s), int(gt.shape[1]*s)
        if h < 8 or w < 8:
            continue
        t = cv2.resize(gt, (w, h), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
        res = cv2.matchTemplate(gs, t, cv2.TM_CCOEFF_NORMED)
        _, maxVal, _, maxLoc = cv2.minMaxLoc(res)
        if maxVal > best_score:
            best_score, best_loc, best_wh = maxVal, maxLoc, (w, h)

    if best_loc is None or best_score < threshold:
        return None

    x, y = best_loc
    w, h = best_wh
    dpr = driver.execute_script("return window.devicePixelRatio || 1;") or 1
    cx_css = (x + w/2.0) / float(dpr)
    cy_css = (y + h/2.0) / float(dpr)
    return (cx_css, cy_css)
def save_text_list_to_file(lines, path):
    """Safely rewrite the remaining text list to file."""
    try:
        if not path:
            return
        with open(path, "w", encoding="utf-8") as f:
            for ln in lines:
                f.write(ln + "\n")
    except Exception as e:
        print(f"[save_text_list_to_file] Error: {e}")
        
def type_text_by_image(driver, template_path, text, threshold=0.83, timeout=12, max_scrolls=0):
    """
    Locate an on-screen cue by image (CURRENT VIEWPORT ONLY), focus its
    contenteditable ancestor (no click), and type `text`.
    Returns True if text was sent; False if the image isn't visible now.
    """
    pt = _find_image_center_in_viewport(driver, template_path, threshold=threshold)
    if not pt:
        return False  # no scrolling/retries

    cx_css, cy_css = pt
    # DOM node under that pixel (no click)
    el = driver.execute_script("return document.elementFromPoint(arguments[0], arguments[1]);",
                               float(cx_css), float(cy_css))
    if not el:
        return False

    # Nearest editable target
    try:
        we = el.find_element(By.XPATH, "ancestor-or-self::*[@contenteditable='true'][1]")
    except Exception:
        try:
            we = el.find_element(By.XPATH, "ancestor-or-self::input|ancestor-or-self::textarea")
        except Exception:
            return False

    # Focus + move caret to end (no click)
    driver.execute_script("""
        const el = arguments[0];
        el.focus();
        try {
            const sel = window.getSelection();
            const rng = document.createRange();
            rng.selectNodeContents(el);
            rng.collapse(false);
            sel.removeAllRanges(); sel.addRange(rng);
        } catch (e) {}
    """, we)

    # Prefer send_keys to trigger React handlers
    try:
        we.send_keys(text)
        return True
    except Exception:
        pass

    # JS fallback (insert text + fire input)
    ok = driver.execute_script("""
        const el = arguments[0], txt = arguments[1];
        try {
            el.focus();
            const evt = new InputEvent('beforeinput', {inputType:'insertText', data:txt, bubbles:true, cancelable:true});
            el.dispatchEvent(evt);
            document.execCommand('insertText', false, txt);
            el.dispatchEvent(new Event('input', {bubbles:true}));
            return true;
        } catch (e) { return false; }
    """, we, text)
    return bool(ok)

# ========= License =========

def show_license_window_and_wait():
    root = ctk.CTk()
    root.title("AutoTrivo- FB  Pro 1.2.2")
    root.geometry("400x350")
    root.resizable(False, False)
    root.update_idletasks()
    root.eval(f'tk::PlaceWindow {root.winfo_toplevel()} center')

    ctk.CTkLabel(root, text="Enter Your Details", font=("Arial", 16, "bold")).pack(pady=10)
    ctk.CTkLabel(root, text="Username:").pack(anchor="w", padx=20)
    username_entry = ctk.CTkEntry(root, width=250)
    username_entry.pack(pady=5)
    ctk.CTkLabel(root, text="License Key:").pack(anchor="w", padx=20)
    pre_license_entry = ctk.CTkEntry(root, width=250)
    pre_license_entry.pack(pady=5)
        # Prefill from config if available
    _cfg = _load_config_dict()
    try:
        if _cfg.get("license_username"):
            username_entry.insert(0, _cfg["license_username"])
        if _cfg.get("license_key"):
            pre_license_entry.insert(0, _cfg["license_key"])
    except Exception:
        pass
    machine_id = get_machine_id()
    status_label = ctk.CTkLabel(root, text="", text_color="red")
    status_label.pack(pady=5)
    approved = {"status": False}

    def check_license():
        username = username_entry.get().strip()
        pre_license_key = pre_license_entry.get().strip()
        _save_config_updates({
            "license_username": username,
            "license_key": pre_license_key
        })
        if not username or not pre_license_key:
            status_label.configure(text="Please fill all fields!")
            return
        try:
            resp = requests.post(
                "http://io.autotrivo.com/api/ck",
                json={
                    "usrname": username,
                    "key": machine_id,
                    "license": pre_license_key
                },
                timeout=7
            )
            resp.raise_for_status()
            data = resp.json()
            key = base64.b64decode(data.get("key", "")).decode("utf-8") if data.get("key") else ""
            key1 = base64.b64decode(data.get("key1", "")).decode("utf-8") if data.get("key1") else ""
            key0 = base64.b64decode(data.get("key0", "")).decode("utf-8") if data.get("key0") else ""
            if (key == machine_id and key1 == pre_license_key and key0 == username):
                status_label.configure(text="License approved!", text_color="green")
                approved["status"] = True
                root.destroy()
            else:
                status_label.configure(text="❌ License rejected", text_color="red")
        except Exception as e:
            status_label.configure(text=f"Error", text_color="red")

    ctk.CTkButton(root, text="Activate", command=check_license).pack(pady=15)
    root.mainloop()
    return approved["status"]

# ========= Main App =========

def build(parent):
    """Render the ixBrowser posting engine into `parent` (any CTk container).

    Returns the container frame. The dashboard hosts this as its FB Engine page,
    so this function creates no window of its own - the sidebar, account footer
    and log-out button all belong to the host application.
    """
    stop_event = threading.Event()
    browse_enabled_event = threading.Event()
    browse_enabled_event.set()  

    # === stats and retry controls ===
    MAX_RETRIES = 2
    stats_lock = threading.Lock()
    list_lock = threading.Lock()
    attempted_count = {"val": 0}
    success_count = {"val": 0}
    fail_count = {"val": 0}
    failed_profile_ids = []
    fail_reasons = {}  # profile_id -> last reason

    # === ARRANGE system (shared, rate-limited) ===
    ARRANGE_INTERVAL = 35
    arrange_lock = threading.Lock()
    arrange_last = {"ts": 0.0}

    def arrange_if_due():
        now = time.time()
        with arrange_lock:
            if now - arrange_last["ts"] < ARRANGE_INTERVAL:
                return
            arrange_last["ts"] = now
        try:
            Interface_url = ix_api("profile-opened-list-arrange-tile")
            keyw1 = {
                'screen': 0,
                'layout': 2,
                'adaptive': 1,
                'starting_position_x': 10,
                'starting_position_y': 10,
                'profile_size_width': 800,
                'profile_size_hight': 900,
                'profile_spacing_horizontal': 700,
                'profile_deviaton_x': 50,
                'profile_deviaton_y': 50,
                'per_line_number_of_profiles': 3
            }
            if other_mode_value != "upload text story" and other_mode_value != "upload photo story":
                requests.post(Interface_url, json=keyw1, timeout=8)
        except Exception:
            pass

    # ===== Helpers =====
    def randslp(a, b):
        time.sleep(random.uniform(a, b))

    def check_exists_by_CSS_SELECTOR(driver, CSS):
        try:
            driver.find_element(By.CSS_SELECTOR, CSS)
        except NoSuchElementException:
            return False
        return True


    def confirm_requests(driver):
        counter = 0
        spans = driver.find_elements(By.TAG_NAME, "span")
        for span in spans:
            try:
                html_code = span.get_attribute("outerHTML").lower()
                if "confirm" in html_code:
                    span.click()
                    counter += 1
                    randslp(0.3, 0.7)
            except Exception:
                pass
        gui_log(f"confirmed these many friends: {counter}")
        return counter

    def gui_log(msg):
        def append():
            try:
                log_box.configure(state="normal")
                log_box.insert("end", msg + "\n")
                log_box.see("end")
                log_box.configure(state="disabled")
            except Exception:
                pass
        try:
            app.after(0, append)
        except Exception:
            pass

    def get_next_profile_id():
        with list_lock:
            if ads_ids:
                return ads_ids.pop(0)
            return None

    # ---- Lightweight mode helpers (CDP tweaks after attaching) ----
    BLOCK_URLS = [
        "*://*.doubleclick.net/*",
        "*://*.googlesyndication.com/*",
        "*://*/ads/*",
        "*://*.facebook.com/tr/*",
        "*://*.google-analytics.com/*",
        "*://*.googletagmanager.com/*",
        "*://*.branch.io/*",
        "*://*.hotjar.com/*",
        "*://*.criteo.com/*",
    ]

    def apply_lightweight_cdp(driver):
        try:
            driver.execute_cdp_cmd("Network.enable", {})
        except Exception:
            pass
        try:
            driver.execute_cdp_cmd("Network.setBlockedURLs", {"urls": BLOCK_URLS})
        except Exception:
            pass
        try:
            driver.execute_cdp_cmd("Browser.grantPermissions", {
                "origin": "https://www.facebook.com",
                "permissions": ["audioCapture"]
            })
        except Exception:
            pass
        try:
            driver.execute_cdp_cmd("Browser.setAudioMuted", {"muted": True})
        except Exception:
            pass
        try:
            driver.execute_cdp_cmd("Emulation.setEmulatedMedia", {
                "media": "screen",
                "features": [{"name": "prefers-reduced-motion", "value": "reduce"}]
            })
        except Exception:
            pass
        try:
            driver.execute_cdp_cmd("Page.setAutoDiscardable", {"autoDiscardable": True})
        except Exception:
            pass

    def block_images(driver, enable=True):
        try:
            if enable:
                driver.execute_cdp_cmd("Network.setBlockedURLs", {
                    "urls": BLOCK_URLS + ["*://*/*.png", "*://*/*.jpg", "*://*/*.jpeg", "*://*/*.gif", "*://*/*.webp"]
                })
            else:
                driver.execute_cdp_cmd("Network.setBlockedURLs", {"urls": BLOCK_URLS})
        except Exception:
            pass

    def pause_feed_videos(driver):
        try:
            driver.execute_script("""
                document.querySelectorAll('video').forEach(v=>{try{v.muted=true;v.pause();v.removeAttribute('autoplay');}catch(e){}});
            """)
        except Exception:
            pass

    class ScrapeThread(threading.Thread):
        def __init__(self, thred_index, auto_mode_value, other_mode_value, browser_mode_value,browse_event,page_option1_value, page_option2_value):
            threading.Thread.__init__(self)
            self.thred_index = thred_index
            self.auto_mode_value = auto_mode_value
            self.other_mode_value = other_mode_value
            self.browser_mode_value = browser_mode_value  # "Normal" | "Lightweight"
            self.browse_event = browse_event
            self.page_option1_value = page_option1_value
            self.page_option2_value = page_option2_value

        def run(self):
            nonlocal fail_reasons
            while not stop_event.is_set():
                next_profile = get_next_profile_id()
                if next_profile is None:
                    return
                try:
                    n_ads_id = int(next_profile)
                except Exception:
                    with stats_lock:
                        attempted_count["val"] += 1
                        fail_count["val"] += 1
                        failed_profile_ids.append(str(next_profile))
                        fail_reasons[str(next_profile)] = "Non-numeric profile id"
                    continue

                with stats_lock:
                    attempted_count["val"] += 1

                if self.browser_mode_value == "Lightweight":
                    randslp(1.0, 1.5)
                else:
                    randslp(1.0, 1.5)

                open_url = ix_api("profile-open")
                close_url = ix_api("profile-close")
                keyw = {'profile_id': n_ads_id}

                attempt_idx = 0
                attached = False
                driver = None
                debugger_address = None
                web_driver_path = None

                while attempt_idx <= MAX_RETRIES and not attached and not stop_event.is_set():
                    if attempt_idx > 0:
                        gui_log(f"[Thread {self.thred_index}] Retry {attempt_idx}/{MAX_RETRIES} for profile {n_ads_id}...")
                    attempt_idx += 1
                    try:
                        randslp(0.8, 3.5)
                        r = requests.post(open_url, json=keyw, timeout=10)
                        r.raise_for_status()
                        open_result = r.json()
                        data = open_result.get('data') or {}
                        debugger_address = data.get('debugging_address')
                        web_driver_path = data.get('webdriver')
                        if not (debugger_address and web_driver_path):
                            raise ValueError("Missing debugging_address/webdriver in response")
                    except Exception as e:
                        gui_log(f"[Thread {self.thred_index}] profile-open failed for {n_ads_id}: {e}")
                        continue

                    chrome_options = Options()
                    chrome_options.add_experimental_option("debuggerAddress", debugger_address)

                    try:
                        driver = Chrome(service=Service(web_driver_path), options=chrome_options)
                        attached = True
                        if self.browser_mode_value == "Lightweight":
                            apply_lightweight_cdp(driver)
                    except Exception as e:
                        gui_log(f"[Thread {self.thred_index}] Could not connect to Chrome for {n_ads_id}: {e}")
                        try:
                            randslp(0.8, 1.5)
                            requests.post(close_url, json=keyw, timeout=10)
                        except Exception:
                            pass
                        driver = None
                        continue

                if not attached:
                    with stats_lock:
                        fail_count["val"] += 1
                        failed_profile_ids.append(str(n_ads_id))
                        fail_reasons[str(n_ads_id)] = "Attach failed after retries"
                    gui_log(f"[Thread {self.thred_index}] ❌ Failed to open/attach profile {n_ads_id} after {MAX_RETRIES} retries.")
                    continue

                # --- attached successfully ---
                try:
                    randslp(1, 1.5)
                    gui_log(f"[Thread {self.thred_index}] Open profile number -- {n_ads_id}")
                    if self.browser_mode_value == "Lightweight":
                        randslp(1.0, 1.5)
                    else:
                        randslp(1.0, 1.5)

                    arrange_if_due()
                    gui_log(f"[Thread {self.thred_index}] Navigating to facebook.com")

                    if self.browse_event.is_set():
                        try:
                            # Block images during home feed to drop CPU
                            block_images(driver, True)
                            driver.get("https://www.facebook.com")
                            randslp(1.0, 2.0)
                            pause_feed_videos(driver)
                        except Exception as e:
                            gui_log(f"[Thread {self.thred_index}] open failed: {e}")
                            raise

                        randslp(3, 4)
                        gui_log(f"[Thread {self.thred_index}] Random browsing...")

                        if self.browser_mode_value == "Lightweight":
                            scroll_loops = random.randrange(4, 7)
                            between_min, between_max = 2, 8
                        else:
                            scroll_loops = random.randrange(8, 14)
                            between_min, between_max = 1, 7

                        for _ in range(scroll_loops):
                            if stop_event.is_set():
                                gui_log(f"[Thread {self.thred_index}] Stop detected during browsing. Quitting Browsers.")
                                return
                            randslp(between_min, between_max)
                            try:
                                driver.execute_script("window.scrollTo(0, window.scrollY + arguments[0])", scroll_size)
                            except Exception:
                                pass
                    else:
                        gui_log(f"[Thread {self.thred_index}] Homefeed browsing disabled. Skipping navigation + random scroll.")

                    # ========== Post / Requests / Page ops ==========
                    if other_mode_value == "upload text story":
                        #story_textbox_img=template_next = r"C:\\Users\\Buzzin Admin\\Desktop\\story_textbox.png"
                        #story_share_img = r"C:\\Users\\Buzzin Admin\\Desktop\\story_share.png"
                        story_textbox_img = asset_path("story_textbox.png")
                        story_share_img   = asset_path("story_share.png")
                        URL = "https://www.facebook.com/stories/create"
                        main_handle = driver.current_window_handle
                        tab_count = max(0, int(tabs_to_open))
                        if tab_count > 0:
                            tab_count = tab_count - 1
                        story_tabs = []
                        if tab_count > 0:
                            story_tabs = open_tabs_same_url(driver, URL, count=tab_count, wait_url_contains="/stories/create")
                        handles_to_work = [main_handle] + story_tabs
                        for visit in range(page_visit_number):
                            for idx, h in enumerate(handles_to_work, 1):
                                with switch_temporarily(driver, h):
                                    try:
                                        if "/stories/create" not in (driver.current_url or ""):
                                            driver.get(URL)
                                            time.sleep(1.2)
                                    except Exception:
                                        pass
                                    story_msg = text_list_final.pop(0) if text_list_final else "Hello!"
                                    ok = post_text_story_here(
                                        driver,
                                        story_msg,
                                        story_textbox_img,
                                        story_share_img,
                                        log=gui_log
                                    )
                                    if ok:
                                        gui_log(f"[Story] Tab {idx} — posted.")
                                    else:
                                        gui_log(f"[Story] Tab {idx} — FAILED to post.")

                            time.sleep(1.6)
                        time.sleep(5.6)
                        if story_tabs:
                            close_tabs(driver, story_tabs, switch_back_to=main_handle)
                            try:
                                driver.switch_to.window(main_handle)
                            except Exception:
                                pass

                    #------------------------------
                    if other_mode_value == "upload photo story":
                        #story_share_img = r"C:\\Users\\Buzzin Admin\\Desktop\\story_share.png"
                        story_share_img   = asset_path("story_share.png")
                        URL = "https://www.facebook.com/stories/create"
                        main_handle = driver.current_window_handle
                        tab_count = max(0, int(tabs_to_open))
                        if tab_count > 0:
                            tab_count = tab_count - 1
                        story_tabs = []
                        if tab_count > 0:
                            story_tabs = open_tabs_same_url(driver, URL, count=tab_count, wait_url_contains="/stories/create")
                        handles_to_work = [main_handle] + story_tabs
                        folder = (photo_folder_map or {}).get(n_ads_id)
                        if not folder:
                            gui_log(f"[PhotoStory] No folder mapping for profile {n_ads_id}. Skipping.")
                        elif not os.path.isdir(folder):
                            gui_log(f"[PhotoStory] Folder '{folder}' for profile {n_ads_id} does not exist. Skipping.")
                        else:
                            files = list_images(folder)



                        for visit in range(page_visit_number):
                            for idx, h in enumerate(handles_to_work, 1):
                                with switch_temporarily(driver, h):
                                    try:
                                        if "/stories/create" not in (driver.current_url or ""):
                                            driver.get(URL)
                                            time.sleep(1.2)
                                    except Exception:
                                        pass
                                    img_path = files.pop(0)
                                    ok = upload_photo_story_here(driver, img_path, story_share_img, log=gui_log)
                                    if ok:
                                        gui_log(f"[Story] Tab {idx} — posted.")
                                    else:
                                        gui_log(f"[Story] Tab {idx} — FAILED to post.")

                            time.sleep(1.6)
                        time.sleep(5.6)
                        if story_tabs:
                            close_tabs(driver, story_tabs, switch_back_to=main_handle)
                            try:
                                driver.switch_to.window(main_handle)
                            except Exception:
                                pass
                    #------------------------------
                    if self.page_option2_value == "post video":
                        # `files` has to exist before the loop below - the three
                        # branches used to leave it unbound whenever the profile
                        # had no usable content folder.
                        files = []
                        folder = (photo_folder_map or {}).get(n_ads_id)
                        if not folder:
                            gui_log(f"[Video] No folder mapping for profile {n_ads_id}. Skipping.")
                        elif not os.path.isdir(folder):
                            gui_log(f"[Video] Folder '{folder}' for profile {n_ads_id} does not exist. Skipping.")
                        else:
                            files = list_images(folder)
                            if not files:
                                gui_log(f"[Video] No media files in '{folder}'. Skipping.")
                        randslp(7.2, 8.4)

                        for _ in range(len(files)):
                            template_cross = asset_path("cross.png")
                            #template_start = asset_path("1.png")
                            template_next = asset_path("2.png")
                            #template_next = asset_path("2.png")

                            img_path = files.pop(0)
                            gui_log(f"[Video] Link img_path: {img_path}")
                            driver.get("https://www.facebook.com/")
                            time.sleep(5)
                            ok = upload_video_here(driver, img_path, log=gui_log)
                            time.sleep(5)

                            for _ in range(5):
                                found, info = image_in_viewport(driver, template_cross, threshold=0.60)
                                if found:
                                    gui_log(f"cross found")
                                    ok = click_by_image_no_scroll(driver, template_cross, threshold=0.60)
                                    break
                                else:
                                    time.sleep(1)

                            time.sleep(2)

                            for _ in range(5):
                                found, info = image_in_viewport(driver, template_next, threshold=0.60)
                                if found:
                                    gui_log(f"next found")
                                    ok = click_by_image_no_scroll(driver, template_next, threshold=0.60)
                                    break
                                else:
                                    time.sleep(1)

                            time.sleep(5)
                            for _ in range(5):
                                found, info = image_in_viewport(driver, template_next, threshold=0.60)
                                if found:
                                    gui_log(f"next found")
                                    ok = click_by_image_no_scroll(driver, template_next, threshold=0.60)
                                    break
                                else:
                                    time.sleep(1)



                            time.sleep(5)
                           

                    #-----------------------------
                    if req_conf_value == "pst text":
                            driver.get("https://www.facebook.com/")
                            randslp(7.2, 8.4)
                            for _ in range(page_visit_number):
                                 #template_start =r"C:\\Users\\Buzzin Admin\\Desktop\\1.png"
                                template_start = asset_path("1.png")
                                #template_type = r"C:\\Users\\Buzzin Admin\\Desktop\\whats_on_your_mind.png"
                                template_type = asset_path("whats_on_your_mind.png")
                                #template_next = r"C:\\Users\\Buzzin Admin\\Desktop\\2.png"
                                template_next = asset_path("2.png")

                                for _ in range(5):
                                    found, info = image_in_viewport(driver, template_start, threshold=0.60)
                                    if found:
                                        ok = click_by_image_no_scroll(driver, template_start, threshold=0.60)
                                        break
                                    else:
                                        time.sleep(1)

                                randslp(2.2, 2.4)

                                msg = text_list_final.pop(0) if text_list_final else "Hello!"
                                for _ in range(5):
                                    found, info = image_in_viewport(driver, template_type, threshold=0.60)
                                    if found:
                                        ok = type_text_by_image(driver, template_type, msg, threshold=0.60)
                                        break
                                    else:
                                        time.sleep(1)

                                randslp(1.0, 2.5)
                                if check_exists_by_xpath(driver, color_xpath):
                                    try:
                                        driver.find_element(By.XPATH, color_xpath).click()
                                        randslp(1.0, 2.0)
                                    except Exception:
                                        pass
                                color_list = [color1_xpath, color2_xpath, color3_xpath]
                                random_color = random.choice(color_list)
                                if check_exists_by_xpath(driver, random_color):
                                    try:
                                        driver.find_element(By.XPATH, random_color).click()
                                        randslp(1.0, 2.0)
                                    except Exception:
                                        pass
                                for _ in range(5):
                                    found, info = image_in_viewport(driver, template_next, threshold=0.60)
                                    if found:
                                        ok = click_by_image_no_scroll(driver, template_next, threshold=0.60)
                                        break
                                    else:
                                        time.sleep(1)
                                randslp(1.0, 1.5)
                                for _ in range(5):
                                    randslp(1.0, 1.5)
                                    if check_exists_by_xpath(driver, p_pst_btn_xml):
                                        try:
                                            driver.find_element(By.XPATH, p_pst_btn_xml).click()
                                            randslp(2, 3)
                                            break
                                        except Exception:
                                            pass


                    if req_conf_value == "frnd req":
                        driver.get("https://www.facebook.com/friends/requests?&ref=notif")
                        randslp(3, 6)
                        confirm_requests(driver)
                        randslp(0.8, 1.2)

                    # Process page list
                    block_images(driver, False)
                    if self.page_option1_value == "video view+like+comment":
                        video_watch_duration_entry_value = int(video_watch_duration_entry.get().strip() or "8")
                        like_xxpath = "/html/body/div[1]/div/div[1]/div/div[5]/div/div/div[2]/div/div/div/div/div/div/div/div[2]/div[2]/div/div/div/div/div/div/div/div/div/div/div/div/div[13]/div/div/div[4]/div/div/div[1]/div/div[2]/div/div[1]/div[1]/div[1]/div[1]"
                        post_link = get_text_lines()
                        template_like = asset_path("like_reels.png")
                        template_comment = asset_path("comment_reels.png")
                        for pl in post_link:
                            driver.get(pl)
                            time.sleep(video_watch_duration_entry_value)
                            comment_loops = 10 if self.browser_mode_value == "Lightweight" else 15
                            for _ in range(3):    
                                try:
                                    found, info = image_in_viewport(driver, template_like, threshold=0.60)
                                    if found:
                                        ok = click_by_image_no_scroll(driver, template_like, threshold=0.60)
                                        gui_log(f"[Thread {self.thred_index}] Video like done.")
                                        break
                                    randslp(0.100, 0.200)
                                except Exception:
                                    pass
                            for _ in range(3):    
                                try:
                                    found, info = image_in_viewport(driver, template_comment, threshold=0.60)
                                    if found:
                                        ok = click_by_image_no_scroll(driver, template_comment, threshold=0.60)
                                        gui_log(f"[Thread {self.thred_index}] click comment box.")
                                        break
                                    randslp(0.100, 0.200)
                                except Exception:
                                    pass
                            get_comment = text_list_final.pop(0) if text_list_final else "Nice"
                            for _ in range(comment_loops):
                                if stop_event.is_set():
                                    gui_log(f"[Thread {self.thred_index}] Stopped by user during Video View+Like+Comment.")
                                    break
                                try:
                                    driver.execute_script("window.scrollTo(0, window.scrollY + arguments[0])", scroll_size)
                                except Exception:
                                    pass
                                randslp(0.100, 0.300)
                                if check_exists_by_xpath(driver, comment_find_btn_xml):
                                    try:
                                        driver.find_element(By.XPATH, comment_find_btn_xml).click()
                                        randslp(0.300, 0.400)
                                    except Exception:
                                        pass
                                if check_exists_by_xpath(driver, comment_find_btn_xml):
                                    try:
                                        text_area = driver.find_element(By.XPATH, comment_find_btn_xml)
                                        text_area.send_keys(get_comment)
                                        randslp(0.8, 1.2)
                                        text_area.send_keys(Keys.ENTER)
                                        randslp(1.00, 1.50)
                                        gui_log(f"[Thread {self.thred_index}] video view+like+comment done.")
                                        break
                                    except Exception:
                                        pass
                        try:
                            path1 = text_file_entry.get().strip()
                            save_text_list_to_file(text_list_final, path1)
                            gui_log(f"[Thread {self.thred_index}] Remaining comment lines saved back to file.")
                        except Exception as e:
                            gui_log(f"[Thread {self.thred_index}] Error saving remaining comments: {e}")

                    ######################################################
                    if self.page_option1_value == "page comment":
                        like_xxpath = "/html/body/div[1]/div/div[1]/div/div[5]/div/div/div[2]/div/div/div/div/div/div/div/div[2]/div[2]/div/div/div/div/div/div/div/div/div/div/div/div/div[13]/div/div/div[4]/div/div/div[1]/div/div[2]/div/div[1]/div[1]/div[1]/div[1]"
                        post_link = get_text_lines()
                        template_like = asset_path("like.png")
                        for pl in post_link:
                            driver.get(pl)
                            randslp(3, 4)
                            comment_loops = 10 if self.browser_mode_value == "Lightweight" else 15
                            for _ in range(5):
                                driver.execute_script("window.scrollTo(0, window.scrollY + arguments[0])", scroll_size)
                                if check_exists_by_xpath(driver, like_xxpath):
                                    try:
                                        driver.find_element(By.XPATH, like_xxpath).click()
                                        gui_log(f"[Thread {self.thred_index}] give a post like")
                                        randslp(0.5, 1)
                                        found, info = image_in_viewport(driver, template_like, threshold=0.60)
                                        if found:
                                            gui_log(f"[Thread {self.thred_index}] give a post like by template.")
                                            ok = click_by_image_no_scroll(driver, template_like, threshold=0.60)
                                        break
                                    except Exception:
                                        pass
                                randslp(0.30, 0.60)
                            get_comment = text_list_final.pop(0) if text_list_final else "Nice"
                            for _ in range(comment_loops):
                                if stop_event.is_set():
                                    gui_log(f"[Thread {self.thred_index}] Stopped by user during Page Comment.")
                                    break
                                try:
                                    driver.execute_script("window.scrollTo(0, window.scrollY + arguments[0])", scroll_size)
                                except Exception:
                                    pass
                                randslp(1.5, 2.2)
                                if check_exists_by_xpath(driver, comment_find_btn_xml):
                                    try:
                                        driver.find_element(By.XPATH, comment_find_btn_xml).click()
                                        randslp(1.0, 1.4)
                                    except Exception:
                                        pass
                                if check_exists_by_xpath(driver, comment_find_btn_xml):
                                    try:
                                        text_area = driver.find_element(By.XPATH, comment_find_btn_xml)
                                        text_area.send_keys(get_comment)
                                        randslp(0.8, 1.2)
                                        text_area.send_keys(Keys.ENTER)
                                        randslp(2, 4)
                                        gui_log(f"[Thread {self.thred_index}] page comment done.")
                                        break
                                    except Exception:
                                        pass
                        try:
                            path1 = text_file_entry.get().strip()
                            save_text_list_to_file(text_list_final, path1)
                            gui_log(f"[Thread {self.thred_index}] Remaining comment lines saved back to file.")
                        except Exception as e:
                            gui_log(f"[Thread {self.thred_index}] Error saving remaining comments: {e}")
                    ######################################################
                    for p in page_list:
                        driver.get("https://www.facebook.com")
                        randslp(0.8, 2.5)
                        if stop_event.is_set():
                            gui_log(f"[Thread {self.thred_index}] Stop detected before opening page. Quitting Browsers.")
                            return
                        gui_log(f"[Thread {self.thred_index}] Opening page: {p}")
                        try:
                            # Unblock images before opening pages/Stories to ensure UI renders
                            block_images(driver, False)
                            driver.get(p)
                        except Exception:
                            gui_log(f"[Thread {self.thred_index}] Failed to open {p}")
                            continue

                        if self.auto_mode_value == "Page_Like":
                            randslp(1, 3)
                            if check_exists_by_xpath(driver, page_name_xpath):
                                try:
                                    driver.find_element(By.XPATH, page_name_xpath).click()
                                    randslp(1, 2)
                                except Exception:
                                    pass
                            randslp(1, 1.5)
                            like_loops = 3 if self.browser_mode_value == "Lightweight" else 5
                            for _ in range(like_loops):
                                if stop_event.is_set():
                                    gui_log(f"[Thread {self.thred_index}] Stopped by user during Page Like.")
                                    break
                                try:
                                    driver.execute_script("window.scrollTo(0, window.scrollY + arguments[0])", scroll_size)
                                except Exception:
                                    pass
                                randslp(0.8, 1.2)
                                if check_exists_by_xpath(driver, page_like_xpath):
                                    try:
                                        driver.find_element(By.XPATH, page_like_xpath).click()
                                        gui_log(f"[Thread {self.thred_index}] give a page like")
                                        randslp(2, 5)
                                        break
                                    except Exception:
                                        pass
                        if self.page_option1_value == "page text post":
                            randslp(3.0, 5.4)
                            gui_log(f"page text post")
                            if check_exists_by_xpath(driver, page_switch_xpath):
                                try:
                                    driver.find_element(By.XPATH, page_switch_xpath).click()
                                    randslp(5.0, 7.0)
                                except Exception:
                                    pass
                            driver.get("https://www.facebook.com/")
                            randslp(7.2, 8.4)
                            for _ in range(page_visit_number):
                                #template_start =r"C:\\Users\\Buzzin Admin\\Desktop\\1.png"
                                template_start = asset_path("1.png")
                                #template_type = r"C:\\Users\\Buzzin Admin\\Desktop\\whats_on_your_mind.png"
                                template_type = asset_path("whats_on_your_mind.png")
                                #template_next = r"C:\\Users\\Buzzin Admin\\Desktop\\2.png"
                                template_next = asset_path("2.png")

                                for _ in range(5):
                                    found, info = image_in_viewport(driver, template_start, threshold=0.60)
                                    if found:
                                        ok = click_by_image_no_scroll(driver, template_start, threshold=0.60)
                                        break
                                    else:
                                        time.sleep(1)

                                randslp(2.2, 2.4)

                                msg = text_list_final.pop(0) if text_list_final else "Hello!"
                                for _ in range(5):
                                    found, info = image_in_viewport(driver, template_type, threshold=0.60)
                                    if found:
                                        ok = type_text_by_image(driver, template_type, msg, threshold=0.60)
                                        break
                                    else:
                                        time.sleep(1)

                                randslp(1.0, 2.5)
                                if check_exists_by_xpath(driver, color_xpath):
                                    try:
                                        driver.find_element(By.XPATH, color_xpath).click()
                                        randslp(1.0, 2.0)
                                    except Exception:
                                        pass
                                color_list = [color1_xpath, color2_xpath, color3_xpath]
                                random_color = random.choice(color_list)
                                if check_exists_by_xpath(driver, random_color):
                                    try:
                                        driver.find_element(By.XPATH, random_color).click()
                                        randslp(1.0, 2.0)
                                    except Exception:
                                        pass
                                for _ in range(5):
                                    found, info = image_in_viewport(driver, template_next, threshold=0.60)
                                    if found:
                                        ok = click_by_image_no_scroll(driver, template_next, threshold=0.60)
                                        break
                                    else:
                                        time.sleep(1)
                                randslp(1.0, 1.5)
                                for _ in range(5):
                                    randslp(1.0, 1.5)
                                    if check_exists_by_xpath(driver, p_pst_btn_xml):
                                        try:
                                            driver.find_element(By.XPATH, p_pst_btn_xml).click()
                                            randslp(2, 3)
                                            break
                                        except Exception:
                                            pass


                        if self.auto_mode_value == "Story_View":
                            randslp(1.0, 1.5)
                            for _ in range(7):
                                if check_exists_by_xpath(driver, okbtn_xpath):
                                    try:
                                        driver.find_element(By.XPATH, okbtn_xpath).click()
                                        gui_log(f"[Thread {self.thred_index}] Clicked OK button.")
                                    except Exception:
                                        pass
                                if check_exists_by_xpath(driver, okbtn_xpath1):
                                    try:
                                        driver.find_element(By.XPATH, okbtn_xpath1).click()
                                        gui_log(f"[Thread {self.thred_index}] Clicked OK button.")
                                    except Exception:
                                        pass
                                if check_exists_by_xpath(driver, story_btn_xpath):
                                    try:
                                        driver.find_element(By.XPATH, story_btn_xpath).click()
                                        gui_log(f"[Thread {self.thred_index}] Opened Page.")
                                    except Exception:
                                        pass
                                randslp(2.1, 2.5)
                                open_story = False
                                if check_exists_by_xpath(driver, next_btn_xpath):
                                    open_story = True
                                    randslp(1.4, 2.3)
                                    break
                            if open_story:
                                randslp(1.4, 2.3)
                            else:
                                gui_log(f"[Thread {self.thred_index}] No stories found on page.")
                                # Write profile id to a file if no stories found
                                try:
                                    no_story_path = os.path.join(CONFIG_DIR, "story_not_open_profile_list.txt")
                                    with open(no_story_path, "a", encoding="utf-8") as f:
                                        f.write(f"{n_ads_id}\n")
                                except Exception as e:
                                    gui_log(f"[Thread {self.thred_index}] Error writing no-story profile: {e}")
                                continue
                            r1 = 0
                            pv_num = max(int(page_visit_number), 1)
                            page_visit_number_int = max(pv_num + 1, 0)
                            like_num = max(int(Like_Number), 0)

                            for pp in range(page_visit_number_int):
                                if stop_event.is_set():
                                    gui_log(f"[Thread {self.thred_index}] Stop detected during story iteration. Quitting Browsers.")
                                    return
                                if check_exists_by_xpath(driver, next_btn_xpath):
                                    try:
                                        driver.find_element(By.XPATH, next_btn_xpath).click()
                                        time.sleep(5)
                                    except Exception:
                                        pass
                                    if r1 < like_num and check_exists_by_xpath(driver, love_xpath):
                                        try:
                                            selected_reaction_v =selected_reaction
                                            if selected_reaction == "Random Reaction":
                                                reactions = ["Like", "Care", "Wow", "Love", "Haha"]
                                                selected_reaction_v = random.choice(reactions)    
                                            if selected_reaction_v == "Like":
                                                driver.find_element(By.XPATH, like_xpath).click()
                                            elif selected_reaction_v == "Care":
                                                driver.find_element(By.XPATH, care_xpath).click()
                                            elif selected_reaction_v == "Wow":
                                                driver.find_element(By.XPATH, wow_xpath).click()
                                            elif selected_reaction_v == "Love":
                                                driver.find_element(By.XPATH, love_xpath).click()
                                            elif selected_reaction_v == "Haha":
                                                driver.find_element(By.XPATH, haha_xpath).click()
                                            r1 += 1
                                            gui_log(f"[Thread {self.thred_index}] Liked a story.")
                                        except Exception:
                                            pass
                            #for _ in range(200):
                                #time.sleep(5)
                                #if check_exists_by_xpath(driver, next_btn_xpath):
                                    #try:
                                        #driver.find_element(By.XPATH, next_btn_xpath).click()
                                    #except Exception:
                                     #   pass
                                #else:
                                #    break

                    randslp(0.8, 1.2)
                    with stats_lock:
                        success_count["val"] += 1

                except Exception as e:
                    with stats_lock:
                        fail_count["val"] += 1
                        failed_profile_ids.append(str(n_ads_id))
                        fail_reasons[str(n_ads_id)] = str(e)
                    gui_log(f"[Thread {self.thred_index}] Unexpected error for {n_ads_id}: {e}")
                finally:
                    try:
                        if driver:
                            driver.quit()
                    except Exception:
                        pass
                    try:
                        requests.post(close_url, json=keyw, timeout=16)
                    except Exception:
                        pass

            gui_log(f"[Thread {self.thred_index}] Finished.")

    # ----------------- build APP UI -----------------
    # `app` is the page frame handed to us by the dashboard. Naming it `app` keeps
    # every app.after(...) call below working - after() is a widget method, so a
    # frame schedules callbacks on the same event loop a root window would.
    app = parent

    _nav_buttons = {}
    _pages = {}

    def show_page(name):
        for _k, _b in _nav_buttons.items():
            _b.configure(fg_color=("#0FB877" if _k == name else "transparent"),
                         text_color=("#04160E" if _k == name else "#8B97A6"))
        for _f in _pages.values():
            _f.pack_forget()
        _pages[name].pack(fill="both", expand=True)

    # ================= MAIN (page host) =================
    main = ctk.CTkFrame(app, fg_color="transparent")
    main.pack(side="left", fill="both", expand=True)

    # ================= TAB BAR =================
    # The dashboard already owns the sidebar, so this engine's own sections sit on
    # a horizontal bar across the top of the page instead of a second nav column.
    tabbar = ctk.CTkFrame(main, fg_color="#0D1218", corner_radius=10, border_width=1,
                          border_color="#1C2632", height=52)
    tabbar.pack(side="top", fill="x", pady=(0, 12))
    tabbar.pack_propagate(False)
    _tabinner = ctk.CTkFrame(tabbar, fg_color="transparent")
    _tabinner.pack(side="left", padx=8, pady=8)
    for _name, _icon in (("Dashboard", "⌂"), ("Profiles", "▣"), ("Tasks", "⚡"),
                         ("Content", "▤"), ("Assets", "▨"), ("Schedule", "⏱"),
                         ("Settings", "⚙"), ("Help", "?")):
        _b = ctk.CTkButton(_tabinner, text="%s  %s" % (_icon, _name), height=36, width=96,
                           corner_radius=8, fg_color="transparent", hover_color="#161E28",
                           text_color="#8B97A6", font=("Segoe UI", 12),
                           command=lambda n=_name: show_page(n))
        _b.pack(side="left", padx=2)
        _nav_buttons[_name] = _b
    ctk.CTkLabel(tabbar, text="ixBrowser posting engine  ", text_color="#5A6675",
                 font=("Segoe UI", 11)).pack(side="right")

    # Persistent bottom action bar (START / STOP + live progress) — visible on every page,
    # styled like the main AutoTrivo app.
    actionbar = ctk.CTkFrame(main, fg_color="#0D1218", corner_radius=12, border_width=1,
                             border_color="#1C2632", height=68)
    actionbar.pack(side="bottom", fill="x", pady=(14, 0))
    actionbar.pack_propagate(False)
    progress_label = ctk.CTkLabel(actionbar, text="Completed: 0/0     |     Running: 0     |     Failed: 0",
                                  text_color="#8B97A6", font=("Segoe UI", 13))
    progress_label.pack(side="left", padx=20)
    _abtn = ctk.CTkFrame(actionbar, fg_color="transparent")
    _abtn.pack(side="right", padx=16)
    stop_btn = ctk.CTkButton(_abtn, text="STOP", fg_color="#E5534B", hover_color="#B8433C",
                             width=120, height=44, corner_radius=8, text_color="white",
                             font=("Segoe UI", 14, "bold"))
    stop_btn.pack(side="right", padx=(10, 0))
    start_btn = ctk.CTkButton(_abtn, text="START", fg_color="#0FB877", hover_color="#0A8F5C",
                              width=150, height=44, corner_radius=8, text_color="white",
                              font=("Segoe UI", 14, "bold"))
    start_btn.pack(side="right")

    host = ctk.CTkFrame(main, fg_color="transparent")
    host.pack(side="top", fill="both", expand=True)

    def _page(name, scroll=True):
        f = ctk.CTkScrollableFrame(host, fg_color="transparent") if scroll else ctk.CTkFrame(host, fg_color="transparent")
        _pages[name] = f
        return f

    def _title(parent, text, sub=""):
        ctk.CTkLabel(parent, text=text, text_color="#E6EDF3", font=("Segoe UI", 22, "bold")).pack(anchor="w")
        if sub:
            ctk.CTkLabel(parent, text=sub, text_color="#8B97A6", font=("Segoe UI", 12)).pack(anchor="w", pady=(2, 12))
        else:
            ctk.CTkLabel(parent, text="", height=6).pack()

    def _card(parent, title):
        c = ctk.CTkFrame(parent, fg_color="#111820", border_width=1, border_color="#1C2632", corner_radius=12)
        c.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(c, text=title.upper(), text_color="#6ee7b7", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=16, pady=(12, 2))
        inner = ctk.CTkFrame(c, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=(4, 14))
        return inner

    def _field(parent, label, default=""):
        r = ctk.CTkFrame(parent, fg_color="transparent")
        r.pack(fill="x", pady=5)
        ctk.CTkLabel(r, text=label, text_color="#8B97A6", font=("Segoe UI", 12), width=200, anchor="w").pack(side="left")
        e = ctk.CTkEntry(r, height=34)
        e.pack(side="left", fill="x", expand=True)
        if default:
            e.insert(0, default)
        return e

    def _radio_group(parent, title, var, options):
        b = ctk.CTkFrame(parent, fg_color="#0C1218", corner_radius=8)
        b.pack(side="left", fill="both", expand=True, padx=4, pady=4)
        ctk.CTkLabel(b, text=title, text_color="#8B97A6", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=12, pady=(8, 2))
        for _t, _v in options:
            ctk.CTkRadioButton(b, text=_t, variable=var, value=_v, font=("Segoe UI", 11)).pack(anchor="w", padx=14, pady=3)
        ctk.CTkLabel(b, text="", height=4).pack()
        return b

    # ============ PAGE: Dashboard ============
    pg = _page("Dashboard", scroll=False)
    _title(pg, "Dashboard", "Run the posting engine across your ixBrowser profiles.  Press START below.")

    stats = ctk.CTkFrame(pg, fg_color="transparent")
    stats.pack(fill="x", pady=(0, 12))
    stats.grid_columnconfigure((0, 1, 2), weight=1)

    def _tile(col, label, color):
        c = ctk.CTkFrame(stats, fg_color="#111820", border_width=1, border_color="#1C2632", corner_radius=12)
        c.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 10, 0))
        v = ctk.CTkLabel(c, text="0", text_color=color, font=("Segoe UI", 30, "bold"))
        v.pack(anchor="w", padx=20, pady=(16, 0))
        ctk.CTkLabel(c, text=label, text_color="#8B97A6", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=20, pady=(0, 16))
        return v
    stat_done = _tile(0, "COMPLETED", "#00E08A")
    stat_run = _tile(1, "RUNNING", "#3B9EFF")
    stat_fail = _tile(2, "FAILED", "#E5534B")

    logcard = ctk.CTkFrame(pg, fg_color="#111820", border_width=1, border_color="#1C2632", corner_radius=12)
    logcard.pack(fill="both", expand=True)
    _lh = ctk.CTkFrame(logcard, fg_color="transparent")
    _lh.pack(fill="x", padx=16, pady=(12, 4))
    ctk.CTkLabel(_lh, text="ACTIVITY LOG", text_color="#6ee7b7", font=("Segoe UI", 11, "bold")).pack(side="left")
    ctk.CTkLabel(_lh, text="live", text_color="#5A6675", font=("Segoe UI", 10)).pack(side="right")
    log_box = ctk.CTkTextbox(logcard, state="disabled", fg_color="#0C1218", border_width=0, font=("Consolas", 12))
    log_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))
    try:
        log_box.configure(state="normal")
        log_box.insert("end", "Ready.  Set your ixBrowser port in Settings, add Profiles, choose a Task, then press START.\n")
        log_box.configure(state="disabled")
    except Exception:
        pass

    # ============ PAGE: Profiles ============
    pg = _page("Profiles")
    _title(pg, "Profiles & Browser", "Which ixBrowser profiles to run and how.")
    c1 = _card(pg, "Profiles & Browser")
    max_Browser_entry = _field(c1, "Browser Number", "1")
    profile_id_list_entry = _field(c1, "Profile ID List (space separated)")
    tabs_count_entry = _field(c1, "Tabs to open", "5")
    _rm = ctk.CTkFrame(c1, fg_color="transparent")
    _rm.pack(fill="x", pady=5)
    ctk.CTkLabel(_rm, text="Browser Mode", text_color="#8B97A6", font=("Segoe UI", 12), width=200, anchor="w").pack(side="left")
    browser_mode_var = tk.StringVar(value="Normal")
    browser_mode_menu = ctk.CTkOptionMenu(_rm, variable=browser_mode_var, values=["Normal", "Lightweight"])
    browser_mode_menu.pack(side="left", fill="x", expand=True)
    browse_switch_var = tk.BooleanVar(value=True)

    def on_browse_switch():
        if browse_switch_var.get():
            browse_enabled_event.set()
            gui_log("Homefeed browsing ENABLED.")
        else:
            browse_enabled_event.clear()
            gui_log("Homefeed browsing DISABLED.")
    ctk.CTkSwitch(c1, text="Homefeed navigation + random browsing", variable=browse_switch_var, command=on_browse_switch).pack(anchor="w", pady=(8, 0))

    # ============ PAGE: Tasks ============
    pg = _page("Tasks")
    _title(pg, "Tasks", "Choose what the engine does on each profile.")
    c2 = _card(pg, "Task")
    grpA = ctk.CTkFrame(c2, fg_color="transparent")
    grpA.pack(fill="x")
    radio_var = tk.StringVar(value="0")
    radio_var1 = tk.StringVar(value="0")
    radio_var2 = tk.StringVar(value="0")
    _radio_group(grpA, "Mode", radio_var, [("Story View", "Story_View"), ("Page Like", "Page_Like")])
    _radio_group(grpA, "Friends & ID Post", radio_var1, [("Accept Fnd Req", "frnd req"), ("Post Text", "pst text")])
    _radio_group(grpA, "Other Actions", radio_var2, [("Upload Photo Story", "upload photo story"), ("Upload Text Story", "upload text story")])
    grpB = ctk.CTkFrame(c2, fg_color="transparent")
    grpB.pack(fill="x", pady=(4, 0))
    radio_var3 = tk.StringVar(value="0")
    radio_var4 = tk.StringVar(value="0")
    _radio_group(grpB, "Page option 1", radio_var3, [("Video view+like+comment", "video view+like+comment"), ("Post like+comment", "page comment"), ("Page Text Post", "page text post")])
    _radio_group(grpB, "Page option 2", radio_var4, [("Post Video", "post video")])
    _rr = ctk.CTkFrame(c2, fg_color="transparent")
    _rr.pack(fill="x", pady=(8, 0))
    ctk.CTkLabel(_rr, text="Story Reaction Type", text_color="#8B97A6", font=("Segoe UI", 12), width=200, anchor="w").pack(side="left")
    reaction_var = tk.StringVar(value="Random Reaction")
    reaction_menu = ctk.CTkOptionMenu(_rr, variable=reaction_var, values=["Random Reaction", "Like", "Care", "Love", "Wow", "Haha"])
    reaction_menu.pack(side="left", fill="x", expand=True)
    Like_Number_entry = _field(c2, "Reaction Number", "1")

    # ============ PAGE: Content ============
    pg = _page("Content")
    _title(pg, "Content", "Map each page's content folder and set timing.")

    cmap = _card(pg, "Content Mapping")
    _cr = ctk.CTkFrame(cmap, fg_color="transparent")
    _cr.pack(fill="x", pady=5)
    ctk.CTkLabel(_cr, text="Content Root Folder", text_color="#8B97A6", font=("Segoe UI", 12), width=200, anchor="w").pack(side="left")
    content_root_entry = ctk.CTkEntry(_cr, height=34)
    content_root_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
    content_root_entry.insert(0, _load_config_dict().get("content_root", ""))

    def _browse_root():
        try:
            d = filedialog.askdirectory(title="Select the content root folder")
            if d:
                content_root_entry.delete(0, "end")
                content_root_entry.insert(0, d)
                _save_config_updates({"content_root": d})
        except Exception:
            pass
    ctk.CTkButton(_cr, text="Browse", width=72, command=_browse_root).pack(side="left")
    ctk.CTkLabel(cmap, justify="left", text_color="#5A6675", font=("Segoe UI", 10),
                 text=("Each subfolder named by Profile ID is auto-posted to that profile.\n"
                       "Example:  <root>\\123456\\  →  profile 123456.   (Optional: a mapping file below.)")
                 ).pack(anchor="w", pady=(4, 0))

    c3 = _card(pg, "Content & Timing")
    site_link_entry = _field(c3, "Page List (space separated)")
    _tf = ctk.CTkFrame(c3, fg_color="transparent")
    _tf.pack(fill="x", pady=5)
    ctk.CTkLabel(_tf, text="Text File Path", text_color="#8B97A6", font=("Segoe UI", 12), width=200, anchor="w").pack(side="left")
    text_file_entry = ctk.CTkEntry(_tf, height=34)
    text_file_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

    def browse_text_file():
        try:
            path = filedialog.askopenfilename(title="Select text list file", filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
            if path:
                text_file_entry.delete(0, "end")
                text_file_entry.insert(0, path)
        except Exception:
            pass
    ctk.CTkButton(_tf, text="Browse", width=72, command=browse_text_file).pack(side="left")
    _tp = ctk.CTkFrame(c3, fg_color="transparent")
    _tp.pack(fill="x", pady=5)
    ctk.CTkLabel(_tp, text="Post Link", text_color="#8B97A6", font=("Segoe UI", 12), width=200, anchor="w").pack(side="left")
    text_path_entry1 = ctk.CTkEntry(_tp, height=34)
    text_path_entry1.pack(side="left", fill="x", expand=True, padx=(0, 6))

    def browse_text_path():
        try:
            path = filedialog.askopenfilename(title="Select text file", filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
            if path:
                text_path_entry1.delete(0, "end")
                text_path_entry1.insert(0, path)
        except Exception:
            pass
    ctk.CTkButton(_tp, text="Browse", width=72, command=browse_text_path).pack(side="left")

    def get_text_lines():
        path = text_path_entry1.get().strip()
        if not path or not os.path.exists(path):
            show_info("Error", "Please select a valid text file.", icon="warning")
            return []
        try:
            with open(path, "r", encoding="utf-8") as f:
                return [line.strip() for line in f.readlines() if line.strip()]
        except Exception as e:
            show_info("Error", f"Failed to read file: {e}", icon="warning")
            return []
    video_watch_duration_entry = _field(c3, "Video Watch Duration (sec)")
    scroll_size_entry = _field(c3, "Every Scroll Size", "120")
    page_visit_number_entry = _field(c3, "Loop Number", "1")

    # ============ PAGE: Assets ============
    pg = _page("Assets")
    _title(pg, "Reference Images",
           "Screenshots the engine matches to find buttons Facebook gives no stable name.")

    ac = _card(pg, "Templates")
    ctk.CTkLabel(ac, justify="left", text_color="#8B97A6", font=("Segoe UI", 11), wraplength=820,
                 text=("Crop each control tightly from a profile running at the same zoom as your "
                       "automation, and save it as a PNG. Import replaces the built-in copy; your "
                       "files are kept with your settings and survive an update.")
                 ).pack(anchor="w", pady=(0, 10))

    _rows = {}

    def _import_asset(name):
        try:
            src = filedialog.askopenfilename(title="Choose the image for %s" % name,
                                             filetypes=[("PNG image", "*.png"),
                                                        ("Image files", "*.png *.jpg *.jpeg *.bmp"),
                                                        ("All files", "*.*")])
        except Exception:
            return
        if not src:
            return
        try:
            shutil.copyfile(src, os.path.join(asset_dir(), name))
            gui_log("Reference image imported: %s" % name)
        except Exception as exc:
            gui_log("Could not import %s: %s" % (name, exc))
            show_info("Import failed", "Could not copy that file:\n%s" % exc, icon="warning")
            return
        _refresh_assets()

    def _refresh_assets():
        for name, _d, present, _p in asset_status():
            dot, label = _rows.get(name, (None, None))
            if dot is None:
                continue
            dot.configure(text_color="#00E08A" if present else "#E5534B")
            label.configure(text=("found" if present else "missing"),
                            text_color="#5A6675" if present else "#E5534B")

    for _name, _desc, _present, _path in asset_status():
        row = ctk.CTkFrame(ac, fg_color="#0C1218", corner_radius=8)
        row.pack(fill="x", pady=3)
        _dot = ctk.CTkLabel(row, text="●", width=22, font=("Segoe UI", 14))
        _dot.pack(side="left", padx=(12, 4), pady=8)
        _txt = ctk.CTkFrame(row, fg_color="transparent")
        _txt.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(_txt, text=_name, text_color="#E6EDF3", font=("Consolas", 12),
                     anchor="w").pack(fill="x")
        ctk.CTkLabel(_txt, text=_desc, text_color="#8B97A6", font=("Segoe UI", 11),
                     anchor="w").pack(fill="x")
        _state = ctk.CTkLabel(row, text="", width=64, font=("Segoe UI", 11))
        _state.pack(side="left", padx=8)
        ctk.CTkButton(row, text="Import", width=78, height=30,
                      command=lambda n=_name: _import_asset(n)).pack(side="right", padx=12)
        _rows[_name] = (_dot, _state)

    _bar = ctk.CTkFrame(ac, fg_color="transparent")
    _bar.pack(fill="x", pady=(10, 0))
    ctk.CTkButton(_bar, text="Re-check", width=96, height=32,
                  command=lambda: _refresh_assets()).pack(side="left")
    ctk.CTkButton(_bar, text="Open folder", width=110, height=32, fg_color="#161E28",
                  hover_color="#1C2632", text_color="#8B97A6",
                  command=lambda: _open_asset_folder()).pack(side="left", padx=8)

    def _open_asset_folder():
        path = asset_dir()
        try:
            if platform.system() == "Windows":
                os.startfile(path)
            elif platform.system() == "Darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as exc:
            gui_log("Could not open %s: %s" % (path, exc))

    ctk.CTkLabel(ac, text="Tasks that need none of these: Story View, Page Like, Accept Friend Requests.",
                 text_color="#5A6675", font=("Segoe UI", 11)).pack(anchor="w", pady=(10, 0))

    _refresh_assets()

    # ============ PAGE: Schedule ============
    pg = _page("Schedule")
    _title(pg, "Schedule & Automation", "Run automatically — no need to press START.")
    _scfg = _load_config_dict()
    auto_start_var = tk.BooleanVar(value=bool(_scfg.get("auto_start", False)))
    schedule_var = tk.BooleanVar(value=bool(_scfg.get("schedule_enabled", False)))
    startup_var = tk.BooleanVar(value=bool(_scfg.get("start_with_windows", False)))

    sc = _card(pg, "Automation")

    def _save_auto():
        _save_config_updates({"auto_start": bool(auto_start_var.get())})
        gui_log("Auto-start on open: %s" % ("ON" if auto_start_var.get() else "OFF"))
    ctk.CTkSwitch(sc, text="Auto-start posting when the app opens", variable=auto_start_var, command=_save_auto).pack(anchor="w", pady=8)
    ctk.CTkLabel(sc, text="When on, a run begins a few seconds after the app opens — no click needed.",
                 text_color="#5A6675", font=("Segoe UI", 10)).pack(anchor="w", padx=(38, 0), pady=(0, 6))

    ctk.CTkFrame(sc, height=1, fg_color="#1C2632").pack(fill="x", pady=8)

    def _save_sched():
        try:
            _mins = int(schedule_interval_entry.get().strip() or 60)
        except Exception:
            _mins = 60
        _save_config_updates({"schedule_enabled": bool(schedule_var.get()), "schedule_interval_min": _mins})
        gui_log("Schedule: %s, every %d min" % ("ON" if schedule_var.get() else "OFF", _mins))
    ctk.CTkSwitch(sc, text="Repeat on a schedule", variable=schedule_var, command=_save_sched).pack(anchor="w", pady=8)
    _ir = ctk.CTkFrame(sc, fg_color="transparent")
    _ir.pack(fill="x", pady=(0, 6), padx=(38, 0))
    ctk.CTkLabel(_ir, text="Run every (minutes)", text_color="#8B97A6", font=("Segoe UI", 12), width=160, anchor="w").pack(side="left")
    schedule_interval_entry = ctk.CTkEntry(_ir, width=110, height=34)
    schedule_interval_entry.pack(side="left", padx=(0, 8))
    schedule_interval_entry.insert(0, str(_scfg.get("schedule_interval_min", 60)))
    ctk.CTkButton(_ir, text="Save", width=72, command=_save_sched).pack(side="left")

    ctk.CTkFrame(sc, height=1, fg_color="#1C2632").pack(fill="x", pady=8)

    def _apply_startup():
        try:
            _set_windows_startup(bool(startup_var.get()))
            _save_config_updates({"start_with_windows": bool(startup_var.get())})
            gui_log("Start with Windows: %s" % ("ON" if startup_var.get() else "OFF"))
        except Exception as _e:
            gui_log("Startup setting failed: %s" % _e)
            show_info("Error", "Could not update Windows startup: %s" % _e, icon="warning")
    ctk.CTkSwitch(sc, text="Start automatically when Windows starts", variable=startup_var, command=_apply_startup).pack(anchor="w", pady=8)
    ctk.CTkLabel(sc, text="Combine all three:  PC boots → app opens → posting starts, fully hands-free.",
                 text_color="#00E08A", font=("Segoe UI", 11)).pack(anchor="w", padx=(38, 0), pady=(0, 4))

    # ============ PAGE: Settings ============
    pg = _page("Settings")
    _title(pg, "Settings", "Connect the tool to ixBrowser.")
    c4 = _card(pg, "ixBrowser")
    _ixr = ctk.CTkFrame(c4, fg_color="transparent")
    _ixr.pack(fill="x", pady=5)
    ctk.CTkLabel(_ixr, text="Local API Port", text_color="#8B97A6", font=("Segoe UI", 12), width=200, anchor="w").pack(side="left")
    ix_port_entry = ctk.CTkEntry(_ixr, height=34)
    ix_port_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
    ix_port_entry.insert(0, str(get_ix_port()))

    def _save_ix_port():
        try:
            _save_config_updates({"ix_api_port": int(ix_port_entry.get().strip() or 53200)})
            gui_log("ixBrowser API port saved: %s" % ix_port_entry.get().strip())
            show_info("Saved", "ixBrowser API port updated.", icon="info")
        except Exception:
            show_info("Error", "Port must be a number.", icon="warning")
    ctk.CTkButton(_ixr, text="Save", width=72, command=_save_ix_port).pack(side="left")
    ctk.CTkLabel(c4, text="Match this to the port set in ixBrowser (default 53200). After buying the ixBrowser\nbusiness plan, set the port there and enter the same value here.",
                 text_color="#5A6675", font=("Segoe UI", 10), justify="left").pack(anchor="w", pady=(6, 0))

    # ============ PAGE: Help ============
    pg = _page("Help")
    _title(pg, "Help", "How AutoTrivo Social works.")
    hc = _card(pg, "Getting started")
    ctk.CTkLabel(hc, justify="left", text_color="#8B97A6", font=("Segoe UI", 12), wraplength=760,
                 text=(
                     "1.  Open ixBrowser and create one profile per page/account, logged in.\n"
                     "2.  Settings -> set the ixBrowser Local API Port (default 53200).\n"
                     "3.  Profiles -> enter the Profile IDs to run and how many browsers.\n"
                     "4.  Tasks -> choose what to do (story / post / comment / like).\n"
                     "5.  Content -> point to your page list, content files and timing.\n"
                     "6.  Dashboard -> press Start. Watch the Activity Log.\n\n"
                     "Each PC runs ~100 profiles; run several PCs (your plan's Max PCs) to cover more."
                 )).pack(anchor="w", padx=4, pady=4)

    show_page("Dashboard")

    # Variables accessible to threads and callbacks
    threads = []
    ads_ids = []
    total_to_process = {"val": 0}

    # ---- config helpers ----
    def save_config():
        try:
            cfg = {
                "browser_number": max_Browser_entry.get(),
                "scroll_size": scroll_size_entry.get(),
                "reaction_number": Like_Number_entry.get(),
                "page_list": site_link_entry.get(),
                "story_visit_number": page_visit_number_entry.get(),
                "profile_id_list": profile_id_list_entry.get(),
                "browser_mode": browser_mode_var.get(),
                "text_file_path": text_file_entry.get(),
                "enable_home_browse": bool(browse_switch_var.get()),
                "task_mode": radio_var.get(),
                "friends_mode": radio_var1.get(),
                "other_mode": radio_var2.get(),
                "page_opt1": radio_var3.get(),
                "page_opt2": radio_var4.get(),
                "reaction_type": reaction_var.get(),
                "tabs_to_open": tabs_count_entry.get(),
                "video_watch": video_watch_duration_entry.get(),
                "post_link": text_path_entry1.get(),
            }
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
        except Exception:
            pass

    def load_config():
        try:
            if not os.path.exists(CONFIG_PATH):
                return
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            def set_entry(entry, val):
                try:
                    entry.delete(0, "end")
                    entry.insert(0, str(val))
                except Exception:
                    pass
            if "browser_number" in cfg: set_entry(max_Browser_entry, cfg["browser_number"])
            if "scroll_size" in cfg: set_entry(scroll_size_entry, cfg["scroll_size"])
            if "reaction_number" in cfg: set_entry(Like_Number_entry, cfg["reaction_number"])
            if "page_list" in cfg: set_entry(site_link_entry, cfg["page_list"])
            if "story_visit_number" in cfg: set_entry(page_visit_number_entry, cfg["story_visit_number"])
            if "profile_id_list" in cfg: set_entry(profile_id_list_entry, cfg["profile_id_list"])
            if "text_file_path" in cfg: set_entry(text_file_entry, cfg["text_file_path"])
            if "enable_home_browse" in cfg:
                try:
                    browse_switch_var.set(bool(cfg["enable_home_browse"]))
                    if browse_switch_var.get():
                        browse_enabled_event.set()
                    else:
                        browse_enabled_event.clear()
                except Exception:
                    pass
            if cfg.get("browser_mode") in ["Normal", "Lightweight"]:
                browser_mode_var.set(cfg["browser_mode"])
            if "tabs_to_open" in cfg: set_entry(tabs_count_entry, cfg["tabs_to_open"])
            if "video_watch" in cfg: set_entry(video_watch_duration_entry, cfg["video_watch"])
            if "post_link" in cfg: set_entry(text_path_entry1, cfg["post_link"])
            try:
                if cfg.get("task_mode"): radio_var.set(cfg["task_mode"])
                if cfg.get("friends_mode"): radio_var1.set(cfg["friends_mode"])
                if cfg.get("other_mode"): radio_var2.set(cfg["other_mode"])
                if cfg.get("page_opt1"): radio_var3.set(cfg["page_opt1"])
                if cfg.get("page_opt2"): radio_var4.set(cfg["page_opt2"])
                if cfg.get("reaction_type"): reaction_var.set(cfg["reaction_type"])
            except Exception:
                pass
        except Exception:
            pass

    load_config()

    # Numeric parsing helpers & validation
    def parse_int(entry, default, min_val=0, max_val=1000000):
        try:
            v = int(str(entry.get()).strip())
            return max(min(v, max_val), min_val)
        except Exception:
            return default

    def clicked():
        nonlocal ads_ids
        global req_conf_value, other_mode_value, auto_mode_value, page_option1_value, selected_reaction
        selected_reaction = reaction_var.get()
        # Read modes
        req_conf_value = radio_var1.get()
        other_mode_value = radio_var2.get()
        auto_mode_value = radio_var.get()
        page_option1_value = radio_var3.get()
        page_option2_value = radio_var4.get()

        # Validate numerics
        max_Browser = parse_int(max_Browser_entry, 1, 1, 1000)
        global scroll_size, Like_Number, page_list, page_visit_number, profile_id_list, text_list_final, tabs_to_open, photo_folder_map
        scroll_size = parse_int(scroll_size_entry, 120, 10, 4000)
        Like_Number = parse_int(Like_Number_entry, 1, 0, 100)
        page_visit_number = parse_int(page_visit_number_entry, 1, 1, 10000)
        tabs_to_open = parse_int(tabs_count_entry, 0, 0, 100)

        site_link = site_link_entry.get().strip()
        page_list = [item for item in site_link.split()] if site_link else []
        profile_id_list = profile_id_list_entry.get().strip()
        ads_ids = [item for item in profile_id_list.split()] if profile_id_list else []
        total_to_process["val"] = len(ads_ids)

        # Load text list from chosen file (or fallback)
        TEXTS_DEFAULT_PATH = os.path.join(CONFIG_DIR, "texts.txt")  # fallback if no file chosen
        text_file_path = text_file_entry.get().strip() or TEXTS_DEFAULT_PATH
        photo_folder_map = read_photo_folder_map(text_file_path) if text_file_path else {}
        # Auto-map from the Content Root: <root>/<profile_id>/ folders (no mapping file needed)
        try:
            _root = content_root_entry.get().strip()
            if _root and os.path.isdir(_root):
                _save_config_updates({"content_root": _root})
                for _pid in ads_ids:
                    try:
                        _pf = os.path.join(_root, str(_pid))
                        if os.path.isdir(_pf) and int(_pid) not in photo_folder_map:
                            photo_folder_map[int(_pid)] = _pf
                    except Exception:
                        pass
        except Exception:
            pass
        text_list_final = read_text_list_from_file(text_file_path)

        # ---- validate the run before opening a single browser ----------------
        # Order matters: report the missing *setting* the operator is most likely
        # to have skipped, rather than a downstream symptom of it.

        if total_to_process["val"] == 0:
            show_info("Input error", "Please enter at least one Profile ID.", icon="warning")
            return

        # Every radio group starts on "0", meaning nothing chosen. Without this
        # check START would open every profile and then do nothing at all, which
        # reads as a hang rather than as a missing setting.
        chosen = set(v for v in (auto_mode_value, req_conf_value, other_mode_value,
                                 page_option1_value, page_option2_value) if v and v != "0")
        if not chosen:
            show_info("No task selected",
                      "Pick at least one action on the Tasks page before starting.",
                      icon="warning")
            return

        # Collect every unmet prerequisite and report them together. Checking
        # them one at a time bounced the operator back for each in turn.
        problems = []

        if chosen & {"Page_Like", "video view+like+comment", "page comment",
                     "page text post", "post video"} and not page_list:
            problems.append("Page List (Content page) - that task works through your pages.")

        if chosen & {"upload photo story", "post video"} and not photo_folder_map:
            problems.append("Content Root Folder (Content page) - no folder is mapped to any of these profile IDs. Give each profile a subfolder named after its ID.")

        if chosen & {"pst text", "page text post", "page comment",
                     "upload text story", "video view+like+comment"} and not text_list_final:
            problems.append("Text File Path (Content page) - that task posts text, but no lines were found in %s" % text_file_path)

        # Some Facebook controls are found by matching a reference screenshot.
        # Checking up front beats discovering it on the first profile, halfway
        # into a run, once per thread.
        _missing = missing_assets_for(chosen)
        if _missing:
            problems.append("Reference images (Assets page) - missing: %s"
                            % ", ".join(_missing))

        if problems:
            show_info("Cannot start yet",
                      "Set these up first:\n\n"
                      + ("\n\n").join("  - " + p for p in problems),
                      icon="warning")
            return
        with stats_lock:
            attempted_count["val"] = 0
            success_count["val"] = 0
            fail_count["val"] = 0
            failed_profile_ids.clear()
            fail_reasons.clear()

        stop_event.clear()
        gui_log("Starting automation...")
        save_config()
        try:
            start_btn.configure(state="disabled")
        except Exception:
            pass

        thread_counter = 0

        def manage_threads():
            nonlocal thread_counter
            while not stop_event.is_set():
                alive_threads = [t for t in threads if t.is_alive()]
                threads[:] = alive_threads

                with list_lock:
                    have_work = len(ads_ids) > 0
                while len(threads) < max_Browser and have_work and not stop_event.is_set():
                    t = ScrapeThread(thread_counter, auto_mode_value, other_mode_value, browser_mode_var.get(), browse_enabled_event, page_option1_value, page_option2_value)
                    thread_counter += 1
                    t.daemon = True
                    randslp(0.8, 1.8)
                    t.start()
                    threads.append(t)
                    randslp(0.8, 1.8)
                    with list_lock:
                        have_work = len(ads_ids) > 0

                def update_progress():
                    try:
                        with stats_lock:
                            completed = success_count["val"] + fail_count["val"]
                            failed = fail_count["val"]
                            running = len(threads)
                            total = total_to_process["val"]
                        progress_label.configure(text=f"Completed: {completed}/{total}     |     Running: {running}     |     Failed: {failed}")
                        try:
                            stat_done.configure(text=str(completed))
                            stat_run.configure(text=str(running))
                            stat_fail.configure(text=str(failed))
                        except Exception:
                            pass
                    except Exception:
                        pass
                try:
                    app.after(0, update_progress)
                except Exception:
                    pass

                with list_lock:
                    no_work_left = (len(ads_ids) == 0)
                if no_work_left and not threads:
                    gui_log("Automation completed.")

                    def finish_and_summary():
                        failed_path = os.path.join(CONFIG_DIR, "failed_profiles.txt")
                        reasons_path = os.path.join(CONFIG_DIR, "fail_reasons.txt")
                        try:
                            with open(failed_path, "w", encoding="utf-8") as f:
                                f.write(" ".join(str(pid) for pid in failed_profile_ids))
                            with open(reasons_path, "w", encoding="utf-8") as f:
                                for pid in failed_profile_ids:
                                    f.write(f"{pid}: {fail_reasons.get(pid, 'unknown')}\n")
                        except Exception:
                            pass
                        try:
                            with stats_lock:
                                attempted = attempted_count['val']
                                succeeded = success_count['val']
                                failed = fail_count['val']
                                total = total_to_process["val"]
                            show_info(
                                "Run Summary",
                                f"Automation finished.\n\nTotal: {total}\nSucceeded: {succeeded}\nFailed: {failed}\n\nFailed profile list saved to:\n{failed_path}\nReasons:\n{reasons_path}",
                                icon="check"
                            )
                        except Exception:
                            pass
                        try:
                            start_btn.configure(state="normal")
                        except Exception:
                            pass
                    try:
                        app.after(0, finish_and_summary)
                    except Exception:
                        pass
                    break

                time.sleep(0.8)

        manager = threading.Thread(target=manage_threads, daemon=True)
        manager.start()

    def stop_clicked():
        gui_log("Stop requested. Attempting graceful close of profiles…")
        stop_event.set()
        try:
            requests.post(ix_api("profile-close-all"), timeout=16)
        except Exception as e:
            gui_log(f"Error calling profile-close-all: {e}")

        # WARNING: global Chrome kill may close unrelated sessions. Keep as fallback.
        try:
            if platform.system() == "Windows":
                subprocess.call(["taskkill", "/F", "/IM", "chrome.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                subprocess.call(["pkill", "-f", "chrome"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            gui_log("Force-kill of Chrome processes executed.")
        except Exception as e:
            gui_log(f"Error force-killing Chrome: {e}")

        try:
            start_btn.configure(state="normal")
        except Exception:
            pass

    start_btn.configure(command=clicked)
    stop_btn.configure(command=stop_clicked)

    # ---- Automation: auto-start on open + repeating schedule ----
    def _engine_idle():
        try:
            return not any(t.is_alive() for t in threads)
        except Exception:
            return True

    def _schedule_tick():
        # Logging out tears this page down while the timer is still pending, so
        # bail out rather than let Tk report a dead callback.
        try:
            if not app.winfo_exists():
                return
        except Exception:
            return
        try:
            if _load_config_dict().get("schedule_enabled") and _engine_idle():
                gui_log("Scheduled run starting...")
                clicked()
        except Exception:
            pass
        try:
            _mins = int(_load_config_dict().get("schedule_interval_min", 60))
        except Exception:
            _mins = 60
        app.after(max(1, _mins) * 60 * 1000, _schedule_tick)

    try:
        _m0 = int(_load_config_dict().get("schedule_interval_min", 60))
    except Exception:
        _m0 = 60
    app.after(max(1, _m0) * 60 * 1000, _schedule_tick)

    def _auto_start_tick():
        try:
            if not app.winfo_exists():
                return
        except Exception:
            return
        clicked()

    if _load_config_dict().get("auto_start"):
        gui_log("Auto-start enabled — beginning shortly...")
        app.after(3500, _auto_start_tick)

    # Handles for the host window: it needs to know whether browser threads are
    # still running before it closes, and to stop them cleanly if they are.
    app.autotrivo_stop = stop_clicked
    app.autotrivo_idle = _engine_idle

    return app


def create_main_gui():
    """Standalone mode: wrap the embedded page in a window of its own.

    Kept so fbengine.py still runs on its own for debugging. The shipped app
    reaches the same UI through the dashboard's FB Engine page.
    """
    ctk.set_appearance_mode("dark")
    try:
        if os.path.isfile(_THEME_PATH):
            ctk.set_default_color_theme(_THEME_PATH)
    except Exception:
        pass

    win = ctk.CTk()
    win.title("AutoTrivo Social - ixBrowser Engine")
    win.geometry("1200x850")
    win.minsize(1080, 720)
    win.configure(fg_color="#0A0E13")

    page = ctk.CTkFrame(win, fg_color="transparent")
    page.pack(fill="both", expand=True, padx=18, pady=16)
    build(page)
    return win

# ----------------- main execution -----------------

def autotrivo_login_gate():
    """Sign in with an AutoTrivo account and require an active AutoTrivo Social
    (Tool #2) subscription. Returns True only when the license is active."""
    # Re-use a saved session if its subscription is still active.
    session = auth.load_session(CONFIG_DIR)
    if session and auth.verify(session):
        return True

    result = {"ok": False}
    win = ctk.CTk()
    win.title("AutoTrivo Social - Sign in")
    win.geometry("420x480")
    win.resizable(False, False)
    win.update_idletasks()
    try:
        win.eval('tk::PlaceWindow %s center' % win.winfo_toplevel())
    except Exception:
        pass

    ctk.CTkLabel(win, text="AutoTrivo Social", font=("Segoe UI", 22, "bold")).pack(pady=(30, 2))
    ctk.CTkLabel(win, text="Sign in with your AutoTrivo account",
                 text_color="#8B97A6").pack(pady=(0, 22))

    ctk.CTkLabel(win, text="EMAIL", anchor="w", text_color="#5A6675").pack(fill="x", padx=44)
    email = ctk.CTkEntry(win, height=40, placeholder_text="you@example.com")
    email.pack(fill="x", padx=44, pady=(4, 12))

    ctk.CTkLabel(win, text="PASSWORD", anchor="w", text_color="#5A6675").pack(fill="x", padx=44)
    pwd = ctk.CTkEntry(win, height=40, show="•", placeholder_text="Your password")
    pwd.pack(fill="x", padx=44, pady=(4, 16))

    status = ctk.CTkLabel(win, text="", text_color="#E5534B", wraplength=320, justify="center")
    status.pack(pady=(2, 6))

    btn = ctk.CTkButton(win, text="Sign In", height=42)
    btn.pack(fill="x", padx=44, pady=(4, 8))

    ctk.CTkLabel(win, text="Need a plan? Buy AutoTrivo Social at autotrivo.com",
                 text_color="#5A6675", wraplength=320).pack(side="bottom", pady=(0, 20))

    try:
        if session and session.get("email"):
            email.insert(0, session["email"])
    except Exception:
        pass

    def do_login():
        e, p = email.get().strip(), pwd.get()
        if not e or not p:
            status.configure(text="Enter your email and password.", text_color="#D9A441")
            return
        btn.configure(state="disabled", text="Signing in...")
        status.configure(text="Verifying your account and license...", text_color="#8B97A6")

        def work():
            try:
                sess, _lic = auth.login(e, p)
                auth.save_session(CONFIG_DIR, sess)
                result["ok"] = True
                win.after(0, win.destroy)
            except Exception as exc:
                msg = str(exc)
                win.after(0, lambda: (btn.configure(state="normal", text="Sign In"),
                                      status.configure(text=msg, text_color="#E5534B")))

        threading.Thread(target=work, daemon=True).start()

    btn.configure(command=do_login)
    pwd.bind("<Return>", lambda _e: do_login())
    win.after(150, email.focus_set)
    win.mainloop()
    return result["ok"]


def main_app():
    app = create_main_gui()
    app.mainloop()

if __name__ == "__main__":
    set_config_dir(_DEFAULT_CONFIG_DIR)
    if autotrivo_login_gate():
        main_app()
    else:
        print("Sign-in cancelled or no active AutoTrivo Social plan. Exiting.")
