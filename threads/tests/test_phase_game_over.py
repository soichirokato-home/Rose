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


class SwiftplayReadyCheckTests(unittest.TestCase):
    """Swiftplay's champion select lasts about a second before the game starts,
    too short to write the mods: they are written at the ready check."""

    def setUp(self):
        import threading

        self.state = SharedState()
        self.state.is_swiftplay_mode = True
        self.swiftplay = MagicMock()
        self.swiftplay._apply_lock = threading.Lock()
        self.swiftplay._injection_triggered = True
        self.handler = PhaseHandler(MagicMock(), self.state, injection_manager=MagicMock(),
                                    swiftplay_handler=self.swiftplay)
        patcher = patch("threads.handlers.phase_handler.threading.Thread")
        self.thread = patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_mods_are_written_at_the_ready_check(self):
        self.state.swiftplay_extracted_mods = ["danger-guides"]
        self.handler.handle_phase_change("ReadyCheck", "Matchmaking")
        self.thread.assert_called_once()
        self.assertIs(self.thread.call_args.kwargs["target"], self.swiftplay.run_swiftplay_injection)
        self.thread.return_value.start.assert_called_once()

    def test_nothing_to_write_at_the_ready_check(self):
        self.state.swiftplay_extracted_mods = []
        self.handler.handle_phase_change("ReadyCheck", "Matchmaking")
        self.thread.assert_not_called()

    def test_a_ready_check_of_another_queue_writes_nothing(self):
        self.state.is_swiftplay_mode = False
        self.state.swiftplay_extracted_mods = ["danger-guides"]
        with patch.object(self.handler, "_request_ui_destruction"):
            self.handler.handle_phase_change("ReadyCheck", "Matchmaking")
        self.thread.assert_not_called()

    def test_back_in_the_queue_the_mods_are_put_back(self):
        """Written at a ready check someone declined: restored, then made again"""
        self.state.swiftplay_extracted_mods = []
        self.swiftplay.trigger_swiftplay_injection.side_effect = (
            lambda: setattr(self.swiftplay, "_injection_triggered", True))
        self.handler.handle_phase_change("Matchmaking", "ReadyCheck")
        self.handler.injection_manager.restore_game_files.assert_called_once()
        self.swiftplay.trigger_swiftplay_injection.assert_called_once()

    def test_mods_still_waiting_are_not_made_again(self):
        self.state.swiftplay_extracted_mods = ["danger-guides"]
        self.handler.handle_phase_change("Matchmaking", "Lobby")
        self.swiftplay.trigger_swiftplay_injection.assert_not_called()


if __name__ == "__main__":
    unittest.main()
