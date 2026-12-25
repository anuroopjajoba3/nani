"""The languages an elder can use, and the voices that speak to them."""

# Voices belong to a model: v3 names do not work on v4-flash, and the reverse.
# v4-flash has no female Tamil voice, so that one uses v3.
# classic-colloquial stays polite and keeps English words out. modern-colloquial mixes in too much
# English for an elder, and formal changed the meaning of some sentences.
# chat_translates: the chat model translates replies instead. Hindi verbs change with the gender of the
# person spoken to, and only the chat model can be told that. In Telugu it kept the meaning better and left
# less English. In Tamil and Bengali it got tense and politeness wrong, so they keep the translation model.
# The Telugu voice was picked by ear, with these settings. Slower speech at the default expression sounded robotic.
SPEECH = {"pace": 1.0, "temperature": 0.8}
LANGUAGES = {
    "te-IN": {
        "name": "Telugu",
        "own_name": "తెలుగు",
        "translate_mode": "classic-colloquial",
        "chat_translates": True,
        "voices": {
            "Female": ("bulbul:v4-flash", "pooja_te_conversation"),
            "Male": ("bulbul:v4-flash", "tarun_te_narration"),
        },
    },
    "hi-IN": {
        "name": "Hindi",
        "own_name": "हिन्दी",
        "translate_mode": "classic-colloquial",
        "chat_translates": True,
        "voices": {
            "Female": ("bulbul:v4-flash", "roopa_hi_companion"),
            "Male": ("bulbul:v4-flash", "aditya_hi_conversational"),
        },
    },
    "ta-IN": {
        "name": "Tamil",
        "own_name": "தமிழ்",
        "translate_mode": "classic-colloquial",
        "voices": {
            "Female": ("bulbul:v3", "kavitha"),
            "Male": ("bulbul:v4-flash", "vijay_ta_narration"),
        },
    },
    "bn-IN": {
        "name": "Bengali",
        "own_name": "বাংলা",
        "translate_mode": "classic-colloquial",
        "voices": {
            "Female": ("bulbul:v4-flash", "roopa_bn_conversational"),
            "Male": ("bulbul:v4-flash", "arnab_bn_conversation"),
        },
    },
}
