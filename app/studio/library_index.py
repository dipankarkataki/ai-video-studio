"""The library's own filing system: every saved item gets a category, a sub-category, its main topics, a short summary and
bullet points, so a search looks only in the shelves that fit the question. No AI call: the filing is done by counting
words, on this computer, for nothing. (An AI-written summary would cost one call per item and is not used.)

An item's card lives inside its own record (workspace/reservoir/items/<id>.json):
  category, subcategory, also   where it belongs (and a second shelf if it fits two)
  topics                        the words that set it apart from the rest of the library
  summary, bullets              the most telling sentences, taken from the item itself (never rewritten)
  filed_by                      "rules", or "you" when you moved it: your choice is never overwritten

A search looks on the fitting shelves first, in the word index (studio/library_search.py), and widens to the whole
library when that finds too little, so a narrower search never hides an answer. Only if the index cannot be used are the
texts read instead: the shelf's cards are ranked first and the best few items read passage by passage.
"""
import json
import math
import re
import unicodedata
from collections import Counter
from typing import Dict, List, Optional

from app.core import logs

log = logs.get("library_index")
OTHER = "Other"
ANY_SHELF = 0.34         # the share of a question's strength another shelf needs to be searched as well
SAMPLE_CHARS = 40_000    # how much of an item is read to file it
MAX_ITEMS = 40           # items whose words are read in the second step
ENOUGH = 3               # hits needed before a narrow search is trusted

# Each shelf: what it is for, the words that mark it, sub-shelves with their own words, and sites that are always that
# shelf. Words are plain lower case (Hindi too); the same stemming as the search is applied to them.
TAXONOMY: Dict[str, dict] = {
    "Scriptures & Sanskrit texts": {
        "about": "Vedas, Puranas, epics, Upanishads, Tantra and classical Sanskrit literature, in text or translation.",
        "words": "veda vedic samhita sanskrit sutra shastra shloka verse canto mantra stotra hymn rishi sukta "
                 "upanishad purana bhagavata bhagavatam gita mahabharata ramayana tantra vedanta brahmana devi smriti smruti "
                 "dharma subhashita subhashitam shlok sadhana prakarana sarga sarg adhyaya kanda kand tilaka tattva "
                 "yajnavalkya yagnavalkya vasishtha vasistha yoga mahakavya kavya upanisad "
                 "वेद पुराण उपनिषद मंत्र श्लोक सूक्त संहिता शास्त्र",
        "sites": "wisdomlib.org sa.wikisource.org en.wikisource.org vedabase.io gretil.sub.uni-goettingen.de vedicpupil.in "
                 "enjoylearningsanskrit.com vishvasa.github.io ambuda.org sacred-texts.com vedicheritage.gov.in "
                 "sanskritsahitya.org wiki.yoga-vidya.de vedapath.app transliteral.org vaidhikadharma.org "
                 "yogavasishtha.com vmlt.in shloka.sanskrit.today mahakavya.com sa.wikibooks.org sa.wikiquote.org "
                 "mysanskritsubhashit.wordpress.com anusilana.in jainqq.org hinduscriptures.com",
        "subs": {
            "Vedas": "veda rigveda atharvaveda yajurveda samaveda samhita sukta hymn brahmana atharva saunaka kanda "
                     "अथर्ववेद ऋग्वेद",
            "Puranas & epics": "purana bhagavata bhagavatam mahabharata ramayana canto krishna vishnu shiva devi kurma "
                               "पुराण महाभारत रामायण",
            "Upanishads & Vedanta": "upanishad vedanta vasishtha vasistha advaita brahman atman moksha yoga tattva bodha "
                                    "mumukshu उपनिषद",
            "Tantra & ritual": "tantra tantram mantra puja yantra purascharana homa ritual kularnava japa sadhana bhairav "
                              "rudraksha tilaka svarodaya swaroday shodashikarnava vidya तंत्र",
            "Classical literature": "kalidasa kavya raghuvamsa raghuvansh natya poem drama kavi poet recension kshemendra "
                                    "subhashita subhashitam niti kalpataru mahakavya",
        }},
    "Astrology & Jyotish": {
        "about": "Predictive astrology, its classical texts and the research that tests it.",
        "words": "astrology astrologer jyotish jyotisha horoscope graha nakshatra rashi lagna dasha muhurta prasna "
                 "jataka jatakam hora horashastra zodiac planetary planet saturn jupiter daivajna parashara varahamihira "
                 "jaimini yavanajataka siddhantika vedanga lagadha gemstone gemstones fortune bhrigu jyotisham jyotih "
                 "jyotisa astronomy "
                 "ज्योतिष कुंडली नक्षत्र ग्रह राशि",
        "sites": "dngastro.in astrologynewsservice.com livepanditji.com parashara.net sky.alokm.com",
        "subs": {
            "Classical texts": "parashara jataka jatakam hora horashastra varahamihira brihat yavanajataka samhita laghu "
                               "jaimini siddhantika vedanga lagadha bhrigu",
            "Prashna & muhurta": "prasna prashna muhurta marga horary question election",
            "Evidence & research": "experiment study test blind scientific carlson skeptic statistical validity "
                                   "research evidence journal",
        }},
    "Himalayan places & travel": {
        "about": "Spiti, Lahaul, Chandratal, Kunzum and Himachal: places, routes, and travel notes.",
        "words": "spiti lahaul himachal himachali chandratal kunzum manali kullu kinnaur batal losar kaza keylong "
                 "himalaya himalayan pass valley lake trek road trip travel tourism camp snow monastery gompa ladakh ladakhi "
                 "tibet tibetan tour crash "
                 "स्पीति लाहौल हिमाचल चंद्रताल कुंजुम",
        "sites": "himachaltourism.gov.in hplahaulspiti.nic.in himachalpedia.com travellingslacker.com spitiriders.com "
                 "thedreamridersgroup.com refuje.com fairytalestudios.in",
        "subs": {
            "Chandratal": "chandratal chandra tal moon lake batal",
            "Spiti & Lahaul": "spiti lahaul kaza keylong losar kibber tabo kunzum",
            "Travel guides": "route trip road drive camp stay guide tourism itinerary trek rider ride",
        }},
    "Folklore & legends": {
        "about": "Myths, legends, spirits and local tales, and the people who tell them.",
        "words": "folklore folk legend myth mythology mystery mysterious ghost spirit naga naag mani maninaga yakshi "
                 "fairy fairies curse haunted superstition tale story deity guardian serpent snake snakebite cobra naja nagin "
                 "nagamani demoness fable fables "
                 "लोककथा कथा नाग नागमणि भूत आत्मा रहस्य",
        "sites": "devdutt.com mysterioushimachal.wordpress.com indiaperspectives.com",
        "subs": {
            "Naga lore": "naga naag mani maninaga nagamani nagin serpent snake snakebite cobra naja नाग नागमणि",
            "Spirits & hauntings": "ghost spirit haunted yakshi curse fairy witch chudail भूत",
            "Local legends": "legend folklore tale story deity guardian devi myth",
        }},
    "Ayurveda & Indian science": {
        "about": "Traditional medicine, botany, astronomy and mathematics of India.",
        "words": "ayurveda ayurvedic medicine medical charaka sushruta herb herbal botanical plant siddhanta "
                 "mathematics astronomy astronomical science scientific exact caraka samhita luminescence आयुर्वेद औषधि",
        "sites": "caraka.net",
        "subs": {
            "Ayurveda": "ayurveda medicine medical charaka caraka sushruta herb herbal botanical disease",
            "Astronomy & mathematics": "astronomy astronomical siddhanta mathematics arithmetic geometry exact science",
        }},
    "Film & AI video craft": {
        "about": "How to prompt, shoot and edit: cinematography, storytelling, pacing and sound for AI-made video.",
        "words": "veo prompt prompting cinematography camera lighting shot scene storytelling screenplay filmmaking "
                 "cinematic visual vertical aspect pacing editing sound thriller suspense framing lens footage "
                 "character consistency transition",
        "sites": "",
        "subs": {
            "Prompting AI video": "veo prompt prompting generation model consistency motion",
            "Cinematography": "camera lighting shot angle lens framing color mood composition cinematic",
            "Storytelling & pacing": "storytelling pacing suspense tension thriller screenplay narrative editing sound",
        }},
    "YouTube & audience growth": {
        "about": "How YouTube recommends, what holds viewers, and how channels grow and earn.",
        "words": "youtube channel views subscribers algorithm shorts thumbnail retention audience monetization ctr "
                 "watch impressions creator analytics",
        "sites": "",
        "subs": {}},
    "News & local reports": {
        "about": "News and reports about events, places and people.",
        "words": "police district minister government incident reported news village villagers residents "
                 "administration officials",
        "sites": "timesofindia.indiatimes.com thestatesman.com dnn24.com himlocal.com",
        "subs": {}},
}
# Words that carry no subject: kept out of a card's topics.
_DULL = set("also one two may use used using which been has have had were not but all any can will would could about "
            "more most other some such than then them they their these those into over only very what when where "
            "while after before between during each many much own same both new first second page chapter section "
            "part book text work according however well like make made many being its it's another".split())


def _fold(text: str) -> str:
    """Latin letters without their accents (ṣ → s, ñ → n), so 'Yājñavalkya' and 'Yajnavalkya' meet. Devanagari is kept."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not "̀" <= c <= "ͯ")


def _terms(text: str) -> List[str]:
    from app.intelligence import retrieval
    return retrieval.terms(_fold(text))


def _surface(text: str) -> Dict[str, str]:
    """stem -> the most used spelling, so a topic reads as a word and not a stump."""
    from app.intelligence import retrieval
    seen: Dict[str, Counter] = {}
    for w in retrieval._WORD.findall(text.lower()):
        seen.setdefault(retrieval.stem(w), Counter())[w] += 1
    return {s: c.most_common(1)[0][0] for s, c in seen.items()}


_KEYS: Optional[dict] = None


def _keys() -> dict:
    """The taxonomy with its words stemmed, built once."""
    global _KEYS
    if _KEYS is None:
        _KEYS = {}
        for name, c in TAXONOMY.items():
            subs = {s: set(_terms(w)) for s, w in c["subs"].items()}
            _KEYS[name] = {"words": set(_terms(c["words"])).union(*subs.values()), "sites": c["sites"].split(),
                           "subs": subs}
    return _KEYS


def _site(url: str, source: str) -> str:
    host = re.sub(r"^https?://", "", (url or source or "").lower()).split("/")[0]
    return host


# ------------------------------------------------------------------ filing

def stats_path():
    from app.studio import reservoir
    return reservoir.DIR / "stats.json"


def _doc_freq() -> dict:
    try:
        return json.loads(stats_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"n": 0, "df": {}}


def classify(title: str, source: str, url: str, words: str) -> dict:
    """{category, subcategory, also, strength}: where an item belongs, counted from its title, site and opening words."""
    body = Counter(_terms(words[:SAMPLE_CHARS]))
    head = Counter(_terms(title))
    site = _site(url, source)
    scored = []
    for name, c in _keys().items():
        score = sum(math.log(1 + body[w]) for w in c["words"]) + 3 * sum(head[w] > 0 for w in c["words"])
        if any(site == s or site.endswith("." + s) for s in c["sites"]):
            score += 6
        scored.append((score, name))
    scored.sort(reverse=True)
    best, name = scored[0]
    if best < 2.5:
        return {"category": OTHER, "subcategory": "", "also": "", "strength": round(best, 2)}
    subs = _keys()[name]["subs"]
    sub_scores = sorted(((sum(math.log(1 + body[w]) for w in ws) + 3 * sum(head[w] > 0 for w in ws), s)
                         for s, ws in subs.items()), reverse=True)
    sub = sub_scores[0][1] if sub_scores and sub_scores[0][0] >= 1.5 else ""
    second = scored[1]
    return {"category": name, "subcategory": sub, "also": second[1] if second[0] >= max(4.0, 0.6 * best) else "",
            "strength": round(best, 2)}


def describe(title: str, words: str, stats: Optional[dict] = None) -> dict:
    """{topics, summary, bullets}: what sets this item apart, and its most telling sentences."""
    stats = stats or _doc_freq()
    n, df = max(stats.get("n", 0), 1), stats.get("df", {})
    sample = words[:SAMPLE_CHARS]
    if garbled(sample):
        return {"topics": [], "summary": "", "bullets": [], "note": "Its text is in an old Hindi font and reads as "
                "symbols, so it cannot be summarised."}
    counts = Counter(t for t in _terms(sample) if _topic_word(t))
    weight = {t: c * math.log(1 + n / (1 + df.get(t, 0))) for t, c in counts.items() if c >= 2 or len(counts) < 30}
    best = sorted(weight, key=lambda t: -weight[t])[:12]
    shown = _surface(sample)
    topics = [shown.get(t, t) for t in best]
    return {"topics": topics, **_sentences(sample, weight)}


_ODD = set(';"\\[]{}^~')


_PLAIN = set("the and of to in is a that for with as by on are was this be or from it an which".split())


def garbled(sample: str) -> bool:
    """Old Hindi fonts (Kruti Dev and the like) were saved as Latin symbols: the page reads as ';" [ \\' with almost no
    real English word in it. A page of real English or real Devanagari is never called that."""
    head = sample[:6000]
    words = re.findall(r"[A-Za-z]+", head)
    odd = sum(c in _ODD for c in head)
    return len(words) > 80 and odd / max(len(head), 1) > 0.01 and sum(w.lower() in _PLAIN for w in words) / len(words) < 0.04


def _topic_word(t: str) -> bool:
    return len(t) >= (4 if t.isascii() else 2) and not t.isdigit() and t not in _DULL and not any(c.isdigit() for c in t)


def _sentences(sample: str, weight: Dict[str, float]) -> dict:
    parts = [" ".join(s.split()) for s in re.split(r"(?<=[.!?।])\s+|\n+", sample[:20_000])]
    scored = []
    for i, s in enumerate(parts):
        if not 45 <= len(s) <= 320 or s.count("|") > 2 or s.startswith(("http", "©")):
            continue
        ts = _terms(s)
        if len(ts) >= 6:
            scored.append((sum(weight.get(t, 0) for t in set(ts)) / math.sqrt(len(ts)), i, s))
    picked = sorted(sorted(scored, reverse=True)[:5], key=lambda x: x[1])
    if not picked:
        return {"summary": "", "bullets": []}
    sentences = [s for _, _, s in picked]
    return {"summary": " ".join(sentences[:2])[:360], "bullets": [s[:200] for s in sentences[2:]] or
            [s[:200] for s in sentences[:1]]}


def file_item(meta: dict, words: str, stats: Optional[dict] = None) -> dict:
    """The record with its card added. An item you filed yourself keeps your shelf."""
    card = {**classify(meta.get("title", ""), meta.get("source", ""), meta.get("url", ""), words),
            **describe(meta.get("title", ""), words, stats)}
    if meta.get("filed_by") == "you":
        card.update({k: meta[k] for k in ("category", "subcategory") if k in meta})
    return {**meta, **card, "filed_by": meta.get("filed_by") or "rules"}


def organize(say=lambda m: None, everything: bool = False) -> dict:
    """File every item that has no card yet (or all of them). Free, local, safe to repeat."""
    from app.studio import reservoir
    rows = reservoir.listing()
    if not rows:
        return {"filed": 0, "total": 0}
    df: Counter = Counter()
    n = 0
    texts = {}
    for m in rows:
        if m["words"]:
            body = reservoir.text(m["id"])[:SAMPLE_CHARS]
            texts[m["id"]] = body
            df.update(set(t for t in _terms(body) if _topic_word(t)))
            n += 1
    stats = {"n": n, "df": {t: c for t, c in df.items() if c > 1}}
    stats_path().parent.mkdir(parents=True, exist_ok=True)
    stats_path().write_text(json.dumps(stats, ensure_ascii=False), encoding="utf-8")
    filed = 0
    for i, m in enumerate(rows, 1):
        if not everything and m.get("category") and m.get("filed_by"):
            continue
        say(f"Filing {i} of {len(rows)}…")
        done = file_item(m, texts.get(m["id"], ""), stats)
        reservoir.write_meta(done)
        filed += 1
    say("Indexing the words…")
    from app.studio import library_search
    library_search.sync(rows, reservoir._passages, reservoir.text, _terms)
    return {"filed": filed, "total": len(rows)}


def move(item: str, category: str, subcategory: str = "") -> dict:
    """You put an item on a shelf; it stays there when the library is filed again."""
    from app.studio import reservoir
    m = reservoir.get(item)
    if not m:
        raise KeyError(item)
    if category != OTHER and category not in TAXONOMY:
        raise ValueError("Not a shelf in this library")
    if subcategory and subcategory not in TAXONOMY.get(category, {}).get("subs", {}):
        raise ValueError("Not a sub-shelf of that shelf")
    m = {**m, "category": category, "subcategory": subcategory, "filed_by": "you"}
    reservoir.write_meta(m)
    return m


# ------------------------------------------------------------------ shelves

def shelves(rows: Optional[List[dict]] = None) -> List[dict]:
    """Every shelf with how many items it holds, its sub-shelves and its commonest topics."""
    from app.studio import reservoir
    rows = reservoir.listing() if rows is None else rows
    out = []
    for name in list(TAXONOMY) + [OTHER]:
        mine = [r for r in rows if r.get("category") == name]
        subs = Counter(r.get("subcategory") or "" for r in mine)
        topics = Counter(t for r in mine for t in (r.get("topics") or [])[:6])
        out.append({"name": name, "about": TAXONOMY.get(name, {}).get("about", "Does not fit another shelf yet."),
                    "count": len(mine), "saved": sum(r["status"] == "saved" for r in mine),
                    "subs": [{"name": s, "count": c} for s, c in subs.most_common() if s],
                    "topics": [t for t, _ in topics.most_common(8)]})
    return out


def route(question: str, rows: List[dict]) -> List[str]:
    """The shelves a question belongs on, best first; empty when nothing points anywhere (then everything is searched)."""
    q = Counter(_terms(question))
    if not q:
        return []
    learned: Dict[str, Counter] = {}
    for r in rows:
        learned.setdefault(r.get("category") or OTHER, Counter()).update(
            _terms(" ".join(r.get("topics") or []) + " " + (r.get("subcategory") or "")))
    scored = []
    for name, c in _keys().items():
        shelf = learned.get(name, Counter())
        score = sum(2.0 for w in q if w in c["words"]) + sum(1.5 for w in q if any(w in s for s in c["subs"].values()))
        score += sum(min(shelf[w], 6) / 3 for w in q)
        if score:
            scored.append((score, name))
    scored.sort(reverse=True)
    if not scored or scored[0][0] < 2:
        return []
    top = scored[0][0]
    return [name for s, name in scored if s >= ANY_SHELF * top][:3]


# ------------------------------------------------------------------ search

def _rank(query: List[str], docs: List[dict]) -> List[tuple]:
    from app.intelligence import retrieval
    return retrieval._in_code(query, docs)


def find(question: str, rows: List[dict], k: int, evidence_only: bool, evidence: tuple, per_item: int,
         category: Optional[str], passages, text_of) -> dict:
    """{hits, searched, widened}: the best passages, looking at the fitting shelves first."""
    from app.studio import library_search, reservoir
    query = [t for t in _terms(question) if t not in reservoir._HINDI_STOP]
    if not query:
        return {"hits": [], "searched": [], "widened": False}
    pool = [m for m in rows if m["words"] and (not evidence_only or m["kind"] in evidence)]
    shelves_wanted = [category] if category else route(question, rows)
    plan = []
    if shelves_wanted:
        plan.append([m for m in pool if m.get("category") in shelves_wanted or m.get("also") in shelves_wanted])
    if not category:                             # a shelf you chose is never widened; a guessed one is
        plan.append(pool)
    try:
        library_search.sync(rows, passages, text_of, _terms)
        indexed = True
    except Exception as e:  # noqa: BLE001 - without its index the library is still searched, only slower
        log.warning("the word index could not be used (%s)", type(e).__name__)
        indexed = False

    def look(items: List[dict]) -> List[dict]:
        if indexed:
            by = {m["id"]: m for m in items}
            return [_hit(by[i], body, score) for score, i, body in library_search.search(query, by, k, per_item)]
        return _search_items(query, items, k, per_item, passages, text_of, len(items) > MAX_ITEMS)

    hits, widened, taken = [], False, {}
    for step, items in enumerate(plan):          # the fitting shelves first; what is missing comes from further out
        for h in look(items):
            if len(hits) < k and taken.get(h["id"], 0) < per_item and not any(h["passage"] == x["passage"] for x in hits):
                taken[h["id"]] = taken.get(h["id"], 0) + 1
                hits.append(h)
                widened = widened or (step > 0 and bool(shelves_wanted))
        if len(hits) >= k or (len(hits) >= ENOUGH and not shelves_wanted):
            break
    return {"hits": hits, "searched": shelves_wanted, "widened": widened}


def _hit(m: dict, passage: str, score: float) -> dict:
    return {"id": m["id"], "title": m["title"], "kind": m["kind"], "url": m["url"], "source": m["source"],
            "category": m.get("category", ""), "subcategory": m.get("subcategory", ""), "passage": passage,
            "score": round(score, 3)}


def _search_items(query: List[str], items: List[dict], k: int, per_item: int, passages, text_of, narrow: bool) -> List[dict]:
    if not items:
        return []
    if narrow:                                    # step one: rank the cards, keep the best few items
        cards = [{"id": m["id"], "title": m["title"],
                  "text": " ".join([m.get("category", ""), m.get("subcategory", ""), " ".join(m.get("topics") or []),
                                    m.get("summary", "")])} for m in items]
        order = [i for _, i in _rank(query, cards)][:MAX_ITEMS]
        items = [items[i] for i in order]
    docs = []
    for m in items:
        docs += [{**m, "text": p} for p in passages(text_of(m["id"]))]
    out, used = [], {}
    for score, i in (_rank(query, docs) if docs else []):
        d = docs[i]
        if used.get(d["id"], 0) < per_item:
            used[d["id"]] = used.get(d["id"], 0) + 1
            out.append(_hit(d, d["text"], score))
        if len(out) >= k:
            break
    return out
