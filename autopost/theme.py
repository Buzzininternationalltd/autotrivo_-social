"""Colour palette and type scale, matched to the AutoTrivo Control Center look.

Dark shell, mint-green accents, bordered cards, uppercase micro-labels.
Everything visual lives here so the whole UI can be retuned from one file.
"""

# ---- surfaces ----
BG          = "#0A0E13"   # window background
SIDEBAR     = "#0D1218"   # left navigation column
CARD        = "#111820"   # card background
CARD_HOVER  = "#161E28"
INPUT       = "#0C1218"   # entry / textbox wells
BORDER      = "#1C2632"   # default card border
BORDER_SOFT = "#161F29"

# ---- accents ----
GREEN       = "#00E08A"   # primary accent, big numbers, active state
GREEN_DIM   = "#0FB877"   # buttons
GREEN_DARK  = "#0A8F5C"   # button hover
GREEN_GLOW  = "#00FFA3"
ORANGE      = "#F0A030"   # highlighted / warning card border
RED         = "#E5534B"
AMBER       = "#D9A441"
BLUE        = "#3B9EFF"

# ---- text ----
TEXT        = "#E6EDF3"
TEXT_DIM    = "#8B97A6"
TEXT_FAINT  = "#5A6675"

# ---- platform brand colours (top strip + target badges) ----
PLATFORM = {
    "facebook": "#1877F2",
    "threads":  "#A855F7",
    "x":        "#9AA4B2",
    "tumblr":   "#4A7FB5",
    "reddit":   "#FF4500",
}

PLATFORM_LABEL = {
    "facebook": "Facebook",
    "threads":  "Threads",
    "x":        "X",
    "tumblr":   "Tumblr",
    "reddit":   "Reddit",
}

# ---- radii ----
R_CARD   = 12
R_BUTTON = 8
R_PILL   = 20

FAMILY = "Segoe UI"
MONO = "Consolas"


def font(ctk, size=13, weight="normal", mono=False):
    return ctk.CTkFont(family=MONO if mono else FAMILY, size=size, weight=weight)


def card(ctk, parent, border=BORDER, **kw):
    """A standard bordered panel."""
    kw.setdefault("fg_color", CARD)
    kw.setdefault("corner_radius", R_CARD)
    kw.setdefault("border_width", 1)
    kw.setdefault("border_color", border)
    return ctk.CTkFrame(parent, **kw)


def micro(ctk, parent, text, color=TEXT_DIM):
    """The small uppercase label that heads every card."""
    return ctk.CTkLabel(
        parent, text=text.upper(), text_color=color,
        font=ctk.CTkFont(family=FAMILY, size=10, weight="bold"),
    )


def apply(ctk, root_dir=None):
    """Install the shared CustomTkinter theme.

    Call once, before any widget is created. The JSON carries the same palette
    defined above, so widgets that don't set colours explicitly - option menus,
    switches, radio buttons, the FB Engine page - still match the dashboard
    instead of falling back to CustomTkinter's stock blue.
    """
    ctk.set_appearance_mode("dark")
    import os
    import sys

    base = getattr(sys, "_MEIPASS", None) or root_dir or os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, "autotrivo_theme.json")
    if not os.path.isfile(path):
        return False
    try:
        ctk.set_default_color_theme(path)
        return True
    except Exception:
        return False
