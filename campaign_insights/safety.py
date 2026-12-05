"""Conservative bilingual lexicon for the side-effect backstop.

The LLM decides first. This lexicon only ever ADDS a flag when the model said
"no side effect": a false alarm is acceptable, a missed report is not.

Matching runs on a folded copy of the text (lower case, diacritics removed,
one character per original character), so "Bauchkrämpfe", "Bauchkraempfe" and
"bauchkrampfe" behave alike and match positions still point into the original.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# Each group is a list of regex fragments written for folded text (no umlauts).
_TERMS: dict[str, tuple[str, ...]] = {
    "explicit": (r"nebenwirk", r"side[ -]?effects?", r"adverse", r"reaktion", r"\breag", r"\breakt",
                 r"reaction", r"\breact", r"allerg", r"anaphyla", r"unvertrag", r"intoleran",
                 r"vertrag\w* .{0,30}nicht", r"nicht (gut |mehr )?vertrag", r"could(n'?t| not) tolerate", r"didn'?t agree", r"did not agree"),
    "skin": (r"ausschlag", r"rash", r"juck", r"itch", r"\brot(e|en|er|es)?\b", r"gerotet", r"rotung",
             r"redness", r"hives", r"quaddel", r"nessel", r"urti[ck]ari", r"reizung", r"irritat",
             r"blaschen", r"blister", r"\bsting", r"brenn", r"brann", r"burn", r"pustel", r"pickel", r"\bakne",
             r"\bacne", r"\bpeel", r"schupp", r"haarausfall", r"hair loss", r"schwell", r"swell", r"swoll",
             r"geschwoll"),
    "digestive": (r"ubel", r"uebel", r"nause", r"erbrech", r"ubergeb", r"uebergeb", r"kotz", r"\bpuk",
                  r"vomit", r"threw up", r"throw(ing)? up", r"bauchweh", r"bauchschmerz", r"bauchkrampf",
                  r"magenschmerz", r"magenprobl", r"stomach (ache|pain|upset|cramp)", r"upset stomach",
                  r"stomach is upset", r"blahung", r"bloat", r"durchfall", r"diarrh", r"verstopf",
                  r"constipat", r"mundtrocken", r"trockene[nr]? mund", r"dry mouth", r"appetitlos", r"kein(en)? appetit",
                  r"no appetite", r"loss of appetite", r"appetite loss", r"lost my appetite", r"\bflau\b",
                  r"mir (war|ist|wurde|wird) (so |total |richtig |ganz )?schlecht", r"schlecht geworden",
                  r"ging (es )?mir (so |total |richtig )?schlecht"),
    "nervous": (r"schwind", r"dizz", r"ohnma", r"faint", r"kopfschmerz", r"kopfweh", r"\bweh\b", r"headache", r"migran", r"migrain",
                r"benommen", r"drows", r"groggy", r"verkatert", r"\bkater\b", r"hangover", r"mude", r"muede",
                r"\btired", r"albtraum", r"alptraum", r"nightmare", r"vivid dream", r"schlafwandel",
                r"sleepwalk", r"verwirr", r"confus", r"halluz", r"hallucin", r"gedachtnis", r"memory",
                r"krampf", r"cramp", r"seizure", r"zitter", r"tremor", r"\bshak", r"kribbel", r"tingl",
                r"\btaub\b", r"taubheit", r"\btaube[nrs]? (finger|hand|hande|fuss|fusse|zunge|lippen?|haut)", r"numb", r"seh(storung|en verschwomm)", r"verschwommen", r"blurr", r"tinnitus",
                r"ohrensaus", r"ringing in", r"augen tran", r"eyes? (are )?water", r"lightheaded", r"light-headed",
                r"schlaflos", r"insomnia", r"nicht (mehr )?(ein|durch)?schlafen", r"kreislauf"),
    "mood": (r"\bangst", r"anxi", r"panik", r"panic", r"unruh", r"restless", r"nervos", r"depress",
             r"traurig", r"suizid", r"suicid", r"mood swing", r"stimmungsschwank"),
    "heart_breath": (r"herzras", r"herzklopf", r"herzstolper", r"palpita", r"heart (is )?(racing|pounding|rate)",
                     r"blutdruck", r"blood pressure", r"atemnot", r"atembeschwer", r"kurzatm", r"shortness of breath",
                     r"breath", r"chest", r"brustschmerz", r"druck auf"),
    "general": (r"fieber", r"fever", r"schwitz", r"sweat", r"hitzewall", r"hot flash", r"zugenommen", r"gewichtszunahme",
                r"weight gain", r"gelenk", r"joint pain", r"muskel", r"muscle", r"schmerz", r"\bpain",
                r"\baches?\b", r"\bhurt", r"tut (so )?weh", r"\bsick\b", r"\bill\b", r"unwell", r"unwohl",
                r"\bkrank\b", r"krank geworden", r"\bmies\b", r"nicht gut getan", r"nicht gut bekommen", r"blut", r"bleed", r"verschlimm", r"worse", r"schlimmer",
                r"\bweird\b", r"komisch", r"seltsam", r"strange", r"fuhle mich (nicht gut|schlecht|krank)",
                r"(felt|feel|feeling) (terrible|awful|off|sick|unwell|ill|strange)", r"hard to swallow",
                r"difficulty swallowing", r"schluckbeschwer",
                # V2.12, from the original data: skin thinning (hydrocortisone) and urinary retention
                # (diphenhydramine) were described in words the lexicon did not know.
                r"\bdunn", r"verdunn", r"thinner", r"skin (is |looks |got |became )?(so |very )?thin\b", r"atroph", r"durchsichtig", r"transparent",
                r"\bpee", r"pinkel", r"urin", r"wasser lassen", r"\baufs klo", r"blase\b", r"bladder",
                r"\btoilet", r"\bklo\b"),
    "medical_contact": (r"notaufnahme", r"notarzt", r"krankenhaus", r"klinik", r"hospital", r"emergency",
                        r"\b(the|to|in) er\b", r"\barzt", r"arztin", r"doctor", r"\bgp\b", r"pharmacist",
                        r"absetzen", r"abgesetzt", r"stopped taking", r"stop taking", r"aufgehort"),
    "exposure": (r"aus versehen", r"versehentlich", r"accident", r"by mistake", r"\bkind hat",
                 r"my (son|daughter|kid|child|toddler)", r"kiddo", r"zu viele", r"zu viel genommen",
                 r"too many", r"too much", r"doppelte dosis", r"double dose", r"uberdos", r"ueberdos",
                 r"overdos", r"vergift", r"poison", r"alkohol", r"alcohol", r"\bwein\b", r"\bwine\b",
                 r"\bbier\b", r"\bbeer\b", r"zusammen mit (alkohol|wein|bier|(anderen?|meine[nmrs]?) (tablette|medikament|mittel|pille|arznei))",
                 r"(together|combined) with (alcohol|wine|beer|(my )?(other )?(meds|medication|pills|tablets|drugs))",
                 r"kombinier", r"with my other", r"wechselwirk", r"interact\w* with (my|other|meine)",
                 r"drug interaction", r"interagier", r"schwanger", r"pregnan", r"stillzeit",
                 r"\bstille\b", r"\bstillen\b", r"breastfeed", r"nursing"),
}

PATTERN = re.compile("|".join(fragment for group in _TERMS.values() for fragment in group))


def fold(text: str) -> str:
    """Lower-case and strip diacritics while keeping exactly one char per input char."""
    folded = []
    for char in text:
        lowered = char.lower()
        if len(lowered) != 1:
            lowered = char
        base = "".join(c for c in unicodedata.normalize("NFKD", lowered) if not unicodedata.combining(c))
        folded.append(base if len(base) == 1 else lowered)
    return "".join(folded)


@dataclass(frozen=True)
class SafetyMatch:
    """Match on the folded text, reported with the original wording."""
    source: str
    begin: int
    finish: int

    def group(self) -> str:
        return self.source[self.begin:self.finish]

    def start(self) -> int:
        return self.begin

    def end(self) -> int:
        return self.finish


class SafetyLexicon:
    """Drop-in for the former compiled regex: ``search(text)`` returns a match or ``None``."""

    def search(self, text: str) -> SafetyMatch | None:
        # Compose decomposed umlauts first (U + combining diaeresis); pipeline text is NFC already,
        # so positions still point into the stored comment.
        text = unicodedata.normalize("NFC", text or "")
        found = PATTERN.search(fold(text))
        return SafetyMatch(text, found.start(), found.end()) if found else None


SAFETY = SafetyLexicon()


# --- Expected mentions (V2.12) ------------------------------------------------------------
# The original data showed many keyword hits that are not side effects: the symptom a product
# treats ("Dermolyx stopped my itching", "heartburn is back after 20 minutes") and negated
# symptoms ("no stomach problems"). Negated explicit terms ("no side effects") stay flagged. The backstop
# skips such a comment only if EVERY keyword hit is explained this way and nothing points to
# a new or worsened symptom; any other hit still forces human review.
INDICATIONS: tuple[tuple[re.Pattern, re.Pattern], ...] = (
    (re.compile(r"sleep|schlaf|insomn"), re.compile(r"schlaf|sleep|insomn|\bwach\b|awake")),
    (re.compile(r"heartburn|sodbrenn|reflux"), re.compile(r"sodbrenn|heartburn|reflux|saure|\bacid|\bburning is back|brennt es wieder")),
    (re.compile(r"itch|eczema|ekzem|juck"), re.compile(r"juck|itch|ekzem|eczema|kratz|scratch")),
)
RELIEF = re.compile(r"hilft|geholfen|\bhelp|\bworks?\b|wirkt|gestoppt|stopped|\bweg\b|\bgone\b|nicht mehr|no more|"
                    r"no longer|besser|better|relief|linder|beruhig|endlich|finally|beste creme|best cream|"
                    r"fur meine|for my|gegen|against|wieder|comes back|is back|ohne mich zu kratzen|without scratching")
WORSE = re.compile(r"schlimmer|worse|verschlimm|starker|stronger|\bneu|\bnew\b|caused|verursach|"
                   r"seit(dem)? (ich )?(die |der |das )?(creme|tablette|einnahme|anwendung)|since (i )?(started|using|taking)|"
                   r"after (using|taking|applying)|nach (der|dem) (anwendung|einnahme|auftragen)|von der creme|from the cream")
# Only a negation directly in front of the symptom ("keine Magenprobleme", "no stomach problems") counts.
# "nicht"/"not" are left out on purpose: "war seit 3 Tagen nicht richtig auf dem Klo" is a symptom.
NEGATION = re.compile(r"(\bkein\w*|\bno\b|\bohne\b|\bwithout\b|\bnever\b|\bnie\b)\s+(\w+\s+)?$")


EXPLICIT = re.compile("|".join(_TERMS["explicit"]))


def keyword_hits(text: str) -> list[SafetyMatch]:
    text = unicodedata.normalize("NFC", text or "")
    return [SafetyMatch(text, m.start(), m.end()) for m in PATTERN.finditer(fold(text))]


def expected_mention(text: str, product_use: str = "") -> bool:
    """True if every keyword hit is a negated symptom or the product's own indication in a relief context."""
    hits = keyword_hits(text)
    if not hits:
        return False
    folded = fold(unicodedata.normalize("NFC", text))
    if WORSE.search(folded):
        return False
    use = fold(product_use or "")
    indication = next((terms for trigger, terms in INDICATIONS if trigger.search(use)), None)
    relief = bool(RELIEF.search(folded))
    for hit in hits:
        window = folded[max(0, hit.begin - 15):hit.finish + 15]
        # A negated explicit term ("no side effects", "no reaction") still goes to review.
        explicit = bool(EXPLICIT.match(folded, hit.begin))
        negated = not explicit and bool(NEGATION.search(folded[:hit.begin]))
        own_indication = indication is not None and relief and bool(indication.search(window))
        handle = bool(re.search(r"@\w*$", folded[:hit.finish]))  # "@heartburn_hero" is a user name
        if not (negated or own_indication or handle):
            return False
    return True

