"""AutoTrivo Social - Control Center dashboard."""

import datetime
import json
import os
import queue
import subprocess
import threading
import tkinter as tk
import webbrowser

import customtkinter as ctk
from tkinter import filedialog, messagebox

from . import config, content, log, platform_auth as auth, theme as T
from .engine import Engine
from .state import State

LEVEL_COLORS = {
    "ERROR": T.RED,
    "CRITICAL": T.RED,
    "WARNING": T.AMBER,
}

NAV = [
    ("dashboard", "Dashboard", "⌂"),
    ("content", "Content", "▤"),
    ("targets", "Targets", "◎"),
    ("approvals", "Approvals", "✓"),
    ("fbengine", "FB Engine", "▣"),
    ("history", "History", "↻"),
    ("settings", "Settings", "⚙"),
    ("help", "Help", "?"),
]


class App(ctk.CTk):
    def __init__(self, root_dir, session=None, license_info=None):
        super().__init__()
        self.root_dir = root_dir
        self.session = session or {}
        self.license_info = license_info or {}
        self.cfg = config.load(root_dir)
        # Deliberately not named self.state - that shadows Tk's own state()
        # method and breaks CustomTkinter's DPI scaling tracker.
        self.db = State(self.cfg.db_path)

        self.title("AutoTrivo Social v2.0 - Control Center")
        # Fit the display rather than assuming one - laptops running at 1366x768
        # would otherwise lose the bottom row of cards behind the taskbar.
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(1290, sw - 60), min(810, sh - 90)
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")
        self.minsize(1060, 660)
        ctk.set_appearance_mode("dark")
        self.configure(fg_color=T.BG)

        self._log_queue = queue.Queue()
        self._worker = None
        self._stop_event = threading.Event()
        self._account_vars = {}
        self._nav_buttons = {}
        self._pages = {}
        self._current = None

        log.add_gui_sink(lambda msg, lvl: self._log_queue.put((msg, lvl)))

        self._build_shell()
        self._build_pages()
        self._show("dashboard")

        self._refresh_targets()
        self._refresh_approvals()
        self._refresh_history()
        self._refresh_badges()
        self.after(200, self._drain_log)
        # Unattended operators set the FB Engine to auto-start or run on a timer.
        # Those timers live inside that page, so it has to exist even if nobody
        # ever clicks the tab - build it once the window is up and responsive.
        self.after(600, self._fbengine_autostart)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ==================================================================
    # shell: sidebar + top strip + page host

    def _build_shell(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        side = ctk.CTkFrame(self, width=248, corner_radius=0, fg_color=T.SIDEBAR)
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        side.grid_rowconfigure(3, weight=1)

        # ---- logo ----
        logo = ctk.CTkFrame(side, fg_color="transparent")
        logo.grid(row=0, column=0, sticky="ew", padx=18, pady=(22, 14))
        mark = ctk.CTkLabel(
            logo, text="⚡", width=42, height=42, corner_radius=11,
            fg_color=T.GREEN_DIM, text_color="#04160E",
            font=T.font(ctk, 20, "bold"),
        )
        mark.grid(row=0, column=0, rowspan=2, padx=(0, 12))
        ctk.CTkLabel(logo, text="AutoTrivo", text_color=T.TEXT,
                     font=T.font(ctk, 19, "bold")).grid(row=0, column=1, sticky="sw")
        ctk.CTkLabel(logo, text="SOCIAL", text_color=T.TEXT_FAINT,
                     font=T.font(ctk, 10, "bold")).grid(row=1, column=1, sticky="nw")

        # ---- status pill ----
        self.pill = ctk.CTkLabel(
            side, text="●  DRY RUN MODE", height=40, corner_radius=T.R_BUTTON,
            fg_color=T.GREEN_DIM, text_color="#04160E", font=T.font(ctk, 12, "bold"),
        )
        self.pill.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 18))

        # ---- nav ----
        nav = ctk.CTkFrame(side, fg_color="transparent")
        nav.grid(row=2, column=0, sticky="ew", padx=12)
        nav.grid_columnconfigure(0, weight=1)
        for i, (key, label, icon) in enumerate(NAV):
            btn = ctk.CTkButton(
                nav, text=f"   {icon}   {label}", anchor="w", height=44,
                corner_radius=T.R_BUTTON, fg_color="transparent",
                hover_color=T.CARD_HOVER, text_color=T.TEXT_DIM,
                font=T.font(ctk, 14), command=lambda k=key: self._show(k),
            )
            btn.grid(row=i, column=0, sticky="ew", pady=2)
            self._nav_buttons[key] = btn

        # ---- footer ----
        foot = ctk.CTkFrame(side, fg_color="transparent")
        foot.grid(row=4, column=0, sticky="ew", padx=18, pady=18)
        _user_name = (self.session.get("user") or {}).get("name") or self.session.get("email") or "Operator"
        _plan = self.license_info.get("plan_name") or "Licensed"
        _avatar = (_user_name[:1] or "A").upper()
        ctk.CTkLabel(foot, text=_avatar, width=38, height=38, corner_radius=19,
                     fg_color=T.GREEN_DIM, text_color="#04160E",
                     font=T.font(ctk, 15, "bold")).grid(row=0, column=0,
                                                        rowspan=2, padx=(0, 10))
        ctk.CTkLabel(foot, text=_user_name[:18], text_color=T.TEXT,
                     font=T.font(ctk, 13, "bold")).grid(row=0, column=1, sticky="sw")
        ctk.CTkLabel(foot, text="AutoTrivo Social · " + str(_plan)[:14], text_color=T.GREEN,
                     font=T.font(ctk, 11)).grid(row=1, column=1, sticky="nw")
        ctk.CTkButton(
            foot, text="  ⏻  Log out", anchor="w", height=32, fg_color="transparent",
            hover_color=T.CARD_HOVER, text_color=T.TEXT_DIM, font=T.font(ctk, 12),
            command=self._logout,
        ).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        ctk.CTkButton(
            foot, text="  ⏻  Exit", anchor="w", height=32, fg_color="transparent",
            hover_color=T.CARD_HOVER, text_color=T.RED, font=T.font(ctk, 12),
            command=self._on_close,
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(2, 0))

        # ---- main column ----
        main = ctk.CTkFrame(self, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew", padx=(0, 14), pady=14)
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(1, weight=1)

        self._build_strip(main)

        self.host = ctk.CTkFrame(main, fg_color="transparent")
        self.host.grid(row=1, column=0, sticky="nsew", pady=(12, 0))
        self.host.grid_columnconfigure(0, weight=1)
        self.host.grid_rowconfigure(0, weight=1)

    def _build_strip(self, parent):
        """Platform ribbon across the top, mirroring the Control Center."""
        strip = T.card(ctk, parent, height=54)
        strip.grid(row=0, column=0, sticky="ew")
        strip.grid_propagate(False)
        inner = ctk.CTkFrame(strip, fg_color="transparent")
        inner.place(relx=0.5, rely=0.5, anchor="center")

        self._strip_labels = {}
        for i, plat in enumerate(("facebook", "threads", "x", "tumblr", "reddit")):
            lbl = ctk.CTkLabel(
                inner, text=T.PLATFORM_LABEL[plat], text_color=T.PLATFORM[plat],
                font=T.font(ctk, 14, "bold"),
            )
            lbl.grid(row=0, column=i, padx=26)
            self._strip_labels[plat] = lbl

    def _show(self, key):
        if key == self._current:
            return
        for k, btn in self._nav_buttons.items():
            active = k == key
            btn.configure(
                fg_color=T.CARD if active else "transparent",
                text_color=T.GREEN if active else T.TEXT_DIM,
                font=T.font(ctk, 14, "bold" if active else "normal"),
            )
        for k, frame in self._pages.items():
            frame.grid_remove()
        if key == "fbengine":
            self._ensure_fbengine()
        self._pages[key].grid(row=0, column=0, sticky="nsew")
        self._current = key
        if key == "history":
            self._refresh_history()
        elif key == "approvals":
            self._refresh_approvals()

    # ==================================================================

    def _build_pages(self):
        for key, _, _ in NAV:
            frame = ctk.CTkFrame(self.host, fg_color="transparent")
            frame.grid(row=0, column=0, sticky="nsew")
            frame.grid_remove()
            self._pages[key] = frame

        self._build_dashboard(self._pages["dashboard"])
        self._build_content(self._pages["content"])
        self._build_targets(self._pages["targets"])
        self._build_approvals(self._pages["approvals"])
        self._build_fbengine_placeholder(self._pages["fbengine"])
        self._build_history(self._pages["history"])
        self._build_settings(self._pages["settings"])
        self._build_help(self._pages["help"])

    # ------------------------------------------------------------------
    # DASHBOARD

    def _build_dashboard(self, page):
        page.grid_columnconfigure((0, 1, 2), weight=1, uniform="d")
        page.grid_rowconfigure(3, weight=1)

        # --- progress ring ---
        ring = T.card(ctk, page)
        ring.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 12))
        T.micro(ctk, ring, "Run progress").place(x=18, y=16)
        self.ring_state = ctk.CTkLabel(ring, text="IDLE", text_color=T.TEXT_FAINT,
                                       font=T.font(ctk, 10, "bold"))
        self.ring_state.place(relx=1.0, x=-18, y=16, anchor="ne")
        self.ring = tk.Canvas(ring, width=190, height=152, bg=T.CARD,
                              highlightthickness=0, bd=0)
        self.ring.pack(pady=(42, 14))
        self._draw_ring(0, 0)

        # --- engine ---
        eng = T.card(ctk, page)
        eng.grid(row=0, column=1, columnspan=2, sticky="nsew", padx=6, pady=(0, 12))
        eng.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(eng, text="◉", width=46, height=46, corner_radius=12,
                     fg_color="#0C2A1E", text_color=T.GREEN,
                     font=T.font(ctk, 20)).grid(row=0, column=0, rowspan=2,
                                                padx=(18, 14), pady=(18, 0))
        ctk.CTkLabel(eng, text="AutoTrivo PUBLISHING ENGINE", text_color=T.TEXT,
                     font=T.font(ctk, 15, "bold")).grid(row=0, column=1,
                                                        sticky="sw", pady=(18, 0))
        ctk.CTkLabel(eng, text="Multi-platform API posting, auto first-comment "
                              "and cross-share",
                     text_color=T.GREEN, font=T.font(ctk, 11)).grid(
            row=1, column=1, sticky="nw")
        self.engine_badge = ctk.CTkLabel(
            eng, text="● READY", corner_radius=T.R_PILL, height=26, width=92,
            fg_color="#0C2A1E", text_color=T.GREEN, font=T.font(ctk, 11, "bold"))
        self.engine_badge.grid(row=0, column=2, rowspan=2, padx=18, pady=(18, 0))

        T.micro(ctk, eng, "Publishing progress").grid(row=2, column=0, columnspan=2,
                                                      sticky="w", padx=18,
                                                      pady=(20, 4))
        self.progress_text = ctk.CTkLabel(eng, text="0 / 0", text_color=T.TEXT_DIM,
                                          font=T.font(ctk, 11))
        self.progress_text.grid(row=2, column=2, sticky="e", padx=18, pady=(20, 4))
        self.progress = ctk.CTkProgressBar(eng, height=7, corner_radius=4,
                                           progress_color=T.GREEN,
                                           fg_color="#0B1219")
        self.progress.set(0)
        self.progress.grid(row=3, column=0, columnspan=3, sticky="ew",
                           padx=18, pady=(0, 10))
        self.standby = ctk.CTkLabel(eng, text="⏳  Standing by",
                                    text_color=T.TEXT_FAINT, font=T.font(ctk, 12))
        self.standby.grid(row=4, column=0, columnspan=3, sticky="w",
                          padx=18, pady=(0, 18))

        # --- mode / targets / schedule ---
        self.mode_card = T.card(ctk, page, border=T.GREEN)
        self.mode_card.grid(row=1, column=0, sticky="nsew", padx=(0, 6), pady=6)
        T.micro(ctk, self.mode_card, "Current mode").pack(anchor="w", padx=18,
                                                          pady=(16, 8))
        self.mode_label = ctk.CTkLabel(self.mode_card, text="\U0001f5a5  Dry Run",
                                       text_color=T.TEXT,
                                       font=T.font(ctk, 17, "bold"))
        self.mode_label.pack(anchor="w", padx=18)
        self.mode_sub = ctk.CTkLabel(self.mode_card, text="Nothing will be posted",
                                     text_color=T.GREEN, font=T.font(ctk, 11))
        self.mode_sub.pack(anchor="w", padx=18)
        self.dry_var = ctk.BooleanVar(value=self.cfg.dry_run)
        ctk.CTkSwitch(self.mode_card, text="Dry run", variable=self.dry_var,
                      progress_color=T.GREEN_DIM, button_color=T.TEXT,
                      font=T.font(ctk, 12), text_color=T.TEXT_DIM,
                      command=self._refresh_badges).pack(anchor="w", padx=18,
                                                         pady=(12, 16))

        tg = T.card(ctk, page)
        tg.grid(row=1, column=1, sticky="nsew", padx=6, pady=6)
        T.micro(ctk, tg, "Targets").pack(anchor="w", padx=18, pady=(16, 8))
        self.targets_big = ctk.CTkLabel(tg, text="0/0 ACTIVE", text_color=T.GREEN,
                                        font=T.font(ctk, 19, "bold"))
        self.targets_big.pack(anchor="w", padx=18)
        self.targets_sub = ctk.CTkLabel(tg, text="No accounts configured",
                                        text_color=T.TEXT_DIM, font=T.font(ctk, 11))
        self.targets_sub.pack(anchor="w", padx=18, pady=(0, 16))

        sched = T.card(ctk, page, border=T.ORANGE)
        sched.grid(row=1, column=2, sticky="nsew", padx=(6, 0), pady=6)
        T.micro(ctk, sched, "Posting interval").pack(anchor="w", padx=18,
                                                     pady=(16, 8))
        self.sched_big = ctk.CTkLabel(sched, text="30-90 min", text_color=T.ORANGE,
                                      font=T.font(ctk, 19, "bold"))
        self.sched_big.pack(anchor="w", padx=18)
        ctk.CTkLabel(sched, text="Randomised gap between posts",
                     text_color=T.TEXT_DIM, font=T.font(ctk, 11)).pack(
            anchor="w", padx=18, pady=(0, 16))

        # --- stat chips ---
        chips = ctk.CTkFrame(page, fg_color="transparent")
        chips.grid(row=2, column=0, columnspan=3, sticky="ew", pady=6)
        self.chips = {}
        specs = [("posted", "Posted", "▲"), ("commented", "Comments", "●"),
                 ("shared", "Shares", "⇄"), ("engaged", "Engaged", "♥"),
                 ("skipped", "Skipped", "○"), ("failed", "Failed", "✕"),
                 ("queue", "Approvals", "✓")]
        last = len(specs) - 1
        for i, (key, label, icon) in enumerate(specs):
            chips.grid_columnconfigure(i, weight=1, uniform="chip")
            c = T.card(ctk, chips, height=56)
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 5,
                                                       0 if i == last else 5))
            c.grid_propagate(False)
            c.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(c, text=icon, text_color=T.GREEN,
                         font=T.font(ctk, 13)).grid(row=0, column=0, padx=(14, 8))
            ctk.CTkLabel(c, text=label, text_color=T.TEXT_DIM,
                         font=T.font(ctk, 11)).grid(row=0, column=1, sticky="w")
            val = ctk.CTkLabel(c, text="0", text_color=T.TEXT,
                               font=T.font(ctk, 15, "bold"))
            val.grid(row=0, column=2, padx=(6, 14))
            self.chips[key] = val

        # --- bottom row ---
        cur = T.card(ctk, page)
        cur.grid(row=3, column=0, sticky="nsew", padx=(0, 6), pady=(6, 0))
        T.micro(ctk, cur, "Current bundle").pack(anchor="w", padx=18, pady=(16, 8))
        self.cur_name = ctk.CTkLabel(cur, text="None", fg_color=T.INPUT,
                                     corner_radius=T.R_BUTTON, height=36,
                                     text_color=T.TEXT_DIM, font=T.font(ctk, 12))
        self.cur_name.pack(fill="x", padx=18)
        self.cur_detail = ctk.CTkLabel(cur, text="Content folder not scanned yet",
                                       text_color=T.TEXT_FAINT,
                                       font=T.font(ctk, 11), justify="left")
        self.cur_detail.pack(anchor="w", padx=18, pady=(12, 16))

        feed = T.card(ctk, page)
        feed.grid(row=3, column=1, sticky="nsew", padx=6, pady=(6, 0))
        feed.grid_columnconfigure(0, weight=1)
        feed.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(feed, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 6))
        head.grid_columnconfigure(0, weight=1)
        T.micro(ctk, head, "Live activity feed").grid(row=0, column=0, sticky="w")
        self.live_dot = ctk.CTkLabel(head, text="◆ LIVE", text_color=T.GREEN,
                                     font=T.font(ctk, 10, "bold"))
        self.live_dot.grid(row=0, column=1, sticky="e")
        self.log_box = ctk.CTkTextbox(
            feed, wrap="word", fg_color=T.INPUT, border_width=0,
            text_color=T.TEXT_DIM, font=T.font(ctk, 11, mono=True),
            scrollbar_button_color=T.BORDER,
        )
        self.log_box.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))
        self.log_box.insert("1.0", "Waiting for engine to start...\n")
        self.log_box.configure(state="disabled")
        for level, colour in LEVEL_COLORS.items():
            self.log_box.tag_config(level, foreground=colour)

        right = ctk.CTkFrame(page, fg_color="transparent")
        right.grid(row=3, column=2, sticky="nsew", padx=(6, 0), pady=(6, 0))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(0, weight=1)

        tot = T.card(ctk, right)
        tot.grid(row=0, column=0, sticky="nsew")
        T.micro(ctk, tot, "Published all time").pack(anchor="w", padx=18,
                                                     pady=(16, 4))
        self.total_big = ctk.CTkLabel(tot, text="0", text_color=T.GREEN,
                                      font=T.font(ctk, 40, "bold"))
        self.total_big.pack(pady=(6, 0))
        ctk.CTkLabel(tot, text="posts across all accounts", text_color=T.TEXT_FAINT,
                     font=T.font(ctk, 11)).pack(pady=(0, 14))

        self.start_btn = ctk.CTkButton(
            right, text="START", height=54, corner_radius=T.R_BUTTON,
            fg_color=T.GREEN_DIM, hover_color=T.GREEN_DARK, text_color="#04160E",
            font=T.font(ctk, 17, "bold"), command=self._start,
        )
        self.start_btn.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.stop_btn = ctk.CTkButton(
            right, text="STOP", height=38, corner_radius=T.R_BUTTON,
            fg_color="transparent", border_width=1, border_color=T.RED,
            hover_color="#2A1412", text_color=T.RED, font=T.font(ctk, 13, "bold"),
            state="disabled", command=self._stop,
        )
        self.stop_btn.grid(row=2, column=0, sticky="ew", pady=(8, 0))

    def _draw_ring(self, done, total):
        c = self.ring
        c.delete("all")
        w, h, d, stroke = 190, 152, 126, 9
        x0, y0 = (w - d) / 2, (h - d) / 2
        c.create_oval(x0, y0, x0 + d, y0 + d, outline=T.BORDER, width=stroke)
        pct = (done / total) if total else 0
        if pct > 0:
            c.create_arc(x0, y0, x0 + d, y0 + d, start=90,
                         extent=-359.99 * min(pct, 1.0), style="arc",
                         outline=T.GREEN, width=stroke)
        cx, cy = w / 2, h / 2
        c.create_text(cx, cy - 8, text=str(done), fill=T.GREEN,
                      font=(T.FAMILY, 30, "bold"))
        c.create_text(cx, cy + 20, text=f"/{total}", fill=T.TEXT_FAINT,
                      font=(T.FAMILY, 13))

    # ------------------------------------------------------------------
    # CONTENT

    def _build_content(self, page):
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        bar = T.card(ctk, page)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        bar.grid_columnconfigure(1, weight=1)
        T.micro(ctk, bar, "Content folder").grid(row=0, column=0, columnspan=4,
                                                 sticky="w", padx=18, pady=(16, 6))
        self.folder_entry = ctk.CTkEntry(
            bar, fg_color=T.INPUT, border_color=T.BORDER, text_color=T.TEXT,
            height=38, font=T.font(ctk, 12))
        self.folder_entry.insert(0, self.cfg.content_path)
        self.folder_entry.grid(row=1, column=0, columnspan=2, sticky="ew",
                               padx=(18, 8), pady=(0, 18))
        ctk.CTkButton(bar, text="Browse", width=100, height=38,
                      corner_radius=T.R_BUTTON, fg_color=T.CARD_HOVER,
                      hover_color=T.BORDER, text_color=T.TEXT,
                      font=T.font(ctk, 12), command=self._browse).grid(
            row=1, column=2, padx=4, pady=(0, 18))
        ctk.CTkButton(bar, text="Scan", width=100, height=38,
                      corner_radius=T.R_BUTTON, fg_color=T.GREEN_DIM,
                      hover_color=T.GREEN_DARK, text_color="#04160E",
                      font=T.font(ctk, 12, "bold"), command=self._scan).grid(
            row=1, column=3, padx=(4, 18), pady=(0, 18))

        self.content_frame = ctk.CTkScrollableFrame(
            page, fg_color=T.CARD, corner_radius=T.R_CARD,
            label_text="  Post bundles", label_fg_color=T.CARD,
            label_text_color=T.TEXT_DIM, label_font=T.font(ctk, 11, "bold"),
            scrollbar_button_color=T.BORDER)
        self.content_frame.grid(row=1, column=0, sticky="nsew")
        self.content_frame.grid_columnconfigure(0, weight=1)

    def _render_content(self, bundles):
        for w in self.content_frame.winfo_children():
            w.destroy()
        if not bundles:
            ctk.CTkLabel(self.content_frame, text_color=T.TEXT_FAINT,
                         justify="left", font=T.font(ctk, 12),
                         text="No bundles found.\n\nEach post needs its own "
                              "subfolder with images and a post.txt.").grid(
                row=0, column=0, sticky="w", padx=16, pady=20)
            return
        for i, b in enumerate(bundles):
            row = ctk.CTkFrame(self.content_frame, fg_color=T.INPUT,
                               corner_radius=T.R_BUTTON)
            row.grid(row=i, column=0, sticky="ew", pady=4, padx=6)
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(row, text="▤", text_color=T.GREEN,
                         font=T.font(ctk, 15)).grid(row=0, column=0, rowspan=2,
                                                    padx=(14, 10), pady=12)
            ctk.CTkLabel(row, text=os.path.basename(b.folder), text_color=T.TEXT,
                         anchor="w", font=T.font(ctk, 13, "bold")).grid(
                row=0, column=1, sticky="ew", pady=(12, 0))
            bits = []
            if b.images:
                bits.append(f"{len(b.images)} image(s)")
            if b.videos:
                bits.append(f"{len(b.videos)} video(s)")
            if b.link:
                bits.append("link")
            if b.tags:
                bits.append(f"{len(b.tags)} tags")
            if b.subreddits:
                bits.append("r/" + ", r/".join(b.subreddits))
            bits.append("→ " + (", ".join(b.targets) if b.targets
                                     else "all enabled targets"))
            ctk.CTkLabel(row, text="   ".join(bits), text_color=T.TEXT_FAINT,
                         anchor="w", font=T.font(ctk, 11)).grid(
                row=1, column=1, sticky="ew", pady=(0, 12))

    # ------------------------------------------------------------------
    # TARGETS

    def _build_targets(self, page):
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(page, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text="Posting targets", text_color=T.TEXT,
                     font=T.font(ctk, 18, "bold")).grid(row=0, column=0, sticky="w")
        for i, (label, cmd) in enumerate([
                ("All", lambda: self._toggle_all(True)),
                ("None", lambda: self._toggle_all(False)),
                ("Reload", self._reload_config),
                ("Bulk import", self._bulk_import),
                ("Edit accounts.json", self._edit_accounts)]):
            ctk.CTkButton(bar, text=label, width=70 if i < 3 else 130, height=34,
                          corner_radius=T.R_BUTTON, fg_color=T.CARD,
                          hover_color=T.CARD_HOVER, text_color=T.TEXT_DIM,
                          font=T.font(ctk, 12), command=cmd).grid(
                row=0, column=i + 1, padx=4)
        ctk.CTkButton(bar, text="Test connections", width=150, height=34,
                      corner_radius=T.R_BUTTON, fg_color=T.GREEN_DIM,
                      hover_color=T.GREEN_DARK, text_color="#04160E",
                      font=T.font(ctk, 12, "bold"), command=self._test).grid(
            row=0, column=5, padx=(4, 0))

        self.targets_frame = ctk.CTkScrollableFrame(
            page, fg_color=T.CARD, corner_radius=T.R_CARD, label_text="",
            scrollbar_button_color=T.BORDER)
        self.targets_frame.grid(row=1, column=0, sticky="nsew")
        self.targets_frame.grid_columnconfigure(0, weight=1)

    def _refresh_targets(self):
        for w in self.targets_frame.winfo_children():
            w.destroy()
        self._account_vars.clear()

        if not self.cfg.accounts:
            ctk.CTkLabel(
                self.targets_frame, justify="left", text_color=T.TEXT_FAINT,
                font=T.font(ctk, 12),
                text=("No accounts configured.\n\n"
                      "Copy accounts.example.json to accounts.json, add your "
                      "tokens, then press Reload.\n"
                      "To preview the tool first, copy accounts.demo.json "
                      "instead.")).grid(row=0, column=0, sticky="w",
                                        padx=18, pady=24)
            return

        for i, account in enumerate(self.cfg.accounts):
            row = ctk.CTkFrame(self.targets_frame, fg_color=T.INPUT,
                               corner_radius=T.R_BUTTON)
            row.grid(row=i, column=0, sticky="ew", pady=4, padx=6)
            row.grid_columnconfigure(2, weight=1)

            var = ctk.BooleanVar(value=account.enabled)
            var.trace_add("write", lambda *_: self._refresh_badges())
            self._account_vars[account.id] = var
            ctk.CTkCheckBox(row, text="", variable=var, width=24,
                            checkbox_width=20, checkbox_height=20,
                            corner_radius=5, fg_color=T.GREEN_DIM,
                            hover_color=T.GREEN, border_color=T.BORDER,
                            checkmark_color="#04160E").grid(
                row=0, column=0, rowspan=2, padx=(14, 10), pady=12)

            colour = T.PLATFORM.get(account.platform, T.TEXT_DIM)
            ctk.CTkLabel(row, text=T.PLATFORM_LABEL.get(account.platform,
                                                        account.platform).upper(),
                         width=84, height=24, corner_radius=6, fg_color=colour,
                         text_color="#FFFFFF",
                         font=T.font(ctk, 10, "bold")).grid(
                row=0, column=1, rowspan=2, padx=(0, 12))

            ctk.CTkLabel(row, text=account.label, text_color=T.TEXT, anchor="w",
                         font=T.font(ctk, 13, "bold")).grid(
                row=0, column=2, sticky="ew", pady=(12, 0))

            bits = [f"cap {account.limits.per_day}/day"]
            if account.share_to:
                bits.append(f"shares to {len(account.share_to)}")
            if account.auto_comment:
                bits.append("auto first-comment")
            if account.options.get("subreddits"):
                bits.append("r/" + ", r/".join(account.options["subreddits"]))
            ctk.CTkLabel(row, text="   ·   ".join(bits),
                         text_color=T.TEXT_FAINT, anchor="w",
                         font=T.font(ctk, 11)).grid(row=1, column=2, sticky="ew",
                                                    pady=(0, 12))

            ctk.CTkLabel(row, text=account.id, text_color=T.TEXT_FAINT,
                         font=T.font(ctk, 11, mono=True)).grid(
                row=0, column=3, rowspan=2, padx=16)

        names = [f"{a.id}  ({a.label})" for a in self.cfg.accounts]
        self.reply_account.configure(values=names or ["(no accounts)"])
        if names:
            self.reply_account.set(names[0])

    # ------------------------------------------------------------------
    # APPROVALS

    def _build_approvals(self, page):
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        warn = T.card(ctk, page, border=T.ORANGE)
        warn.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ctk.CTkLabel(warn, text="⚠", text_color=T.ORANGE,
                     font=T.font(ctk, 18)).grid(row=0, column=0, padx=(18, 12),
                                                pady=14)
        ctk.CTkLabel(
            warn, justify="left", text_color=T.TEXT_DIM, font=T.font(ctk, 12),
            wraplength=960,
            text=("Replies, likes, reposts and follows aimed at other people's "
                  "accounts are queued here and sent only after you approve "
                  "them - automated engagement on strangers' posts is what gets "
                  "accounts and domains flagged as spam.\nEngagement between "
                  "your own accounts runs automatically and never appears here."),
        ).grid(row=0, column=1, sticky="w", padx=(0, 18), pady=14)

        form = T.card(ctk, page)
        form.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        form.grid_columnconfigure(1, weight=1)
        form.grid_columnconfigure(3, weight=2)

        T.micro(ctk, form, "Act as").grid(row=0, column=0, padx=(18, 8),
                                          pady=(16, 4), sticky="w")
        T.micro(ctk, form, "Post id / url").grid(row=0, column=2, padx=(14, 8),
                                                 pady=(16, 4), sticky="w")
        self.reply_account = ctk.CTkOptionMenu(
            form, values=["(no accounts)"], height=36, corner_radius=T.R_BUTTON,
            fg_color=T.INPUT, button_color=T.CARD_HOVER,
            button_hover_color=T.BORDER, text_color=T.TEXT,
            font=T.font(ctk, 12), dropdown_fg_color=T.CARD)
        self.reply_account.grid(row=1, column=0, columnspan=2, sticky="ew",
                                padx=(18, 8))
        self.reply_target = ctk.CTkEntry(
            form, placeholder_text="paste the post url", height=36,
            fg_color=T.INPUT, border_color=T.BORDER, text_color=T.TEXT,
            font=T.font(ctk, 12))
        self.reply_target.grid(row=1, column=2, columnspan=2, sticky="ew",
                               padx=(14, 18))

        T.micro(ctk, form, "Action").grid(row=2, column=0, padx=(18, 8),
                                          pady=(14, 4), sticky="w")
        self.reply_action = ctk.CTkOptionMenu(
            form, values=["reply", "like", "repost", "follow"], height=34,
            width=140, corner_radius=T.R_BUTTON, fg_color=T.INPUT,
            button_color=T.CARD_HOVER, button_hover_color=T.BORDER,
            text_color=T.TEXT, font=T.font(ctk, 12), dropdown_fg_color=T.CARD,
            command=lambda _a: self._sync_reply_form())
        self.reply_action.grid(row=2, column=1, sticky="w", padx=(0, 8),
                               pady=(14, 4))
        self.reply_draft_label = T.micro(ctk, form, "Draft comment")
        self.reply_draft_label.grid(row=2, column=2, padx=(14, 8), pady=(14, 4),
                                    sticky="w")
        self.reply_draft = ctk.CTkTextbox(form, height=70, wrap="word",
                                          fg_color=T.INPUT, border_width=0,
                                          text_color=T.TEXT, font=T.font(ctk, 12))
        self.reply_draft.grid(row=3, column=0, columnspan=4, sticky="ew",
                              padx=18, pady=(0, 12))
        ctk.CTkButton(form, text="Add to queue", height=36, width=150,
                      corner_radius=T.R_BUTTON, fg_color=T.GREEN_DIM,
                      hover_color=T.GREEN_DARK, text_color="#04160E",
                      font=T.font(ctk, 12, "bold"), command=self._queue_reply).grid(
            row=4, column=3, sticky="e", padx=18, pady=(0, 16))

        self._sync_reply_form()   # start with the draft box matching "reply"

        self.approvals_frame = ctk.CTkScrollableFrame(
            page, fg_color=T.CARD, corner_radius=T.R_CARD,
            label_text="  Pending approval", label_fg_color=T.CARD,
            label_text_color=T.TEXT_DIM, label_font=T.font(ctk, 11, "bold"),
            scrollbar_button_color=T.BORDER)
        self.approvals_frame.grid(row=2, column=0, sticky="nsew")
        self.approvals_frame.grid_columnconfigure(0, weight=1)

        bar = ctk.CTkFrame(page, fg_color="transparent")
        bar.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        ctk.CTkButton(bar, text="Refresh", width=110, height=38,
                      corner_radius=T.R_BUTTON, fg_color=T.CARD,
                      hover_color=T.CARD_HOVER, text_color=T.TEXT_DIM,
                      font=T.font(ctk, 12),
                      command=self._refresh_approvals).pack(side="left")
        ctk.CTkButton(bar, text="Send approved actions", width=200, height=38,
                      corner_radius=T.R_BUTTON, fg_color=T.GREEN_DIM,
                      hover_color=T.GREEN_DARK, text_color="#04160E",
                      font=T.font(ctk, 12, "bold"),
                      command=self._send_approved).pack(side="left", padx=8)

    def _refresh_approvals(self):
        for w in self.approvals_frame.winfo_children():
            w.destroy()
        rows = self.db.pending_replies()
        self._refresh_badges()

        if not rows:
            ctk.CTkLabel(self.approvals_frame, text_color=T.TEXT_FAINT,
                         font=T.font(ctk, 12),
                         text="Nothing waiting for approval.").grid(
                row=0, column=0, sticky="w", padx=18, pady=20)
            return

        for i, row in enumerate(rows):
            card = ctk.CTkFrame(self.approvals_frame, fg_color=T.INPUT,
                                corner_radius=T.R_BUTTON)
            card.grid(row=i, column=0, sticky="ew", pady=5, padx=6)
            card.grid_columnconfigure(0, weight=1)

            head = ctk.CTkFrame(card, fg_color="transparent")
            head.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 4))
            colour = T.PLATFORM.get(row["platform"], T.TEXT_DIM)
            ctk.CTkLabel(head, text=T.PLATFORM_LABEL.get(
                row["platform"], row["platform"]).upper(), width=80, height=22,
                corner_radius=6, fg_color=colour, text_color="#FFFFFF",
                font=T.font(ctk, 10, "bold")).pack(side="left", padx=(0, 10))
            action = row["action"] if "action" in row.keys() else "reply"
            ctk.CTkLabel(head, text=action.upper(), width=64, height=22,
                         corner_radius=6, fg_color=T.CARD_HOVER,
                         text_color=T.GREEN if action != "reply" else T.TEXT_DIM,
                         font=T.font(ctk, 10, "bold")).pack(side="left", padx=(0, 10))
            ctk.CTkLabel(head, text=row["target_url"] or row["target_id"],
                         text_color=T.TEXT_DIM,
                         font=T.font(ctk, 11, mono=True)).pack(side="left")

            box = ctk.CTkTextbox(card, height=58, wrap="word", fg_color=T.CARD,
                                 border_width=0, text_color=T.TEXT,
                                 font=T.font(ctk, 12))
            box.insert("1.0", row["draft"])
            if action == "reply":
                box.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 12))
            else:
                # Nothing to edit - keep the widget so _decide can still read it.
                ctk.CTkLabel(card, text="No text - this only %ss the target." % action,
                             text_color=T.TEXT_FAINT, font=T.font(ctk, 11),
                             anchor="w").grid(row=1, column=0, sticky="ew",
                                              padx=14, pady=(0, 12))

            btns = ctk.CTkFrame(card, fg_color="transparent")
            btns.grid(row=0, column=1, rowspan=2, padx=14, pady=12, sticky="n")
            ctk.CTkButton(btns, text="Approve", width=94, height=32,
                          corner_radius=T.R_BUTTON, fg_color=T.GREEN_DIM,
                          hover_color=T.GREEN_DARK, text_color="#04160E",
                          font=T.font(ctk, 12, "bold"),
                          command=lambda r=row, b=box: self._decide(
                              r, b, "approved")).pack(pady=2)
            ctk.CTkButton(btns, text="Reject", width=94, height=30,
                          corner_radius=T.R_BUTTON, fg_color="transparent",
                          border_width=1, border_color=T.BORDER,
                          hover_color=T.CARD_HOVER, text_color=T.TEXT_DIM,
                          font=T.font(ctk, 12),
                          command=lambda r=row, b=box: self._decide(
                              r, b, "rejected")).pack(pady=2)
            if row["target_url"].startswith("http"):
                ctk.CTkButton(btns, text="Open", width=94, height=30,
                              corner_radius=T.R_BUTTON, fg_color="transparent",
                              border_width=1, border_color=T.BORDER,
                              hover_color=T.CARD_HOVER, text_color=T.TEXT_DIM,
                              font=T.font(ctk, 12),
                              command=lambda u=row["target_url"]:
                                  webbrowser.open(u)).pack(pady=2)

    def _decide(self, row, box, status):
        self.db.set_reply_status(row["id"], status,
                                 draft=box.get("1.0", "end").strip())
        self._refresh_approvals()

    # ------------------------------------------------------------------
    # FB ENGINE  (ixBrowser / Selenium posting engine)

    def _build_fbengine_placeholder(self, page):
        """Reserve the page but don't import the engine yet.

        fbtool pulls in selenium, OpenCV and numpy - several seconds of import on
        a cold start. Building it on first open keeps the dashboard's own launch
        fast for operators who only use the API posting side.
        """
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(0, weight=1)
        self._fb_ready = False
        self._fb_frame = None
        self._fb_host = page
        self._fb_loading = ctk.CTkLabel(
            page, text="Loading the ixBrowser engine…", text_color=T.TEXT_DIM,
            font=T.font(ctk, 14),
        )
        self._fb_loading.grid(row=0, column=0)

    def _ensure_fbengine(self):
        """Import and render the engine the first time the tab is opened."""
        if getattr(self, "_fb_ready", False):
            return
        self._fb_ready = True  # one attempt only - a failed import won't retry-loop
        try:
            from fbtool import fbengine
        except Exception as exc:
            self._fb_failed(
                "The ixBrowser engine could not be loaded.\n\n%s\n\n"
                "It needs selenium, opencv-python and numpy:\n"
                "    pip install -r requirements.txt" % exc
            )
            return

        try:
            fbengine.set_config_dir(os.path.join(self.root_dir, "data", "fbtool"))
            self._fb_loading.destroy()
            frame = ctk.CTkFrame(self._fb_host, fg_color="transparent")
            frame.grid(row=0, column=0, sticky="nsew")
            fbengine.build(frame)
            self._fb_frame = frame
            log.get("gui").info("FB Engine page ready")
        except Exception as exc:
            log.get("gui").error("FB Engine failed to start: %s", exc)
            self._fb_failed("The ixBrowser engine failed to start.\n\n%s" % exc)

    def _fbengine_autostart(self):
        """Build the engine page up-front when it is configured to run itself."""
        path = os.path.join(self.root_dir, "data", "fbtool", "config1.json")
        try:
            with open(path, "r", encoding="utf-8") as fh:
                cfg = json.load(fh) or {}
        except (OSError, ValueError):
            return
        if cfg.get("auto_start") or cfg.get("schedule_enabled"):
            self._ensure_fbengine()

    def _fb_failed(self, message):
        try:
            self._fb_loading.destroy()
        except Exception:
            pass
        card = T.card(ctk, self._fb_host, border=T.RED)
        card.grid(row=0, column=0, sticky="nsew")
        T.micro(ctk, card, "FB Engine unavailable", T.RED).pack(anchor="w", padx=20, pady=(20, 6))
        ctk.CTkLabel(card, text=message, justify="left", text_color=T.TEXT_DIM,
                     font=T.font(ctk, 12), wraplength=700).pack(anchor="w", padx=20, pady=(0, 20))

    # ------------------------------------------------------------------
    # HISTORY

    def _build_history(self, page):
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(page, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        bar.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(bar, text="Everything this tool has published",
                     text_color=T.TEXT,
                     font=T.font(ctk, 18, "bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(bar, text="Log file", width=100, height=34,
                      corner_radius=T.R_BUTTON, fg_color=T.CARD,
                      hover_color=T.CARD_HOVER, text_color=T.TEXT_DIM,
                      font=T.font(ctk, 12), command=self._open_logs).grid(
            row=0, column=1, padx=4)
        ctk.CTkButton(bar, text="Refresh", width=100, height=34,
                      corner_radius=T.R_BUTTON, fg_color=T.GREEN_DIM,
                      hover_color=T.GREEN_DARK, text_color="#04160E",
                      font=T.font(ctk, 12, "bold"),
                      command=self._refresh_history).grid(row=0, column=2)

        self.history_box = ctk.CTkTextbox(
            page, wrap="none", fg_color=T.CARD, corner_radius=T.R_CARD,
            border_width=1, border_color=T.BORDER, text_color=T.TEXT_DIM,
            font=T.font(ctk, 12, mono=True), scrollbar_button_color=T.BORDER)
        self.history_box.grid(row=1, column=0, sticky="nsew")
        self.history_box.configure(state="disabled")

    def _refresh_history(self):
        rows = self.db.history(400)
        box = self.history_box
        box.configure(state="normal")
        box.delete("1.0", "end")

        if not rows:
            box.insert("end", "\n  Nothing published yet.\n")
        else:
            box.insert("end", "\n  TOTALS PER ACCOUNT\n")
            box.insert("end", "  " + "-" * 84 + "\n")
            for s in self.db.summary():
                box.insert("end",
                           f"  {s['account_id']:<22}{s['platform']:<11}"
                           f"posts {s['posts'] or 0:<6}comments {s['comments'] or 0:<6}"
                           f"shares {s['shares'] or 0:<6}failed {s['failures'] or 0}\n")
            box.insert("end", "\n  RECENT ACTIVITY\n")
            box.insert("end", "  " + "-" * 84 + "\n")
            for r in rows:
                when = datetime.datetime.fromtimestamp(
                    r["created_at"]).strftime("%m-%d %H:%M")
                mark = {"ok": "OK  ", "failed": "FAIL", "skipped": "skip",
                        "dry-run": "dry "}.get(r["status"], r["status"][:4])
                ref = (f" r/{r['ref']}" if r["ref"]
                       and not r["ref"].startswith("from:") else "")
                tail = r["remote_url"] or r["error"][:70]
                box.insert("end",
                           f"  {when}  {mark}  {r['kind']:<8}{r['account_id']:<20}"
                           f"{r['bundle_name']:<22}{ref} {tail}\n")

        box.configure(state="disabled")
        self._refresh_badges()

    # ------------------------------------------------------------------
    # SETTINGS

    def _build_settings(self, page):
        page.grid_columnconfigure((0, 1), weight=1, uniform="s")

        sched = T.card(ctk, page)
        sched.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 12))
        T.micro(ctk, sched, "Schedule").pack(anchor="w", padx=18, pady=(16, 12))
        grid = ctk.CTkFrame(sched, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(0, 18))
        self.min_entry = self._setting(grid, 0, "Minimum gap between posts",
                                       "minutes",
                                       str(self.cfg.interval_min_seconds // 60))
        self.max_entry = self._setting(grid, 1, "Maximum gap between posts",
                                       "minutes",
                                       str(self.cfg.interval_max_seconds // 60))
        self.gap_entry = self._setting(grid, 2, "Gap between accounts", "seconds",
                                       str(self.cfg.target_gap_seconds))
        self.cap_entry = self._setting(grid, 3, "Max posts per run", "0 = all",
                                       str(self.cfg.max_posts_per_run))

        host = T.card(ctk, page)
        host.grid(row=0, column=1, sticky="nsew", padx=(6, 0), pady=(0, 12))
        T.micro(ctk, host, "Image hosting (needed for Threads images)").pack(
            anchor="w", padx=18, pady=(16, 8))
        ctk.CTkLabel(host, justify="left", text_color=T.TEXT_FAINT,
                     font=T.font(ctk, 11),
                     text=("Threads fetches images by URL and cannot accept "
                           "uploads.\nUse base_url if you already host images on "
                           "your own site.")).pack(anchor="w", padx=18,
                                                   pady=(0, 12))
        self.host_provider = ctk.CTkOptionMenu(
            host, values=["none", "base_url", "catbox", "imgur"], height=36,
            corner_radius=T.R_BUTTON, fg_color=T.INPUT, button_color=T.CARD_HOVER,
            button_hover_color=T.BORDER, text_color=T.TEXT, font=T.font(ctk, 12),
            dropdown_fg_color=T.CARD)
        self.host_provider.set(self.cfg.image_host.provider)
        self.host_provider.pack(fill="x", padx=18)
        self.host_base = ctk.CTkEntry(
            host, placeholder_text="https://your-site.com/images", height=36,
            fg_color=T.INPUT, border_color=T.BORDER, text_color=T.TEXT,
            font=T.font(ctk, 12))
        # Only insert when there is a value - inserting "" clears the placeholder.
        if self.cfg.image_host.base_url:
            self.host_base.insert(0, self.cfg.image_host.base_url)
        self.host_base.pack(fill="x", padx=18, pady=8)
        self.host_imgur = ctk.CTkEntry(
            host, placeholder_text="imgur client id (only for imgur)", height=36,
            fg_color=T.INPUT, border_color=T.BORDER, text_color=T.TEXT,
            font=T.font(ctk, 12))
        if self.cfg.image_host.imgur_client_id:
            self.host_imgur.insert(0, self.cfg.image_host.imgur_client_id)
        self.host_imgur.pack(fill="x", padx=18, pady=(0, 18))

        ctk.CTkButton(page, text="Save settings", height=42, width=180,
                      corner_radius=T.R_BUTTON, fg_color=T.GREEN_DIM,
                      hover_color=T.GREEN_DARK, text_color="#04160E",
                      font=T.font(ctk, 13, "bold"),
                      command=self._save_settings).grid(row=1, column=1,
                                                        sticky="e")

    def _setting(self, parent, row, label, unit, value):
        parent.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(parent, text=label, text_color=T.TEXT, anchor="w",
                     font=T.font(ctk, 12)).grid(row=row, column=0, sticky="w",
                                                pady=7)
        entry = ctk.CTkEntry(parent, width=80, height=34, fg_color=T.INPUT,
                             border_color=T.BORDER, text_color=T.TEXT,
                             justify="center", font=T.font(ctk, 12))
        entry.insert(0, value)
        entry.grid(row=row, column=1, padx=8)
        ctk.CTkLabel(parent, text=unit, text_color=T.TEXT_FAINT, width=58,
                     anchor="w", font=T.font(ctk, 11)).grid(row=row, column=2,
                                                            sticky="w")
        return entry

    def _save_settings(self):
        self._apply_settings()
        messagebox.showinfo("Saved", "Settings written to config.json.")

    # ------------------------------------------------------------------
    # HELP

    def _build_help(self, page):
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(0, weight=1)
        box = ctk.CTkTextbox(page, wrap="word", fg_color=T.CARD,
                             corner_radius=T.R_CARD, border_width=1,
                             border_color=T.BORDER, text_color=T.TEXT_DIM,
                             font=T.font(ctk, 13), scrollbar_button_color=T.BORDER)
        box.grid(row=0, column=0, sticky="nsew")
        box.insert("1.0", HELP_TEXT)
        box.configure(state="disabled")

    # ==================================================================
    # badges / stats

    def _refresh_badges(self):
        total = len(self.cfg.accounts)
        on = sum(1 for v in self._account_vars.values() if v.get())
        self.targets_big.configure(text=f"{on}/{total} ACTIVE")
        self.targets_sub.configure(
            text="No accounts configured" if not total
            else f"{on} account(s) will receive posts")

        dry = bool(self.dry_var.get())
        self.pill.configure(
            text="●  DRY RUN MODE" if dry else "●  LIVE POSTING",
            fg_color=T.GREEN_DIM if dry else T.ORANGE)
        self.mode_card.configure(border_color=T.GREEN if dry else T.ORANGE)
        self.mode_label.configure(text="\U0001f5a5  Dry Run" if dry
                                  else "\U0001f5a5  Live")
        self.mode_sub.configure(
            text="Nothing will be posted" if dry else "Posts go out for real",
            text_color=T.GREEN if dry else T.ORANGE)
        self.sched_big.configure(
            text=f"{self.cfg.interval_min_seconds // 60}"
                 f"-{self.cfg.interval_max_seconds // 60} min")

        pending = len(self.db.pending_replies())
        self.chips["queue"].configure(text=str(pending))
        published = sum((s["posts"] or 0) for s in self.db.summary())
        self.total_big.configure(text=str(published))

        for plat, lbl in self._strip_labels.items():
            live = any(
                a.platform == plat
                and (self._account_vars[a.id].get()
                     if a.id in self._account_vars else a.enabled)
                for a in self.cfg.accounts
            )
            lbl.configure(text_color=T.PLATFORM[plat] if live else T.TEXT_FAINT)

    def _on_progress(self, stats):
        def update():
            for key in ("posted", "commented", "shared", "engaged", "skipped",
                        "failed"):
                self.chips[key].configure(text=str(getattr(stats, key)))
            done = stats.posted + stats.skipped + stats.failed
            self._draw_ring(done, stats.planned or done)
            self.progress_text.configure(text=f"{done} / {stats.planned or done}")
            if stats.planned:
                self.progress.set(min(1.0, done / stats.planned))
            self.standby.configure(text="⏳  " + stats.line())
        self.after(0, update)

    # ==================================================================
    # actions

    def _browse(self):
        path = filedialog.askdirectory(title="Select the content folder")
        if path:
            self.folder_entry.delete(0, "end")
            self.folder_entry.insert(0, path)

    def _scan(self):
        bundles = content.scan(self.folder_entry.get().strip())
        self._render_content(bundles)
        if bundles:
            b = bundles[0]
            self.cur_name.configure(text=os.path.basename(b.folder),
                                    text_color=T.TEXT)
            self.cur_detail.configure(
                text=f"{len(bundles)} bundle(s) ready\n"
                     f"{len(b.images)} image(s), "
                     f"{len(b.tags)} tag(s) on the first post")
        else:
            self.cur_name.configure(text="None", text_color=T.TEXT_DIM)
            self.cur_detail.configure(text="No bundles found in that folder")

    def _toggle_all(self, value):
        for var in self._account_vars.values():
            var.set(value)

    def _selected_account_ids(self):
        return [aid for aid, var in self._account_vars.items() if var.get()]

    def _apply_settings(self):
        def to_int(entry, default, lo=0, hi=100000):
            try:
                return max(lo, min(hi, int(float(entry.get().strip()))))
            except (ValueError, AttributeError):
                return default

        self.cfg.content_folder = self.folder_entry.get().strip() or "content"
        self.cfg.interval_min_seconds = to_int(self.min_entry, 30) * 60
        self.cfg.interval_max_seconds = to_int(self.max_entry, 90) * 60
        if self.cfg.interval_max_seconds < self.cfg.interval_min_seconds:
            self.cfg.interval_max_seconds = self.cfg.interval_min_seconds
        self.cfg.target_gap_seconds = to_int(self.gap_entry, 20)
        self.cfg.max_posts_per_run = to_int(self.cap_entry, 0)
        self.cfg.dry_run = bool(self.dry_var.get())
        self.cfg.image_host.provider = self.host_provider.get()
        self.cfg.image_host.base_url = self.host_base.get().strip()
        self.cfg.image_host.imgur_client_id = self.host_imgur.get().strip()

        for account in self.cfg.accounts:
            var = self._account_vars.get(account.id)
            if var is not None:
                account.enabled = bool(var.get())

        try:
            config.save_settings(self.cfg)
        except OSError as exc:
            log.get("gui").warning("Could not save settings: %s", exc)
        self._refresh_badges()

    def _reload_config(self):
        self.cfg = config.load(self.root_dir)
        self.folder_entry.delete(0, "end")
        self.folder_entry.insert(0, self.cfg.content_path)
        self._refresh_targets()
        self._refresh_badges()
        log.get("gui").info("Reloaded configuration (%d account(s))",
                            len(self.cfg.accounts))

    def _bulk_import(self):
        """Import a CSV of accounts, or offer to write the template first."""
        from . import bulk

        target = bulk.accounts_path(self.root_dir)
        path = filedialog.askopenfilename(
            title="Choose the account CSV",
            filetypes=[("CSV", "*.csv"), ("All files", "*.*")])
        if not path:
            if messagebox.askyesno(
                    "No file chosen",
                    "Write a blank template to fill in instead?\n\n"
                    "One row per account, one column per credential."):
                out = bulk.write_template(
                    os.path.join(self.root_dir, "accounts.template.csv"))
                _open_in_editor(out)
            return

        try:
            entries, problems = bulk.read_csv(path)
        except Exception as exc:
            messagebox.showerror("Could not read that file", str(exc))
            return

        if not entries:
            messagebox.showwarning(
                "Nothing importable",
                "No usable rows.\n\n" + "\n".join(
                    "line %d (%s): %s" % (line, aid, "; ".join(reasons))
                    for line, aid, reasons in problems[:10]))
            return

        # Merge against a copy first so the confirmation can state exactly
        # what will change before anything touches the file.
        preview = bulk.read_accounts(target)
        added, _replaced, skipped = bulk.merge_entries(preview, entries)
        if not added:
            messagebox.showinfo(
                "Nothing new",
                "All %d account(s) in that file are already configured."
                % len(skipped))
            return
        if not messagebox.askyesno(
                "Import %d account(s)?" % len(added),
                "Adding: %s\n\n"
                "Skipped, already present: %d\n"
                "Rejected as incomplete: %d\n\n"
                "Your current accounts.json is kept as accounts.json.bak."
                % (", ".join(added[:12]) + (" ..." if len(added) > 12 else ""),
                   len(skipped), len(problems))):
            return

        added, replaced, skipped, problems = bulk.import_csv(path, target)
        log.get("gui").info("Bulk imported %d account(s) from %s",
                            len(added), os.path.basename(path))
        self._reload_config()
        messagebox.showinfo(
            "Imported",
            "Added %d account(s).\n\n"
            "Press Test connections to check every token at once."
            % len(added))
    def _edit_accounts(self):
        path = os.path.join(self.root_dir, "accounts.json")
        if not os.path.isfile(path):
            example = os.path.join(self.root_dir, "accounts.example.json")
            if os.path.isfile(example) and messagebox.askyesno(
                    "Create accounts.json?",
                    "accounts.json does not exist yet.\n\nCreate it from "
                    "accounts.example.json now?"):
                with open(example, "r", encoding="utf-8") as src:
                    data = src.read()
                with open(path, "w", encoding="utf-8") as dst:
                    dst.write(data)
            else:
                return
        _open_in_editor(path)

    def _open_logs(self):
        _open_in_editor(os.path.join(self.cfg.log_path, "autopost.log"))

    # ---- background jobs ----

    def _busy(self, running, label=""):
        self.start_btn.configure(state="disabled" if running else "normal",
                                 text="RUNNING..." if running else "START")
        self.stop_btn.configure(state="normal" if running else "disabled")
        self.engine_badge.configure(
            text="● ACTIVE" if running else "● READY")
        if label:
            self.standby.configure(text="⏳  " + label)

    def _run_in_thread(self, fn, label):
        if self._worker and self._worker.is_alive():
            messagebox.showinfo("Busy", "A job is already running.")
            return
        self._apply_settings()
        self._stop_event = threading.Event()
        self._busy(True, label)

        def wrapper():
            engine = None
            try:
                engine = Engine(self.cfg, self.db, self._stop_event,
                                on_progress=self._on_progress)
                fn(engine)
            except Exception:
                log.get("gui").exception("Job failed")
            finally:
                if engine:
                    engine.close()
                self.after(0, lambda: self._busy(False))
                self.after(0, self._refresh_history)

        self._worker = threading.Thread(target=wrapper, daemon=True)
        self._worker.start()

    def _start(self):
        selected = self._selected_account_ids()
        if not selected:
            messagebox.showwarning(
                "No targets", "Tick at least one account on the Targets page.")
            self._show("targets")
            return
        if not self.dry_var.get() and not messagebox.askyesno(
                "Post for real?",
                f"This will publish to {len(selected)} account(s) for real.\n\n"
                "Turn Dry run back on if you only want a preview.\n\nContinue?"):
            return
        self._run_in_thread(lambda e: e.run(account_filter=selected),
                            "Publishing...")

    def _test(self):
        self._run_in_thread(lambda e: e.verify_all(), "Testing connections...")

    def _send_approved(self):
        if not self.db.approved_replies():
            messagebox.showinfo("Nothing to send",
                                "No replies have been approved yet.")
            return
        self._run_in_thread(lambda e: e.send_approved_actions(),
                            "Sending approved replies...")

    def _stop(self):
        self._stop_event.set()
        self.engine_badge.configure(text="● STOPPING")

    def _sync_reply_form(self):
        """Only a reply needs a draft; the rest act on the target as it is."""
        action = self.reply_action.get()
        is_reply = action == "reply"
        self.reply_draft_label.configure(
            text=("Draft comment" if is_reply else "Not used for " + action).upper())
        self.reply_draft.configure(state="normal" if is_reply else "disabled")
        self.reply_target.configure(
            placeholder_text="paste the account url or @handle"
            if action == "follow" else "paste the post url")

    def _resolve_target(self, account, text):
        """Ask the platform client to turn a URL into the id it expects.

        An empty answer from the client is a verdict, not a miss: it means the
        link is not one that platform recognises, so it must not be papered over
        with the generic scrape. That fallback is only for when no client could
        be built at all - the operator may not have filled in the credentials.
        """
        client = self.client_for(account)
        if client is not None:
            try:
                return client.resolve(text)
            except Exception:
                return ""
        return _post_id_from(text)

    def client_for(self, account):
        try:
            from . import platforms
            return platforms.build(account, self.cfg)
        except Exception:
            return None

    def _queue_reply(self):
        account = self.cfg.account(self.reply_account.get().split("  ")[0].strip())
        target = self.reply_target.get().strip()
        action = self.reply_action.get()
        draft = self.reply_draft.get("1.0", "end").strip() if action == "reply" else ""

        if account is None:
            messagebox.showwarning("Pick an account", "Select an account first.")
            return
        if not target:
            messagebox.showwarning("Incomplete", "The post id/url is required.")
            return
        if action == "reply" and not draft:
            messagebox.showwarning("Incomplete", "A reply needs a draft comment.")
            return

        # Say so now rather than letting it fail on send.
        client = self.client_for(account)
        if client is not None and action != "reply" and not client.can(action):
            messagebox.showwarning(
                "Not supported",
                "%s cannot %s through its API.\n\n%s" % (
                    account.label, action,
                    getattr(client, action)("").error or "No endpoint exists."))
            return

        target_id = (self._resolve_target(account, target)
                     if action != "follow" else target)
        if not target_id:
            messagebox.showwarning(
                "Unrecognised link",
                "That does not look like a %s post url." % account.platform)
            return

        if not self.db.queue_reply(account.platform, account.id, target_id,
                                   target, "", draft, action=action):
            messagebox.showinfo("Already queued",
                                "That %s is already in the queue." % action)
            return
        self.reply_target.delete(0, "end")
        if action == "reply":
            self.reply_draft.delete("1.0", "end")
        self._refresh_approvals()

    # ==================================================================

    def _drain_log(self):
        first = True
        try:
            while True:
                msg, level = self._log_queue.get_nowait()
                self.log_box.configure(state="normal")
                if first and self.log_box.get("1.0", "end").strip() == \
                        "Waiting for engine to start...":
                    self.log_box.delete("1.0", "end")
                first = False
                start = self.log_box.index("end-1c")
                self.log_box.insert("end", msg + "\n")
                if level in LEVEL_COLORS:
                    self.log_box.tag_add(level, start, f"{start} lineend")
                self.log_box.see("end")
                self.log_box.configure(state="disabled")
        except queue.Empty:
            pass
        self.after(200, self._drain_log)

    def _on_close(self):
        fb_busy = self._fb_frame is not None and not self._fb_frame.autotrivo_idle()
        if (self._worker and self._worker.is_alive()) or fb_busy:
            if not messagebox.askyesno("Quit?",
                                       "A job is still running. Stop it and quit?"):
                return
            self._stop_event.set()
            if fb_busy:
                # Closes the open ixBrowser profiles instead of orphaning them.
                try:
                    self._fb_frame.autotrivo_stop()
                except Exception:
                    pass
            if self._worker:
                self._worker.join(timeout=5)
        try:
            self.db.close()
        except Exception:
            pass
        self.destroy()

    def _logout(self):
        fb_busy = self._fb_frame is not None and not self._fb_frame.autotrivo_idle()
        if (self._worker and self._worker.is_alive()) or fb_busy:
            if not messagebox.askyesno("Log out?",
                                       "A job is still running. Stop it and log out?"):
                return
            self._stop_event.set()
            if fb_busy:
                try:
                    self._fb_frame.autotrivo_stop()
                except Exception:
                    pass
            if self._worker:
                self._worker.join(timeout=5)
        if not messagebox.askyesno("Log out?", "Sign out of your AutoTrivo account on this PC?"):
            return
        auth.clear_session(self.root_dir)
        try:
            self.db.close()
        except Exception:
            pass
        # Close the app; the operator signs in again next launch.
        self.destroy()


HELP_TEXT = """
  GETTING STARTED

  1.  Content page - point it at your content folder and press Scan.
      One subfolder per post, each holding images and a post.txt.

  2.  Targets page - press Reload after editing accounts.json, then tick
      the pages you want to publish to. Press Test connections to check
      every token at once.

  3.  Dashboard - leave Dry run ON and press START. Nothing is posted;
      the activity feed shows exactly what would happen, including the
      first comments and cross-shares.

  4.  When the preview looks right, switch Dry run OFF and press START.


  POST FILE FORMAT

      title: Headline used on Reddit and Tumblr
      link: https://your-site.com/article
      tags: #tag1 #tag2
      targets: facebook, threads, x, tumblr, reddit
      subreddits: yoursub, anothersub
      comment: Read the full article: {link} {tags}
      ---
      The caption goes here.

  Everything above --- is optional settings, everything below is the body.


  WHAT RUNS AUTOMATICALLY

  - Posting to every ticked account, on a randomised interval
  - The first comment on your own posts, carrying the link and hashtags
  - Cross-sharing your own posts between your accounts
  - Liking and reposting your own new posts from your other accounts on
    the same platform, listed as engage_with in accounts.json
  - Skipping anything already posted or engaged with, even after a restart

  Anything aimed at OTHER people - a reply, like, repost or follow - never
  fires automatically. It waits on the Approvals page until you approve it.


  WHAT EACH PLATFORM ALLOWS

                like     repost     follow    reply
      X          yes      yes        yes       yes
      Tumblr     yes      reblog     yes       no
      Reddit     upvote   no         yes       yes
      Threads    no       yes        no        yes
      Facebook   no       no         no        yes

  A "no" is an endpoint the platform does not publish, not a gap in this
  tool. Facebook's are all no, which is what the FB Engine page is for.
  Engagement has its own per_day cap in config.json, separate from posting.


  THINGS THAT CATCH PEOPLE OUT

  - Threads images need a public URL. Set image hosting on the Settings
    page, otherwise Threads image posts are skipped.
  - Threads tokens expire every 60 days. Refresh with
    tools/get_meta_tokens.py option 3.
  - X posting needs a paid API plan. The free tier is a few posts a month.
  - Reddit is the strictest. Keep the daily cap at 1-3 per account.

  Full setup instructions for all five platforms are in README.md.


  FB ENGINE  (the browser side)

  The other pages post through each platform's official API. The FB Engine
  page drives real Chrome profiles through ixBrowser instead, for the
  Facebook actions no API exposes - story views and reactions, page likes,
  friend requests, reels comments.

  1.  Open ixBrowser and make one profile per account, already logged in.
  2.  FB Engine -> Settings - set the ixBrowser local API port (53200).
  3.  FB Engine -> Profiles - list the profile IDs and how many browsers.
  4.  FB Engine -> Tasks - pick what each profile does.
  5.  FB Engine -> Assets - import the reference screenshots that task needs.
      Story View, Page Like and friend requests need none.
  6.  FB Engine -> Dashboard - press START and watch the activity log.

  START checks the profile IDs, page list, content mapping, text list and
  reference images the chosen task needs, and names whatever is missing
  before it opens a single browser.

  It runs independently of the API scheduler, so both can work at once.
  Its settings live in data/fbtool/, separate from config.json.
"""


def _post_id_from(text):
    """Pull a usable post id out of a pasted URL, else return it unchanged."""
    text = text.strip()
    if not text.startswith("http"):
        return text
    parts = [p for p in text.split("?")[0].rstrip("/").split("/") if p]
    for part in reversed(parts):
        if part and (part.isdigit() or part.isalnum()):
            return part
    return text


def _open_in_editor(path):
    if not os.path.exists(path):
        messagebox.showwarning("Not found", f"{path} does not exist yet.")
        return
    try:
        os.startfile(path)  # noqa: S606 - Windows only, intended
    except AttributeError:
        subprocess.Popen(["xdg-open", path])
    except OSError as exc:
        messagebox.showerror("Cannot open", str(exc))


class LoginWindow(ctk.CTk):
    """AutoTrivo account sign-in + license gate, shown before the dashboard."""

    def __init__(self, root_dir, result):
        super().__init__()
        self.root_dir = root_dir
        self.result = result           # filled with {'session', 'license'} on success
        self._busy = False

        self.title("AutoTrivo Social - Sign in")
        w, h = 440, 560
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 3)))
        self.resizable(False, False)
        ctk.set_appearance_mode("dark")
        self.configure(fg_color=T.BG)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        card = ctk.CTkFrame(self, fg_color=T.CARD, corner_radius=T.R_CARD,
                            border_width=1, border_color=T.BORDER)
        card.pack(fill="both", expand=True, padx=28, pady=28)

        ctk.CTkLabel(card, text="◉", text_color=T.GREEN,
                     font=T.font(ctk, 40, "bold")).pack(pady=(34, 4))
        ctk.CTkLabel(card, text="AutoTrivo Social", text_color=T.TEXT,
                     font=T.font(ctk, 22, "bold")).pack()
        ctk.CTkLabel(card, text="Sign in with your AutoTrivo account",
                     text_color=T.TEXT_DIM, font=T.font(ctk, 12)).pack(pady=(2, 24))

        ctk.CTkLabel(card, text="EMAIL", text_color=T.TEXT_FAINT,
                     font=T.font(ctk, 10, "bold"), anchor="w").pack(fill="x", padx=34)
        self.email = ctk.CTkEntry(card, height=42, fg_color=T.INPUT, border_color=T.BORDER,
                                  text_color=T.TEXT, placeholder_text="you@example.com")
        self.email.pack(fill="x", padx=34, pady=(4, 14))

        ctk.CTkLabel(card, text="PASSWORD", text_color=T.TEXT_FAINT,
                     font=T.font(ctk, 10, "bold"), anchor="w").pack(fill="x", padx=34)
        self.password = ctk.CTkEntry(card, height=42, show="•", fg_color=T.INPUT,
                                     border_color=T.BORDER, text_color=T.TEXT,
                                     placeholder_text="Your password")
        self.password.pack(fill="x", padx=34, pady=(4, 18))
        self.password.bind("<Return>", lambda _e: self._do_login())

        self.btn = ctk.CTkButton(card, text="Sign In", height=44, fg_color=T.GREEN_DIM,
                                 hover_color=T.GREEN_DARK, text_color="#04120C",
                                 font=T.font(ctk, 14, "bold"), command=self._do_login)
        self.btn.pack(fill="x", padx=34, pady=(4, 10))

        self.status = ctk.CTkLabel(card, text="", text_color=T.RED, font=T.font(ctk, 11),
                                   wraplength=340, justify="center")
        self.status.pack(fill="x", padx=34, pady=(2, 8))

        ctk.CTkLabel(card, text="Need a plan? Buy AutoTrivo Social in your dashboard at autotrivo.com",
                     text_color=T.TEXT_FAINT, font=T.font(ctk, 10),
                     wraplength=340, justify="center").pack(side="bottom", pady=(0, 22))

        self.after(120, self.email.focus_set)

    def _do_login(self):
        if self._busy:
            return
        email = self.email.get().strip()
        pwd = self.password.get()
        if not email or not pwd:
            self.status.configure(text="Enter your email and password.", text_color=T.AMBER)
            return
        self._busy = True
        self.btn.configure(state="disabled", text="Signing in...")
        self.status.configure(text="Verifying your account and license...", text_color=T.TEXT_DIM)
        threading.Thread(target=self._worker, args=(email, pwd), daemon=True).start()

    def _worker(self, email, pwd):
        try:
            session, lic = auth.login(email, pwd)
            self.after(0, lambda: self._on_success(session, lic))
        except ValueError as exc:
            msg = str(exc)
            self.after(0, lambda: self._on_error(msg))
        except Exception as exc:  # noqa: BLE001 - surface any unexpected failure
            msg = "Unexpected error: %s" % exc
            self.after(0, lambda: self._on_error(msg))

    def _on_success(self, session, lic):
        self.result["session"] = session
        self.result["license"] = lic
        self.destroy()

    def _on_error(self, msg):
        self._busy = False
        self.btn.configure(state="normal", text="Sign In")
        self.status.configure(text=msg, text_color=T.RED)


def main(root_dir):
    log.setup(os.path.join(root_dir, "logs"))
    T.apply(ctk, root_dir)

    # --- Platform login + per-tool license gate ---
    session = auth.load_session(root_dir)
    lic = auth.verify(session) if session else None
    if not lic:
        result = {}
        LoginWindow(root_dir, result).mainloop()
        session = result.get("session")
        lic = result.get("license")
        if not session:
            return  # window closed without a successful sign-in
        auth.save_session(root_dir, session)

    App(root_dir, session=session, license_info=lic).mainloop()
