"""Pack-Protokoll (Nutzer 05.12.2026): jedes gesehene Pack mit den eigenen Picks daraus wird je Draft in
draftstatistik.json gespeichert ("packs") und in der Obsidian-Draftnotiz angezeigt, damit man nach dem Draft
nachschauen kann, was zur Auswahl stand."""
import unittest

from components import draftstats as ds
from components import obsidian
from tests.test_draftstats import (FULL, TrackerTestCase, bot_pack, bot_pick, lookup, notify, pick)
from tests.i18n_check import english
from tests.test_obsidian import ASSIGN, CARDS, RATINGS, _rec


class TrackerPackTests(TrackerTestCase):
    def test_full_draft_keeps_every_pack(self):
        self.feed(*FULL)
        packs = ds.load_stats(self.path)["drafts"][0]["packs"]
        self.assertEqual(len(packs), 2)
        self.assertTrue(all(set(p["picked"]) <= set(p["cards"]) for p in packs))
        self.assertEqual([n for p in packs for n in p["picked"]],
                         ds.load_stats(self.path)["drafts"][0]["picks"])

    def test_pack_names_and_picked_cards(self):
        self.feed(bot_pack([101, 102, 103], []), bot_pick([102]), bot_pack([104, 105], [102]), bot_pick([105]))
        packs = ds.load_stats(self.path)["drafts"][0]["packs"]
        self.assertEqual(packs, [{"pick": 1, "cards": ["Test Bear", "Test Hasty", "Test Spell"],
                                  "picked": ["Test Hasty"]},
                                 {"pick": 2, "cards": ["Test Gold", "Test Big"], "picked": ["Test Big"]}])

    def test_open_pack_is_stored_before_the_pick(self):
        self.assertTrue(self.feed(bot_pack([101, 102], []), bot_pick([101]), bot_pack([103, 104], [101])))
        packs = ds.load_stats(self.path)["drafts"][0]["packs"]
        self.assertEqual(packs[-1], {"pick": 2, "cards": ["Test Spell", "Test Gold"], "picked": []})

    def test_human_draft_packs(self):
        self.feed(notify(1, [101, 102]), pick([101]), notify(2, [103]), pick([103]))
        packs = ds.load_stats(self.path)["drafts"][0]["packs"]
        self.assertEqual([p["picked"] for p in packs], [["Test Bear"], ["Test Spell"]])

    def test_restart_mid_draft_keeps_earlier_packs(self):
        self.feed(bot_pack([101, 102, 103], []), bot_pick([101]))
        again = ds.Tracker(self.path, lookup)  # Protokoll beginnt erst mitten im Draft
        self.feed(bot_pack([104, 105], [101]), bot_pick([104]), tracker=again)
        packs = ds.load_stats(self.path)["drafts"][0]["packs"]
        self.assertEqual([p["picked"] for p in packs], [["Test Bear"], ["Test Gold"]])

    def test_same_log_again_changes_nothing(self):
        self.feed(*FULL)
        before = self.path.read_text(encoding="utf-8")
        self.assertFalse(self.feed(*FULL, tracker=ds.Tracker(self.path, lookup)))
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_old_records_without_packs_still_load(self):
        self.feed(*FULL)
        data = ds.load_stats(self.path)
        del data["drafts"][0]["packs"]
        ds.save_stats(self.path, data)
        self.assertEqual(ds.card_stats(ds.load_stats(self.path))["Test Bear"]["drafted"], 1)


class ObsidianPackTests(unittest.TestCase):
    def note(self, rec):
        return obsidian.build_notes({"drafts": [rec]}, CARDS, ASSIGN, RATINGS)["Drafts/2026-11-10 TRK Pick Two.md"]

    def rec(self):
        rec = _rec(picks=["Spock?", "Kirk: Captain", "Tribble"])
        rec["pick_sizes"] = [3, 2, 3]
        rec["packs"] = [{"pick": 1, "cards": ["Kirk: Captain", "Spock?", "Other Card"], "picked": ["Spock?"]},
                        {"pick": 2, "cards": ["Kirk: Captain", "Other Card"], "picked": ["Kirk: Captain"]},
                        {"pick": 3, "cards": ["Tribble", "Plains", "Other Card"], "picked": ["Tribble"]}]
        return rec

    def test_section_with_pack_and_pick_numbers(self):
        text = self.note(self.rec())
        self.assertIn("## Gesehene Packs", text)
        self.assertIn("- P1p1 (3): **[[Spock|Spock?]]**, [[Kirk - Captain|Kirk: Captain]], Other Card", text)
        self.assertIn("- P1p2 (2): **[[Kirk - Captain|Kirk: Captain]]**, Other Card", text)
        self.assertIn("- P2p1 (3): **[[Tribble]]**, Plains, Other Card", text)

    def test_unknown_cards_are_not_links(self):
        text = self.note(self.rec())
        self.assertNotIn("[[Other Card", text)
        self.assertNotIn("[[Plains", text)

    def test_no_section_without_packs(self):
        self.assertNotIn("Gesehene Packs", self.note(_rec()))

    def test_english(self):
        with english():
            text = self.note(self.rec())
        self.assertIn("## Packs seen", text)


if __name__ == "__main__":
    unittest.main()
