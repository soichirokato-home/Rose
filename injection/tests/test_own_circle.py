"""Your own champion's attack range circle on the skin you play (own_circle.py)."""
import json
import os
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

from injection.core.backend import _add
from injection.core.own_champion import own_circle_target
from injection.wadalign.bintree import (
    HASH, LINK, LIST2, MAP, POINTER, STRING, U32, BinObject, Field, Struct, Value, decode_object,
    encode_object, encode_value, fnv1a,
)
from injection.wadalign.build import PatchBuilder, _wkey
from injection.wadalign.own_circle import (
    CONDITIONS, RESOLVER, RESOURCE_MAP, CircleError, add_circle, load_kit, own_package_name,
)
from injection.wadalign.propbin import PropBin

SKIN_CLASS, RESOLVER_CLASS, ROUTE_CLASS, VFX_CLASS = 0x9B67E9F6, 0xEF3A0F33, 0x1111, 0x2222
RECORD = "Characters/Ahri/Skins/Skin3"


def u32(kind, n):
    return Value(kind, struct.pack("<I", n))


def route(n):
    return Value(POINTER, Struct(ROUTE_CLASS, [Field(fnv1a("n"), u32(U32, n))]))


def resolver_object(path, pairs):
    return BinObject(fnv1a(path), RESOLVER_CLASS, [Field(RESOURCE_MAP, Value(MAP, (HASH, LINK, [
        (u32(HASH, k), u32(LINK, v)) for k, v in pairs])))])


def skin_bin(routes=(1,), resolver=f"{RECORD}/Resources", with_resolver=True, deps=()):
    fields = [Field(RESOLVER, u32(LINK, fnv1a(resolver)))]
    if routes is not None:
        fields.insert(0, Field(CONDITIONS, Value(LIST2, (POINTER, [route(n) for n in routes]))))
    objects = [BinObject(fnv1a(RECORD), SKIN_CLASS, fields)]
    if with_resolver:
        objects.append(resolver_object(resolver, [(0xAAAA, 0xBBBB)]))
    return PropBin(3, [d.encode() for d in deps], [o.class_hash for o in objects],
                   [encode_object(o) for o in objects]).to_bytes()


def entry():
    vfx = [BinObject(fnv1a(f"Characters/Ahri/Skins/Skin0/Particles/LocalDynamicAARange{s}"), VFX_CLASS,
                     [Field(fnv1a("name"), Value(STRING, b"ring"))]) for s in ("", "Self")]
    return {
        "record": "Characters/Ahri/Skins/Skin0",
        "conditions": {"type": LIST2, "itemType": POINTER,
                       "items": [encode_value(route(n)).hex() for n in (101, 102)]},
        "resolver": [[0xC1, vfx[0].path_hash], [0xC2, vfx[1].path_hash]],
        "objects": [{"class": VFX_CLASS, "blob": encode_object(o).hex()} for o in vfx],
    }


def read(data, path):
    pb = PropBin.parse(data)
    i = pb.find_object(fnv1a(path) if isinstance(path, str) else path)
    return pb, decode_object(pb.classes[i], pb.objects[i])


def routes_of(obj):
    return [struct.unpack("<I", v.data.fields[0].value.data)[0] for v in obj.get(CONDITIONS).value.data[1]]


def resolver_keys(pb, obj):
    r = pb.find_object(obj.get(RESOLVER).value.as_int())
    res = decode_object(pb.classes[r], pb.objects[r])
    return [int.from_bytes(k.data, "little") for k, _v in res.get(RESOURCE_MAP).value.data[2]]


class AddCircleTests(unittest.TestCase):
    def test_the_routes_entries_and_effects_go_into_the_record_and_its_resolver(self):
        out = add_circle(skin_bin(), RECORD, entry())
        pb, skin = read(out, RECORD)
        self.assertEqual(routes_of(skin), [1, 101, 102])
        self.assertEqual(resolver_keys(pb, skin), [0xAAAA, 0xC1, 0xC2])
        self.assertEqual(len(pb.objects), 4)

    def test_adding_twice_changes_nothing(self):
        once = add_circle(skin_bin(), RECORD, entry())
        self.assertEqual(add_circle(once, RECORD, entry()), once)

    def test_a_record_without_routes_gets_the_list(self):
        _pb, skin = read(add_circle(skin_bin(routes=None), RECORD, entry()), RECORD)
        self.assertEqual(routes_of(skin), [101, 102])

    def test_a_resolver_in_another_bin_is_copied_in_and_linked(self):
        elsewhere = "Characters/Ahri/Skins/Skin1/Resources"
        game = resolver_object(elsewhere, [(0xAAAA, 0xBBBB)])
        asked = []

        def outside(h):
            asked.append(h)
            return (RESOLVER_CLASS, encode_object(game)) if h == game.path_hash else None

        data = skin_bin(resolver=elsewhere, with_resolver=False)
        pb, skin = read(add_circle(data, RECORD, entry(), outside), RECORD)
        self.assertEqual(asked, [game.path_hash])
        self.assertEqual(skin.get(RESOLVER).value.as_int(), fnv1a(RECORD + "/Resources"))
        self.assertEqual(resolver_keys(pb, skin), [0xAAAA, 0xC1, 0xC2])
        again = add_circle(add_circle(data, RECORD, entry(), outside), RECORD, entry(), outside)
        self.assertEqual(again, add_circle(data, RECORD, entry(), outside))

    def test_a_note_links_its_own_resolver_holding_the_outside_ones_entries(self):
        # A Rose note holds record/Resources but links the resolver of the skin it stands for
        elsewhere = "Characters/Ahri/Skins/Skin1/Resources"
        game = resolver_object(elsewhere, [(0xAAAA, 0xBBBB), (0xDDDD, 0xEEEE)])
        own = resolver_object(f"{RECORD}/Resources", [(0xAAAA, 0xBBBB)])
        base = PropBin.parse(skin_bin(resolver=elsewhere, with_resolver=False))
        base.classes.append(RESOLVER_CLASS)
        base.objects.append(encode_object(own))
        out = add_circle(base.to_bytes(), RECORD, entry(),
                         lambda h: (RESOLVER_CLASS, encode_object(game)) if h == game.path_hash else None)
        pb, skin = read(out, RECORD)
        self.assertEqual(skin.get(RESOLVER).value.as_int(), fnv1a(RECORD + "/Resources"))
        self.assertEqual(resolver_keys(pb, skin), [0xAAAA, 0xDDDD, 0xC1, 0xC2])
        self.assertEqual(len(pb.objects), 4)  # no copy: the record's own resolver

    def test_a_resolver_found_nowhere_leaves_the_skin_alone(self):
        with self.assertRaises(CircleError):
            add_circle(skin_bin(with_resolver=False), RECORD, entry(), lambda h: None)

    def test_no_record_of_that_name(self):
        with self.assertRaises(CircleError):
            add_circle(skin_bin(), "Characters/Ahri/Skins/Skin4", entry())


class KitTests(unittest.TestCase):
    def test_the_kit_is_read_by_champion_whatever_the_case(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "kit.zip"
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("META/own-skin-aa-circle.json", json.dumps({
                    "format": "own-skin-aa-circle-kit", "texture": "ASSETS/x/ring.dds",
                    "champions": {"MonkeyKing": entry()}}))
                zf.writestr("ASSETS/x/ring.dds", b"DDS ")
            kit = load_kit(path)
            self.assertIsNotNone(kit.entry("monkeyking"))
            self.assertEqual(kit.texture, b"DDS ")

    def test_the_default_skin_keeps_the_guides_and_gets_no_package(self):
        from unittest import mock

        from injection.wadalign import own_circle

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "kit.zip"
            with zipfile.ZipFile(path, "w") as zf:
                zf.writestr("META/own-skin-aa-circle.json", json.dumps({
                    "format": "own-skin-aa-circle-kit", "texture": "ASSETS/x/ring.dds",
                    "champions": {"Ahri": entry()}}))
                zf.writestr("ASSETS/x/ring.dds", b"DDS ")
            packages = [Path(d) / "guides.fantome"]
            with mock.patch.object(own_circle, "_skin_source", lambda *_: None), \
                    mock.patch.object(own_circle, "_game_bin", side_effect=AssertionError("read the game's skin0")):
                self.assertEqual(own_circle.with_own_circle(packages, path, "Ahri", 103000, Path(d), Path(d) / "out"),
                                 packages)
            self.assertFalse((Path(d) / "out").exists())

    def test_the_package_name_tells_its_champion(self):
        self.assertEqual(own_package_name(Path("MonkeyKing.own-aa-circle.0123456789abcdef.fantome")), "MonkeyKing")
        self.assertIsNone(own_package_name(Path("danger-guides.fantome")))


class ReleaseTests(unittest.TestCase):
    def builder(self, root):
        b = object.__new__(PatchBuilder)
        b.final_dir = Path(root)
        b.champions_dir = Path(root) / "Champions"
        ahri, ahri_fr, annie, glob = (str(b.champions_dir / n) for n in (
            "Ahri.wad.client", "Ahri.fr_FR.wad.client", "Annie.wad.client", "Global.wad.client"))
        b.chunks_by_wad = {_wkey(w): (w, [({"off": 0}, b"x")]) for w in (ahri, ahri_fr, annie, glob)}
        b.used_slots = {(_wkey(w), 1) for w in (ahri, ahri_fr, annie, glob)}
        b.used_pool = {5}
        return b, ahri, annie

    def test_a_champions_wads_are_left_to_its_own_package(self):
        with tempfile.TemporaryDirectory() as d:
            b, ahri, annie = self.builder(d)
            b.release_champion("Ahri")
            self.assertEqual(len(b.chunks_by_wad), 2)
            self.assertNotIn((_wkey(ahri), 1), b.used_slots)
            self.assertIn((_wkey(annie), 1), b.used_slots)
            self.assertEqual(b.used_pool, {5})

    def test_they_come_back_when_the_own_package_is_not_placed(self):
        with tempfile.TemporaryDirectory() as d:
            b, _ahri, _annie = self.builder(d)
            before = (dict(b.chunks_by_wad), set(b.used_slots))
            own = Path("Ahri.own-aa-circle.0123456789abcdef.fantome")
            self.assertFalse(_add(b, own, lambda p: False))
            self.assertEqual((dict(b.chunks_by_wad), set(b.used_slots)), before)
            self.assertTrue(_add(b, own, lambda p: True))
            self.assertEqual(len(b.chunks_by_wad), 2)

    def test_a_rose_skin_takes_its_champions_wads_and_a_second_skin_of_it_does_not(self):
        from unittest import mock
        from injection.wadalign import own_circle

        with tempfile.TemporaryDirectory() as d, mock.patch.object(
                own_circle, "skin_champion", lambda p, *_: "Ahri" if "skin" in p.name else None):
            b, _ahri, _annie = self.builder(d)
            first, second = [], []
            self.assertTrue(_add(b, Path("custom-skin.fantome"), lambda p: first.append(len(b.chunks_by_wad)) or True))
            b.chunks_by_wad[_wkey(str(b.champions_dir / "Ahri.wad.client"))] = ("x", [])
            self.assertTrue(_add(b, Path("rose-skin.fantome"), lambda p: second.append(len(b.chunks_by_wad)) or True))
            self.assertEqual((first, second), ([2], [3]))  # the second one left the first's in place

    def test_skins_go_after_the_other_packages_in_their_order(self):
        from unittest import mock
        from injection.wadalign import own_circle

        names = ["guides", "skin-b", "camera", "skin-a"]
        with mock.patch.object(own_circle, "skin_champion", lambda p, *_: "X" if p.name.startswith("skin") else None):
            self.assertEqual([p.name for p in own_circle.skins_last([Path(n) for n in names], Path("."))],
                             ["guides", "camera", "skin-b", "skin-a"])

    def test_other_packages_take_nothing_away(self):
        with tempfile.TemporaryDirectory() as d:
            b, _ahri, _annie = self.builder(d)
            self.assertTrue(_add(b, Path("Ahri-skin.fantome"), lambda p: True))
            self.assertEqual(len(b.chunks_by_wad), 4)


class TargetTests(unittest.TestCase):
    def state(self, **kw):
        base = dict(locked_champ_id=103, selected_skin_id=103003, champion_aliases={103: "Ahri"},
                    opponent_champion_ids=set(), is_swiftplay_mode=False)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_your_champion_and_skin(self):
        self.assertEqual(own_circle_target(self.state(), kit="kit.zip"), ("kit.zip", "Ahri", 103003))

    def test_a_name_the_client_did_not_give_comes_from_the_skin_library(self):
        with tempfile.TemporaryDirectory() as d:
            package = Path(d) / "103" / "103001" / "103001.fantome"
            package.parent.mkdir(parents=True)
            with zipfile.ZipFile(package, "w") as zf:
                zf.writestr("WAD/Ahri.wad.client", b"RW")
            self.assertEqual(own_circle_target(self.state(champion_aliases={}), kit="kit.zip", library=Path(d)),
                             ("kit.zip", "ahri", 103003))

    def test_nothing_in_swiftplay_a_mirror_or_without_your_champion(self):
        self.assertIsNone(own_circle_target(self.state(is_swiftplay_mode=True), kit="kit.zip"))
        self.assertIsNone(own_circle_target(self.state(opponent_champion_ids={103}), kit="kit.zip"))
        self.assertIsNone(own_circle_target(self.state(locked_champ_id=None), kit="kit.zip"))
        self.assertIsNone(own_circle_target(self.state(champion_aliases={}), kit="kit.zip"))
        self.assertIsNone(own_circle_target(self.state(selected_skin_id=1003), kit="kit.zip"))


if __name__ == "__main__":
    unittest.main()
