"""Your champion and skin for your attack range circle ([General] own_aa_circle,
injection/wadalign/own_circle.py), from the champion select."""

import logging
from pathlib import Path
from typing import Dict, Optional, Tuple

log = logging.getLogger(__name__)
_told = set()  # the reasons logged already (each once)


def _skip(reason: str) -> None:
    if reason not in _told:
        _told.add(reason)
        log.info(f"[OWN_CIRCLE] No circle on your skin: {reason}")


def champion_wad_name(champion_id: int, library: Optional[Path]) -> Optional[str]:
    """The WAD name of a champion (ahri for Ahri.wad.client) from Rose's skin
    library (skins/<champion ID>/<skin ID>/<skin ID>.fantome), without the
    client: the WAD its packages write."""
    if library is None:
        return None
    from ..wadalign.mods import package_wads

    folder = Path(library) / str(int(champion_id))
    try:
        packages = sorted(folder.rglob("*.fantome"))[:5]
    except OSError:
        return None
    for package in packages:
        names = {w.split(".", 1)[0] for w in package_wads(package)}
        if len(names) == 1:
            return names.pop()
    return None


def own_circle_target(state, kit=None, library: Optional[Path] = None
                      ) -> Optional[Tuple[str, str, Optional[int]]]:
    """(the circle kit, your champion's WAD name, the skin ID the client has
    for you), or None: no kit, Swiftplay (two champions, one played), your
    champion not locked or its name not known, a skin ID of another champion,
    or the other team shows your champion too (its skin then keeps the skill
    guides your enemy needs)."""
    if kit is None:
        from config import own_aa_circle_kit
        kit = own_aa_circle_kit()
    if kit is None:
        from config import get_config_option
        if (get_config_option("General", "own_aa_circle", "") or "").strip():
            _skip("the kit named by [General] own_aa_circle is not a file")
        return None
    if getattr(state, "is_swiftplay_mode", False):
        _skip("Swiftplay")
        return None
    champion = getattr(state, "locked_champ_id", None)
    if not champion:
        # Asked before the lock too (each selection built ahead): not once only
        log.debug("[OWN_CIRCLE] No circle on your skin: your champion is not locked yet")
        return None
    if champion in (getattr(state, "opponent_champion_ids", None) or ()):
        _skip(f"the other team shows your champion ({champion})")
        return None
    aliases: Dict[int, str] = getattr(state, "champion_aliases", None) or {}
    alias = aliases.get(champion) or champion_wad_name(champion, library)
    if not alias:
        _skip(f"the name of champion {champion} is not known")
        return None
    skin = getattr(state, "selected_skin_id", None)
    if skin is not None and int(skin) // 1000 != int(champion):
        _skip(f"skin {skin} is not champion {champion}'s")
        return None
    log.debug(f"[OWN_CIRCLE] Your champion {champion} ({alias}), skin {skin}, kit {Path(kit).name}")
    return str(kit), alias, skin
