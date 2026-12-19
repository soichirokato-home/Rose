"""Where a mod's hosted parts may go: a champion's WAD lends its slots to that
champion's files only, and a champion's CharacterRecord stays in its BIN's own
slot. On stand-in WADs: nothing touches League."""
import struct
import unittest
from pathlib import Path
from unittest.mock import patch

from injection.tests.test_wadalign_build import make_wad, noise
from injection.tests.test_wadalign_mods import HOSTS, MAP_BIN, ModCase, mod_package
from injection.wadalign.build import PatchBuilder
from injection.wadalign.mods import _champion_of, _slot_reachable, fnv1a
from injection.wadalign.propbin import PropBin
from injection.wadalign.wad import make_frame, path_hash, wad_toc_file

ASHE_BIN = "data/characters/ashe/ashe.bin"
SONA_FREED = "assets/characters/sona/skins/skin75/sona_skin75_sfx_events.tex"
ASHE_FREED = "assets/characters/ashe/skins/skin5/ashe_skin5.tex"


def objects_prop(objects):
    """A BIN of (class, path, size) objects zstd cannot shrink much."""
    pb = PropBin(3, [], [], [])
    for n, (cls, name, size) in enumerate(objects):
        text = bytes(65 + b % 26 for b in noise(size, 40 + n))
        pb.objects.append(struct.pack("<IH", fnv1a(name), 1) + struct.pack("<IBH", 0x11112222, 0x10, len(text)) + text)
        pb.classes.append(fnv1a(cls))
    return pb.to_bytes()


class ChampionOfTests(unittest.TestCase):
    def test_a_champion_s_wads_and_no_other(self):
        self.assertEqual(_champion_of("C:/Game/DATA/FINAL/Champions/Ashe.wad.client"), "ashe")
        self.assertEqual(_champion_of("C:\\Game\\DATA\\FINAL\\Champions\\Ashe.ja_JP.wad.client"), "ashe")
        self.assertIsNone(_champion_of("C:/Game/DATA/FINAL/Global.wad.client"))
        self.assertIsNone(_champion_of("C:/Game/DATA/FINAL/Maps/Shipping/Map11.wad.client"))

    def test_a_champion_s_slot_holds_that_champion_s_files_only(self):
        sona = "C:/Game/DATA/FINAL/Champions/Sona.wad.client"
        self.assertTrue(_slot_reachable(sona, "sona"))
        self.assertFalse(_slot_reachable(sona, "ashe"))
        self.assertFalse(_slot_reachable(sona, None))
        self.assertTrue(_slot_reachable("C:/Game/DATA/FINAL/Global.wad.client", "ashe"))
        self.assertTrue(_slot_reachable("", None))


class ChampionHostTests(ModCase):
    def setUp(self):
        super().setUp()
        champions = self.final / "Champions"
        # Freed slots smaller than Global's hosts: taken first when they may be
        make_wad(champions / "Ashe.wad.client", {
            path_hash(ASHE_BIN): make_frame(noise(1500, 30), 3),
            path_hash(ASHE_FREED): make_frame(noise(9000, 31), 3),
        })
        make_wad(champions / "Sona.wad.client", {path_hash(SONA_FREED): make_frame(noise(8000, 32), 3)})
        self.freed = []
        for name, path in (("Ashe", ASHE_FREED), ("Sona", SONA_FREED)):
            wad = str(champions / f"{name}.wad.client")
            _, toc = wad_toc_file(wad)
            self.freed.append((path, path_hash(path), toc[path_hash(path)], wad))

    def pool(self, b):
        return b.host_pool().with_slots(self.freed)

    def test_the_pool_offers_a_champion_s_freed_slots_to_its_own_files_only(self):
        pool = self.pool(PatchBuilder(self.final, 11))
        def paths(owner):
            return {p for p, _ph, _e, _w in pool.candidates(100, 100, lambda w, ph: True, owner=owner)}
        self.assertEqual(paths("ashe"), set(HOSTS) | {ASHE_FREED})
        self.assertEqual(paths("sona"), set(HOSTS) | {SONA_FREED})
        self.assertEqual(paths(None), set(HOSTS))

    def test_a_champion_s_bin_is_never_hosted_in_another_champion_s_wad(self):
        """A mod for every champion crashed entering the game: Ashe's BIN was
        linked to its objects hosted in Sona's WAD, which a game without Sona
        does not open"""
        big = objects_prop([("SpellObject", "Characters/Ashe/Spells/A", 5000)])
        mod = mod_package(self.root / "ashe.fantome", {"Ashe.wad.client": {ASHE_BIN: big}})
        b = PatchBuilder(self.final, 11)
        with patch.object(PatchBuilder, "host_pool", lambda builder, pool=self.pool(b): pool):
            self.assertTrue(b.add(mod))
        p = b.patch()
        stub = PropBin.parse(self.slot_bytes(p, "Ashe.wad.client", ASHE_BIN))
        links = [d.decode("latin1") for d in stub.dependencies]
        self.assertTrue(links)
        self.assertNotIn(SONA_FREED, links)
        self.assertTrue(set(links) <= set(HOSTS) | {ASHE_FREED})

    def test_a_character_record_stays_in_its_bin_s_own_slot(self):
        """Hosted, a champion's ability icons were missing in game"""
        record = ("CharacterRecord", "Characters/Ashe/CharacterRecords/Root")
        data = objects_prop([(*record, 700), ("SpellObject", "Characters/Ashe/Spells/A", 650),
                             ("SpellObject", "Characters/Ashe/Spells/B", 650)])
        mod = mod_package(self.root / "map.fantome", {"Map11.wad.client": {MAP_BIN: data}})
        b = PatchBuilder(self.final, 11)
        self.assertTrue(b.add(mod))
        p = b.patch()
        stub = PropBin.parse(self.slot_bytes(p, "Map11.wad.client", MAP_BIN))
        self.assertTrue(stub.dependencies)  # something was hosted
        self.assertIn(fnv1a(record[0]), stub.classes)
        hosted = PropBin.parse(self.slot_bytes(p, "Global.wad.client", stub.dependencies[0].decode()))
        self.assertNotIn(fnv1a(record[0]), hosted.classes)


if __name__ == "__main__":
    unittest.main()
