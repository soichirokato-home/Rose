"""The games the mods were written for, kept on disk (JSON lines): each one's
champions with their skins, its mods, and whether it crashed. The log of one
match tells little; many read together show which mods a crash comes with."""

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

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
        log.warning(f"[GAME_HISTORY] Could not keep the game's mods in {path}: {e}")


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
    record(history, game, kept.get("mods", []), note=note)
    return True


def record(path: Path, game: Optional[LastGame], mods: List[str], note: str = "") -> None:
    """Appends one game to *path* (JSON lines), so the games of many matches
    can be read together: its champions with their skins, the mods written for
    it, and whether it crashed while loading or at all. No player's name is kept."""
    entry = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "game_log": game.log_name if game else None,
        "roster": [{"champion": c, "skin": (game.skins.get(c) if game else None)}
                   for c in (game.champions if game else [])],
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
        log.warning(f"[GAME_HISTORY] Could not record the game in {path}: {e}")
