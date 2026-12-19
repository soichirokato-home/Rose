import unittest
from unittest.mock import MagicMock, patch

from state import SharedState
from threads.handlers.phase_handler import PhaseHandler


class GameLeftRestoreTests(unittest.TestCase):
    """The game's files go back to their own when the game is left, not at the
    next lobby: its process is watched from the moment it runs."""

    def setUp(self):
        self.manager = MagicMock()
        self.handler = PhaseHandler(MagicMock(), SharedState(), injection_manager=self.manager)
        patcher = patch("ui.core.user_interface.get_user_interface")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_game_that_starts_is_watched_for_its_exit(self):
        for phase in ("GameStart", "InProgress"):
            with self.subTest(phase):
                self.manager.reset_mock()
                self.handler.handle_phase_change(phase, "ChampSelect")
                self.manager.watch_game_exit.assert_called_once()
                self.manager.restore_game_files.assert_not_called()  # it is still to load them

    def test_a_game_that_was_left_has_its_files_restored(self):
        """Its end, or the client offering to reconnect (closed with Alt+F4, crashed)"""
        for phase in ("WaitingForStats", "PreEndOfGame", "EndOfGame", "Reconnect"):
            with self.subTest(phase):
                self.manager.reset_mock()
                self.handler.handle_phase_change(phase, "InProgress")
                self.manager.restore_game_files.assert_called_once()

    def test_a_reconnect_applies_the_last_selection_again(self):
        self.handler.handle_phase_change("Reconnect", "InProgress")
        self.manager.reapply_for_reconnect.assert_called_once()
        self.manager.forget_last_selection.assert_not_called()
        (still_reconnecting,) = self.manager.reapply_for_reconnect.call_args.args
        self.handler.state.phase = "Reconnect"
        self.assertTrue(still_reconnecting())
        self.handler.state.phase = "InProgress"
        self.assertFalse(still_reconnecting())

    def test_the_reconnect_screen_is_told_how_the_mods_go(self):
        import json

        sent = []
        self.handler.state.ui_skin_thread = MagicMock()
        self.handler.state.ui_skin_thread.broadcaster.broadcast_raw.side_effect = sent.append
        self.handler.handle_phase_change("Reconnect", "InProgress")
        status = self.manager.reapply_for_reconnect.call_args.kwargs["status"]
        status("ready", ["camera.fantome"])
        self.assertEqual([json.loads(m) for m in sent],
                         [{"type": "reconnect-mods", "state": "ready", "mods": ["camera.fantome"]}])

    def test_disabling_the_mods_forgets_the_selection(self):
        from injection.core.manager import InjectionManager

        manager = InjectionManager.__new__(InjectionManager)
        manager._initialized = True
        manager.injector = MagicMock()
        manager.stop_injection_by_user()
        manager.injector.forget_last_selection.assert_called_once()
        manager.injector.stop_injection.assert_called_once()

    def test_a_finished_match_forgets_the_selection(self):
        for phase in ("WaitingForStats", "PreEndOfGame", "EndOfGame", "Matchmaking"):
            with self.subTest(phase):
                self.manager.reset_mock()
                self.handler.handle_phase_change(phase, "InProgress")
                self.manager.forget_last_selection.assert_called_once()
                self.manager.reapply_for_reconnect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
