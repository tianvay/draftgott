"""Stardates (SDS, Bonusblatt in TRK-Boostern), Paket E (Nutzer 2026-11-29): Riku of Many Paths, Isshin, Two Heavens
as One, Flare of Fortitude, Empress Galina, Thada Adel, Acquisitor, Bruvac the Grandiloquent; Sen Triplets und Arcum
Dagsson bewusst nicht modelliert (ON_PURPOSE). Nur Kampfmodell. Kartentexte aus SDS (Scryfall)."""
import unittest

from components import battle as bt
from components.cards import card_info
from components.coverage import analyze_card
from components.mana import cost_alternatives
from tests.fixtures_walkers import CARDS as W, _card

DASH = "—"
PLAINS = W["Plains"]
ISLAND = W["Island"]

RAW = {
    "riku": _card("Riku of Many Paths", f"Legendary Creature {DASH} Human Wizard", "{G}{U}{R}", 3, "GUR",
                  "Whenever you cast a modal spell, choose up to X, where X is the number of times you chose a mode "
                  f"for that spell {DASH}\n• Exile the top card of your library. Until the end of your next turn, you "
                  "may play it.\n• Put a +1/+1 counter on Riku. It gains trample until end of turn.\n• Create a 1/1 "
                  "blue Bird creature token with flying.", [], "3", "3"),
    "isshin": _card("Isshin, Two Heavens as One", f"Legendary Creature {DASH} Human Samurai", "{R}{W}{B}", 3, "RWB",
                    "If a creature attacking causes a triggered ability of a permanent you control to trigger, that "
                    "ability triggers an additional time.", [], "3", "4"),
    "flare": _card("Flare of Fortitude", "Instant", "{2}{W}{W}", 4, "W",
                   "You may sacrifice a nontoken white creature rather than pay this spell's mana cost.\nUntil end of "
                   "turn, your life total can't change, and permanents you control gain hexproof and indestructible."),
    "galina": _card("Empress Galina", f"Legendary Creature {DASH} Merfolk Noble", "{3}{U}{U}", 5, "U",
                    "{U}{U}, {T}: Gain control of target legendary permanent. (This effect lasts indefinitely.)", [],
                    "1", "3"),
    "thada": _card("Thada Adel, Acquisitor", f"Legendary Creature {DASH} Merfolk Rogue", "{1}{U}{U}", 3, "U",
                   "Islandwalk (This creature can't be blocked as long as defending player controls an Island.)\n"
                   "Whenever Thada Adel deals combat damage to a player, search that player's library for an artifact "
                   "card and exile it. Then that player shuffles. Until end of turn, you may play that card.",
                   ["Islandwalk"], "2", "2"),
    "bruvac": _card("Bruvac the Grandiloquent", f"Legendary Creature {DASH} Human Advisor", "{2}{U}", 3, "U",
                    "If an opponent would mill one or more cards, they mill twice that many cards instead. (To mill a "
                    "card, a player puts the top card of their library into their graveyard.)", [], "1", "4"),
    "sen": _card("Sen Triplets", f"Legendary Artifact Creature {DASH} Human Wizard", "{2}{W}{U}{B}", 5, "WUB",
                 "At the beginning of your upkeep, choose target opponent. This turn, that player can't cast spells or "
                 "activate abilities and plays with their hand revealed. You may play lands and cast spells from that "
                 "player's hand this turn.", [], "3", "3"),
    "arcum": _card("Arcum Dagsson", f"Legendary Creature {DASH} Human Artificer", "{3}{U}", 4, "U",
                   "{T}: Target artifact creature's controller sacrifices it. That player may search their library for "
                   "a noncreature artifact card, put it onto the battlefield, then shuffle.", [], "2", "2"),
}
C = {k: card_info(v)[0] for k, v in RAW.items()}


def make(name, cost, cmc, text="", power=None, toughness=None, type_line=f"Creature {DASH} Test", colors="G"):
    return card_info(_card(name, type_line, cost, cmc, colors, text, [], power, toughness))[0]


BEAR = make("Bear", "{1}{G}", 2, "", "2", "2")
OGRE = make("Ogre", "{2}{R}", 3, "", "5", "5", colors="R")
SQUIRE = make("Squire", "{W}", 1, "", "1", "1", colors="W")
KNIGHT = make("Knight", "{2}{W}", 3, "", "3", "3", colors="W")
HERO = make("Hero", "{2}{W}", 3, "", "3", "3", f"Legendary Creature {DASH} Human", "W")
WARD = make("Warded Hero", "{2}{W}", 3, "Hexproof", "3", "3", f"Legendary Creature {DASH} Human", "W")
DRAINER = make("Drainer", "{1}{B}", 2, "Whenever this creature attacks, it deals 1 damage to each opponent and you "
               "gain 1 life.", "2", "2", colors="B")
GOLEM = make("Golem", "{2}", 2, "", "2", "2", f"Artifact Creature {DASH} Golem", "")
ONE = make("Pick One", "{1}{U}", 2, f"Choose one {DASH}\n• Draw a card.\n• You gain 3 life.", type_line="Instant",
           colors="U")
TWO = make("Pick Two", "{1}{U}", 2, f"Choose two {DASH}\n• Draw a card.\n• You gain 3 life.\n• Surveil 2.",
           type_line="Instant", colors="U")
PLAIN = make("Plain Spell", "{1}{U}", 2, "Draw a card.", type_line="Instant", colors="U")


def player(name="Wir"):
    p = bt.Player(name, [PLAINS] * 30, mulligan=False)
    p.hand, p.library = [], [PLAINS] * 20
    return p


def pair():
    me, opp = player(), player("Gegner")
    me.opponent, opp.opponent = opp, me
    return me, opp


def entry():
    return {"face": 0, "events": [], "deaths": [], "main1": [], "main2": [], "land": ""}


def put(p, card, entered=0):
    c = bt.Creature(card, entered)
    c.gy, c.ctl = p.graveyard, p
    p.creatures.append(c)
    return c


class ParseTests(unittest.TestCase):
    def test_fields(self):
        self.assertTrue(C["riku"].riku_modal)
        self.assertTrue(C["isshin"].attack_double)
        self.assertTrue(C["flare"].needs_many and C["flare"].alt_sac_white)
        self.assertFalse(C["flare"].sac_creature_cost)
        self.assertEqual(C["galina"].galina_steal, cost_alternatives("{U}{U}"))
        self.assertEqual((C["thada"].landwalk, C["thada"].thada_steal), ("island", True))
        self.assertTrue(C["bruvac"].opp_mill_double)

    def test_coverage(self):
        for key, raw in RAW.items():
            self.assertEqual([l for _c, _m, l in analyze_card(raw)], [], key)


class RikuTests(unittest.TestCase):
    def test_one_mode_makes_a_bird(self):
        me, _opp = pair()
        put(me, C["riku"])
        bt.on_cast(me, ONE, 3, entry())
        birds = [c for c in me.creatures if c.card.name == "Bird"]
        self.assertEqual(len(birds), 1)
        self.assertTrue(birds[0].has("flying") and birds[0].card.is_token)

    def test_two_modes_bird_and_counter(self):
        me, _opp = pair()
        riku = put(me, C["riku"])
        bt.on_cast(me, TWO, 3, entry())
        self.assertEqual(len([c for c in me.creatures if c.card.name == "Bird"]), 1)
        self.assertEqual(riku.bonus, 1)
        self.assertTrue(riku.has("trample"))
        self.assertEqual(me.impulse, [])

    def test_not_for_plain_spell(self):
        me, _opp = pair()
        riku = put(me, C["riku"])
        bt.on_cast(me, PLAIN, 3, entry())
        self.assertEqual((len(me.creatures), riku.bonus), (1, 0))


class IsshinTests(unittest.TestCase):
    def test_attack_trigger_twice(self):
        me, opp = pair()
        put(me, C["isshin"])
        put(me, DRAINER)
        bt.take_turn(me, opp, 5, 3, skip_draw=True)
        self.assertEqual((opp.life, me.life), (13, 22))  # 5 Kampfschaden und zweimal 1

    def test_opponents_isshin_does_not_count(self):
        me, opp = pair()
        put(opp, C["isshin"]).tapped = True
        put(me, DRAINER)
        bt.take_turn(me, opp, 5, 3, skip_draw=True)
        self.assertEqual((opp.life, me.life), (17, 21))


class FlareTests(unittest.TestCase):
    def attack(self, dfn_mana, dfn_creatures):
        att, dfn = pair()
        dfn.life = 4
        attackers = [put(att, OGRE)]
        for card in dfn_creatures:
            put(dfn, card).tapped = True
        dfn.hand, dfn.open = [C["flare"]], list(dfn_mana)
        bt.respond_to_attack(dfn, att, attackers, entry(), 5)
        return dfn

    def test_paid_with_mana_against_lethal(self):
        dfn = self.attack([("W",)] * 4, [SQUIRE])
        self.assertTrue(bt.prevented(dfn))
        self.assertEqual(dfn.hand, [])
        self.assertTrue(all(not c.dead for c in dfn.creatures))
        self.assertTrue(dfn.creatures[0].has("indestructible") and dfn.creatures[0].has("hexproof"))

    def test_sacrifices_weakest_white_creature_without_mana(self):
        dfn = self.attack([], [KNIGHT, BEAR, SQUIRE])
        self.assertTrue(bt.prevented(dfn))
        self.assertEqual(sorted(c.card.name for c in dfn.creatures), ["Bear", "Knight"])

    def test_not_castable_without_mana_or_white_creature(self):
        dfn = self.attack([], [BEAR])
        self.assertFalse(bt.prevented(dfn))
        self.assertEqual(dfn.hand, [C["flare"]])


class GalinaTests(unittest.TestCase):
    def test_steals_best_legendary_creature(self):
        me, opp = pair()
        me.turn_start = 3
        galina = put(me, C["galina"])
        put(opp, BEAR)
        hero = put(opp, HERO)
        me.open = [("U",), ("U",)]
        bt.galina_steal(me, opp, 4, entry())
        self.assertIn(hero, me.creatures)
        self.assertNotIn(hero, opp.creatures)
        self.assertIs(hero.ctl, me)
        self.assertTrue(galina.tapped)
        self.assertEqual(me.open, [])
        self.assertFalse(bt.can_attack(hero, 4))
        self.assertTrue(bt.can_attack(hero, 5))

    def test_no_target(self):
        me, opp = pair()
        me.turn_start = 3
        galina = put(me, C["galina"])
        put(opp, BEAR)
        put(opp, WARD)  # Hexproof
        me.open = [("U",), ("U",)]
        bt.galina_steal(me, opp, 4, entry())
        self.assertFalse(galina.tapped)
        self.assertEqual(len(me.open), 2)


class ThadaTests(unittest.TestCase):
    def test_islandwalk(self):
        me, opp = pair()
        thada = put(me, C["thada"])
        bear = put(opp, BEAR)
        self.assertTrue(bt.can_block(bear, thada))
        opp.lands = [ISLAND]
        self.assertFalse(bt.can_block(bear, thada))

    def test_steals_artifact_and_casts_it(self):
        me, opp = pair()
        put(me, C["thada"])
        me.lands = [ISLAND] * 3
        opp.library = [PLAINS] * 5 + [GOLEM] + [PLAINS] * 5
        bt.take_turn(me, opp, 5, 3, skip_draw=True)
        self.assertNotIn(GOLEM, opp.library)
        self.assertIn(GOLEM, [c.card for c in me.creatures])


class BruvacTests(unittest.TestCase):
    def test_opponent_mills_twice(self):
        me, opp = pair()
        put(me, C["bruvac"])
        bt._mill(opp, 2)
        self.assertEqual((len(opp.graveyard), len(opp.library)), (4, 16))
        bt._mill(me, 2)  # eigenes Millen nicht
        self.assertEqual(len(me.graveyard), 2)


if __name__ == "__main__":
    unittest.main()
