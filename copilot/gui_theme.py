"""The window's look (copilot/gui.py): a dark theme for ttk, the header banner, the race chips
of each player's row, the difficulty meter and the hover tips, all drawn with Tk itself (no
image files, no new dependency).

The race emblems are simple shapes drawn here (a shield, a crystal, claw marks, a question
mark) in each race's color, not Blizzard's artwork; a picture Steven puts in images/ (official
art he chose, copilot/images.py) takes an emblem's place while the window's emblems switch says
pictures, and the header shows the copilot's icon, drawn from StarCraft II's in his install
(copilot/app_icon.py). Sizes are in points
(`unit` = pixels per point), so the window keeps its proportions on a scaled (Retina) display.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

BG = "#0b1724"  # the window
PANEL = "#12243a"  # the two panels
FIELD = "#1a3150"  # dropdowns, buttons, entries
BORDER = "#2b4a6e"
FG = "#e8f0f8"
MUTED = "#8ea5be"
ACCENT = "#3db4ff"
ACCENT_DARK = "#1d7fc0"
LOG_BG = "#08121c"
LOG_FG = "#cfe3f5"
FONT = "Segoe UI"
# the start window's two sides (deviation 352): ours in the accent blue, the enemy's red
OURS = ACCENT
ENEMY = "#ef6a5a"
TIP_BG = "#0f2236"

RACE_COLORS = {"terran": "#4f93e6", "protoss": "#e9bb34", "zerg": "#b35fe0", "random": "#9fb0c2"}
# an assist's chosen value (copilot/assists.py): on / auto green, remind amber, off red
VALUE_COLORS = {"on": "#3ccf6e", "auto": "#3ccf6e", "remind": "#e6c13b", "off": "#e8705f"}
# VeryEasy ... VeryHard from green to red; the three cheating levels purple
LEVEL_COLORS = (
    "#3ccf6e",
    "#78d64f",
    "#b4da3c",
    "#e6d23b",
    "#efa83a",
    "#ee7b3a",
    "#e64a3a",
    "#b65cf0",
    "#9a4ee2",
    "#7d40d2",
)


def mix(color: str, other: str, share: float) -> str:
    """`color` moved `share` (0..1) of the way to `other`."""
    a = [int(color[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in zip(a, b, strict=True))


def points(root: Any) -> float:
    """Pixels per point on this display (1.33 at 96 dpi, 2.67 at 192 dpi)."""
    return float(root.winfo_fpixels("1p"))


def apply_theme(root: Any) -> Any:
    """ttk's clam theme in the dark colors above; returns the Style."""
    from tkinter import ttk

    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(background=BG)
    style.configure(
        ".",
        background=BG,
        foreground=FG,
        fieldbackground=FIELD,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        troughcolor=BG,
        selectbackground=ACCENT_DARK,
        selectforeground="#ffffff",
        insertcolor=FG,
        font=(FONT, 10),
    )
    style.configure("Panel.TFrame", background=PANEL)
    style.configure("TLabel", background=BG, foreground=FG)
    style.configure("Panel.TLabel", background=PANEL, foreground=FG)
    style.configure("Muted.TLabel", background=PANEL, foreground=MUTED)
    style.configure("Title.TLabel", background=PANEL, foreground=FG, font=(FONT, 12, "bold"))
    style.configure("Section.TLabel", background=PANEL, foreground=ACCENT, font=(FONT, 9, "bold"))
    style.configure("Headline.TLabel", background=BG, foreground=FG, font=(FONT, 11, "bold"))
    style.configure("Status.TLabel", background=BG, foreground=MUTED)
    arrow = max(12, int(9 * points(root)))  # the clam arrow is tiny on a scaled display
    style.configure(
        "TCombobox",
        arrowcolor=FG,
        arrowsize=arrow,
        background=FIELD,
        lightcolor=FIELD,
        darkcolor=FIELD,
        padding=4,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("disabled", PANEL), ("readonly", FIELD)],
        foreground=[("disabled", MUTED), ("readonly", FG)],
        selectbackground=[("readonly", FIELD)],
        selectforeground=[("readonly", FG)],
        arrowcolor=[("disabled", MUTED)],
        background=[("active", FIELD), ("readonly", FIELD)],
    )
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT_DARK)
    root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))
    style.configure("TButton", background=FIELD, foreground=FG, padding=(12, 5))
    style.map(
        "TButton",
        background=[("disabled", PANEL), ("pressed", ACCENT_DARK), ("active", "#24476d")],
        foreground=[("disabled", MUTED)],
    )
    style.configure(
        "Start.TButton",
        background=ACCENT,
        foreground="#04121f",
        bordercolor=ACCENT,
        font=(FONT, 13, "bold"),
        padding=(30, 10),
    )
    style.map(
        "Start.TButton",
        background=[("disabled", BORDER), ("pressed", ACCENT_DARK), ("active", "#73cbff")],
        foreground=[("disabled", MUTED)],
    )
    style.configure("TEntry", fieldbackground=FIELD, foreground=FG)
    style.map("TEntry", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", FG)])
    style.configure(
        "Vertical.TScrollbar",
        background=FIELD,
        troughcolor=LOG_BG,
        bordercolor=LOG_BG,
        lightcolor=FIELD,
        darkcolor=FIELD,
        arrowcolor=FG,
        arrowsize=arrow,
    )
    style.map("Vertical.TScrollbar", background=[("active", BORDER)])
    # the tabs: Game | Assists
    style.configure("TNotebook", background=BG, bordercolor=BORDER, tabmargins=(0, 0, 0, 0))
    style.configure(
        "TNotebook.Tab",
        background=BG,
        foreground=MUTED,
        bordercolor=BORDER,
        lightcolor=BG,
        padding=(16, 4),
        font=(FONT, 10, "bold"),
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PANEL), ("active", FIELD)],
        foreground=[("selected", FG), ("active", FG)],
        lightcolor=[("selected", PANEL)],
    )
    # an assist's values: one button each (radio buttons drawn as segments), the chosen one in
    # its value's color: On.Seg.Toolbutton, Remind.Seg.Toolbutton...
    # Mode.Seg.Toolbutton: the start window's switches (the 2v2 ally, the language, the race
    # emblems) in the accent color
    for value, color in {**VALUE_COLORS, "mode": ACCENT}.items():
        name = f"{value.capitalize()}.Seg.Toolbutton"
        style.configure(
            name,
            background=FIELD,
            foreground=MUTED,
            bordercolor=BORDER,
            lightcolor=FIELD,
            darkcolor=FIELD,
            # the switches narrower: the 2v2 ally's is a player's name (deviation 352)
            padding=(5, 1) if value == "mode" else (9, 1),
            anchor="center",
            font=(FONT, 9),
        )
        style.map(
            name,
            background=[
                ("disabled", "selected", mix(color, PANEL, 0.55)),
                ("selected", color),
                ("disabled", PANEL),
                ("active", "#24476d"),
            ],
            foreground=[("selected", "#04121f"), ("disabled", MUTED), ("active", FG)],
            relief=[("selected", "flat"), ("!selected", "flat")],
        )
    # the start window's side cards (deviation 352): each side's title in its color, the small
    # column words over the computers' rows, a + (dim when it would change the map: it still
    # works) and a x
    style.configure("Ours.TLabel", background=PANEL, foreground=OURS, font=(FONT, 10, "bold"))
    style.configure("Enemy.TLabel", background=PANEL, foreground=ENEMY, font=(FONT, 10, "bold"))
    for name, color in (("Add.TButton", ACCENT), ("Switch.Add.TButton", MUTED)):
        style.configure(name, foreground=color, padding=(8, 0), font=(FONT, 9, "bold"))
        style.map(
            name,
            foreground=[("disabled", mix(MUTED, PANEL, 0.45)), ("active", "#ffffff")],
            background=[("disabled", PANEL), ("pressed", ACCENT_DARK), ("active", "#24476d")],
        )
    style.configure("Remove.TButton", foreground=MUTED, padding=(6, 0), font=(FONT, 9))
    style.map(
        "Remove.TButton",
        foreground=[("disabled", mix(MUTED, PANEL, 0.45)), ("active", "#ffffff")],
        background=[("disabled", PANEL), ("pressed", mix(ENEMY, PANEL, 0.4)), ("active", ENEMY)],
    )
    # the folded command line's "Command >" (a small line that opens something)
    style.configure("Fold.TLabel", background=BG, foreground=MUTED, font=(FONT, 8))
    style.configure("FoldHover.TLabel", background=BG, foreground=ACCENT, font=(FONT, 8))
    style.configure("Changed.TLabel", background=PANEL, foreground=ACCENT)  # an assist changed
    style.configure("Small.TLabel", background=PANEL, foreground=MUTED, font=(FONT, 8))
    # a Small line that opens something: under the mouse it looks like a link
    style.configure("Link.TLabel", background=PANEL, foreground=ACCENT, font=(FONT, 8, "underline"))
    # a Small line that is an offer (download the official emblems): in the accent color at once
    style.configure("Offer.TLabel", background=PANEL, foreground=ACCENT, font=(FONT, 8))
    return style


class Header:
    """The banner across the top: a dark-blue gradient, the icon when there is one (`logo`, a
    PhotoImage at most LOGO_POINTS high: images/icon.png or StarCraft II's), the title, a line
    under it."""

    LOGO_POINTS = 40

    def __init__(self, parent: Any, unit: float, subtitle: str, logo: Any = None) -> None:
        import tkinter as tk

        self.unit, self.subtitle, self.logo = unit, subtitle, logo
        self.canvas = tk.Canvas(parent, height=int(50 * unit), highlightthickness=0, bg=BG)
        self.canvas.bind("<Configure>", lambda e: self.draw(e.width))

    def draw(self, width: int) -> None:
        c, u = self.canvas, self.unit
        c.delete("all")
        height = int(50 * u)
        bands = 60
        for i in range(bands):  # left to right: deep navy -> steel blue -> navy
            share = 1 - abs(i / (bands - 1) * 2 - 1)
            color = mix("#0d2033", "#17496f", share * 0.9)
            c.create_rectangle(
                i * width / bands, 0, (i + 1) * width / bands + 1, height, fill=color, width=0
            )
        c.create_rectangle(0, height - 2 * u, width, height, fill=ACCENT, width=0)
        left = 16 * u
        if self.logo is not None:
            c.create_image(left, height / 2 - u, image=self.logo, anchor="w")
            left += self.logo.width() + 10 * u
        c.create_text(
            left, 20 * u, text="SC2 COPILOT", anchor="w", fill="#ffffff", font=(FONT, 19, "bold")
        )
        c.create_text(
            left + u, 37 * u, text=self.subtitle, anchor="w", fill="#a9c7e4", font=(FONT, 10)
        )


class RaceChip:
    """One small clickable race chip of a player's row (deviation 352): its emblem (or
    `pictures`: Steven's image as PhotoImages, as it is and faded for a disabled chip, while
    `show_picture`: the window's emblems switch) and its name; the chosen one in its race's
    color. A disabled chip (a game runs, or a race this player does not play: the teammate's
    Zerg) is faded. `width`: in points, its name in the window's language fitting."""

    HEIGHT = 19  # points
    PICTURE = (16, 16)  # points: the box a picture is fitted to
    ICON = 18  # points: the emblem's room at the left

    def __init__(
        self,
        parent: Any,
        race: str,
        unit: float,
        on_click: Callable[[str], None],
        pictures: tuple[Any, Any] | None = None,
        name: str | None = None,
        width: float = 60,
    ):
        """`name`: the race's word on it (the window's language; "Terran" by default)."""
        import tkinter as tk

        self.race, self.unit, self.pictures, self.width = race, unit, pictures, width
        self.name = name or race.capitalize()
        self.selected, self.enabled, self.hover = False, True, False
        self.show_picture = True  # its picture, when it has one; False: the drawn emblem
        self.canvas = tk.Canvas(
            parent,
            width=int(width * unit),
            height=int(self.HEIGHT * unit),
            highlightthickness=0,
            bg=PANEL,
            cursor="hand2",
        )
        self.on_click = on_click
        self.canvas.bind("<Button-1>", lambda _e: self.click())
        self.canvas.bind("<Enter>", lambda _e: self._hover(True))
        self.canvas.bind("<Leave>", lambda _e: self._hover(False))
        self.draw()

    def click(self) -> None:
        self.on_click(self.race)

    def _hover(self, on: bool) -> None:
        self.hover = on
        self.draw()

    def set(self, selected: bool, enabled: bool, picture: bool = True) -> None:
        """Chosen or not, clickable or not, its picture or the drawn emblem."""
        self.selected, self.enabled, self.show_picture = selected, enabled, picture
        self.canvas.configure(cursor="hand2" if enabled else "arrow")
        self.draw()

    def draw(self) -> None:
        c, u = self.canvas, self.unit
        c.delete("all")
        w, h = self.width * u, self.HEIGHT * u
        color = RACE_COLORS[self.race]
        if not self.enabled:
            color = mix(color, PANEL, 0.6)
        fill = mix(PANEL, color, 0.25) if self.selected else FIELD
        if self.hover and self.enabled and not self.selected:
            fill = mix(FIELD, color, 0.15)
        outline = color if self.selected else BORDER
        thick = 1.6 * u if self.selected else 1 * u
        c.create_rectangle(
            thick, thick, w - thick, h - thick, fill=fill, outline=outline, width=thick
        )
        middle = (self.ICON / 2 + 2) * u
        if self.pictures is not None and self.show_picture:
            image = self.pictures[0] if self.enabled else self.pictures[1]
            c.create_image(middle, h / 2, image=image)
        else:
            emblem(c, self.race, middle, h / 2, h * 0.27, color, fill)
        name_color = FG if self.selected and self.enabled else MUTED
        if not self.enabled:
            name_color = mix(MUTED, PANEL, 0.45)
        weight = "bold" if self.selected else "normal"
        c.create_text(
            (self.ICON + 3) * u,
            h / 2,
            text=self.name,
            anchor="w",
            fill=name_color,
            font=(FONT, 9, weight),
        )


def emblem(c: Any, race: str, x: float, y: float, r: float, color: str, back: str) -> None:
    """Simple shapes drawn for each race (not the game's logos)."""
    light = mix(color, "#ffffff", 0.55)
    if race == "terran":  # a shield with two bars
        c.create_polygon(
            x - r, y - r * 0.85, x + r, y - r * 0.85, x + r * 0.85, y + r * 0.35, x, y + r,
            x - r * 0.85, y + r * 0.35, fill=color, outline=light, width=max(1, r * 0.08),
        )  # fmt: skip
        for dy in (-0.38, 0.02):
            c.create_rectangle(
                x - r * 0.55, y + r * dy, x + r * 0.55, y + r * (dy + 0.2), fill=back, width=0
            )
    elif race == "protoss":  # a crystal
        c.create_polygon(
            x, y - r * 1.05, x + r * 0.75, y, x, y + r * 1.05, x - r * 0.75, y,
            fill=color, outline=light, width=max(1, r * 0.08),
        )  # fmt: skip
        c.create_polygon(
            x, y - r * 0.5, x + r * 0.33, y, x, y + r * 0.5, x - r * 0.33, y, fill=light, width=0
        )
    elif race == "zerg":  # three claw marks
        for dx in (-0.6, 0.0, 0.6):
            x0 = x + r * dx - r * 0.2
            c.create_line(
                x0, y - r, x0 + r * 0.42, y - r * 0.1, x0 + r * 0.18, y + r,
                fill=color, width=r * 0.26, smooth=True, capstyle="round",
            )  # fmt: skip
    else:  # random: a question mark in a ring
        c.create_oval(x - r, y - r, x + r, y + r, outline=color, width=max(2, r * 0.14))
        c.create_text(x, y, text="?", fill=color, font=(FONT, max(8, int(r / 1.1)), "bold"))


class LevelMeter:
    """Ten segments, one a difficulty level, lit up to the chosen one. `cell`: points from one
    segment to the next (the start window's rows: a narrow one)."""

    def __init__(self, parent: Any, unit: float, cell: float = 9) -> None:
        import tkinter as tk

        self.unit, self.cell = unit, cell
        self.canvas = tk.Canvas(
            parent,
            width=int(10 * cell * unit),
            height=int(12 * unit),
            highlightthickness=0,
            bg=PANEL,
        )
        self.level = 0

    def set(self, level: int) -> None:
        """`level`: 0 (VeryEasy) .. 9 (CheatInsane)."""
        self.level = level
        c, u, cell = self.canvas, self.unit, self.cell
        c.delete("all")
        for i, color in enumerate(LEVEL_COLORS):
            fill = color if i <= level else mix(FIELD, color, 0.12)
            x = i * cell * u
            c.create_rectangle(x, 2 * u, x + (cell - 2) * u, 10 * u, fill=fill, width=0)


class Tip:
    """A short line under a widget while the mouse is over it (why a + is greyed, what it
    makes), after DELAY_MS; `text` "": none. Its own small window, ending at the widget's
    right edge (the + and the x are at a card's right)."""

    DELAY_MS = 350

    def __init__(self, widget: Any, text: str = "") -> None:
        self.widget, self.text = widget, text
        self.top: Any = None
        self.job: Any = None
        widget.bind("<Enter>", lambda _e: self.enter(), add="+")
        widget.bind("<Leave>", lambda _e: self.hide(), add="+")
        widget.bind("<ButtonPress>", lambda _e: self.hide(), add="+")

    def enter(self) -> None:
        self.hide()
        if self.text:
            self.job = self.widget.after(self.DELAY_MS, self.show)

    def show(self) -> None:
        """At once (the tests, a screenshot); nothing without text."""
        import tkinter as tk

        self.job = None
        if not self.text or self.top is not None or not self.widget.winfo_exists():
            return
        top = self.top = tk.Toplevel(self.widget)
        top.wm_overrideredirect(True)
        top.configure(background=BORDER)
        unit = points(top)
        tk.Label(
            top,
            text=self.text,
            background=TIP_BG,
            foreground=FG,
            font=(FONT, 9),
            justify="left",
            wraplength=int(260 * unit),
            padx=int(6 * unit),
            pady=int(3 * unit),
        ).pack(padx=1, pady=1)
        top.update_idletasks()
        w = self.widget
        x = w.winfo_rootx() + w.winfo_width() - top.winfo_reqwidth()
        y = w.winfo_rooty() + w.winfo_height() + int(2 * unit)
        top.wm_geometry(f"+{max(0, x)}+{y}")

    def hide(self) -> None:
        if self.job is not None:
            self.widget.after_cancel(self.job)
            self.job = None
        if self.top is not None:
            self.top.destroy()
            self.top = None


class Scrolled:
    """A page whose content scrolls up and down when the room it gets is shorter than the
    content: each tab of the start window (2026-11-30: the Assists tab had grown taller than
    the screen, and the window with it, so Start was cut off). Put the content in `inner`; the
    scrollbar shows only while the content does not fit, and the mouse wheel scrolls it while
    the pointer is over it (a dropdown keeps its own wheel).

    `follow`: the page asks for its content's whole height (the Game tab, shown whole when the
    screen has room); else it asks for none and takes the room the other tabs ask for (the
    Assists tab, which would otherwise make the window as tall as itself). `step`: pixels a
    wheel notch scrolls."""

    def __init__(self, parent: Any, *, follow: bool, step: int, padding: Any = 0) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.follow = follow
        self.frame = ttk.Frame(parent)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(
            self.frame,
            height=1,
            highlightthickness=0,
            borderwidth=0,
            background=BG,
            yscrollincrement=max(1, step),
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.bar = ttk.Scrollbar(self.frame, orient="vertical", command=self.canvas.yview)
        self.bar.grid(row=0, column=1, sticky="ns")
        self.bar.grid_remove()
        # the scrollbar's room is kept while it is hidden: the page is as wide either way, so
        # the bar coming and going never rewraps the content (2026-12-08, the window jittered)
        self.frame.columnconfigure(1, minsize=int(self.bar.winfo_reqwidth()))
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.inner = ttk.Frame(self.canvas, padding=padding)
        self.item = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self.layout, add="+")
        self.canvas.bind("<Configure>", self.layout, add="+")
        self.frame.winfo_toplevel().bind("<MouseWheel>", self.wheel, add="+")

    def fits(self) -> bool:
        """The whole content is in view (nothing to scroll)."""
        return int(self.inner.winfo_reqheight()) <= int(self.canvas.winfo_height()) + 1

    def layout(self, _event: Any = None) -> None:
        """The view as wide as the content asks (wider: the content stretches), the scrolled
        area as tall as the content, the scrollbar while it does not fit."""
        width, height = self.inner.winfo_reqwidth(), self.inner.winfo_reqheight()
        across = max(width, self.canvas.winfo_width())
        self.canvas.itemconfigure(self.item, width=across)
        self.canvas.configure(width=width, scrollregion=(0, 0, across, height))
        if self.follow:
            self.canvas.configure(height=height)
        if self.fits():
            self.bar.grid_remove()
            self.canvas.yview_moveto(0)
        else:
            self.bar.grid()

    def wheel(self, event: Any) -> None:
        """A wheel notch over this page (not over a dropdown) scrolls it."""
        import tkinter as tk

        try:
            over = self.frame.winfo_containing(event.x_root, event.y_root)
            page = str(self.frame)
            if over is None or not (str(over) == page or str(over).startswith(page + ".")):
                return
            if over.winfo_class() == "TCombobox" or self.fits():
                return
        except (tk.TclError, KeyError):  # a page of a window built again (another language)
            return
        self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
