"""Finding, over the reconnects of one match, which champion's files of a mod
crash the game as it loads (the user starts it from the reconnect screen).

The game that crashed loaded every champion of its roster. Each reconnect
writes the mod for half of the champions still suspected: a game that crashes
again while loading has the culprit among them, one that loads has it among
the others. A few reconnects leave one champion. It assumes one champion's
files crash it; the log tells each step, so a crash of a pair shows there."""

import json
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from utils.core.logging import get_logger

log = get_logger()

_CHAMPION = re.compile(r"ROST\|.*?Champion\((\w+)\)")
_SKIN = re.compile(r"ROST\|.*?Champion\((\w+)\).*?SkinID\((\d+)\)")


_LOG_TIME = "%Y-%m-%dT%H-%M-%S"


@dataclass
class LastGame:
    """What the game's own log tells of a game: its champions, whether it
    crashed before its loading screen closed, and whether it crashed at all."""
    champions: List[str]
    crashed_loading: bool
    skins: Dict[str, int] = field(default_factory=dict)
    log_name: str = ""
    crashed: bool = False


def _game_logs(final_dir: Path) -> List[Path]:
    """The game's log folders (League of Legends/Logs/GameLogs/<time>), oldest first."""
    logs = Path(final_dir).parents[2] / "Logs" / "GameLogs"
    try:
        return sorted((d for d in logs.iterdir() if d.is_dir()), key=lambda d: d.name)
    except OSError:
        return []


def _read_game(folder: Path) -> Optional[LastGame]:
    try:
        path = next(folder.glob("*r3dlog.txt"))
        text = path.read_text(encoding="utf-8", errors="replace")
    except (OSError, StopIteration):
        return None
    champions = sorted(set(_CHAMPION.findall(text)), key=str.lower)
    skins = {c: int(s) for c, s in _SKIN.findall(text)}
    crashed = "SentryHandleException" in text
    loaded = "Popping LoadingScreen" in text
    return LastGame(champions, crashed and not loaded, skins, folder.name, crashed)


def last_game(final_dir: Path) -> Optional[LastGame]:
    """The last game's facts, from the newest of the game's logs
    (League of Legends/Logs/GameLogs/<time>/*r3dlog.txt); None without one."""
    folders = _game_logs(final_dir)
    return _read_game(folders[-1]) if folders else None


def first_game_since(final_dir: Path, since: datetime) -> Optional[LastGame]:
    """The first game that started at *since* or after (its log folder is
    named after its start, in local time); None when there is none yet."""
    for folder in _game_logs(final_dir):
        try:
            started = datetime.strptime(folder.name, _LOG_TIME)
        except ValueError:
            continue
        if started >= since.replace(microsecond=0):
            return _read_game(folder)
    return None


def remember_game(path: Path, mods: List[str]) -> None:
    """The mods written for the game about to start, kept on disk until that
    game is recorded (record_pending): a restart of Rose loses none."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"applied": datetime.now().isoformat(timespec="seconds"),
                                    "mods": [Path(m).name for m in mods]}), encoding="utf-8")
    except OSError as e:
        log.warning(f"[BISECT] Could not keep the game's mods in {path}: {e}")


def record_pending(pending: Path, history: Path, final_dir: Path, note: str = "game") -> bool:
    """Records the game the mods kept by remember_game were written for, once
    its log is there; that game is then forgotten. A game that never started
    (the champion select was left) is forgotten without a record. True when
    one is recorded."""
    try:
        kept = json.loads(pending.read_text(encoding="utf-8"))
        applied = datetime.fromisoformat(kept["applied"])
    except (OSError, ValueError, KeyError, TypeError):
        return False
    game = first_game_since(final_dir, applied)
    try:
        pending.unlink()
    except OSError:
        pass
    if game is None:
        return False
    record(history, game, [], kept.get("mods", []), note=note)
    return True


def record(path: Path, game: Optional[LastGame], tested: List[str], mods: List[str],
           note: str = "") -> None:
    """Appends one game to *path* (JSON lines), so the games of many matches
    can be read together: its champions with their skins, the mods written for
    it, the champions whose files of the mods it was given (in a bisection),
    and whether it crashed while loading or at all. No player's name is kept."""
    entry = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "game_log": game.log_name if game else None,
        "roster": [{"champion": c, "skin": (game.skins.get(c) if game else None)}
                   for c in (game.champions if game else [])],
        "tested": list(tested),
        "mods": [Path(m).name for m in mods],
        "crashed_loading": bool(game and game.crashed_loading),
        "crashed": bool(game and game.crashed),
    }
    if note:
        entry["note"] = note
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as e:
        log.warning(f"[BISECT] Could not record the game in {path}: {e}")


@dataclass
class Bisection:
    """The champions still suspected, and those the next game is given."""
    suspects: List[str]
    testing: Optional[List[str]] = None
    steps: int = 0
    done: bool = False
    history: List[Tuple[List[str], bool]] = field(default_factory=list)
    start: List[str] = field(default_factory=list)
    # Once done: the champions the game after it is given (all but the one found)
    final: Optional[List[str]] = None

    def __post_init__(self):
        if not self.start:
            self.start = list(self.suspects)

    def all_but_found(self) -> List[str]:
        """Once done: every champion it started with but those still suspected."""
        return [c for c in self.start if c not in self.suspects]

    def step(self, crashed_loading: bool) -> List[str]:
        """The champions whose files the next game gets, after the last game
        (given self.testing) crashed while loading or not."""
        if self.testing is not None:
            self.history.append((list(self.testing), crashed_loading))
            if crashed_loading:
                self.suspects = list(self.testing)
            else:
                self.suspects = [c for c in self.suspects if c not in self.testing]
        self.steps += 1
        if len(self.suspects) <= 1:
            self.done = True
            self.testing = []
            return []
        self.testing = self.suspects[:len(self.suspects) // 2]
        return list(self.testing)


def champion_of(wad_name: str) -> str:
    """Champions/Ashe.ja_JP.wad.client → ashe"""
    return wad_name.split(".")[0].lower()


def filtered_package(package: Path, out_dir: Path, champions: List[str], champion_wads: set) -> Path:
    """A copy of *package* with only the champion WADs of *champions* (and
    every WAD that is no champion's): WAD/<name>/... entries."""
    keep = {c.lower() for c in champions}
    out_dir.mkdir(parents=True, exist_ok=True)
    # Stored mods have no extension (their name's dots are the version's)
    base = package.name
    if base.lower().endswith((".fantome", ".zip")):
        base = base.rsplit(".", 1)[0]
    for old in out_dir.glob(f"{base}-bisect*"):
        try:
            old.unlink()
        except OSError:
            pass
    label = "-".join(champions) if champions else "none"
    out = out_dir / f"{base}-bisect-{label}.fantome"
    with zipfile.ZipFile(package) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as dst:
        for info in src.infolist():
            parts = info.filename.split("/")
            if parts[0] == "WAD" and len(parts) > 1:
                wad = parts[1].lower()
                if wad in champion_wads and champion_of(wad) not in keep:
                    continue
            dst.writestr(info, src.read(info))
    return out
