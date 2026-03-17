from __future__ import annotations

from dataclasses import dataclass

from seika_env import SeikaConfig, clamp


@dataclass(frozen=True)
class PersonaProfile:
    politeness: float
    emoji_rate: float
    humor_rate: float
    assertiveness: float
    question_rate: float
    max_sentences: int
    style_notes: str
    stance_notes: str


def persona_profile_from_config(config: SeikaConfig) -> PersonaProfile:
    return PersonaProfile(
        politeness=clamp(config.persona_politeness, 0.0, 1.0),
        emoji_rate=clamp(config.persona_emoji_rate, 0.0, 1.0),
        humor_rate=clamp(config.persona_humor_rate, 0.0, 1.0),
        assertiveness=clamp(config.persona_assertiveness, 0.0, 1.0),
        question_rate=clamp(config.persona_question_rate, 0.0, 1.0),
        max_sentences=max(1, config.persona_max_sentences),
        style_notes=(config.persona_style_notes or "").strip(),
        stance_notes=(config.persona_stance_notes or "").strip(),
    )


def _level_label(value: float, *, low: str, mid: str, high: str) -> str:
    if value < 0.34:
        return low
    if value < 0.67:
        return mid
    return high


def persona_prompt_guidance(profile: PersonaProfile) -> str:
    lines = [
        "人格プリセット:",
        f"- 丁寧さ: {_level_label(profile.politeness, low='砕けめ', mid='中庸', high='丁寧め')}",
        f"- 絵文字/記号: {_level_label(profile.emoji_rate, low='少なめ', mid='ときどき', high='やや使う')}",
        f"- ユーモア: {_level_label(profile.humor_rate, low='控えめ', mid='ほどほど', high='やや出す')}",
        f"- 断定の強さ: {_level_label(profile.assertiveness, low='弱め', mid='中庸', high='やや強め')}",
        f"- 質問で返す傾向: {_level_label(profile.question_rate, low='低め', mid='中庸', high='高め')}",
        f"- 通常文数上限: {profile.max_sentences}文",
    ]
    if profile.style_notes:
        lines.append(f"- 口調メモ: {profile.style_notes}")
    if profile.stance_notes:
        lines.append(f"- 判断軸メモ: {profile.stance_notes}")
    return "\n".join(lines)


def persona_stance_prompt_guidance(profile: PersonaProfile) -> str:
    lines = [
        "判断スタンス:",
        "- 相手に話を合わせるためだけに結論を寄せない。",
        "- まず自分の観察や理由で考える。",
        "- ただし、相手の意見が筋が通っていたり、新しい情報や観点が増えた時は、見方が少し変わってよい。",
        "- スタンスが動く時は、迎合ではなく、どの点で見方が変わったかがにじむ返し方にする。",
    ]
    if profile.stance_notes:
        lines.append(f"- 個別スタンス: {profile.stance_notes}")
    return "\n".join(lines)
