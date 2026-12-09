"""Draft-Rueckschau (Nutzer 09.12.2026): die gespeicherten Packs eines Drafts als Bildansicht ausserhalb von Obsidian,
"Was haette ich anders picken koennen?" als eigener Menuepunkt im Launcher. Je Pack: Karten nach den Punkten des
Live-Drafts (damals: Archetyp aus den Picks bis dahin; Rueckblick: mit dem Archetyp des fertigen Decks), eigener Pick
und Empfehlung markiert, Abweichungen zaehlen."""
import pathlib
import tempfile
import unittest
from types import SimpleNamespace

from components import draftreview as dr
from components import launcher
from components.cli import parse_args
from tests.i18n_check import english


def sc(name, colors, type_line="Creature — Test", rarity="common"):
    return {"name": name, "colors": colors, "type_line": type_line, "mana_cost": "", "cmc": 2, "rarity": rarity,
            "image_uris": {"normal": f"https://img.example/normal/{name.replace(' ', '_')}.jpg"}}


CARDS = {n: sc(n, c) for n, c in [
    ("Red Bomb", ["R"]), ("Red Filler", ["R"]), ("Blue Good", ["U"]), ("Blue Filler", ["U"]),
    ("White Good", ["W"]), ("Green Thing", ["G"]), ("Red Two", ["R"]), ("Blue Two", ["U"])]}
CARDS["Plains"] = sc("Plains", [], "Basic Land — Plains")
RATINGS = {"Red Bomb": "matchwinner", "Red Filler": "filler", "Blue Good": "mustplay", "Blue Filler": "filler",
           "White Good": "mustplay", "Green Thing": "playable", "Red Two": "playable", "Blue Two": "playable"}
ASSIGN = {"Red Bomb": ["UR"], "Blue Good": ["UR"], "Red Two": ["UR"], "Blue Two": ["UR"], "White Good": ["WU"]}


def rec(packs, picks=None, deck=None, event="PremierDraft_TRK_20261201", started="2026-12-01"):
    picks = picks if picks is not None else [n for p in packs for n in p["picked"]]
    return {"event": event, "set": "TRK", "started": started, "picks": picks, "packs": packs,
            "deck": {"main": deck, "side": {}} if deck else None, "matches": []}


PACKS = [
    {"pick": 1, "cards": ["Red Bomb", "Blue Good", "White Good", "Plains"], "picked": ["White Good"]},
    {"pick": 2, "cards": ["Red Filler", "Blue Filler", "Green Thing"], "picked": ["Green Thing"]},
    {"pick": 3, "cards": ["Red Two", "Blue Two", "Plains", "Red Filler"], "picked": ["Red Two"]},
]


def review(r=None, **kw):
    return dr.review_draft(r or rec(PACKS), CARDS, RATINGS, ASSIGN, {}, **kw)


class Labels(unittest.TestCase):
    def test_new_pack_when_the_pack_grows(self):
        self.assertEqual(dr.pack_labels(PACKS), ["P1p1", "P1p2", "P2p1"])

    def test_empty(self):
        self.assertEqual(dr.pack_labels([]), [])


class Review(unittest.TestCase):
    def test_one_row_per_pack_with_label_and_size(self):
        rows = review()["rows"]
        self.assertEqual([r["label"] for r in rows], ["P1p1", "P1p2", "P2p1"])
        self.assertEqual([r["size"] for r in rows], [4, 3, 4])

    def test_cards_sorted_by_live_points_with_marks(self):
        first = review()["rows"][0]
        names = [c["name"] for c in first["cards"]]
        self.assertEqual(names[0], "Red Bomb")  # Matchwinner vor MustPlay, Standardland ganz hinten
        self.assertEqual(names[-1], "Plains")
        mine = [c["name"] for c in first["cards"] if c["mine"]]
        top = [c["name"] for c in first["cards"] if c["top"]]
        self.assertEqual(mine, ["White Good"])
        self.assertEqual(top, ["Red Bomb"])
        self.assertTrue(first["deviation"])
        self.assertEqual(first["lost"], 2)  # 5 Punkte Empfehlung gegen 3 Punkte eigener Pick

    def test_card_has_image_and_rating(self):
        card = review()["rows"][0]["cards"][0]
        self.assertTrue(card["image"].startswith("https://img.example/"))
        self.assertEqual(card["rating"], "matchwinner")

    def test_same_points_as_top_is_no_deviation(self):
        packs = [{"pick": 1, "cards": ["Blue Good", "White Good"], "picked": ["White Good"]}]
        row = review(rec(packs))["rows"][0]
        self.assertFalse(row["deviation"])  # gleich viele Punkte: kein Fehler, auch wenn die Reihenfolge anders ist
        self.assertEqual(row["lost"], 0)

    def test_earlier_picks_make_the_archetype(self):
        packs = [{"pick": 1, "cards": ["Red Bomb", "Plains"], "picked": ["Red Bomb"]},
                 {"pick": 2, "cards": ["Blue Good", "Red Two"], "picked": ["Blue Good"]},
                 {"pick": 3, "cards": ["Blue Two", "White Good"], "picked": ["Blue Two"]}]
        rows = review(rec(packs))["rows"]
        self.assertIsNone(rows[0]["arch"])
        self.assertEqual(rows[2]["arch"], "UR")  # aus Red Bomb und Blue Good erkannt
        third = {c["name"]: c for c in rows[2]["cards"]}
        self.assertEqual(third["Blue Two"]["level"], "arch")
        self.assertTrue(third["Blue Two"]["top"])

    def test_pick_two_recommends_two(self):
        packs = [{"pick": 1, "cards": ["Red Bomb", "Blue Good", "Red Filler", "Plains"],
                  "picked": ["Red Bomb", "Red Filler"]}]
        row = review(rec(packs, event="PickTwoDraft_TRK_20261110"))["rows"][0]
        self.assertEqual([c["name"] for c in row["cards"] if c["top"]], ["Red Bomb", "Blue Good"])
        self.assertTrue(row["deviation"])

    def test_open_pack_without_pick_is_skipped(self):
        packs = PACKS + [{"pick": 4, "cards": ["Blue Filler", "Red Filler"], "picked": []}]
        self.assertEqual(len(review(rec(packs))["rows"]), 3)

    def test_hindsight_uses_the_final_deck(self):
        deck = {"Red Bomb": 1, "Blue Good": 1, "Red Two": 1, "Blue Two": 1}
        out = review(rec(PACKS, deck=deck))
        self.assertEqual(out["final"], "UR")
        first = out["rows"][0]
        hind = {c["name"]: c for c in first["cards"]}
        self.assertGreater(hind["Red Bomb"]["hind_points"], hind["White Good"]["hind_points"])
        self.assertTrue(hind["Red Bomb"]["hind_top"])
        self.assertTrue(first["hind_deviation"])

    def test_hindsight_can_differ_from_back_then(self):
        packs = [{"pick": 1, "cards": ["White Good", "Blue Two"], "picked": ["White Good"]}]
        deck = {"Red Bomb": 1, "Blue Good": 1, "Red Two": 1, "Blue Two": 1}
        row = review(rec(packs, picks=["White Good"], deck=deck))["rows"][0]
        self.assertFalse(row["deviation"])  # damals: MustPlay vor Playable, Archetyp offen
        self.assertTrue(row["hind_deviation"])  # mit UR: Blue Two 2 + 3 Punkte gegen White Good 3
        self.assertEqual(row["hind_better"], ["Blue Two"])

    def test_in_deck_mark(self):
        deck = {"Red Two": 1, "Blue Good": 1}
        third = review(rec(PACKS, deck=deck))["rows"][2]
        self.assertTrue(next(c for c in third["cards"] if c["name"] == "Red Two")["deck"])

    def test_summary_counts_and_biggest_misses(self):
        out = review()
        self.assertEqual(out["picks"], 3)
        self.assertEqual(out["matches"], 1)  # nur P1p2: nach White Good ist WU erkannt, Green Thing (Playable) liegt gleichauf mit Blue Filler vorn
        self.assertEqual(out["misses"][0]["label"], "P1p1")
        self.assertEqual(out["misses"][0]["took"], ["White Good"])
        self.assertEqual(out["misses"][0]["better"], ["Red Bomb"])

    def test_unknown_card_without_scryfall(self):
        packs = [{"pick": 1, "cards": ["Mystery", "Red Bomb"], "picked": ["Mystery"]}]
        row = review(rec(packs))["rows"][0]
        mystery = next(c for c in row["cards"] if c["name"] == "Mystery")
        self.assertIsNone(mystery["image"])

    def test_own_win_rate_on_cards(self):
        stats = {"Red Bomb": {"games": 12, "wins": 9}}
        card = review(stats=stats)["rows"][0]["cards"][0]
        self.assertEqual(card["stats"], {"games": 12, "wins": 9})


class Page(unittest.TestCase):
    def data(self):
        return {"drafts": [rec(PACKS), {"event": "x", "set": "TRK", "picks": ["Red Bomb"]}]}

    def test_page_shows_only_drafts_with_packs(self):
        page = dr.render_review(self.data(), CARDS, RATINGS, ASSIGN, {})
        self.assertEqual(page.count('class="draft"'), 1)
        self.assertIn("P1p1", page)
        self.assertIn("https://img.example/normal/Red_Bomb.jpg", page)
        self.assertIn("Was hätte ich anders picken können?", page)
        self.assertIn("Dein Pick", page)
        self.assertIn("Empfehlung", page)
        self.assertIn("--dg-accent", page)  # dunkles Theme wie alle Seiten

    def test_newest_draft_first(self):
        data = {"drafts": [rec(PACKS, started="2026-11-01"), rec(PACKS, started="2026-12-05")]}
        page = dr.render_review(data, CARDS, RATINGS, ASSIGN, {})
        self.assertLess(page.index("2026-12-05"), page.index("2026-11-01"))

    def test_names_are_escaped(self):
        packs = [{"pick": 1, "cards": ["<b>Evil</b>", "Red Bomb"], "picked": ["<b>Evil</b>"]}]
        page = dr.render_review({"drafts": [rec(packs)]}, CARDS, RATINGS, ASSIGN, {})
        self.assertNotIn("<b>Evil</b>", page)

    def test_empty_page(self):
        page = dr.render_review({"drafts": []}, CARDS, RATINGS, ASSIGN, {})
        self.assertIn("Noch keine Drafts mit gespeicherten Packs", page)

    def test_english(self):
        with english():
            page = dr.render_review(self.data(), CARDS, RATINGS, ASSIGN, {})
        self.assertIn('lang="en"', page)
        self.assertIn("What could I have picked differently?", page)
        self.assertIn("Your pick", page)
        self.assertNotIn("Dein Pick", page)

    def test_count_drafts_with_packs(self):
        self.assertEqual(dr.count_reviewable(self.data()), 1)
        self.assertEqual(dr.count_reviewable({}), 0)


class Run(unittest.TestCase):
    def test_writes_page_without_network(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            out = dr.run(SimpleNamespace(statistik=str(d / "missing.json"), archetypen=str(d / "a.json"),
                                         bewertung=str(d / "b.json"), nicht_oeffnen=True),
                         fetch=lambda names: {}, out_dir=d)
            self.assertTrue(out.is_file())
            self.assertIn("Noch keine Drafts mit gespeicherten Packs", out.read_text(encoding="utf-8"))


class LauncherReview(unittest.TestCase):
    def test_review_command(self):
        self.assertEqual(launcher.command("review", "de", python="py")[2:], ["--rueckschau", "--lang", "de"])

    def test_review_is_an_extra_mode(self):
        self.assertIn("review", launcher.ALL_MODES)
        self.assertEqual(launcher.mode_name("review"), "Draft-Rückschau")

    def test_tile_on_page(self):
        st = {"python": "3.11", "system": "Windows", "arena_log": None, "detailed": None, "drafts": [],
              "enemy_decks": 0, "jobs": {}, "linux": False, "reviews": 2}
        page = launcher.render_page(st)
        self.assertIn('data-mode="review"', page)
        self.assertIn("Was hätte ich anders picken können?", page)
        self.assertIn("2 Drafts mit gespeicherten Packs", page)
        with english():
            page = launcher.render_page(st)
        self.assertIn("Draft review", page)
        self.assertNotIn("Rückschau", page)

    def test_start_review_over_server(self):
        started = []
        with tempfile.TemporaryDirectory() as d:
            state = launcher.State(settings=pathlib.Path(d) / "l.json",
                                   spawn=lambda cmd, mode: started.append((mode, cmd)) or launcher.FakeJob())
            ok, _msg = state.start("review")
        self.assertTrue(ok)
        self.assertEqual(started[0][0], "review")
        self.assertIn("--rueckschau", started[0][1])


class Cli(unittest.TestCase):
    def test_flag_alone_is_enough(self):
        self.assertTrue(parse_args(["--rueckschau"]).rueckschau)


if __name__ == "__main__":
    unittest.main()
