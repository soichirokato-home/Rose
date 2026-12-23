"""The record of the games the mods were written for (injection.core.game_history)."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from injection.core.game_history import first_game_since, record, record_pending, remember_game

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


class GameCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.final = self.root / "Game" / "DATA" / "FINAL"
        self.final.mkdir(parents=True)


class GameRecordTests(GameCase):
    def test_a_game_s_champions_and_crash(self):
        write_log(self.root, "2026-12-11T14-45-03", ROSTER, crashed=True)
        game = first_game_since(self.final, datetime(2026, 1, 1))
        self.assertEqual(game.champions, sorted(ROSTER, key=str.lower))
        self.assertTrue(game.crashed_loading)

    def test_a_crash_after_the_loading_screen_is_not_a_loading_crash(self):
        write_log(self.root, "2026-12-11T14-23-09", ROSTER, crashed=True, loaded=True)
        self.assertFalse(first_game_since(self.final, datetime(2026, 1, 1)).crashed_loading)

    def test_no_log(self):
        self.assertIsNone(first_game_since(self.final, datetime(2026, 1, 1)))

    def test_the_skins_and_the_record_of_a_game(self):
        write_log(self.root, "2026-12-11T15-06-00", ["Smolder", "Zilean"], crashed=True,
                  skins={"Smolder": 1})
        game = first_game_since(self.final, datetime(2026, 1, 1))
        self.assertEqual(game.skins, {"Smolder": 1, "Zilean": 0})
        self.assertEqual(game.log_name, "2026-12-11T15-06-00")
        history = self.root / "history.jsonl"
        record(history, game, [str(self.root / "guides.fantome")], note="game")
        record(history, None, [])  # no log: still kept
        first, second = (json.loads(line) for line in history.read_text(encoding="utf-8").splitlines())
        self.assertEqual(first["roster"], [{"champion": "Smolder", "skin": 1}, {"champion": "Zilean", "skin": 0}])
        self.assertEqual((first["mods"], first["crashed_loading"], first["note"]),
                         (["guides.fantome"], True, "game"))
        self.assertNotIn("Someone", json.dumps(first))
        self.assertEqual((second["roster"], second["crashed_loading"]), ([], False))


class PendingGameTests(GameCase):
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


if __name__ == "__main__":
    unittest.main()
