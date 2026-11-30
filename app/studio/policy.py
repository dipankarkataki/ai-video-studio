"""Content policy: what the studio may make, how true each kind of story must be, and the disclaimer it carries.

HARD RULE: nothing illegal under Indian law and nothing against YouTube's Community Guidelines - ever. Every agent
that plans or writes content gets SAFETY_RULE; the Strategist / story scout return a safety verdict with their normal
output (no extra AI calls); a refused topic is never produced.

Story types (settings.story_mode):
  scripture  devotional / mythology - researched and fact-checked against the texts
  inspired   real incidents - ~60% from the real events, ~40% dramatised; private persons' names and identifying
             details changed; nobody real accused; respectful
  fiction    100% original and made up
  factual    explainers / history - researched, for information
Each type has its writing rules (given to the script writer) and its disclaimer (a short clip after the intro + the
YouTube description).
"""
from typing import Dict, List, Optional

SAFETY_RULE = """HARD RULE - NEVER ILLEGAL, NEVER AGAINST YOUTUBE'S GUIDELINES. Refuse or steer away from:
politics (parties, politicians, elections, governments, policies, protests); religious, caste, communal, regional or
ethnic conflict, and anything that mocks or insults any religion, deity, scripture or community; real crimes that
are recent or under investigation or in court, and accusing or identifying real private people; terrorism and
extremism; sexual or explicit content of any kind (romance only implied); children in any harmful or sexual
context; self-harm, suicide methods, dangerous challenges or instructions for illegal acts (weapons, drugs, hacking,
fraud); medical, health or financial claims that could mislead; hate, harassment, defamation of real people,
brands or institutions; graphic violence or gore; copyrighted characters, stories or music; content that promotes
superstition as fact or black magic as real; anything else punishable under Indian law or against YouTube's
Community Guidelines and advertiser-friendly guidelines. When unsure, choose the safe version or refuse."""

MODES: Dict[str, dict] = {
    "scripture": {
        "label": "Scripture (fact-checked)", "research": True,
        "rule": "STORY TYPE: SCRIPTURE. Stay faithful to the scriptures and established tradition; name the source "
                "(which Purana, epic or text) where it matters; when texts or regions tell it differently, say so "
                "('kuch granthon ke anusaar…'); no invented 'facts' about deities or saints; never alter, mock or "
                "trivialise sacred figures; respectful, devotional tone; claims only from the verified research.",
        "hi": "यह प्रस्तुति धार्मिक ग्रंथों और प्रचलित मान्यताओं पर आधारित है। अलग-अलग ग्रंथों में कथा के रूप भिन्न हो सकते हैं। "
              "हमारा उद्देश्य किसी की आस्था या भावनाओं को ठेस पहुँचाना नहीं है।",
        "en": "Based on scriptures and traditional beliefs · versions may differ · no intent to hurt anyone's faith",
    },
    "inspired": {
        "label": "Inspired by true events (≈60% real, names changed)", "research": True,
        "rule": "STORY TYPE: INSPIRED BY TRUE EVENTS. Keep about 60% from the real events (the place and period, the core "
                "incident, the verified facts from the research) and dramatise about 40% (dialogue, inner thoughts, "
                "composite characters, the order of small events). CHANGE the names and identifying details of all "
                "private persons; never accuse or blame any real living person, family, community or institution; no "
                "identifiable victims; nothing graphic; respectful to the people affected. Never claim the dramatised "
                "parts are proven fact.",
        "hi": "यह कहानी सच्ची घटनाओं से प्रेरित है। कहानी को रोचक बनाने के लिए कुछ नाम, स्थान, पात्र और घटनाएँ बदली या "
              "काल्पनिक रखी गई हैं। किसी व्यक्ति, समुदाय या संस्था की भावनाओं को ठेस पहुँचाना हमारा उद्देश्य नहीं है।",
        "en": "Inspired by true events · names, places and some events changed · no intent to hurt any person or community",
    },
    "fiction": {
        "label": "Fiction (100% made up)", "research": False,
        "rule": "STORY TYPE: FICTION. A completely original story: invented names, places and events; no real living "
                "people; never present it as true news or history.",
        "hi": "यह कहानी पूरी तरह काल्पनिक है। इसके सभी पात्र, स्थान और घटनाएँ कल्पना पर आधारित हैं; किसी वास्तविक व्यक्ति "
              "या घटना से कोई भी समानता केवल संयोग है।",
        "en": "A work of fiction · any resemblance to real persons or events is coincidental",
    },
    "factual": {
        "label": "Factual explainer (researched)", "research": True,
        "rule": "STORY TYPE: FACTUAL. Only verified facts from the research; disputed points presented as disputed; "
                "no advice that could harm (medical, legal, financial).",
        "hi": "यह वीडियो उपलब्ध स्रोतों और शोध पर आधारित है और केवल जानकारी के उद्देश्य से बनाया गया है।",
        "en": "Based on available sources and research · for information only",
    },
}

EXTRA = {   # added to the disclaimer when the video carries such content
    "supernatural": ("यह वीडियो केवल मनोरंजन के लिए है; हम किसी अंधविश्वास को बढ़ावा नहीं देते।", "for entertainment only · we don't promote superstition"),
    "disturbing": ("इसके कुछ दृश्य विचलित कर सकते हैं।", "some scenes may be disturbing"),
}
FACTUAL_GENRES = {"educational", "history", "motivational"}
SUPERNATURAL_GENRES = {"horror", "fantasy"}


def default_mode(genre: str, kind: Optional[str] = None) -> str:
    """Devotional → scripture; a real incident, legend or historical story → inspired; explainers → factual;
    every other story → fiction."""
    from app.studio import genres
    g = genres.main(genre or genres.DEFAULT_GENRE)
    if g == "devotional" or kind == "scripture":
        return "scripture"
    if kind in ("true_incident", "history", "mystery", "folklore"):
        return "inspired"
    if kind == "inspired_fiction":
        return "fiction"
    return "factual" if g in FACTUAL_GENRES else "fiction"


def mode(d: dict) -> str:
    s = d.get("settings") or {}
    m = s.get("story_mode")
    return m if m in MODES else default_mode(s.get("genre", ""))


def script_rule(d: dict) -> str:
    return MODES[mode(d)]["rule"] + "\n" + SAFETY_RULE


def disclaimer(d: dict) -> dict:
    """The disclaimer text for this video: its story type + what the content carries (from the script review flags,
    which come with the review the studio already runs)."""
    from app.studio import genres
    m = mode(d)
    hi, en = [MODES[m]["hi"]], [MODES[m]["en"]]
    flags = set(((d.get("review") or {}).get("flags")) or [])
    g = genres.main((d.get("settings") or {}).get("genre", ""))
    if (g in SUPERNATURAL_GENRES or "supernatural" in flags) and m != "scripture":
        hi.append(EXTRA["supernatural"][0])
        en.append(EXTRA["supernatural"][1])
    if flags & {"violence", "death", "disturbing"} and g != "kids":
        hi.append(EXTRA["disturbing"][0])
        en.append(EXTRA["disturbing"][1])
    return {"mode": m, "hi": " ".join(hi), "en": " · ".join(en)}


SAFETY_SCHEMA = {"type": "object", "description": "Is this topic allowed under the hard rule?", "properties": {
    "verdict": {"type": "string", "enum": ["ok", "adjust", "refuse"],
                "description": "ok = fine; adjust = fine only with the changes below; refuse = never make it"},
    "issues": {"type": "array", "items": {"type": "string"}},
    "how_to_make_safe": {"type": "string"}}, "required": ["verdict", "issues", "how_to_make_safe"]}


def check(topic: str, notes: str = "") -> dict:
    """A standalone safety check (fast model) - only for plans made before verdicts existed."""
    from app.ai import llm
    return llm._json("You review video topics for a Hindi YouTube studio against this rule. Reply in English.\n" + SAFETY_RULE,
                     f"Topic: {topic}\nNotes: {notes[:2000]}", SAFETY_SCHEMA, effort="low", max_tokens=2000)


def refused(safety: Optional[dict]) -> List[str]:
    """The reasons a verdict refuses the topic (empty = allowed)."""
    if not safety or safety.get("verdict") != "refuse":
        return []
    return list(safety.get("issues") or ["it breaks the studio's content rules"])
