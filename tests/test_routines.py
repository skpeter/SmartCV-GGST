from __future__ import annotations

from game_harness import CommonTests, GameTestCase, frame

CHARACTER_SELECT = frame([((115, 55), (187, 0, 3)), ((1805, 55), (10, 108, 173))])
VERSUS = frame([((1050, 195), (64, 132, 207))])
ROUND_START = frame(boxes=[((955, 470, 975, 660), (200, 15, 15))])
HUD = [((863, 188), (114, 118, 104)), ((1055, 188), (114, 118, 104))]
P1_WINS_ROUND = frame(HUD + [((866, 128), (200, 200, 200))])
P2_WINS_ROUND = frame(HUD + [((1052, 128), (200, 200, 200))])


class GgstTests(CommonTests, GameTestCase):
    game = "ggst"

    def _start_match(self):
        self.poll(CHARACTER_SELECT)
        self.assertEqual(self.payload["state"], "character_select")
        self.poll(VERSUS)
        self.assertEqual(self.payload["state"], "loading")
        self.read_text.side_effect = [["SOL BADGUY"], ["KY KISKE"], ["Tag One"], ["Tag Two"]]
        self.poll(ROUND_START)
        self.read_text.side_effect = None
        self.assertEqual(self.payload["state"], "in_game")

    def test_match_reads_characters_and_tags(self):
        self._start_match()
        self.assertEqual([p["character"] for p in self.players], ["Sol Badguy", "Ky Kiske"])
        self.assertEqual([p["name"] for p in self.players], ["Tag One", "Tag Two"])

    def test_player_one_wins_the_match(self):
        self._start_match()
        self.poll(P1_WINS_ROUND, times=2)
        self.assertEqual(self.rounds(), [2, 1])
        self.poll(P1_WINS_ROUND, times=2)
        self.assertEqual(self.rounds(), [2, 0])
        self.assertEqual(self.payload["state"], "game_end")

    def test_player_two_wins_a_round(self):
        self._start_match()
        self.poll(P2_WINS_ROUND, times=2)
        self.assertEqual(self.rounds(), [1, 2])

    def test_failed_ocr_stops_after_the_retry_limit(self):
        self.payload["state"] = "loading"
        self.poll(frame(), times=20)
        self.assertEqual(self.read_text.call_count, 4 * self.routines.CHAR_OCR_MAX_TRIES)
