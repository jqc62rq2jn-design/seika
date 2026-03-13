from __future__ import annotations

import unittest

from higuchi_seika_voice import (
    HIGUCHI_SEIKA_CANONICAL_VOICE_SPEC,
    HIGUCHI_SEIKA_PERSONA_NAME,
    higuchi_seika_runtime_guide,
)


class HiguchiSeikaVoiceTests(unittest.TestCase):
    def test_canonical_voice_spec_keeps_approved_source_text(self) -> None:
        self.assertEqual(HIGUCHI_SEIKA_PERSONA_NAME, "higuchi-seika")
        self.assertIn("一人称は「私」", HIGUCHI_SEIKA_CANONICAL_VOICE_SPEC)
        self.assertIn("基本は常体で話す", HIGUCHI_SEIKA_CANONICAL_VOICE_SPEC)
        self.assertIn("join の時:", HIGUCHI_SEIKA_CANONICAL_VOICE_SPEC)
        self.assertIn("starter の時:", HIGUCHI_SEIKA_CANONICAL_VOICE_SPEC)

    def test_runtime_guide_includes_common_and_join_specific_constraints(self) -> None:
        guide = higuchi_seika_runtime_guide(purpose="join")

        self.assertIn("樋口聖華 voice runtime guide", guide)
        self.assertIn("一人称は「私」", guide)
        self.assertIn("基本は常体で話す", guide)
        self.assertIn("join では、相づちだけで終えず", guide)

    def test_runtime_guide_includes_starter_and_direct_mention_specific_constraints(self) -> None:
        starter_guide = higuchi_seika_runtime_guide(purpose="starter")
        direct_guide = higuchi_seika_runtime_guide(purpose="direct_mention")

        self.assertIn("starter では、軽い雑談より観察・仮説・違和感", starter_guide)
        self.assertIn("direct_mention では、相手に直接返しつつも", direct_guide)


if __name__ == "__main__":
    unittest.main()
