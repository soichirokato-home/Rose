# -*- coding: utf-8 -*-
"""Your own champion's attack range circle on the skin you play.

A kit (danger-guides-with-aa's own-skin AA circle kit, a zip) holds, for each
champion, what the skill guides add to its base skin for the circle: two
condition routes (your own yellow circle, an enemy's cyan one), their resource
map entries and their two effect objects, plus the circle's texture.

With [General] own_aa_circle naming a kit, the injection writes these parts
into the BIN the game reads for your skin: the skin package Rose injects for
your champion (its skin0 record), else the game's own BIN of the owned skin
you picked. The default skin gets nothing: the guides' skin0 has the circle
already, and a package of the game's skin0 would drop them. That BIN goes in a package of its
own, after the mods of several champions: those leave your champion's WADs to
it (PatchBuilder.release_champion). Nothing changes when the kit has no parts
for your champion, or the BIN lacks what the parts go in.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import struct
import zipfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .bintree import (
    HASH, LINK, MAP, BinObject, BinTreeError, Field, Value, _read_value, decode_object,
    encode_object, fnv1a,
)
from .propbin import PropBin, PropError
from .wad import decompress, holds_patch, path_hash, wad_toc_file

log = logging.getLogger(__name__)

KIT_FORMAT = "own-skin-aa-circle-kit"
KIT_JSON = "META/own-skin-aa-circle.json"
PACKAGE_SUFFIX = ".own-aa-circle"  # Ahri.own-aa-circle.<digest>.fantome
KEEP = 16  # packages kept in the output folder

CONDITIONS = fnv1a("PersistentEffectConditions")
RESOLVER = fnv1a("mResourceResolver")
RESOURCE_MAP = fnv1a("resourceMap")


class CircleError(ValueError):
    """The parts cannot go in this BIN."""


@dataclass(frozen=True)
class Kit:
    digest: str  # of the kit's file
    texture_path: str
    texture: bytes
    champions: Dict[str, dict]  # by WAD name, lowercased

    def entry(self, champion: str) -> Optional[dict]:
        return self.champions.get(champion.lower())


_kits: Dict[Tuple[str, int, int], Kit] = {}


def load_kit(path: Path) -> Kit:
    """The kit at *path*, read again only when the file changes."""
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    kit = _kits.get(key)
    if kit is not None:
        return kit
    raw = Path(path).read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        meta = json.loads(zf.read(KIT_JSON))
        if meta.get("format") != KIT_FORMAT:
            raise CircleError(f"{Path(path).name}: not an own-skin AA circle kit")
        texture = zf.read(meta["texture"])
    kit = Kit(hashlib.sha256(raw).hexdigest(), meta["texture"], texture,
              {name.lower(): entry for name, entry in meta["champions"].items()})
    _kits.clear()
    _kits[key] = kit
    return kit


# ------------------------------------------------------------------- the BIN

def _hash_value(kind: int, value: int, width: int = 4) -> Value:
    return Value(kind, value.to_bytes(width, "little")) if kind == HASH else Value(kind, struct.pack("<I", value))


def add_circle(data: bytes, record: str, entry: dict,
               outside: Optional[Callable[[int], Optional[Tuple[int, bytes]]]] = None) -> bytes:
    """*data* (a skin BIN) with *entry*'s parts added to the skin record named
    *record* (Characters/Ahri/Skins/Skin3) and the resolver it links. Parts it
    has already are not added again.

    A resolver in another BIN (a Rose skin note links the one of the skin it
    stands for, in the game's BIN it depends on) is copied in, given by
    *outside* (its path hash -> (class, blob) or None): its entries go into the
    record's own resolver (record/Resources, copied in when missing) and the
    record links that one. The game's BIN stays as it is."""
    try:
        pb = PropBin.parse(data)
        index = pb.find_object(fnv1a(record))
        skin = decode_object(pb.classes[index], pb.objects[index])
    except (PropError, BinTreeError, struct.error) as e:
        raise CircleError(f"{record}: {e}") from e

    # The condition routes, at the end of the record's list
    cond = entry["conditions"]
    kind, item_kind = int(cond["type"]), int(cond["itemType"])
    items = []
    for text in cond["items"]:
        blob = bytes.fromhex(text)
        value, end = _read_value(blob, 0, item_kind)
        if end != len(blob):
            raise CircleError(f"{record}: a condition route of {len(blob)} bytes reads {end}")
        items.append(value)
    found = skin.get(CONDITIONS)
    if found is None:
        skin.fields.append(Field(CONDITIONS, Value(kind, (item_kind, items))))
    else:
        if found.value.kind != kind or found.value.data[0] != item_kind:
            raise CircleError(f"{record}: its PersistentEffectConditions are of another kind")
        have = found.value.data[1]
        have.extend(v for v in items if v not in have)

    # The resolver the record links, in this BIN: the routes' keys resolve there
    link = skin.get(RESOLVER)
    if link is None or link.value.kind != LINK:
        raise CircleError(f"{record}: no mResourceResolver")
    extra_pairs: List[Tuple[Value, Value]] = []
    try:
        r_index = pb.find_object(link.value.as_int())
    except PropError:
        # In game the circle shows only when the record links a resolver of its
        # own BIN (2026-12-13: a note linking a copy named record/OwnAACircle-
        # Resources showed none). The record's own one, record/Resources, is
        # what the game's skins link: link that, holding the outside one's entries.
        found_outside = outside(link.value.as_int()) if outside is not None else None
        if found_outside is None:
            raise CircleError(f"{record}: its resolver is not in this BIN or those it depends on") from None
        r_class, r_blob = found_outside
        own_hash = fnv1a(record + "/Resources")
        try:
            r_index = pb.find_object(own_hash)
            outside_map = decode_object(r_class, r_blob).get(RESOURCE_MAP)
            if outside_map is not None and outside_map.value.kind == MAP:
                extra_pairs = list(outside_map.value.data[2])
        except PropError:
            pb.classes.append(r_class)
            pb.objects.append(struct.pack("<I", own_hash) + r_blob[4:])
            r_index = len(pb.objects) - 1
        link.value = Value(LINK, struct.pack("<I", own_hash))
    resolver = decode_object(pb.classes[r_index], pb.objects[r_index])
    rmap = resolver.get(RESOURCE_MAP)
    if rmap is None:
        rmap = Field(RESOURCE_MAP, Value(MAP, (HASH, LINK, [])))
        resolver.fields.append(rmap)
    if rmap.value.kind != MAP:
        raise CircleError(f"{record}: its resolver's resourceMap is not a map")
    key_kind, value_kind, pairs = rmap.value.data
    width = len(pairs[0][0].data) if pairs and key_kind == HASH else 4
    keys = {k.data for k, _v in pairs}
    for k, v in extra_pairs:  # what the outside resolver has that the record's own lacks
        if k.kind == key_kind and v.kind == value_kind and k.data not in keys:
            pairs.append((k, v))
            keys.add(k.data)
    for key, target in entry["resolver"]:
        k = _hash_value(key_kind, int(key), width)
        if k.data not in keys:
            pairs.append((k, _hash_value(value_kind, int(target))))

    pb.objects[index] = encode_object(skin)
    pb.objects[r_index] = encode_object(resolver)

    # The effect objects
    present = {pb.object_path(i) for i in range(len(pb.objects))}
    for obj in entry["objects"]:
        blob = bytes.fromhex(obj["blob"])
        try:
            decode_object(int(obj["class"]), blob)
        except (BinTreeError, struct.error) as e:
            raise CircleError(f"{record}: an effect object does not read ({e})") from e
        if struct.unpack_from("<I", blob, 0)[0] not in present:
            pb.classes.append(int(obj["class"]))
            pb.objects.append(blob)
    return pb.to_bytes()


# --------------------------------------------------------------- the package

def own_package_name(path: Path) -> Optional[str]:
    """The champion (its WAD name) of a package this module wrote, else None."""
    m = re.match(r"^(.+?)" + re.escape(PACKAGE_SUFFIX) + r"\.[0-9a-f]{16}\.fantome$", Path(path).name)
    return m.group(1) if m else None


@lru_cache(maxsize=256)
def _skin_of(path: str, _size: int, _mtime: int, champions_dir: str) -> Optional[str]:
    from .build import NotASkin, PackageError, read_package
    from .mods import package_wads

    # Shared WADs (a form's UI.wad.client) do not count: only the champions'
    champions = {w.split(".", 1)[0] for w in package_wads(Path(path))
                 if os.path.isfile(os.path.join(champions_dir, w))}
    if len(champions) != 1:
        return None
    try:
        return read_package(Path(path)).champion
    except (NotASkin, PackageError, OSError):
        return None


def skin_champion(path: Path, final_dir: Path) -> Optional[str]:
    """The champion (its WAD name) whose skin a package is: one this module
    wrote, or a skin package whose champion WADs are one champion's (a Rose
    skin, a friend's in Party Mode; it may have shared WADs too, a form's UI).
    None for any other package."""
    name = own_package_name(path)
    if name is not None:
        return name
    try:
        st = os.stat(path)
    except OSError:
        return None
    return _skin_of(os.path.abspath(path), st.st_size, st.st_mtime_ns,
                    os.path.abspath(Path(final_dir) / "Champions"))


def skins_last(packages: List[Path], final_dir: Path) -> List[Path]:
    """*packages*, the skins of one champion after the others, each group in
    its order: a mod of several champions (the skill guides) is then read
    back from its kept placement, and a skin placed after it takes its
    champion's WADs (backend._add) instead of making it be placed anew."""
    skins = [p for p in packages if skin_champion(Path(p), final_dir) is not None]
    return [p for p in packages if p not in skins] + skins


def _write_package(out_dir: Path, champion: str, files: Dict[str, Tuple[str, bytes]]) -> Path:
    """A package of *files* ({name in the WAD folder: (WAD name, bytes)}) named
    by its contents, so the same files give the same file (the patch built
    ahead keeps matching it)."""
    digest = hashlib.sha256()
    for name in sorted(files):
        wad, data = files[name]
        digest.update(f"{wad}/{name}\0{len(data)}\0".encode())
        digest.update(data)
    path = Path(out_dir) / f"{champion}{PACKAGE_SUFFIX}.{digest.hexdigest()[:16]}.fantome"
    if path.is_file():
        return path
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    info = {"Name": f"{champion}'s own AA circle", "Author": "Rose", "Version": "1.0.0",
            "Description": "Your champion's attack range circle on the skin you play"}
    temp = path.with_suffix(".tmp")
    with zipfile.ZipFile(temp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("META/info.json", json.dumps(info))
        for name in sorted(files):
            wad, data = files[name]
            zf.writestr(f"WAD/{wad}/{name}", data)
    os.replace(temp, path)
    # The last few stay (a selection changed back reuses its file); older ones go
    made = sorted(Path(out_dir).glob(f"*{PACKAGE_SUFFIX}.*.fantome"), key=lambda p: p.stat().st_mtime_ns)
    for old in made[:-KEEP]:
        try:
            old.unlink()
        except OSError:
            pass
    return path


def _skin_source(packages: List[Path], champion: str, final_dir: Path) -> Optional[int]:
    """The index of the skin package Rose injects for *champion* (skin_champion)."""
    for i, package in enumerate(packages):
        found = skin_champion(Path(package), final_dir)
        if found is not None and own_package_name(Path(package)) is None and found.lower() == champion.lower():
            return i
    return None


def _game_bin(final_dir: Path, champion: str, game_path: str) -> Tuple[str, bytes]:
    """The game's own bytes of *game_path* in the champion's WAD."""
    wad = Path(final_dir) / "Champions" / f"{champion}.wad.client"
    if not wad.is_file():
        raise CircleError(f"the game has no {wad.name}")
    _head, toc = wad_toc_file(str(wad))
    e = toc.get(path_hash(game_path))
    if e is None:
        raise CircleError(f"{wad.name} has no {game_path}")
    with open(wad, "rb") as fh:
        fh.seek(e["off"])
        chunk = fh.read(e["csz"])
    if holds_patch(chunk):
        raise CircleError(f"{game_path} is patched in the game's files now")
    return wad.name, decompress(chunk) if e["type"] in (3, 4) else chunk


def _outside(final_dir: Path, champion: str, data: bytes) -> Callable[[int], Optional[Tuple[int, bytes]]]:
    """Finds an object in the game's BINs *data* depends on (its champion's
    skin BINs), and in theirs."""
    def find(object_hash: int) -> Optional[Tuple[int, bytes]]:
        seen, todo = set(), [d.decode("utf-8", "replace") for d in PropBin.parse(data).dependencies]
        while todo:
            dep = todo.pop(0).lower()
            if dep in seen or len(seen) > 64:
                continue
            seen.add(dep)
            try:
                _wad, raw = _game_bin(final_dir, champion, dep)
                pb = PropBin.parse(raw)
            except (CircleError, PropError, OSError):
                continue
            for i in range(len(pb.objects)):
                if pb.object_path(i) == object_hash:
                    return pb.classes[i], pb.objects[i]
            todo += [d.decode("utf-8", "replace") for d in pb.dependencies]
        return None
    return find


def with_own_circle(packages: List[Path], kit_path: Path, champion: str, skin_id: Optional[int],
                    final_dir: Path, out_dir: Path) -> List[Path]:
    """*packages* with your champion's circle: its Rose skin package replaced by
    a copy whose skin record has the circle, else a package of the game's BIN
    of your skin with it. The package goes last: the mods of several champions
    then leave your champion's WADs to it. *packages* unchanged when it cannot."""
    try:
        kit = load_kit(Path(kit_path))
        entry = kit.entry(champion)
        if entry is None:
            log.info(f"[OWN_CIRCLE] The kit has no circle for {champion}")
            return packages
        name = entry["record"].split("/")[1]  # the champion's name as the kit writes it
        packages = list(packages)
        source = _skin_source(packages, champion, final_dir)
        files: Dict[str, Tuple[str, bytes]] = {}
        if source is not None:
            from .build import read_package

            skin = read_package(Path(packages[source]))
            main = path_hash(f"data/characters/{name}/skins/skin0.bin")
            if main not in skin.mod_files:
                raise CircleError(f"{Path(packages[source]).name} has no skin0.bin")
            for ph, (wad, data) in skin.mod_files.items():
                if wad.split(".", 1)[0].lower() != name.lower():
                    continue  # a shared WAD's (a form's UI BIN): the skin rules leave it out too
                if ph == main:
                    data = add_circle(data, f"Characters/{name}/Skins/Skin0", entry,
                                      _outside(final_dir, name, data))
                files[f"{ph:016x}.bin" if data[:4] in (b"PROP", b"PTCH") else f"{ph:016x}"] = (wad, data)
            what = f"{Path(packages.pop(source)).name}"
        else:
            number = (skin_id or 0) % 1000
            if number == 0:
                # The guides' own skin0 has the circle already; a package of the
                # game's skin0 would take your champion's WADs and drop their guides
                log.info(f"[OWN_CIRCLE] You play {name}'s default skin: the skill guides' circle is its own")
                return packages
            game_path = f"data/characters/{name.lower()}/skins/skin{number}.bin"
            wad, data = _game_bin(final_dir, name, game_path)
            files[game_path] = (wad, add_circle(data, f"Characters/{name}/Skins/Skin{number}", entry,
                                                _outside(final_dir, name, data)))
            what = f"the game's skin {number}"
        files[kit.texture_path.lower()] = (f"{name}.wad.client", kit.texture)
        own = _write_package(out_dir, name, files)
        log.info(f"[OWN_CIRCLE] Your AA circle goes on {what} of {name}: {own.name}")
        return packages + [own]
    except (CircleError, OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        log.warning(f"[OWN_CIRCLE] No circle on your skin: {type(e).__name__}: {e}")
        return packages
