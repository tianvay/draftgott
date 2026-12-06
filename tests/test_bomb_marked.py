"""Im Spiel: Bomben (eigene Bewertung Matchwinner) sind in der Liste der Bibliothek farbig markiert wie das Removal
(Nutzer 06.12.2026): game_view liefert je Karte "bomb", das Seitenfenster zeigt die Zeile im Stil "bomb" mit ♛,
die Seite faerbt die Zeile (tr.bomb) und haengt ♛ an. Removal ohne Bombe bleibt wie bisher."""
import unittest

from components import drafthelper
from components import gamestate as gs
from components import overlay
from components.i18n_en.drafthelper_page3 import PAGE as TABLE
from tests.i18n_check import english
from tests.test_gamestate import PLAY, START, feed, info


def view(ratings=None):
    return gs.game_view(feed(gs.GameState(), *START, PLAY), info(), ratings)


def card(v, name):
    return next(c for c in v["cards"] if c["name"] == name)


def row(v, name):
    return next(r for r in overlay.game_rows(v) if name in r[0] and "×" in r[0])


class ViewTests(unittest.TestCase):
    def test_cards_carry_bomb_flag(self):
        v = view({"Test Bear": "matchwinner", "Test Spell": "mustplay"})
        self.assertIs(card(v, "Test Bear")["bomb"], True)
        self.assertIs(card(v, "Test Spell")["bomb"], False)
        self.assertIs(card(v, "Plains")["bomb"], False)

    def test_without_ratings_no_bomb(self):
        self.assertFalse(any(c["bomb"] for c in view()["cards"]))

    def test_order_unchanged(self):
        self.assertEqual([c["name"] for c in view({"Test Spell": "matchwinner"})["cards"]],
                         [c["name"] for c in view()["cards"]])


class OverlayTests(unittest.TestCase):
    def test_bomb_row_has_its_own_style(self):
        v = view({"Test Bear": "matchwinner"})
        text, tag = row(v, "Test Bear")
        self.assertEqual(tag, "bomb")
        self.assertIn("Test Bear ♛", text)
        self.assertIn("bomb", overlay.COLORS)
        self.assertNotEqual(overlay.COLORS["bomb"], overlay.COLORS["arch"])

    def test_removal_and_other_cards_as_before(self):
        v = view({"Test Bear": "matchwinner"})
        self.assertEqual(row(v, "Test Bolt")[1], "arch")
        self.assertEqual(row(v, "Test Spell")[1], "plain")
        self.assertNotIn("♛", row(v, "Test Bolt")[0])
        self.assertEqual(overlay.game_rows(view()), overlay.game_rows(view({"Test Bear": "playable"})))

    def test_bomb_that_is_removal_keeps_points(self):
        text, tag = row(view({"Test Bolt": "matchwinner"}), "Test Bolt")
        self.assertEqual(tag, "bomb")
        self.assertRegex(text, r"♛.*R\d")

    def test_old_view_without_flag(self):
        v = view()
        for c in v["cards"]:
            del c["bomb"]
        self.assertEqual(row(v, "Test Bear")[1], "plain")


class PageTests(unittest.TestCase):
    def test_page_colors_bomb_rows(self):
        page = drafthelper.PAGE
        self.assertIn("#lgame tr.bomb td{", page)
        self.assertIn('c.bomb?"bomb"', page)
        self.assertIn('r.key==="bomb"?"bomb"', page)
        self.assertIn('el("span","btag","♛")', page)
        self.assertIn(".btag{", page)

    def test_title_in_english(self):
        self.assertIn('"Bombe: ♛ Matchwinner"', drafthelper.PAGE)
        with english():
            self.assertIn('"Bomb: ♛ Matchwinner"', drafthelper.render_page())
        self.assertIn('"Bombe: ♛ Matchwinner"', TABLE)


if __name__ == "__main__":
    unittest.main()
