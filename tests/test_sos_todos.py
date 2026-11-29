"""SOS-Todos (Nutzer 2026-11-29): Seething Song (Ritual als Prepared-Kopie von Blazing Firesinger), Sundering Archaic
({2}: Karte aus dem Friedhof des Gegners unter seine Bibliothek), Shattered Acolyte ({1} fuers Opfern), die Laender
(Tri-Laender mit Surveil, Skycoach Waypoint, Terramorphic Expanse, Great Hall of the Biblioplex); Petrified Hamlet und
die Kreatur-Faehigkeit der Great Hall bewusst nicht modelliert. Kartentexte aus SOS (Scryfall)."""
import unittest

from components import battle as bt
from components.cards import card_info
from components.coverage import analyze_card
from components.mana import cost_alternatives
from tests.fixtures_walkers import CARDS as W, _card
from tests.test_battle_b1 import TRAP

DASH = "—"
PLAINS = W["Plains"]
ISLAND = W["Island"]
MOUNTAIN = card_info(_card("Mountain", f"Basic Land {DASH} Mountain", text="({T}: Add {R}.)", produced=["R"]))[0]


def prepare(front, spell, keywords=("Prepared",)):
    return {"name": front["name"] + " // " + spell["name"], "layout": "prepare", "type_line": front["type_line"],
            "mana_cost": front["mana_cost"], "cmc": front["cmc"], "colors": front["colors"],
            "keywords": list(keywords), "card_faces": [front, spell]}


RAW = {
    "firesinger": prepare(_card("Blazing Firesinger", f"Creature {DASH} Dwarf Bard", "{2}{R}", 3, "R",
                                "This creature enters prepared. (While it's prepared, you may cast a copy of its "
                                "spell. Doing so unprepares it.)", [], "2", "3"),
                          _card("Seething Song", "Instant", "{2}{R}", 3, "R", "Add {R}{R}{R}{R}{R}.")),
    "sundering": _card("Sundering Archaic", f"Creature {DASH} Avatar", "{6}", 6, "",
                       f"Converge {DASH} When this creature enters, exile target nonland permanent an opponent "
                       "controls with mana value less than or equal to the number of colors of mana spent to cast this "
                       "creature.\n{2}: Put target card from a graveyard on the bottom of its owner's library.",
                       ["Converge"], "3", "3"),
    "acolyte": _card("Shattered Acolyte", f"Creature {DASH} Dwarf Warlock", "{1}{W}", 2, "W",
                     "Lifelink\n{1}, Sacrifice this creature: Destroy target artifact or enchantment.", ["Lifelink"],
                     "2", "2"),
    "fields": _card("Fields of Strife", "Land", text="This land enters tapped.\n{T}: Add {R} or {W}.\n{2}{R}{W}, {T}: "
                    "Surveil 1. (Look at the top card of your library. You may put it into your graveyard.)",
                    keywords=["Surveil"], produced=["R", "W"]),
    "skycoach": _card("Skycoach Waypoint", "Land", text="{T}: Add {C}.\n{3}, {T}: Target creature becomes prepared. "
                      "(Only creatures with prepare spells can become prepared.)", keywords=["Prepared"],
                      produced=["C"]),
    "expanse": _card("Terramorphic Expanse", "Land", text="{T}, Sacrifice this land: Search your library for a basic "
                     "land card, put it onto the battlefield tapped, then shuffle."),
    "hall": _card("Great Hall of the Biblioplex", "Land", text="{T}: Add {C}.\n{T}, Pay 1 life: Add one mana of any "
                  "color. Spend this mana only to cast an instant or sorcery spell.\n{5}: If this land isn't a "
                  "creature, it becomes a 2/4 Wizard creature with \"Whenever you cast an instant or sorcery spell, "
                  "this creature gets +1/+0 until end of turn.\" It's still a land.",
                  produced=["B", "C", "G", "R", "U", "W"]),
    "hamlet": _card("Petrified Hamlet", "Land", text="When this land enters, choose a land card name.\nActivated "
                    "abilities of sources with the chosen name can't be activated unless they're mana abilities.\n"
                    "Lands with the chosen name have \"{T}: Add {C}.\"\n{T}: Add {C}.", produced=["C"]),
}
C = {k: card_info(v)[0] for k, v in RAW.items()}
SONG = C["firesinger"].prepared[1]


def make(name, cost, cmc, text="", power=None, toughness=None, type_line=f"Creature {DASH} Test", colors="G"):
    return card_info(_card(name, type_line, cost, cmc, colors, text, [], power, toughness))[0]


BEAR = make("Bear", "{1}{G}", 2, "", "2", "2")
OGRE = make("Ogre", "{2}{R}", 3, "", "3", "3", colors="R")
DRAGON = make("Dragon", "{5}{R}", 6, "Flying", "5", "5", colors="R")
OLD = make("Old Spell", "{1}{R}", 2, "Draw a card.\nFlashback {3}{R}", type_line="Sorcery", colors="R")
BOLT = make("Twin Bolt", "{U}{R}", 2, "Draw two cards.", type_line="Instant", colors="UR")
TWINS = make("Twins", "{U}{R}", 2, "", "2", "2", colors="UR")
STUDENT = card_info(prepare(_card("Student", f"Creature {DASH} Human", "{1}{U}", 2, "U", "This creature enters prepared.", [], "1",
                                  "1"),
                            _card("Study", "Sorcery", "{1}{U}", 2, "U", "Draw a card.")))[0]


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
        self.assertEqual(SONG.ritual_mana, (("R",),) * 5)
        self.assertEqual(SONG.add_mana, ())
        self.assertEqual(C["sundering"].gy_hate_bottom, cost_alternatives("{2}"))
        self.assertEqual(C["acolyte"].sac_perm_cost, cost_alternatives("{1}"))
        self.assertEqual(C["fields"].land_surveil, cost_alternatives("{2}{R}{W}"))
        self.assertEqual(C["skycoach"].prepare_land, cost_alternatives("{3}"))
        self.assertTrue(C["expanse"].fetch_basic)
        self.assertEqual((C["hall"].land_colors, C["hall"].hall_instsorc), (("C",), True))  # frei nur {C}

    def test_coverage(self):
        for key, raw in RAW.items():
            self.assertEqual([l for _c, _m, l in analyze_card(raw)], [], key)


class SeethingSongTests(unittest.TestCase):
    def test_not_a_normal_copy(self):
        me, _opp = pair()
        put(me, C["firesinger"])
        self.assertEqual(bt.copies(me), [])  # nur als Ritual, nie "einfach so" (auch nicht am Zugende)

    def test_ritual_enables_bigger_spell(self):
        me, _opp = pair()
        singer = put(me, C["firesinger"])
        pool = bt.ritual_mana(me, [DRAGON], [("R",)] * 4, False, 3, entry())
        self.assertEqual(sorted(pool), [("R",)] * 6)
        self.assertFalse(singer.prepared)

    def test_no_ritual_without_gain(self):
        me, _opp = pair()
        singer = put(me, C["firesinger"])
        pool = bt.ritual_mana(me, [OGRE], [("R",)] * 4, False, 3, entry())
        self.assertEqual(pool, [("R",)] * 4)
        self.assertTrue(singer.prepared)

    def test_in_turn(self):
        me, opp = pair()
        put(me, C["firesinger"])
        me.lands, me.hand = [MOUNTAIN] * 4, [DRAGON]
        bt.take_turn(me, opp, 5, 3, skip_draw=True)
        self.assertIn(DRAGON, [c.card for c in me.creatures])


class SunderingTests(unittest.TestCase):
    def test_tucks_useful_card_of_opponent(self):
        me, opp = pair()
        put(me, C["sundering"])
        opp.graveyard = [BEAR, OLD]
        me.graveyard = [OLD]
        me.open = [("C",)] * 2
        bt.gy_bottom_abilities(me, opp, entry())
        self.assertEqual((opp.graveyard, opp.library[-1], me.graveyard, me.open), ([BEAR], OLD, [OLD], []))

    def test_keeps_mana_without_target(self):
        me, opp = pair()
        put(me, C["sundering"])
        opp.graveyard = [BEAR]
        me.open = [("C",)] * 2
        bt.gy_bottom_abilities(me, opp, entry())
        self.assertEqual((opp.graveyard, len(me.open)), ([BEAR], 2))


class AcolyteTests(unittest.TestCase):
    def test_needs_one_mana(self):
        me, opp = pair()
        put(me, BEAR)
        bt._resolve(opp, me, TRAP, 3, entry())  # Bear unter TRAP im Exil
        put(me, C["acolyte"])
        names = lambda: [getattr(x, "name", x) for x in opp.perms]
        self.assertIn(TRAP.name, names())
        me.open = []
        bt.perm_abilities(me, opp, 5, entry())
        self.assertIn(TRAP.name, names())
        me.open = [("W",)]
        bt.perm_abilities(me, opp, 5, entry())
        self.assertNotIn(TRAP.name, names())
        self.assertEqual(me.open, [])


class LandTests(unittest.TestCase):
    def test_tri_land_surveil_at_end_of_their_turn(self):
        me, opp = pair()
        me.lands = [C["fields"]]
        me.open = [("R", "W"), ("R",), ("W",), ("C",), ("C",)]
        bt.land_surveils(me, entry())
        self.assertEqual(me.open, [])
        self.assertTrue(me.surveilled)

    def test_tri_land_needs_other_mana(self):
        me, opp = pair()
        me.lands = [C["fields"]]
        me.open = [("R", "W"), ("R",), ("W",), ("C",)]
        bt.land_surveils(me, entry())
        self.assertEqual(len(me.open), 4)

    def test_skycoach_prepares(self):
        me, _opp = pair()
        student = put(me, STUDENT)
        student.prepared = False
        me.lands = [C["skycoach"]]
        me.open = [("C",)] * 4
        bt.prepare_abilities(me, 3, entry())
        self.assertTrue(student.prepared)
        self.assertEqual(me.open, [])

    def test_expanse_fetches_needed_basic(self):
        me, opp = pair()
        me.lands = [PLAINS, C["expanse"]]
        me.hand = [OGRE]
        me.library = [PLAINS] * 5 + [MOUNTAIN] + [PLAINS] * 5
        extra = bt.on_land(me, opp, C["expanse"], 3, entry())
        self.assertEqual(extra, [])  # getappt
        self.assertEqual(me.lands, [PLAINS, MOUNTAIN])
        self.assertEqual((me.graveyard, MOUNTAIN in me.library, len(me.library)), ([C["expanse"]], False, 10))

    def test_great_hall_colors_only_for_instants(self):
        me, _opp = pair()
        me.lands = [C["hall"], ISLAND]
        pool = bt.hall_mana(me, [BOLT], [("C",), ("U",)], False, entry())
        self.assertEqual(sorted(pool), sorted([bt.ANY_COLOR, ("U",)]))
        self.assertEqual(me.life, 19)
        me.life = 20
        pool = bt.hall_mana(me, [TWINS], [("C",), ("U",)], False, entry())
        self.assertEqual((pool, me.life), ([("C",), ("U",)], 20))


if __name__ == "__main__":
    unittest.main()
