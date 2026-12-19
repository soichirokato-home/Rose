"""Your teammates' champions left as the game has them ([General] mods_on_teammates = off).

The game's files and processes are stand-ins: nothing here touches League.
"""
import os
import unittest
from types import SimpleNamespace

from injection.core.teammates import teammates_from_session, teammates_untouched
from injection.tests.test_wadalign_backend import BackendCase, placed
from injection.wadalign.build import Patch, WadPatch


def wad(path):
    return WadPatch(game=path, size=1, toc_sha256="")


class LeaveUntouchedTests(BackendCase):
    def patch_of(self, *rels):
        final = self.root / "Game" / "DATA" / "FINAL"
        return Patch(wads=[wad(os.path.join(final, *r.split("/"))) for r in rels], skins=["guides.fantome"])

    def names(self, patch):
        final = self.root / "Game" / "DATA" / "FINAL"
        return [os.path.relpath(w.game, final).replace(os.sep, "/") for w in patch.wads]

    def test_a_teammate_s_wads_are_left_out_and_nothing_else(self):
        self.backend.untouched_source = lambda: ["Ahri", "MonkeyKing"]
        patch = self.patch_of("Global.wad.client", "Champions/Ahri.wad.client", "Champions/Ahri.ja_JP.wad.client",
                              "Champions/Annie.wad.client", "Champions/MonkeyKing.wad.client",
                              "Maps/Shipping/Map12.wad.client")
        kept = self.backend.leave_untouched(patch)
        self.assertEqual(self.names(kept), ["Global.wad.client", "Champions/Annie.wad.client",
                                            "Maps/Shipping/Map12.wad.client"])
        self.assertEqual(kept.skins, ["guides.fantome"])
        self.assertEqual(len(patch.wads), 6)  # the patch built ahead is not changed

    def test_only_a_champion_s_own_wads_are_matched(self):
        self.backend.untouched_source = lambda: ["Ahri"]
        patch = self.patch_of("Champions/AhriSomething.wad.client", "Ahri.wad.client")
        self.assertEqual(self.names(self.backend.leave_untouched(patch)),
                         ["Champions/AhriSomething.wad.client", "Ahri.wad.client"])

    def test_nobody_named_or_a_broken_source_writes_the_whole_patch(self):
        patch = self.patch_of("Champions/Ahri.wad.client")
        self.assertIs(self.backend.leave_untouched(patch), patch)

        def broken():
            raise RuntimeError("no state")
        self.backend.untouched_source = broken
        self.assertIs(self.backend.leave_untouched(patch), patch)

    def test_the_patch_written_leaves_the_teammates_out(self):
        self.game_running([])
        built = self.patch_of("Global.wad.client", "Champions/Ahri.wad.client", "Champions/Annie.wad.client")
        builder = placed()
        builder.patch.return_value = built
        self.builder(builder)
        self.backend.untouched_source = lambda: ["Ahri"]
        self.assertTrue(self.backend.apply_mods(self.mods, ["1001"]))
        written = self.backend.store.apply.call_args.args[0]
        self.assertEqual(self.names(written), ["Global.wad.client", "Champions/Annie.wad.client"])


class TeammatesTests(unittest.TestCase):
    SESSION = {
        "myTeam": [{"cellId": 0, "championId": 103}, {"cellId": 1, "championId": 62},
                   {"cellId": 2, "championId": 1}, {"cellId": 3, "championId": 0}],
        "theirTeam": [{"cellId": 5, "championId": 0}, {"cellId": 6, "championId": 1}],
    }

    def test_the_session_gives_your_teammates_and_the_champions_the_other_team_shows(self):
        mine, theirs = teammates_from_session(self.SESSION, 2)
        self.assertEqual(mine, {103, 62})
        self.assertEqual(theirs, {1})

    def state(self, **kw):
        base = dict(teammate_champion_ids={103, 62, 1}, opponent_champion_ids=set(), locked_champ_id=None,
                    champion_aliases={103: "Ahri", 62: "MonkeyKing", 1: "Annie"}, is_swiftplay_mode=False)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_teammates_are_named_by_their_wad(self):
        self.assertEqual(teammates_untouched(self.state(), on_teammates=False), ["Ahri", "Annie", "MonkeyKing"])

    def test_your_champion_and_one_the_other_team_also_plays_keep_the_mods(self):
        state = self.state(locked_champ_id=103, opponent_champion_ids={1})
        self.assertEqual(teammates_untouched(state, on_teammates=False), ["MonkeyKing"])

    def test_a_champion_without_a_known_name_keeps_the_mods(self):
        state = self.state(champion_aliases={62: "MonkeyKing"})
        self.assertEqual(teammates_untouched(state, on_teammates=False), ["MonkeyKing"])

    def test_nothing_is_left_untouched_when_the_mods_go_on_teammates_or_in_swiftplay(self):
        self.assertEqual(teammates_untouched(self.state(), on_teammates=True), [])
        self.assertEqual(teammates_untouched(self.state(is_swiftplay_mode=True), on_teammates=False), [])


if __name__ == "__main__":
    unittest.main()
