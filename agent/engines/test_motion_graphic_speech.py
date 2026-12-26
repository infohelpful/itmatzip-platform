"""음성 인식 결과 → 자막 줄과 단어 시점 (모델 없이)."""
import unittest

from engines import motion_graphic_ctx as mgx
from engines import motion_graphic_scene as mgs
from engines import motion_graphic_speech as mgsp

WORDS = [[0.0, 0.4, "이"], [0.4, 0.9, "램은"], [0.9, 1.6, "512MB입니다."], [2.6, 3.0, "크롬"], [3.0, 3.4, "탭"], [3.4, 4.0, "하나도"], [4.0, 4.9, "버겁습니다."]]


class Speech(unittest.TestCase):
    def test_lines_break_at_sentence_and_breath(self):
        cues = mgsp.to_cues(WORDS)
        self.assertEqual([c.text for c in cues], ["이 램은 512MB입니다.", "크롬 탭 하나도 버겁습니다."])
        self.assertEqual((cues[1].start, cues[1].end), (2.6, 4.9))

    def test_long_speech_is_cut_and_nothing_is_lost(self):
        words = [[i * 0.3, i * 0.3 + 0.3, f"단어{i}"] for i in range(60)]
        cues = mgsp.to_cues(words)
        self.assertEqual(" ".join(c.text for c in cues).split(), [w[2] for w in words])
        self.assertTrue(all(len(c.text) <= mgsp.LINE_CHARS and c.end - c.start <= mgsp.LINE_SEC + 0.4 for c in cues))

    def test_srt_round_trip(self):
        cues = mgsp.to_cues(WORDS)
        self.assertEqual(mgx.parse_srt(mgsp.to_srt(cues)), cues)

    def test_real_word_time_is_used(self):
        subs = {1: {"a": 0.0, "b": 2.0, "t": "이 램은 512MB 입니다"}, 2: {"a": 2.5, "b": 5.0, "t": "크롬탭 하나도 버거운 용량"}}
        self.assertEqual(mgsp.attach_words(subs, WORDS), 2)
        self.assertAlmostEqual(mgs.word_time(subs[1], 1), 0.4)
        self.assertAlmostEqual(mgs.word_time(subs[2], 1), 3.4)  # 띄어쓰기가 달라도 글자로 맞춘다
        self.assertTrue(all(a <= b for a, b in zip(subs[2]["w"], subs[2]["w"][1:])))

    def test_different_script_keeps_the_estimate(self):
        subs = {1: {"a": 0.0, "b": 2.0, "t": "전혀 다른 문장이 적혀 있다"}}
        self.assertEqual(mgsp.attach_words(subs, WORDS), 0)
        self.assertNotIn("w", subs[1])


if __name__ == "__main__":
    unittest.main()
