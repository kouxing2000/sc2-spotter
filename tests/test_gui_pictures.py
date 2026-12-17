"""`copilot gui` (copilot/gui.py), part two: Steven's own pictures in images/ on the window (the
race chips of every player's row, the window's icon and logo), the race emblems switch (Steven,
2026-12-03: "种族卡片上的图案一键切换"; on the Assists tab since deviation 352) and the
official emblems' download (Steven, 2026-12-04: "one button
to let user agree to download and use it, we don't hardcode"; copilot/official_emblems.py, never
the network here). The rest of the window: tests/test_gui.py and test_gui_assists_layout.py;
the helpers and how the windows are built: tests/fakes_gui.py."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fakes_gui import (
    a_picture,
    fresh_root,
    guard_game_run,
    label_texts,
    make_window,
    melee_maps,
    shared_tk,
    switched,
)

from copilot import gui
from copilot.gui import LauncherWindow
from copilot.launcher import Choices, load_last


@pytest.fixture(autouse=True)
def no_game_from_a_test(monkeypatch: pytest.MonkeyPatch) -> None:
    guard_game_run(monkeypatch)  # fakes_gui.py says why


@pytest.fixture(scope="module")
def tk_app() -> Iterator[Any]:
    yield from shared_tk()


@pytest.fixture
def root(tk_app: Any) -> Iterator[Any]:
    yield from fresh_root(tk_app)


@pytest.fixture
def maps_dir(tmp_path: Path) -> Path:
    return melee_maps(tmp_path)


def race_pictures(tmp_path: Path, *races: str) -> Path:
    folder = tmp_path / "images"
    folder.mkdir(exist_ok=True)
    for race in races:
        (folder / f"{race}.png").write_bytes(a_picture().png())
    return folder


def card_shows(card: Any) -> str:
    """What a race card shows: "picture" (an image on its canvas) or "drawn" (the emblem's
    shapes, no image)."""
    kinds = [card.canvas.type(i) for i in card.canvas.find_all()]
    if "image" in kinds:
        return "picture"
    assert {"polygon", "line", "oval"} & set(kinds), kinds  # the emblem is there
    return "drawn"


def every_card(window: LauncherWindow) -> dict[str, list[str]]:
    """What each row's race chips show, by the row (race, ally, vs, vs2...)."""
    return {key: [card_shows(c) for c in cards] for key, cards in window.cards.items()}


def everywhere(window: LauncherWindow, shows: list[str]) -> dict[str, list[str]]:
    """every_card when every row's chips show `shows`."""
    return dict.fromkeys(window.cards, shows)


def shown(card: Any) -> list[str]:
    """The images on a race card's canvas."""
    canvas = card.canvas
    return [canvas.itemcget(i, "image") for i in canvas.find_all() if canvas.type(i) == "image"]


# ---------------------------------------------------------------- the race cards' pictures


def test_one_click_switches_every_race_card(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """A race's picture replaces its drawn emblem, fitted to the card (one that is not a PNG is
    skipped: the emblem stays). Pictures by default when there are any; a click on drawn puts
    the emblems on every chip (every player's row) at once, a click on pictures brings
    them back; a race with no picture stays drawn either way. Each click is kept in
    start-last.json at once. While a game runs the switch still works and the pictures fade
    with the cards."""
    folder = race_pictures(tmp_path, "terran", "protoss")
    (folder / "zerg.png").write_bytes(b"not a png")  # skipped: the emblem stays
    window = make_window(root, maps_dir, tmp_path)
    assert set(window.race_pictures) == {"terran", "protoss"}
    protoss = window.cards["race"][1]
    assert protoss.race == "protoss" and protoss.pictures is not None
    assert protoss.pictures[0].width() <= int(gui.RaceChip.PICTURE[0] * window.unit)
    assert shown(protoss) == [str(protoss.pictures[0])]  # no game runs: not faded
    assert window.cards["race"][2].pictures is None  # zerg: drawn
    buttons = window.emblems_buttons
    assert window.emblems.get() == "pictures" and window.emblems_hint is None
    assert not any(b.instate(["disabled"]) for b in buttons.values())
    with_pictures = ["picture", "picture", "drawn", "drawn"]  # terran protoss zerg random
    assert every_card(window) == everywhere(window, with_pictures)
    buttons["drawn"].invoke()  # what a click on it runs
    assert every_card(window) == everywhere(window, ["drawn"] * 4)
    assert load_last(tmp_path / "last.json")["emblems"] == "drawn"
    terran = window.cards["race"][0]
    terran._hover(True)  # redrawn under the mouse: still drawn
    assert card_shows(terran) == "drawn"
    window.pick_race(window.race, "protoss")  # another race: the cards stay drawn
    assert every_card(window)["race"] == ["drawn"] * 4
    buttons["pictures"].invoke()
    assert every_card(window) == everywhere(window, with_pictures)
    assert load_last(tmp_path / "last.json")["emblems"] == "pictures"
    window.start()  # a game runs: the switch still works, the pictures fade with the cards
    assert not buttons["drawn"].instate(["disabled"])
    buttons["drawn"].invoke()
    assert every_card(window)["race"] == ["drawn"] * 4
    buttons["pictures"].invoke()
    assert terran.pictures is not None
    assert shown(terran) == [str(terran.pictures[1])]  # faded


def test_the_emblems_choice_is_remembered(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """Saved: opens drawn; a game started keeps it; the language switch carries it. An old
    start-last.json without it, or a value it does not know: the pictures."""
    from copilot.launcher import save_last

    race_pictures(tmp_path, "zerg")
    last = tmp_path / "last.json"
    save_last(Choices("terran", "zerg", "Hard", "Air", "Simple64", language="en"), last)
    first = make_window(root, maps_dir, tmp_path)
    assert first.emblems.get() == "pictures"  # an old file
    first.emblems_buttons["drawn"].invoke()
    window = make_window(root, maps_dir, tmp_path)  # opened again
    assert window.emblems.get() == "drawn"
    assert every_card(window)["vs"] == ["drawn"] * 4
    window.start()  # the game's choices saved: the emblems stay
    assert load_last(last)["emblems"] == "drawn"
    window.finish(0)
    chinese = switched(window, "zh")
    assert chinese.emblems.get() == "drawn" and every_card(chinese)["vs"] == ["drawn"] * 4
    last.write_text(json.dumps({"emblems": "sparkly"}), encoding="utf-8")
    assert make_window(root, maps_dir, tmp_path).emblems.get() == "pictures"


OFFER = "Download the official emblems from Blizzard's site"


def test_no_race_picture_greys_the_switch_and_offers_the_official_ones(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """images/ without a race picture (icon.png and a map's do not count): the switch greyed
    on drawn, a click on it does nothing; a small line names the four files, and a click on
    it opens the folder in Explorer (made first when it is not there). The offer to download
    the official emblems shows above that line while one of terran, protoss, zerg has no
    picture (random has no official one); with them all, neither."""
    from copilot.ui_text import ui_words

    opened: list[Path] = []
    monkeypatch.setattr(gui.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(gui.subprocess, "Popen", lambda *a, **k: pytest.fail("not Notepad"))
    images_dir = tmp_path / "images"
    assert not images_dir.exists()
    window = make_window(root, maps_dir, tmp_path)
    buttons = window.emblems_buttons
    assert label_texts(buttons["drawn"].master) == ["RACE EMBLEMS", "drawn", "pictures"]
    assert window.emblems.get() == "drawn"
    assert all(b.instate(["disabled"]) for b in buttons.values())
    buttons["pictures"].invoke()  # greyed: nothing
    assert window.emblems.get() == "drawn" and not (tmp_path / "last.json").exists()
    assert every_card(window) == everywhere(window, ["drawn"] * 4)
    hint = window.emblems_hint
    assert hint is not None and str(hint.cget("cursor")) == "hand2"
    text = str(hint.cget("text"))
    assert all(f"{race}.png" in text for race in ("terran", "protoss", "zerg", "random"))
    assert "images\\" in text and text.isascii()  # the English has no Chinese in it
    offer = window.offer_link
    assert offer is not None and str(offer.cget("text")) == OFFER
    assert str(offer.cget("cursor")) == "hand2"
    assert offer.master is hint.master  # one place under the cards
    assert int(offer.grid_info()["row"]) < int(hint.grid_info()["row"])
    hint.event_generate("<Button-1>")  # a click on it
    assert opened == [images_dir] and images_dir.is_dir()
    window.set_inputs(False)  # a game ran: still greyed after it
    window.set_inputs(True)
    assert all(b.instate(["disabled"]) for b in buttons.values())
    (images_dir / "icon.png").write_bytes(a_picture().png())  # not a race's
    assert make_window(root, maps_dir, tmp_path).emblems_hint is not None
    race_pictures(tmp_path, "random")
    window = make_window(root, maps_dir, tmp_path)  # reopened with one: no hint, switch on
    assert window.emblems_hint is None and window.emblems.get() == "pictures"
    assert every_card(window)["race"] == ["drawn", "drawn", "drawn", "picture"]
    assert window.offer_link is not None  # no official picture yet: the offer alone
    race_pictures(tmp_path, "terran", "random")
    window = make_window(root, maps_dir, tmp_path)  # one of the three: still offered
    assert window.offer_link is not None and window.emblems_hint is None
    race_pictures(tmp_path, "terran", "protoss", "zerg")
    window = make_window(root, maps_dir, tmp_path)
    assert window.offer_link is None and window.emblems_hint is None
    assert ui_words("zh")("gui_official_offer") == "从暴雪官网下载官方种族图标"


# ---------------------------------------------------------------- the official emblems


class StubDownload:
    """The window's fetch_emblems: writes the official races' pictures (made up) into the
    folder, or raises `error`; notes the folder and the thread it ran on."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error
        self.calls: list[tuple[Path, str]] = []

    def __call__(self, folder: Path) -> Any:
        import threading

        from copilot.official_emblems import Downloaded

        self.calls.append((folder, threading.current_thread().name))
        if self.error is not None:
            raise self.error
        done = Downloaded()
        for race in ("terran", "protoss", "zerg"):
            path = folder / f"{race}.png"
            if path.exists():
                done.kept.append(path)
                continue
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(a_picture(64, 64).png())
            done.written.append(path)
        return done


def answer_dialog(monkeypatch: pytest.MonkeyPatch, answer: bool) -> list[Path]:
    """ask_to_download answered without a person: the folders it was shown."""
    asked: list[Path] = []

    def ask(root: Any, words: Any, folder: Path) -> bool:
        asked.append(folder)
        return answer

    monkeypatch.setattr(gui, "ask_to_download", ask)
    return asked


def finish_download(window: LauncherWindow) -> None:
    """The worker thread done, then what the Tk loop's next look (download_tick) does."""
    assert window.download_thread is not None
    window.download_thread.join(timeout=10)
    assert not window.download_thread.is_alive()
    window.download_tick()


def test_a_download_puts_the_emblems_on_the_cards(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cancel downloads nothing. Download: the line says it is downloading while a worker thread
    does it (the window keeps answering; no language switch meanwhile); then every card shows
    its picture at once, random stays drawn, the switch is on pictures (drawn was chosen
    before: the click asked for the pictures) and that is saved; the folder's line goes, the
    offer says what was saved and is not offered again."""
    from copilot.launcher import remember

    last = tmp_path / "last.json"
    remember("emblems", "drawn", last)
    asked = answer_dialog(monkeypatch, False)
    errors: list[Any] = []  # what a Tk callback raised (Tk only prints it)
    monkeypatch.setattr(root._root(), "report_callback_exception", lambda *e: errors.append(e))
    stub = StubDownload()
    window = make_window(root, maps_dir, tmp_path, fetch_emblems=stub)
    hint = window.emblems_hint
    window.offer_link.event_generate("<Button-1>")  # a click on it: Cancel
    assert asked == [tmp_path / "images"]
    assert stub.calls == [] and window.download_thread is None and not window.downloading
    assert str(window.offer_link.cget("text")) == OFFER
    assert not (tmp_path / "images").exists() and load_last(last) == {"emblems": "drawn"}
    assert all(b.instate(["disabled"]) for b in window.emblems_buttons.values())

    asked = answer_dialog(monkeypatch, True)
    window.offer_link.event_generate("<Button-1>")  # Download
    assert window.downloading
    assert str(window.offer_link.cget("text")) == "Downloading the emblems from Blizzard's site..."
    window.language_var.set("zh")
    assert window.switch_language() is window and window.language_var.get() == "en"
    finish_download(window)
    assert stub.calls == [(tmp_path / "images", "official-emblems")]  # not the Tk thread
    assert not window.downloading
    pictures = ["picture", "picture", "picture", "drawn"]  # terran protoss zerg random
    assert every_card(window) == everywhere(window, pictures)
    assert window.emblems.get() == "pictures"
    assert not any(b.instate(["disabled"]) for b in window.emblems_buttons.values())
    assert load_last(last)["emblems"] == "pictures"
    assert window.emblems_hint is None and hint.grid_info() == {}  # hidden
    # the panel resized: the lines' wrapping still finds them (2026-12-04: a destroyed hint
    # raised TclError here)
    window.offer_link.master.master.event_generate("<Configure>", width=600, height=400)
    assert errors == []
    text = str(window.offer_link.cget("text"))
    assert (
        text == "Saved in images\\: terran.png, protoss.png, zerg.png (Blizzard's official emblems)"
    )
    window.offer_link.event_generate("<Button-1>")  # done: not offered again
    assert len(asked) == 1
    window.emblems_buttons["drawn"].invoke()  # the switch works as with pictures put there
    assert every_card(window)["race"] == ["drawn"] * 4
    reopened = make_window(root, maps_dir, tmp_path)
    assert reopened.offer_link is None and every_card(reopened)["vs"] == ["drawn"] * 4


def test_a_download_after_drawn_was_chosen_switches_to_pictures(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Your own terran.png kept, drawn saved: the download fills protoss and zerg, the line
    names only those, and the cards show the pictures (the click asked for them)."""
    from copilot.launcher import remember

    answer_dialog(monkeypatch, True)
    folder = race_pictures(tmp_path, "terran")
    own = (folder / "terran.png").read_bytes()
    remember("emblems", "drawn", tmp_path / "last.json")
    stub = StubDownload()
    window = make_window(root, maps_dir, tmp_path, fetch_emblems=stub)
    assert window.emblems.get() == "drawn" and window.emblems_hint is None
    window.offer_emblems()
    finish_download(window)
    assert (folder / "terran.png").read_bytes() == own
    assert str(window.offer_link.cget("text")).startswith(
        "Saved in images\\: protoss.png, zerg.png"
    )
    assert window.emblems.get() == "pictures"
    assert load_last(tmp_path / "last.json")["emblems"] == "pictures"
    assert every_card(window)["race"] == ["picture", "picture", "picture", "drawn"]


def test_a_failed_download_says_why_and_offers_the_site(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The message says why and asks whether to open Blizzard's page in the browser; the
    offer is back, to try again; nothing changed on the cards or in start-last.json."""
    from tkinter import messagebox

    from copilot.official_emblems import OFFICIAL_PAGE, EmblemError

    answer_dialog(monkeypatch, True)
    said: list[str] = []
    answers = [True, False, False]

    def askyesno(title: str, text: str, **kw: Any) -> bool:
        said.append(text)
        return answers.pop(0)

    monkeypatch.setattr(messagebox, "askyesno", askyesno)
    opened: list[str] = []
    monkeypatch.setattr(gui.webbrowser, "open_new_tab", opened.append)
    stub = StubDownload(EmblemError("unreachable", "could not read it", "timed out"))
    window = make_window(root, maps_dir, tmp_path, fetch_emblems=stub)
    window.offer_emblems()
    finish_download(window)
    assert "Blizzard's site could not be reached: timed out" in said[0]
    assert "Open Blizzard's site in your browser?" in said[0]
    assert opened == [OFFICIAL_PAGE]
    assert str(window.offer_link.cget("text")) == OFFER and not window.offer_done
    assert every_card(window)["race"] == ["drawn"] * 4 and window.emblems_hint is not None
    assert not (tmp_path / "last.json").exists()
    stub.error = EmblemError("site_changed", "no zerg emblem", "zerg")
    window.offer_emblems()  # tried again
    finish_download(window)
    assert "Blizzard's site has changed" in said[1] and opened == [OFFICIAL_PAGE]
    stub.error = RuntimeError("boom")  # anything else is said too, not lost in the thread
    window.offer_emblems()
    finish_download(window)
    assert "Something went wrong: RuntimeError: boom" in said[2]
    assert len(stub.calls) == 3


def test_the_confirmation_says_whose_pictures_they_are(root: Any, tmp_path: Path) -> None:
    """The notice (Blizzard's art and trademarks, their site, this computer's folder) and
    Download / Cancel, in each language; Cancel answers no, Download yes, and both close it."""
    from copilot.official_emblems import OFFICIAL_PAGE
    from copilot.ui_text import ui_words

    folder = tmp_path / "images"
    dialog = gui.DownloadDialog(root, ui_words("en"), folder)
    notice = str(dialog.notice.cget("text"))
    assert "Blizzard Entertainment's art and trademarks" in notice
    assert OFFICIAL_PAGE in notice and str(folder) in notice and "your own use" in notice
    assert label_texts(dialog.top)[0] == "Official race emblems"
    assert [str(b.cget("text")) for b in (dialog.download_button, dialog.cancel_button)] == [
        "Download",
        "Cancel",
    ]
    dialog.cancel_button.invoke()
    assert dialog.answer is False and not dialog.top.winfo_exists()
    dialog = gui.DownloadDialog(root, ui_words("zh"), folder)
    assert "暴雪娱乐" in str(dialog.notice.cget("text"))
    assert str(dialog.download_button.cget("text")) == "下载"
    dialog.download_button.invoke()
    assert dialog.answer is True and not dialog.top.winfo_exists()


# ---------------------------------------------------------------- the window's icon and logo


def test_the_windows_icon_and_logo(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """images/icon.png first (padded to a square, its 2:1 kept), else the copilot's icon drawn
    from StarCraft II's (an unreadable icon.png; a missing one takes the same way:
    copilot.images.own_icon, tests/test_images.py): gold, with the green headset badge
    (tests/test_app_icon.py), else the drawn crosshair and no logo."""
    from copilot.app_icon import BADGE_X, BADGE_Y
    from copilot.images import Picture

    def green() -> Picture:
        return Picture(256, 256, bytes([20, 200, 20, 255]) * 65536)

    def middle(image: Any) -> tuple[int, ...]:
        return tuple(image.get(image.width() // 2, image.height() // 2))

    png = tmp_path / "images" / "icon.png"
    png.parent.mkdir()
    png.write_bytes(a_picture(300, 150).png())  # red, 2:1
    window = make_window(root, maps_dir, tmp_path, game_icon=green)
    assert [(i.width(), i.height()) for i in window.icons] == [(256, 256), (64, 64), (32, 32)]
    big = window.icons[0]
    assert middle(big) == (200, 30, 30) and big.transparency_get(0, 0)  # padded, 2:1 kept
    assert not big.transparency_get(0, 128) and big.transparency_get(128, 255)
    logo = int(gui.Header.LOGO_POINTS * window.unit)
    assert (window.logo.width(), window.logo.height()) == (logo, round(logo / 2))
    png.write_bytes(b"not a png")  # unreadable: the copilot's, drawn from StarCraft II's icon
    game = make_window(root, maps_dir, tmp_path, game_icon=green)
    assert [i.width() for i in game.icons] == [256, 64, 32]
    for image in (game.icons[0], game.logo):
        r, g, b = middle(image)
        assert r > g > b and r > 150  # the green game icon made gold
    badge = tuple(game.icons[0].get(int(BADGE_X), int(BADGE_Y)))
    assert badge[1] > badge[0] and badge[1] > badge[2]  # the badge's green
    png.unlink()
    plain = make_window(root, maps_dir, tmp_path)  # no game icon either: the drawn one
    assert plain.logo is None and len(plain.icons) == 1
