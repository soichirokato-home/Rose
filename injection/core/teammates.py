"""The champions of the other players on your team, whose WADs a patch leaves
as the game has them when [General] mods_on_teammates is off
(WadAlignBackend.leave_untouched)."""

from typing import Dict, Iterable, List, Optional


def teammates_from_session(session: dict, local_cell_id: Optional[int]) -> "tuple[set, set]":
    """(champion IDs of the other players on your team, champion IDs the
    other team shows) in a champion select session. A champion not chosen
    yet, or one the client hides (the other team in ARAM), is 0: left out."""
    def ids(players: Iterable[dict], skip_local: bool) -> set:
        out = set()
        for p in players or []:
            if skip_local and local_cell_id is not None and p.get("cellId") == local_cell_id:
                continue
            try:
                champion = int(p.get("championId") or 0)
            except (TypeError, ValueError):
                champion = 0
            if champion > 0:
                out.add(champion)
        return out

    return ids(session.get("myTeam"), True), ids(session.get("theirTeam"), False)


def teammates_untouched(state, on_teammates: Optional[bool] = None) -> List[str]:
    """The WAD names (Ahri, MonkeyKing) of the champions to leave untouched:
    the other players' on your team, but your own champion and any the other
    team shows too (it needs the mods there). None when the mods go on your
    teammates, in Swiftplay (no champion select tells who they are), or when
    a champion's name is not known."""
    if on_teammates is None:
        from config import mods_on_teammates
        on_teammates = mods_on_teammates()
    if on_teammates or getattr(state, "is_swiftplay_mode", False):
        return []
    aliases: Dict[int, str] = getattr(state, "champion_aliases", None) or {}
    allies = set(getattr(state, "teammate_champion_ids", None) or ())
    allies -= set(getattr(state, "opponent_champion_ids", None) or ())
    allies.discard(getattr(state, "locked_champ_id", None))
    return sorted(aliases[c] for c in allies if aliases.get(c))
