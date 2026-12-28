import io
import unittest

from codeclash.runtime.battlesnake_http import FRAME, MAX_RESPONSE, read_frame


class BattleSnakeTransport(unittest.TestCase):
    def test_consecutive_responses_stay_separate(self):
        first = b'{"move":"up"}'
        second = b'{"move":"down"}'
        stream = io.BytesIO(
            FRAME.pack(7, 200, len(first))
            + first
            + FRAME.pack(9, 200, len(second))
            + second
        )
        self.assertEqual(read_frame(stream, MAX_RESPONSE), (7, 200, first))
        self.assertEqual(read_frame(stream, MAX_RESPONSE), (9, 200, second))

    def test_incomplete_and_oversize_frames_are_rejected(self):
        with self.assertRaises(EOFError):
            read_frame(io.BytesIO(FRAME.pack(1, 200, 3) + b"hi"), MAX_RESPONSE)
        with self.assertRaises(ValueError):
            read_frame(io.BytesIO(FRAME.pack(1, 200, MAX_RESPONSE + 1)), MAX_RESPONSE)
