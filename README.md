# MTG Starthand-Simulator

*English version: [README.en.md](README.en.md)*

Liest eine Deckliste, holt die Kartendaten von [Scryfall](https://scryfall.com) und simuliert viele Spiele
(On the Play und On the Draw). Das Ergebnis ist ein HTML-Bericht, der sich im Browser öffnet.

Es gibt drei Teile:

- **Goldfish-Simulation und Bericht:** Das Deck spielt allein (ohne Gegner) und wird nach Mana, Tempo, Schaden,
  Mulligans und vielem mehr ausgewertet (siehe „Was im Bericht steht“).
- **Kampfmodell und Kampfbericht:** Das Deck spielt gegen Gegnerdecks (Ordner `enemydecks`) mit Leben, Angriff,
  Blocks, Removal, Instants und vielen Kartenmechaniken. Ergebnis ist die Siegquote mit Protokollen einzelner
  Spiele (siehe „Kampf gegen Gegnerdecks“).
- **Drafthelper:** Eine Kartenseite für den Draft-Pool, auf der Varianten zusammengestellt, simuliert und gegen
  Gegnerdecks getestet werden (siehe „Draft-Helper“).

## Voraussetzungen

- Python 3.8 oder neuer, keine zusätzlichen Pakete
- Internetverbindung (Kartendaten von Scryfall)
- Die Dateien müssen so liegen: `mtg_sim.py` im Hauptordner und daneben der Ordner `components/` mit allen Bausteinen
  (`scryfall.py`, `cards.py`, `mana.py`, `simulation.py`, `report.py` …). Der Cache `scryfall_cache.json` entsteht
  automatisch neben `mtg_sim.py`.

## Starten

**Launcher (Windows und Ubuntu):** `draftgott.pyw` doppelklicken (Windows, ohne Konsolenfenster) bzw.
`python3 draftgott.pyw` (Ubuntu). Es öffnet sich ein eigenes Fenster (App-Fenster des Standardbrowsers, wenn er
Chromium-basiert ist wie Chrome, Brave, Vivaldi oder Edge; sonst von Edge, Chrome oder Chromium; ohne diese der
normale Browser. Firefox kann keine App-Fenster) mit vier Startoptionen:

- **Live-Draft:** liest MTG Arena mit (siehe „Live-Draft“). Nach dem Draft geht es im selben Fenster weiter:
  Goldfish-Simulation und Kampf gegen Gegnerdecks starten direkt im Drafthelper.
- **Setauswertung:** die Statistik deiner Drafts eines Sets; das Set wählst du im Launcher.
- **Set bewerten:** Kategorie und Archetypen je Karte festlegen.
- **Draft-Rückschau:** „Was hätte ich anders picken können?“ Jedes gespeicherte Pack als Bilder mit deinem Pick und
  der Empfehlung (siehe „Draft-Rückschau“).

Oben zeigt der Launcher, ob Python bereit ist, ob das Arena-Protokoll gefunden wurde und ob in Arena „Detailed
Logs“ an sind; darunter die Drafts je Set und die Zahl der gesammelten Gegnerdecks. Unten: Sprache (DE/EN, wird in
`daten/launcher.json` gemerkt), **Ordner öffnen** und **Beenden**. Unter Ubuntu legt **Ins Startmenü** den Eintrag
`~/.local/share/applications/draftgott.desktop` mit Symbol an (oder `python3 draftgott.pyw --desktop`).

Gestartete Funktionen laufen als eigene Prozesse weiter, ihre Meldungen stehen in `daten/log_<modus>.txt`; endet eine
mit Fehler, zeigt der Launcher die letzten Zeilen. Schließt man das Launcher-Fenster, beendet sich der Launcher nach
kurzer Zeit von selbst. Ein zweiter Doppelklick zeigt den laufenden Launcher (Port 8770).

Drafthelper und Analyse gibt es im Launcher nicht mehr als eigenen Start: gedraftet wird immer live, danach wird aus
dem Drafthelper simuliert und gekämpft. Für Entwicklung, Tests und den Turniermodus bleiben alle Parameter von `mtg_sim.py`
(z. B. `python mtg_sim.py --drafthelper _draftedcardpool.txt` oder `python mtg_sim.py --turnier wc32`).

**Ubuntu:** Python 3 mit `python3-tk` (für die Fenster über Arena). Arena läuft dort über Steam/Proton, Lutris oder
Wine; der Launcher sucht `Player.log` in diesen Ordnern und gibt den Pfad an den Live-Draft weiter. Säulen,
Steuerleiste und Seitenfenster nutzen für Klick-Durchlass und Fensterlage Windows-Funktionen und sind unter Ubuntu
eingeschränkt.

Alle Seiten (Launcher, Drafthelper, Bericht, Kampfbericht, Setauswertung, Turnierbericht, Set bewerten) teilen sich
ein Aussehen: dunkle Fläche, türkiser Akzent, Logo in der Kopfleiste (`components/theme.py`). Schriften: Space
Grotesk und JetBrains Mono, wenn installiert, sonst die Systemschrift.

## Tests

```
python -m unittest
```

im Projektordner. Es werden keine zusätzlichen Pakete und kein Netzwerk gebraucht (die Testkarten stehen in
`tests/fixtures.py`, `tests/fixtures_walkers.py` und in den Testdateien selbst); ein Lauf dauert etwa eine halbe
Minute. Die Tests decken Parser, Kartenmodell, Mana, Mulligan, Schadens- und Einsatzverzögerungs-Regeln der
Simulation (inklusive Referenzlauf mit festem Seed), das Kampfmodell (`tests/test_battle*.py`, je Ausbaustufe bzw.
Kartenpaket eine Datei), den Variantenbau und Server des Drafthelpers sowie Bericht und Kampfbericht ab. Die
Oberfläche im Browser (Sortierung, Suche, Export) ist nicht automatisch getestet.

**Arbeitsregel:** Neue Funktionen bekommen zuerst Tests, dann den Code. Neue Tests werden gegengeprüft, indem der
Code absichtlich kaputt gemacht wird (der Test muss dann fehlschlagen). Bestehende Tests werden nicht verändert,
damit sie grün werden; sollen sie wegen bewusst geändertem Verhalten angepasst werden, passiert das nur nach
ausdrücklicher Freigabe. Regelfragen werden mit dem Regelwerk `MagicCompRules_202611.txt` (Comprehensive Rules,
Fassung vom 6. November 2026; die vorige Fassung liegt als `MagicCompRules_202609.txt` daneben) im Projektordner
geklärt; Abweichungen davon stehen mit Regelnummer im Code bzw. in den Regeln des Kampfberichts.

## Ordner

- `daten/`: alle JSON-Dateien je Nutzer (Kartenbewertung, Archetyp-Zuordnung, Draft-Statistik, Scryfall-Caches,
  Fensterlagen, Kalibrierungen von Karten-Overlay und Säulen, Sideboard des Live-Drafts), dazu die Kartenpools
  `_livedraft.txt` und `_draftedcardpool.txt` und die Meldungen des Launchers (`log_<modus>.txt`).
- `decks/`: eigene Decklisten für die Analyse per Kommandozeile (z. B. `_normaldeck.txt`); ein bloßer Dateiname
  wird dort gefunden: `python mtg_sim.py _normaldeck.txt`.
- `berichte/`: alle erzeugten HTML-Berichte (Analyse, Kampf, Setauswertung, Turnier).
- `daten/obsidian/`: der Obsidian-Vault aus der Draft-Statistik (siehe „Obsidian-Export“), ebenfalls nicht im Git.
- Beide Ordner sind nicht im Git. Ein bloßer Dateiname bei `--html`, `--bewertung`, `--statistik` usw. landet im
  passenden Ordner, ein Pfad mit Ordner gilt wie angegeben. Liegen noch JSON- oder HTML-Dateien direkt im
  Projektordner, verschiebt `mtg_sim.py` sie beim Start einmalig dorthin, ebenso die Kartenpools (nichts wird überschrieben;
  `components/paths.py`).

## Aufbau des Codes

| Datei | Aufgabe |
|---|---|
| `mtg_sim.py` | Startpunkt: Decks laden, simulieren, Bericht schreiben |
| `draftgott.pyw` | Start per Doppelklick: öffnet den Launcher |
| `components/launcher.py` | Launcher: Fenster mit Live-Draft, Setauswertung und Set bewerten, Zustand von Arena, Ubuntu-Startmenü |
| `components/theme.py` | Gemeinsames Aussehen aller Seiten (Farben, Schrift, Logo, Knöpfe) |
| `components/cli.py` | Alle Kommandozeilen-Parameter |
| `components/deckfile.py` | Deckdateien und Datei-Angaben (`datei=Label`) einlesen |
| `components/scryfall.py` | Kartendaten von Scryfall holen und zwischenspeichern |
| `components/mana.py` | Kosten, Hybrid/Phyrexian, Bezahlbarkeit durch Länder |
| `components/cards.py` | Kartenmodell `Card` und alle Parser aus dem Kartentext (Länder, Landcycling, Empower Jace, Draw, Surveil, Prepared, Mana, Kampf-Schlüsselwörter, Fähigkeiten, Auslöser, Token, modale Karten, Kostensenkung …) |
| `components/conjure.py` | Alchemy: benannte Karten zum Beschwören (Conjure) mit ihren Scryfall-Texten |
| `components/removal.py` | Removal-Erkennung und Removal-Score, Flash/Deathtouch, Abwerfen |
| `components/graveyard.py` | Friedhof-Score (Zweitverwertung, Zurückholen, Ressource) |
| `components/cardkinds.py` | Kartentypen und Kartenfluss für Seitenleiste und Bericht |
| `components/synergy.py` | Synergiewert: Geber/Nehmer je Karte aus den Kartenfeldern, Deckwert (Bericht) und Synergie-Bonus im Live-Draft |
| `components/coverage.py` | Modell-Abdeckung: erkennt aus dem Kartentext, welche Effekte noch nicht simuliert werden |
| `components/jace.py` | Jace-Zustand in der Simulation, Effekt-Filter, Deck-Analyse |
| `components/mulligan.py` | Mulligan-Regeln und Starthand |
| `components/simulation.py` | Goldfish: Spielablauf, Zauber-/Landauswahl, Kostensenkung, Landcycling, Draw, Surveil, Prepared, Ramp, Messwerte |
| `components/battle.py` | Kampfmodell: zwei Spieler, Angriff, Block, Schaden, Removal, Instants, Fähigkeiten, Auslöser |
| `components/battle_report.py` | Kampfbericht (Siegquoten, Kennzahlen, Spieleliste mit Protokollen, Regeln) |
| `components/battle_server.py` | Gemeinsame Kampf-Schnittstelle für Drafthelper und Berichts-Server |
| `components/report_server.py` | Lokaler Server für den Bericht (`--bericht-server`, „Kampf simulieren“ im Bericht) |
| `components/landadvice.py` | Land-Empfehlung und „Farben und Quellen“ |
| `components/mana.py` | Kosten, Hybrid/Phyrexian, Bezahlbarkeit, Farbprüfungen (`pip_checks`) |
| `components/suggest.py` | Deckvorschlag und Zuordnung nach Kategorien im Drafthelper |
| `components/archetypes.py` | Archetypen je Set (Farbpaare mit Deckbau-Hinweisen) für Drafthelper und Bericht |
| `components/ratings.py` | Kartenbewertung des Drafthelpers (`kartenbewertung.json`, je Kartenname) |
| `components/cardarchetypes.py` | Archetyp-Zuordnung je Karte (`kartenarchetypen.json`), Archetyp-Erkennung und Rangliste des Packs |
| `components/arenalog.py` | MTG Arena: Packs und Picks aus `Player.log`, Kartennamen aus Arenas Kartendatenbank |
| `components/livedraft.py` | Live-Draft: Protokoll mitlesen, Picks in die Pool-Datei, Pack bewerten |
| `components/overlay.py` | Seitenfenster des Live-Drafts (tkinter, immer im Vordergrund) |
| `components/gamestate.py` | Im Spiel: Bibliothek aus dem Arena-Protokoll, Ziehchancen, übriges Removal |
| `components/tricks.py` | Im Spiel: Instants und Flash-Karten, die der Gegner mit offenem Mana wirken könnte |
| `components/signals.py` | Im Draft: offene Farben (Wheel, späte und genommene starke Karten), Pick Two erkennen |
| `components/draftstats.py` | Draft-Statistik (`draftstatistik.json`): Decks und Matches sammeln, Zahlen je Karte |
| `components/setreport.py` | Setauswertung als HTML-Seite (`--setauswertung`) |
| `components/draftreview.py` | Draft-Rückschau: gespeicherte Packs als Bildansicht mit Pick und Empfehlung (`--rueckschau`) |
| `components/obsidian.py` | Obsidian-Export: Drafts, Karten, Sets und Archetypen als verlinkte Notizen (`--obsidian`) |
| `components/setrating.py` | Set bewerten: Kategorie und Archetypen je Karte eines Sets (`--set-bewerten`) |
| `components/symbols.py` | Original-Manasymbole von Scryfall (Cache `scryfall_symbols.json`) |
| `components/stats.py` | Ampel-Schwellen, Zeitkennzahlen, Signifikanz-Rechnung |
| `components/html_base.py` | Gemeinsames Design (CSS im Stil des Drafthelpers), Seitenlayout, Tabellen, SVG-Diagramme |
| `components/report_sections.py` | Berichtsabschnitte Spiellogik, Deck-Vergleich, Jace |
| `components/report_cards.py` | Kartentabellen im Bericht |
| `components/howitworks.py` | Erklärseite „So funktioniert es“ |
| `components/report.py` | Bericht zusammensetzen |
| `components/drafthelper.py` | Drafthelper-Seite und -Server |
| `components/i18n.py` | Sprache (Deutsch/Englisch): `t()` für Texte, `tr_block()` für feste Vorlagen; englische Texte je Modul in `components/i18n_en/` |

## Draft-Helper (`--drafthelper`)

```
python mtg_sim.py --drafthelper
```

Liest den Kartenpool aus `_draftedcardpool.txt` (Abschnitte `Deck` und `Sideboard`, Zeilen wie in den Deckdateien,
mit Setcode und Nummer) und öffnet im Browser eine Seite mit allen Karten als Bild (Daten und Bilder von Scryfall).
Eine andere Datei geht so: `python mtg_sim.py --drafthelper meinpool.txt`.
`_draftedcardpool.txt` liegt im Ordner `daten` und nicht im Git: Jeder legt seinen eigenen Pool an, z. B. mit dem
Deck-Export aus MTG Arena, und `git pull` überschreibt ihn nie. Fehlt die Datei, bricht der Drafthelper sofort mit
einer Meldung ab, die beschreibt, wie die Datei aussehen muss.

- Jede Kopie einer Karte (außer Standardländern) wird einzeln als **Core**, **Splash**, **NoSplash** oder **Aus** markiert. Vorbelegung:
  Deck = Core, Sideboard = Aus.
- **Kategorie je Karte** (Auswahl unter dem Bild, gilt für alle Kopien, höchstens eine): **♛ Matchwinner** (die Bombe:
  entscheidet ein Match allein, kommt immer rein, notfalls als Splash), **★ Splashworthy**
  (entscheidet Spiele allein, soll auf jeden Fall rein, auch wenn wir die Farbe nicht spielen), **MustPlay**
  (wird gespielt, wenn wir diese Farbe spielen), **Playable** (solide, wird meist gespielt, wenn wir die Farbe
  spielen, aber nicht zwingend; im Draft zwischen MustPlay und Filler, keine starke Karte), **Filler** (füllt auf, wenn wir die Farbe spielen und nicht
  splashen) und **NeverPlay** (zu schlecht oder zu situativ). Die Kategorie ist unabhängig von
  Core/Splash/NoSplash/Aus und beeinflusst die Simulation nicht. Die Kopfleiste zählt je Kategorie und hat einen
  Filter „Karten zeigen“. Die Kategorien stehen je Kartenname in `kartenbewertung.json` im Ordner `daten` (nicht im
  Git, jeder Nutzer bewertet selbst) und gelten für jeden Kartenpool: ändert sich der Pool, sind bewertete Karten
  schon eingestuft. Gespeichert wird bei jedem Klick; die Datei ist alphabetisch sortiert und von Hand
  bearbeitbar. Mit `--bewertung DATEI` gilt eine andere Datei (z. B. je Nutzer). Kategorien aus älteren
  Browser-Speicherständen werden beim ersten Start einmal übernommen. Zuordnung, Standardländer, Zielgröße und
  Farben merkt sich weiter der Browser je Pool.
- **Archetypen des Sets:** Sind für das Set des Pools (häufigstes Set der Nicht-Länder) Archetypen in
  `components/archetypes.py` hinterlegt (derzeit TRK, FRA und SOS), zeigt die Seite sie über den Karten mit Hinweisen zum
  Deckbau; der Archetyp der Core-Farben (die zwei Farben mit den meisten Core-Karten) ist hervorgehoben. Der
  Bericht zeigt im Abschnitt „Deck“ den Archetyp der Hauptfarben des Decks.
- **Deckvorschlag (eigenes drittes Deck):** Über den Karten stehen **Zielgröße** (Standard 40, wählbar 10 bis 200,
  alle Länder zählen mit), die **Farben** (W U B R G, vorbelegt mit den Farben des Cores) und der Button
  **Deckvorschlag erstellen**. Der Vorschlag baut aus den Kategorien ein eigenes Deck und lässt deine Zuordnung
  unverändert:
  - MustPlay, Playable und Filler kommen nur rein, wenn alle Farben der Karte gewählt sind (Farblos immer).
  - Splashworthy kommt immer rein; liegt die Farbe außerhalb der gewählten, ist die Karte ein Splash.
  - NeverPlay und Karten ohne Kategorie kommen nicht rein.
  - Länder: Nicht-Standardländer zählen als Länder, Standardländer werden bis zur Faustregel ergänzt (40 Karten:
    17, 60 Karten: 22; Bereich 15 bis 17 bzw. 20 bis 24, dazwischen linear) und nach den Farbsymbolen verteilt, je
    Splash-Farbe bis zu 3. Weicht die Länderzahl vom Bereich ab, steht ein Hinweis da.
  - Auffüllen: Playable vor Filler, dann Reihenfolge nach der gewählten Sortierung, danach Farben, die schon im Deck sind, danach Manawert
    aufsteigend.
  Mit dem Haken **mitsimulieren** wird der Vorschlag beim Simulieren als weitere Variante („Vorschlag“) neben Splash
  und NoSplash verglichen, und die Deckliste-Export-Ansicht zeigt ihn als dritte Spalte.
- **Zuordnung nach Kategorien setzen:** Der frühere Deck-Vorschlag: schreibt die Kategorien in die Zuordnung
  (MustPlay → Core, Matchwinner und Splashworthy → Splash, NeverPlay → Aus, Playable und danach Filler füllen zuerst Core, dann NoSplash auf die
  Zielgröße). **↶ Rückgängig** stellt den Stand davor wieder her.
- **Übersicht links:** Karten je Farbe (Weiß, Blau, Schwarz, Rot, Grün, Mehrfarbig, Farblos, Länder) mit Pool-Menge,
  Zuordnung (Core/Splash/NoSplash) und Kategorien. Gezählt werden Kopien ohne Standardländer.
- **Suche und Sortierung:** Das Suchfeld über den Karten filtert nach Name oder (englischem) Typ, z. B. „Creature“.
  Die Sortierung (Manawert, Name, Farbe, Zuordnung, Kategorie) ändert nur die Anzeige, nicht die Zuordnungen.
- **Mana-Kurve links:** Anzahl der Nichtland-Karten je Manawert für Splash- und NoSplash-Variante nebeneinander,
  dazu Kartenzahl und Ø Manawert je Variante.
- **Mana-Kurve nach Farben (links):** Eine zweite Kurve unter der Mana-Kurve zeigt die Nichtland-Karten einer wählbaren
  Variante (Splash oder NoSplash) nach Manawert und Farbe. Zwei Ansichten: **Mehrfarbige gesondert** (gestapelt, jede
  Karte genau einmal, mehrfarbige Karten bilden ein goldenes Segment „Mehrfarbig“) und **Je Farbe** (eine mehrfarbige
  Karte zählt bei jeder ihrer Farben, die Balken ergeben dann mehr als die Kartenzahl). Eine Erklärung wechselt mit der
  Ansicht; darunter stehen Kartenzahl, mehrfarbige und farblose Karten sowie die vorkommenden Farbkombinationen
  („Schwarz/Rot 4 · Schwarz/Grün 1“).
- **Kartentypen je Variante (links):** Unter der Mana-Kurve steht für die Splash- und die NoSplash-Variante, wie
  viele Karten (Kopien, mit Standardländern) es gibt: Karten gesamt, Kreaturen, Instants, Sorceries, Artefakte,
  Verzauberungen, Planeswalker, Länder (davon Nicht-Standard-Länder) sowie Empower Jace (Karten und die Summe der
  sofortigen Loyalty beim Wirken oder Betreten, ohne X und ohne Auslöser). Artefakte und Verzauberungen zählen ohne
  Kreaturen und Länder; eine Karte kann in mehreren Zeilen stehen. Unterschiede zwischen den Varianten sind fett.
  Darunter steht der **Kartenfluss**: Karten, die ziehen (Draw, auch Cycling), Länder oder Karten suchen (Search,
  auch Landcycling), Surveil, Scry, Explore oder Mill haben. Mill ist getrennt nach „sich selbst“ (z. B.
  „Mill three cards“) und „Gegner möglich“ („target opponent mills“, „each opponent mills“; „target player mills“ und
  „each player mills“ zählen in beiden Zeilen, weil sie auch dich treffen können). Eine Karte zählt einmal gesamt und je Art. Es erscheinen nur
  Arten, die im Pool vorkommen. Auslöser, die nur auf Ziehen oder Scry/Surveil reagieren („whenever you draw …“),
  und Ziehen des Gegners zählen nicht; Empower Jace hat eine eigene Zeile.
  In „Kartentypen“ stehen außerdem Flash, Deathtouch, Removal (Score mit Ampel: grün ab 4, gelb ab 2,5 Punkten je
  40 Karten), Manaquellen und Prepared-Karten.
- **Farben und Quellen (links):** je Farbe die verlangten Symbole und die Quellen (Länder und Manaquellen) der
  Varianten, mit den Original-Manasymbolen von Scryfall.
- **Länder empfehlen:** setzt die Standardländer je Gruppe und ordnet passende Nicht-Standardländer zu. Ein
  Nicht-Standardland passt nur, wenn alle seine Farben im Deck sind; mindestens 3 Quellen je verlangter Farbe, der Rest
  nach Hypergeometrie; Länder = Zielgröße minus Zauber, begrenzt auf 15 bis 17.
- **Kampf simulieren:** Nach dem Simulieren lassen sich die Varianten gegen ein Gegnerdeck aus dem Projektordner
  (Ordner `enemydecks`) antreten lassen, mit wählbarer Zahl der Kämpfe; der Kampfbericht erscheint auf der Seite (siehe „Kampf gegen Gegnerdecks“).
- **Deckliste exportieren:** Der Button in der Kopfleiste zeigt beide Varianten im Arena/MTGO-Importformat
  (`Deck` und `Sideboard`, mit Set und Nummer), zum Kopieren oder Speichern als `draftgott_splash.txt` bzw.
  `draftgott_nosplash.txt`. Deck = Core + Gruppe der Variante + Standardländer, Sideboard = alle übrigen Karten.
- **Bericht, Abschnitt „Great in this deck!“:** listet je Variante die ★ Splashworthy- und MustPlay-Karten des
  Decks (mit Bereich) und weist darauf hin, wenn eine MustPlay-Karte (in der Splash-Variante auch eine
  Splashworthy-Karte) im Deck fehlt oder eine NeverPlay-Karte enthalten ist.
- **Standardländer** (Plains, Island, Swamp, Mountain, Forest) werden nicht als Einzelkarten markiert, sondern oben
  als Menge je Gruppe eingestellt (Core / Splash / NoSplash, mit − und +). Startwert ist die Anzahl im Deck der
  Datei als Core. Länder, die nicht im Pool sind (z. B. Swamp für einen anderen Splash), lassen sich ebenfalls
  hinzufügen.
- **Start:** über den Launcher (siehe „Starten“) als Live-Draft, oder per Kommandozeile `python mtg_sim.py --drafthelper _draftedcardpool.txt` (mit `--lang en` auf Englisch). Zum Beenden den Button „Beenden“ auf der Seite benutzen.
- **Simulieren** baut die Varianten *Core + Splash* und *Core + NoSplash*, simuliert beide und zeigt den
  Vergleichsbericht direkt auf der Seite (zusätzlich als Datei, siehe `--ausgabe`). Danach geht es mit
  „Zurück zu den Karten“ weiter.
- Die Simulationsparameter (`--sims`, `--seed`, `--turns` …) kommen von der Kommandozeile, die Spielanzahl lässt
  sich auf der Seite ändern.
- Der Server läuft nur lokal (127.0.0.1, Port 8765, ist er belegt, ein freier Port). Beenden: Button „Beenden“ oder Strg+C im Terminal.
- Wird weder Splash noch NoSplash markiert, wird nur das Core-Deck simuliert.
- **Archetyp-Zuordnung je Karte:** Unter jeder Karte eines Sets mit Archetypen stehen Knöpfe mit den Farbpaaren der
  Archetypen; ein Klick ordnet die Karte zu (mehrere möglich). Gespeichert je Kartenname in `kartenarchetypen.json`
  (nicht im Git, `--archetypen DATEI`). Der Archetyp-Kasten zählt die zugeordneten Core-Karten und hebt den
  erkannten Archetyp hervor (Regel siehe „Live-Draft“), der Bericht zeigt dasselbe.
- **Set-Karten bewerten:** lädt alle Karten eines Sets von Scryfall (Cache `scryfall_set_cache.json`), um Kategorie
  und Archetypen schon vor dem Draft festzulegen.

### Live-Draft (`--live`)

Im Launcher **Live-Draft starten** oder `python mtg_sim.py --drafthelper _livedraft.txt --live`. Der Drafthelper
liest das Protokoll von MTG Arena mit (`Player.log`, wie 17Lands oder Untapped; das Spiel selbst wird nicht berührt).
In Arena muss unter Optionen → Konto „Detailed Logs (Plugin Support)“ eingeschaltet sein.

- **Picks:** landen sofort in der Kartenpool-Datei (`daten/_livedraft.txt`, nicht im Git); die Seite lädt neu und zeigt
  den Pool. Ein neuer Draft beginnt die Datei von vorn, ein laufender Draft wird beim Start nachgelesen. Kartennamen
  aus Arenas Kartendatenbank im Installationsordner, sonst über die `arena_id` von Scryfall.
- **Aktuelles Pack:** oben auf der Seite als Rangliste. Punkte = Kategorie (★ 4, MustPlay 3, ohne 1,5, Filler 1) + 3,
  wenn die Karte dem Archetyp zugeordnet ist (grün), sonst + 1, wenn ihre Farben passen; NeverPlay immer 0.
  Kategorie und Archetypen lassen sich direkt am Pack festlegen.
- **Archetyp:** jeder Pick zählt mit dem Gewicht seiner Kategorie (★/MustPlay 2, ohne/Filler 1, NeverPlay 0) für
  jeden Archetyp, in dessen Farben er liegt, und noch einmal für jeden, dem er zugeordnet ist. Erkannt ist der
  Archetyp mit den meisten Punkten (mindestens 3, allein vorn), sonst „noch offen“. Selbst festlegen über die Auswahl.
- **Seitenfenster:** kleines Fenster, immer im Vordergrund, mit Archetyp und Rangliste (● zugeordnet, ○ Farben
  passen). Arena im Fenster oder randlosen Vollbild spielen. `--kein-overlay` schaltet es ab, `--overlay URL` öffnet
  es einzeln, `--arena-log DATEI` nimmt ein anderes Protokoll.
- **Steuerfenster:** Leiste oben in der Bildschirmmitte mit je einem Schalter pro Fenster: ▤ Seitenfenster,
  ⚡ Trick-Warner, ▦ Karten-Overlay, ◫ Säulen über Arena, ⊕ kalibriert. Hell = an und zu sehen, gedämpft = an, aber
  gerade nicht gebraucht, dunkel = aus; ⚠ = Hinweis im Mausfenster. Fenster erscheinen nur bei Bedarf: Trick-Warner
  im Spiel, Seitenfenster nach dem Draft und im Spiel (beim Draften übernehmen die Säulen, ohne Karten-Overlay mit der
  Rangliste des Packs; ohne Draft und Spiel bleibt es zu). Am Griff ⠿ verschieben, ✕ schließt alle Fenster und beendet draftgott (die Konsole geht mit zu).
  Steuerleiste, Seitenfenster und Trick-Warner merken sich ihre letzte Lage (und Breite) für den nächsten Start
  (`fensterlage.json`, nicht im Git; liegt sie außerhalb der Bildschirme, gilt wieder die Standardlage).
- **Karten-Overlay:** legt beim Picken Rang, Bewertung, Punkte, Archetyp-Passung, Removal, Kartenfluss, Synergie und
  die eigene Siegquote direkt auf die Karten im Arena-Fenster (Rahmen lila = Top-Pick, grün = passt, grau = fremd).
  Einmal bei vollem Pack im Steuerfenster „Kalibrieren“ und fünf Kartenecken anklicken (gespeichert in
  `kartenoverlay.json`, nicht im Git). Die Karten liegen wie in Arena nach Seltenheit, Farbe und Sammlernummer, jede zeigt klein
  ihren Namen zur Kontrolle; Klicks gehen durch zu Arena; zeigt die Maus auf eine Karte, verschwinden die
  Zahlen auf allen anderen Karten, damit die große Kartenansicht von Arena frei bleibt. Solange es an und kalibriert ist, lässt das
  Seitenfenster Pack-Liste und Top-Pick weg (Signale, Archetyp-Tracker und Tipps bleiben).
- **Säulen über Arena:** beim Draften zwei feste Säulen im freien Platz von Arenas Draft-Bildschirm (Schalter
  „Säulen über Arena“ im Steuerfenster). Links neben dem Pack die Zahlen deines Decks: Kreaturen (Ziel 15) und
  Removal-Punkte (Ziel 4, gelb ab 2,5 wie im Bericht) groß mit Balken, darunter Kurve, Farben, Kartenfluss und
  Spacecraft, über alle Picks außer dem Sideboard (ein Splash zählt mit). Zwischen Pack und Deckliste alles zum Pick:
  oben die Signale offener Farben als Manakreise (offen groß, umkämpft grau), Warnung zur Kurve, Top-Pick (nur ohne
  Karten-Overlay), Archetyp-Rangliste, Wechsel mit Sideboard und Tipps. Der Knopf „Picks & Sideboard“ unten links
  öffnet über dem Pack alle Picks nach Farbe und Manawert (● = Kreatur); ein Klick legt eine Karte ins Sideboard oder
  zurück, wie „Aus“ auf der Seite (die Seite übernimmt den Stand). Mit
  Kalibrierung des Karten-Overlays richten sich die Säulen nach dem Kartenraster. Bei anderer Auflösung oder
  anderem Seitenverhältnis: im Steuerfenster neben „Säulen über Arena“ auf „Kalibrieren“ und je Säule die Ecke oben
  links und unten rechts anklicken (gestrichelt die jetzige Lage, Entf = Standardlage; gespeichert in
  `saeulen.json`, nicht im Git). Klicks gehen durch; zeigt die Maus auf eine Karte,
  werden sie fast durchsichtig. Solange Säulen und Karten-Overlay das Pack zeigen, tritt das Seitenfenster zur Seite.
- **Kennzahlen der Picks:** Kreaturen, Removal (Karten und Punkte wie im Bericht) und Kartenfluss der Picks, mit
  erkanntem Archetyp zusätzlich nur in dessen Farben. Pack-Karten zeigen ihre Removal-Punkte.
- **Spacecraft:** Hat der Pool Spacecraft, zählen Typ-Übersicht (Zeile „Spacecraft (Karten)“), Bericht,
  Live-Bereich, Seitenfenster, minimierter Kasten und Stream-Overlay sie mit („Spacecraft n“).
- **Sideboard im Draft:** Arena protokolliert das Verschieben ins Sideboard während des Drafts nicht. Einen Pick im
  Drafthelper auf **Aus** stellen: Er landet im Abschnitt Sideboard der Pool-Datei und zählt nicht mehr zum Plan
  (Archetyp, Kennzahlen, Kurve, Synergie). Läge mit dem Sideboard ein anderer Archetyp vorn, erscheint
  „↔ Wechsel möglich“. Gespeichert je Draft in `_livedraft_sideboard.json` (nicht im Git).
- **Archetypen im Draft:** Tabelle (und im Seitenfenster kurz) je Archetyp mit den zugeordneten Picks und
  Pack-Karten. Nur die eigene Zuordnung zählt: Karten ohne Zuordnung gehören keinem Archetyp an, eine Karte kann zu
  mehreren gehören.
- **Tipps zum Archetyp:** Ist ein Archetyp erkannt (oder gewählt) und hat das Set Archetypen mit Hinweisen
  (`components/archetypes.py`), stehen dessen Tipps während des Drafts unten auf der Seite und im Seitenfenster.
- **Im Spiel: Ziehchancen:** Während eines Spiels zeigen Seite und Seitenfenster die eigene Bibliothek (Deck beim
  Spielstart minus Hand, Spielfeld, Friedhof, Exil, Stapel): je Gruppe (Land, Kreatur, Removal, Quellen je Farbe)
  und je Karte die Chance für die nächste Karte und für mindestens eine unter den nächsten 3 Karten
  (hypergeometrisch), dazu übriges Removal (Karten und Punkte). Gilt für jedes Spiel (`components/gamestate.py`).
  „Spielbar“: Karten, die mit den eigenen Ländern auf dem Spielfeld bezahlbar sind (Haken an der Karte).
  In der Kartenliste ist Removal farbig hinterlegt, Bomben (♛ Matchwinner) lila mit ♛.
- **Im Spiel: Tricks bei offenem Mana:** Oben in der Spielansicht der Seite und im Trick-Warner (eigenes Fenster links
  unter dem Steuerfenster, nur im Spiel) alle Instants und Flash-Karten des Sets, die der
  Gegner mit seinen ungetappten Ländern jetzt wirken könnte. Hat er Zauber in mindestens zwei Farben gezeigt, nur Tricks in diesen Farben (und denen seiner
  Standardländer). Aktivierbare Fähigkeiten zählen nicht (`components/tricks.py`).
- **Offene Farben:** Signale im Draft (`components/signals.py`): eine starke Karte (MustPlay oder höher), die mit dem
  Pack zurückkommt (Wheel, +2), spät im Pack liegt (mindestens 3 andere Spieler, +1) oder von anderen genommen wurde
  (umkämpft, −1). Pick Two wird an zwei Karten je Pick erkannt; das Wheel daran, dass ein früheres Pack wiederkommt.
- **Seitenfenster minimieren:** Knopf oben rechts oder Doppelklick: kleiner Kasten mit den Chancen auf Removal, Land
  und Kreatur, mit Bombe im Deck auch auf eine spielbare Bombe (im Draft Pick, Archetyp, beste Karte). Im Spiel ist der Knopf „Deck übernehmen“ ausgeblendet.
- **Deck-Übersicht nach dem Draft:** Nach dem Draft und zwischen den Spielen zeigt das Seitenfenster statt „Pick 43“
  Archetyp und Bilanz, Karten/Länder/Zauber mit Ø Manawert, Mana-Kurve, Kreaturen, Removal, Kartenfluss, Zauber je
  Farbe und die Bomben (nur Matchwinner) des in Arena abgegebenen Hauptdecks (vorher: aller Picks).
- **Deck übernehmen:** Nach dem Draft (42 Picks oder sobald Arena ein Deck meldet) erscheint auf der Seite und im
  Seitenfenster der Knopf „Deck + Sideboard übernehmen“. Er wird klickbar, sobald der Deckbau in Arena mit „Fertig“
  abgeschlossen ist, und schreibt Deck (mit Standardländern) und Sideboard in die Kartenpool-Datei: Deckkarten auf
  Core, Sideboard auf Aus. Das Deck zählt nur, wenn mindestens 80 % seiner Karten aus den Picks stammen.
- **Draft-Statistik:** Je Draft werden Picks, jedes gesehene Pack (mit den eigenen Picks daraus), abgegebenes Deck und Match-Ergebnisse (je Game und Match) in
  `draftstatistik.json` gesammelt (nicht im Git, `--statistik DATEI`), nur Draft- und Sealed-Events. Beim Start wird
  auch `Player-prev.log` nachgelesen; doppelt Gelesenes zählt nicht doppelt. An jeder Karte, im Seitenfenster und
  im Bericht: gedraftet, im Deck, Siegquote der Games mit der Karte im Hauptdeck (unter 20 Games grau). Bei Pick Two
  und Drafts mit Menschen nennt das Protokoll beim Draften kein Event: das Set kommt dann aus den Karten, das Event
  mit dem ersten passenden Deck. `--statistik-neu` baut die Statistik aus beiden Protokolldateien neu auf.

- **Gegnerdecks aus Decks mit Höchststand:** Holt ein mitgelesener Draft die höchste Zahl an Match-Siegen seines
  Formats (Pick Two 4, Traditional 3, sonst 7), wird sein Deck (mit Sideboard) einmal als
  `enemydecks/drafted_<SET>_<N>wins_<Farben>_<JJJJ-MM-TT>_<hhmm>.txt` gespeichert (z. B. `4wins` bei Pick Two). Farben aus den
  Nicht-Land-Karten des Hauptdecks, die stärkste zuerst; bis 2 Karten als Splash (`redwhitesplashblue`). Vorhandene
  Dateien werden nie überschrieben. Das Seitenfenster feiert die Aufnahme in die „Hall of Fame“ mit Pokal und
  Konfetti.

### Setauswertung (`--setauswertung [SET]`)

Im Launcher **Auswertung öffnen** (oder `python mtg_sim.py --setauswertung [SET]`): schreibt `setauswertung_<set>.html` aus der Draft-Statistik und öffnet sie
(ohne SET das Set mit den meisten Drafts). Abschnitte: Überblick, Archetypen, beste und schwächste Karten (ab 10
Games), alle Karten (sortierbar: gedraftet, Ø Pick-Nummer im Pack, im Deck, Games, Siegquote, Matches), Bewertung
gegen Ergebnis je Kategorie, Liste der Drafts.

### Draft-Rückschau (`--rueckschau`)

Im Launcher **Rückschau öffnen** (oder `python mtg_sim.py --rueckschau`): schreibt `berichte/draftrueckschau.html`
aus den gespeicherten Packs (Pack-Protokoll) und öffnet sie. Oben wählst du den Draft (neueste zuerst, mit Format,
Bilanz und Archetyp). Je Pack (P1p1, P1p2 …) stehen die Kartenbilder nach den Punkten des Live-Drafts (Kategorie,
Archetyp-Zuordnung, Synergie zu den Picks davor), die beste zuerst; dein Pick hat einen türkisen Rahmen, die
Empfehlung (bei Pick Two die besten zwei) einen gestrichelten gelben. Kacheln oben: wie oft du wie die Empfehlung
gepickt hast, wie viele Punkte liegen geblieben sind, Archetyp des fertigen Decks und Bilanz; dazu die fünf größten
Abweichungen. Schalter **Damals** (Archetyp, wie ihn der Live-Draft bis zu diesem Pack erkannt hatte) und **Mit
Endarchetyp** (Archetyp des fertigen Decks, also mit dem Wissen von heute); **Nur Abweichungen** blendet passende
Picks aus. Gerechnet wird mit deinen Bewertungen von heute. Maus auf eine Karte vergrößert sie.

### Obsidian-Export (`--obsidian [ORDNER]`)

Der Live-Draft schreibt die Draft-Statistik zusätzlich als verlinkte Markdown-Notizen in einen
[Obsidian](https://obsidian.md)-Vault, standardmäßig `daten/obsidian` (wie alle eigenen Daten nicht im Git; der
Ordnername `obsidian/` ist auch an anderer Stelle im Projekt per `.gitignore` ausgeschlossen). Er aktualisiert sich
beim Start und einige Sekunden nach jeder Änderung (Pick, Deck, Match), nur mit Kartendaten aus dem Scryfall-Cache.
Von Hand: `python mtg_sim.py --obsidian` (oder `--obsidian D:/MeinVault` für einen anderen Ordner).

- `Drafts/<Datum> <SET> <Format>.md`: Bilanz, Archetyp, Deck, Sideboard, Picks je Pack, gesehene Packs (P1p1 … mit
  Kartenzahl, eigener Pick fett), Matches, Gegnerdeck.
- `Cards/<Name>.md`: je gedraftete Karte Set, Kosten, Bewertung, Archetypen, Zahlen wie in der Setauswertung, Kartentext.
- `Sets/<SET>.md` und `Archetypes/<SET> <Farben> <Name>.md`: Summen, Spielhinweise, zugeordnete Karten, Drafts.

In Obsidian „Ordner als Vault öffnen“ wählen, dann die Graph-Ansicht (Strg+G); die Ordner haben eigene Farben
(`.obsidian/graph.json`, nur angelegt, wenn es fehlt). Eigene Gedanken gehören unter die Zeile `%% draftgott … %%` am
Ende einer Notiz und bleiben bei jedem Export erhalten; Dateien ohne die Kennung `draftgott: generated` im Kopf
werden nie angefasst. Geschrieben werden nur geänderte Notizen.

### Set bewerten (`--set-bewerten [SET]`)

Im Launcher **Set bewerten starten** (oder `python mtg_sim.py --set-bewerten`): öffnet eine eigene Seite im Browser. Zuerst ein fertig umgesetztes Set wählen
(alle Sets mit Archetypen, derzeit **TRK** und **FRA**), dann je Karte die Kategorie (♛ Matchwinner bis NP
NeverPlay) und die Archetypen festlegen (Klick: neutral → grün = passt gut → lila = bester Archetyp → neutral).
Schneller geht es mit der Tastatur: Maus auf die Karte, Taste **1–6** setzt die Kategorie, **0** entfernt sie.
Ein Klick aufs Kartenbild öffnet die **Großansicht**: Karte groß, Kategorie- und Archetyp-Knöpfe mit Namen, mit **← →**
(Tasten oder Pfeilknöpfe) zur vorigen/nächsten der gerade gezeigten Karten, **Esc** schließt.
Filter: Suche, „Noch offen“, ohne Kategorie, ohne Archetyp, Farbe, Seltenheit; der Balken oben zeigt den Fortschritt
(fertig = Kategorie und Archetyp, NeverPlay braucht keinen Archetyp). Alles wird sofort in `kartenbewertung.json` und
`kartenarchetypen.json` gespeichert und gilt je Kartenname für jeden Pool, den Drafthelper und den Live-Draft – man
bewertet ein Set also einmal und nicht nach jedem Draft. Mit SET (z. B. `--set-bewerten FRA`) startet die Seite
gleich in diesem Set.

## Schnellstart

```
python mtg_sim.py deck.txt
```

Das schreibt `mtg_bericht.html` in den aktuellen Ordner und öffnet den Bericht im Browser. Auf manchen Systemen
heißt der Befehl `python3`. Im Terminal erscheinen nur kurze Statusmeldungen (Laden, Simulieren, Speicherort).

Standardmäßig werden 10 000 Spiele pro Modus simuliert. Das dauert etwas, liefert aber stabile Zahlen. Für einen
schnellen Test reicht zum Beispiel `--sims 1000`.

### Decks vergleichen

**Herkunft der Karten:** Mit `--core` zeigt die Deckliste im Abschnitt „Deck“ alle Karten aus allen Dateien, jede Zeile mit
ihrem Bereich (z. B. `Core`, `Splash`, `Nosplash`). Mengen werden pro Bereich getrennt geführt, eine Karte kann in mehreren
Bereichen stehen: `Plains` mit 6 im Kern und 3 in `_nosplash.txt` erscheint als zwei Zeilen (6 × Core, 3 × Nosplash), im
Deck mit der Nosplash-Variante sind es 9. Die Bereiche sind farbig: Kern blau, erste Variante rot, zweite Variante gelb
(weitere ebenfalls gelb). Bereiche, die nicht zum gezeigten Deck gehören, sind blass dargestellt.
Der Bereichsname ist der Dateiname ohne führenden Unterstrich. Eigener Name: `_nosplash.txt=NoSplash` (auch bei `--core`
und `--deckalt`).

Mit gemeinsamem Kern (z. B. `core.txt` mit 32 Karten, `whitesplash.txt` und `nosplash.txt` mit je 8 Karten):

```
python mtg_sim.py whitesplash.txt nosplash.txt --core core.txt --seed 42
```

Die erste Variante ist die Basis, alle weiteren werden mit ihr verglichen. Ohne `--core` enthält jede Datei ein
vollständiges Deck.

Kerndeck mit mehreren Varianten für die letzten Karten (Splash, Removal-Paket, Kartenzieh-Motor …): Jede Variante ist
eine eigene Deckdatei. Die erste Datei ist die Basis, alle mit `--deckalt` angegebenen Decks werden dagegen verglichen:

```
python mtg_sim.py kern_mit_giants.txt --deckalt kern_splash.txt --deckalt kern_removal.txt --seed 42
```

## Format der Deckdatei

```
About
Name Mein Deck

Deck
17 Plains
4 Beispielkarte
4 Grand Entryway // Elegant Rotunda

Sideboard
2 Andere Karte
```

- Gelesen wird nur der Abschnitt `Deck`. `Sideboard`, `Commander` und `Companion` werden ignoriert.
- Zeilen haben die Form `Anzahl Kartenname`, ein `x` hinter der Zahl ist erlaubt. Set-Kürzel in Klammern am
  Zeilenende werden ignoriert.
- Die Zeile `Name ...` im Abschnitt `About` wird als Titel des Berichts verwendet, sonst der Dateiname.
- Karten, die Scryfall nicht findet, werden übersprungen. Sie erscheinen als Hinweis oben im Bericht.

## Parameter

Alle Parameter sind optional. Nur `deckfile` (die Deckdatei) ist Pflicht.

### Deck-Vergleich

| Parameter | Standard | Wirkung |
|---|---|---|
| `--core DATEI` | keiner | Kern-Deckliste (z. B. 32 Karten). Sie wird zu **jeder** angegebenen Deckdatei hinzugefügt. Die Dateien enthalten dann nur die Varianten (z. B. je 8 Karten). Name und Bericht-Titel kommen aus der Variante. |
| `--deckalt DATEI` | keiner | Weitere Deckliste, die mit dem Hauptdeck verglichen wird. Darf mehrfach angegeben werden. Alle Decks werden mit denselben Einstellungen simuliert. Gleiche Deck-Namen werden mit „(2)“ usw. unterschieden. |

### Umfang der Simulation

| Parameter | Standard | Wirkung |
|---|---|---|
| `--sims N` | `10000` | Anzahl der **gespielten** Spiele pro Modus (Play und Draw). Verlorene Spiele durch Mulligan kommen zusätzlich dazu und werden nicht mitgezählt. |
| `--seed N` | zufällig | Startwert des Zufallsgenerators. Mit gleichem Seed und gleichen Decklisten kommt exakt derselbe Bericht heraus. Jedes Deck bekommt daraus einen eigenen, festen Startwert. |
| `--turns N` | `3` | Bis zu welcher Runde die Hauptauswertung läuft: Spalten bei „Zauber pro Runde“, Kreaturen auf dem Feld nach Runde N und die Mana-Screw-Regel („weniger als N Länder auf dem Feld“). Die Ampelfarben gibt es nur für Runde 1 bis 3. |
| `--max-runden N` | `15` | Beobachtungszeitraum für Flood, Tempo (Hand leer, Top Card), Schaden und schnellsten Lethal. Jedes Spiel läuft mindestens so lange. |
| `--curve-runden N` | `6` | Bis zu welcher Runde die Curve-Auslastung berechnet wird (Tabellen und Diagramm). |

Die tatsächliche Länge eines Spiels ist der größte der drei Werte `--max-runden`, `--turns` und `--curve-runden`.

### Schwellenwerte für Kennzahlen

| Parameter | Standard | Wirkung |
|---|---|---|
| `--schaden N` | `20` | Gesamtschaden der Kreaturen, dessen erste Runde gemessen wird („Ø Runde für N Schaden“, Liniendiagramm, schnellster Lethal). |
| `--flood N` | `11` | Ab so vielen gezogenen Ländern (Starthand inklusive) bis zur Runde `--max-runden` gilt ein Spiel als geflutet. Bei weniger Runden ist der Wert schwerer zu erreichen. |

### Mulligan

| Parameter | Standard | Wirkung |
|---|---|---|
| `--ohne-mulligan` | aus (Mulligans aktiv) | Schaltet Mulligans ab: Jede 7-Karten-Hand wird gespielt. Der Abschnitt „Mulligan“ im Bericht entfällt. |
| `--min-handkarten N` | `5` | Fällt die Starthand durch Mulligans unter N Karten, gilt das Spiel als verloren und wird nicht gespielt. Bei `4` darf also noch auf 4 Karten gespielt werden. |

Die Mulligan-Regeln selbst (keine spielbare Karte nach Farben, 6 oder mehr Länder, höchstens 2 Länder bei weniger als
3 spielbaren Karten, Ausnahme Landcycling) und der London-Mulligan sind fest eingebaut. Siehe „Feste Annahmen“.

### Landcycling

Diese Parameter wirken nur, wenn das Deck Karten mit Landcycling enthält (zum Beispiel „Basic landcycling {2}“).

| Parameter | Standard | Wirkung |
|---|---|---|
| `--ohne-landcycling` | aus (Landcycling aktiv) | Die Karten werden nur normal gespielt, nie gecycelt. Gut zum Vergleichen, was die Cycler dem Deck bringen. Der Abschnitt „Landcycling“ entfällt. |
| `--landcycling-runden N` | `3` | Bis zu welcher Runde ein fehlender Landdrop per Landcycling gesichert wird (Pflicht-Cycling, wenn kein Land auf der Hand ist). |
| `--landcycling-max-laender N` | `6` | Eine nicht spielbare Karte wird nur gecycelt, solange man (Feld plus Hand) weniger als N Länder hat. |
| `--landcycling-letzte-karte` | aus | Erlaubt Landcycling auch dann, wenn die Karte die letzte Karte auf der Hand wäre. Standard ist: nicht cyceln. Die Prüfung, ob sich Cycling lohnt, gilt weiterhin. |

### Empower Jace

| Parameter | Standard | Wirkung |
|---|---|---|
| `--ohne-jace` | aus (Jace wird simuliert) | Schaltet nur die **Simulation** von Jace ab: Es gibt keinen Jace-Token, keine Aktivierungen und keine zusätzlich gezogenen Karten. Die Zählung der Karten und die Einordnung im Abschnitt „Jace & Planeswalker“ bleiben erhalten. Gut zum Vergleichen, was Jace dem Deck bringt. |

Der Abschnitt „Jace & Planeswalker“ erscheint nur, wenn das Deck Karten mit „Empower Jace“ oder anderen
Planeswalker-Bezügen enthält. Er hat keine eigenen Schwellenwerte. Der Aktivierungswert 3 und die Grenze von einer
Aktivierung pro Runde sind fest im Skript (siehe „Feste Annahmen“).

### Spielregeln

| Parameter | Standard | Wirkung |
|---|---|---|
| `--auras-ohne-kreatur` | aus | Standard: Auras werden nur gespielt, wenn eine Kreatur auf dem Feld liegt oder in derselben Runde ausgespielt wird. Mit dem Parameter dürfen Auras auch ohne eigene Kreatur gespielt werden. |

### Kampf gegen Gegnerdecks

| Parameter | Standard | Wirkung |
|---|---|---|
| `--gegner DATEI` | keiner | Kampf gegen dieses Gegnerdeck simulieren (z. B. `bad_creatures.txt` aus dem Ordner `enemydecks`), mehrfach angeben möglich. Der Goldfish-Bericht bleibt unverändert, der Kampf kommt in einen eigenen Bericht. |
| `--bericht-server` | aus | Zeigt den Bericht über einen lokalen Server statt nur als Datei, damit „Kampf simulieren“ im Bericht funktioniert. Das Programm läuft, bis es im Bericht beendet wird. |
| `--kampf-ausgabe DATEI` | `mtg_kampf.html` | Name des Kampfberichts. |
| `--kaempfe N` | `500` | Kämpfe je Deck und Modus (On the Play / On the Draw) gegen jedes Gegnerdeck. |
| `--kampf-runden N` | `20` | Rundengrenze im Kampf; danach ist das Spiel unentschieden. |

### Ausgabe

| Parameter | Standard | Wirkung |
|---|---|---|
| `--bewertung DATEI` | `kartenbewertung.json` | Drafthelper: Datei mit der Kategorie je Kartenname (nicht im Git). |
| `--archetypen DATEI` | `kartenarchetypen.json` | Drafthelper: Datei mit der Archetyp-Zuordnung je Kartenname (nicht im Git). |
| `--live` | aus | Drafthelper im Live-Draft: Arena-Protokoll mitlesen, Picks in die Pool-Datei, Pack bewerten, Seitenfenster. |
| `--arena-log DATEI` | `…/LocalLow/Wizards Of The Coast/MTGA/Player.log` | Live-Draft: Pfad des Arena-Protokolls. |
| `--kein-overlay` | aus | Live-Draft ohne Seitenfenster. |
| `--overlay URL` | | Nur das Seitenfenster für einen laufenden Live-Draft öffnen. |
| `--statistik DATEI` | `draftstatistik.json` | Draft-Statistik des Live-Drafts (nicht im Git). |
| `--statistik-neu` | | Draft-Statistik aus `Player-prev.log` und `Player.log` neu aufbauen (alte Datei als `draftstatistik.backup.json`). |
| `--setauswertung [SET]` | | Setauswertung als HTML-Seite `setauswertung_<set>.html` (ohne SET: Set mit den meisten Drafts). |
| `--rueckschau` | | Draft-Rückschau als HTML-Seite `draftrueckschau.html`: gespeicherte Packs mit Pick und Empfehlung. |
| `--obsidian [ORDNER]` | `obsidian` | Obsidian-Export der Draft-Statistik (Standard `daten/obsidian`, nicht im Git). |
| `--set-bewerten [SET]` | | Set bewerten: Seite, auf der man je Karte eines fertig umgesetzten Sets (TRK mit dem Bonusblatt SDS, FRA, SOS) Kategorie und Archetypen festlegt (ohne SET: Auswahl auf der Seite). |
| `--neu-laden` | aus | Kartendaten werden in `scryfall_cache.json` neben dem Script gespeichert, bei späteren Läufen werden nur unbekannte Karten nachgeladen. Mit `--neu-laden` wird alles frisch von Scryfall geholt. |
| `--ausgabe DATEI` (auch `--html DATEI`) | `mtg_bericht.html` | Name und Ort des HTML-Berichts. Eine vorhandene Datei wird überschrieben. |
| `--nicht-oeffnen` | aus (Bericht wird geöffnet) | Der Bericht wird nur gespeichert, der Browser öffnet sich nicht. |
| `--lang de\|en` | `de` | Sprache von Bericht, Kampfbericht, Drafthelper, Setauswertung, Overlay und Konsolenmeldungen. |
| `-h`, `--help` | | Zeigt die Kurzhilfe. |

## Beispiele

```
# Schneller Test mit weniger Spielen
python mtg_sim.py deck.txt --sims 1000

# Drei Varianten für die letzten 5 Karten vergleichen, reproduzierbar
python mtg_sim.py kern_a.txt --deckalt kern_b.txt --deckalt kern_c.txt --seed 42

# Wie viel bringen die Landcycler? Zwei Berichte vergleichen
python mtg_sim.py deck.txt --sims 5000 --ausgabe mit_cycling.html
python mtg_sim.py deck.txt --sims 5000 --ohne-landcycling --ausgabe ohne_cycling.html

# Wie hart sind die Mulligan-Regeln? Mit und ohne vergleichen
python mtg_sim.py deck.txt --sims 5000 --ohne-mulligan --ausgabe ohne_mulligan.html

# Schnellerer Lethal-Test: 15 statt 20 Schaden, Flood schon ab 10 Ländern
python mtg_sim.py deck.txt --schaden 15 --flood 10

# Frühes Spiel genauer: Auswertung bis Runde 4, Curve bis Runde 8
python mtg_sim.py deck.txt --turns 4 --curve-runden 8

# Kampf gegen zwei Gegnerdecks mit je 1000 Kämpfen pro Modus
python mtg_sim.py deck.txt --gegner bad_creatures.txt --gegner hard_whiteblue_creatures.txt --kaempfe 1000

# Was bringt Jace? Zwei Berichte vergleichen
python mtg_sim.py deck.txt --sims 5000 --ausgabe mit_jace.html
python mtg_sim.py deck.txt --sims 5000 --ohne-jace --ausgabe ohne_jace.html

# Bericht speichern, ohne den Browser zu öffnen
python mtg_sim.py deck.txt --nicht-oeffnen
```

## Feste Annahmen (nicht per Parameter änderbar)

Diese Werte stehen im Skript und lassen sich nur dort ändern.

- **Starthand:** 7 Karten. On the Play wird in Runde 1 nicht gezogen, On the Draw in jeder Runde.
- **Ampelgrenzen** für „Zauber gespielt in Runde 1 bis 3“ (Konstante `TRAFFIC` am Anfang der Datei):

  | | Runde 1 | Runde 2 | Runde 3 |
  |---|---|---|---|
  | On the Play, grün ab / gelb über | 20 % / 0 % | 90 % / 80 % | 95 % / 90 % |
  | On the Draw, grün ab / gelb über | 22 % / 0 % | 92 % / 83 % | 96 % / 85 % |

  Alles darunter ist rot. Beim schnellsten Lethal gilt: grün bis Runde 5, gelb Runde 6 und 7, rot ab Runde 8
  (Funktion `lethal_level`).
- **Mulligan-Regeln:** (1) mit den Länderfarben der Hand ist keine Karte spielbar (nur Farben, nicht die Manamenge),
  (2) 6 oder mehr Länder, (3) höchstens 2 Länder und weniger als 3 mit diesen Ländern bezahlbare Karten.
  Ausnahme Landcycling: Eine Hand mit 6 oder 7 Karten, mindestens 2 Ländern, einer Karte mit Basic Landcycling und einer anderen Nichtland-Karte bis Manawert 3 wird trotz zu weniger Länder oder fehlender Farben behalten.
  London-Mulligan (103.5): Bei einem Mulligan wird neu gemischt, wieder 7 Karten gezogen und je Mulligan eine Karte
  unter die Bibliothek gelegt. Behalten wird die Auswahl ohne Mulligan-Grund, dann mit dem Länderanteil am nächsten
  am Deck (bei Gleichstand ein Land mehr), dann mit den meisten bezahlbaren Karten, dann mit den geringsten
  Manakosten.
- **Kartenauswahl pro Runde:** Aus allen zusammen bezahlbaren Kombinationen gewinnt nacheinander: (1) die meiste
  Mana-Ausgabe, (2) die meisten Kreaturen, (3) die höchste Summe aus Power und Toughness, (4) die meisten Karten.
  Es gibt keine Vorausschau auf spätere Runden, außer beim Landcycling. Eine Karte, die sofort Mana liefert
  (Mana-Artefakt, Haste-Kreatur mit Mana-Fähigkeit, Zauber mit Heartwood-Token), wird zuerst eingeplant, wenn ihr Mana
  zusammen mit dem Rest eine bessere Kombination ergibt (Kreaturen ohne Haste nicht).
- **Kreaturen und Schaden:** aufgedruckte Power und Toughness, Einsatzverzögerung außer bei aufgedrucktem Haste, Kreaturen mit Defender
  greifen nie an (außer mit Ghalta the Immovable: dann greifen sie an, und Kreaturen mit mehr Toughness als
  Power machen Schaden in Höhe der Toughness), alle anderen Kreaturen greifen jede Runde an. Jace und andere Planeswalker haben keine
  Einsatzverzögerung (Aktivierung höchstens 1x pro Runde), keine Blocker, kein Removal. Gezählt werden +1/+1-Marken
  und Pumps beim Wirken oder Betreten (auf die stärkste angreifende Kreatur), Landfall-Schaden und -Marken, Marken
  am Rundenende ohne Zauber (Edgar) und bei Loyalty (Inspired Tethermage) sowie Schaden an den Gegner aus Zaubern und
  beim Betreten. Boni durch Auras und andere statische Effekte werden nicht gezählt.
- **Mana:** Länder, Manaquellen außer Ländern („{T}: Add …“ ohne Zusatzkosten; Kreaturen ab der Folgerunde,
  Artefakte sofort; für Mana getappte Kreaturen greifen nicht an) und Treasure (nur, wenn er in der Runde mehr
  ermöglicht). Rituale sind nicht modelliert.
- **Kostensenkung:** Nach den Kreaturen, die zu Rundenbeginn auf dem Feld liegen: Geist of Saint Thalia
  (Nichtkreatur-Zauber {1} billiger), Ghalta (um die höchste Power bzw. Toughness), Wrath of the Bloodmane (mit
  legendärer Kreatur), Salinae (um die Devotion zu Blau, 700.5: Blau-Symbole in den Manakosten aller eigenen
  Permanents, Hybrid zählt mit); Traxos wird billiger, wenn in derselben Runde ein Nichtkreatur-Zauber gewirkt wird.
  Gesenkt wird
  nur generisches Mana, der Manawert bleibt gleich (601.2f); die Curve-Auslastung zählt das tatsächlich bezahlte Mana.
  Im Kampfmodell gilt dieselbe Rechnung.
- **Heartwood, Haste für alle, Threshold-Zauber:** Heartwood-Token und Mana-Artefakte liefern
  schon in der Runde Mana, in der sie ins Spiel kommen (Nichtkreatur-Artefakte haben keine Einsatzverzögerung); Samut
  gibt allen Kreaturen Haste (Gallia denen mit Marke); Zauber wie Proft, Sinister Mastermind erst ab 7
  Karten im Friedhof.
- **Verliehene Loyalty-Fähigkeiten:** Way of the …, Sanctum Lurker, Kiora und Avatar geben dem Jace-Token
  weitere Fähigkeiten; gewählt wird wie im Kampfmodell, im Goldfish ohne Token (Schaden, Ziehen, Surveil,
  Mana, Marken, weiterer Landdrop).
- **Way of the Cryomancer und Jace's Machinations:** Die Kopie des nächsten Instants/Sorcery zählt im Goldfish nur
  für Schaden (Jace-Token: Lethal vor Ziehen, sonst nach Ziehen; echte Planeswalker nur für Lethal). Machinations gibt
  in seiner Runde jedem Jace (Token und Karten) eine weitere Aktivierung.
- **Echte Planeswalker:** Planeswalker-Karten kommen mit ihrer Loyalty und nutzen jede Runde eine Fähigkeit,
  gewählt wie im Kampfmodell, aber ohne Token und Removal (Schaden, Ziehen, Marken, Embleme, Empower; Mana nur,
  wenn es einen weiteren Zauber ermöglicht). Bei 0 Loyalty sind sie weg.
- **Splinter Twin:** Die verzauberte Kreatur kopiert sich am Ende jedes gegnerischen Zugs (Haste, nur aufgedruckte
  Werte); die Kopie wiederholt ihre Betreten-Effekte und greift neben dem Original an. Gleiche Regeln wie im
  Kampfmodell (Wahl der Kreatur, 302.6, nur wenn die Kreatur schon liegt).
- **Draw, Surveil, Prepared:** Draw-Zauber mit fester Zahl ziehen sofort (Landdrop nachholen, mit übrigem Mana
  weiterzaubern). Surveil durch Karten nach dem Zaubern, Land zuerst. Prepared-Kreaturen: die Kopie der Zauberhälfte
  ist ein zusätzlicher Zauber ohne Handkarte, auch in der Runde des Betretens; Upkeep-Karten werden jede Runde wieder
  prepared.
- **Getappte Länder:** Werden aus dem Kartentext erkannt (immer getappt, Check-, Fast- und Slow-Länder). Shock-Länder
  zahlen die 2 Leben. Andere Bedingungen (zum Beispiel Reveal-Länder) werden als „immer getappt“ gezählt und im Bericht
  aufgelistet.
- **Länder mit Planeswalker-Bedingung** („enters tapped unless you control a planeswalker“, z. B. die Commons und
  Annexes aus FRA): Sie kommen untapped, wenn ein Planeswalker auf dem Tisch liegt. Das ist der Jace-Token (Loyalty
  größer 0) oder eine gewirkte Planeswalker-Karte. Liegt keiner da und ist ein Zauber auf der Hand, der einen
  Planeswalker erschafft (Planeswalker-Karte oder Empower Jace) und vor dem Land bezahlbar ist, wird dieser Zauber
  zuerst gewirkt und danach das Land gelegt. Tokens zählen nur auf dem Tisch, nie von der Hand.
- **„Behold a Jace“** (z. B. Theorist's Sanctum): Das Land kommt untapped, wenn ein Jace auf dem Tisch liegt (Token
  oder Planeswalker mit Untertyp Jace) oder eine Jace-Karte auf der Hand ist (sie wird nur gezeigt, nicht gewirkt).
  Andere Planeswalker genügen nicht. Als vorgezogener Zauber kommen nur Karten in Frage, die einen Jace erschaffen.
- **Kartentypen und Farben im Bericht:** Die Übersichten aus dem Drafthelper stehen auch im Bericht. Im Abschnitt
  „Deck“ ersetzt **„Mana-Kurve nach Farben“** die bisherige einfarbige Kurve: links gestapelt mit mehrfarbigen
  Karten als goldenem Segment (jede Karte einmal, Summe über dem Balken), rechts je Farbe (mehrfarbige Karten zählen
  bei jeder ihrer Farben). Darunter die Farbkombinationen. Daneben die Tabelle **„Kartentypen“** (Kreaturen,
  Instants, Sorceries, Artefakte, Verzauberungen, Planeswalker, Länder, Empower Jace, Kartenfluss nach Art). Im
  „Deck-Vergleich“ steht „Kartentypen im Vergleich“ mit einer Spalte je Deck, Unterschiede fett.
- **Jace und Surveil:** Der Jace-Token hat −1: Surveil 1 und −3: eine Karte ziehen, höchstens eine Aktivierung pro
  Runde. Zu Rundenbeginn wird nur gezogen (ab 3 Loyalty). Nach dem Zaubern: ab 3 Loyalty ziehen, sonst Surveil 1, auch
  wenn Jace dadurch auf 0 sinkt und verschwindet. Beim Surveil bleibt ein Land oben, wenn die teuerste Karte auf der
  Hand noch nicht gespielt werden kann, weil Länder fehlen (Länder auf dem Feld und auf der Hand weniger als ihr
  Manawert); sonst kommt es in den Friedhof. Zauber bleiben immer oben. Der Jace-Abschnitt im Bericht zeigt
  zusätzlich Ø Surveil und Ø abgelegte Länder.
- **Bericht und Erklärung getrennt („So funktioniert es“):** Der Bericht zeigt nur noch Daten. Alle Regeln und
  Lesehilfen (Spiellogik, Modellannahmen, Mulligan- und Jace-Regeln, Ampel-Schwellen, Statistik des Vergleichs,
  Zählregeln, Drafthelper …) stehen auf einer eigenen Erklärseite, Abschnitt für Abschnitt wie im Bericht. Oben im
  Bericht wechselt „Bericht | So funktioniert es“ die Ansicht; jeder Abschnitt hat einen Link „ⓘ So funktioniert es“
  zu seiner Erklärung, von dort führt „← Zurück zum Bericht“ wieder an dieselbe Stelle. Beides steckt in derselben
  HTML-Datei. Die Erklärseite beschreibt die Regeln allgemein mit Parametern und Standardwerten; die Werte des Laufs
  stehen oben im Bericht. Im Drafthelper gibt es die Erklärseite zusätzlich unter „So funktioniert es“ im Hilfekasten.
- **Design und Navigation:** Bericht und Kampfbericht haben das helle Design des Drafthelpers (Splash rot,
  NoSplash gold). Die Kopfleiste bleibt oben stehen. Links steht eine Seitenleiste mit **Kernzahlen** (Mulligan,
  Zauber in der Auswertungsrunde, schnellster Lethal, Ø Runde für den Schaden; im Kampfbericht die Siegquoten),
  den Sprungmarken zu den Abschnitten (der aktuelle Abschnitt ist markiert) und den Einstellungen des Laufs. Auf
  schmalen Bildschirmen (unter 900 Pixel) steht die Seitenleiste oben.
- **Farbverfügbarkeit (Bericht):** Eigener Abschnitt und eine Zeile in „Auf einen Blick“: Wie oft liegen nach dem
  Landdrop von Runde 3 **alle Farben** des Decks (mindestens eine Quelle je Farbe) und je Farbe einzeln? Für Farben, die
  eine Karte doppelt verlangt (z. B. RR, mit Kartennamen), zusätzlich: Wie oft liegen bis Runde 4 **zwei Quellen**?
  Quelle = Land auf dem Feld (auch getappt), ein Land mit mehreren Farben zählt für jede. Ampel: grün ab 90 %, gelb ab
  80 %. Im Deck-Vergleich stehen „Alle Farben bis Runde 3“ und die Zwei-Quellen-Werte als eigene Kennzahlen.
- **Modell-Abdeckung (Bericht):** Der Abschnitt „Modell-Abdeckung“ listet je Deck die Karten, deren Effekte die
  Simulation noch nicht abbildet, mit dem Status „To Do: Noch nicht implementiert“, einer groben Kategorie
  (Tokens, Direkter Schaden, Zählmarken / Stärkebonus, Haste verleihen, Mana außer Ländern, Kartenfluss,
  Kostensenkung, Zweitverwertung, Prepared, Interaktion mit dem Gegner, Lebensgewinn, …) und der betroffenen
  Kennzahl (Lethal, Mana und Zauber pro Runde, Kartenfluss, keine, unklar). Oben steht, wie viele Karten welche
  Kennzahl betreffen. Die Erkennung arbeitet nur über den Kartentext und ist grob; was nicht einzuordnen ist, heißt
  „Unbekannter Effekt“ (Kennzahl „unklar“). Nicht gemeldet wird jede Zeile, die das Kartenmodell erkennt (Goldfish
  und/oder Kampfmodell): Die Karte wird dafür nur mit dieser Zeile geparst. Bei teilweise erkannten Zeilen bleibt der
  offene Rest stehen. Die Zahlen im Bericht ändern sich dadurch nicht.
- **Einschränkung:** In einer Runde, in der ein Zauber vor dem Land gewirkt wird, entfällt das Landcycling nach dem
  Land (die Bezahlung wäre sonst nicht gesichert). Für die Planung der Folgerunde (Landcycling-Vorausschau) werden
  Planeswalker-Länder weiterhin als getappt behandelt.
- **Empower Jace (Zählung):** Erkannt wird aus dem Kartentext von Scryfall, auf allen Seiten einer Karte. Eingeteilt wird nach
  Art: einmalig (Instant oder Sorcery, „beim Betreten“, einmaliger Sonderfall wie „beim Sterben“) und wiederkehrend
  („whenever“ und „at the beginning“-Auslöser, bezahlbare Fähigkeiten mit Kosten). Eine Karte kann in mehreren Gruppen
  stehen. Die Summe der Empower-Werte wird getrennt für einmalig und wiederkehrend ausgewiesen, bei wiederkehrenden als
  Wert je Auslösung. Zusätzlich gezählt werden Karten, die Jace oder Planeswalker erwähnen (helfend), Karten gegen
  Planeswalker (zerstören, Schaden) und Planeswalker-Karten selbst. In diesem Abschnitt werden sie nur gezählt;
  Planeswalker-Karten und Removal gegen Planeswalker simulieren Goldfish und Kampfmodell (siehe unten).
  Neben jeder Karte steht im Bericht der erkannte Text, damit du die Einordnung prüfen kannst.
- **Empower Jace (Simulation):** Der Jace-Token startet mit 0 Loyalty und hat −3: eine Karte ziehen. Er wird aktiviert,
  sobald er mindestens 3 Loyalty hat und die Bibliothek nicht leer ist, **höchstens einmal pro Runde**: zu Rundenbeginn mit
  Loyalty aus früheren Runden, sonst nach dem Zaubern. Bei 0 Loyalty verschwindet der Token, der nächste Empower erstellt
  einen neuen. Einmalige Effekte wirken sofort beim Ausspielen (auch bei Ländern). Von den wiederkehrenden Effekten sind
  modelliert: „whenever you cast …“ (alle, Kreatur, Nichtkreatur, Instant oder Sorcery), „whenever … enters“ (Kreatur,
  Land, Permanent), „whenever … attacks“ und „at the beginning of …“ (einmal pro Runde ab der Folgerunde). Bezahlbare
  Fähigkeiten nutzen das Mana, das nach dem Zaubern übrig ist, so oft es reicht (höchstens 10-mal pro Runde, mit {T} im
  Preis einmal); Exil aus dem Friedhof (Campus Crier) ist modelliert. Nicht modelliert und im Bericht aufgelistet sind
  unbekannte Auslöser, andere Kosten (Opfern, Ablegen) und Sonderfälle wie „beim Sterben“. Variables Empower (X): beim
  Angriff X = eigene Kreaturen (Repurposed Enforcer), Jace, Reality Sculptor nach Islands, im Kampfmodell auch
  exilierte Kreaturen und überschüssiger Schaden; andere X zählen als 0. Modale Zauber zählen ihren Empower immer.
- **Jace-Statistik „bis die Hand leer ist“:** Gezählt wird bis zum ersten Rundenende ohne Karten auf der Hand (nach dem
  Zaubern und einer möglichen Aktivierung). Wird die Hand nie leer, zählt der ganze Beobachtungszeitraum
  (`--max-runden`). Jede Aktivierung zieht genau eine Karte, Aktivierungen und gezogene Karten sind also gleich viele.
- **Sicherung gegen unspielbare Decks:** Sind nach `50 × --sims + 1000` ausgeteilten Händen noch nicht `--sims`
  Spiele gespielt, bricht das Skript mit einer Fehlermeldung ab.

Eine ausführliche Beschreibung der Auswahllogik mit einem durchgerechneten Beispiel steht im Abschnitt „Spiellogik“
der Erklärseite „So funktioniert es“.

## Was im Bericht steht

Deck-Vergleich (nur mit `--deckalt` bzw. mehreren Varianten), Great in this deck! (nur aus dem Drafthelper), Auf
einen Blick, Deck (Mana-Kurve nach Farben, Farbverteilung, Kartentypen, Kartentabelle), Removal, Friedhof,
Modell-Abdeckung, Mulligan, Jace & Planeswalker, Zauber pro Runde, Kreaturen, Mana Screw und Flood,
Farbverfügbarkeit, Splash-Karten (nur Splash-Variante aus dem Drafthelper), Curve-Auslastung, Schaden durch
Kreaturen, schnellster Lethal (mit Spielverlauf), Landcycling, Draw-Zauber, Surveil durch Karten, Prepared, Ramp
und Tempo. Abschnitte zu Mechaniken erscheinen nur, wenn das Deck passende Karten hat. Spiellogik, Modellannahmen
und die Erklärung jedes Abschnitts stehen auf der Erklärseite „So funktioniert es“; die Einstellungen des Laufs
stehen oben im Bericht und in der Seitenleiste.

Mit `--bericht-server` hat der Bericht oben die Leiste **Kampf simulieren**:
Gegnerdeck und Zahl der Kämpfe wählen (50, 100, 250, 500 oder 1000 je Deck und Modus; vorgewählt 500, die
letzte Wahl merkt sich der Browser), Kämpfe starten, der Kampfbericht öffnet sich danach.

## Kampf gegen Gegnerdecks

Gegnerdecks sind Deckdateien im Ordner `enemydecks` des Projektordners (z. B. `enemydecks/bad_creatures.txt`,
`enemydecks/hard_whiteblue_creatures.txt`). Angezeigt wird die Zeile `Name` aus der Datei, sonst der Dateiname. Bei
`--gegner` reicht der Dateiname (auch ohne `.txt`). Gestartet wird der Kampf mit `--gegner`, über „Kampf simulieren“ im
Bericht (mit `--bericht-server`) oder im Drafthelper.

**Kampfbericht:** Siegquote je Gegner und Variante (Play / Draw) als Kacheln und in der Seitenleiste, eine Übersicht
(Siege, Niederlagen, davon durch Mulligan, Unentschieden), je Gegner Kennzahlen (Ø Runde, Kampfschaden und direkter
Schaden, gestorbene Kreaturen, Lebensverlauf), besondere Spiele und eine Spieleliste, in der jedes Spiel mit seinem
vollständigen Protokoll aufklappt. Die Regeln des Kampfmodells stehen ausführlich am Ende des Kampfberichts.

**Kampfmodell (Kurzfassung):**

- Beide Spieler starten mit 20 Leben und spielen nach denselben Regeln, ohne die Hand des anderen zu kennen.
  Mulligan wie in MTG Arena (wie im Goldfish); fällt unsere Hand unter die Mindestzahl, geben wir auf.
- Ein Zug: Untap, Draw, Main 1 (Land und alle Zauber außer Kreaturen ohne Haste; Kreaturen, deren Betreten den
  Kampf verbessert, schon hier), Kampf, Main 2, End Phase. Übriges Mana bleibt offen für Instants, Flash,
  Kampftricks und Fähigkeiten, auch im Zug des Gegners. Hat der Gegner eine Kreatur, die unser Removal töten kann,
  halten wir die Kosten des billigsten Instant-, Flash- oder Abwerf-Removals frei.
- Angriff: alles bei sicherem Lethal, sonst nur Kreaturen, die kein Blocker tötet und dabei überlebt. Block:
  Blocker tötet und überlebt, Tausch bei mindestens gleichem Manawert, Doppel-Block, Chump nur gegen Lethal.
- Kampf-Schlüsselwörter: Flying, Reach, First Strike, Double Strike, Deathtouch, Trample, Lifelink, Menace,
  Vigilance, Haste, Defender, Hexproof, Indestructible (auch bedingt, z. B. nur im eigenen Zug).
- Grundlagen für kommende Sets (Kampfmodell, getestet mit Karten aus SOS, HOB und MSH): bedingte Fähigkeiten
  („as long as you control another …“, Infusion, Kreaturenkarten im Friedhof), Schlüsselwörter für Kreaturen mit
  Marke, verliehenes Ward/Hexproof/Unblockbar, Ausrüstung beim Betreten und als Token, „Equip <Typ>“, Marken zu
  Kampfbeginn, Angriffs-Auslöser mit Schlüsselwörtern und allgemeine Auslöser „Whenever you cast …“ (Repartee, Opus,
  Nichtkreatur-, Typ- und Farbzauber), Fahrzeuge mit Crew (Angriff und Block) und „tap target creature defending
  player controls“ beim Angriff.
- Secrets of Strixhaven (SOS), Paket A: Archetypen der fünf Colleges; Lebensentzug beim Betreten und Angriff
  (Lebensverlust, kein Schaden), Loot mit zwei Karten, Rummage beim Betreten, Tappen mit Stun-Marken (Rapier Wit,
  Procrastinate, Fractal Mascot), Kontern von Kreaturzaubern, Schlüsselwort nach Wahl (Practiced Offense), Abwerfen
  als Zusatzkosten. Paket B (Prepared): Kreaturen werden auch durch Auslöser prepared (Angriff, Landfall,
  Kreaturzauber, Token, erstes Leben im Zug, dritter Zauber, Friedhof verlassen, Main Phase, Endsegment, Upkeep,
  Tap-Fähigkeit), Instant-Hälften werden als Kopie gewirkt (Removal, Ziehen am Ende des gegnerischen Zugs, Jump vor
  dem Angriff), dazu Brainstorm, Demonic Tutor, Regrowth, Reanimate und Biblioplex Tomekeeper. Paket C (Leben,
  Infusion): Pest-Token mit Lebensgewinn beim Angriff, Lebensgewinn-Auslöser (Comforting Counsel, Blech),
  Lebensentzug beim Tod eigener Kreaturen, Infusion (Foolish Fate, Poisoner's Apprentice, Old-Growth Educator,
  Efflorescence, Moseo, Tragedy Feaster, Follow the Lumarets) und Stream of Life. Paket D (Friedhof): Auslöser,
  wenn Karten den Friedhof verlassen (auch Artefakte), „if a card left your graveyard this turn“, Fähigkeiten aus
  dem Friedhof (nur als Hexerei, wo verlangt), Exil aus dem Friedhof (Rubble Rouser, Kampfbeginn), Rückholen von
  Instants/Sorceries und Kreaturen, Practiced Scrollsmith und Ancestral Anger. Paket E (Increment, Fractals):
  Increment, Auslöser für Marken (Pensive Professor, Berta), Fractal-Token mit X Marken (Fractal Anomaly, Oracle's
  Gift, Emil, Berta, Fractal Tender, Ambitious Augmenter), Marken weitergeben (Scolding Administrator, Tester of the
  Tangential), Matterbending Mage und Homesickness. Paket F (Prismari): Opus ab 5 Mana, Converge, Mana nur für
  Instants/Sorceries (als Kostensenkung), Topiary Lecturer, bedingte Kostensenkungen (Ajani's Response, Brush Off,
  Orysa, The Dawning Archaic), Diary of Dreams, Potioner's Trove, Sanar und Rapturous Moment. Paket G
  (Kartenfluss): oberste Karten ansehen (Flow State, Zimone's Experiment, Paradox Surveyor, Stirring Honormancer,
  Visionary's Dance aus der Hand, Geometer's Arthropod), Suchen (Dina's Guidance, Planar Engineering), Ziehen
  (Embrace the Paradox, Mind into Matter, Mathemagics, Colossus of the Blood Age), Mill und in diesem Zug spielen
  (Tablet of Discovery, Ark of Hunger), Bind to Life und Mind Roots. Paket H (Interaktion): Bounce, Run Behind,
  Withering Curse, Vicious Rivalry, Blinken (Ennis, Conciliator's Duelist), die Planeswalker Professor Dellian Fel und
  Ral Zarek (auch Züge aussetzen), Rabid Attack, Slumbering Trudge, Molten Note, Steal the Show und Rocket Volley.
  Paket I (Kopieren): Zauber-Kopien (Lumaret's Favor, Social Snub, Striking Palette, Mica, Aziza, Choreographed
  Sparks), aus dem Friedhof wirken (Flashback, The Dawning Archaic, Group Project, Nita) und Token-Kopien (Applied
  Geometry, Echocasting Symposium). Paket J (schwerste Einzelkarten): Paradigm, die Elder Dragons (Storm, Cascade,
  Casualty, Affinity), Zaffai, Improvisation Capstone, Fix What's Broken, Moment of Reckoning, Pox Plague, Page,
  Loose Leaf und Fractalize. Seit den SOS-Todos (29.11.2026) sind auch Seething Song (Ritual, nur wenn es mehr wirkbar macht), die {2}-Fähigkeit von Sundering Archaic, die {1}-Kosten von Shattered Acolyte und die Länder (Tri-Länder mit Surveil, Skycoach Waypoint, Terramorphic Expanse, Great Hall) modelliert; bewusst nicht: die Kreatur-Fähigkeit der Great Hall und Petrified Hamlet. Damit ist SOS vollständig abgedeckt.
- Alchemy: Reality Fracture (YFRA), Paket A: Perpetual, Conjure benannter Karten, Seek (Killian), Avoided
  Stairwurm, Zimone, Dina, Asymmetry Sage, Sparks Ablaze, Paradox Kraken, Boisterous Clique, Searing Soloist
  (Karten zum Beschwören in `components/conjure.py`).
- Station (EOE, TRK): Raumschiffe bekommen in Main 2 Charge-Marken von Kreaturen, die nicht gegen einen tödlichen
  Gegenangriff fehlen; Stufen mit Schlüsselwörtern, Team-Pumps und P/T (dann Artefaktkreatur). Planeten nicht.
- Face a dilemma (TRK): modale Zauber (beim Wirken) und modale Betreten-Auslöser lösen „Whenever you face a
  dilemma“ eigener Karten aus, einmal je Zauber bzw. Auslöser (Elim Garak, Obsidian Order Operative, Seven of Nine).
- Strange new worlds (TRK): X = eigene Länder mit verschiedenen Namen (Stärke/Widerstand, Token, Leben, Ziehen,
  Kostensenkung für Zauber und Fähigkeiten, Massen-−X/−X, Angriffs-Pump); dazu Warp Speed. Chekov und Branching
  Timeline bewusst nicht.
- Beam me up (TRK): Sorceries aus dem Friedhof wie Flashback, dazu geht eine eigene Kreatur zurück auf die Hand
  (wertvollster Betreten-Effekt, sonst die billigste, nie gegen einen tödlichen Gegenangriff); Scotty.
- Sagas (715, TRK): Kapitel nach jedem eigenen Draw Step, danach geopfert; Investigate mit Clue-Token.
- Länder und Token (TRK): Planeten-Länder mit Leben, Länder mit Modus beim ungetappten Betreten, New-Planet-Token
  (getappt, Landfall), Anomalien und Unexplored Territory (Opfern am Ende des gegnerischen Zugs mit übrigem Mana),
  Landsuche aufs Feld mit Planet-Karten, Food, Anthems (auch nur für Artefaktkreaturen), „can't block“, „can't
  attack alone“, Ausweichen, Saru und Shields Up! gegen Removal, Tal Shiar Operative, Kostensenkung gegen Angreifer,
  Sterbe-Auslöser mit Schaden und Token.
- Gesamtstärke 8 (TRK): Angriffs-Auslöser „while creatures you control have total power 8 or greater“ (Marke, Pump,
  „can't block“, Power verdoppeln, Kirks exilierte Karte in Main 2) und Cantankerous Captain.
- Borg (TRK): Schlüsselwörter für Artefaktkreaturen, Collective Drone, Hive Mind Coprocessor, Antagonist
  Incorporator, Organic Avulsion Unit, Collation Trimatrix, Assimilate (Death Is Irrelevant, Borg Cube), Affinity.
- Sterben und Friedhof (TRK): Auslöser bei Tod (Excalbian, Survivalist, Gowron, Zek, Sarcophagus) und wenn Karten
  den Friedhof verlassen (Blastoneuron, Sela, Hologram Stalker, Vash), Wirken aus dem Friedhof mit Finality (Storied
  Veteran, Overflow Submatrix), U.S.S. Reliant, Fähigkeiten aus dem Friedhof, Sylvia Tilly, Temporal Conqueror.
- Tappen und Stun (TRK): Tappen/Stun beim Betreten, „becomes tapped“-Auslöser, Enttappen (DOT-7, D'Vana Tendi), Tal
  Shiar Analyst, Marooned, Hemmer, Species 8472 gegen Artefakt-Fähigkeiten, MACO Strike Team.
- Federation (TRK): X = Kreaturtypen der eigenen Nicht-Borg-Kreaturen (Saavik, Hoshi Sato, Captain Archer, Sarek,
  Infinite Diversity, Starfleet Academy).
- Quest-Missionen (TRK): Conquest, Anthropological, Vengeance, Exploratory, Support mit eigenen Quest-Marken.
- Kartenfluss (TRK): oberste Karten ansehen und eine nehmen (Rutherford, There's Coffee in that Nebula, Spock,
  Pattern Buffer Preservation), Länder von oben (U.S.S. Voyager, Hit It!), Suchen nach Kartentyp (Federation
  Resupply, H.M.S. Bounty), Impulse (Reckless Impulse, Silicate Surveyor), Opfern und ziehen (Khan, Automated Warfare
  System), Mr. Spock, Data, Phlox, Tricorder, Seven of Nine, Live Long and Prosper, Dathon, Dal R'El.
- Kicker (TRK): Highly Illogical (größere Zauber nur mit Kicker), Eject the Warp Core (opfert nur, wenn −2/−2
  nicht reicht), Mirror Universe Intrusion (Kopie mit Menace, mit Kicker von jeder gegnerischen Kreatur).
- Tappen (TRK): Brad Boimler, Captain Jean-Luc Picard, Worf, Honor-Bound Warrior (Main 2 wie Station), Kira Nerys,
  Nog (Scout, Officer), I'm a Doctor, Not a . . .; Lwaxana Troi noch offen.
- Marken, Landfall, Leben und Mana (TRK): Xindi Surveyors, Syndicate Liquidators, Captain Michael Burnham, Deanna
  Troi, Academy Instructor, Dominion Supervisor, Pure Energy, Culber and Stamets, General Chang, Jadzia Dax,
  Sickbay, Picard, Leading by Example, Tea, Earl Grey, Hot, Khan, Despot by Design, Crystalline Entity, Armus,
  A Good Day to Die, Savvy Profiteer, Quark, Rok-Tahk, Gul Dukat.
- Stardates (SDS, Bonusblatt in TRK-Boostern): Sheoldred, the Apocalypse, Torbran, Rishkar, Bristly Bill, Mikaeus,
  the Lunarch, Ertai Resurrected (Zerstören oder Kontern), Decree of Pain (auch Cycling am Ende des gegnerischen
  Zugs), Mogis, God of Slaughter (Gegner opfert nur gegen tödlichen Schaden; ab Devotion 7 Kreatur), Jhoira
  (historic), die Länder Minamo, Shizo (Fear), Phyrexian Tower (opfert nur kleine Kreatur-Token) und Talon Gates
  (Filter auch im Goldfish, Phasing beim Betreten, aus der Hand am Ende des gegnerischen Zugs), Kenrith (Haste und
  Trample vor dem Angriff, Ziehen, Leben und Reanimieren am Ende des gegnerischen Zugs), Loot, Captain Sisay und
  Sisay, Weatherlight Captain (Suchen nach legendären Karten), Drivnod (Tod-Auslöser doppelt, Indestructible-Marke),
  Prosper und Stella Lee (Karten aus dem Exil spielbar, Treasure, Kopie ab dem dritten Zauber), Riku (Bird, Marke,
  Exil bei modalen Zaubern), Isshin (Angriffs-Auslöser doppelt), Flare of Fortitude (wie The Needs of the Many, auch
  für eine weiße Kreatur), Empress Galina (übernimmt legendäre Kreaturen), Thada Adel (Islandwalk, Artefakt aus der
  Bibliothek des Gegners) und Bruvac (Gegner millen doppelt). Bewusst nicht modelliert: Sen Triplets und Arcum
  Dagsson.
- Kampfbeginn und Modi (TRK): D-7 Battle Cruiser, L'Rell, Captain James T. Kirk, Kobayashi Maru Scenario (nur kurz
  vor dem Sieg), Captain Benjamin Sisko (ohne die Fünffarben-Fähigkeit), The Naked Time.
- Opfern und Friedhof (TRK): Gowron, Kirk, Commanding Officer, Dahar Master, Targ Wrangler, Dr. McCoy, Bones McCoy,
  Raffi Musiker, Gabriel Lorca, The Needs of the Many, De-evolve, Tell Me What You See, Khan aus dem Exil;
  Removal mit "Exile target ..." exiliert (vorher Friedhof).
- Gegnerhand und Interaktion (TRK): V'Ger, Salt Vampire, Zero, Kai Winn, Nyota Uhura, Brazen Bluff, The Caretaker,
  Worf, Intelligence Contractor, Engineered Explosives, Peace in Our Time, Dominion Infiltration.
- Charge-Marken und Artefakte (TRK): Warp Core, Geordi La Forge, Romulan Bird-of-Prey, Zefram Cochrane, Enterprise-D,
  Isolinear Processor, Combadge, Lieutenant Commander Data, Dathon, Seven of Nine (7/9); Gwyndala ohne
  Kopier-Fähigkeit.
- Bibliothek, Länder, Blink (TRK): Ghost of Illyria, Miles O'Brien, Q, Will Riker, Captain Janeway, Captain Pike,
  Genesis Device, U.S.S. Discovery, Deep Space 9, The Holodeck.
- Kopien und Verdoppler (TRK): Dr. Beverly Crusher, Troubling Tribbles, Dominion Saboteur, Georgiou, Dr. M'Benga,
  Holo-Engineer, Gray and Adira, Replicator; Lwaxana Troi bewusst nicht. Damit ist TRK vollständig (306/306).
- Removal (Destroy/Exile, Schaden, −X/−X, Edikt, Fight, Biss, Bounce, Lock, zurück in die Bibliothek,
  Massenremoval) trifft die gefährlichste passende Kreatur; Removal-Instants vor dem Angriff, gegen Angreifer oder am
  Ende des gegnerischen Zugs.
- Modelliert sind u. a. Jace (Empower) mit Angriffen auf Jace, aktivierte Fähigkeiten, Token, Prowess,
  Auslöser beim Wirken, Betreten, Angriff, Tod, Lebensgewinn, Scry/Surveil und Landfall, Friedhof (Flashback, Zurückholen,
  Phoenix, Finality), modale Karten, Loot und Rummage, Ward, Ausrüstung, Exil bis zum Verlassen (Memory Trap),
  Removal gegen Verzauberungen und Artefakte, Stun-Marken, Karten aus dem
  Exil spielen, Schaden nach Toughness (Ghalta the Immovable), Legend-Regel, Handlimit, Kostensenkung und
  Zusatzkosten.
- Counterspells: gekontert wird, was Lethal bringt, Removal auf die gefährlichste eigene Kreatur und Kreaturen
  ab Manawert 3; ab Runde 5 bleibt Mana dafür frei. Festgelegt: keine Gegenkonter.
- Echte Planeswalker: eine Loyalty-Fähigkeit pro Zug, Wahl Lethal > Ultimate/Emblem > Removal > großes Token >
  Ziehen > kleines Token > Plus mit Wert > Plus ohne Wert; eine Minus-Fähigkeit, die auf 0 bringt, nur für Lethal,
  Ultimate oder Removal. Planeswalker des Gegners werden immer angegriffen, mit so wenig Schaden wie nötig (Lethal
  auf den Spieler geht vor). Removal „creature or planeswalker“ trifft einen Planeswalker, wenn es ihn tötet und der
  Gegner keine Kreatur mit Power 4+ hat, den Jace-Token nur ab 5 Loyalty ohne Kreatur als Ziel.
- Lilianas lösen auch bei Planeswalkern aus; Liliana the Repentant holt per Exhaust einmal eine Kreatur oder einen
  Planeswalker ab Manawert 4 zurück; Mabel, Bitter Recluse entfernt Marken (Loyalty zuerst); Tam verbilligt
  Planeswalker-Zauber um {1}; Rewrite Regrets holt Kreaturen und Planeswalker zurück.
- Kleinere FRA-Effekte (Mill, Threshold-Boni, Loot beim Angriff, Token-Bonus, Roiling Canopy, Hapatra, Eye of
  Jace, Enroot, Germinate Recruits, Room of Refuge, Solitary Cell u. a.) wirken im Kampfmodell, soweit sinnvoll auch im
  Goldfish (Mill, Karn, Loot, Roiling Canopy, Room of Refuge, Eye of Jace, Enroot).
- Weitere FRA-Effekte: Simulacrum Shaper (Basic Land getappt, auch im Goldfish), Gardenize, Token-Kopie der Sphinx,
  Command the Stage, Verdant Kraken, Danitha, Yoshimaru, Bloodline Recollector, Infinite Coursework, Garruk, Veiled
  Butcher (Exil statt Sterben), Guiding Hydra, Curse-Marred Demon, Pia. Lock-Auras auf gegnerischen Kreaturen
  brauchen keine eigene Kreatur.
- Regeln aus FRA: „attacks alone“ (Jiang Yanggu, Yuriko), Yuriko sperrt Kampf-Zauber, Split Second (Samut), keine
  Betreten-Auslöser (Karn, Argent Defender), Draconic Visitor, Lotus (Kwia), Tarmogoyf, Traxos, Loot (beide),
  Seasoned Cryomancer, Medic's Kitesail, Return to the Light Realms.
- Spielentscheidungen aus FRA (Kampfmodell): Hunter's Axe, Gideon's Memorial, Loot-Opfer für Lethal, eigene Auras mit
  Bonus (Ferocity of the Hunt), Proctor of Potential, Hungering Puppetbeast, Identity Echo, Hexhaven Dueling Arena,
  Codie, Flickering Hound, Rescue Girl, Hall of Echoes, Hexhaven Invigorator, Puppet Crafting, Seasoned Cryomancer
  (Ziehen aus dem Friedhof).
- FRA-Paket E: Emrakul, the Exigent Doom (Enttappen beim Wirken, Exil aus der Hand mit {C}{C}-Land, Ward durch
  Opfern), Omnipresence (Goldfish und Kampfmodell), Uldaros Theorix, Codie (Kopie prepared-Zauber), Fblthp, Impossibly
  Lost.
- FRA-Paket F: Konstrari Charm/Tam's Resistance („It gains …“), Tethermage's Advantage („Untap it“), Overwrite the
  Multiverse und Violent Echoes (Empower X), Avatar of Burgeoning Echoes (Landfall-Empower), Heartwood Crafter (Mana nur
  für Kopien), Gideon's Memorial (Mana nur für Planeswalker). Abdeckung: Zeilen, die erst die ganze Karte modelliert
  (Ausrüstungs-Bonus, Null Summoner, Dueling Arena, Campus Crier, Repurposed Enforcer, Jace +1, Tether Technician),
  gelten als abgedeckt; bewusst nicht modelliert: Theorist's Proxy (opfert sich nie), Marwyn (Hexproof für Länder),
  Paradox Shaper ({2}: Karte unter die Bibliothek), Sphinx's Approach (fünf Exemplare).
- FRA-Paket G (Kampfmodell): Aerid Konstrari {6}, Yoshimaru {6}, Hapatra {2}{U}, Teyo (beide), Liliana the Faultless
  (Hexproof als Antwort auf Removal), Jace, Reality Sculptor 0 (Bibliothek ab 25 Loyalty).
- Tomik: höchstens ein Angreifer je Planeswalker. Entrust the Spark opfert nur einen Jace-Token und holt den
  teuersten Planeswalker; Loyal Tutor legt einen Planeswalker oben auf die Bibliothek (auch im Goldfish).
- Way of the Cryomancer: die Kopie des ersten Instants/Sorcery wird in Main 1 eingeplant (Lethal, Removal mit
  zweitem Ziel, Ziehen; echte Planeswalker nur für Lethal oder Removal). Jace's Machinations am Ende des gegnerischen
  Zugs mit einer weiteren Aktivierung aller Jaces.
- Chandra, Torch of Defiance +1 (Kampfmodell): die exilierte Karte wird mit dem freien Mana gewirkt, wenn sie kein Land
  ist, sonst bzw. bei Lethal 2 Schaden; im Goldfish immer 2 Schaden.
- Face Yourself (Kampfmodell): Token-Kopien aller Kreaturen des Spielers mit den stärkeren Kreaturen (eigene
  legendäre nicht), mit Haste; gewirkt nur für Lethal oder mit eigenem Planeswalker (auch Jace-Token), sonst werden
  die Kopien zu Beginn des Endsegments geopfert. Hit It! (TRK) erkennt auch den neuen Wortlaut „look at the top five“.
- Nicht modelliert sind u. a. Convoke (Winter, Team
  Player), Proliferate (Tam, the Possibility), Karten von außerhalb des Spiels (Extrapolate the Impossible) und Opfern
  als Kosten außer bei den genannten Karten; solche Karten werden gespielt, wirken aber nur mit ihren modellierten
  Effekten.
- Kampfbericht: besondere Spiele mit Zugprotokoll – schnellster Sieg, schnellste Niederlage, knappster und gedrehter
  Sieg bzw. Niederlage und das längste Spiel (die meisten Runden, egal wie es ausging).

## Details pro Variante

Mit `--deckalt` oder mehreren Deckdateien werden alle Detailabschnitte (Auf einen Blick bis Modellannahmen, also auch
Schnellster Lethal, Jace & Planeswalker, Mulligan, Curve …) für **jedes** Deck berechnet. Unter „Deck-Vergleich“ wählst du
mit den Knöpfen „Details für: …“ das Deck aus. Die Navigation oben passt sich an. Ohne JavaScript stehen alle Decks
untereinander.

## Der Abschnitt „Deck-Vergleich“

Er erscheint nur mit `--deckalt` und steht ganz oben im Bericht.

- **Übersicht:** Welche Karten jede Alternative gegenüber dem Basisdeck hinzufügt (grün) oder entfernt (rot).
- **Fazit:** Pro Alternative und Modus, bei wie vielen Kennzahlen sie signifikant besser, schlechter oder
  nicht unterscheidbar ist.
- **Detailtabellen:** Pro Modus (Play und Draw) jede Kennzahl mit Wert ± Konfidenzintervall und der Differenz Δ zum Basisdeck.
- **Methode:** Anteile (z. B. Mana Screw) mit Wilson-Intervall (95 %), Mittelwerte mit Standardfehler. Eine Differenz gilt als
  signifikant, wenn |Δ| größer als 1,96 × Standardfehler der Differenz ist. Wegen der vielen Kennzahlen sind einzelne
  „signifikante“ Treffer nicht überzubewerten (Mehrfachvergleich). Bei identischen Decks lag die Fehlalarmquote in Tests
  bei etwa 7–10 % statt 5 %, die Intervalle sind also leicht zu optimistisch.

## Hinweise zur Deutung

- **Nur Zufallsstichproben:** Ergebnisse sind Schätzungen. Je höher `--sims`, desto kleiner die Schwankung.
- **Schnellster Lethal:** Das ist das beste von allen simulierten Spielen, also ein Glücksfall und kein Erwartungswert.
  Für den typischen Fall gelten „Ø Runde“ und das Liniendiagramm.
- **Deck-Vergleich:** Decklisten am besten mit `--deckalt` vergleichen. Kleine Unterschiede innerhalb der Intervalle sind
  Rauschen. Mehr `--sims` verkleinert die Intervalle.
- **Einstellungen vergleichen:** Wer Einstellungen (z. B. `--ohne-jace`) vergleicht, rechnet beide Läufe mit demselben
  `--sims` und `--seed` und öffnet die Berichte nebeneinander.
