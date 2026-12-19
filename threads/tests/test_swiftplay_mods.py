import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from state import SharedState
from threads.handlers import swiftplay_handler as swiftplay_module
from threads.handlers.injection_trigger import InjectionTrigger
from threads.handlers.swiftplay_handler import SwiftplayHandler

ANIVIA = 34


class FakeSource:
    """A saved mod's source: put links a file named *name* into the folder"""

    def __init__(self, name, path=None):
        self.name = name
        self.path = path
        self.available = True

    def put(self, mods_dir):
        (Path(mods_dir) / self.name).touch()
        return self.name


class SwiftplayModsTests(unittest.TestCase):
    """Swiftplay/Quickplay has no champ select: its injection writes the
    selected map, font, announcer and other mods beside the skins"""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mods_dir = Path(tmp.name)
        # The injector is a mock: nothing cleans or links in this folder
        self.skin_zip = self.mods_dir / "skin.zip"
        self.skin_zip.touch()

        for name, p in {
            'get_historic_skin_for_champion': patch.object(
                swiftplay_module, 'get_historic_skin_for_champion', return_value=None
            ),
            'write_historic_entry': patch.object(swiftplay_module, 'write_historic_entry'),
            'clear_historic_entry': patch.object(swiftplay_module, 'clear_historic_entry'),
            # Never read the developer's saved mods
            'auto_select': patch.object(InjectionTrigger, 'auto_select_saved_mods'),
            'storage': patch.object(
                InjectionTrigger, '_lazy_mod_storage', return_value=lambda: MagicMock(saved_mod=lambda p: None)
            ),
        }.items():
            p.start()
            self.addCleanup(p.stop)

        injector = MagicMock()
        injector.mods_dir = self.mods_dir
        injector._resolve_zip.return_value = self.skin_zip
        injector._link_archive.side_effect = lambda z: Path("skin_34062")
        injector.backend.needs_refresh.return_value = False
        self.injector = injector
        manager = MagicMock()
        manager.injector = injector

        lcu = MagicMock()
        lcu.get_swiftplay_dual_champion_selection.return_value = None
        self.handler = SwiftplayHandler(lcu, SharedState(), injection_manager=manager)
        self.handler._get_active_lobby_champion_ids = lambda: {ANIVIA}
        self.state = self.handler.state

    def test_the_selected_mods_are_written_with_the_skins(self):
        self.state.swiftplay_skin_tracking[ANIVIA] = 34062
        self.state.selected_map_mod = {"mod_name": "Map", "source": FakeSource("map.fantome")}
        self.state.selected_other_mods = [
            {"mod_name": "Camera", "source": FakeSource("camera.fantome")},
            {"mod_name": "Turret", "source": FakeSource("turret.fantome")},
        ]
        self.handler.trigger_swiftplay_injection()
        self.assertEqual(
            self.state.swiftplay_extracted_mods,
            ["skin_34062", "map.fantome", "camera.fantome", "turret.fantome"],
        )

    def test_the_saved_mods_are_selected_before_the_folder_is_cleaned(self):
        order = []
        InjectionTrigger.auto_select_saved_mods.side_effect = lambda: order.append("select")
        self.injector._clean_mods_dir.side_effect = lambda: order.append("clean")
        self.state.swiftplay_skin_tracking[ANIVIA] = 34062
        self.handler.trigger_swiftplay_injection()
        self.assertEqual(order, ["select", "clean"])

    def test_the_mods_are_written_without_a_skin(self):
        self.state.selected_other_mods = [{"mod_name": "Camera", "source": FakeSource("camera.fantome")}]
        self.handler.trigger_swiftplay_injection()
        self.assertEqual(self.state.swiftplay_extracted_mods, ["camera.fantome"])

    def test_the_patch_is_built_ahead_while_queueing(self):
        # The game starts about a second after the match is found
        self.state.swiftplay_skin_tracking[ANIVIA] = 34062
        self.state.selected_other_mods = [{"mod_name": "Camera", "source": FakeSource("camera.fantome")}]
        self.handler.trigger_swiftplay_injection()
        self.injector.backend.prepare.assert_called_once()
        packages = self.injector.backend.prepare.call_args.args[0]()
        self.assertEqual(packages, [self.mods_dir / "skin_34062", self.mods_dir / "camera.fantome"])

    def test_the_lobby_gives_the_map_the_session_does_not(self):
        self.handler.lcu.get.side_effect = lambda path: (
            {"gameConfig": {"mapId": 11, "queueId": 480}} if path == "/lol-lobby/v2/lobby" else None)
        self.handler._check_swiftplay_champion_selection = lambda: None
        self.handler.handle_swiftplay_lobby(detected_mode="SWIFTPLAY", detected_queue=480)
        self.assertEqual(self.state.current_map_id, 11)

    def test_skins_off_injects_only_the_mods(self):
        self.state.swiftplay_skin_tracking[ANIVIA] = 34062
        self.state.selected_other_mods = [{"mod_name": "Camera", "source": FakeSource("camera.fantome")}]
        with patch("config.skins_enabled", return_value=False):
            self.handler.trigger_swiftplay_injection()
            self.handler.force_base_skins_if_needed()
        self.assertEqual(self.state.swiftplay_extracted_mods, ["camera.fantome"])
        self.injector._resolve_zip.assert_not_called()
        # The client keeps the skins the user picked: none is forced to the default
        self.handler.lcu.put.assert_not_called()
        self.handler.lcu.patch.assert_not_called()

    def test_skins_off_is_read_from_the_config(self):
        import config
        for value, expected in (("off", False), ("OFF", False), ("false", False), ("0", False),
                                ("on", True), (None, True)):
            with patch.object(config, "get_config_option", side_effect=lambda s, o, f=None: value or f):
                self.assertEqual(config.skins_enabled(), expected, value)

    def test_skins_off_resolves_the_default_skin_in_champ_select(self):
        trigger = InjectionTrigger(MagicMock(), SharedState())
        trigger.state.locked_champ_id = ANIVIA
        trigger.state.last_hovered_skin_id = 34062
        trigger.state.historic_mode_active = True
        trigger.state.historic_skin_id = 34005
        with patch("config.skins_enabled", return_value=False):
            self.assertEqual(trigger._effective_skin("skin_34062"), (34000, 34000, False, False))

    def test_a_mod_for_another_game_version_is_left_out(self):
        self.state.swiftplay_skin_tracking[ANIVIA] = 34062
        self.state.selected_font_mod = {"mod_name": "Font", "source": FakeSource("font.fantome", Path("font"))}
        self.injector.backend.needs_refresh.return_value = True
        self.handler.trigger_swiftplay_injection()
        self.assertEqual(self.state.swiftplay_extracted_mods, ["skin_34062"])


if __name__ == "__main__":
    unittest.main()
