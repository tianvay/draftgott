"""Stardates (SDS, Bonusblatt in TRK-Boostern), Paket D (Nutzer 2026-11-28): aktivierbare Faehigkeiten und Ausloeser -
Kenrith, the Returned King, Loot, Exuberant Explorer, Captain Sisay, Sisay, Weatherlight Captain, Drivnod, Carnage
Dominus, Prosper, Tome-Bound, Stella Lee, Wild Card. Nur Kampfmodell. Kartentexte aus SDS (Scryfall)."""
import unittest

from components import battle as bt
from components.cards import card_info
from components.coverage import analyze_card
from components.mana import cost_alternatives
from tests.fixtures_walkers import CARDS as W, _card

DASH = "—"
PLAINS = W["Plains"]
FOREST = card_info(_card("Forest", f"Basic Land {DASH} Forest", text="({T}: Add {G}.)", produced=["G"]))[0]

RAW = {
    "kenrith": _card("Kenrith, the Returned King", f"Legendary Creature {DASH} Human Noble", "{4}{W}", 5, "W",
                     "{R}: All creatures gain trample and haste until end of turn.\n{1}{G}: Put a +1/+1 counter on "
                     "target creature.\n{2}{W}: Target player gains 5 life.\n{3}{U}: Target player draws a card.\n"
                     "{4}{B}: Put target creature card from a graveyard onto the battlefield under its owner's control.",
                     [], "5", "5"),
    "loot": _card("Loot, Exuberant Explorer", f"Legendary Creature {DASH} Beast Noble", "{2}{G}", 3, "G",
                  "You may play an additional land on each of your turns.\n{4}{G}{G}, {T}: Look at the top six cards "
                  "of your library. You may reveal a creature card with mana value less than or equal to the number of "
                  "lands you control from among them and put it onto the battlefield. Put the rest on the bottom in a "
                  "random order.", [], "1", "4"),
    "captain": _card("Captain Sisay", f"Legendary Creature {DASH} Human Soldier", "{2}{G}{W}", 4, "GW",
                     "{T}: Search your library for a legendary card, reveal that card, put it into your hand, then "
                     "shuffle.", [], "2", "2"),
    "sisay": _card("Sisay, Weatherlight Captain", f"Legendary Creature {DASH} Human Soldier", "{2}{W}", 3, "W",
                   "Sisay gets +1/+1 for each color among other legendary permanents you control.\n{W}{U}{B}{R}{G}: "
                   "Search your library for a legendary permanent card with mana value less than Sisay's power, put "
                   "that card onto the battlefield, then shuffle.", [], "2", "2"),
    "drivnod": _card("Drivnod, Carnage Dominus", f"Legendary Creature {DASH} Phyrexian Horror", "{3}{B}{B}", 5, "B",
                     "If a creature dying causes a triggered ability of a permanent you control to trigger, that "
                     "ability triggers an additional time.\n{B/P}{B/P}, Exile three creature cards from your graveyard: "
                     "Put an indestructible counter on Drivnod. ({B/P} can be paid with either {B} or 2 life.)", [],
                     "8", "3"),
    "prosper": _card("Prosper, Tome-Bound", f"Legendary Creature {DASH} Tiefling Warlock", "{2}{B}{R}", 4, "BR",
                     f"Deathtouch\nMystic Arcanum {DASH} At the beginning of your end step, exile the top card of your "
                     f"library. Until the end of your next turn, you may play that card.\nPact Boon {DASH} Whenever "
                     "you play a card from exile, create a Treasure token.", ["Treasure", "Deathtouch"], "1", "4"),
    "stella": _card("Stella Lee, Wild Card", f"Legendary Creature {DASH} Human Rogue", "{1}{U}{R}", 3, "RU",
                    "Whenever you cast your second spell each turn, exile the top card of your library. Until the end "
                    "of your next turn, you may play that card.\n{T}: Copy target instant or sorcery spell you "
                    "control. You may choose new targets for the copy. Activate only if you've cast three or more "
                    "spells this turn.", [], "2", "4"),
}
C = {k: card_info(v)[0] for k, v in RAW.items()}


def make(name, cost, cmc, text="", power=None, toughness=None, type_line=f"Creature {DASH} Test", colors="G"):
    return card_info(_card(name, type_line, cost, cmc, colors, text, [], power, toughness))[0]


BEAR = make("Bear", "{1}{G}", 2, "", "2", "2")
OGRE = make("Ogre", "{2}{R}", 3, "", "3", "3", colors="R")
ZOMBIE = make("Zombie", "{1}{B}", 2, "", "2", "2", colors="B")
BIG = make("Big Beast", "{4}{G}", 5, "", "5", "5")
HERO = make("Hero", "{2}{W}", 3, "", "3", "3", f"Legendary Creature {DASH} Human", "W")
SAGE = make("Sage", "{U}{B}", 2, "", "1", "1", f"Legendary Creature {DASH} Human", "UB")
ELF = make("Elf Lord", "{1}{G}", 2, "", "2", "2", f"Legendary Creature {DASH} Elf", "G")
GIANT = make("Giant King", "{3}{G}", 4, "", "4", "4", f"Legendary Creature {DASH} Giant", "G")
DIER = make("Dier", "{1}{B}", 2, "When this creature dies, draw a card.", "2", "2", colors="B")
MARTYR = make("Martyr", "{W}", 1, "When this creature dies, you gain 2 life.", "1", "1", colors="W")
TWIN = make("Twin Spell", "{W}{U}", 2, "Draw a card.", type_line="Sorcery", colors="WU")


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


def end_of_their_turn(me, opp, step=4):
    bt.lasting_abilities(me, opp, step, entry(), own_turn=False, mode="rest")


class ParseTests(unittest.TestCase):
    def test_kenrith(self):
        abs_ = C["kenrith"].abilities
        self.assertEqual([ab[4] for ab in abs_], [(("grant", ("trample", "haste"), "every"),),
                                                  (("counter", 1, "target"),), (("life", 5),), (("draw", 1),),
                                                  (("reanimate_gy",),)])
        self.assertEqual(abs_[0][0], cost_alternatives("{R}"))
        self.assertEqual(abs_[4][0], cost_alternatives("{4}{B}"))

    def test_loot_and_sisays(self):
        self.assertEqual(C["loot"].extra_land, 1)
        self.assertEqual([(ab[2], ab[4]) for ab in C["loot"].abilities], [(True, (("dig_creature", 6),))])
        self.assertEqual([(ab[2], ab[4]) for ab in C["captain"].abilities], [(True, (("tutor_hand", "legendary"),))])
        self.assertTrue(C["sisay"].legend_colors_pt)
        self.assertEqual([(ab[0], ab[4]) for ab in C["sisay"].abilities],
                         [(cost_alternatives("{W}{U}{B}{R}{G}"), (("tutor_bf", "legendary_lt_power"),))])

    def test_drivnod_prosper_stella(self):
        self.assertTrue(C["drivnod"].death_double)
        self.assertEqual(C["drivnod"].gy_indestructible, ("B", 2, 3))
        self.assertEqual((C["prosper"].end_impulse, C["prosper"].exile_play_treasure, C["prosper"].kw),
                         (1, True, ("deathtouch",)))
        self.assertEqual((C["stella"].second_spell_impulse, C["stella"].stella_copy), (1, True))

    def test_coverage(self):
        for key, raw in RAW.items():
            self.assertEqual([l for _c, _m, l in analyze_card(raw)], [], key)


class KenrithTests(unittest.TestCase):
    def test_haste_for_new_creature(self):
        me, opp = pair()
        me.turn_start = 3
        put(me, C["kenrith"])
        ogre = put(me, OGRE, 3)
        me.open = [("R",)]
        bt.pre_attack_abilities(me, opp, 3, entry())
        self.assertTrue(ogre.has("haste") and ogre.has("trample"))
        self.assertTrue(bt.can_attack(ogre, 3))
        self.assertEqual(me.open, [])

    def test_no_red_without_gain(self):
        me, opp = pair()
        me.turn_start = 3
        put(me, C["kenrith"])
        me.open = [("R",)]
        bt.pre_attack_abilities(me, opp, 3, entry())
        self.assertEqual(me.open, [("R",)])

    def test_draw_and_life_at_end_of_their_turn(self):
        me, opp = pair()
        put(me, C["kenrith"])
        me.open = [("U",)] * 4
        end_of_their_turn(me, opp)
        self.assertEqual((len(me.hand), me.open), (1, []))
        me.open = [("W",)] * 3
        end_of_their_turn(me, opp)
        self.assertEqual((me.life, me.open), (25, []))

    def test_no_draw_in_own_turn(self):
        me, opp = pair()
        me.turn_start = 3
        put(me, C["kenrith"])
        me.open = [("U",)] * 4
        bt.lasting_abilities(me, opp, 3, entry(), own_turn=True, mode="free")
        self.assertEqual((len(me.hand), len(me.open)), (0, 4))

    def test_reanimate_own_creature_only(self):
        me, opp = pair()
        put(me, C["kenrith"])
        opp.graveyard = [BIG]
        me.open = [("B",)] * 5
        end_of_their_turn(me, opp)
        self.assertEqual((len(me.open), opp.graveyard), (5, [BIG]))  # kaeme unter die Kontrolle des Besitzers
        me.graveyard = [ZOMBIE, OGRE]
        end_of_their_turn(me, opp)
        self.assertEqual(me.graveyard, [ZOMBIE])
        self.assertIn(OGRE, [c.card for c in me.creatures])


class LootTests(unittest.TestCase):
    def setUp(self):
        self.me, self.opp = pair()
        self.me.turn_start = 3
        self.loot = put(self.me, C["loot"])
        self.me.open = [("G",)] * 6
        self.me.library = [PLAINS, BIG, BEAR, PLAINS, PLAINS, PLAINS, OGRE]

    def test_puts_biggest_allowed_creature(self):
        self.me.lands = [FOREST] * 6
        end_of_their_turn(self.me, self.opp)
        self.assertIn(BIG, [c.card for c in self.me.creatures])
        self.assertEqual((len(self.me.library), self.me.library[0]), (6, OGRE))  # Rest unter die Bibliothek
        self.assertTrue(self.loot.tapped)

    def test_mana_value_limited_by_lands(self):
        self.me.lands = [FOREST] * 4
        end_of_their_turn(self.me, self.opp)
        cards = [c.card for c in self.me.creatures]
        self.assertIn(BEAR, cards)
        self.assertNotIn(BIG, cards)


class SisayTests(unittest.TestCase):
    def test_captain_tutors_legendary_at_end_of_their_turn(self):
        me, opp = pair()
        me.turn_start = 3
        cap = put(me, C["captain"])
        me.library = [PLAINS, PLAINS, HERO, PLAINS]
        bt.lasting_abilities(me, opp, 3, entry(), own_turn=True, mode="free")
        self.assertEqual(me.hand, [])
        end_of_their_turn(me, opp)
        self.assertEqual((me.hand, cap.tapped), ([HERO], True))
        self.assertNotIn(HERO, me.library)

    def test_captain_needs_legendary_in_library(self):
        me, opp = pair()
        me.turn_start = 3
        cap = put(me, C["captain"])
        end_of_their_turn(me, opp)
        self.assertFalse(cap.tapped)

    def test_power_per_legendary_color(self):
        me, _opp = pair()
        sisay = put(me, C["sisay"])
        self.assertEqual((sisay.power, sisay.toughness), (2, 2))
        put(me, HERO)
        put(me, SAGE)
        put(me, OGRE)  # nicht legendaer
        self.assertEqual((sisay.power, sisay.toughness), (5, 5))  # Weiss, Blau, Schwarz

    def test_weatherlight_tutor_to_battlefield(self):
        me, opp = pair()
        put(me, C["sisay"])
        put(me, HERO)  # Sisay hat Power 3
        me.library = [GIANT, PLAINS, ELF]
        me.open = [("W",), ("U",), ("B",), ("R",), ("G",)]
        end_of_their_turn(me, opp)
        self.assertIn(ELF, [c.card for c in me.creatures])  # Manawert 2 < 3; Giant King (4) nicht
        self.assertIn(GIANT, me.library)
        self.assertEqual(me.open, [])


class DrivnodTests(unittest.TestCase):
    def test_death_trigger_twice(self):
        me, opp = pair()
        put(me, C["drivnod"])
        put(me, DIER).dead = True
        put(me, MARTYR).dead = True
        bt.bury((me, opp), entry())
        self.assertEqual((len(me.hand), me.life), (2, 24))

    def test_dies_at_the_same_time(self):
        me, opp = pair()
        put(me, C["drivnod"]).dead = True
        put(me, DIER).dead = True
        bt.bury((me, opp), entry())
        self.assertEqual(len(me.hand), 2)

    def test_opponents_drivnod_does_not_count(self):
        me, opp = pair()
        put(opp, C["drivnod"])
        put(me, DIER).dead = True
        bt.bury((me, opp), entry())
        self.assertEqual(len(me.hand), 1)

    def test_indestructible_counter_with_black_mana(self):
        me, _opp = pair()
        drivnod = put(me, C["drivnod"])
        me.graveyard = [BEAR, TWIN, OGRE, ZOMBIE, BIG]
        me.open = [("B",), ("B",)]
        bt.drivnod_counter(me, entry())
        self.assertTrue(drivnod.has("indestructible"))
        self.assertEqual((me.graveyard, me.open, me.life), ([TWIN, BIG], [], 20))  # die schwaechsten exiliert
        bt.drivnod_counter(me, entry())  # eine Marke reicht
        self.assertEqual(me.graveyard, [TWIN, BIG])

    def test_life_instead_of_mana(self):
        me, _opp = pair()
        drivnod = put(me, C["drivnod"])
        me.graveyard = [BEAR, OGRE, ZOMBIE]
        me.open = [("B",)]
        bt.drivnod_counter(me, entry())
        self.assertTrue(drivnod.has("indestructible"))
        self.assertEqual((me.open, me.life), ([], 18))

    def test_no_life_when_low(self):
        me, _opp = pair()
        drivnod = put(me, C["drivnod"])
        me.graveyard = [BEAR, OGRE, ZOMBIE]
        me.life = 12
        bt.drivnod_counter(me, entry())
        self.assertFalse(drivnod.has("indestructible"))
        self.assertEqual(len(me.graveyard), 3)

    def test_needs_three_creature_cards(self):
        me, _opp = pair()
        drivnod = put(me, C["drivnod"])
        me.graveyard = [BEAR, OGRE, TWIN]
        me.open = [("B",), ("B",)]
        bt.drivnod_counter(me, entry())
        self.assertFalse(drivnod.has("indestructible"))


class ProsperTests(unittest.TestCase):
    def test_end_step_exile_playable_next_turn(self):
        me, opp = pair()
        put(me, C["prosper"])
        me.library = [OGRE, PLAINS]
        bt.end_step_triggers(me, opp, entry())
        self.assertEqual(me.impulse, [(OGRE, me.own_turns + 1)])
        self.assertEqual(me.library, [PLAINS])
        bt.expire_impulse(me)  # Ende dieses Zugs: bleibt spielbar
        self.assertEqual(len(me.impulse), 1)

    def test_treasure_when_playing_from_exile(self):
        me, _opp = pair()
        put(me, C["prosper"])
        me.impulse = [(OGRE, 9)]
        bt._take_impulse(me, OGRE, entry())
        self.assertEqual((me.impulse, me.treasures), ([], 1))

    def test_no_treasure_without_prosper(self):
        me, _opp = pair()
        me.impulse = [(OGRE, 9)]
        bt._take_impulse(me, OGRE, entry())
        self.assertEqual(me.treasures, 0)


class StellaTests(unittest.TestCase):
    def test_second_spell_exiles_top_card(self):
        me, _opp = pair()
        me.turn_start = 3
        put(me, C["stella"])
        me.library = [OGRE] + [PLAINS] * 10
        bt.on_cast(me, TWIN, 3, entry())
        self.assertEqual(me.impulse, [])
        bt.on_cast(me, TWIN, 3, entry())
        self.assertEqual(me.impulse, [(OGRE, me.own_turns + 1)])
        bt.on_cast(me, TWIN, 3, entry())  # nur der zweite Zauber
        self.assertEqual(len(me.impulse), 1)

    def test_copies_third_spell(self):
        me, _opp = pair()
        me.turn_start = 3
        stella = put(me, C["stella"])
        bt.on_cast(me, TWIN, 3, entry())
        bt.on_cast(me, TWIN, 3, entry())
        self.assertFalse(stella.tapped)
        bt.on_cast(me, TWIN, 3, entry())
        self.assertTrue(stella.tapped)
        self.assertEqual(me.sos_copy_pending, (TWIN, 1))

    def test_not_triggered_by_casting_herself(self):
        me, _opp = pair()
        me.turn_start = 3
        bt.on_cast(me, TWIN, 3, entry())
        put(me, C["stella"], 3)
        bt.on_cast(me, C["stella"], 3, entry())
        self.assertEqual(me.impulse, [])


if __name__ == "__main__":
    unittest.main()
