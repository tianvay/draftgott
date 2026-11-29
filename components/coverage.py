"""Modell-Abdeckung: erkennt aus dem Kartentext (Scryfall), welche Effekte die Simulation noch nicht abbildet.

Die Erkennung ist bewusst grob: Magic formuliert dasselbe auf viele Arten, deshalb wird nur nach Mustern in
wenige Kategorien sortiert. Alles, was weder als modelliert noch als bekannte Kategorie erkannt wird, heisst
"Unbekannter Effekt". Jede erkannte Kategorie nennt die Kennzahl, die davon betroffen sein koennte.

analyze_card(scryfall_card) -> Liste von (Kategorie, Kennzahl, Textzeile); leer = nichts Auffaelliges.
"""
import re
from collections import Counter

from components.cards import (EMPOWER_RE, LANDCYCLE_RE, classify_empower_line, draw_line, land_tap_info,
                              mana_ability_units, modelled_effect_rest, prepared_mode, surveil_line,
                              treasure_line)

STATUS_TEXT = "To Do: Noch nicht implementiert"

M_LETHAL = "Lethal / Schaden"
M_MANA = "Mana und Zauber pro Runde"
M_FLOW = "Kartenfluss (Länder, Screw/Flood)"
M_NONE = "keine (Gegner ist nicht Teil des Modells)"
M_UNKNOWN = "unklar"
METRIC_ORDER = (M_LETHAL, M_MANA, M_FLOW, M_NONE, M_UNKNOWN)

C_UNKNOWN = "Unbekannter Effekt"
C_PREPARED = "Prepared-Zauberhälfte"
C_WALKER = "Planeswalker-Fähigkeit"
C_LAND_COND = "Land: Bedingung nicht modelliert"
C_EMPOWER_X = "Empower Jace (Wert nicht modelliert)"

# Schluesselwoerter ohne Einfluss, solange es keinen Gegner gibt, oder bereits modelliert (Haste, Defender, Landcycling)
IGNORED_KEYWORDS = {
    "flying", "reach", "vigilance", "menace", "trample", "first strike", "double strike", "deathtouch", "lifelink",
    "hexproof", "ward", "indestructible", "shroud", "intimidate", "fear", "skulk", "protection", "haste", "defender",
    "enchant", "equip", "basic landcycling", "landcycling", "typecycling", "plainscycling", "islandcycling",
    "swampcycling", "mountaincycling", "forestcycling", "empower jace", "legendary", "prepared",
}
KEYWORD_CATEGORY = {
    "prowess": ("Zählmarken / Stärkebonus", M_LETHAL),
    "flash": ("Timing (Flash)", M_MANA),
    "flashback": ("Zweitverwertung (Friedhof)", M_MANA),
    "convoke": ("Kostensenkung / Convoke", M_MANA),
    "improvise": ("Kostensenkung / Convoke", M_MANA),
    "delve": ("Kostensenkung / Convoke", M_MANA),
    "cycling": ("Kartenfluss", M_FLOW),
    "surveil": ("Kartenfluss", M_FLOW),
    "scry": ("Kartenfluss", M_FLOW),
    "mill": ("Kartenfluss", M_FLOW),
    "mobilize": ("Tokens erzeugen", M_LETHAL),
    "treasure": ("Mana außer Ländern", M_MANA),
}

# (Kategorie, Kennzahl, Muster) - ein Text kann mehrere Kategorien treffen
LINE_RULES = [
    ("Tokens erzeugen", M_LETHAL,
     re.compile(r"\bcreates?\b[^.\n]*\btokens?\b|\bmobilize\b")),
    ("Direkter Schaden", M_LETHAL,
     re.compile(r"\bdeals? (\d+|x|that much|twice[^.\n]*)[^.\n]*damage to (any target|each opponent|target opponent|"
                r"target player|each player|an opponent|each other player)|(each|target) opponent loses \d+ life")),
    ("Zählmarken / Stärkebonus", M_LETHAL,
     re.compile(r"[+\-]\d+/[+\-]\d+|[+\-]x/[+\-]x|\bgets? [+\-]\d|(\+\d+/\+\d+|-\d+/-\d+) counters?|"
                r"enters with [^.\n]*counters?|\bprowess\b|base power and toughness")),
    ("Defender-Ausnahme", M_LETHAL, re.compile(r"didn't have defender")),
    ("Haste verleihen", M_LETHAL, re.compile(r"\b(gains?|have|has|with) haste\b")),
    ("Mana außer Ländern", M_MANA,
     re.compile(r"\{t\}[^.\n]*: add |(^|[,:•] ?)add \{|\badd (one|two|three|\w+) mana|treasure token|heartwood token|"
                r"\blotus\b|mana of any")),
    ("Kartenfluss", M_FLOW,
     re.compile(r"\bdraws? (a|an|one|two|three|four|\d+|x|that many|cards?)\b|\bsurveil\b|\bscry\b|"
                r"search your library|\bmill\b|look at the top|exile the top card of your library|"
                r"reveal the top|\bthen discard\b|\bcycling\b")),
    ("Kostensenkung / Convoke", M_MANA,
     re.compile(r"costs? (\{[^}]+\}|\d+) less|\bconvoke\b|\bimprovise\b|\bdelve\b")),
    ("Zweitverwertung (Friedhof)", M_MANA,
     re.compile(r"\bflashback\b|return [^.\n]*from (your|a|an|the) graveyard|from your graveyard|\bescape\b|\bunearth\b")),
    ("Interaktion mit dem Gegner", M_NONE,
     re.compile(r"\bdestroys? target|\bexiles? target|\bcounter target|return target [^.\n]* to (its|their) owner's "
                r"hand|(target|each) opponent[^.\n]* (sacrifices?|discards?|reveals?)|\bdestroys? all\b|\bexiles? up to \w+ target|\bdeals? damage equal to|\btap (target|enchanted|up to)|"
                r"\buntap target|stun counter|loses all abilities|doesn't untap|"
                r"\bfights?\b|deals? (\d+|x)[^.\n]*damage to (target|each|up to)[^.\n]*(creature|planeswalker)|"
                r"\bcan't (attack|block)|each player sacrifices")),
    ("Lebensgewinn", M_NONE, re.compile(r"\byou gain (\d+|x|that much)|\bgains? \d+ life|\bgain life")),
    ("Zusatzkosten", M_MANA, re.compile(r"as an additional cost")),
    ("Schlüsselwort verleihen", M_NONE,
     re.compile(r"\b(gains?|have|has)\b[^.\n]*\b(flying|trample|first strike|double strike|vigilance|deathtouch|"
                r"lifelink|hexproof|indestructible|menace|reach)\b|can't be blocked")),
]
# Negative Werte auf eine Kreatur, die nicht uns gehoert (z. B. "-3/-3", "-1/-1 counters on ... target creature")
NEGATIVE_ON_OTHERS = re.compile(r"(?:-\d+/-\d+|-x/-x)(?![^.]*\byou control\b)|-1/-1 counters? on [^.]*?target "
                                r"creature(?! you control)")
LOYALTY_LINE = re.compile(r"^[+−\-]?(\d+|x):|^\[[^\]]+\]:")
MODAL_HEADER = re.compile(r"\bchoose (one|two|any number)( or (both|more))?\s*(—|-)?\s*$")
# Kostensenkung, die Goldfish und Kampf rechnen (simulation.cost_reduction)
COST_REDUCTION_MODELLED = re.compile(
    r"^this spell costs \{\d+\} less to cast if you(?: control a legendary creature|'ve cast a noncreature spell this "
    r"turn)|^this spell costs \{x\} less to cast, where x is the greatest (?:power|toughness) among creatures you "
    r"control|^noncreature spells you cast cost \{\d+\} less to cast")
DECK_RULE = re.compile(r"^a deck can have|\bany number of cards named\b")
# Zeilen, die das Modell abbildet, obwohl die Zeile allein kein Modellfeld setzt (das Feld entsteht erst aus der ganzen
# Karte): (Muster, Pruefung an der ganzen Karte)
COVERED_BY_CARD = (
    (re.compile(r"^equipped creature gets \+\d+/\+\d+\.?$"), lambda c: bool(c.equip)),
    (re.compile(r"^equip \{\d+\}\. this ability costs \{1\} less to activate for each \+1/\+1 counter"),
     lambda c: bool(c.equip) and c.equip[3]),
    (re.compile(r"^threshold — as long as there are seven or more cards in your graveyard, you may cast the exiled "
                r"card"), lambda c: c.null_summoner),
    (re.compile(r"^\{\d+\}, \{t\}: target creature becomes prepared"), lambda c: bool(c.arena_prepare)),
    (re.compile(r"exile this card from your graveyard: empower jace \d+"),
     lambda c: any(a[0] == "empower" for a in (c.gy_ability[1] if c.gy_ability else ()))),
    (re.compile(r"attacks, empower jace x, where x is the number of creatures you control"),
     lambda c: any(e[1] == "trigger" and e[3] == "attack" and e[7] for e in c.empower)),
    (re.compile(r"^\+1: empower jace x, where x is the number of islands you control"),
     lambda c: any(a == ("empower_islands",) for _cost, atoms in c.pw_abilities for a in atoms)),
    (re.compile(r"^when (?:~|this creature) enters, you may discard a card\. when you do, "),
     lambda c: bool(c.removal) and c.removal[5]),
    (re.compile(r"empower jace x, where x is the number of creatures exiled this way"),
     lambda c: c.empower_x == "exiled"),
    (re.compile(r"empower jace x, where x is that excess damage"), lambda c: c.empower_x == "excess"),
    (re.compile(r"^untap it\.?$"), lambda c: c.untap_target),
    (re.compile(r"^when (?:~|[a-z ,]+) enters, target permanent you control gains (?:deathtouch|hexproof) until end of "
                r"turn"), lambda c: bool(c.etb_grant)),  # Teyo; Loyalty-Marke nie auf einen Planeswalker (Nutzer)
    (re.compile(r"^it gains [a-z ,]+ until end of turn\.?$"),  # Rest nach Marken/Pump eines Modus
     lambda c: bool(c.grant_kw) or any(s.grant_kw for s in (c.choices[1] if c.choices else ()))),
    (re.compile(r"^each player loses \d+ life\.?$"),  # Rest nach dem Ziehen (SOS Conciliator's Duelist)
     lambda c: bool(c.opp_loss and c.life_loss)),
    (re.compile(r"^cycling \{|^when you cycle this card, all creatures get "),  # SDS Decree of Pain: nur zusammen
     lambda c: bool(c.cycle_sweep)),
)
# Bewusst nicht modelliert (Nutzer-Entscheidung): Kartenname -> Muster der Zeile
ON_PURPOSE = {
    "Theorist's Proxy": re.compile(r"sacrifice this creature: the next spell you cast this turn can't be countered"),
    "Marwyn, the Preserver": re.compile(r"^lands you control have hexproof"),  # nichts im Modell zielt auf Laender
    "Paradox Shaper": re.compile(r"^\{2\}: put target card from your graveyard on the bottom of your library"),
    "Sphinx's Approach": re.compile(r"exile this spell and four cards named sphinx's approach"),  # Ziehen modelliert
    "Winter, Team Player": re.compile(r"^convoke$"),  # FRA abgeschlossen: nicht vollstaendig modelliert
    "Tam, the Possibility": re.compile(r"proliferate x times"),
    # SDS Paket E (2026-11-29): Sen Triplets sperrt den Gegner und wirkt Karten aus seiner Hand (zu viele Stellen im
    # Kampfmodell), Arcum Dagsson ist eine Artefakt-Kombo (der Gegner bekaeme ein freies Artefakt)
    "Sen Triplets": re.compile(r"^at the beginning of your upkeep, choose target opponent\. this turn, that player "
                               r"can't cast spells"),
    "Arcum Dagsson": re.compile(r"^\{t\}: target artifact creature's controller sacrifices it\."),
    # SOS-Todos (2026-11-29): Great Hall als Kreatur ({5}, Manland) und Petrified Hamlet (Faehigkeiten von Laendern
    # eines Namens sperren - im Kampfmodell nutzen Laender kaum Faehigkeiten)
    "Great Hall of the Biblioplex": re.compile(r"^\{5\}: if this land isn't a creature, it becomes a 2/4 wizard"),
    "Petrified Hamlet": re.compile(r"^(?:when this land enters, choose a land card name|activated abilities of sources "
                                   r"with the chosen name)"),
    "Extrapolate the Impossible": re.compile(r"from outside the game"),
    # TRK: seit 2026-11-06 alle Zeilen modelliert (Restpaket, Nutzer)
}
KEYWORD_SPLIT = re.compile(r"[,;]")


def _strip(line):
    line = re.sub(r"\([^)]*\)", "", line)
    return line.strip().lstrip("•").strip()


def _keyword_tokens(line, known):
    """Zerlegt eine Schluesselwort-Zeile ('Flying, trample', 'Ward {2}', 'Flashback {4}{W}') in Woerter.
    Gibt None zurueck, wenn die Zeile mehr als Schluesselwoerter enthaelt."""
    tokens = []
    for part in KEYWORD_SPLIT.split(line):
        head, dash, tail = part.partition(chr(0x2014))
        part = re.sub(r"\d+", "", re.sub(r"\{[^}]*\}", "", head)).strip().lower()
        if dash and tail.strip() and part not in IGNORED_KEYWORDS:
            return None  # Faehigkeitswort mit eigenem Text (Threshold, Domain, ...)
        if not part:
            continue
        if part not in known:
            return None
        tokens.append(part)
    return tokens or None


def _classify(low, is_planeswalker):
    found = []
    for category, metric, pattern in LINE_RULES:
        if pattern.search(low):
            found.append((category, metric))
    if any(c == "Tokens erzeugen" for c, _ in found) and re.search(r"treasure|heartwood|lotus", low):
        found = [(c, m) for c, m in found if c != "Tokens erzeugen"]
    if any(c == "Zählmarken / Stärkebonus" for c, _ in found) and NEGATIVE_ON_OTHERS.search(low) \
            and not re.search(r"[+]\d+/[+]\d+|\+x/\+x|\+1/\+1 counter", low):
        # -X/-X oder -1/-1-Marken auf eine Kreatur, die nicht uns gehoert: Removal, kein Staerkebonus
        found = [(c, m) for c, m in found if c != "Zählmarken / Stärkebonus"]
        if ("Interaktion mit dem Gegner", M_NONE) not in found:
            found.append(("Interaktion mit dem Gegner", M_NONE))
    if not found and is_planeswalker and LOYALTY_LINE.match(low):
        found.append((C_WALKER, M_UNKNOWN))
    return found


# Felder, die nur der Bericht nutzt (setzen sie sich, ist die Zeile nicht simuliert)
_REPORT_ONLY = {"name", "removal_points", "pw_tags", "empower_text", "is_jace", "legendary", "targets_opp"}


def _model_fields(card, face, text):
    from components.cards import card_info  # spaet importiert: cards.py ist gross, coverage nur fuer den Bericht
    trial = dict(card)
    trial.pop("card_faces", None)
    for key in ("type_line", "mana_cost", "power", "toughness", "loyalty", "colors", "name"):
        if face.get(key) is not None:
            trial[key] = face[key]
    trial["oracle_text"] = text
    trial["keywords"] = card.get("keywords") or [] if text else []
    return {k: v for k, v in card_info(trial)[0]._asdict().items() if k not in _REPORT_ONLY}


def line_modelled(card, face, text):
    """Erkennt das Kartenmodell die Zeile (bzw. den Block aus Kopf und Aufzaehlungspunkt)? Die Karte wird nur mit
    dieser Zeile geparst; setzt das ein Modellfeld, wirkt die Zeile in Goldfish und/oder Kampfmodell."""
    try:
        empty = _model_fields(card, face, "")
        got = _model_fields(card, face, text)
    except Exception:  # unvollstaendige Testkarten: lieber offen lassen
        return False
    return any(got[k] != empty.get(k) for k in got)


def analyze_card(card):
    """Gibt alle (Kategorie, Kennzahl, Textzeile) zurueck, die die Simulation noch nicht abbildet."""
    faces = card.get("card_faces") or [card]
    known = IGNORED_KEYWORDS | set(KEYWORD_CATEGORY) | {k.lower() for k in card.get("keywords") or []}
    prepare = card.get("layout") == "prepare" and len(faces) > 1
    prepare_modelled = bool(prepared_mode(card))  # Zauberhaelfte wird als Kopie gewirkt (siehe cards.prepared_spell)
    items = []
    name = (card.get("name") or "").split(" // ")[0]
    purpose = ON_PURPOSE.get(name)
    try:
        from components.cards import card_info
        full = card_info(card)[0]
    except Exception:  # unvollstaendige Testkarten
        full = None
    for fi, face in enumerate(faces):
        type_line = face.get("type_line") or card.get("type_line") or ""
        is_land = "Land" in type_line.split("—")[0]
        is_walker = "Planeswalker" in type_line
        face_items = []
        header = ""
        text = re.sub(r"\([^)]*\)", lambda mm: mm.group(0).replace("\n", " "), face.get("oracle_text") or "")
        for raw in text.split("\n"):  # Erinnerungstext mit Zeilenumbruch (Those Old Scientists) bleibt eine Zeile
            line = _strip(raw)
            if not line:
                continue
            original = line
            if not raw.strip().startswith("•"):
                header = raw
            low = line.lower()
            if MODAL_HEADER.search(low) or DECK_RULE.search(low) or COST_REDUCTION_MODELLED.match(low):
                continue
            if purpose is not None and purpose.search(low):
                continue  # bewusst nicht modelliert
            if full is not None and any(rx.search(low) and ok(full) for rx, ok in COVERED_BY_CARD):
                continue  # vom Kartenmodell aus der ganzen Karte erkannt
            if prepare and "prepared" in low:
                continue
            if LANDCYCLE_RE.search(line) and len(line) < 40:
                continue
            if low.startswith("enchant ") and "aura" in type_line.lower():
                continue
            spell_face = "Instant" in type_line or "Sorcery" in type_line
            modelled_face = fi == 0 or (prepare_modelled and fi == 1)
            if modelled_face and not is_land and (
                    (not spell_face and mana_ability_units(line))
                    or treasure_line(line, spell_face, face.get("name") or card.get("name", ""))):
                continue  # Manaquelle bzw. Treasure ist modelliert
            if modelled_face and not is_land and not raw.strip().startswith("•") or (
                    modelled_face and spell_face and raw.strip().startswith("•")):
                hit, rest = modelled_effect_rest(line, spell_face, face.get("name") or card.get("name", ""))
                if hit:  # Schaden an den Gegner, Marken, Pumps, Landfall usw. sind modelliert
                    if not re.sub(r"[^a-z]", "", rest):
                        continue
                    line, low = rest, rest
            if modelled_face and not raw.strip().startswith("•"):
                n, rest = surveil_line(line, spell_face, face.get("name") or card.get("name", ""))
                if n:  # Surveil mit fester Zahl ist modelliert; der Rest der Zeile wird weiter geprueft
                    if re.sub(r"[^a-z]", "", rest):
                        line, low = rest, rest
                    else:
                        continue
            if is_land:
                if re.match(r"^\{t\}: add ", low):
                    continue
                if re.search(r"enters( the battlefield)? tapped|behold a jace", low):
                    mode = land_tap_info(card, face)[0]
                    if mode == "tapped?":
                        face_items.append((C_LAND_COND, M_MANA, line))
                    continue
            if modelled_face and not is_land and not raw.strip().startswith("•"):  # Modi bleiben offen
                n, rest = draw_line(line, "Instant" in type_line or "Sorcery" in type_line, card.get("name", ""))
                if n:  # Ziehen mit fester Zahl ist modelliert; der Rest der Zeile wird weiter geprueft
                    covered = full is not None and any(rx.search(rest.strip().lower()) and ok(full)
                                                       for rx, ok in COVERED_BY_CARD)
                    if re.sub(r"[^a-z]", "", rest) and not covered and not (
                            modelled_face and line_modelled(card, face, rest)):
                        face_items += [(c, m, line) for c, m in (_classify(rest, False) or [(C_UNKNOWN, M_UNKNOWN)])]
                    continue
            if EMPOWER_RE.search(line):
                effects = classify_empower_line(line, "Instant" in type_line or "Sorcery" in type_line)
                amounts = EMPOWER_RE.findall(line)
                variable = all(a.lower() == "x" for a in amounts)
                if not (effects and not any(e[4] for e in effects) and not variable):
                    face_items.append((C_EMPOWER_X if variable else "Empower Jace (Auslöser nicht modelliert)",
                                       M_FLOW, line))
                rest = EMPOWER_RE.sub(" ", low)
                if len(re.sub(r"[^a-z]", "", rest)) > 12 and not (
                        modelled_face and line_modelled(card, face, EMPOWER_RE.sub(" ", raw))):  # Rest ohne Empower
                    face_items += [(c, m, line) for c, m in _classify(rest, False)]
                continue
            if full is not None and line != original and any(rx.search(low) and ok(full) for rx, ok in COVERED_BY_CARD):
                continue  # Rest der Zeile (nach Marken/Pump) aus der ganzen Karte erkannt
            if modelled_face and line_modelled(card, face, (header + "\n" + raw if raw.strip().startswith("•") else raw)
                                         if line == original else line):
                continue  # vom Kartenmodell erkannt (Goldfish und/oder Kampfmodell)
            tokens = _keyword_tokens(low, known)
            if tokens is not None:
                for token in tokens:
                    if token in IGNORED_KEYWORDS:
                        continue
                    category, metric = KEYWORD_CATEGORY.get(token, (C_UNKNOWN, M_UNKNOWN))
                    face_items.append((category, metric, line))
                continue
            cats = _classify(low, is_walker)
            if not cats:
                cats = [(C_UNKNOWN, M_UNKNOWN)]
            face_items += [(c, m, line) for c, m in cats]
        if prepare and fi >= 1 and not prepare_modelled:
            metrics = {m for _c, m, _l in face_items} | {M_MANA}
            first = next((l for _c, _m, l in face_items), "Zauberhälfte")
            items += [(C_PREPARED, m, first) for m in sorted(metrics, key=METRIC_ORDER.index)]
        else:
            items += face_items
    seen, out = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def metrics_of(items):
    return {m for _c, m, _l in items}


def summarize(coverage_by_name, qty_by_name):
    """Zaehlt Karten (nicht Kopien) je Kennzahl und Kategorie; coverage_by_name: {Name: analyze_card-Ergebnis}."""
    flagged = [n for n, items in coverage_by_name.items() if items]
    by_metric = {m: 0 for m in METRIC_ORDER}
    by_category = Counter()
    for n in flagged:
        for m in metrics_of(coverage_by_name[n]):
            by_metric[m] += 1
        for c in {c for c, _m, _l in coverage_by_name[n]}:
            by_category[c] += 1
    return {"flagged_cards": len(flagged), "flagged_copies": sum(qty_by_name.get(n, 1) for n in flagged),
            "by_metric": by_metric, "by_category": dict(by_category)}
