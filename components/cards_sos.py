"""Secrets of Strixhaven (SOS): Wortlaute, die das Modell in anderer Form schon kennt, und neue Felder.

Paket A (Nutzer 2026-11-14): Lebensentzug beim Betreten und Angriff, Loot/Rummage, Tappen mit Stun, Kontern von
Kreaturzaubern, Schluesselwort nach Wahl, Abwerfen als Zusatzkosten, Ziehen mit Treasure bzw. Leben.

sos_traits(card, type_line, base) -> dict mit Card-Feldern, die card_info per _replace uebernimmt (base: die bisher
gelesene Card, damit Ziehen und Leben dazugezaehlt statt ersetzt werden).
"""
import re

from components.cards import GRANTABLE, _clean_lines, _count, cost_alternatives, grant_list, token_card

_ETB = r"^when (?:~|this [a-z]+) enters, "
_SELF = r"(?:~|this creature)"
_RES = {
    "etb_drain": re.compile(_ETB + r"each opponent loses (\d+) life and you gain (\d+) life\.$"),
    "attack_life": re.compile(rf"^whenever {_SELF} attacks, (?:each opponent loses (\d+) life and )?you gain (\d+) "
                              r"life\.$"),
    "etb_each_lose": re.compile(_ETB + r"draw a card\. each player loses (\d+) life\.$"),
    "you_draw_life": re.compile(r"(?:^|\. )you draw (a|an|one|two|three) cards? and gain (\d+) life\.$"),
    "loot_n": re.compile(r"^(?:when (?:~|this [a-z]+) enters, )?draw (two|three) cards, then discard (two|three) "
                         r"cards\.$"),
    "etb_rummage": re.compile(_ETB + r"you may discard a card\. if you do, draw a card\.$"),
    "enter_attack_loot": re.compile(rf"^whenever {_SELF} enters or attacks, you may draw a card\. if you do, discard a "
                                    r"card\.$"),
    "combat_draw_loss": re.compile(rf"^whenever {_SELF} deals combat damage to a player, you draw (a|one|two) cards? "
                                   r"and lose (\d+) life\.$"),
    "tap_own_stun": re.compile(r"^tap target creature\. if it's your turn, put a stun counter on it\.$"),
    "tap_x_stun": re.compile(r"^tap target creature\. put twice x stun counters on it\.$"),
    "tap_or_untap": re.compile(r"^you may tap or untap target creature\.$"),
    "tap_up_to": re.compile(r"(?:^|\. )tap up to one target creature\.$"),
    "etb_tap_stun": re.compile(_ETB + r"tap target creature an opponent controls\. put a stun counter on it\.$"),
    "counter_creature": re.compile(r"^counter target creature spell\.$"),
    "kw_choice": re.compile(r"\btarget creature gains your choice of ([a-z ]+?) or ([a-z ]+?) until end of turn\.$"),
    "discard_cost": re.compile(r"^as an additional cost to cast this spell, discard (a|one|two) cards?\.$"),
    "draw_treasure": re.compile(r"^draw (a|one|two|three) cards? and create a treasure token\.$"),
}


_PREP = r"(?:~|this creature) becomes prepared\."
# Paket B: Ausloeser, die eine Kreatur prepared machen (Art -> Muster der Zeile der Vorderseite)
_PREPARE_RES = {
    "etb_inkling": re.compile(r"^when (?:~|this creature) enters, target player creates a 1/1 white and black inkling "
                              r"creature token with flying\. then if an opponent controls more creatures than you, "
                              + _PREP + "$"),
    "end_opp_hand": re.compile(r"^at the beginning of each end step, if an opponent has more cards in hand than you, "
                               + _PREP + "$"),
    "tokens": re.compile(r"^whenever one or more tokens you control enter, " + _PREP + "$"),
    "attack": re.compile(r"^whenever (?:~|this creature) attacks, it becomes prepared\.$"),
    "tap3": re.compile(r"^\{t\}, tap two untapped creatures you control: " + _PREP + "$"),
    "end_deaths2": re.compile(r"^at the beginning of your end step, if two or more creatures died this turn, "
                              + _PREP + "$"),
    "upkeep_gy3": re.compile(r"^at the beginning of your upkeep, surveil 1\. then if there are three or more creature "
                             r"cards in your graveyard, " + _PREP + "$"),
    "first_life": re.compile(r"^whenever you gain life for the first time each turn, " + _PREP + "$"),
    "main1": re.compile(r"^at the beginning of your first main phase, " + _PREP + "$"),
    "main2_life2": re.compile(r"^at the beginning of your second main phase, if you gained 2 or more life this turn, "
                              + _PREP + "$"),
    "third_spell": re.compile(r"^whenever you cast your third spell each turn, " + _PREP + "$"),
    "creature_cast": re.compile(r"^whenever you cast a creature spell, " + _PREP + "$"),
    "gy_leave": re.compile(r"^whenever one or more cards leave your graveyard, " + _PREP + "$"),
    "landfall": re.compile(r"^landfall — whenever a land you control enters, " + _PREP + "$"),
    "attack_exile8": re.compile(r"^whenever (?:~|this creature) attacks, you may exile eight cards from your "
                                r"graveyard\. if you do, " + _PREP + "$"),
    "attack_lands8": re.compile(r"^whenever (?:~|this creature) attacks, if you control eight or more lands, "
                                + _PREP + "$"),
    "gy_creature": re.compile(r"^exile a creature card from your graveyard: " + _PREP + r" activate only as a "
                              r"sorcery\.$"),
}
_SPELL_RES = {
    "pump_each": re.compile(r"^one or two target creatures each get \+(\d+)/\+(\d+) until end of turn\.$"),
    "brainstorm": re.compile(r"^draw three cards, then put two cards from your hand on top of your library in any "
                             r"order\.$"),
    "tutor_any": re.compile(r"^search your library for a card, put that card into your hand, then shuffle\.$"),
    "tutor_instsorc": re.compile(r"^search your library for an instant or sorcery card, reveal it, put it into your "
                                 r"hand, then shuffle\.$"),
    "regrowth": re.compile(r"^return target card from your graveyard to your hand\.$"),
    "reanimate_any": re.compile(r"^put target creature card from a graveyard onto the battlefield under your control\. "
                                r"you lose life equal to that card's mana value\.$"),
    # Pack a Punch (auch der Rest, den die Modell-Abdeckung nach den Marken prueft)
    # "target player": wir waehlen uns selbst (Ancestral Recall, Sign in Blood, FRA Ancestral Craving)
    "target_draws": re.compile(r"^target player draws (a|one|two|three) cards?(?: and loses (\d+) life)?\.$"),
    "each_draw": re.compile(r"^you and target opponent each draw (a|one|two|three) cards?\.$"),
    "mill_counters_kw": re.compile(r"^mill a card\. (?:put two \+1/\+1 counters on target creature\. )?it gains "
                                   r"([a-z ]+?) until end of turn\.$"),
}
_TOMEKEEPER_HEAD = re.compile(r"^when (?:~|this creature) enters, choose up to one —$")
_TOMEKEEPER_BULLETS = ("target creature becomes prepared.", "target creature becomes unprepared.")


PEST = token_card("Pest", creature=True, power=1, toughness=1, artifact=False, types=("pest",))._replace(
    attack_life=(0, 1))
_PEST = (r"create (a|two|three) 1/1 black and green pest creature tokens? with \"whenever this token attacks, you gain "
         r"1 life\.\"")
_INF = r"^infusion — "
# Paket C: Leben und Infusion
_LIFE_RES = {
    "pest_etb": re.compile(_ETB + _PEST + "$"),
    "pest_dies": re.compile(r"^when (?:~|this creature) dies, " + _PEST + "$"),
    "pest_spell": re.compile("^" + _PEST + "$"),
    "self_or_ally_life": re.compile(rf"^whenever {_SELF} or another creature you control enters, you gain (\d+) "
                                    r"life\.$"),
    "growth_counter": re.compile(r"^whenever you gain life, put a growth counter on this enchantment\.$"),
    "growth_anthem": re.compile(r"^as long as there are (two|three|four|five|six|seven|\d+) or more growth counters on "
                                r"this enchantment, creatures you control get \+(\d+)/\+(\d+)\.$"),
    "lifegain_types": re.compile(r"^whenever you gain life, put (a|one|two) \+1/\+1 counters? on each ([a-z, ]+) you "
                                 r"control\.$"),
    "death_drain": re.compile(r"^whenever a creature you control (with power or toughness 1 or less )?dies, "
                              r"(?:target|each) opponent loses (\d+) life and you gain (\d+) life\.$"),
    "end_death_draw": re.compile(r"^at the beginning of your end step, if a creature died under your control this "
                                 r"turn, draw (a|one|two) cards?\.$"),
    "infusion_loss": re.compile(_INF + r"if you gained life this turn, that creature's controller loses (\d+) life\.$"),
    "infusion_debuff": re.compile(_INF + r"when (?:~|this creature) enters, target creature an opponent controls gets "
                                  r"-(\d+)/-\1 until end of turn if you gained life this turn\.$"),
    "infusion_counters": re.compile(_INF + r"when (?:~|this creature) enters, put (a|one|two|three) \+1/\+1 counters? "
                                    r"on it if you gained life this turn\.$"),
    "infusion_kw": re.compile(_INF + r"if you gained life this turn, that creature also gains ([a-z ,]+?) until end of "
                              r"turn\.$"),
    "infusion_sacrifice": re.compile(_INF + r"at the beginning of your end step, sacrifice a permanent unless you "
                                     r"gained life this turn\.$"),
    "infusion_reanimate": re.compile(_INF + r"at the beginning of your end step, if you gained life this turn, return "
                                     r"up to one target creature card with mana value x or less from your graveyard to "
                                     r"the battlefield, where x is the amount of life you gained this turn\.$"),
    "dig_infusion": re.compile(_INF + r"look at the top four cards of your library\. you may reveal a creature or land "
                               r"card from among them and put it into your hand\. if you gained life this turn, you "
                               r"may instead reveal two creature and/or land cards from among them and put them into "
                               r"your hand\. put the rest on the bottom of your library in a random order\.$"),
    "x_life": re.compile(r"^target player gains x life\.$"),
}
_PLURAL = {"pests": "pest", "bats": "bat", "insects": "insect", "snakes": "snake", "spiders": "spider"}


def _life_traits(card, low, spell):
    """Paket C: Leben und Infusion (eine Zeile)."""
    res, out = _LIFE_RES, {}
    m = res["pest_spell" if spell else "pest_etb"].match(low)
    if m:
        out["creates_tokens"] = ((_count(m.group(1)), PEST),)
    m = res["pest_dies"].match(low)
    if m and not spell:
        out["death_tokens"] = ((_count(m.group(1)), PEST),)
    m = res["self_or_ally_life"].match(low)
    if m and not spell:  # Bogwater Lumaret: sie selbst und jede andere eigene Kreatur
        out["etb_life"] = out["ally_enter_life"] = int(m.group(1))
    if res["growth_counter"].match(low):
        out["growth_counter"] = True
    m = res["growth_anthem"].match(low)
    if m:
        n = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}.get(m.group(1)) or int(m.group(1))
        out["cond_static"] = ((("growth", n, card.get("name", "")), "team", int(m.group(2)), int(m.group(3)), ()),)
    m = res["lifegain_types"].match(low)
    if m and "," in m.group(2):  # nur Listen (Blech); ein Typ allein ist lifegain_counter (Lyra)
        words = [w.strip() for w in re.split(r",|\band\b", m.group(2)) if w.strip()]
        types = tuple(_PLURAL.get(w, w.rstrip("s")) for w in words)
        out["lifegain_counter_types"] = (_count(m.group(1)), types)
    m = res["death_drain"].match(low)
    if m:
        out["death_drain"] = (int(m.group(2)), int(m.group(3)), bool(m.group(1)))
    m = res["end_death_draw"].match(low)
    if m:
        out["end_death_draw"] = _count(m.group(1))
    m = res["infusion_loss"].match(low)
    if m:
        out["infusion_loss"] = int(m.group(1))
    m = res["infusion_debuff"].match(low)
    if m:
        out["infusion_debuff"] = int(m.group(1))
    m = res["infusion_counters"].match(low)
    if m:
        out["infusion_counters"] = _count(m.group(1))
    m = res["infusion_kw"].match(low)
    if m and grant_list(m.group(1)) and not grant_list(m.group(1))[1]:
        out["infusion_kw"] = grant_list(m.group(1))[0]
    if res["infusion_sacrifice"].match(low):
        out["infusion_sacrifice"] = True
    if res["infusion_reanimate"].match(low):
        out["infusion_reanimate"] = True
    if res["dig_infusion"].match(low) and spell:
        out["top_dig"], out["dig_infusion"] = (4, "creature_land", False), True
    if res["x_life"].match(low) and spell:
        out["x_life"] = True
    return out


_COST = r"((?:\{[^}]+\})+)"
_LEAVE = r"^whenever one or more cards leave your graveyard, "
# Paket D: Friedhof
_GY_RES = {
    "leave_pump": re.compile(_LEAVE + rf"{_SELF} gets \+(\d+)/\+(\d+) until end of turn\.$"),
    "leave_counter": re.compile(_LEAVE + rf"put (a|one|two) \+1/\+1 counters? on {_SELF}\.$"),
    "leave_ping": re.compile(_LEAVE + r"(?:~|this artifact|this creature|this enchantment) deals (\d+) damage to each "
                             r"opponent and you gain (\d+) life\.$"),
    "end_gy_draw": re.compile(r"^at the beginning of your end step, if a card left your graveyard this turn, draw "
                              r"(a|one|two) cards?\.$"),
    "attack_gy_pump": re.compile(r"^whenever you attack, if a card left your graveyard this turn, target attacking "
                                 r"creature gets \+(\d+)/\+(\d+) until end of turn\.$"),
    "gy_left_discount": re.compile(r"^this spell costs \{(\d+)\} less to cast if one or more cards left your graveyard "
                                   r"this turn\.$"),
    "gy_life_surveil": re.compile("^" + _COST + r", exile this card from your graveyard: you gain (\d+) life\. surveil "
                                  r"(\d+)\. activate only as a sorcery\.$"),
    "gy_hand_sorcery": re.compile("^" + _COST + r": return this card from your graveyard to your hand\. activate only "
                                  r"as a sorcery\.$"),
    "gy_return_exile_instsorc": re.compile("^" + _COST + r", exile an instant or sorcery card from your graveyard: "
                                           r"return this card from your graveyard to the battlefield\.$"),
    "gy_combat_return": re.compile(r"^whenever one or more creatures you control deal combat damage to a player, you may "
                                   r"pay " + _COST + r"\. if you do, return this card from your graveyard to your "
                                   r"hand\.$"),
    "rubble_ping": re.compile(r"^\{t\}, exile a card from your graveyard: add \{r\}\. when you do, (?:~|this creature) "
                              r"deals 1 damage to each opponent\.$"),
    "cauldron": re.compile("^" + _COST + r", \{t\}, sacrifice a creature: return target creature card from your "
                           r"graveyard to the battlefield\. activate only as a sorcery\.$"),
    "combat_exile_gy": re.compile(r"^at the beginning of combat on your turn, exile up to one target card from a "
                                  r"graveyard\.$"),
    "etb_instsorc": re.compile(_ETB + r"return target instant or sorcery card from your graveyard to your hand\.$"),
    "x_regrowth": re.compile(r"^return up to x target instant and/or sorcery cards from your graveyard to your hand\.$"),
    "all_instsorc": re.compile(r"^return all instant and sorcery cards from your graveyard to your hand\. you have no "
                               r"maximum hand size for the rest of the game\.$"),
    "self_exile": re.compile(r"^exile ~\.$"),
    "repartee_reanimate": re.compile(r"^repartee — whenever you cast an instant or sorcery spell that targets a "
                                     r"creature, return target creature card from your graveyard to the "
                                     r"battlefield\.$"),
    "scrollsmith": re.compile(_ETB + r"exile target noncreature, nonland card from your graveyard\. until the end of "
                              r"your next turn, you may cast that card\.$"),
    "named_gy_pump": re.compile(r"^target creature gains trample and gets \+x/\+0 until end of turn, where x is 1 plus "
                                r"the number of cards named ~ in your graveyard\.$"),
}


def _gy_traits(low, spell):
    """Paket D: Friedhof (eine Zeile)."""
    res, out = _GY_RES, {}

    def alts(m):
        return cost_alternatives(m.group(1).upper())
    m = res["leave_pump"].match(low)
    if m:
        out["gy_leave"] = ("pump_self", (int(m.group(1)), int(m.group(2))), False)
    m = res["leave_counter"].match(low)
    if m:
        out["gy_leave"] = ("counter_self", _count(m.group(1)), False)
    m = res["leave_ping"].match(low)
    if m:
        out["gy_leave"] = ("ping_life", (int(m.group(1)), int(m.group(2))), False)
    m = res["end_gy_draw"].match(low)
    if m:
        out["end_gy_draw"] = _count(m.group(1))
    m = res["attack_gy_pump"].match(low)
    if m:
        out["attack_gy_pump"] = (int(m.group(1)), int(m.group(2)))
    m = res["gy_left_discount"].match(low)
    if m and spell:
        out["self_discount"] = ("gy_left", int(m.group(1)))
    m = res["gy_life_surveil"].match(low)
    if m:  # Stone Docent
        out["gy_ability"] = (alts(m), (("life", int(m.group(2))), ("surveil", int(m.group(3)))))
        out["gy_ability_sorcery"] = True
    m = res["gy_hand_sorcery"].match(low)
    if m:  # Summoned Dromedary
        out["gy_return"] = (alts(m), "hand", False, 0, "", "sorcery")
    m = res["gy_return_exile_instsorc"].match(low)
    if m:  # Postmortem Professor
        out["gy_return"] = (alts(m), "battlefield", False, 0, "exile_instsorc", "")
    m = res["gy_combat_return"].match(low)
    if m:
        out["gy_combat_return"] = alts(m)
    if res["rubble_ping"].match(low):
        out["rubble_ping"] = True
    m = res["cauldron"].match(low)
    if m:
        out["cauldron_reanimate"] = alts(m)
    if res["combat_exile_gy"].match(low):
        out["combat_exile_gy"] = True
    if res["etb_instsorc"].match(low) and not spell:
        out["reanimate"] = ("target", "instsorc", 99, "hand", 0)
    if spell and res["x_regrowth"].match(low):
        out["x_regrowth"] = True
    if spell and res["all_instsorc"].match(low):  # das Modell kennt kein Handkartenlimit
        out["reanimate"] = ("all", "instsorc", 99, "hand", 0)
    if spell and res["self_exile"].match(low):
        out["self_exile"] = True
    if res["repartee_reanimate"].match(low):
        out["cast_trig"] = (("instsorc_creature", (("reanimate_creature",),), (), ""),)
    if res["scrollsmith"].match(low):
        out["scrollsmith"] = True
    if spell and res["named_gy_pump"].match(low):
        out["named_gy_pump"] = True
    return out


_FRACTAL = r"create a 0/0 green and blue fractal creature token"
_COUNTERS_ON = r"^whenever one or more \+1/\+1 counters are put on (?:~|this creature), "
# Paket E: Increment und Fractals
_E_RES = {
    "increment": re.compile(r"^increment$"),
    "counter_draw": re.compile(_COUNTERS_ON + r"draw (a|one|two) cards?\.$"),
    "counter_mana": re.compile(_COUNTERS_ON + r"add one mana of any color\.$"),
    "fractal_tender": re.compile(r"^at the beginning of each end step, if you put a counter on (?:~|this creature) this "
                                 r"turn, " + _FRACTAL + r" and put (a|one|two|three|four) \+1/\+1 counters? on it\.$"),
    "death_fractal": re.compile(r"^when (?:~|this creature) dies, if it had one or more counters on it, " + _FRACTAL +
                                r", then put this creature's counters on that token\.$"),
    "death_counters": re.compile(r"^when (?:~|this creature) dies, if it had counters on it, put those counters on up "
                                 r"to one target creature\.$"),
    "tester_move": re.compile(r"^at the beginning of combat on your turn, you may pay \{x\}\. when you do, move x "
                              r"\+1/\+1 counters from (?:~|this creature) onto another target creature\.$"),
    "fractal_drawn": re.compile("^" + _FRACTAL + r" and put x \+1/\+1 counters on it, where x is the number of cards "
                                r"you've drawn this turn\.$"),
    "fractal_gift": re.compile(r"^create x 0/0 green and blue fractal creature tokens, then put x \+1/\+1 counters on "
                               r"each fractal you control\.$"),
    "fractal_snw": re.compile("^" + _COST + r", \{t\}: " + _FRACTAL + r"\. put x \+1/\+1 counters on it, where x is "
                              r"the number of differently named lands you control\.$"),
    "fractal_x": re.compile(r"^\{x\}, \{t\}: " + _FRACTAL + r" and put x \+1/\+1 counters on it\.$"),
    "x_unblockable": re.compile(r"^whenever you cast a spell with \{x\} in its mana cost, (?:~|this creature) can't be "
                                r"blocked this turn\.$"),
    "homesickness": re.compile(r"^target player draws (a|one|two|three) cards?\. tap up to (two) target creatures\. put "
                               r"a stun counter on each of them\.$"),
}
_WORD_N = {"a": 1, "one": 1, "two": 2, "three": 3, "four": 4}


def _e_traits(low, spell):
    """Paket E: Increment und Fractals (eine Zeile)."""
    res, out = _E_RES, {}
    if res["increment"].match(low) and not spell:
        out["increment"] = True
    m = res["counter_draw"].match(low)
    if m:
        out["counter_draw"] = _WORD_N[m.group(1)]
    if res["counter_mana"].match(low):
        out["counter_mana"] = True
    m = res["fractal_tender"].match(low)
    if m:
        out["fractal_tender"] = _WORD_N[m.group(1)]
    if res["death_fractal"].match(low):
        out["death_fractal"] = True
    if res["death_counters"].match(low):  # Scolding Administrator: wie Graft Surgeon
        out["death_counters_move"] = True
    if res["tester_move"].match(low):
        out["tester_move"] = True
    if spell and res["fractal_drawn"].match(low):
        out["fractal_drawn"] = True
    if spell and res["fractal_gift"].match(low):
        out["fractal_gift"] = True
    m = res["fractal_snw"].match(low)
    if m:
        out["fractal_ability"] = (cost_alternatives(m.group(1).upper()), "snw")
    if res["fractal_x"].match(low):
        out["fractal_ability"] = (((0, ()),), "x")
    if res["x_unblockable"].match(low):
        out["x_cast_unblockable"] = True
    m = res["homesickness"].match(low)
    if spell and m:
        out["draws"], out["tap_spell"], out["tap_targets"] = _WORD_N[m.group(1)], (1, 1, 0), _WORD_N[m.group(2)]
    return out


_OPUS = r"^opus — whenever you cast an instant or sorcery spell, "
_BIG = r"\. if five or more mana was spent to cast that spell, "
_CONV = r"^converge — "
_INSTSORC_ONLY = r"spend this mana only to cast (?:an )?instant (?:and|or) sorcery spells?\.$"
# Paket F: Opus, Converge, Mana fuer Instants/Sorceries, Kostensenkungen
_F_RES = {
    "opus_mill": re.compile(_OPUS + r"target player mills (three|\w+) cards" + _BIG + r"that player mills (ten|\w+) "
                            r"cards instead\.$"),
    "opus_mana": re.compile(_OPUS + rf"put a \+1/\+1 counter on {_SELF}" + _BIG + r"add an amount of \{r\} equal to "
                            rf"{_SELF}'s power\.$"),
    "opus_impulse": re.compile(_OPUS + rf"{_SELF} gets \+1/\+0 until end of turn" + _BIG + r"exile the top card of your "
                               r"library\. you may play that card until the end of your next turn\.$"),
    "converge_counters": re.compile(_CONV + rf"{_SELF} enters with a \+1/\+1 counter on it for each color of mana spent "
                                    r"to cast it\.$"),
    "converge_team_pump": re.compile(r"^whenever you cast an instant or sorcery spell, creatures you control get \+1/\+0 "
                                     r"until end of turn for each color of mana spent to cast that spell\.$"),
    "converge_creature": re.compile(r"^whenever you cast a creature spell, that creature enters with x additional "
                                    r"\+1/\+1 counters on it, where x is the number of colors of mana spent to cast "
                                    r"it\.$"),
    "converge_draw": re.compile(_CONV + r"when (?:~|this creature) enters, you may draw x cards, where x is the number "
                                r"of colors of mana spent to cast this spell\. if you draw one or more cards this way, "
                                r"discard (two|a|one) cards?\.$"),
    "converge_exile": re.compile(_CONV + r"when (?:~|this creature) enters, exile target nonland permanent an opponent "
                                 r"controls with mana value less than or equal to the number of colors of mana spent "
                                 r"to cast this creature\.$"),
    "converge_discard": re.compile(_CONV + r"target player discards x cards, where x is the number of colors of mana "
                                   r"spent to cast this spell\.$"),
    "instsorc_tap": re.compile(r"^\{t\}: add ((?:\{[wubrgc]\})+)\. " + _INSTSORC_ONLY),
    "instsorc_any": re.compile(r"^\{1\}, \{t\}: add one mana of any color\. " + _INSTSORC_ONLY),
    "instsorc_main1": re.compile(r"^at the beginning of your first main phase, add ((?:\{[wubrgc]\})+)\. "
                                 + _INSTSORC_ONLY),
    "instsorc_lands": re.compile(r"^lands you control have \"\{t\}: add two mana of any one color\. "
                                 + _INSTSORC_ONLY[:-1] + r"\"$"),
    "hand7_draw": re.compile(r"^\{t\}: draw a card\. activate only if you have seven or more cards in your hand\.$"),
    "power_mana": re.compile(rf"^\{{t\}}: add an amount of \{{g\}} equal to {_SELF}'s power\.$"),
    "tapped_target": re.compile(r"^this spell costs \{(\d+)\} less to cast if it targets a tapped creature\.$"),
    "brush": re.compile(r"^this spell costs \{1\}\{u\} less to cast if it targets an instant or sorcery spell\.$"),
    "toughness_total": re.compile(r"^this spell costs \{(\d+)\} less to cast if creatures you control have total "
                                  r"toughness (\d+) or greater\.$"),
    "gy_instsorc": re.compile(r"^this spell costs \{1\} less to cast for each instant and sorcery card in your "
                              r"graveyard\.$"),
    "diary_page": re.compile(r"^whenever you cast an instant or sorcery spell, put a page counter on this artifact\.$"),
    "diary_draw": re.compile(r"^\{5\}, \{t\}: draw a card\. this ability costs \{1\} less to activate for each page "
                             r"counter on this artifact\.$"),
    "instsorc_life": re.compile(r"^\{t\}: you gain (\d+) life\. activate only if you've cast an instant or sorcery "
                                r"spell this turn\.$"),
    "instsorc_treasure": re.compile(r"^\{t\}: create a treasure token\. activate only if you've cast an instant or "
                                    r"sorcery spell this turn\.$"),
    "loot_mana": re.compile(r"^draw (three|two) cards, then discard (two|a) cards?\. add ((?:\{[wubrgc]\})+)\.$"),
}
_NUMW = {"a": 1, "one": 1, "two": 2, "three": 3, "ten": 10}


def _units(symbols):
    return tuple((c.upper(),) for c in re.findall(r"\{([wubrgc])\}", symbols))


def _f_traits(card, low, spell):
    """Paket F: Opus, Converge, Mana fuer Instants/Sorceries, Kostensenkungen (eine Zeile)."""
    res, out = _F_RES, {}
    m = res["opus_mill"].match(low)
    if m:
        out["cast_trig"] = (("instsorc", (("mill_opp", _NUMW.get(m.group(1), 0)),),
                             (("mill_opp", _NUMW.get(m.group(2), 0)),), "instead"),)
    if res["opus_mana"].match(low):
        out["cast_trig"] = (("instsorc", (("counter", 1),), (("mana_power", "R"),), "also"),)
    if res["opus_impulse"].match(low):
        out["cast_trig"] = (("instsorc", (("pump", 1, 0),), (("impulse_next",),), "also"),)
    if res["converge_counters"].match(low):
        out["converge_counters"] = True
    if res["converge_team_pump"].match(low):
        out["cast_trig"] = (("instsorc", (("converge_team_pump",),), (), ""),)
    if res["converge_creature"].match(low):
        out["converge_creature_counters"] = True
    m = res["converge_draw"].match(low)
    if m:
        out["converge_draw"] = _NUMW[m.group(1)]
    if res["converge_exile"].match(low):
        out["converge_exile"] = True
    if spell and res["converge_discard"].match(low):
        out["converge_discard"] = True
    m = res["instsorc_tap"].match(low)
    if m:  # zusaetzliches Mana gegenueber einer normalen Manaquelle: je Symbol 1 (Tablet: {R}{R} neben {R} -> 1)
        out["instsorc_mana"] = max(out.get("instsorc_mana", 0), len(_units(m.group(1))) - (1 if "Artifact" in
                                                                                             card.get("type_line", "")
                                                                                             else 0))
    if res["instsorc_any"].match(low):  # Hydro-Channeler: nur Farbe statt mehr Mana, dieselbe Quelle (hoechstens 1)
        out["instsorc_mana"] = max(out.get("instsorc_mana", 0), 1)
    m = res["instsorc_main1"].match(low)
    if m:
        out["instsorc_mana"] = len(_units(m.group(1)))
    if res["instsorc_lands"].match(low):
        out["instsorc_mana"] = "lands"
    if res["hand7_draw"].match(low):
        out["hand7_draw"] = True
    if res["power_mana"].match(low):
        out["power_mana"] = True
    m = res["tapped_target"].match(low)
    if m and spell:
        out["self_discount"] = ("tapped_target", int(m.group(1)))
    if res["brush"].match(low) and spell:  # Kosten ohne {1}{U}
        face = (card.get("card_faces") or [card])[0]
        cost = face.get("mana_cost") or card.get("mana_cost") or ""
        generic = re.search(r"\{(\d+)\}", cost)
        rest = re.sub(r"\{\d+\}", "", cost).replace("{U}", "", 1)
        n = max(0, (int(generic.group(1)) if generic else 0) - 1)
        out["counter_alts_instsorc"] = cost_alternatives(("{%d}" % n if n else "") + rest)
    m = res["toughness_total"].match(low)
    if m:
        out["self_discount"] = ("toughness_total", int(m.group(2)), int(m.group(1)))
    if res["gy_instsorc"].match(low):
        out["self_discount"] = ("gy_instsorc", 1)
    if res["diary_page"].match(low) or res["diary_draw"].match(low):
        out["diary"] = True
    m = res["instsorc_life"].match(low)
    if m:
        out["instsorc_life"] = int(m.group(1))
    if res["instsorc_treasure"].match(low):
        out["instsorc_treasure"] = True
    m = re.match(r"^when ~ enters, draw (a|one|two|three) cards?\.$", low)
    if m and not spell:  # Kurzname einer Legende ("When Orysa enters"), den parse_draws nicht kennt
        out["draws"] = _NUMW[m.group(1)]
    m = res["loot_mana"].match(low)
    if m and spell:
        out["draws"], out["discard_after"], out["add_mana"] = _NUMW[m.group(1)], _NUMW[m.group(2)], _units(m.group(3))
    return out


_REST_BOTTOM = r"put the rest on the bottom of your library in (?:any|a random) order\.$"
# Paket G: Kartenfluss und Suche (ganze Zeilen)
_G_LINES = (
    (re.compile(r"^look at the top three cards of your library\. put one of them into your hand and the rest on the "
                r"bottom of your library in any order\. if there is an instant card and a sorcery card in your "
                r"graveyard, instead put two of them into your hand and " + _REST_BOTTOM[4:]),
     True, lambda m: {"top_dig": (3, "any", False), "dig_two_gy": True}),
    (re.compile(r"^look at the top five cards of your library\. you may reveal up to two creature and/or land cards from "
                r"among them, then put the rest on the bottom of your library in a random order\. put all land cards "
                r"revealed this way onto the battlefield tapped and put all creature cards revealed this way into your "
                r"hand\.$"), True, lambda m: {"zimone": True}),
    (re.compile(_ETB + r"look at the top five cards of your library\. you may reveal a land card or a card with \{x\} in "
                r"its mana cost from among them and put it into your hand\. " + _REST_BOTTOM),
     False, lambda m: {"top_dig": (5, "land_x", False)}),
    (re.compile(_ETB + r"look at the top x cards of your library, where x is the number of creatures you control\. put "
                r"one of those cards into your hand and the rest into your graveyard\.$"),
     False, lambda m: {"top_dig": (0, "any", True), "dig_creatures": True}),
    (re.compile("^" + _COST + r", discard this card: look at the top two cards of your library\. put one of them into "
                r"your hand and the other into your graveyard\.$"),
     None, lambda m: {"hand_dig": cost_alternatives(m.group(1).upper())}),
    (re.compile(r"^search your library for a creature card, reveal it, put it into your hand or graveyard, then "
                r"shuffle\.$"), True, lambda m: {"tutor": ("creature",)}),
    (re.compile(r"^draw (three|two) cards\. you may put a land card from your hand onto the battlefield tapped\.$"),
     True, lambda m: {"draws": _NUMW[m.group(1)], "land_from_hand": True}),
    (re.compile(r"^you may put a land card from your hand onto the battlefield tapped\.$"), True,  # Rest nach dem Ziehen
     lambda m: {"land_from_hand": True}),
    (re.compile(r"^draw x cards\. then you may put a permanent card with mana value x or less from your hand onto the "
                r"battlefield tapped\.$"), True, lambda m: {"mind_matter": True}),
    (re.compile(r"^sacrifice two lands\. search your library for four basic land cards, put them onto the battlefield "
                r"tapped, then shuffle\.$"), True, lambda m: {"planar": True}),
    (re.compile(r"^when (?:~|this creature) dies, discard any number of cards, then draw that many cards plus one\.$"),
     False, lambda m: {"colossus_death": True}),
    (re.compile(r"^whenever (?:~|this creature) becomes the target of a spell or ability an opponent controls, you may "
                r"draw a card\.$"), False, lambda m: {"targeted_draw": 1}),
    (re.compile(r"^when this artifact enters, mill (a|one|two) cards?\. you may play (?:that card|those cards) this "
                r"turn\.$"), False, lambda m: {"mill_play": _NUMW.get(m.group(1), 1)}),
    (re.compile(r"^\{t\}: mill a card\. you may play that card this turn\.$"), False,
     lambda m: {"mill_play_ability": True}),
    (re.compile(r"^whenever you cast a spell with \{x\} in its mana cost, look at the top x cards of your library\. put "
                r"one of them into your hand and " + _REST_BOTTOM[4:]), False, lambda m: {"x_dig": True}),
    (re.compile(r"^target player draws 2ˣ cards\.$"), True, lambda m: {"mathemagics": True}),
    (re.compile(r"^mill seven cards\. then put a creature card from among them onto the battlefield\.$"), True,
     lambda m: {"bind_life": True}),
    (re.compile(r"^target player discards two cards\. put up to one land card discarded this way onto the battlefield "
                r"tapped under your control\.$"), True, lambda m: {"mind_roots": True, "discard": 0}),
)


def _g_traits(low, spell):
    """Paket G: Kartenfluss und Suche (eine Zeile); spell None: Zauber und bleibende Karten."""
    out = {}
    for rx, kind, build in _G_LINES:
        m = rx.match(low)
        if m and (kind is None or kind == spell):
            out.update(build(m))
    return out


_REMOVAL_ETB_BOUNCE = ("bounce", 0, (), False, "etb", False)
# Paket H: Interaktion (ganze Zeilen; spell: True Zauber, False bleibende Karte, None beides)
_H_LINES = (
    (re.compile(_ETB + r"return up to one other target creature to its owner's hand\.$"), False,
     lambda m: {"removal": _REMOVAL_ETB_BOUNCE}),
    (re.compile(r"^target creature's owner puts it on their choice of the top or bottom of their library\.$"), True,
     lambda m: {"removal": ("tuck", 0, (), False, "spell", False)}),
    (re.compile(r"^this spell costs \{(\d+)\} less to cast if it targets an attacking creature\.$"), True,
     lambda m: {"self_discount": ("attacked", int(m.group(1)))}),
    (re.compile(r"^(\{\d+\}), sacrifice (?:~|this creature): destroy target artifact or enchantment\.$"), False,
     lambda m: {"sac_perm_removal": "artifact_enchantment", "sac_perm_cost": cost_alternatives(m.group(1))}),
    # SOS-Todos: Sundering Archaic, Seething Song
    (re.compile(r"^(\{\d+\}): put target card from a graveyard on the bottom of its owner's library\.$"), False,
     lambda m: {"gy_hate_bottom": cost_alternatives(m.group(1))}),

    (re.compile(r"^all creatures get -(\d+)/-\1 until end of turn\.$"), True,
     lambda m: {"removal": ("sweep_damage", int(m.group(1)), (), False, "spell", False)}),
    (re.compile(r"^infusion — if you gained life this turn, destroy all creatures instead\.$"), True,
     lambda m: {"infusion_wrath": True}),
    (re.compile(r"^as an additional cost to cast this spell, pay x life\.$"), True, lambda m: {"pay_x_life": True}),
    (re.compile(r"^destroy all artifacts and creatures with mana value x or less\.$"), True,
     lambda m: {"rivalry": True, "removal": ()}),
    (re.compile(r"^when (?:~|this creature) enters, exile up to one other target creature you control\. return that "
                r"card to the battlefield under its owner's control at the beginning of the next end step\.$"), False,
     lambda m: {"ennis_blink": True}),
    (re.compile(r"^at the beginning of your end step, if one or more cards were put into exile this turn, put a \+1/\+1 "
                r"counter on (?:~|this creature)\.$"), False, lambda m: {"exile_counter": True}),
    (re.compile(r"^repartee — whenever you cast an instant or sorcery spell that targets a creature, exile up to one "
                r"target creature\. return that card to the battlefield under its owner's control at the beginning of "
                r"the next end step\.$"), False,
     lambda m: {"cast_trig": (("instsorc_creature", (("flicker_opp",),), (), ""),)}),
    (re.compile(r"^until end of turn, any number of target creatures you control each get \+(\d+)/\+0 and gain \"when "
                r"this creature dies, draw a card\.\"$"), True,
     lambda m: {"modes": ((("pump_all", int(m.group(1))),),), "pump_tough": ((0,),), "trick_death_draw": True}),
    (re.compile(rf"^{_SELF} enters with a number of stun counters on it equal to three minus x\. if x is 2 or less, it "
                r"enters tapped\.$"), False, lambda m: {"trudge": True}),
    (re.compile(r"^~ deals damage to target creature equal to the amount of mana spent to cast this spell\. untap all "
                r"creatures you control\.$"), True, lambda m: {"molten_note": True, "removal": ()}),
    (re.compile(r"^(?:• )?target player discards any number of cards, then draws that many cards\.$"), True,
     lambda m: {"steal_show": True, "removal": (), "choices": ()}),
    (re.compile(r"^(?:• )?~ deals damage equal to the number of instant and sorcery cards in your graveyard to target "
                r"creature or planeswalker\.$"), True, lambda m: {"steal_show": True, "removal": (), "choices": ()}),
    (re.compile(r"^destroy target nonbasic land\.$"), True, lambda m: {"land_destroy": True}),
)
# Loyalty-Faehigkeiten (Text nach "N: ")
_PW_BODIES = (
    (re.compile(r"^you gain (\d+) life\.$"), lambda m: (("life", int(m.group(1))),)),
    (re.compile(r"^you draw a card and lose (\d+) life\.$"), lambda m: (("draw", 1), ("lose", int(m.group(1))))),
    (re.compile(r"^destroy target creature\.$"), lambda m: (("bolt_creature", 99),)),
    (re.compile(r"^you get an emblem with \"whenever you gain life, target opponent loses that much life\.\"$"),
     lambda m: (("emblem", "lifegain_drain"),)),
    (re.compile(r"^surveil (\d+)\.$"), lambda m: (("surveil", int(m.group(1))),)),
    (re.compile(r"^any number of target players each discard a card\.$"), lambda m: (("discard_opp", 1),)),
    (re.compile(r"^return target creature card with mana value (\d+) or less from your graveyard to the "
                r"battlefield\.$"), lambda m: (("reanimate_le", int(m.group(1))),)),
    (re.compile(r"^flip five coins\. target opponent skips their next x turns, where x is the number of coins that came "
                r"up heads\.$"), lambda m: (("skip_turns", 5),)),
)
_PW_LINE = re.compile(r"^([+−-]?)(\d+): (.+)$")


_YOU_MAY_NEW = r"you may choose new targets for the copy\.$"
# Paket I: Kopieren und aus dem Friedhof wirken (ganze Zeilen)
_I_LINES = (
    (re.compile(r"^this spell can't be copied\.$"), True, lambda m: {"uncopyable": True}),
    (re.compile(r"^copy target instant or sorcery spell you control\. " + _YOU_MAY_NEW), True,
     lambda m: {"sparks": True}),
    (re.compile(r"^copy target creature spell you control\. the copy gains haste and \"at the beginning of the end step, "
                r"sacrifice this token\.\"$"), True, lambda m: {"sparks": True}),
    (re.compile(r"^whenever you cast an instant or sorcery spell, you may sacrifice an artifact\. if you do, copy that "
                r"spell and " + _YOU_MAY_NEW), False, lambda m: {"mica_copy": True}),
    (re.compile(r"^when you next cast an instant or sorcery spell this turn, copy that spell\. " + _YOU_MAY_NEW), True,
     lambda m: {"copy_next_spell": True}),
    (re.compile(r"^infusion — when you cast this spell, copy it if you gained life this turn\. " + _YOU_MAY_NEW), True,
     lambda m: {"self_copy_infusion": True}),
    (re.compile(r"^whenever you cast an instant or sorcery spell, you may tap three untapped creatures you control\. if "
                r"you do, copy that spell\. " + _YOU_MAY_NEW), False, lambda m: {"aziza_copy": True}),
    (re.compile(r"^when you cast this spell while you control a creature, you may copy this spell\.$"), True,
     lambda m: {"self_copy_creature": True}),
    (re.compile(r"^each player sacrifices a creature of their choice\. each opponent loses (\d+) life and you gain (\d+) "
                r"life\.$"), True, lambda m: {"each_sacrifice": True}),
    (re.compile(r"^target instant or sorcery card in your graveyard gains (?:flashback|~) until end of turn\. the "
                r"(?:flashback|~) cost is equal to its mana cost\.$"), True, lambda m: {"flashback_grant": True}),
    (re.compile(r"^whenever ~ attacks, you may cast target instant or sorcery card from your graveyard without paying "
                r"its mana cost\. if that spell would be put into your graveyard, exile it instead\.$"), False,
     lambda m: {"dawning_attack": True}),
    (re.compile(r"^flashback—tap three untapped creatures you control\.$"), True, lambda m: {"flashback_tap3": True}),
    (re.compile(r"^whenever you cast a spell you don't own, put a \+1/\+1 counter on each creature you control\.$"),
     False, lambda m: {"nita": True}),
    (re.compile(r"^\{2\}, sacrifice another creature: exile target instant or sorcery card from an opponent's graveyard\. "
                r"you may cast it this turn, and mana of any type can be spent to cast that spell\. if that spell would "
                r"be put into a graveyard, exile it instead\. activate only as a sorcery\.$"), False,
     lambda m: {"nita": True}),
    (re.compile(r"^create a token that's a copy of target non-aura permanent you control, except it's a 0/0 fractal "
                r"creature in addition to its other types\. put six \+1/\+1 counters on it\.$"), True,
     lambda m: {"applied_geometry": True}),
    (re.compile(r"^target player creates a token that's a copy of target creature you control\.$"), True,
     lambda m: {"token_copy_creature": True}),
)


def _i_traits(low, spell):
    """Paket I: Kopieren und aus dem Friedhof wirken (eine Zeile)."""
    out = {}
    for rx, kind, build in _I_LINES:
        m = rx.match(low)
        if m and (kind is None or kind == spell):
            out.update(build(m))
    return out


# Paket J: schwerste Einzelkarten (ganze Zeilen)
_J_LINES = (
    (re.compile(r"^paradigm$"), True, lambda m: {"paradigm": True}),
    (re.compile(r"^exile cards from the top of your library until you exile cards with total mana value 4 or greater\. "
                r"you may cast any number of spells from among them without paying their mana costs\.$"), True,
     lambda m: {"capstone": True}),
    (re.compile(r"^until end of turn, target creature becomes a green and blue fractal with base power and toughness "
                r"each equal to x plus 1\.$"), True, lambda m: {"fractalize": True}),
    (re.compile(r"^each player loses half their life, then discards half the cards in their hand, then sacrifices half "
                r"the permanents they control of their choice\. round down each time\.$"), True,
     lambda m: {"pox": True}),
    (re.compile(r"^return each artifact and creature card with mana value x from your graveyard to the battlefield\.$"),
     True, lambda m: {"fix_broken": True, "reanimate": ()}),
    (re.compile(r"^instant and sorcery spells you cast have storm\.$"), False, lambda m: {"storm_grant": True}),
    (re.compile(r"^cascade$"), False, lambda m: {"cascade": True}),
    (re.compile(r"^instant and sorcery spells you cast from your hand have cascade\.$"), False,
     lambda m: {"cascade_grant": True}),
    (re.compile(r"^each instant and sorcery spell you cast has casualty 1\.$"), False,
     lambda m: {"casualty_grant": True}),
    (re.compile(r"^affinity for creatures$"), None, lambda m: {"self_discount": ("creatures",)}),
    (re.compile(r"^instant and sorcery spells you cast have affinity for creatures\.$"), False,
     lambda m: {"affinity_grant": True}),
    (re.compile(r"^once during each of your turns, you may cast an instant or sorcery spell from your hand without "
                r"paying its mana cost\.$"), False, lambda m: {"zaffai": True}),
    (re.compile(r"^grandeur — discard another card named ~: reveal cards from the top of your library until you reveal "
                r"an instant or sorcery card\. put that card into your hand and the rest on the bottom of your library "
                r"in a random order\.$"), False, lambda m: {"grandeur": True}),
)
_RECKONING_HEAD = re.compile(r"^choose up to four\. you may choose the same mode more than once\.$")
_RECKONING_BULLETS = ("destroy target nonland permanent.",
                      "return target nonland permanent card from your graveyard to the battlefield.")


def _j_traits(low, spell):
    """Paket J: schwerste Einzelkarten (eine Zeile)."""
    out = {}
    for rx, kind, build in _J_LINES:
        m = rx.match(low)
        if m and (kind is None or kind == spell):
            out.update(build(m))
    return out


def _h_traits(low, spell):
    """Paket H: Interaktion (eine Zeile)."""
    out = {}
    for rx, kind, build in _H_LINES:
        m = rx.match(low)
        if m and (kind is None or kind == spell):
            out.update(build(m))
    return out


_LAND_RES = {
    "land_surveil": re.compile(r"^((?:\{[^}]+\})+), \{t\}: surveil 1\.$"),
    "prepare_land": re.compile(r"^((?:\{[^}]+\})+), \{t\}: target creature becomes prepared\.$"),
    "fetch_basic": re.compile(r"^\{t\}, sacrifice (?:~|this land): search your library for a basic land card, put it "
                              r"onto the battlefield tapped, then shuffle\.$"),
    "hall_instsorc": re.compile(r"^\{t\}, pay 1 life: add one mana of any color\. spend this mana only to cast an "
                                r"instant or sorcery spell\.$"),
}


def sos_land_traits(card):
    """SOS-Laender: Tri-Laender (Surveil), Skycoach Waypoint, Terramorphic Expanse, Great Hall (frei nur {C}, jede
    Farbe nur fuer Instants/Sorceries ueber battle.hall_mana)."""
    out = {}
    for _raw, low in _clean_lines(card):
        for key in ("land_surveil", "prepare_land"):
            m = _LAND_RES[key].match(low)
            if m:
                out[key] = cost_alternatives(m.group(1).upper())
        if _LAND_RES["fetch_basic"].match(low):
            out["fetch_basic"] = True
        if _LAND_RES["hall_instsorc"].match(low):
            out.update(hall_instsorc=True, land_colors=("C",))
    return out


def _walker_abilities(lines):
    """Paket H: alle Loyalty-Faehigkeiten eines Planeswalkers, wenn jede modelliert ist, sonst None."""
    abilities = []
    for _raw, low in lines:
        m = _PW_LINE.match(low)
        if not m:
            continue
        for rx, build in _PW_BODIES:
            b = rx.match(m.group(3))
            if b:
                cost = int(m.group(2)) * (-1 if m.group(1) in ("−", "-") else 1)
                abilities.append((cost, build(b)))
                break
        else:
            return None
    return tuple(abilities) or None


def prepare_triggers(card):
    """Paket B: Arten der Ausloeser, die die Vorderseite prepared machen (Reihenfolge wie im Text)."""
    if card.get("layout") != "prepare":
        return ()
    found = []
    for _raw, low in _clean_lines(card):
        for kind, rx in _PREPARE_RES.items():
            if rx.match(low):
                found.append(kind)
    return tuple(found)


def _spell_traits(low, base):
    """Paket B: offene Zauberhaelften (auch als eigene Karten)."""
    res, out = _SPELL_RES, {}
    m = res["pump_each"].match(low)
    if m:  # Scrollboost: zwei Ziele
        out["modes"] = ((("pump_each", int(m.group(1)), 2),),)
        out["pump_tough"] = ((int(m.group(2)),),)
    if res["brainstorm"].match(low):
        out["draws"], out["brainstorm"] = 3, 2
    if res["tutor_any"].match(low):
        out["tutor"] = ("any",)
    if res["tutor_instsorc"].match(low):
        out["tutor"] = ("instant_sorcery",)
    if res["regrowth"].match(low):
        out["reanimate"] = ("target", "card", 99, "hand", 0)
    if res["reanimate_any"].match(low):
        out["reanimate_any"] = True
    m = res["target_draws"].match(low)
    if m:  # wir waehlen uns selbst (Nutzer 2026-11-14: zaehlt als Ziehen, auch im Goldfish)
        out["draws"] = _count(m.group(1))
        if m.group(2):
            out["life_loss"] = int(m.group(2))
    m = res["each_draw"].match(low)
    if m:  # Secret Rendezvous: der Gegner zieht genauso viele
        out["draws"] = out["opp_draws"] = _count(m.group(1))
    m = res["mill_counters_kw"].match(low)
    if m and m.group(1) in GRANTABLE:
        out["mill_self"], out["grant_kw"] = 1, (m.group(1),)
    return out


def sos_traits(card, type_line, base):
    """Card-Felder aus den SOS-Wortlauten (nur Felder, die sich aendern)."""
    spell = "Instant" in type_line or "Sorcery" in type_line
    res, out = _RES, {}
    if base.prepared:
        kinds = prepare_triggers(card)
        if kinds:
            out["prepare_on"] = kinds
            if "upkeep_gy3" in kinds:
                out["upkeep_surveil"] = 1  # Grave Researcher: Surveil vor der Pruefung
    lines = list(_clean_lines(card))
    if spell and any(_RECKONING_HEAD.match(low) for _r, low in lines):  # Moment of Reckoning: Kopf und Modi
        bullets = [low.lstrip("•").strip() for r, low in lines if r.strip().startswith("•")]
        if all(b in _RECKONING_BULLETS for b in bullets):
            out.update(reckoning=True, removal=(), choices=())
    if "Planeswalker" in type_line:
        walker = _walker_abilities(lines)
        if walker:
            out["pw_abilities"] = walker
    front = (card.get("card_faces") or [card])[0]
    if "{X}" in (front.get("mana_cost") or card.get("mana_cost") or ""):
        out["x_cost"] = True
    if not spell and lines and any(_TOMEKEEPER_HEAD.match(low) for _r, low in lines):
        bullets = [low.lstrip("•").strip() for r, low in lines if r.strip().startswith("•")]
        if all(b in _TOMEKEEPER_BULLETS for b in bullets):
            out["tomekeeper"] = True
    for _raw, low in lines:
        out.update(_life_traits(card, low, spell))
        out.update(_gy_traits(low, spell))
        out.update(_e_traits(low, spell))
        out.update(_f_traits(card, low, spell))
        out.update(_g_traits(low, spell))
        out.update(_h_traits(low.lstrip("•").strip() if low.startswith("•") else low, spell))
        out.update(_i_traits(low.lstrip("•").strip() if low.startswith("•") else low, spell))
        out.update(_j_traits(low, spell))
        m = re.match(r"^add ((?:\{[wubrgc]\}){2,})\.$", low)
        if m and spell:  # Ritual (Seething Song); ein Modus "Add ..." gehoert nur zum Modus (Konstrari Charm)
            out["ritual_mana"] = _units(m.group(1))
        trigger = bool(re.match(r"^(when|whenever|at the beginning)\b", low))
        if not spell:
            m = res["etb_drain"].match(low)
            if m:  # Lebensverlust ist kein Schaden (120.3 gegen 119.3)
                out["opp_loss"], out["etb_life"] = int(m.group(1)), int(m.group(2))
            m = res["attack_life"].match(low)
            if m:
                out["attack_life"] = (int(m.group(1) or 0), int(m.group(2)))
            m = res["etb_each_lose"].match(low)
            if m:
                out["draws"] = base.draws or 1
                out["opp_loss"], out["life_loss"] = int(m.group(1)), int(m.group(1))
            if res["etb_rummage"].match(low):
                out["etb_rummage"] = True
            if res["enter_attack_loot"].match(low):
                out["loot"], out["attack_loot"] = 1, True
            m = res["combat_draw_loss"].match(low)
            if m:
                out["combat_draw"], out["combat_draw_loss"] = _count(m.group(1)), int(m.group(2))
            if res["etb_tap_stun"].match(low):
                out["etb_tap_opp"] = 2
        m = res["loot_n"].match(low)
        if m and m.group(1) == m.group(2) and (spell or low.startswith("when")):
            out["loot"] = _count({"two": "2", "three": "3"}[m.group(1)])
        if not spell or trigger:
            continue
        out.update(_spell_traits(low, base))
        m = res["you_draw_life"].search(low)
        if m:
            out["draws"] = base.draws + _count(m.group(1))
            out["spell_life"] = base.spell_life + int(m.group(2))
        if res["tap_own_stun"].match(low):
            out["tap_spell"] = (1, 0, 0)
        elif res["tap_x_stun"].match(low):
            out["tap_spell"] = (0, 0, 2)
        elif res["tap_or_untap"].match(low) or res["tap_up_to"].search(low):
            out["tap_spell"] = (0, 0, 0)
            if res["tap_or_untap"].match(low):
                out["untap_option"] = True
        if res["counter_creature"].match(low):
            out["counter"] = ("creature", (), 0)
        m = res["kw_choice"].search(low)
        if m and m.group(1) in GRANTABLE and m.group(2) in GRANTABLE:
            out["kw_choice"] = (m.group(1), m.group(2))
        m = res["discard_cost"].match(low)
        if m:
            out["discard_cost"] = _count(m.group(1))
        m = res["draw_treasure"].match(low)
        if m:
            out["draws"], out["treasure"] = _count(m.group(1)), base.treasure + 1
    return out
