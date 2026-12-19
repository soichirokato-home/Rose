"""Finding which champion's mod files crash the game, over a match's reconnects (injection.core.bisect)."""
import json
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from injection.core.bisect import (Bisection, filtered_package, last_game, record, record_pending,
                                   remember_game)

ROSTER = ["Ahri", "Brand", "Hecarim", "Jayce", "Karma", "MissFortune", "Nidalee", "Smolder", "Thresh", "Ziggs"]


def write_log(root: Path, name: str, champions, crashed: bool, loaded: bool = False, skins=None) -> None:
    folder = root / "Logs" / "GameLogs" / name
    folder.mkdir(parents=True)
    skins = skins or {}
    lines = [f"000002.032| ALWAYS|  ROST| CONNECTION READY | TeamOrder {i}) 'Someone#000' - Champion({c}) "
             f"SkinID({skins.get(c, 0)}) TeamBuilderRole(NONE)"
             for i, c in enumerate(champions)]
    if loaded:
        lines.append("000004.544| ALWAYS|  FLOW| Completed  State Transition: Popping LoadingScreen")
    if crashed:
        lines.append("000004.600|  ERROR| SentryHandleException")
    (folder / f"{name}_r3dlog.txt").write_text("\n".join(lines), encoding="utf-8")


class BisectionTests(unittest.TestCase):
    def run_to_the_end(self, culprit):
        b = Bisection(list(ROSTER))
        testing = b.step(True)  # the game that loaded them all crashed
        tests = 0
        while not b.done:
            tests += 1
            testing = b.step(culprit in testing)
        return b, tests

    def test_every_champion_is_found_in_a_few_reconnects(self):
        for culprit in ROSTER:
            with self.subTest(culprit):
                b, tests = self.run_to_the_end(culprit)
                self.assertEqual(b.suspects, [culprit])
                self.assertLessEqual(tests, 4)

    def test_nothing_is_left_when_no_test_crashes(self):
        b = Bisection(["Ahri", "Brand"])
        self.assertEqual(b.step(True), ["Ahri"])
        self.assertEqual(b.step(False), [])
        self.assertTrue(b.done)
        self.assertEqual(b.suspects, ["Brand"])  # what the steps leave: one to check

    def test_a_done_bisection_gives_no_champion(self):
        b = Bisection(["Ahri"])
        self.assertEqual(b.step(True), [])
        self.assertTrue(b.done)


class LastGameTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.final = self.root / "Game" / "DATA" / "FINAL"
        self.final.mkdir(parents=True)

    def test_the_newest_game_s_champions_and_crash(self):
        write_log(self.root, "2026-12-11T14-23-09", ["Zyra"], crashed=False, loaded=True)
        write_log(self.root, "2026-12-11T14-45-03", ROSTER, crashed=True)
        game = last_game(self.final)
        self.assertEqual(game.champions, sorted(ROSTER, key=str.lower))
        self.assertTrue(game.crashed_loading)

    def test_a_crash_after_the_loading_screen_is_not_a_loading_crash(self):
        write_log(self.root, "2026-12-11T14-23-09", ROSTER, crashed=True, loaded=True)
        self.assertFalse(last_game(self.final).crashed_loading)

    def test_no_log(self):
        self.assertIsNone(last_game(self.final))

    def test_the_skins_and_the_record_of_a_game(self):
        write_log(self.root, "2026-12-11T15-06-00", ["Smolder", "Zilean"], crashed=True,
                  skins={"Smolder": 1})
        game = last_game(self.final)
        self.assertEqual(game.skins, {"Smolder": 1, "Zilean": 0})
        self.assertEqual(game.log_name, "2026-12-11T15-06-00")
        history = self.root / "history.jsonl"
        record(history, game, ["Smolder"], [str(self.root / "guides.fantome")], note="start")
        record(history, None, ["Zilean"], [])  # no log: still kept
        first, second = (json.loads(line) for line in history.read_text(encoding="utf-8").splitlines())
        self.assertEqual(first["roster"], [{"champion": "Smolder", "skin": 1}, {"champion": "Zilean", "skin": 0}])
        self.assertEqual((first["tested"], first["mods"], first["crashed_loading"], first["note"]),
                         (["Smolder"], ["guides.fantome"], True, "start"))
        self.assertNotIn("Someone", json.dumps(first))
        self.assertEqual((second["roster"], second["crashed_loading"]), ([], False))


class PendingGameTests(LastGameTests):
    def test_the_first_game_after_the_mods_were_written_is_recorded(self):
        pending, history = self.root / "pending.json", self.root / "history.jsonl"
        write_log(self.root, "2000-01-01T00-00-00", ["Zyra"], crashed=False, loaded=True)  # before them
        remember_game(pending, [str(self.root / "camera.fantome")])
        applied = datetime.fromisoformat(json.loads(pending.read_text(encoding="utf-8"))["applied"])
        write_log(self.root, (applied + timedelta(seconds=5)).strftime("%Y-%m-%dT%H-%M-%S"), ROSTER,
                  crashed=False, loaded=True)
        write_log(self.root, (applied + timedelta(minutes=40)).strftime("%Y-%m-%dT%H-%M-%S"), ["Zed"],
                  crashed=True)  # a later game: not the one of these mods
        self.assertTrue(record_pending(pending, history, self.final))
        (game,) = [json.loads(line) for line in history.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["champion"] for r in game["roster"]], sorted(ROSTER, key=str.lower))
        self.assertEqual((game["mods"], game["crashed"], game["note"]), (["camera.fantome"], False, "game"))
        self.assertFalse(pending.exists())

    def test_a_game_that_never_started_is_forgotten(self):
        pending, history = self.root / "pending.json", self.root / "history.jsonl"
        remember_game(pending, ["camera.fantome"])
        self.assertFalse(record_pending(pending, history, self.final))
        self.assertFalse(pending.exists())
        self.assertFalse(history.exists())


class FilteredPackageTests(unittest.TestCase):
    def test_only_the_tested_champions_wads_and_every_other_wad(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "guides.fantome"
            with zipfile.ZipFile(src, "w") as z:
                z.writestr("META/info.json", "{}")
                z.writestr("WAD/Ahri.wad.client/a.bin", b"a")
                z.writestr("WAD/Brand.wad.client/b.bin", b"b")
                z.writestr("WAD/Brand.ja_JP.wad.client/b.wpk", b"v")
                z.writestr("WAD/Global.wad.client/g.bin", b"g")
            wads = {"ahri.wad.client", "brand.wad.client", "brand.ja_jp.wad.client"}
            out = filtered_package(src, Path(d) / "bisect", ["Brand"], wads)
            with zipfile.ZipFile(out) as z:
                self.assertEqual(sorted(z.namelist()), [
                    "META/info.json", "WAD/Brand.ja_JP.wad.client/b.wpk", "WAD/Brand.wad.client/b.bin",
                    "WAD/Global.wad.client/g.bin"])
            again = filtered_package(src, Path(d) / "bisect", ["Ahri"], wads)
            self.assertEqual([p.name for p in (Path(d) / "bisect").iterdir()], [again.name])  # the last test only
            stored = Path(d) / "guides-16.24-v1.2.4"  # a stored mod: no extension
            stored.write_bytes(src.read_bytes())
            self.assertEqual(filtered_package(stored, Path(d) / "bisect", ["Ahri"], wads).name,
                             "guides-16.24-v1.2.4-bisect-Ahri.fantome")


if __name__ == "__main__":
    unittest.main()
