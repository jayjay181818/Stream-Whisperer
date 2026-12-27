"""Offline PCM ownership and sample conversion checks. No model or FFmpeg needed."""

import io
import unittest

import numpy as np

from core.audio_reader import PcmReader


class ReaderTests(unittest.TestCase):
    def test_every_int16_value_across_chunk_boundaries(self):
        samples = np.arange(-32768, 32768, dtype=np.int16)
        reader = PcmReader(io.BytesIO(samples.tobytes()), recording=True)
        self.addCleanup(reader.close)
        chunks = []
        while (chunk := reader.read_chunk(16000, 16000)) is not None:
            self.assertEqual(chunk.audio.dtype, np.float32)
            self.assertTrue(chunk.audio.flags.writeable)
            self.assertEqual(chunk.start, len(chunks) * 16000)
            self.assertEqual(chunk.end, chunk.start + len(chunk.audio))
            chunks.append(chunk.audio)
        np.testing.assert_array_equal(np.concatenate(chunks), samples.astype(np.float32) / 32768.0)

    def test_retained_pause_snapshot_does_not_block_buffer_resize(self):
        class RetainingSegmenter:
            max_samples = 8

            def next_cut(self, audio):
                self.snapshot = audio
                return 4

            def reset(self):
                pass

        samples = np.arange(12, dtype=np.int16)
        reader = PcmReader(io.BytesIO(samples.tobytes()), recording=True)
        self.addCleanup(reader.close)
        segmenter = RetainingSegmenter()
        first = reader.read_chunk(8, 8, segmenter=segmenter)
        second = reader.read_chunk(8, 8)
        self.assertFalse(segmenter.snapshot.flags.writeable)
        np.testing.assert_array_equal(segmenter.snapshot, samples[:8])
        self.assertEqual((first.start, first.end, second.start, second.end), (0, 4, 4, 12))


if __name__ == "__main__":
    unittest.main()
