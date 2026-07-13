"""ElevenLabs v3 voice-direction tag guidance."""

from __future__ import annotations


ELEVENLABS_V3_TAG_GUIDE = {
    "not_a_whitelist": True,
    "officially_documented_examples": {
        "voice_related": (
            "[laughs]",
            "[laughs harder]",
            "[starts laughing]",
            "[wheezing]",
            "[whispers]",
            "[sighs]",
            "[exhales]",
            "[sarcastic]",
            "[curious]",
            "[excited]",
            "[crying]",
            "[snorts]",
            "[mischievously]",
        ),
        "sound_effects": (
            "[gunshot]",
            "[applause]",
            "[clapping]",
            "[explosion]",
            "[swallows]",
            "[gulps]",
        ),
        "unique_and_special": (
            "[strong X accent]",
            "[sings]",
            "[woo]",
            "[fart]",
        ),
    },
    "enhance_prompt_examples": {
        "directions": (
            "[happy]",
            "[sad]",
            "[excited]",
            "[angry]",
            "[whisper]",
            "[annoyed]",
            "[appalled]",
            "[thoughtful]",
            "[surprised]",
        ),
        "non_verbal": (
            "[laughing]",
            "[chuckles]",
            "[sighs]",
            "[clears throat]",
            "[short pause]",
            "[long pause]",
            "[exhales sharply]",
            "[inhales deeply]",
        ),
    },
    "documented_example_tags": (
        "[frustrated sigh]",
        "[happy gasp]",
        "[pauses]",
        "[dismissive]",
        "[cute]",
        "[happy]",
        "[giggles]",
        "[laughing hysterically]",
        "[singing quickly]",
        "[professional]",
        "[sympathetic]",
        "[questioning]",
        "[reassuring]",
        "[excitedly]",
        "[curiously]",
        "[impressed]",
        "[dramatically]",
        "[giggling]",
        "[with genuine belly laugh]",
        "[delighted]",
        "[warmly]",
        "[nervously]",
        "[alarmed]",
        "[sheepishly]",
        "[robotic voice]",
        "[stifling laughter]",
        "[frustrated]",
        "[binary beeping]",
        "[cracking up]",
        "[desperately]",
        "[deadpan]",
        "[pause, then normally]",
        "[starting to speak]",
        "[jumping in]",
        "[surprised]",
        "[overlapping]",
        "[pause]",
        "[cautiously]",
        "[panicking]",
        "[interrupting, then stopping abruptly]",
        "[sighing]",
        "[laughing]",
    ),
    "open_ended_patterns": (
        "[emotion]",
        "[delivery direction]",
        "[non-verbal vocal sound]",
        "[short vocal action]",
        "[speech style]",
        "[strong X accent]",
        "[adverbial delivery, e.g. excitedly]",
        "[compound delivery, e.g. frustrated sigh]",
    ),
    "punctuation": (
        "Use ellipses for pauses and weight.",
        "Use capitalization only when a word truly needs emphasis.",
        "Use dashes for short interruptions or beats.",
        "Use normal punctuation for natural speech rhythm.",
    ),
}


def elevenlabs_v3_tag_guide_for_agent() -> dict[str, object]:
    """Return compact ElevenLabs v3 tag guidance for creative voice direction."""

    return {
        "principle": (
            "ElevenLabs v3 can interpret bracketed audio tags for emotion, delivery, and effects. "
            "Use tags only where they improve the performance, and rely on punctuation for most rhythm."
        ),
        "known_tags": ELEVENLABS_V3_TAG_GUIDE,
        "flexibility": (
            "The examples are not an exhaustive whitelist. ElevenLabs guidance explicitly allows similar, "
            "contextually appropriate audio tags. If a valid ElevenLabs-style bracketed tag is useful for the scene, "
            "the Voice Director may use it even when it is not listed here."
        ),
        "best_practice": (
            "Keep the script meaning intact. Audio tags should describe audible vocal delivery or an intentional "
            "audio effect, not visual action. Avoid stuffing every sentence with tags. Match tags to the narrator, "
            "genre, scene emotion, and audience experience."
        ),
    }
