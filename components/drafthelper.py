"""Draft-Helper (--drafthelper): lokaler Webserver mit Kartenseite.

Die Seite zeigt Deck und Sideboard aus der Kartenpool-Datei als Karten (Daten und Bilder von Scryfall). Jede Kopie
einer Karte wird als Core, Splash, NoSplash oder Aus markiert. Standardlaender werden getrennt davon als Mengen je
Gruppe eingestellt (auch solche, die nicht im Pool sind). Ein Klick auf "Simulieren" baut daraus die Varianten
Core + Splash und Core + NoSplash, simuliert sie mit der normalen Pipeline und zeigt den Vergleichsbericht.

Nur Standardbibliothek. Der Server hoert ausschliesslich auf 127.0.0.1.
"""
import argparse
import hashlib
import re
import http.server
import json
import pathlib
import sys
import threading
import time
import traceback
import urllib.error
import webbrowser
from collections import Counter

from components import paths
from components.cards import card_info, land_produced
from components.cardkinds import (FLOW_ORDER, empower_points, flow_kinds,  # noqa: F401 (auch von Tests benutzt)
                                  type_kinds)
from components.battle_server import FIGHT_COUNTS, enemy_decks as _enemy_decks, game_fragment, start_battle
from components.deckfile import parse_pool
from components.howitworks import render_help_page
from components.landadvice import color_overview, recommend
from components.graveyard import gy_enabler, gy_info
from components.removal import keyword_flags, removal_info
from components.symbols import active as active_symbols, symbol_css
from components.scryfall import card_image_url, fetch_cards_cached, fetch_printing_images
from components.suggest import WUBRG, propose, suggest
from components import archetypes as set_archetypes
from components import cardarchetypes
from components import draftstats
from components import ratings as card_ratings
from components import streamdata
from components import synergy
from components.arenalog import default_log_path
from components.i18n import get_lang, html_lang, t, tr_block
from components.livedraft import LiveDraft, card_summary
from components.scryfall import fetch_set_cards
from components.setrating import rating_name
from components.theme import theme_css

PORT = 8765
MARKS = ("core", "splash", "nosplash", "off")
GROUPS = ("core", "splash", "nosplash")
BASIC_LANDS = ("Plains", "Island", "Swamp", "Mountain", "Forest")
MAX_BASICS = 40  # je Land und Gruppe
CATEGORIES = ("matchwinner", "splashworthy", "mustplay", "playable", "filler", "neverplay")  # Kategorie je Karte, hoechstens eine
SORTS = ("mv", "name", "color", "mark", "cat")  # Sortierungen der Seite (fuer die Filler-Reihenfolge)
SIM_OPTIONS = (1000, 5000, 10000)
SCRIPT_DIR = pathlib.Path(__file__).resolve().parent.parent


def pool_path(path):
    """Pfad der Kartenpool-Datei: ein blosser Name zuerst im Ordner daten (Nutzer 17.11.2026), sonst wie angegeben
    oder relativ zum Projektordner; fehlt sie, Abbruch mit Erklaerung. Die Datei gehoert jedem Nutzer selbst und liegt
    nicht im Git."""
    p = pathlib.Path(path)
    if p.parent == pathlib.Path(".") and (paths.DATA_DIR / p).is_file():
        return paths.DATA_DIR / p
    if not p.exists() and (SCRIPT_DIR / p).exists():
        p = SCRIPT_DIR / p
    if not p.exists():
        sys.exit(t("Kartenpool-Datei nicht gefunden: {path}\n"
                   "Der Drafthelper braucht deinen gedrafteten Kartenpool als Textdatei im Ordner daten "
                   "({dir}).\n"
                   "Lege die Datei {name} an, z. B. mit dem Deck-Export aus MTG Arena: "
                   "ein Abschnitt 'Deck' und ein Abschnitt 'Sideboard', darunter Zeilen wie\n"
                   "  1 Curse-Marred Demon (FRA) 79\n"
                   "Die Datei liegt nicht im Git, jeder hat seine eigene.",
                   path=path, dir=paths.DATA_DIR, name=pathlib.Path(path).name))
    return p


def live_pool_file(path):
    """Live-Draft: legt die Pool-Datei leer an, falls sie fehlt (ein blosser Name im Ordner daten). Gibt den Pfad
    zurueck."""
    p = pathlib.Path(path)
    if p.parent == pathlib.Path("."):
        p = paths.data_file(p.name)
    elif not p.is_absolute() and not p.exists():
        p = SCRIPT_DIR / p
    if not p.exists():
        p.write_text("Deck\n", encoding="utf-8")
    return p


def load_pool(path, refresh=False, allow_empty=False):
    """Liest die Pool-Datei und ergaenzt Typ, Manawert und Bild-URL von Scryfall (allow_empty: Live-Draft, der
    Pool darf leer sein).
    Gibt (cards, basics, signature) zurueck: cards ohne Standardlaender (Reihenfolge Deck, Sideboard), basics mit
    allen fuenf Standardlaendern (Startwert Core = Anzahl im Deck der Datei, 'pool' = Anzahl in Deck und Sideboard)
    und eine Signatur des Dateiinhalts (die Seite speichert ihren Stand je Signatur, nicht je Dateiname)."""
    p = pool_path(path)
    rows = parse_pool(p.read_text(encoding="utf-8"))
    if not rows and not allow_empty:
        sys.exit(t("Keine Karten in {p} gefunden (erwartet: Abschnitte 'Deck' und 'Sideboard').", p=p))
    signature = hashlib.sha1(json.dumps(rows, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    print(t("Kartenpool: {n} Karten aus {p}", n=sum(r['qty'] for r in rows), p=p), file=sys.stderr)
    print(t("Lade Kartendaten und Bilder von Scryfall ..."), file=sys.stderr)
    try:
        data = fetch_cards_cached(sorted({r["name"] for r in rows} | set(BASIC_LANDS)), refresh)
    except urllib.error.URLError as e:
        sys.exit(t("Scryfall nicht erreichbar: {e}", e=e))
    images = fetch_printing_images([(r["set"], r["number"]) for r in rows if r["set"] and r["number"]])
    cards = []
    basics = {n: {"name": n, "image": None, "core": 0, "pool": 0, "set": "", "number": ""} for n in BASIC_LANDS}
    for r in rows:
        sc = data.get(r["name"]) or data.get(r["name"].split(" // ")[0]) or {}
        image = images.get(f"{r['set']}/{r['number']}") or card_image_url(sc)
        if r["name"] in basics:
            b = basics[r["name"]]
            b["pool"] += r["qty"]
            b["core"] += r["qty"] if r["section"] == "deck" else 0
            b["image"] = b["image"] or image
            if not b["set"]:
                b["set"], b["number"] = r["set"], r["number"]
            continue
        type_line = sc.get("type_line") or ""
        model = card_info(sc)[0] if sc else None
        empower = model.empower if model else ()
        faces = sc.get("card_faces") or []
        colors = sc.get("colors") or (faces[0].get("colors") if faces else None) or []
        cards.append({
            "name": r["name"], "qty": r["qty"], "section": r["section"], "image": image, "colors": colors,
            "set": r["set"], "number": r["number"], "type": type_line,
            "cost": sc.get("mana_cost") or (faces[0].get("mana_cost") if faces else "") or "",
            "large": image.replace("/normal/", "/large/") if image else None,
            "land": "Land" in type_line.split("—")[0], "mv": sc.get("cmc") or 0, "found": bool(sc),
            "produces": (land_produced(sc) if "Land" in type_line.split("—")[0]  # ohne Token-Mana (TRK)
                         else sc.get("produced_mana") or (faces[0].get("produced_mana") if faces else None) or []),
            "kinds": type_kinds(type_line), "empower": bool(empower), "flow": flow_kinds(sc),
            # Loyalty, die beim Wirken bzw. Betreten sofort dazukommt (ohne X und ohne wiederkehrende Ausloeser)
            "empower_points": empower_points(empower),
            "prepared": bool(model and model.prepared),  # Zauberhaelfte wird als Kopie modelliert
            **{k: True for k in keyword_flags(sc)},
            "removal_points": (removal_info(sc) or {}).get("points", 0),
            "ramp": bool(model and (model.mana_src or model.treasure)),  # Manaquelle oder Treasure
            "gy_points": (gy_info(sc) or {}).get("points", 0) if sc else 0,  # Friedhof-Score
            "gy_enabler": bool(sc and gy_enabler(sc)),
            "syn": synergy.card_tags(model),  # Synergie-Tags (Geber/Nehmer), Wert je Variante ueber /api/synergy
        })
    order = {"deck": 0, "sideboard": 1}  # je Bereich: Nichtlaender nach Manawert, Laender zuletzt
    cards.sort(key=lambda c: (order.get(c["section"], 2), c["land"], c["mv"], c["name"]))
    for b in basics.values():
        b["image"] = b["image"] or card_image_url(data.get(b["name"]) or {})
        b["large"] = b["image"].replace("/normal/", "/large/") if b["image"] else None
    return cards, list(basics.values()), signature


def enemy_decks():
    """Gegnerdecks im Ordner enemydecks: [{"file", "name"}] (siehe battle_server)."""
    return _enemy_decks(SCRIPT_DIR)


def entries_from_marks(pool, marks, basics=None, cats=None):
    """Baut die Deck-Eintraege fuer die Simulation. marks: je Pool-Karte eine Liste mit einer Markierung je Kopie.
    basics: {Landname: {core, splash, nosplash}} mit der Menge je Gruppe.
    cats: {Kartenname: Kategorie}; wird an die Eintraege gehaengt (Abschnitt "Great in this deck!" im Bericht)."""
    cats = dict(cats or {})
    groups = {m: Counter() for m in MARKS}
    for card, ms in zip(pool, marks):
        for m in ms:
            groups[m][card["name"]] += 1
    for name, counts in (basics or {}).items():
        for g in GROUPS:
            if counts.get(g):
                groups[g][name] += counts[g]
    core = dict(groups["core"])
    if not groups["splash"] and not groups["nosplash"]:
        return [{"path": "", "name": "Core", "deck": core, "parts": [("Core", core)], "cats": cats, "role": "core"}]
    entries = []
    for label, key in (("Splash", "splash"), ("NoSplash", "nosplash")):
        part = dict(groups[key])
        deck = Counter(core)
        deck.update(part)
        entries.append({"path": "", "name": label, "deck": dict(deck), "parts": [("Core", dict(core)), (label, part)],
                        "cats": cats, "role": key})
    return entries


def parse_state(body, pool):
    """Liest und prueft den Stand der Seite (Markierungen, Standardlaender, Kategorien) aus einer Anfrage.
    Gibt (marks, basics, cats) zurueck; wirft ValueError/KeyError/TypeError bei ungueltigen Angaben.
    Unbekannte Karten und Kategorien in cats werden verworfen."""
    marks = body["marks"]
    if len(marks) != len(pool) or any(len(ms) != c["qty"] or any(m not in MARKS for m in ms)
                                      for ms, c in zip(marks, pool)):
        raise ValueError(t("Markierungen passen nicht zum Kartenpool"))
    names = {c["name"] for c in pool}
    cats = {n: k for n, k in (body.get("cats") or {}).items() if n in names and k in CATEGORIES}
    basics = {}
    for name in BASIC_LANDS:
        c = (body.get("basics") or {}).get(name) or {}
        basics[name] = {g: int(c.get(g) or 0) for g in GROUPS}
        if any(not 0 <= v <= MAX_BASICS for v in basics[name].values()):
            raise ValueError(t("Anzahl {name}: erlaubt sind 0 bis {max} je Gruppe", name=name, max=MAX_BASICS))
    return marks, basics, cats


def parse_proposal_spec(spec):
    """Prueft die Angaben fuer den Deckvorschlag (Farben, Zielgroesse, Sortierung). Gibt (colors, target, sort)."""
    if not isinstance(spec, dict):
        raise ValueError(t("Angaben zum Deckvorschlag fehlen"))
    colors = spec.get("colors", [])
    if not isinstance(colors, list) or any(c not in WUBRG or len(str(c)) != 1 for c in colors):
        raise ValueError(t("Unbekannte Farbe (erlaubt: W, U, B, R, G)"))
    target, sort = int(spec.get("target") or 40), spec.get("sort") or "mv"
    if not 10 <= target <= 200:
        raise ValueError(t("Die Zielgröße muss zwischen 10 und 200 Karten liegen"))
    if sort not in SORTS:
        raise ValueError(t("Unbekannte Sortierung"))
    return colors, target, sort


MIN_PROPOSAL_CARDS = 8  # kleiner ist ein Deck nicht simulierbar (7 Starthandkarten plus ziehen)


def checked_proposal(body, pool, marks, cats):
    """Deckvorschlag zum Mitsimulieren (Angabe "proposal" der Anfrage) oder None; ValueError, wenn er zu klein ist."""
    if not body.get("proposal"):
        return None
    colors, target, sort = parse_proposal_spec(body["proposal"])
    proposal = propose(pool, marks, cats, colors, target, sort)
    if proposal["summary"]["size"] < MIN_PROPOSAL_CARDS:
        raise ValueError(t("Der Deckvorschlag ist zu klein zum Simulieren (weniger als "
                           "{n} Karten): Bitte Farben und Kategorien prüfen.", n=MIN_PROPOSAL_CARDS))
    return proposal


def variant_entries(pool, marks, basics, cats, proposal=None, cardarch=None, cardstats=None, cardbest=None):
    """Deck-Eintraege fuer Simulation und Kampf: die Varianten der Zuordnung, dazu ggf. der Deckvorschlag.
    cardarch: Archetyp-Zuordnung je Kartenname, cardstats: Zahlen der Draft-Statistik je Kartenname, cardbest: bester
    Archetyp je Kartenname (alles nur fuer die Karten des Pools, fuer den Bericht)."""
    entries = entries_from_marks(pool, marks, basics, cats)
    if proposal:
        deck = dict(proposal["deck"])
        entries.append({"path": "", "name": t("Vorschlag"), "deck": deck, "parts": [(t("Vorschlag"), deck)],
                        "cats": dict(cats), "role": "proposal"})
    names = {c["name"] for c in pool}
    mine = {n: list(v) for n, v in (cardarch or {}).items() if n in names}
    stats = {n: dict(v) for n, v in (cardstats or {}).items() if n in names}
    best = {n: v for n, v in (cardbest or {}).items() if n in names}
    for e in entries:
        e["cardarch"] = dict(mine)
        e["cardbest"] = dict(best)
        e["cardstats"] = dict(stats)
    return entries


class Job:
    """Eine Simulation im Hintergrund; Zustand fuer die Statusabfrage der Seite."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state, self.message, self.started, self.finished = "idle", "", 0.0, 0.0
        self.report = None

    def status(self):
        with self.lock:
            end = self.finished if self.state in ("done", "error") else time.time()
            elapsed = round(end - self.started, 1) if self.started else 0.0
            return {"state": self.state, "message": self.message, "elapsed": elapsed}

    def start(self, work):
        with self.lock:
            if self.state == "running":
                return False
            self.state, self.message, self.started, self.report = "running", t("Starte ..."), time.time(), None
        threading.Thread(target=self._run, args=(work,), daemon=True).start()
        return True

    def progress(self, msg):
        print(msg, file=sys.stderr)
        with self.lock:
            self.message = msg

    def _run(self, work):
        try:
            report = work(self.progress)
            state, message = "done", t("Fertig")
        except SystemExit as e:  # die Simulation meldet Fehler per sys.exit(Text)
            report, state, message = None, "error", str(e.code) if e.code is not None else t("Abgebrochen")
        except Exception as e:  # unerwartet: Meldung zeigen, Details ins Terminal
            traceback.print_exc()
            report, state, message = None, "error", t("Unerwarteter Fehler: {e}", e=e)
        with self.lock:
            self.report, self.state, self.message, self.finished = report, state, message, time.time()


class LocalServer(http.server.ThreadingHTTPServer):
    # Unter Windows erlaubt SO_REUSEADDR, einen Port doppelt zu belegen: dann landet der Browser womoeglich bei einer
    # alten Instanz. Ohne Wiederverwendung schlaegt das Binden fehl und es wird ein freier Port gewaehlt.
    allow_reuse_address = False


def make_handler(app):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):  # keine Zugriffsprotokolle im Terminal
            pass

        def _send(self, body, ctype="text/html; charset=utf-8", code=200, cors=False):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if cors:  # Stream-Overlay als Browserquelle in OBS (andere Herkunft als dieser Server)
                self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, obj, code=200):
            self._send(json.dumps(obj), "application/json; charset=utf-8", code)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/":
                self._send(render_page())
            elif path == "/api/pool":
                self._reload_live_pool()
                names = {c["name"] for c in app["pool"]}
                self._json({"cards": app["pool"], "basics": app["basics"], "sims": app["args"].sims,
                            "options": app["options"], "file": app["file"],
                            "signature": app["signature"], "archetypes": set_archetypes.info(app["pool"]),
                            "cardarch": {n: v for n, v in self._assign().items() if n in names},
                            "cardbest": {n: v for n, v in self._best().items() if n in names},
                            "cardstats": {n: v for n, v in self._stats().items() if n in names},
                            "archsets": {code: [{"colors": a["colors"], "name": a["name"]} for a in lst]
                                         for code, lst in set_archetypes.ARCHETYPES.items()},
                            "live": bool(app.get("live")), "pool_version": app.get("pool_version", 0)})
            elif path == "/api/live":
                self._json(self._live_snapshot())
            elif path == "/api/stream":
                self._send(json.dumps(streamdata.payload(self._live_snapshot())),
                           "application/json; charset=utf-8", cors=True)
            elif path == "/api/setcards":
                self._set_cards(self.path.partition("?")[2])
            elif path == "/howitworks.html":
                self._send(render_help_page())
            elif path == "/api/status":
                self._json(app["job"].status())
            elif path == "/game":
                self._send(game_fragment(app, self.path.partition("?")[2]))
            elif path == "/report":
                rep = app.get("report_html")  # nicht job.report: der letzte Job kann ein Kampf gewesen sein
                self._send(rep if rep else t("<p>Noch kein Bericht vorhanden.</p>"))
            elif path == "/battle":
                self._send(app.get("battle_html") or t("<p>Noch kein Kampfbericht vorhanden.</p>"))
            elif path == "/api/enemies":
                self._json({"enemies": enemy_decks(), "quit": False})
            elif path == "/api/ratings":
                self._json({"ratings": self._pool_ratings()})
            else:
                self._send(t("Nicht gefunden"), "text/plain; charset=utf-8", 404)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/quit":
                self._json({"ok": True})
                threading.Thread(target=app["server"].shutdown, daemon=True).start()
                return
            if path == "/api/battle":
                self._battle()
                return
            if path in ("/api/rating", "/api/ratings/import"):
                self._rating(path)
                return
            if path == "/api/live/deck":  # Deck mit Sideboard aus Arena in die Pool-Datei
                try:
                    if not app.get("live"):
                        raise ValueError(t("Kein Live-Draft"))
                    app["live"].apply_deck()
                except (ValueError, OSError) as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json({"ok": True})
                return
            if path == "/api/live/side":  # Picks im Sideboard (auf der Seite: "Aus" an einem Pick)
                try:
                    if not app.get("live"):
                        raise ValueError(t("Kein Live-Draft"))
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                    app["live"].set_side(body.get("side") if isinstance(body, dict) else None)
                except (ValueError, OSError) as exc:
                    self._json({"ok": False, "error": str(exc)}, 400)
                    return
                self._json({"ok": True})
                return
            if path in ("/api/cardarch", "/api/live/archetype"):
                self._card_archetype(path)
                return
            if path not in ("/api/simulate", "/api/suggest", "/api/propose", "/api/lands", "/api/colors",
                            "/api/archdetect", "/api/synergy"):
                self._send(t("Nicht gefunden"), "text/plain; charset=utf-8", 404)
                return
            pool = app["pool"]
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                marks, basics, cats = parse_state(body, pool)
                if path == "/api/suggest":
                    target, sort = int(body.get("target") or 40), body.get("sort") or "mv"
                    if not 10 <= target <= 200:
                        raise ValueError(t("Die Zielgröße muss zwischen 10 und 200 Karten liegen"))
                    if sort not in SORTS:
                        raise ValueError(t("Unbekannte Sortierung"))
                elif path == "/api/propose":
                    colors, target, sort = parse_proposal_spec(body)
                elif path == "/api/lands":
                    target = int(body.get("target") or 40)
                    if not 10 <= target <= 200:
                        raise ValueError(t("Die Zielgröße muss zwischen 10 und 200 Karten liegen"))
                else:
                    sims = int(body.get("sims") or app["args"].sims)
                    if not 100 <= sims <= 100000:
                        raise ValueError(t("Anzahl der Spiele muss zwischen 100 und 100000 liegen"))
                    proposal = checked_proposal(body, pool, marks, cats)
            except (ValueError, KeyError, TypeError) as e:
                self._json({"ok": False, "error": str(e)}, 400)
                return
            if path == "/api/suggest":
                result = suggest(pool, marks, basics, cats, target, sort)
                self._json({"ok": True, "marks": result["marks"], "summary": result["summary"]})
                return
            if path == "/api/lands":
                self._json({"ok": True, **recommend(pool, marks, target)})
                return
            if path == "/api/colors":
                self._json({"ok": True, **color_overview(pool, marks, basics)})
                return
            if path == "/api/synergy":  # Synergiewert je Variante (components/synergy.py, wie im Bericht)
                self._json({"ok": True, "variants": synergy.variant_synergy(pool, marks, basics)})
                return
            if path == "/api/archdetect":  # Archetyp aus den Core-Karten (Zuordnung, Farben, Kategorien)
                found = set_archetypes.info(pool)
                core = [dict(c, qty=ms.count("core")) for c, ms in zip(pool, marks) if "core" in ms]
                self._json({"ok": True, "set": found["set"] if found else None,
                            "detect": cardarchetypes.detect(core, self._assign(), cats,
                                                            found["list"] if found else None)})
                return
            if path == "/api/propose":
                result = propose(pool, marks, cats, colors, target, sort)
                self._json({"ok": True, "deck": result["deck"], "summary": result["summary"]})
                return
            run_args = argparse.Namespace(**vars(app["args"]))
            run_args.sims, run_args.core = sims, "Core"  # core: Herkunft der Karten (Core/Splash/NoSplash) im Bericht

            cardarch, cardstats, cardbest = self._assign(), self._stats(), self._best()

            def work(progress):
                entries = variant_entries(pool, marks, basics, cats, proposal, cardarch, cardstats, cardbest)
                html = app["simulate"](entries, run_args, progress)
                app["save"](html, run_args)
                app["report_html"] = html
                app["last_entries"], app["last_args"] = entries, run_args  # fuer "Kampf simulieren"
                return html

            if not app["job"].start(work):
                self._json({"ok": False, "error": t("Es laeuft bereits eine Simulation")}, 409)
                return
            self._json({"ok": True})

        def _pool_ratings(self, data=None):
            """Kartenbewertung fuer die Karten des Pools (aus der Bewertungsdatei)."""
            if data is None:
                data = card_ratings.load_ratings(app["ratings"]) if app.get("ratings") else {}
            names = {c["name"] for c in app["pool"]}
            return {n: c for n, c in data.items() if n in names}

        def _rating(self, path):
            """Kategorie einer Karte speichern (/api/rating) bzw. alte Browser-Speicherstaende uebernehmen
            (/api/ratings/import, nur fuer Karten ohne Bewertung)."""
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if not app.get("ratings"):
                    raise ValueError(t("Keine Bewertungsdatei"))
                if path == "/api/rating":
                    name, cat = body.get("name"), body.get("cat") or ""
                    if name not in self._known_names():
                        raise ValueError(t("Unbekannte Karte"))
                    data = card_ratings.set_rating(app["ratings"], name, cat)
                else:
                    cats = body.get("cats") if isinstance(body.get("cats"), dict) else {}
                    data = card_ratings.merge_ratings(app["ratings"], cats)
            except (ValueError, TypeError, OSError) as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
                return
            self._json({"ok": True, "ratings": self._pool_ratings(data)})

        def _stats(self):
            """Zahlen je Karte aus der Draft-Statistik (alle Sets; leer ohne Datei)."""
            return draftstats.card_stats(draftstats.load_stats(app["stats"])) if app.get("stats") else {}

        def _assign(self):
            """Archetyp-Zuordnung aller Karten (aus der Datei, leer ohne Datei)."""
            return cardarchetypes.load_assign(app["cardarch"]) if app.get("cardarch") else {}

        def _best(self):
            """Bester Archetyp je Karte (aus derselben Datei, leer ohne Datei)."""
            return cardarchetypes.load_best(app["cardarch"]) if app.get("cardarch") else {}

        def _known_names(self):
            """Karten, die bewertet und zugeordnet werden duerfen: Pool, Live-Draft und geladene Set-Karten."""
            names = {c["name"] for c in app["pool"]} | app.get("setnames", set())
            return names | (app["live"].known_names() if app.get("live") else set())

        def _reload_live_pool(self):
            """Live-Draft: nach neuen Picks die Pool-Datei neu laden."""
            live = app.get("live")
            if live and app.get("pool_version", 0) != live.version and app.get("reload_pool"):
                version = live.version
                app["pool"], app["basics"], app["signature"] = app["reload_pool"]()
                app["pool_version"] = version

        def _live_snapshot(self):
            if not app.get("live"):
                return {"status": "off", "message": t("Kein Live-Draft (Drafthelper mit --live starten).")}
            ratings = card_ratings.load_ratings(app["ratings"]) if app.get("ratings") else {}
            return app["live"].snapshot(ratings, self._assign(), app.get("live_manual"), self._stats(),
                                        self._best())

        def _card_archetype(self, path):
            """Archetypen einer Karte speichern (/api/cardarch) bzw. den Archetyp des Live-Drafts selbst festlegen
            (/api/live/archetype, leer = automatisch erkennen)."""
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                if path == "/api/live/archetype":
                    choice = body.get("arch") or ""
                    if choice and choice not in set_archetypes.PAIRS:
                        raise ValueError(t("Unbekannter Archetyp"))
                    app["live_manual"] = choice or None
                    self._json({"ok": True})
                    return
                if not app.get("cardarch"):
                    raise ValueError(t("Keine Datei für die Archetyp-Zuordnung"))
                name = body.get("name")
                if name not in self._known_names():
                    raise ValueError(t("Unbekannte Karte"))
                best = body.get("best")
                if best is not None and not isinstance(best, str):
                    raise ValueError(t("Unbekannter Archetyp"))
                data = cardarchetypes.set_assign(app["cardarch"], name, body.get("arch") or [], best)
            except (ValueError, TypeError, OSError) as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
                return
            self._json({"ok": True, "cardarch": data, "cardbest": self._best()})

        def _set_cards(self, query):
            """Alle Karten eines Sets (Scryfall) fuer die Set-Ansicht: Bewertung und Archetypen vorab festlegen."""
            code = (dict(p.split("=", 1) for p in query.split("&") if "=" in p).get("set") or "").lower()
            if not re.fullmatch(r"[a-z0-9]{2,6}", code):
                self._json({"ok": False, "error": t("Unbekanntes Set")}, 400)
                return
            raw = (app.get("fetch_set") or fetch_set_cards)(code)
            # Name wie in Arena (zweiseitige Karten nur mit Vorderseite), sonst greift die Bewertung im Draft nicht
            cards = [card_summary(sc, rating_name(sc), code, sc.get("collector_number") or "") for sc in raw
                     if sc.get("name")]
            names = {c["name"] for c in cards}
            app["setnames"] = app.get("setnames", set()) | names
            ratings = card_ratings.load_ratings(app["ratings"]) if app.get("ratings") else {}
            self._json({"ok": True, "set": code.upper(), "cards": cards,
                        "cardarch": {n: v for n, v in self._assign().items() if n in names},
                        "cardbest": {n: v for n, v in self._best().items() if n in names},
                        "cardstats": {n: v for n, v in self._stats().items() if n in names},
                        "ratings": {n: v for n, v in ratings.items() if n in names}})

        def _battle(self):
            """Kampf der Varianten des letzten Berichts gegen ein Gegnerdeck (Hintergrund-Job, battle_server)."""
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            except ValueError:
                body = {}
            previous = app.get("last_entries"), app.get("last_args")
            if isinstance(body, dict) and "marks" in body:  # Kampf ohne Goldfish: Varianten aus der Zuordnung
                pool = app["pool"]
                try:
                    marks, basics, cats = parse_state(body, pool)
                    entries = variant_entries(pool, marks, basics, cats, checked_proposal(body, pool, marks, cats),
                                              self._assign(), self._stats(), self._best())
                except (ValueError, KeyError, TypeError) as e:
                    self._json({"ok": False, "error": str(e)}, 400)
                    return
                run_args = argparse.Namespace(**vars(app["args"]))
                run_args.core = "Core"
                app["last_entries"], app["last_args"] = entries, run_args
            code, answer = start_battle(app, body, SCRIPT_DIR)
            if code != 200:  # abgelehnt: der Stand des letzten Berichts bleibt
                app["last_entries"], app["last_args"] = previous
            self._json(answer, code)

    return Handler


def ratings_path(args):
    """Bewertungsdatei: wie angegeben, ein blosser Name liegt im Ordner daten."""
    path = pathlib.Path(getattr(args, "bewertung", None) or "kartenbewertung.json")
    return paths.data_file(path)


def stats_path(args):
    """Datei der Draft-Statistik: wie angegeben, ein blosser Name liegt im Ordner daten."""
    path = pathlib.Path(getattr(args, "statistik", None) or "draftstatistik.json")
    return paths.data_file(path)


def archetypes_path(args):
    """Datei der Archetyp-Zuordnung: wie angegeben, ein blosser Name liegt im Ordner daten."""
    path = pathlib.Path(getattr(args, "archetypen", None) or "kartenarchetypen.json")
    return paths.data_file(path)


def start_overlay(url):
    """Seitenfenster in einem eigenen Prozess (tkinter braucht den Hauptthread)."""
    import subprocess
    try:
        subprocess.Popen([sys.executable, str(SCRIPT_DIR / "mtg_sim.py"), "--overlay", url,
                          "--lang", get_lang()])
    except OSError as e:
        print(t("Seitenfenster konnte nicht gestartet werden: {e}", e=e), file=sys.stderr)


def serve(args, simulate, save, battle=None, save_battle=None):
    live_mode = getattr(args, "live", False)
    pool, basics, signature = load_pool(args.drafthelper, args.neu_laden, allow_empty=live_mode)
    options = sorted(set(SIM_OPTIONS) | {args.sims})
    app = {"pool": pool, "basics": basics, "args": args, "simulate": simulate, "save": save, "job": Job(), "options": options,
           "battle": battle, "save_battle": save_battle,
           "file": pathlib.Path(args.drafthelper).name, "signature": signature,
           "ratings": ratings_path(args), "cardarch": archetypes_path(args), "stats": stats_path(args)}
    if live_mode:
        log = pathlib.Path(args.arena_log) if args.arena_log else default_log_path()
        live = LiveDraft(log, pool_path(args.drafthelper), stats=app["stats"], enemy_dir=SCRIPT_DIR / "enemydecks",
                         fetch_set=fetch_set_cards)
        print(t("Live-Draft: lese {log}, Draft-Statistik in {stats}", log=log, stats=app['stats']), file=sys.stderr)
        from components import obsidian  # Obsidian-Vault folgt der Draft-Statistik (daten/obsidian)
        live.on_stats = obsidian.AutoExport(app["stats"], app["ratings"], app["cardarch"],
                                            obsidian.vault_path(getattr(args, "obsidian", None))).poke
        live.on_stats()  # bisherige Drafts einmal beim Start
        live.read_previous(log.with_name("Player-prev.log"))
        live.step()  # bisheriger Stand des Protokolls (laufender Draft), danach im Hintergrund weiter
        live.restore_previous(log.with_name("Player-prev.log"))  # Draft vor einem Arena-Neustart
        app["live"], app["pool_version"] = live, live.version
        app["reload_pool"] = lambda: load_pool(args.drafthelper, allow_empty=True)
        if live.version:
            app["pool"], app["basics"], app["signature"] = app["reload_pool"]()
        live.start()
    try:
        server = LocalServer(("127.0.0.1", PORT), make_handler(app))
    except OSError:  # Port belegt: freien Port waehlen lassen
        server = LocalServer(("127.0.0.1", 0), make_handler(app))
    app["server"] = server
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(t("Draft-Helper laeuft: {url}", url=url), file=sys.stderr)
    print(t("Zum Beenden: Button 'Beenden' auf der Seite oder Strg+C hier im Fenster."), file=sys.stderr)
    if not args.nicht_oeffnen:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    if live_mode and not args.kein_overlay:
        start_overlay(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    print(t("Draft-Helper beendet."), file=sys.stderr)


PAGE = r"""<!DOCTYPE html>
<html lang="de"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Draft-Helper</title>
<style>
:root{--bg:#0d1117;--card:#151b24;--ink:#e6edf5;--muted:#8796a8;--line:#243040;
--core:#3b82f6;--splash:#d6453b;--nosplash:#d9a400;--off:#8a93a3}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,"Segoe UI",Roboto,sans-serif}
header.bar{position:sticky;top:0;z-index:5;background:#151b24;border-bottom:1px solid var(--line);padding:10px 20px;
  display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center}
header.bar h1{font-size:18px;margin:0}
.counts{display:flex;gap:8px;flex-wrap:wrap}
.chip{border-radius:999px;padding:3px 11px;font-weight:600;color:#fff;font-size:13px}
.chip.core{background:var(--core)}.chip.splash{background:var(--splash)}
.chip.nosplash{background:var(--nosplash);color:#2d2100}.chip.off{background:var(--off)}
.sizes{color:var(--muted);font-size:13px}
.sizes b{color:var(--ink)}
.warn{color:#ee8981;font-weight:600}
.spacer{flex:1}
button{font:inherit;cursor:pointer}
.btn{border:1px solid var(--line);background:#151b24;border-radius:8px;padding:8px 14px}
.btn.primary{background:var(--core);border-color:var(--core);color:#fff;font-weight:700;padding:9px 20px}
.btn:disabled{opacity:.55;cursor:default}
.dk{display:none;gap:6px;align-items:center}
.dk.show{display:inline-flex}
select{font:inherit;padding:7px;border-radius:8px;border:1px solid var(--line);background:#151b24}
main{padding:16px 20px 60px;max-width:1500px;margin:0 auto}
.help{background:#151b24;border:1px solid var(--line);border-radius:10px;padding:12px 16px;margin-bottom:6px}
.help ul{margin:6px 0 0;padding-left:20px}
h2{margin:26px 0 10px;font-size:18px}
h2 small{color:var(--muted);font-weight:400}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(168px,1fr));gap:14px}
.tile{background:var(--card);border:3px solid var(--line);border-radius:12px;padding:6px;transition:opacity .15s}
.tile.m-core{border-color:var(--core)}.tile.m-splash{border-color:var(--splash)}
.tile.m-nosplash{border-color:var(--nosplash)}.tile.m-off{border-color:var(--line);opacity:.55}
.tile img{width:100%;display:block;border-radius:8px;cursor:zoom-in;aspect-ratio:488/680;background:#202731}
.ph{aspect-ratio:488/680;background:#202731;border-radius:8px;display:flex;align-items:center;justify-content:center;
  text-align:center;padding:8px;color:var(--muted)}
.cap{font-size:12.5px;margin:6px 2px 5px;display:flex;justify-content:space-between;gap:6px}
.cap span{color:var(--muted);white-space:nowrap}
.seg{display:grid;grid-template-columns:1fr 1fr;gap:4px}
.seg button{border:1px solid var(--line);background:#1b2330;border-radius:6px;padding:5px 2px;font-size:12.5px}
.seg button.on[data-m=core]{background:var(--core);border-color:var(--core);color:#fff}
.seg button.on[data-m=splash]{background:var(--splash);border-color:var(--splash);color:#fff}
.seg button.on[data-m=nosplash]{background:var(--nosplash);border-color:var(--nosplash);color:#2d2100}
.seg button.on[data-m=off]{background:var(--off);border-color:var(--off);color:#fff}
#overlay,#lightbox{position:fixed;inset:0;display:none;z-index:20}
#overlay{background:rgba(20,26,38,.72);align-items:center;justify-content:center}
#overlay .box{background:#151b24;border-radius:14px;padding:26px 32px;max-width:520px;text-align:center}
#overlay.show,#lightbox.show{display:flex}
#lightbox{background:rgba(0,0,0,.8);align-items:center;justify-content:center;cursor:zoom-out}
#lightbox img{max-height:92vh;max-width:92vw;border-radius:14px}
.spin{width:38px;height:38px;border:5px solid #475467;border-top-color:var(--core);border-radius:50%;
  animation:sp 1s linear infinite;margin:0 auto 12px}
@keyframes sp{to{transform:rotate(360deg)}}
#results{display:none;position:fixed;inset:0;z-index:10;background:var(--bg);flex-direction:column}
#results.show{display:flex}
#results .rbar{padding:10px 20px;background:#151b24;border-bottom:1px solid var(--line);display:flex;gap:12px;align-items:center}
#results iframe{flex:1;border:0;width:100%}
.basics{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:14px}
.bl{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px;display:flex;gap:10px}
.bl img{width:84px;border-radius:6px;cursor:zoom-in;align-self:flex-start;aspect-ratio:488/680;background:#202731}
.bl .bn{flex:1}
.bl b{display:block;margin-bottom:2px}
.bl .pooln{font-size:12px;color:var(--muted);margin-bottom:6px}
.step{display:flex;align-items:center;gap:6px;margin:4px 0}
.step .lab{width:66px;font-size:12.5px;font-weight:600}
.step .lab.core{color:var(--core)}.step .lab.splash{color:var(--splash)}.step .lab.nosplash{color:#f4d77b}
.step button{width:28px;height:28px;border:1px solid var(--line);background:#1b2330;border-radius:6px;font-size:16px;line-height:1;padding:0}
.step .val{min-width:24px;text-align:center;font-weight:700}
.imgw{position:relative}
.badge{position:absolute;top:6px;left:6px;border-radius:999px;padding:2px 9px;font-size:12px;font-weight:700;
  color:#fff;box-shadow:0 1px 3px rgba(0,0,0,.35)}
.tile.c-matchwinner .badge,.cdot.matchwinner{background:#8e2bd6}
.tile.c-splashworthy .badge,.cdot.splashworthy{background:#e0a800;color:#2d2100}
.tile.c-mustplay .badge,.cdot.mustplay{background:#2e9e5b}
.tile.c-playable .badge,.cdot.playable{background:#3f8f9a}.tile.c-filler .badge,.cdot.filler{background:#6b7d99}
.tile.c-neverplay .badge,.cdot.neverplay{background:#8b2f2f}
.tile.c-matchwinner{box-shadow:0 0 0 3px #8e2bd688}
.tile.c-splashworthy{box-shadow:0 0 0 3px #ffc83d88}
.tile.c-mustplay{box-shadow:0 0 0 3px #2e9e5b55}
.tile.c-neverplay img{filter:grayscale(.75)}
.catsel{width:100%;margin-top:5px;padding:4px 6px;font-size:12.5px}
.chip.cat{color:#fff}
.chip.cat.matchwinner{background:#8e2bd6}.chip.cat.splashworthy{background:#e0a800;color:#2d2100}.chip.cat.mustplay{background:#2e9e5b}
.chip.cat.playable{background:#3f8f9a}.chip.cat.filler{background:#6b7d99}.chip.cat.neverplay{background:#8b2f2f}
.filter{display:flex;align-items:center;gap:6px;font-size:13px}
.layout{display:grid;grid-template-columns:400px 1fr;gap:20px;align-items:start;margin-top:14px}
.side{position:sticky;top:calc(var(--hbar,70px) + 12px);background:#151b24;border:1px solid var(--line);border-radius:12px;
  padding:12px;max-height:calc(100vh - var(--hbar,70px) - 24px);overflow:auto}
.side h3{margin:0 0 6px;font-size:15px}
.side table{width:100%;border-collapse:collapse;font-size:12.5px}
.side th,.side td{padding:3px 2px;text-align:center;border-bottom:1px solid #4c5362}
.side th{font-weight:700;color:var(--muted);font-size:11.5px}
.side th.grp{border-bottom:2px solid var(--line)}
.side td.l,.side th.l{text-align:left}
.side td.z{color:#5d6b7e}
.side tr.tot td{font-weight:700;border-top:2px solid var(--line)}
.side .note{font-size:11.5px;color:var(--muted);margin-top:8px;line-height:1.35}
.side td.good{background:#1c3d2a;color:#87e9b4;font-weight:700}.side td.warn{background:#43371b;color:#f4cc7b;font-weight:700}
.side td.bad{background:#3a1818;color:#e28d8d;font-weight:700}
.side .m.ms{margin-right:4px}.side .csym{display:inline-block;min-width:18px;font-weight:700}
.cdot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;vertical-align:baseline;border:1px solid rgba(0,0,0,.2)}
@media(max-width:1100px){.layout{grid-template-columns:1fr}.side{position:static;max-height:none}}
.toolbar{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;margin:0 0 12px}
.toolbar input[type=search]{flex:1;min-width:200px;font:inherit;padding:7px 10px;border-radius:8px;border:1px solid var(--line);background:#151b24}
.toolbar label{font-size:13px;display:flex;align-items:center;gap:6px}
.curve .bars{display:flex;gap:6px;align-items:flex-end}
.curve .bcol{flex:1;text-align:center}
.curve .pair{display:flex;gap:2px;align-items:flex-end;justify-content:center;height:96px}
.curve .bw{display:flex;flex-direction:column;align-items:center;justify-content:flex-end;width:13px}
.curve .bv{font-size:10.5px;color:var(--muted);height:13px;line-height:13px}
.curve .bar{width:13px;border-radius:3px 3px 0 0;min-height:1px}
.curve .bar.splash{background:var(--splash)}.curve .bar.nosplash{background:var(--nosplash)}
.curve .bx{font-size:11.5px;color:var(--muted);margin-top:3px}
.curve .legend{font-size:11.5px;color:var(--muted);margin-top:8px;line-height:1.5}
.curve .legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:baseline}
#exportbox{position:fixed;inset:0;display:none;z-index:25;background:rgba(20,26,38,.72);align-items:flex-start;
  justify-content:center;padding:30px 16px;overflow:auto}
#exportbox.show{display:flex}
.xbox{background:#151b24;border-radius:14px;padding:18px 22px;max-width:980px;width:100%}
.xhead{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}
.xnote{font-size:13px;color:var(--muted);margin:0 0 12px}
.xcols{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}
.xcol h3{margin:0 0 2px;font-size:15px}
.xcol .xcount{font-size:12.5px;color:var(--muted);margin-bottom:6px}
.xcol textarea{width:100%;height:340px;font:12.5px/1.45 ui-monospace,Consolas,monospace;border:1px solid var(--line);
  border-radius:8px;padding:8px;resize:vertical}
.xcol .xbtns{display:flex;gap:8px;margin-top:8px}
.suggestbar{display:flex;flex-wrap:wrap;gap:10px 14px;align-items:center;background:#151b24;border:1px solid var(--line);
  border-radius:10px;padding:10px 14px;margin:0 0 12px}
.suggestbar label{font-size:13px;display:flex;align-items:center;gap:6px}
.suggestbar input[type=number]{width:72px;font:inherit;padding:6px 8px;border-radius:8px;border:1px solid var(--line)}
.suggestbar .hint{font-size:12.5px;color:var(--muted);flex:1;min-width:220px}
.colpick{display:flex;gap:6px;align-items:center;font-size:13px}
.colpick label{display:flex;align-items:center;gap:3px;border:1px solid var(--line);border-radius:999px;padding:2px 9px 2px 6px;
  background:#151b24;cursor:pointer}
.colpick input{margin:0}
.pcols{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:4px 24px;margin:6px 0}
.pcol h4{margin:4px 0;font-size:13.5px}
.pcol div{font-size:13px}
.ptag{margin-left:6px;font-size:11px;font-weight:700;color:#fff;background:var(--splash);border-radius:999px;padding:0 7px}
.nhint{color:#f4ca7b;font-weight:600}
.nmuted{color:var(--muted)}
.nsub{padding-left:18px;font-size:13.5px}
.notice{display:none;background:#152035;border:1px solid #2f4b7e;border-radius:10px;padding:10px 14px;margin:0 0 12px;
  font-size:13.5px;line-height:1.55}
.notice .nh{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:4px}
.notice .nw{color:#ee8981;font-weight:600}
.types table{width:100%;border-collapse:collapse;font-size:12.5px}
.types th,.types td{padding:3px 4px;text-align:right;border-bottom:1px solid #4c5362}
.types th{font-weight:700;font-size:11.5px;color:var(--muted)}
.types td.l,.types th.l{text-align:left}
.types td.sub{padding-left:14px;color:var(--muted)}
.types tr.sep td{border-top:2px solid var(--line)}
.types .diff{font-weight:700}
.types td.small{font-size:11px;color:var(--muted);vertical-align:top}
.cc-controls{display:flex;flex-wrap:wrap;gap:6px 12px;margin:4px 0 8px;font-size:12px}
.cc-controls label{display:flex;align-items:center;gap:5px}
.cc-controls select{font-size:12px;padding:3px 6px}
.ccbars{display:flex;gap:6px;align-items:flex-end;height:112px}
.cccol{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:flex-end}
.cctop{font-size:10.5px;color:var(--muted);height:13px;line-height:13px}
.ccstack{display:flex;justify-content:center;width:100%}
.ccstack.stacked{flex-direction:column-reverse;align-items:center}
.ccstack.percolor{align-items:flex-end;gap:1px}
.ccseg{border:1px solid rgba(0,0,0,.25)}
.ccstack.stacked .ccseg{width:22px}
.ccstack.percolor .ccseg{width:7px}
.ccx{font-size:11.5px;color:var(--muted);margin-top:3px}
.ccleg{display:flex;flex-wrap:wrap;gap:3px 10px;font-size:11.5px;color:var(--muted);margin-top:8px}
.ccleg i{display:inline-block;width:10px;height:10px;border:1px solid rgba(0,0,0,.25);margin-right:4px;border-radius:2px}
.ccnote{font-size:11.5px;color:var(--muted);margin-top:6px;line-height:1.4}
#archetypes{display:none;margin-bottom:6px}
#archetypes summary{cursor:pointer;font-weight:700}
#archetypes .agrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px;margin-top:10px}
#archetypes .arch{border:1px solid var(--line);border-radius:10px;padding:8px 12px;background:#1b2330}
#archetypes .arch.main{border:2px solid var(--core);background:#162235}
#archetypes .arch .ahead{font-weight:700}
#archetypes .arch .aen{color:var(--muted);font-size:12.5px}
#archetypes .arch .amain{color:var(--core);font-size:12.5px;font-weight:700}
#archetypes .arch ul{margin:4px 0 0;padding-left:18px;font-size:13.5px}
#archetypes .anote{color:var(--muted);font-size:12.5px;margin-top:8px}
.stl{font-size:11.5px;color:#b8c4d6;margin:-2px 2px 4px;line-height:1.3}
.stl b{color:#87e9b4}.stl.few b{color:var(--muted);font-weight:600}
.achips{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:3px;margin-top:5px}
.achips button{border:1px solid var(--line);background:#1b2330;border-radius:6px;padding:2px 0;font-size:10.5px;
  display:flex;align-items:center;justify-content:center;gap:0;min-height:20px;min-width:0;color:var(--muted);overflow:hidden}
.achips button .m.ms{margin:0;width:11px;height:11px;vertical-align:middle}
.achips button.on{background:#1d3728;border-color:#2e9e5b;color:#87e9b4;font-weight:700}
.achips button.main{box-shadow:0 0 0 2px #2e9e5b}
.achips button.best{background:#2a1739;border-color:#8e2bd6;color:#b887e8;font-weight:700;animation:bestpulse 1.6s ease-in-out infinite}
.achips button.best.main{box-shadow:0 0 0 2px #8e2bd6}
@keyframes bestpulse{0%,100%{box-shadow:0 0 0 1px #8e2bd6aa}50%{box-shadow:0 0 0 3px #c77dffcc}}
@keyframes bestglow{0%,100%{border-color:#8e2bd6;box-shadow:0 0 0 3px #8e2bd655}50%{border-color:#5e238b;box-shadow:0 0 0 6px #c77dff88}}
.tile.a-best{outline:3px solid #8e2bd6;outline-offset:1px;animation:bestglow 1.6s ease-in-out infinite}
.tile.a-best .abadge,.mtile.lv-best .abadge{display:block;background:#7b2fbf}
.abadge{position:absolute;top:6px;right:6px;border-radius:999px;padding:2px 8px;font-size:11.5px;font-weight:700;
  color:#fff;background:#1f7a45;box-shadow:0 1px 3px rgba(0,0,0,.35);display:none}
.tile.a-main .abadge,.mtile.lv-arch .abadge{display:block}
.tile.a-main{outline:3px solid #2e9e5b;outline-offset:1px}
#archetypes .arch .adet{font-size:12.5px;margin-top:2px;color:var(--muted)}
#archetypes .arch.det{border:2px solid #2e9e5b;background:#183521}
#archetypes .arch .adet b{color:#87e9b4}
#live{display:none;background:#151b24;border:2px solid #2e9e5b;border-radius:12px;padding:12px 16px;margin-bottom:10px}
#live.show{display:block}
#live .lhead{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center}
#live .lhead h2{margin:0;font-size:18px}
#live .lscores{display:flex;flex-wrap:wrap;gap:6px;font-size:12.5px}
#live .lscores span{border:1px solid var(--line);border-radius:999px;padding:1px 9px;background:#1b2330}
#live .lscores span.main{border-color:#2e9e5b;background:#1d3728;font-weight:700} #live .lscores span.switch{border-color:#3b6fb6;background:#172539;font-weight:600}
#ldeck{display:none;background:#1f7a45;border-color:#1f7a45;color:#fff;font-weight:700}
#ldeck.show{display:inline-block}
#ldeck:disabled{background:#202731;border-color:var(--line);color:var(--muted);opacity:1}
#linfo{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;font-size:12.5px}
#linfo span{background:#182232;border:1px solid var(--line);border-radius:8px;padding:2px 9px}
#linfo span b{color:var(--ink)} #linfo span.cwarn{background:#3a1818;border-color:#784036;color:#e28d8d;font-weight:600} #lsummary{display:none;margin-top:10px;border:1px solid var(--line);border-radius:10px;padding:8px 12px;background:#1b2330} #lsummary.show{display:block} #lsummary h4{margin:0 0 6px;font-size:13.5px} #lsummary .sv{display:flex;flex-wrap:wrap;gap:6px;font-size:12.5px} #lsummary .sv span{background:#182232;border:1px solid var(--line);border-radius:8px;padding:2px 9px} #lsummary .sv span b{color:var(--ink)}
#lmap{margin-top:10px;display:none}
#lmap.show{display:block}
#lmap table{border-collapse:collapse;font-size:13px;width:100%}
#lmap th,#lmap td{padding:4px 8px;border-bottom:1px solid #4c5362;text-align:left;vertical-align:top}
#lmap th{font-size:12px;color:var(--muted)}
#lmap tr.main td{background:#183521}
#lmap td.pk b{color:#87e9b4}
#lmap .mnote{font-size:12px;color:var(--muted);margin-top:4px}
.mtile .anames{font-size:11.5px;color:#87e9b4;font-weight:700;margin:0 2px 2px}
#lgame{display:none;margin-top:10px}
#lgame.show{display:block}
#lgame .gtop{font-size:15px;font-weight:700;margin-bottom:6px}
#lgame table{border-collapse:collapse;font-size:13.5px;margin:4px 0 10px}
#lgame th,#lgame td{padding:3px 10px;border-bottom:1px solid #4c5362;text-align:right}
#lgame th{font-size:12px;color:var(--muted)}
#lgame td.l,#lgame th.l{text-align:left}
#lgame tr.land td{background:#202c22}#lgame tr.cast td{font-weight:700;background:#162235}#lgame tr.rem td{background:#372b16}#lgame tr.bomb td{background:#3a1f5c}#lgame .btag{background:#5b1d99;color:#fff;border-radius:6px;padding:0 5px;font-size:11px;font-weight:700}
#lgame .gcols{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:4px 24px}
#lgame .tricks{border-left:4px solid #8e2bd6;background:#261535;border-radius:6px;padding:6px 12px;margin:0 0 10px}
#lgame .tricks h3{margin:0 0 4px;font-size:14px}
#lgame .tricks .tl{display:flex;flex-wrap:wrap;gap:4px 6px;font-size:13px}
#lgame .tricks .tl span{background:#151b24;border:1px solid #553b73;border-radius:8px;padding:1px 8px}
#lgame .tricks .tl span.rem{background:#3c3219;border-color:#e8c97a}
#lgame .tricks .tl.next span{opacity:.75}
#lsignals{display:none;flex-wrap:wrap;gap:6px;margin-top:8px;font-size:12.5px;align-items:center}
#lsignals.show{display:flex}
#lsignals span{border:1px solid var(--line);border-radius:999px;padding:1px 9px;background:#1b2330}
#lsignals span.open{background:#1d3728;border-color:#2e9e5b;font-weight:700}
#lsignals span.maybe{background:#1d2e22;border-color:#9fc5ae}
#lsignals span.contested{background:#361616;border-color:#d68a8a}
#lsignals .snote{flex-basis:100%;color:var(--muted);font-size:12px}
.mtile .rtag{background:#3c3219;color:#f4cc7b;border-radius:6px;padding:0 5px;font-size:11px;font-weight:700}
#live .lmsg{color:var(--muted);margin:8px 0 0;font-size:13.5px}
#live .ltipbox{display:none;margin:10px 0 0;padding:8px 12px;border-left:4px solid #1f7a45;background:#1f2f23;
  border-radius:6px}
#live .ltipbox.show{display:block}
#live .ltipbox h3{margin:0;font-size:14px}
#live .ltips{margin:4px 0 0;padding-left:20px;font-size:13px;color:#b8c4d6}
.mgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px;margin-top:10px}
.mtile{background:var(--card);border:3px solid var(--line);border-radius:12px;padding:6px;position:relative}
.mtile.lv-arch{border-color:#2e9e5b;box-shadow:0 0 0 3px #2e9e5b55;background:#173320}
.mtile.lv-color{border-color:#9fc5ae}
.mtile.lv-best{border-color:#8e2bd6;background:#291535;animation:bestglow 1.6s ease-in-out infinite}
.mtile.lv-best .why{color:#b887e8}
.mtile.hint .rank{background:#8e2bd6}
#lhint{display:none;margin:10px 0 0;padding:8px 12px;border:2px solid #8e2bd6;border-radius:10px;background:#291636;
  color:#b985eb;font-size:14px;animation:bestglow 1.6s ease-in-out infinite}
#lhint.show{display:block}
#lhint b{color:#b887e8}
#lhint div+div{margin-top:3px}
@media (prefers-reduced-motion:reduce){.achips button.best,.tile.a-best,.mtile.lv-best,#lhint{animation:none}}
.mtile.c-neverplay img{filter:grayscale(.75)}
.mtile img{width:100%;display:block;border-radius:8px;cursor:zoom-in;aspect-ratio:488/680;background:#202731}
.mtile .rank{position:absolute;top:-9px;left:-9px;background:#3be3d0;color:#05211e;border-radius:999px;width:24px;
  height:24px;font-size:12px;font-weight:700;display:flex;align-items:center;justify-content:center;z-index:2}
.mtile .pts{color:var(--muted);font-size:11.5px;white-space:nowrap}
.mtile .why{font-size:11.5px;color:#87e9b4;font-weight:700;margin:0 2px 2px}
.mtile .why.syn{color:#7fcbf1}
.mtile.c-matchwinner .badge{background:#8e2bd6}.mtile.c-splashworthy .badge{background:#e0a800;color:#2d2100}.mtile.c-mustplay .badge{background:#2e9e5b}
.mtile.c-playable .badge{background:#3f8f9a}.mtile.c-filler .badge{background:#6b7d99}.mtile.c-neverplay .badge{background:#8b2f2f}
#setview{display:none;position:fixed;inset:0;z-index:12;background:var(--bg);flex-direction:column}
#setview.show{display:flex}
#setview .sbar{padding:10px 20px;background:#151b24;border-bottom:1px solid var(--line);display:flex;flex-wrap:wrap;gap:8px 12px;
  align-items:center}
#setview .sbar input[type=text]{width:70px;font:inherit;padding:6px 8px;border-radius:8px;border:1px solid var(--line);
  text-transform:uppercase}
#setview .sbar input[type=search]{flex:1;min-width:180px;font:inherit;padding:6px 10px;border-radius:8px;border:1px solid var(--line)}
#setview .sbody{flex:1;overflow:auto;padding:4px 20px 40px}
#setview .snote{color:var(--muted);font-size:13px;margin-top:10px}
.err{background:#1b2330;border:1px solid #892c25;color:#ee8981;border-radius:10px;padding:12px 16px;margin:10px 0;display:none}
/*SYMBOL_CSS*//*THEME_CSS*/
</style></head><body>
<header class="bar">
  <h1>Draft-Helper</h1>
  <div class="counts" id="counts"></div>
  <div class="sizes" id="sizes"></div>
  <label class="filter">Karten zeigen
    <select id="catfilter" title="Blendet Karten anderer Kategorien aus"></select></label>
  <div class="spacer"></div>
  <label>Spiele pro Modus <select id="sims"></select></label>
  <button class="btn" id="setbtn" title="Alle Karten eines Sets: Kategorie und Archetypen vorab festlegen">Set-Karten bewerten</button>
  <button class="btn" id="export" title="Deckliste der Varianten zum Kopieren oder Speichern">Deckliste exportieren</button>
  <button class="btn primary" id="go">Simulieren</button>
  <span class="dk" id="dk" title="Kampf der Varianten gegen ein Gegnerdeck, ohne vorher den Goldfish zu simulieren">
    <select id="dkenemy" title="Gegnerdecks im Ordner enemydecks"></select>
    <select id="dkcount" title="Kämpfe je Deck und Modus (On the Play und On the Draw)"><!--DK_COUNTS--></select>
    <button class="btn" id="dkgo">Kampf ohne Goldfish</button></span>
  <button class="btn" id="quit" title="Draft-Helper beenden">Beenden</button>
</header>
<main>
  <div class="help"><b>So geht's:</b> Ordne unter jeder Karte zu (<b>Core</b>, <b>Splash</b>, <b>NoSplash</b> oder
    <b>Aus</b>), wähle bei Bedarf eine <b>Kategorie</b> und stelle oben die Standardländer ein. Danach auf
    <b>Simulieren</b> klicken. Alle Regeln (Zuordnung, Kategorien, Deckvorschlag, Übersichten):
    <a href="/howitworks.html#hiw-drafthelper" target="_blank">So funktioniert es</a>.</div>
  <section id="live"><div class="lhead"><h2 id="lhead">Live-Draft</h2>
      <label class="filter">Archetyp <select id="lmanual" title="Automatisch erkennen oder selbst festlegen"></select></label>
      <div class="lscores" id="lscores"></div>
      <button class="btn" id="ldeck" title="Schreibt das in Arena abgegebene Deck (Deck und Sideboard) in die Kartenpool-Datei">Deck + Sideboard übernehmen</button></div>
    <div id="lhint" title="Karten ab Must Play, deren bester Archetyp (lila Knopf unter der Karte) dein Archetyp ist oder nahe dran (höchstens 3 Punkte hinter dem besten)"></div>
    <div id="linfo"></div><div id="lsummary"></div>
    <div id="lsignals" title="Offene Farben: starke Karten (Must Play oder höher), die zurückkommen oder spät im Pack liegen; umkämpft: starke Karten, die andere genommen haben"></div>
    <div id="lmap"></div>
    <div id="lgame"></div>
    <div class="lmsg" id="lmsg"></div>
    <div class="mgrid" id="lpack"></div>
    <div class="ltipbox" id="ltipbox"><h3 id="ltiphead"></h3><ul class="ltips" id="ltips"></ul></div>
    <div class="lmsg">Reihenfolge: Kategorie (★ 4, MP 3, ohne 1,5, Fi 1, NP immer 0) + 3, wenn die Karte dem
      Archetyp zugeordnet ist (grün), + 4, wenn er ihr bester ist (lila), sonst + 1, wenn ihre Farben passen (hellgrün), + Synergie mit deinen Picks (bis 2). Archetyp: aus deinen Picks
      (Farben, Zuordnung, Kategorien), siehe <a href="/howitworks.html#hiw-live" target="_blank">So funktioniert es</a>.
      Die Picks landen in der Kartenpool-Datei, die Karten unten zeigen den Pool. <b>Aus</b> an einem Pick legt ihn ins Sideboard: Er zählt nicht mehr zum Plan; läge ein anderer Archetyp mit dem Sideboard vorn, steht oben „↔ Wechsel möglich“.</div></section>
  <details class="help" id="archetypes" open><summary id="archtitle">Archetypen</summary>
    <div class="agrid" id="archlist"></div>
    <div class="anote">Hervorgehoben: der Archetyp deiner Core-Farben (die zwei Farben mit den meisten Core-Karten,
      ohne Länder; mehrfarbige zählen für jede ihrer Farben).</div></details>
  <div class="err" id="err"></div>
  <div class="layout">
    <aside class="side"><h3>Übersicht nach Farbe</h3><div id="overview"></div>
      <h3 style="margin-top:18px">Mana-Kurve</h3><div id="curve" class="curve"></div>
      <h3 style="margin-top:18px">Mana-Kurve nach Farben</h3>
      <div class="cc-controls">
        <label>Variante <select id="ccvar"><option value="splash">Splash</option>
          <option value="nosplash">NoSplash</option></select></label>
        <label>Ansicht <select id="ccmode">
          <option value="stacked">Mehrfarbige gesondert</option>
          <option value="percolor">Je Farbe (Mehrfarbige in jeder Farbe)</option></select></label>
      </div>
      <div id="colorcurve" class="colorcurve"></div>
      <h3 style="margin-top:18px">Farben und Quellen</h3>
      <div class="cc-controls"><label>Variante <select id="fqvar"><option value="splash">Splash</option>
          <option value="nosplash">NoSplash</option></select></label></div>
      <div id="colorsrc"></div>
      <h3 style="margin-top:18px">Kartentypen je Variante</h3><div id="types"></div></aside>
    <div>
      <div class="toolbar">
        <input type="search" id="search" placeholder="Karte suchen (Name oder englischer Typ, z. B. Creature, Instant, Land)">
        <label>Sortierung <select id="sort">
          <option value="mv">Manawert</option><option value="name">Name</option><option value="color">Farbe</option>
          <option value="mark">Zuordnung</option><option value="cat">Kategorie</option></select></label>
      </div>
      <div class="suggestbar">
        <label>Zielgröße <input type="number" id="target" value="40" min="10" max="200"
          title="Kartenzahl je Variante, alle Länder eingerechnet"> Karten</label>
        <span class="colpick" title="Farben, die im Deckvorschlag gespielt werden">Farben:
          <label><input type="checkbox" value="W"> W</label><label><input type="checkbox" value="U"> U</label>
          <label><input type="checkbox" value="B"> B</label><label><input type="checkbox" value="R"> R</label>
          <label><input type="checkbox" value="G"> G</label></span>
        <button class="btn" id="propose" title="Baut aus den Kategorien ein eigenes Deck mit Ländern">Deckvorschlag erstellen</button>
        <label title="Simuliert den Deckvorschlag als weitere Variante neben Splash und NoSplash"><input type="checkbox"
          id="simprop"> mitsimulieren</label>
        <button class="btn" id="suggest" title="Setzt die Zuordnung Core/Splash/NoSplash nach den Kategorien und füllt mit Filler auf">Zuordnung nach Kategorien setzen</button>
        <button class="btn" id="lands" title="Setzt Standardländer je Gruppe und ordnet passende Nicht-Standardländer zu (nach der aktuellen Zuordnung)">Länder empfehlen</button>
        <button class="btn" id="undo" style="display:none">↶ Rückgängig</button>
        <span class="hint">Deckvorschlag: eigenes Deck aus den Kategorien in den gewählten Farben, mit Ländern auf die
          Faustregel aufgefüllt; die Zuordnung bleibt unverändert. MustPlay und Filler nur in den gewählten Farben,
          Matchwinner und Splashworthy auch außerhalb.</span>
      </div>
      <div class="notice" id="proposal"></div>
      <div class="notice" id="notice"></div>
      <h2 style="margin-top:0">Standardländer <small>(Menge je Gruppe – auch Länder, die nicht im Pool sind, lassen sich hinzufügen)</small></h2>
      <div class="basics" id="basics"></div>
      <div id="nonbasics"></div>
      <div id="sections"></div>
    </div>
  </div>
</main>
<div id="overlay"><div class="box"><div class="spin"></div><b>Simulation läuft …</b>
  <div id="ovmsg" style="margin-top:8px"></div><div id="ovtime" style="color:var(--muted);margin-top:4px"></div></div></div>
<div id="lightbox"><img alt=""></div>
<div id="exportbox"><div class="xbox"><div class="xhead"><b style="font-size:17px">Deckliste exportieren</b>
  <button class="btn" id="xclose">Schließen</button></div>
  <p class="xnote">Format wie beim Import in MTG Arena und MTGO (Abschnitte Deck und Sideboard). Das Deck besteht aus
    Core plus der Gruppe der Variante samt Standardländern; Sideboard sind alle übrigen Karten aus Deck und Sideboard der Datei.</p>
  <div class="xcols" id="xcols"></div></div></div>
<div id="setview"><div class="sbar"><b>Set-Karten bewerten</b>
  <label>Set <input type="text" id="setcode" maxlength="6"></label><button class="btn" id="setload">Laden</button>
  <input type="search" id="setsearch" placeholder="Karte suchen (Name oder Typ)">
  <label class="filter">Zeigen <select id="setfilter"><option value="">Alle Karten</option>
    <option value="nocat">Ohne Kategorie</option><option value="noarch">Ohne Archetyp</option>
    <option value="W">Weiß</option><option value="U">Blau</option><option value="B">Schwarz</option>
    <option value="R">Rot</option><option value="G">Grün</option><option value="M">Mehrfarbig</option>
    <option value="C">Farblos</option></select></label>
  <button class="btn" id="setclose">← Zurück zu den Karten</button></div>
  <div class="sbody"><div class="snote" id="setnote">Kategorie und Archetypen gelten je Kartenname für jeden
    Pool und den Live-Draft (Dateien kartenbewertung.json und kartenarchetypen.json).</div>
    <div class="mgrid" id="setgrid"></div></div></div>
<div id="results"><div class="rbar"><button class="btn" id="back">← Zurück zu den Karten</button>
  <span id="rnote" style="color:var(--muted)"></span></div><iframe id="frame" title="Bericht"></iframe></div>
<script>
const LABEL={core:"Core",splash:"Splash",nosplash:"NoSplash",off:"Aus"};
const SYMBOLS=[];  // vorhandene Original-Manasymbole (vom Server eingesetzt, siehe render_page)
function manaSym(k){if(!SYMBOLS.includes(k))return null;const s=el("span","m ms ms-"+k);s.title="{"+k+"}";return s}
let pool=[], state=[], basics=[], storeKey="", searchQ="", sortKey="mv", proposal=null, colorsFromSave=false;
const $=id=>document.getElementById(id);
const el=(tag,cls,text)=>{const e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e};

const GROUPS=["core","splash","nosplash"];
// Kategorie je Karte (nicht je Kopie), hoechstens eine. Weitere Kategorien: hier einen Eintrag ergaenzen.
const CATS=[
 {key:"matchwinner",abbr:"♛",label:"Matchwinner",hint:"Bombe: entscheidet ein Match allein – kommt immer rein, notfalls als Splash"},
 {key:"splashworthy",abbr:"★",label:"Splashworthy",hint:"Entscheidet Spiele allein – soll auf jeden Fall rein, auch wenn wir die Farbe nicht spielen"},
 {key:"mustplay",abbr:"MP",label:"MustPlay",hint:"Wird auf jeden Fall gespielt, wenn wir diese Farbe spielen"}, {key:"playable",abbr:"Pl",label:"Playable",hint:"Solide, wird meist gespielt, wenn wir diese Farbe spielen, aber nicht zwingend"},
 {key:"filler",abbr:"Fi",label:"Filler",hint:"Füllt das Deck auf, wenn wir die Farbe spielen und nicht splashen"},
 {key:"neverplay",abbr:"NP",label:"NeverPlay",hint:"Zu schlecht oder zu situativ, wird nicht gespielt"}];
let cats={};  // Kartenname -> Kategorie
const catOf=name=>cats[name]||"";
function save(){try{localStorage.setItem(storeKey,JSON.stringify({marks:state.map(t=>t.mark),
  basics:basics.map(b=>GROUPS.map(g=>b[g])),target:+$("target").value||40,colors:chosenColors()}))}catch(e){}}
// Kategorien je Kartenname in der Bewertungsdatei (kartenbewertung.json), fuer jeden Pool gleich
function oldCats(){const out={};try{Object.keys(localStorage).filter(k=>/^draft3:/.test(k)).forEach(k=>{
  const s=JSON.parse(localStorage.getItem(k)||"null");
  if(s&&s.cats&&typeof s.cats==="object")Object.assign(out,s.cats);
  if(s&&s.tags&&typeof s.tags==="object")for(const [n,v] of Object.entries(s.tags))if(Array.isArray(v)&&!out[n])out[n]=v[0]})}
  catch(e){}return out}
async function loadRatings(){const keys=new Set(CATS.map(c=>c.key));
  let r=null;const old=oldCats();
  try{r=Object.keys(old).length?await api("/api/ratings/import",{cats:old}):await (await fetch("/api/ratings")).json()}
  catch(e){}
  if(r&&r.ok&&Object.keys(old).length)try{Object.keys(localStorage).filter(k=>/^draft3:/.test(k)).forEach(k=>{
    const s=JSON.parse(localStorage.getItem(k)||"null");if(!s)return;delete s.cats;delete s.tags;
    localStorage.setItem(k,JSON.stringify(s))})}catch(e){}  // einmal uebernommen, danach gilt nur die Datei
  cats={};if(r&&r.ratings)for(const [n,k] of Object.entries(r.ratings))if(keys.has(k))cats[n]=k}
function storeRating(name,key){api("/api/rating",{name,cat:key||""}).then(r=>{
  if(!r||!r.ok)showErr("Bewertung nicht gespeichert: "+((r&&r.error)||"Fehler"))}).catch(()=>{})}
function restore(){try{const s=JSON.parse(localStorage.getItem(storeKey)||"null");if(!s)return;
  if(Array.isArray(s.marks)&&s.marks.length===state.length&&s.marks.every(m=>m in LABEL))s.marks.forEach((m,i)=>state[i].mark=m);
  if(Number.isInteger(+s.target)&&s.target>=10&&s.target<=200)$("target").value=s.target;
  if(Array.isArray(s.colors)){setColors(s.colors);colorsFromSave=true}
  if(Array.isArray(s.basics)&&s.basics.length===basics.length)
    s.basics.forEach((v,i)=>GROUPS.forEach((g,k)=>{const n=+v[k];if(Number.isInteger(n)&&n>=0&&n<=40)basics[i][g]=n}))}catch(e){}}
function buildBasics(){
  const box=$("basics");box.textContent="";
  for(const b of basics){
    const d=el("div","bl");
    if(b.image){const im=el("img");im.src=b.image;im.alt=b.name;im.loading="lazy";
      im.onclick=()=>{$("lightbox").querySelector("img").src=b.large||b.image;$("lightbox").classList.add("show")};d.appendChild(im)}
    const r=el("div","bn");r.appendChild(el("b",null,b.name));
    r.appendChild(el("div","pooln",b.pool?"Im Pool: "+b.pool:"Nicht im Pool"));
    for(const g of GROUPS){
      const row=el("div","step");row.appendChild(el("span","lab "+g,LABEL[g]));
      const minus=el("button",null,"−"),val=el("span","val",String(b[g])),plus=el("button",null,"+");
      const set=n=>{b[g]=Math.max(0,Math.min(40,n));val.textContent=b[g];summary();save()};
      minus.onclick=()=>set(b[g]-1);plus.onclick=()=>set(b[g]+1);
      row.append(minus,val,plus);r.appendChild(row)}
    d.appendChild(r);box.appendChild(d)}
}

// Nicht-Standardlaender stehen in einem eigenen Bereich direkt unter den Standardlaendern. Die Reihenfolge in
// state bleibt die des Pools (Deck, Sideboard), weil der gespeicherte Stand und die Anfragen sie benutzen.
function build(){
  state=[];const box=$("sections");box.textContent="";const nb=$("nonbasics");nb.textContent="";
  const grids={};
  const section=(parent,key,title,cards,note)=>{
    if(!cards.length)return;
    const h=el("h2",null,title+" ");
    const n=cards.reduce((m,c)=>m+c.qty,0);
    h.appendChild(el("small",null,"("+n+(n===1?" Karte":" Karten")+(note||"")+")"));
    parent.appendChild(h);grids[key]=el("div","grid");parent.appendChild(grids[key]);
  };
  section(nb,"land","Nicht-Standardländer",pool.filter(c=>c.land),", aus Deck und Sideboard der Datei");
  section(box,"deck","Deck",pool.filter(c=>c.section==="deck"&&!c.land));
  section(box,"sideboard","Sideboard",pool.filter(c=>c.section==="sideboard"&&!c.land));
  for(const c of pool)for(let k=1;k<=c.qty;k++)state.push({card:c,copy:k,mark:c.section==="deck"?"core":"off"});
  restore();buildBasics();
  for(const t of state){t.grid=grids[t.card.land?"land":t.card.section];t.grid.appendChild(tile(t))}
  refresh();
}
function tile(t){
  const d=el("div","tile");t.node=d;
  const w=el("div","imgw");
  if(t.card.image){const im=el("img");im.src=t.card.image;im.alt=t.card.name;im.loading="lazy";
    im.onclick=()=>{$("lightbox").querySelector("img").src=t.card.large||t.card.image;$("lightbox").classList.add("show")};
    w.appendChild(im)}
  else w.appendChild(el("div","ph",t.card.name));
  t.badge=el("div","badge");w.appendChild(t.badge);
  d.appendChild(w);
  const cap=el("div","cap");cap.appendChild(el("b",null,t.card.name));
  if(t.card.qty>1)cap.appendChild(el("span",null,t.copy+"/"+t.card.qty));
  d.appendChild(cap);
  const stl=statLine(cardstats[t.card.name]);if(stl)d.appendChild(stl);
  const seg=el("div","seg");
  for(const m of ["core","splash","nosplash","off"]){
    const b=el("button",null,LABEL[m]);b.dataset.m=m;b.onclick=()=>{t.mark=m;paint(t);summary();save();liveSide()};seg.appendChild(b)}
  d.appendChild(seg);
  const sel=el("select","catsel");sel.title="Kategorie dieser Karte (gilt für alle Kopien)";
  const o0=el("option",null,"Kategorie: –");o0.value="";sel.appendChild(o0);
  for(const c of CATS){const o=el("option",null,c.abbr+" "+c.label);o.value=c.key;o.title=c.hint;sel.appendChild(o)}
  sel.onchange=()=>setCat(t.card.name,sel.value);t.sel=sel;d.appendChild(sel);
  t.ab=el("div","abadge","Archetyp");w.appendChild(t.ab);
  t.chips=archChips(t.card);if(t.chips)d.appendChild(t.chips);
  paint(t);return d;
}
function paint(t){
  const k=catOf(t.card.name),c=CATS.find(x=>x.key===k),f=$("catfilter").value;
  const hidden=(f&&(f==="none"?k:k!==f))||(searchQ&&!((t.card.name+" "+(t.card.type||"")).toLowerCase().includes(searchQ)));
  const isBest=!!mainArch()&&cardbest[t.card.name]===mainArch();
  t.node.className="tile m-"+t.mark+(k?" c-"+k:"")+(mainArch()&&(cardarch[t.card.name]||[]).includes(mainArch())?" a-main":"")+(isBest?" a-best":"");
  if(t.ab)t.ab.textContent=isBest?"Bester Archetyp":"Archetyp";
  if(t.chips)paintChips(t.chips,t.card);
  t.badge.textContent=c?c.abbr+" "+c.label:"";t.badge.style.display=c?"":"none";
  t.sel.value=k;
  t.node.querySelectorAll(".seg button").forEach(b=>b.classList.toggle("on",b.dataset.m===t.mark));
  t.node.style.display=hidden?"none":""}
function setCat(name,key){
  if(key)cats[name]=key;else delete cats[name];
  state.filter(t=>t.card.name===name).forEach(paint);summary();save();storeRating(name,key);renderAux()}
function refresh(){state.forEach(paint);summary()}
function summary(){
  const n={core:0,splash:0,nosplash:0,off:0};state.forEach(t=>n[t.mark]++);
  basics.forEach(b=>GROUPS.forEach(g=>n[g]+=b[g]));
  const c=$("counts");c.textContent="";
  for(const m of ["core","splash","nosplash","off"])c.appendChild(el("span","chip "+m,LABEL[m]+" "+n[m]));
  for(const cat of CATS){const k=state.filter(t=>catOf(t.card.name)===cat.key).length;
    if(k)c.appendChild(el("span","chip cat "+cat.key,cat.abbr+" "+cat.label+" "+k))}
  const a=n.core+n.splash,b=n.core+n.nosplash,s=$("sizes");s.textContent="";
  s.appendChild(document.createTextNode("Splash-Variante: "));s.appendChild(el("b",null,a+" Karten"));
  s.appendChild(document.createTextNode(" · NoSplash-Variante: "));s.appendChild(el("b",null,b+" Karten"));
  if(a!==b)s.appendChild(el("span","warn","  – unterschiedlich groß"));
  overview();curve();typeOverview();renderColorCurve();scheduleColors();scheduleSynergy();renderArchetypes();scheduleDetect();
}
// Archetypen des Sets (components/archetypes.py); Hauptfarben wie archetypes.main_pair, aus den Core-Karten
const PAIRS=["WU","UB","BR","RG","GW","WB","UR","BG","RW","UG"],COLOR_DE={W:"Weiß",U:"Blau",B:"Schwarz",R:"Rot",G:"Grün"};
let archetypes=null;
function mainPair(counts){
  const top=[...WUBRG].filter(c=>(counts[c]||0)>0).sort((a,b)=>counts[b]-counts[a]||WUBRG.indexOf(a)-WUBRG.indexOf(b)).slice(0,2);
  if(top.length<2)return null;
  const [a,b]=top.sort((x,y)=>WUBRG.indexOf(x)-WUBRG.indexOf(y));
  return PAIRS.includes(a+b)?a+b:b+a;
}
function renderArchetypes(){
  const box=$("archetypes");if(!archetypes){box.style.display="none";return}
  box.style.display="block";
  $("archtitle").textContent="Archetypen von "+archetypes.set;
  const counts={};
  state.forEach(t=>{if(t.mark==="core"&&!t.card.land)(t.card.colors||[]).forEach(c=>counts[c]=(counts[c]||0)+1)});
  const pair=mainPair(counts),list=$("archlist");list.textContent="";
  for(const a of archetypes.list){
    const d=el("div","arch"+(a.colors===pair?" main":"")),h=el("div","ahead");
    [...a.colors].forEach(c=>{const s=manaSym(c);if(s)h.appendChild(s)});
    h.append(" "+a.name);d.appendChild(h);
    d.appendChild(el("div","aen",[...a.colors].map(c=>COLOR_DE[c]).join("/")));
    if(a.colors===pair)d.appendChild(el("div","amain","passt zu deinen Core-Farben"));
    const sc=poolDetect&&poolDetect.scores.find(s=>s.colors===a.colors);
    if(sc&&(sc.assigned||poolDetect.main===a.colors)){const x=el("div","adet");
      if(poolDetect.main===a.colors){d.classList.add("det");x.appendChild(el("b",null,"Erkannt: "))}
      x.append(sc.assigned+" Core-Karten zugeordnet, "+sc.score+" Punkte");d.appendChild(x)}
    const ul=el("ul");a.tips.forEach(t=>ul.appendChild(el("li",null,t)));d.appendChild(ul);
    list.appendChild(d)}
}
// Farben und Quellen: gerechnet auf dem Server (components/landadvice.py, wie Land-Empfehlung und Bericht)
let colorTimer=null,colorData=null;
function scheduleColors(){clearTimeout(colorTimer);colorTimer=setTimeout(loadColors,200)}
// Synergiewert je Variante vom Server (components/synergy.py, dieselbe Rechnung wie im Bericht)
let synData=null,synTimer=null;
function scheduleSynergy(){clearTimeout(synTimer);synTimer=setTimeout(loadSynergy,200)}
async function loadSynergy(){
  try{const r=await api("/api/synergy",{marks:marksPerCard(),basics:basicsBody(),cats});
    if(r.ok){synData=r.variants;typeOverview()}}catch(e){}
}
async function loadColors(){
  try{const r=await api("/api/colors",{marks:marksPerCard(),basics:basicsBody(),cats});if(r.ok){colorData=r;renderColors()}}
  catch(e){}
}
function renderColors(){
  const box=$("colorsrc");box.textContent="";if(!colorData)return;
  const vs=colorData.variants,sel=$("fqvar");
  sel.parentNode.style.display=vs.length>1?"":"none";
  const v=vs.length>1?(vs.find(x=>x.key===sel.value)||vs[0]):vs[0];
  if(!v.rows.length){box.appendChild(el("div","note","Keine farbigen Karten oder Quellen in dieser Variante."));return}
  const tb=el("table"),hr=el("tr");
  [["Farbe","l",""],["Symbole","","Farbsymbole, die die Karten zwingend verlangen ({R}{R} zählt 2, Hybrid nicht)"],
   ["Karten","","Karten, die die Farbe zwingend verlangen"],["Quellen","","Standardländer der Variante und zugeordnete Nicht-Standardländer"],
   ["Ø pünktlich","","Chance, die Farbsymbole einer Karte bis Runde = Manawert zu haben (Play), gemittelt über die Karten der Farbe"]]
    .forEach(([t,cls,tip])=>{const h=el("th",cls||null,t);if(tip)h.title=tip;hr.appendChild(h)});
  const th=el("thead");th.appendChild(hr);tb.appendChild(th);
  const body=el("tbody");
  for(const r of v.rows){
    const tr=el("tr"),lab=el("td","l");
    lab.appendChild(manaSym(r.color)||el("span","csym",r.color));lab.append(COLOR_NAME[r.color]);tr.appendChild(lab);
    tr.appendChild(el("td",r.pips?null:"z",r.pips?String(r.pips):"·"));
    tr.appendChild(el("td",r.cards?null:"z",r.cards?String(r.cards):"·"));
    const src=el("td",r.sources?null:"z",r.sources?String(r.sources):"0");
    if(r.nonbasic){src.appendChild(el("small",null," ("+r.nonbasic+" NS)"));src.title="davon "+r.nonbasic+" Nicht-Standardländer"}
    tr.appendChild(src);
    const p=r.avg;
    const pc=el("td",p===null?"z":p>=0.9?"good":p>=0.8?"warn":"bad",p===null?"–":Math.round(p*100)+" %");
    if(r.worst)pc.title="Am knappsten: "+r.worst.name+" ("+Math.round(r.worst.p*100)+" %)";
    tr.appendChild(pc);body.appendChild(tr);
  }
  tb.appendChild(body);box.appendChild(tb);
  box.appendChild(el("div","note",v.label+": "+v.deck+" Karten. NS = Nicht-Standardländer. Ø pünktlich wie in der "+
    "Farbverteilung des Berichts; Ampel grün ab 90 %, gelb ab 80 %. Mit der Maus über dem Wert: die knappste Karte."));
}
// Mana-Kurve: Nichtland-Karten je Manawert, Splash- und NoSplash-Variante nebeneinander
function curve(){
  const B=7,cnt={splash:Array(B).fill(0),nosplash:Array(B).fill(0)},sum={splash:0,nosplash:0},num={splash:0,nosplash:0};
  for(const t of state){if(t.card.land||t.mark==="off")continue;const i=Math.min(Math.round(t.card.mv),B-1);
    for(const g of ["splash","nosplash"])if(t.mark==="core"||t.mark===g){cnt[g][i]++;sum[g]+=t.card.mv;num[g]++}}
  const max=Math.max(1,...cnt.splash,...cnt.nosplash),box=$("curve");box.textContent="";
  const bars=el("div","bars");
  for(let i=0;i<B;i++){
    const col=el("div","bcol"),pair=el("div","pair");
    for(const g of ["splash","nosplash"]){
      const v=cnt[g][i],w=el("div","bw"),bar=el("div","bar "+g);
      bar.style.height=Math.round(v/max*72)+"px";bar.title=(g==="splash"?"Splash":"NoSplash")+": "+v+" Karten";
      w.append(el("span","bv",v?String(v):""),bar);pair.appendChild(w)}
    col.append(pair,el("div","bx",i===B-1?(B-1)+"+":String(i)));bars.appendChild(col)}
  box.appendChild(bars);
  const avg=g=>num[g]?(sum[g]/num[g]).toFixed(2).replace(".",","):"–";
  const lg=el("div","legend");
  const i1=el("i");i1.style.background="var(--splash)";const i2=el("i");i2.style.background="var(--nosplash)";
  lg.append(i1,"Splash-Variante: "+num.splash+" Karten, Ø Manawert "+avg("splash"),document.createElement("br"),
            i2,"NoSplash-Variante: "+num.nosplash+" Karten, Ø Manawert "+avg("nosplash"),document.createElement("br"),
            "ohne Länder; Manawert 6+ zusammengefasst");
  box.appendChild(lg);
}
// BEGIN colorCurve
// Mana-Kurve nach Farben fuer eine Variante. mode "stacked": mehrfarbige Karten bilden ein eigenes Segment "M" (jede
// Karte steht genau einmal); "percolor": eine mehrfarbige Karte zaehlt bei jeder ihrer Farben (Balken nebeneinander).
const CURVE_BUCKETS=7;
const WUBRG="WUBRG";
function colorCurve(copies,variant,mode){
  const keys=mode==="stacked"?["W","U","B","R","G","M","C"]:["W","U","B","R","G","C"];
  const buckets=[];
  for(let i=0;i<CURVE_BUCKETS;i++){const b={};keys.forEach(k=>{b[k]=0});buckets.push(b)}
  const pairs={};let total=0,multi=0,colorless=0;
  for(const c of copies){
    if(c.land||c.mark==="off"||(c.mark!=="core"&&c.mark!==variant))continue;
    const i=Math.min(Math.round(c.mv||0),CURVE_BUCKETS-1);
    const cols=(c.colors||[]).filter(x=>WUBRG.includes(x)).sort((a,b)=>WUBRG.indexOf(a)-WUBRG.indexOf(b));
    total++;
    if(!cols.length){buckets[i].C++;colorless++}
    else if(cols.length===1){buckets[i][cols[0]]++}
    else{
      multi++;const key=cols.join("/");pairs[key]=(pairs[key]||0)+1;
      if(mode==="stacked")buckets[i].M++;else cols.forEach(x=>{buckets[i][x]++});
    }
  }
  let max=1;
  for(const b of buckets){
    const h=mode==="stacked"?keys.reduce((t,k)=>t+b[k],0):Math.max(...keys.map(k=>b[k]));
    if(h>max)max=h;
  }
  return {buckets,keys,pairs,total,multi,colorless,max};
}
// Kacheln der Seite -> Eingabe von colorCurve
function colorCopiesOf(tiles){
  return tiles.map(x=>({colors:x.card.colors||[],mv:x.card.mv||0,mark:x.mark,land:!!x.card.land}));
}
// END colorCurve
const COLOR_HEX={W:"#f1e7b8",U:"#3b82d6",B:"#76707f",R:"#d6453b",G:"#3f9b4f",M:"#d9a400",C:"#b7bcc6"};
const COLOR_NAME={W:"Weiß",U:"Blau",B:"Schwarz",R:"Rot",G:"Grün",M:"Mehrfarbig",C:"Farblos"};
function renderColorCurve(){
  const variant=$("ccvar").value,mode=$("ccmode").value;
  const r=colorCurve(colorCopiesOf(state),variant,mode);
  const box=$("colorcurve");box.textContent="";
  const H=84,bars=el("div","ccbars");
  for(let i=0;i<CURVE_BUCKETS;i++){
    const col=el("div","cccol"),stack=el("div","ccstack "+mode);
    let sum=0;
    for(const k of r.keys){
      const v=r.buckets[i][k];if(!v)continue;
      sum+=v;
      const seg=el("div","ccseg");seg.style.background=COLOR_HEX[k];
      seg.style.height=Math.max(3,Math.round(v/r.max*H))+"px";
      seg.title=COLOR_NAME[k]+": "+v+(v===1?" Karte":" Karten")+(k==="M"?" (eine Karte, mehrere Farben)":"");
      stack.appendChild(seg);
    }
    col.append(el("div","cctop",mode==="stacked"&&sum?String(sum):""),stack,
      el("div","ccx",i===CURVE_BUCKETS-1?(CURVE_BUCKETS-1)+"+":String(i)));
    bars.appendChild(col);
  }
  box.appendChild(bars);
  const leg=el("div","ccleg");
  for(const k of r.keys){const item=el("span");const dot=el("i");dot.style.background=COLOR_HEX[k];
    item.append(dot,COLOR_NAME[k]+(k==="M"?" (mehrere Farben)":""));leg.appendChild(item)}
  box.appendChild(leg);
  const note=mode==="stacked"
    ?"Jede Karte steht genau einmal im Diagramm (Balkenhöhe = Kartenzahl). Karten mit mehreren Farben bilden das goldene "+
     "Segment „Mehrfarbig“."
    :"Eine mehrfarbige Karte zählt bei jeder ihrer Farben, z. B. eine Karte Grün/Weiß bei Grün und bei Weiß. Die Balken "+
     "ergeben deshalb zusammen mehr als die Kartenzahl.";
  box.appendChild(el("div","ccnote",note));
  const pairs=Object.entries(r.pairs).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0]))
    .map(([k,n])=>k.split("/").map(c=>COLOR_NAME[c]).join("/")+" "+n);
  const info=r.total+" Nichtland-Karten in der Variante, davon "+r.multi+" mehrfarbig und "+r.colorless+" farblos."+
    (pairs.length?" Mehrfarbig: "+pairs.join(" · ")+".":"");
  box.appendChild(el("div","ccnote",info));
}
// BEGIN typeCounts
const FLOW_KINDS=["draw","search","surveil","scry","explore","mill_self","mill_opp"];
// Zaehlt je Variante (Core + Splash bzw. Core + NoSplash) Kopien nach Typ. copies: {kinds, mark, empower, points};
// basics: {core, splash, nosplash} je Standardland (zaehlen als Land und Karte, nie als Nicht-Standardland).
function typeCounts(copies, basics){
  const rows=["creature","instant","sorcery","land","nonbasic_land","artifact","enchantment","planeswalker","spacecraft"];
  const out={splash:{},nosplash:{}};
  for(const g of ["splash","nosplash"]){
    const o=out[g];rows.forEach(r=>{o[r]=0});o.cards=0;o.empower=0;o.points=0;o.flow=0;o.prepared=0;
    o.flash=0;o.deathtouch=0;o.removal=0;o.removal_points=0;o.ramp=0;o.gy=0;o.gy_points=0;o.gy_enabler=0;
    FLOW_KINDS.forEach(k=>{o["flow_"+k]=0});
    for(const c of copies){
      if(c.mark!=="core"&&c.mark!==g)continue;
      o.cards++;
      c.kinds.forEach(k=>{if(k in o)o[k]++});
      if(c.empower){o.empower++;o.points+=c.points}
      if(c.prepared)o.prepared++;
      if(c.flash)o.flash++;
      if(c.ramp)o.ramp++;
      if(c.gy){o.gy++;o.gy_points=Math.round((o.gy_points+c.gy)*100)/100}
      if(c.gy_enabler)o.gy_enabler++;
      if(c.deathtouch)o.deathtouch++;
      if(c.removal){o.removal++;o.removal_points=Math.round((o.removal_points+c.removal)*100)/100}
      const fl=c.flow||[];
      if(fl.length){o.flow++;fl.forEach(k=>{if(("flow_"+k) in o)o["flow_"+k]++})}
    }
    for(const b of basics){const n=b.core+b[g];o.land+=n;o.cards+=n}
  }
  return out;
}
// Kacheln der Seite -> Eingabe von typeCounts (alle gezaehlten Felder muessen hier weitergegeben werden)
function copiesOf(tiles){
  return tiles.map(x=>({kinds:x.card.kinds||[],mark:x.mark,empower:!!x.card.empower,
    points:x.card.empower_points||0,flow:x.card.flow||[],...(x.card.prepared?{prepared:true}:{}),
    ...(x.card.flash?{flash:true}:{}),...(x.card.deathtouch?{deathtouch:true}:{}),...(x.card.ramp?{ramp:true}:{}),
    ...(x.card.gy_points?{gy:x.card.gy_points}:{}),...(x.card.gy_enabler?{gy_enabler:true}:{}),
    ...(x.card.removal_points?{removal:x.card.removal_points}:{})}));
}
// Ampel Removal-Punkte: gruen ab 4, gelb ab 2,5 bei 40 Karten (anteilig), wie components/removal.py
function removalLevel(points,cards){const s=(cards||40)/40;return points+1e-9>=4*s?"good":points+1e-9>=2.5*s?"warn":"bad"}
// END typeCounts
const FLOW_LABELS={draw:"Ziehen (Draw)",search:"Suchen (Search)",surveil:"Surveil",scry:"Scry",explore:"Explore",
  mill_self:"Mill: sich selbst",mill_opp:"Mill: Gegner möglich (auch „target player“)"};
const TYPE_ROWS=[["cards","Karten gesamt",""],["creature","Kreaturen",""],["instant","Instants",""],
  ["sorcery","Sorceries",""],["artifact","Artefakte (ohne Kreaturen)",""],["enchantment","Verzauberungen",""],
  ["planeswalker","Planeswalker",""],["land","Länder gesamt","sep"],["nonbasic_land","davon Nicht-Standard-Länder","sub"],
  ["empower","Empower Jace (Karten)","sep"],["points","Σ Loyalty beim Wirken/Betreten","sub"],
  ["flash","Flash (bleibende Karten)","sep"],["deathtouch","Deathtouch",""],
  ["removal","Removal (Karten)","sep"],["removal_points","Σ Removal-Punkte","sub"]];
// Zeilen der Typ-Uebersicht; Kartenfluss-Arten erscheinen nur, wenn eine Karte im Pool sie hat
function typeRows(){
  const rows=TYPE_ROWS.slice();if(pool.some(c=>(c.kinds||[]).includes("spacecraft")))rows.push(["spacecraft","Spacecraft (Karten)","sep"]);
  if(pool.some(c=>c.prepared))rows.push(["prepared","Prepared (Karten)","sep"]);
  if(pool.some(c=>c.ramp))rows.push(["ramp","Manaquellen (Karten)","sep"]);
  if(pool.some(c=>c.gy_points||c.gy_enabler))rows.push(["gy","Friedhof-Interaktion (Karten)","sep"],
    ["gy_points","Σ Friedhof-Punkte","sub"],["gy_enabler","Friedhof-Enabler (Karten)","sub"]);
  const present=FLOW_KINDS.filter(k=>pool.some(c=>(c.flow||[]).includes(k)));
  if(present.length){
    rows.push(["flow","Kartenfluss (Karten)","sep"]);
    present.forEach(k=>rows.push(["flow_"+k,FLOW_LABELS[k],"sub"]));
  }
  return rows;
}
function typeOverview(){
  const t=typeCounts(copiesOf(state),basics);
  const tb=el("table"),head=el("tr");
  head.append(el("th","l",""),el("th",null,"Splash"),el("th",null,"NoSplash"));
  const th=el("thead");th.appendChild(head);tb.appendChild(th);
  const body=el("tbody");
  for(const [key,label,cls] of typeRows()){
    const tr=el("tr",cls==="sep"?"sep":null);
    tr.appendChild(el("td","l"+(cls==="sub"?" sub":""),label));
    const a=t.splash[key],b=t.nosplash[key];
    if(key==="removal_points"){
      for(const [v,g] of [[a,"splash"],[b,"nosplash"]])
        tr.appendChild(el("td",removalLevel(v,t[g].cards)+(a!==b?" diff":""),v.toFixed(1)));
    }else{
      const fmt=v=>key==="gy_points"?v.toFixed(1):String(v);
      tr.appendChild(el("td",a!==b?"diff":null,fmt(a)));
      tr.appendChild(el("td",a!==b?"diff":null,fmt(b)));
    }
    body.appendChild(tr);
  }
  if(synData){
    const SYN={green:"good",yellow:"warn",red:"bad"},a=synData.splash,b=synData.nosplash;
    const tr=el("tr","sep");tr.appendChild(el("td","l","Σ Synergie-Punkte"));
    for(const v of [a,b])tr.appendChild(el("td",SYN[v.level]+(a.score!==b.score?" diff":""),
      v.score.toFixed(1).replace(".",",")));
    tr.title="Wie gut die Karten zusammenpassen (Abschnitt Synergie im Bericht); Ampel grün ab 6, gelb ab 3,5 bei 40 Karten";
    body.appendChild(tr);
    if(a.orphans.length||b.orphans.length){
      const o=el("tr");o.appendChild(el("td","l sub","Ohne Partner"));
      for(const v of [a,b])o.appendChild(el("td","l small",v.orphans.join(", ")||"–"));
      body.appendChild(o);
    }
  }
  tb.appendChild(body);
  const box=$("types");box.textContent="";box.className="types";box.appendChild(tb);
  box.appendChild(el("div","note",
    "Gezählt werden Kopien in der Variante (Core plus Gruppe) einschließlich Standardländern. Artefakte und "+
    "Verzauberungen ohne Kreaturen und Länder; eine Karte kann in mehreren Zeilen stehen. Fett: Unterschied zwischen "+
    "den Varianten. Σ Loyalty: Zahlenwerte von Empower Jace beim Zauber oder Betreten (ohne X, ohne Auslöser). "+
    "Kartenfluss: Karten, die ziehen, suchen, surveilen, scrien oder explorieren; es erscheinen nur Arten, die im Pool "+
    "vorkommen. Empower Jace zählt nicht dazu (eigene Zeile). Prepared: Karten, deren Zauberhälfte als Kopie "+
    "gewirkt werden kann (nur, wenn der Pool solche Karten hat). Flash nur bei bleibenden Karten. Removal-Punkte: "+
    "1 = entfernt jede gegnerische Kreatur (Details unter „So funktioniert es“); Ampel grün ab 4, gelb ab 2,5 "+
    "Punkten bei 40 Karten. Synergie-Punkte: Karten, die von anderen Karten im Deck profitieren, und wie gut das "+
    "erfüllt ist (Ampel grün ab 6, gelb ab 3,5 bei 40 Karten); „Ohne Partner“: Karten, deren Bedarf kaum erfüllt ist."+" Spacecraft: Karten mit dem Untertyp Spacecraft (zählen auch als Artefakte; nur, wenn der Pool welche hat)."));
}
// Sortierung nur der Anzeige (die Reihenfolge der Zuordnungen bleibt unberuehrt)
const COLOR_ORDER=["W","U","B","R","G","M","C","L"];
function sortKeyOf(t){
  const c=t.card,nm=c.name.toLowerCase(),land=c.land?1:0;
  switch(sortKey){
    case "name":return [nm];
    case "color":return [COLOR_ORDER.indexOf(rowKey(c)),land,c.mv,nm];
    case "mark":return [["core","splash","nosplash","off"].indexOf(t.mark),land,c.mv,nm];
    case "cat":{const k=catOf(c.name);return [k?CATS.findIndex(x=>x.key===k):99,land,c.mv,nm]}
    default:return [land,c.mv,nm];
  }
}
function applySort(){
  const groups=new Map();
  for(const t of state){if(!groups.has(t.grid))groups.set(t.grid,[]);groups.get(t.grid).push(t)}
  for(const [grid,ts] of groups){
    ts.map(t=>[sortKeyOf(t),t]).sort((x,y)=>{
      for(let i=0;i<x[0].length;i++){if(x[0][i]<y[0][i])return -1;if(x[0][i]>y[0][i])return 1}
      return x[1].copy-y[1].copy}).forEach(([,t])=>grid.appendChild(t.node))}
}
// Export: Arena/MTGO-Format je Variante (Deck = Core + Gruppe + Standardlaender, Sideboard = uebrige Karten)
function exportLists(){
  const res={};
  for(const grp of ["splash","nosplash"]){
    const deck=new Map(),side=new Map();
    const add=(m,x,n)=>{const k=x.name+"|"+x.set+"|"+x.number;const e=m.get(k)||{name:x.name,set:x.set,number:x.number,n:0};e.n+=n;m.set(k,e)};
    for(const t of state)add(t.mark==="core"||t.mark===grp?deck:side,t.card,1);
    basics.forEach(b=>{const n=b.core+b[grp];if(n)add(deck,b,n)});
    const line=e=>e.n+" "+e.name+(e.set?" ("+e.set.toUpperCase()+") "+e.number:"");
    const dl=[...deck.values()].map(line),sl=[...side.values()].map(line);
    res[grp]={count:[...deck.values()].reduce((a,e)=>a+e.n,0),sideCount:[...side.values()].reduce((a,e)=>a+e.n,0),
      text:"Deck\n"+dl.join("\n")+(sl.length?"\n\nSideboard\n"+sl.join("\n"):"")+"\n"}}
  return res;
}
function download(name,text){
  const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([text],{type:"text/plain;charset=utf-8"}));
  a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
function proposalExport(r){
  const info={};pool.forEach(c=>{info[c.name]={set:c.set,number:c.number}});
  basics.forEach(b=>{info[b.name]={set:b.set,number:b.number}});
  const line=(n,q)=>q+" "+n+(info[n]&&info[n].set?" ("+info[n].set.toUpperCase()+") "+info[n].number:"");
  const dl=Object.entries(r.deck).map(([n,q])=>line(n,q));
  const sl=[];let side=0;
  for(const c of pool){const rest=c.qty-(r.deck[c.name]||0);if(rest>0){sl.push(line(c.name,rest));side+=rest}}
  return {count:Object.values(r.deck).reduce((a,q)=>a+q,0),sideCount:side,
    text:"Deck\n"+dl.join("\n")+(sl.length?"\n\nSideboard\n"+sl.join("\n"):"")+"\n"};
}
async function openExport(){
  const box=$("xcols");box.textContent="";const lists=exportLists();
  if(proposal){  // aktuellen Stand des Vorschlags holen (Kategorien oder Farben koennen sich geaendert haben)
    try{const r=await api("/api/propose",proposalBody());if(r.ok)proposal=r}catch(e){}
    lists.proposal=proposalExport(proposal);
  }
  const variants=[["splash","Splash-Variante"],["nosplash","NoSplash-Variante"]];
  if(lists.proposal)variants.push(["proposal","Deckvorschlag"]);
  for(const [grp,title] of variants){
    const r=lists[grp],col=el("div","xcol");
    col.appendChild(el("h3",null,title));
    col.appendChild(el("div","xcount",r.count+" Karten im Deck, "+r.sideCount+" im Sideboard"));
    const ta=el("textarea");ta.readOnly=true;ta.value=r.text;ta.onfocus=()=>ta.select();col.appendChild(ta);
    const btns=el("div","xbtns"),cp=el("button","btn","Kopieren"),sv=el("button","btn","Als Datei speichern");
    cp.onclick=async()=>{try{await navigator.clipboard.writeText(r.text)}catch(e){ta.focus();ta.select();document.execCommand("copy")}
      cp.textContent="Kopiert";setTimeout(()=>cp.textContent="Kopieren",1500)};
    sv.onclick=()=>download("draftgott_"+grp+".txt",r.text);
    btns.append(cp,sv);col.appendChild(btns);box.appendChild(col)}
  $("exportbox").classList.add("show");
}
// Uebersicht links: Karten je Farbe, Zuordnung (C/S/N) und Kategorie (zaehlt Kopien, ohne Standardlaender)
const COLORS=[["W","Weiß","#f1e7b8"],["U","Blau","#3b82d6"],["B","Schwarz","#76707f"],["R","Rot","#d6453b"],
  ["G","Grün","#3f9b4f"],["M","Mehrfarbig","#d9a400"],["C","Farblos","#b7bcc6"],["L","Länder","#9a7b4f"]];
const rowKey=card=>{if(card.land)return "L";const c=card.colors||[];return c.length===0?"C":c.length>1?"M":c[0]};
function overview(){
  const acc={};COLORS.forEach(([k])=>acc[k]={pool:0,core:0,splash:0,nosplash:0,none:0,cat:{}});
  for(const t of state){const a=acc[rowKey(t.card)]||acc.C;a.pool++;if(t.mark!=="off")a[t.mark]++;
    const k=catOf(t.card.name);if(k)a.cat[k]=(a.cat[k]||0)+1;else a.none++}
  const tb=el("table"),th=el("thead"),r1=el("tr"),r2=el("tr");
  const h=(tr,txt,cls,span,title)=>{const c=el("th",cls||null,txt);if(span)c.colSpan=span;if(title)c.title=title;tr.appendChild(c);return c};
  h(r1,"","");h(r1,"","");h(r1,"Zuordnung","grp",3);h(r1,"Kategorie","grp",CATS.length+1);
  h(r2,"Farbe","l");h(r2,"Pool","",0,"Alle Kopien in Deck und Sideboard der Datei (ohne Standardländer)");
  h(r2,"C","",0,"Core").style.color="var(--core)";h(r2,"S","",0,"Splash").style.color="var(--splash)";
  h(r2,"N","",0,"NoSplash").style.color="#a37c00";
  for(const c of CATS)h(r2,c.abbr,"",0,c.label+": "+c.hint);
  h(r2,"–","",0,"ohne Kategorie");
  th.append(r1,r2);tb.appendChild(th);
  const body=el("tbody"),tot={pool:0,core:0,splash:0,nosplash:0,none:0,cat:{}};
  const cell=(tr,v,cls)=>{tr.appendChild(el("td",v?cls||null:"z",v?String(v):"·"))};
  for(const [k,name,col] of COLORS){
    const a=acc[k],tr=el("tr");
    const lab=el("td","l");const dot=manaSym(k)||el("span","cdot");if(!dot.title)dot.style.background=col;
    lab.append(dot,name);tr.appendChild(lab);
    cell(tr,a.pool);cell(tr,a.core);cell(tr,a.splash);cell(tr,a.nosplash);
    for(const c of CATS)cell(tr,a.cat[c.key]||0);cell(tr,a.none);
    body.appendChild(tr);
    for(const f of ["pool","core","splash","nosplash","none"])tot[f]+=a[f];
    for(const c of CATS)tot.cat[c.key]=(tot.cat[c.key]||0)+(a.cat[c.key]||0)}
  const tr=el("tr","tot");tr.appendChild(el("td","l","Gesamt"));
  [tot.pool,tot.core,tot.splash,tot.nosplash,...CATS.map(c=>tot.cat[c.key]||0),tot.none].forEach(v=>tr.appendChild(el("td",null,String(v))));
  body.appendChild(tr);tb.appendChild(body);
  const box=$("overview");box.textContent="";box.appendChild(tb);
  const note=el("div","note",
    "Mehrfarbige Karten stehen nur in „Mehrfarbig“. Pool = alle Kopien in Deck und Sideboard der Datei, ohne Standardländer. "+
    "C/S/N = Core/Splash/NoSplash; der Rest des Pools ist „Aus“. Kategorien: "+CATS.map(c=>c.abbr+" "+c.label).join(", ")+".");
  box.appendChild(note);
}
// Deck-Vorschlag: die Regeln liegen auf dem Server (components/suggest.py); hier nur Anwenden und Rueckgaengig
const undoStack=[];
function chosenColors(){return [...document.querySelectorAll(".colpick input:checked")].map(i=>i.value)}
function setColors(list){document.querySelectorAll(".colpick input").forEach(i=>{i.checked=list.includes(i.value)})}
// Standardfarben: Farben der Nichtland-Karten, die aktuell im Core sind (sonst alle fuenf)
function defaultColors(){
  const found=new Set();
  state.forEach(t=>{if(t.mark==="core"&&!t.card.land)(t.card.colors||[]).forEach(c=>found.add(c))});
  return found.size?[...found]:["W","U","B","R","G"];
}
function proposalBody(){return {marks:marksPerCard(),basics:basicsBody(),cats,colors:chosenColors(),
  target:+$("target").value||40,sort:sortKey}}
function renderProposal(){
  const box=$("proposal");box.textContent="";
  if(!proposal){box.style.display="none";return}
  const deck=proposal.deck,m=proposal.summary,byName={};
  pool.forEach(c=>{byName[c.name]=c});
  const head=el("div","nh");
  head.appendChild(el("b",null,"Deckvorschlag: "+m.size+" Karten (Ziel "+m.target+"), davon "+m.lands+" Länder · Farben "+
    (m.colors.length?m.colors.join(""):"keine")));
  const x=el("button","btn","Schließen");x.onclick=()=>{proposal=null;renderProposal()};head.appendChild(x);
  box.appendChild(head);
  const spells=[],lands=[];
  for(const [n,q] of Object.entries(deck)){const c=byName[n];(!c||c.land?lands:spells).push([n,q,c])}
  spells.sort((a,b)=>(a[2].mv-b[2].mv)||a[0].localeCompare(b[0]));
  lands.sort((a,b)=>(!!a[2]-!!b[2])||a[0].localeCompare(b[0]));
  const sum=rows=>rows.reduce((t,r)=>t+r[1],0);
  const col=(title,rows)=>{const d=el("div","pcol");d.appendChild(el("h4",null,title));
    rows.forEach(([n,q])=>{const l=el("div",null,q+"× "+n);if(m.splash_cards[n])l.appendChild(el("span","ptag","Splash"));d.appendChild(l)});
    return d};
  const cols=el("div","pcols");
  cols.append(col("Zauber ("+sum(spells)+")",spells),col("Länder ("+sum(lands)+")",lands));
  box.appendChild(cols);
  m.hints.forEach(t=>noticeLine(box,t,"nhint"));m.warnings.forEach(t=>noticeLine(box,t,"nw"));
  if(m.ignored)noticeLine(box,m.ignored+" Karten ohne Kategorie wurden nicht berücksichtigt.","nmuted");
  noticeLine(box,"Beim Simulieren erscheint der Deckvorschlag als weitere Variante (Haken „mitsimulieren“).","nmuted");
  box.style.display="block";
}
async function createProposal(){
  showErr("");
  const r=await api("/api/propose",proposalBody());
  if(!r.ok){showErr(r.error||"Fehler beim Deckvorschlag");return}
  proposal=r;$("simprop").checked=true;renderProposal();save();
}
function marksPerCard(){const out=[];let i=0;for(const c of pool){const ms=[];for(let k=0;k<c.qty;k++)ms.push(state[i++].mark);out.push(ms)}return out}
function basicsBody(){const bs={};basics.forEach(b=>bs[b.name]={core:b.core,splash:b.splash,nosplash:b.nosplash});return bs}
function noticeLine(box,text,cls){box.appendChild(el("div",cls||null,text))}
function showNotice(title,lines,warnings,withUndo){
  const box=$("notice");box.textContent="";
  const head=el("div","nh");head.appendChild(el("b",null,title));
  const x=el("button","btn","Schließen");x.onclick=()=>{box.style.display="none"};head.appendChild(x);
  box.appendChild(head);
  lines.forEach(t=>t.startsWith("   ")?noticeLine(box,t.trim(),"nsub"):noticeLine(box,t));
  warnings.forEach(t=>noticeLine(box,t,"nw"));
  box.style.display="block";
}
function updateUndo(){$("undo").style.display=undoStack.length?"":"none"}
async function suggestDeck(){
  showErr("");
  const before=marksPerCard();
  const r=await api("/api/suggest",{marks:before,basics:basicsBody(),cats,target:+$("target").value||40,sort:sortKey});
  if(!r.ok){showErr(r.error||"Fehler beim Vorschlag");return}
  if(JSON.stringify(r.marks)===JSON.stringify(before)){
    showNotice("Keine Änderung",["Es gibt keine Karten mit Kategorie, die noch umgeordnet werden müssten."],r.summary.warnings);return}
  undoStack.push(before.flat());
  let i=0;r.marks.forEach(ms=>ms.forEach(m=>{state[i++].mark=m}));
  state.forEach(paint);summary();save();updateUndo();
  const m=r.summary,a=m.assigned,f=m.filler;
  showNotice("Zuordnung nach Kategorien gesetzt",[
    "Nach Kategorie: "+a.core+" → Core (MustPlay), "+a.splash+" → Splash (Matchwinner, Splashworthy), "+a.off+" → Aus (NeverPlay).",
    "Filler: "+f.core+" → Core, "+f.nosplash+" → NoSplash, "+f.off+" nicht benötigt (Aus).",
    "Größe: Splash-Variante "+m.sizes.splash+", NoSplash-Variante "+m.sizes.nosplash+" Karten (Ziel "+m.target+").",
    "Mit „Rückgängig“ stellst du den vorherigen Stand wieder her."],m.warnings);
}
function undoSuggest(){
  const snap=undoStack.pop();if(!snap)return;
  const ms=Array.isArray(snap)?snap:snap.marks;  // Land-Empfehlung merkt sich auch die Standardlaender
  ms.forEach((m,i)=>{if(state[i])state[i].mark=m});
  if(!Array.isArray(snap)){snap.basics.forEach((v,i)=>GROUPS.forEach((g,k)=>{basics[i][g]=v[k]}));buildBasics()}
  state.forEach(paint);summary();save();updateUndo();
  showNotice("Rückgängig gemacht",["Der Stand vor dem letzten Vorschlag ist wiederhergestellt."],[]);
}
// Land-Empfehlung: Regeln auf dem Server (components/landadvice.py); hier Anwenden, Anzeige und Rueckgaengig
const BASIC_OF={W:"Plains",U:"Island",B:"Swamp",R:"Mountain",G:"Forest"};
const pct=p=>Math.round(p*100)+" %";
const ampel=p=>p>=0.9?"grün":p>=0.8?"gelb":"rot";
async function recommendLands(){
  showErr("");
  const before=marksPerCard(),bBefore=basics.map(b=>GROUPS.map(g=>b[g]));
  const r=await api("/api/lands",{marks:before,basics:basicsBody(),cats,target:+$("target").value||40});
  if(!r.ok){showErr(r.error||"Fehler bei der Land-Empfehlung");return}
  undoStack.push({marks:before.flat(),basics:bBefore});
  let i=0;r.marks.forEach(ms=>ms.forEach(m=>{state[i++].mark=m}));
  basics.forEach(b=>{const v=r.basics[b.name];if(v)GROUPS.forEach(g=>{b[g]=v[g]})});
  buildBasics();state.forEach(paint);summary();save();updateUndo();
  const lines=[];
  for(const v of r.variants){
    const bs=Object.entries(v.basics).map(([c,k])=>k+" "+BASIC_OF[c]).join(", ")||"keine Standardländer";
    lines.push(v.label+" ("+(v.colors.join("")||"farblos")+"): "+v.lands+" Länder = "+
      (v.nonbasic?v.nonbasic+" Nicht-Standard + ":"")+bs+" · "+v.spells+" Zauber, "+v.size+" Karten");
    for(const [c,x] of Object.entries(v.report)){
      if(!x.cards)continue;
      lines.push("   "+c+": "+x.sources+" Quellen · "+x.cards+(x.cards===1?" Karte":" Karten")+" · Ø "+pct(x.avg)+" pünktlich ("+ampel(x.avg)+")"+
        (x.worst?" · am knappsten: "+x.worst.name+" "+pct(x.worst.p):""));
    }
  }
  const to={core:"Core",splash:"Splash",nosplash:"NoSplash"};
  const fit=r.lands.filter(l=>l.group!=="off").map(l=>l.name+" → "+to[l.group]);
  const bad=r.lands.filter(l=>l.group==="off").map(l=>l.name+(l.colors.length?" ("+l.colors.join("")+
    (l.missing.length?", "+l.missing.join("")+" fehlt":", passt zu keiner Variante")+")":" (keine Farbe)"));
  if(fit.length)lines.push("Nicht-Standardländer empfohlen: "+fit.join("; "));
  if(bad.length)lines.push("Nicht empfohlen (Aus): "+bad.join("; "));
  lines.push("Pünktlich: Chance, die Farbsymbole einer Karte bis zur Runde = Manawert zu haben (auf dem Play). "+
    "Mit „Rückgängig“ stellst du den vorherigen Stand wieder her.");
  showNotice("Länder empfohlen",lines,r.warnings);
}
function showErr(msg){const e=$("err");e.textContent=msg||"";e.style.display=msg?"block":"none"}
async function api(path,body){
  const r=await fetch(path,body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:undefined);
  return r.json();
}
let battleRun=false;  // laufender Job ist ein Kampf ohne Goldfish: danach den Kampfbericht zeigen
function deckBody(){
  const marks=[];let i=0;for(const c of pool){const ms=[];for(let k=0;k<c.qty;k++)ms.push(state[i++].mark);marks.push(ms)}
  const bs={};basics.forEach(b=>bs[b.name]={core:b.core,splash:b.splash,nosplash:b.nosplash});
  const prop=$("simprop").checked?{colors:chosenColors(),target:+$("target").value||40,sort:sortKey}:undefined;
  return {marks,basics:bs,cats,proposal:prop};
}
function busy(on){$("go").disabled=on;$("dkgo").disabled=on}
async function simulate(){
  showErr("");busy(true);
  const r=await api("/api/simulate",{...deckBody(),sims:+$("sims").value});
  if(!r.ok){showErr(r.error||"Fehler");busy(false);return}
  battleRun=false;$("overlay").classList.add("show");poll();
}
async function battleDirect(){
  showErr("");busy(true);
  try{localStorage.setItem("fbcount",$("dkcount").value)}catch(e){}
  const r=await api("/api/battle",{...deckBody(),enemy:$("dkenemy").value,games:+$("dkcount").value});
  if(!r.ok){showErr(r.error||"Fehler");busy(false);return}
  battleRun=true;$("overlay").classList.add("show");poll();
}
async function loadEnemies(){
  let d;try{d=await api("/api/enemies")}catch(e){return}
  const list=d.enemies||[];if(!list.length)return;
  list.forEach(e=>{const o=el("option",null,e.name);o.value=e.file;$("dkenemy").appendChild(o)});
  try{const n=localStorage.getItem("fbcount");if(n&&$("dkcount").querySelector('option[value="'+n+'"]'))$("dkcount").value=n}
  catch(e){}
  $("dk").classList.add("show");
}
async function poll(){
  let s;try{s=await api("/api/status")}catch(e){setTimeout(poll,1500);return}
  if(s.state==="running"){
    $("ovmsg").textContent=s.message;const t=Math.round(s.elapsed);
    $("ovtime").textContent="vergangene Zeit: "+Math.floor(t/60)+":"+String(t%60).padStart(2,"0");
    setTimeout(poll,1000);return}
  $("overlay").classList.remove("show");busy(false);
  if(s.state==="done"){$("frame").src=(battleRun?"/battle?":"/report?")+Date.now();$("results").classList.add("show");
    $("rnote").textContent=battleRun?"Kampf ohne Goldfish: Der Kampfbericht wurde auch als Datei gespeichert."
      :"Der Bericht wurde auch als Datei gespeichert."}
  else if(s.state==="error")showErr(s.message);
}
// ---- Archetyp-Zuordnung je Karte (kartenarchetypen.json), Erkennung, Live-Draft, Set-Ansicht ----
// Draft-Statistik je Karte (components/draftstats.py): gedraftet, im Deck, Siegquote der Games mit der Karte im Deck
let cardstats={};
function statLine(st){
  if(!st||!(st.drafted||st.decks||st.games))return null;
  const d=el("div","stl"+(st.games&&st.games<20?" few":""));
  d.title="Aus deinen mitgelesenen Drafts: Kopien gedraftet, Decks mit der Karte, Games mit der Karte im Hauptdeck"+
    (st.games&&st.games<20?" (weniger als 20 Games: nur ein Hinweis)":"");
  d.append("Gedraftet "+st.drafted+" · Deck "+st.decks);
  if(st.games){d.append(" · ");d.appendChild(el("b",null,Math.round(100*st.wins/st.games)+" %"));d.append(" in "+st.games+" G.")}
  return d}
let cardarch={},cardbest={},archsets={},poolDetect=null,detectTimer=null,live=null,liveJson="",liveVersion=0,setCards=[];
const RATING_SHORT={matchwinner:"♛ Matchwinner",splashworthy:"★ Splashworthy",mustplay:"MP MustPlay",playable:"Pl Playable",filler:"Fi Filler",neverplay:"NP NeverPlay"};
// Archetyp, nach dem hervorgehoben wird: im Live-Draft der des Drafts, sonst der aus den Core-Karten erkannte
function mainArch(){return live&&live.detect?live.detect.main:(poolDetect?poolDetect.main:null)}
function archName(colors){for(const list of Object.values(archsets)){const a=list.find(x=>x.colors===colors);if(a)return a.name}
  return colors}
// Set der Archetyp-Knoepfe: das der Karte; hat es keine Archetypen (Gastkarte aus einem anderen Set, z. B. Flare of
// Fortitude aus MH3 im TRK-Draft), das des Live-Drafts bzw. des Pools
function chipSet(card){const own=(card.set||"").toLowerCase();if(archsets[own])return own;
  return ((live&&live.set)||(archetypes&&archetypes.set)||"").toLowerCase()}
function archChips(card){
  const list=archsets[chipSet(card)];if(!list)return null;
  const box=el("div","achips");box.title="Archetypen dieser Karte (mehrere möglich, gilt für alle Pools). Klick: neutral → grün (passt gut) → lila (bester Archetyp, nur einer) → neutral";
  for(const a of list){const b=el("button");b.dataset.a=a.colors;b.title=a.name;
    [...a.colors].forEach(c=>b.appendChild(manaSym(c)||document.createTextNode(c)));
    b.onclick=()=>toggleArch(card.name,a.colors);box.appendChild(b)}
  paintChips(box,card);return box}
function paintChips(box,card){const mine=cardarch[card.name]||[],m=mainArch(),top=cardbest[card.name]||"";
  box.querySelectorAll("button").forEach(b=>{const a=b.dataset.a;b.classList.toggle("on",mine.includes(a)&&a!==top);
    b.classList.toggle("best",a===top);b.classList.toggle("main",a===m);
    const nm=b.dataset.n||(b.dataset.n=b.title);b.title=nm+(a===top?" · bester Archetyp":mine.includes(a)?" · passt gut":"")})}
// Drei Stufen je Archetyp: neutral -> gruen (zugeordnet) -> lila (bester, hoechstens einer je Karte) -> neutral
async function toggleArch(name,colors){
  const mine=cardarch[name]||[],top=cardbest[name]||"";let next=mine,best=top;
  if(top===colors){next=mine.filter(x=>x!==colors);best=""}
  else if(mine.includes(colors))best=colors;  // bisher bester wird wieder gruen
  else next=[...mine,colors];
  let r=null;try{r=await api("/api/cardarch",{name,arch:next,best})}catch(e){}
  if(!r||!r.ok){showErr("Archetyp nicht gespeichert: "+((r&&r.error)||"Fehler"));return}
  cardarch=r.cardarch||{};cardbest=r.cardbest||{};state.forEach(paint);scheduleDetect();renderAux();if(live)pollLive(true)}
function scheduleDetect(){clearTimeout(detectTimer);detectTimer=setTimeout(loadDetect,250)}
async function loadDetect(){
  if(!archetypes){poolDetect=null;return}
  try{const r=await api("/api/archdetect",{marks:marksPerCard(),basics:basicsBody(),cats});
    if(r.ok){poolDetect=r.detect;renderArchetypes();if(!live)state.forEach(paint)}}catch(e){}}
function miniTile(c,info){
  const k=catOf(c.name),d=el("div","mtile"+(info.level?" lv-"+info.level:"")+(k?" c-"+k:"")+(c.hint?" hint":""));
  if(info.rank)d.appendChild(el("div","rank",String(info.rank)));
  const w=el("div","imgw");
  if(c.image){const im=el("img");im.src=c.image;im.alt=c.name;im.loading="lazy";
    im.onclick=()=>{$("lightbox").querySelector("img").src=c.large||c.image;$("lightbox").classList.add("show")};w.appendChild(im)}
  else w.appendChild(el("div","ph",c.name));
  const badge=el("div","badge",k?RATING_SHORT[k]:"");badge.style.display=k?"":"none";w.appendChild(badge);
  w.appendChild(el("div","abadge",info.level==="best"?"Bester Archetyp":"Archetyp"));d.appendChild(w);
  const cap=el("div","cap");cap.appendChild(el("b",null,c.name));
  if(info.points!=null)cap.appendChild(el("span","pts",String(info.points).replace(".",",")+" P."));d.appendChild(cap);
  if(c.removal){const rt=el("span","rtag","Removal "+String(c.removal).replace(".",","));
    rt.title="Removal-Punkte der Karte (wie im Bericht)";cap.appendChild(rt)}
  const stl=statLine(c.stats||cardstats[c.name]);if(stl)d.appendChild(stl);
  if(c.synergy){const sy=el("div","why syn","Synergie +"+String(c.synergy).replace(".",",")+
    (c.syn_with&&c.syn_with.length?" mit "+c.syn_with.slice(0,3).join(", ")+(c.syn_with.length>3?" …":""):""));
    sy.title="Zuwachs des Synergiewerts, wenn die Karte zu deinen Picks kommt (zählt zu den Punkten, höchstens +2)";
    d.appendChild(sy)}
  if(info.level==="arch")d.appendChild(el("div","why","passt zu "+archName(mainArch())));
  if(info.level==="best")d.appendChild(el("div","why","am besten in "+archName(mainArch())));
  else if(c.hint==="near")d.appendChild(el("div","why","◆ am besten in "+archName(c.best)+" (nahe dran)"));
  const mine=cardarch[c.name]||[];
  if(info.rank&&mine.length)d.appendChild(el("div","anames","Archetyp: "+mine.map(archName).join(" · ")));
  const sel=el("select","catsel");sel.title="Kategorie dieser Karte";
  const o0=el("option",null,"Kategorie: –");o0.value="";sel.appendChild(o0);
  for(const x of CATS){const o=el("option",null,x.abbr+" "+x.label);o.value=x.key;o.title=x.hint;sel.appendChild(o)}
  sel.value=k;sel.onchange=()=>setCat(c.name,sel.value);d.appendChild(sel);
  const chips=archChips(c);if(chips)d.appendChild(chips);
  return d}
function renderAux(){renderLive();renderSet()}
// Live-Draft: Stand von /api/live (components/livedraft.py), neues Pack ohne Neuladen, neue Picks laden die Seite neu
async function pollLive(once){
  let r=null;try{r=await (await fetch("/api/live")).json()}catch(e){}
  if(r){if(r.version!==undefined&&r.version!==liveVersion){location.reload();return}
    Object.assign(cardarch,r.cardarch||{});Object.assign(cardbest,r.cardbest||{});for(const [n,v] of Object.entries(r.ratings||{}))cats[n]=v;
    const j=JSON.stringify(r);if(j!==liveJson){liveJson=j;live=r;renderLive();syncSide();state.forEach(paint)}}
  if(!once)setTimeout(()=>pollLive(false),1500)}
// Live-Draft: Sideboard des Servers (auch im Overlay per Picks-Fenster gesetzt) auf die "Aus"-Markierungen uebertragen;
// von mehreren Kopien liegen die letzten im Sideboard, zurueck ins Deck heisst Core
function syncSide(){
  if(!live||live.complete||!(live.status==="pack"||live.status==="waiting"))return;
  const side=live.side||{},picked=new Set(live.picks||[]),by={};let changed=false;
  for(const t of state)if(picked.has(t.card.name))(by[t.card.name]=by[t.card.name]||[]).push(t);
  for(const [n,ts] of Object.entries(by)){const want=side[n]||0,off=ts.filter(t=>t.mark==="off");
    if(off.length>want)off.slice(0,off.length-want).forEach(t=>{t.mark="core";changed=true});
    else if(off.length<want)ts.filter(t=>t.mark!=="off").slice(-(want-off.length)).forEach(t=>{t.mark="off";changed=true})}
  if(changed){summary();save()}}
// Live-Draft: "Aus" an einem Pick legt ihn ins Sideboard (Arena schreibt das nicht ins Protokoll); der Server
// rechnet den Plan ohne diese Karten (livedraft.set_side) und schreibt sie in den Abschnitt Sideboard der Pool-Datei
function liveSide(){
  if(!live||live.complete||!(live.status==="pack"||live.status==="waiting"))return;
  const picked=new Set(live.picks||[]),side={};
  for(const t of state)if(t.mark==="off"&&picked.has(t.card.name))side[t.card.name]=(side[t.card.name]||0)+1;
  const key=o=>JSON.stringify(Object.keys(o).sort().map(k=>[k,o[k]]));
  if(key(side)===key(live.side||{}))return;
  api("/api/live/side",{side}).then(r=>{if(!r||!r.ok)showErr("Sideboard nicht gespeichert: "+((r&&r.error)||"Fehler"));
    pollLive(true)}).catch(()=>{})}
function renderLive(){
  const box=$("live");if(!live)return;box.classList.add("show");
  const det=live.detect||{},m=det.main,sel=$("lmanual");
  $("lhead").textContent=live.complete?"Live-Draft · Draft fertig"+(live.set?" · "+live.set:""):
    live.status==="pack"||live.status==="waiting"?"Live-Draft · Pick "+live.pick+(live.set?" · "+live.set:""):"Live-Draft";
  const want=["",...(live.archetypes||[]).map(a=>a.colors)].join("|");
  if(sel.dataset.k!==want){sel.dataset.k=want;sel.textContent="";const o=el("option",null,"Automatisch");o.value="";sel.appendChild(o);
    for(const a of live.archetypes||[]){const x=el("option",null,a.name+" ("+a.colors+")");x.value=a.colors;sel.appendChild(x)}}
  sel.value=det.manual?m:"";sel.parentNode.style.display=(live.archetypes||[]).length?"":"none";
  const sc=$("lscores");sc.textContent="";
  if(live.archetypes)sc.appendChild(el("span",m?"main":null,m?"Archetyp: "+archName(m)+(det.manual?" (eigene Wahl)":""):"Archetyp: noch offen"));
  (det.scores||[]).filter(s=>s.score).slice(0,4).forEach(s=>sc.appendChild(el("span",null,s.name+" "+String(s.score).replace(".",",")+
    (s.side?" (+"+String(s.side).replace(".",",")+" SB)":""))));
  const nside=Object.values(live.side||{}).reduce((a,b)=>a+b,0);
  if(nside&&!live.complete){const x=el("span",null,"Sideboard: "+nside+(nside===1?" Karte":" Karten"));
    x.title="Picks auf „Aus“: zählen nicht zum Plan (Archetyp, Kennzahlen, Kurve, Synergie)";sc.appendChild(x)}
  const sw=det.switch;
  if(sw&&!live.complete){const x=el("span","switch","↔ Wechsel möglich: "+sw.name+" ("+String(sw.score).replace(".",",")+
    " P. mit Sideboard, "+String(sw.plan_score).replace(".",",")+" P. ohne)");
    x.title="Mit deinen Sideboard-Karten läge dieser Archetyp vorn. Zum Wechseln die Karten wieder auf Core stellen oder den Archetyp oben wählen.";
    sc.appendChild(x)}
  const playing=!!(live.game&&live.game.active);  // im Spiel stoert der Knopf nur
  const db=$("ldeck"),dk=live.deck||{};db.classList.toggle("show",!!live.complete&&!playing);
  db.disabled=!dk.ready||dk.applied;
  db.textContent=dk.applied?"Deck übernommen ✓":dk.ready?"Deck + Sideboard übernehmen ("+dk.main+" + "+dk.side+")":
    "Nach „Fertig“ in Arena: Deck + Sideboard übernehmen";
  const saved=live.enemy_saved?"🏆 "+((live.enemy_saved.match(/_(\d+)wins_/)||[0,4])[1])+" Siege: aufgenommen in die Hall of Fame der Gegnerdecks ("+live.enemy_saved+") · ":"";
  if(live.enemy_saved&&live.enemy_saved!==window.lastSaved){window.lastSaved=live.enemy_saved;loadEnemies()}
  const msg=saved+(live.complete&&!dk.ready?"Draft fertig. Sobald du in Arena den Deckbau mit „Fertig“ abschließt, lässt sich das Deck mit Sideboard übernehmen.":
    live.status==="waiting"?"Warte auf das nächste Pack …":(live.message||""));
  $("lmsg").textContent=msg+(live.unknown&&live.unknown.length?" ("+live.unknown.length+" Karten ohne Namen: Arena-Kartendatenbank nicht gefunden?)":"");
  const tips=$("ltips");tips.textContent="";
  const a=live.complete?null:(live.archetypes||[]).find(x=>x.colors===m);  // nur waehrend des Drafts
  if(a)a.tips.forEach(t=>tips.appendChild(el("li",null,t)));
  $("ltiphead").textContent=a?"Tipps zu "+a.name:"";$("ltipbox").classList.toggle("show",!!(a&&a.tips.length));
  renderHints();renderInfo();renderSummary();renderSignals();renderMap();renderGame();
  const g=$("lpack");g.textContent="";
  if(live.game&&live.game.active)return;
  (live.pack||[]).forEach((c,i)=>g.appendChild(miniTile(c,{level:c.level,points:c.points,rank:i+1})))}
const num=x=>String(Math.round(x*100)/100).replace(".",",");
const pc=p=>p<=0?"0 %":p<0.005?"< 1 %":Math.round(p*100)+" %";
// Top-Picks (cardarchetypes.near): Karten ab MustPlay in ihrem besten Archetyp oder nahe dran
function renderHints(){
  const box=$("lhint"),h=(live.game&&live.game.active)||live.complete?[]:(live.hints||[]);box.textContent="";
  box.classList.toggle("show",h.length>0);
  for(const x of h){const d=el("div");d.append("◆ Top-Pick: ");d.appendChild(el("b",null,x.name));
    d.append(" ("+(RATING_SHORT[x.rating]||x.rating)+") – am besten in "+x.best_name+
      (x.state==="in"?", deinem Archetyp":" – du bist nahe dran"));box.appendChild(d)}}
// Kennzahlen der Picks (livedraft.pool_info): gesamt und in den Farben des Archetyps
function renderInfo(){
  const box=$("linfo");box.textContent="";const i=live.draftinfo;
  if(!i||!i.cards||(live.game&&live.game.active))return;
  const add=(label,val,tip)=>{const s=el("span");s.append(label+" ");s.appendChild(el("b",null,val));if(tip)s.title=tip;box.appendChild(s)};
  const kinds=Object.entries(i.flow_kinds||{}).map(([k,n])=>(FLOW_LABELS[k]||k)+" "+n).join(", ");
  add("Picks",String(i.cards));add("Kreaturen",String(i.creatures));
  add("Removal",i.removal+" ("+num(i.removal_points)+" P.)","Removal-Punkte wie im Bericht; Ampel dort: grün ab 4 Punkten je 40 Karten");
  add("Kartenfluss",String(i.flow),kinds||"keine");
  if(i.spacecraft)add("Spacecraft",String(i.spacecraft),"Karten mit dem Untertyp Spacecraft unter deinen Picks (ohne Sideboard)");
  const m=live.detect&&live.detect.main;
  if(i.arch&&m){add("In "+archName(m),i.arch.cards+" Karten");add("Kreaturen",String(i.arch.creatures));
    add("Removal",i.arch.removal+" ("+num(i.arch.removal_points)+" P.)");add("Kartenfluss",String(i.arch.flow));
    if(i.arch.spacecraft)add("Spacecraft",String(i.arch.spacecraft))}
  const w=live.curve_warning;  // livedraft.curve_warning: Kurve der Picks zu hoch
  if(w){const s=el("span","cwarn");s.append("⚠ Mana-Kurve zu hoch: Ø "+num(w.avg_mv)+" · 5+ Mana "+w.heavy+
    " · bis 2 Mana "+w.cheap+" (von "+w.cards+" Zaubern)");s.title="Tipp: jetzt günstige Karten (bis 2–3 Mana) bevorzugen";
    box.prepend(s)}}
// Draft-Bilanz (components/gamestats.py): nur zum fertigen Draft, ein neuer Draft beginnt ohne Reste
function renderSummary(){
  const box=$("lsummary"),s=live.summary;box.textContent="";
  const show=!!(live.complete&&s&&s.games&&!(live.game&&live.game.active));box.classList.toggle("show",show);
  if(!show)return;
  box.appendChild(el("h4",null,"Draft-Bilanz "+s.wins+"–"+s.losses+" (Ziel "+s.max_wins+" Siege)"));
  const sv=el("div","sv");box.appendChild(sv);
  const add=(label,val,tip)=>{const x=el("span");x.append(label+" ");x.appendChild(el("b",null,String(val)));if(tip)x.title=tip;sv.appendChild(x)};
  add("Spiele",s.games);add("Züge",s.turns);add("Karten gezogen",s.drawn,"ohne Starthand");
  add("Zauber gewirkt",s.spells);add("Länder gelegt",s.lands);
  add("Schaden am Gegner",s.damage_dealt);add("Größter Treffer",s.biggest_hit);add("Schaden erlitten",s.damage_taken);
  add("Kreaturen besiegt",s.kills);add("Schaden an Kreaturen",s.damage_creatures);
  add("Ø Schaden je Spiel",num(s.damage_dealt/s.games))}
// Offene Farben (components/signals.py): Farben mit Signal und die letzten Hinweise
const SIG_LABEL={open:"offen",maybe:"evtl. offen",contested:"umkämpft"};
function renderSignals(){
  const box=$("lsignals"),s=live.signals;box.textContent="";
  const marked=s&&!live.complete&&!(live.game&&live.game.active)?Object.entries(s.colors||{}).filter(([c,v])=>v.level)
    .sort((a,b)=>b[1].score-a[1].score||"WUBRG".indexOf(a[0])-"WUBRG".indexOf(b[0])):[];
  box.classList.toggle("show",marked.length>0);if(!marked.length)return;
  box.appendChild(el("b",null,"Signale ("+s.format+"):"));
  for(const [c,v] of marked){const sp=el("span",v.level);const sym=manaSym(c);if(sym)sp.appendChild(sym);
    sp.append(" "+SIG_LABEL[v.level]+" "+(v.score>0?"+":"")+v.score);
    sp.title="offen "+v.open+" (Wheel 2, spät 1), umkämpft "+v.contested;box.appendChild(sp)}
  for(const n of (s.notes||[]).slice(0,3))box.appendChild(el("div","snote","• "+n))}
// Archetypen im Draft (cardarchetypes.archetype_map): je Archetyp die zugeordneten Picks und Pack-Karten
function renderMap(){
  const box=$("lmap"),m=live.archmap||[];box.textContent="";
  const show=m.length&&!(live.game&&live.game.active);box.classList.toggle("show",!!show);if(!show)return;
  const t=el("table"),h=el("tr");["Archetyp","Picks","Im Pack"].forEach(x=>h.appendChild(el("th",null,x)));t.appendChild(h);
  const main=live.detect&&live.detect.main;
  for(const a of m){const tr=el("tr",a.colors===main?"main":null),n=el("td");
    [...a.colors].forEach(c=>{const s=manaSym(c);if(s)n.appendChild(s)});n.append(" "+a.name);
    const p=el("td");p.appendChild(el("b",null,String(a.count)));
    if(a.picks.length)p.append(": "+a.picks.map(x=>(x.n>1?x.n+"× ":"")+x.name).join(", "));
    if(a.side)p.append(" (+"+a.side+" im Sideboard)");
    const k=el("td","pk");if(a.pack.length)k.appendChild(el("b",null,a.pack.join(", ")));else k.append("–");
    tr.append(n,p,k);t.appendChild(tr)}
  box.appendChild(t);
  box.appendChild(el("div","mnote","Nach deiner Zuordnung (Knöpfe unter den Karten); Karten ohne Zuordnung gehören keinem Archetyp an, eine Karte kann zu mehreren gehören."))}
// Im Spiel (components/gamestate.py): Chancen je Gruppe und Karten der Bibliothek
function renderGame(){
  const box=$("lgame"),g=live.game;box.textContent="";
  box.classList.toggle("show",!!(g&&g.active));if(!g||!g.active)return;
  box.appendChild(el("div","gtop","Im Spiel · Zug "+g.turn+" · Bibliothek "+g.library+" Karten · Hand "+g.hand));
  renderTricks(box,g.tricks);
  const mn=g.mana||{},mc=Object.entries(mn.colors||{}).sort((a,b)=>"WUBRGC".indexOf(a[0])-"WUBRGC".indexOf(b[0]));
  box.appendChild(el("div","lmsg","Mana "+(mn.lands||0)+(mc.length?" ("+mc.map(([c,n])=>c+"×"+n).join(" ")+")":"")+
    " · Spielbar: Karten, die du mit deinen Ländern auf dem Spielfeld bezahlen kannst (✓)"));
  const cols=el("div","gcols"),left=el("div"),right=el("div");cols.append(left,right);box.appendChild(cols);
  const t1=el("table"),h1=el("tr");
  [["Gruppe","l"],["übrig",""],["nächste Karte",""],["in 3 Karten",""]].forEach(([x,c])=>h1.appendChild(el("th",c||null,x)));t1.appendChild(h1);
  for(const r of g.groups){const tr=el("tr",r.key==="land"?"land":r.key==="removal"?"rem":r.key==="bomb"?"bomb":r.key==="castable"?"cast":null);
    tr.append(el("td","l",r.label),el("td",null,String(r.n)),el("td",null,pc(r.next)),el("td",null,pc(r.in3)));t1.appendChild(tr)}
  left.appendChild(t1);
  const rm=g.removal||{};
  if(rm.total)left.appendChild(el("div","lmsg","Removal übrig: "+rm.left+" von "+rm.total+" Karten, "+num(rm.points_left)+
    " von "+num(rm.points_total)+" Punkten."));
  if(!g.consistent)left.appendChild(el("div","lmsg","Die Bibliothek passt nicht genau zum Deck (z. B. Token oder Sideboard): Werte ungefähr."));
  const t2=el("table"),h2=el("tr");
  [["Karte","l"],["übrig",""],["nächste Karte",""],["in 3 Karten",""]].forEach(([x,c])=>h2.appendChild(el("th",c||null,x)));t2.appendChild(h2);
  for(const c of g.cards){const tr=el("tr",c.land?"land":c.bomb?"bomb":c.removal?"rem":null),n=el("td","l",(c.castable?"✓ ":"")+c.name);
    if(c.castable)n.title="Mit deinen Ländern auf dem Spielfeld bezahlbar";
    if(c.bomb){const bt=el("span","btag","♛");bt.title="Bombe: ♛ Matchwinner";n.append(" ",bt)}
    if(c.removal)n.append(" ",el("span","rtag","R"+num(c.removal)));
    tr.append(n,el("td",null,c.n+" / "+c.deck),el("td",null,pc(c.next)),el("td",null,pc(c.in3)));t2.appendChild(tr)}
  right.appendChild(t2)}
// Tricks bei offenem Mana des Gegners (components/tricks.py)
function renderTricks(box,t){
  if(!t)return;const d=el("div","tricks");
  const cols=Object.entries(t.colors||{}).map(([c,n])=>c+"×"+n).join(" ");
  d.appendChild(el("h3",null,"Tricks bei offenem Mana · Gegner offen "+t.open+(cols?" ("+cols+")":"")+" von "+t.lands+" Ländern"+
    (t.spell_colors&&t.spell_colors.length?" · zeigt "+t.spell_colors.join(""):"")+(t.hand!=null?" · Hand "+t.hand:"")));
  const list=(cards,cls)=>{const l=el("div","tl"+(cls?" "+cls:""));
    for(const c of cards){const s=el("span",c.removal?"rem":null,c.name+" "+(c.cost||"{0}")+(c.rating?" · "+(RATING_SHORT[c.rating]||c.rating):""));
      s.title=[c.name+" "+(c.cost||"{0}"),(c.type||"")+(c.pt?" · "+c.pt:""),"",c.text||"",
        c.removal?"\nRemoval "+num(c.removal)+" P.":""].join("\n").trim();l.appendChild(s)}return l};
  if(t.hand===0)d.appendChild(el("div","lmsg","Gegner hat keine Handkarten: keine Tricks."));
  else if(!t.open)d.appendChild(el("div","lmsg","Kein Mana offen: jetzt keine Tricks."));
  else if(!t.now.length)d.appendChild(el("div","lmsg","Keine Instants oder Flash-Karten mit diesem Mana."));
  else d.appendChild(list(t.now));
  const hd=t.hidden||{},hp=[];  // tricks.tricks_view(relevant_only): ausgeblendete Tricks
  if(hd.none)hp.push(hd.none+" ohne Kampfwirkung");
  if(hd.own)hp.push(hd.own+(hd.own===1?" braucht":" brauchen")+" eigene Kreatur (Gegner hat keine)");
  if(hp.length&&t.hand!==0)d.appendChild(el("div","lmsg","Ausgeblendet: "+hp.join(" · ")));
  box.appendChild(d)}
$("ldeck").onclick=async()=>{let r=null;try{r=await api("/api/live/deck",{})}catch(e){}
  if(!r||!r.ok){showErr("Deck nicht übernommen: "+((r&&r.error)||"Fehler"));return}
  pollLive(true)};
$("lmanual").onchange=async()=>{try{await api("/api/live/archetype",{arch:$("lmanual").value})}catch(e){}pollLive(true)};
// Set-Ansicht: alle Karten eines Sets von Scryfall, Kategorie und Archetypen vorab festlegen
function openSet(){$("setview").classList.add("show");
  if(!$("setcode").value)$("setcode").value=(live&&live.set)||(archetypes&&archetypes.set)||Object.keys(archsets)[0]||"";
  if(!setCards.length)loadSet()}
async function loadSet(){
  const code=$("setcode").value.trim().toLowerCase();if(!code)return;
  $("setnote").textContent="Lade Set "+code.toUpperCase()+" von Scryfall …";$("setgrid").textContent="";
  let r=null;try{r=await (await fetch("/api/setcards?set="+encodeURIComponent(code))).json()}catch(e){}
  if(!r||!r.ok){$("setnote").textContent="Set konnte nicht geladen werden: "+((r&&r.error)||"Fehler");return}
  setCards=r.cards;Object.assign(cardarch,r.cardarch||{});Object.assign(cardbest,r.cardbest||{});Object.assign(cardstats,r.cardstats||{});for(const [n,v] of Object.entries(r.ratings||{}))cats[n]=v;
  renderSet()}
function renderSet(){
  if(!$("setview").classList.contains("show"))return;
  const q=$("setsearch").value.trim().toLowerCase(),f=$("setfilter").value,g=$("setgrid");g.textContent="";
  const shown=setCards.filter(c=>{const cs=c.colors||[];
    if(q&&!(c.name+" "+(c.type||"")).toLowerCase().includes(q))return false;
    if(f==="nocat")return !catOf(c.name);if(f==="noarch")return !(cardarch[c.name]||[]).length;
    if(f==="M")return cs.length>1;if(f==="C")return !cs.length;if(f)return cs.length===1&&cs[0]===f;return true});
  shown.forEach(c=>g.appendChild(miniTile(c,{})));
  const rated=setCards.filter(c=>catOf(c.name)).length,assigned=setCards.filter(c=>(cardarch[c.name]||[]).length).length;
  $("setnote").textContent=setCards.length?("Set "+$("setcode").value.toUpperCase()+": "+setCards.length+" Karten, "+rated+
    " mit Kategorie, "+assigned+" mit Archetyp; gezeigt: "+shown.length+". Kategorie und Archetypen gelten je Kartenname für jeden Pool und den Live-Draft."):
    "Keine Karten gefunden."}
$("setbtn").onclick=openSet;$("setload").onclick=()=>{setCards=[];loadSet()};
$("setclose").onclick=()=>{$("setview").classList.remove("show");state.forEach(paint)};
$("setsearch").oninput=renderSet;$("setfilter").onchange=renderSet;
$("setcode").onkeydown=e=>{if(e.key==="Enter"){setCards=[];loadSet()}};
$("go").onclick=simulate;
$("dkgo").onclick=battleDirect;
$("catfilter").onchange=()=>state.forEach(paint);
$("search").oninput=()=>{searchQ=$("search").value.trim().toLowerCase();state.forEach(paint)};
$("sort").onchange=()=>{sortKey=$("sort").value;applySort()};
$("export").onclick=openExport;
$("ccvar").onchange=renderColorCurve;
$("ccmode").onchange=renderColorCurve;
$("suggest").onclick=suggestDeck;
$("propose").onclick=createProposal;
document.querySelectorAll(".colpick input").forEach(i=>{i.onchange=save;
  const sym=manaSym(i.value);if(sym&&i.nextSibling){i.nextSibling.textContent="";i.parentNode.appendChild(sym)}});
$("undo").onclick=undoSuggest;
$("lands").onclick=recommendLands;
$("fqvar").onchange=renderColors;
$("target").onchange=save;
$("xclose").onclick=()=>$("exportbox").classList.remove("show");
$("exportbox").onclick=e=>{if(e.target===$("exportbox"))$("exportbox").classList.remove("show")};
const fixBar=()=>document.documentElement.style.setProperty("--hbar",document.querySelector("header.bar").offsetHeight+"px");
window.addEventListener("resize",fixBar);
$("back").onclick=()=>$("results").classList.remove("show");
$("lightbox").onclick=()=>$("lightbox").classList.remove("show");
document.addEventListener("keydown",e=>{if(e.key==="Escape"){
  $("lightbox").classList.remove("show");$("exportbox").classList.remove("show")}});
$("quit").onclick=async()=>{if(!confirm("Draft-Helper beenden?"))return;
  try{await api("/api/quit",{})}catch(e){}
  document.body.innerHTML="<main><h2>Draft-Helper wurde beendet.</h2><p>Du kannst dieses Fenster jetzt schließen.</p></main>"};
(async()=>{
  const d=await api("/api/pool");pool=d.cards;archetypes=d.archetypes||null;
  cardarch=d.cardarch||{};cardbest=d.cardbest||{};archsets=d.archsets||{};cardstats=d.cardstats||{};liveVersion=d.pool_version||0;
  try{if(localStorage.getItem("dh-archclosed")==="1")$("archetypes").open=false}catch(e){}
  $("archetypes").addEventListener("toggle",()=>{try{localStorage.setItem("dh-archclosed",$("archetypes").open?"0":"1")}catch(e){}});
  // Speicherstand je Inhalt der Pool-Datei: ein anderer Kartenpool startet mit den Vorgaben der Datei
  storeKey="draft3:"+d.signature;
  try{Object.keys(localStorage).filter(k=>/^draft2?:/.test(k)).forEach(k=>localStorage.removeItem(k))}catch(e){}
  basics=d.basics.map(b=>({name:b.name,image:b.image,large:b.large,pool:b.pool,core:b.core,splash:0,nosplash:0,
    set:b.set,number:b.number}));
  const cf=$("catfilter");
  for(const [v,t] of [["","Alle Karten"],...CATS.map(c=>[c.key,c.abbr+" "+c.label]),["none","Ohne Kategorie"]]){
    const o=el("option",null,t);o.value=v;cf.appendChild(o)}
  const sel=$("sims");d.options.forEach(o=>{const op=el("option",null,o.toLocaleString("de-DE"));op.value=o;
    if(o===d.sims)op.selected=true;sel.appendChild(op)});
  await loadRatings();
  build();loadEnemies();fixBar();
  if(!colorsFromSave)setColors(defaultColors());
  if(d.live)pollLive(false);
})();
</script></body></html>
"""


SYMBOL_KEYS = ("W", "U", "B", "R", "G", "C")


def page_table():
    """Englische Ersetzungen fuer die feste Seite PAGE (components/i18n_en/drafthelper_page*.py, je Datei PAGE = {...})."""
    from components.i18n_en import drafthelper_page1, drafthelper_page2, drafthelper_page3
    return {**drafthelper_page1.PAGE, **drafthelper_page2.PAGE, **drafthelper_page3.PAGE}


def render_page():
    """Die Seite mit den vorhandenen Original-Manasymbolen (Farben und Farblos) als eingebettetem CSS."""
    have = [k for k in SYMBOL_KEYS if k in active_symbols()]
    counts = "".join(f'<option value="{n}"' + (" selected" if n == 500 else "") + f'>{n} ' + t("Kämpfe") + '</option>'
                     for n in FIGHT_COUNTS)
    return (tr_block(PAGE, page_table()).replace('<html lang="de">', f'<html lang="{html_lang()}">')
            .replace("/*SYMBOL_CSS*/", symbol_css(have)).replace("/*THEME_CSS*/", theme_css()).replace("<!--DK_COUNTS-->", counts)
            .replace("const SYMBOLS=[];", "const SYMBOLS=" + json.dumps(have, separators=(",", ":")) + ";"))
