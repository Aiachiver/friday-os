"""Regressions for quiet speech, explicit local commands, and voice consent."""

import unittest
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

from app.brain.local_commands import parse_local_command
from app.core.voice_routing import route_spoken_text
from app.voice.utterance_gate import UtteranceGate


class SpeechGateTests(unittest.TestCase):
    def test_waits_for_speech_before_ending(self):
        gate = UtteranceGate()
        for _ in range(14):
            self.assertIsNone(gate.feed(0.0005, .5))
        self.assertFalse(gate.speech_seen)
        self.assertIsNone(gate.feed(.007, .5))
        self.assertTrue(gate.speech_seen)
        for _ in range(3):
            self.assertIsNone(gate.feed(.0005, .5))
        self.assertEqual(gate.feed(.0005, .5), "complete")

    def test_brief_pause_does_not_cut_off_command(self):
        gate = UtteranceGate()
        self.assertIsNone(gate.feed(.015, .5))
        for _ in range(3):
            self.assertIsNone(gate.feed(.001, .5))
        self.assertIsNone(gate.feed(.012, .5))
        self.assertEqual(gate.silent_for, 0)

    def test_no_speech_has_its_own_timeout(self):
        gate = UtteranceGate()
        for _ in range(15):
            self.assertIsNone(gate.feed(0, .5))
        self.assertEqual(gate.feed(0, .5), "no_speech")

    def test_noise_floor_adapts(self):
        gate = UtteranceGate(noise_floor=.009)
        self.assertIsNone(gate.feed(.010, 1))
        self.assertFalse(gate.speech_seen)
        self.assertIsNone(gate.feed(.030, .5))
        self.assertTrue(gate.speech_seen)

    def test_hard_cap_still_applies(self):
        gate = UtteranceGate(max_duration=3)
        for _ in range(2):
            self.assertIsNone(gate.feed(.1, 1))
        self.assertEqual(gate.feed(.1, 1), "complete")


class PrivateCommandsTests(unittest.TestCase):
    def test_explicit_application_and_hinglish(self):
        self.assertEqual(parse_local_command("Friday, open Chrome").arguments, {"name": "chrome"})
        self.assertEqual(parse_local_command("Chrome kholo").tool, "open_application")
        self.assertIsNone(parse_local_command("Open arbitrary-script.bat"))

    def test_browser_search_and_case(self):
        intent = parse_local_command("Search YouTube for Java & DSA")
        self.assertEqual(intent.tool, "open_web_page")
        url = urlsplit(intent.arguments["url"])
        self.assertEqual(url.hostname, "www.youtube.com")
        self.assertEqual(parse_qs(url.query)["search_query"], ["Java & DSA"])
        self.assertEqual(parse_local_command("open youtube and search for Python").tool, "open_web_page")

    def test_spotify_opens_results_not_claiming_playback(self):
        intent = parse_local_command("Play a song on Spotify")
        self.assertEqual(intent.tool, "open_web_page")
        self.assertIn("open.spotify.com/search/", intent.arguments["url"])
        self.assertNotIn("playing", intent.announce.lower())

    def test_volume_validation(self):
        self.assertEqual(parse_local_command("volume 50 kr do").arguments, {"percent": 50})
        self.assertTrue(parse_local_command("volume 150").reply)
        self.assertEqual(parse_local_command("mute").arguments, {"percent": 0})

    def test_dangerous_action_requires_confirmation(self):
        self.assertTrue(parse_local_command("delete file C:\\Users\\Me\\notes.txt").confirmation)
        self.assertTrue(parse_local_command("restart pc").confirmation)
        self.assertTrue(parse_local_command("close Chrome").confirmation)

    def test_notes_and_reminders(self):
        note = parse_local_command("Note Study: Revise Java")
        self.assertEqual(note.arguments, {"title": "Study", "content": "Revise Java"})
        now = datetime(2026, 12, 27, 10, 0)
        reminder = parse_local_command("Remind me in 10 minutes to Study", now=now)
        self.assertEqual(reminder.arguments["due_at_iso"], "2026-12-27T10:10:00")
        self.assertEqual(reminder.arguments["text"], "Study")

    def test_arithmetic_is_local_and_bounded(self):
        self.assertEqual(parse_local_command("calculate 25 * 7").reply, "The answer is 175.")
        self.assertIsNone(parse_local_command("calculate __import__('os')"))
        self.assertTrue(parse_local_command("calculate 2 ** 100000").reply)

    def test_protect_credentials(self):
        self.assertFalse(parse_local_command("remember my password is hello").tool)
        self.assertFalse(parse_local_command("search Google for API_KEY=secret").tool)

    def test_memory_and_file_path(self):
        self.assertEqual(parse_local_command("remember my name is Suraj").arguments["value"], "Suraj")
        self.assertEqual(parse_local_command("find resume in Documents").tool, "search_files")
        self.assertEqual(parse_local_command("read file C:\\Users\\Me\\Test.txt").arguments["path"],
                         "C:\\Users\\Me\\Test.txt")


class VoiceConsentTests(unittest.TestCase):
    def test_default_is_local(self):
        self.assertEqual(route_spoken_text("Explain recursion", session_cloud=False, explicit_cloud_enabled=False),
                         ("Explain recursion", False))

    def test_session_requires_explicit_enablement(self):
        self.assertEqual(route_spoken_text("Explain recursion", session_cloud=True, explicit_cloud_enabled=False),
                         ("Explain recursion", True))

    def test_private_prefix_overrides_session(self):
        self.assertEqual(route_spoken_text("Private, remember my name is Suraj", session_cloud=True,
                                           explicit_cloud_enabled=True), ("remember my name is Suraj", False))

    def test_single_turn_voice_permission(self):
        self.assertEqual(route_spoken_text("Ask AI: explain recursion", session_cloud=False, explicit_cloud_enabled=True),
                         ("explain recursion", True))
        self.assertEqual(route_spoken_text("Ask AI: explain recursion", session_cloud=False, explicit_cloud_enabled=False),
                         ("Ask AI: explain recursion", False))


if __name__ == "__main__":
    unittest.main()
