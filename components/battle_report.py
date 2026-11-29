"""Kampfbericht: eigene HTML-Seite fuer die Kaempfe gegen ein Gegnerdeck (Uebersicht und Protokolle).

render_battle_html(decks, args): decks wie im Goldfish (build_deck), jeweils mit "battles" (mtg_sim.simulate_battles).
Inhalt: Uebersicht (Siege/Niederlagen je Deck und Modus), je Deck der schnellste Sieg, die schnellste Niederlage, die
knappsten und gedrehten Spiele und das laengste Spiel als Zugprotokoll beider Spieler, Regeln des Kampfs. Bei mehreren Decks (Splash/NoSplash) Umschalter an jeder Ueberschrift.
"""
import datetime
import re

from components.battle import _end_life, _max_gap
from components.html_base import HTML_CSS, LAYOUT_JS, LABEL_CLASS, esc, h_bar_cell, h_mode, h_section, h_table, svg_lines
from components.theme import theme_css
from components.i18n import html_lang, is_en, t, tr_block

MODES = ("On the Play", "On the Draw")

RULES = [
    "Beide Spieler starten mit 20 Lebenspunkten und sind abwechselnd dran. Ein Zug: Untap, Draw (entfällt im "
    "allerersten Zug), Main 1, Kampf, Main 2, End Phase. Bei „On the Play“ beginnen wir, bei „On the Draw“ der Gegner.",
    "Mulligan wie im Goldfish. Fällt unsere Hand unter die Mindestzahl, geben wir auf (Niederlage durch Mulligan). Der "
    "Gegner gibt nie auf: Er behält dann seine Hand mit der Mindestzahl an Karten.",
    "Gespielt wird mit derselben Auswahl wie im Goldfish, in den Main Phases aber nur Sorcery-Speed (Permanents, "
    "Sorceries, Sorcery-Removal mit gültigem Ziel). Main 1: das Land und alle Zauber außer Kreaturen ohne Haste; Main 2: "
    "Kreaturen ohne Haste. Kreaturen, deren Betreten den Kampf verbessert, kommen schon in Main 1: Surveil, während "
    "eine Kreatur auf ein Surveil wartet (Surveillance Phantasm), Removal gegen einen Blocker, der einen Angreifer "
    "fressen würde, Pumps/Marken für Angreifer, Lebensgewinn für angreifende Engel (Lyra). Übriges Mana bleibt offen "
    "für Instants und Flash, auch im Zug des Gegners. Hat der Gegner eine Kreatur, die unser Removal töten kann, "
    "bleiben die Kosten des billigsten solchen Removals frei (Instants, Flash-Kreaturen mit Removal beim Betreten, "
    "Removal per Abwerfen wie Sureshot Sower); eingesetzt wird es dann im Zug des Gegners.",
    "<b>Removal</b> trifft die gefährlichste passende Kreatur (höchste Power, dann Flying/Trample/Deathtouch, dann "
    "Manawert): Destroy/Exile, Schaden und −X/−X nur, wenn sie tötet, Edikt (der Gegner opfert seine schwächste "
    "Kreatur, bei „greatest mana value“ die teuerste), Fight, Bounce (zurück auf die Hand), Lock-Aura (greift nicht an, "
    "blockt nicht), Massenremoval (alle Kreaturen). Removal-Instants: vor dem eigenen Angriff gegen einen Blocker, der "
    "einen Angreifer fressen würde; im Zug des Gegners gegen den gefährlichsten Angreifer; sonst am Ende des "
    "gegnerischen Zugs.",
    "<b>„Any target“-Schaden</b> trifft die gefährlichste Kreatur, die er tötet (nur Kreaturen mit Power über 0); ist "
    "Schaden am Gegner tödlich oder gibt es keine solche Kreatur, geht er an den Gegner.",
    "<b>Kampftricks</b> (Instants und Flash-Karten mit Pump oder Marken) nach den Blockern, wenn danach eine eigene "
    "Kreatur überlebt, eine gegnerische stirbt oder es Lethal ist. <b>Flash-Kreaturen</b> blocken, wenn das einen "
    "guten Block ergibt oder Lethal verhindert, sonst kommen sie am Ende des gegnerischen Zugs. <b>Sonstige "
    "Instants</b> (z. B. Ziehen) am Ende des gegnerischen Zugs.",
    "<b>Abwerfen</b> (z. B. Rank Rat): ein überzähliges Land (Feld + Hand reichen für die teuerste Handkarte), sonst "
    "die günstigste Karte.",
    "<b>Angriff:</b> Alles greift an, wenn selbst bei bestem Blocken genug Schaden für Lethal durchkommt. Sonst greift "
    "eine Kreatur an, solange kein ungetappter Blocker sie tötet und dabei überlebt (ein Tausch ist in Ordnung). Wäre "
    "sonst der Gegenangriff im nächsten Zug Lethal, bleiben die schwächsten Angreifer zu Hause.",
    "<b>Block:</b> Ein Blocker, der den Angreifer tötet und überlebt; sonst ein Tausch, wenn der Angreifer mindestens so "
    "viel Manawert hat; sonst ein Doppel-Block, bei dem einer der Blocker überlebt. Chump-Blocks nur gegen Lethal.",
    "<b>Schaden:</b> First Strike zuerst, Double Strike in beiden Schritten, Deathtouch (1 Schaden reicht, auch mit "
    "Trample), Trample, Lifelink. Flying kann nur von Flying oder Reach geblockt werden, Menace nur von zwei Kreaturen. "
    "Getappte Kreaturen greifen nicht an und blocken nicht (auch nicht, wenn sie für Mana getappt wurden); Vigilance "
    "tappt beim Angriff nicht.",
    "Beide Seiten spielen nach denselben Regeln und kennen die Handkarten des anderen nicht. Gestorbene Kreaturen kommen "
    "in den Friedhof; „damage to each player“ trifft auch den Spieler selbst.",
    "Spielende: 0 Lebenspunkte, Ziehen aus leerer Bibliothek oder Aufgabe durch Mulligan. Nach der Rundengrenze "
    "(<code>--kampf-runden</code>, Standard 20 eigene Züge) ist es unentschieden.",
    "Surveil durch Karten und Länder wie im Goldfish (Land bleibt oben, solange Länder für die teuerste Handkarte "
    "fehlen). Prepared: Die Kopie ist wie eine Handkarte nur in der eigenen Main Phase spielbar; Upkeep-Karten werden "
    "zu Beginn des Zugs wieder prepared.",
    "Treasure: im eigenen Zug nur, wenn er mehr Zauber ermöglicht; im Zug des Gegners für Instants und Flash nur, wenn "
    "das offene Mana nicht reicht.",
    "Jace (Empower): Loyalty aus Zaubern, Betreten, Auslösern und Fähigkeiten (siehe unten). Zu Beginn des Zugs ab 3 "
    "Loyalty −3: Karte ziehen; nach Main 2 ab 3 ziehen, sonst −1: Surveil 1. Jace wird angegriffen, wenn er "
    "dadurch unter 3 Loyalty fällt oder stirbt (nicht, wenn wir stattdessen Lethal auf den Spieler hätten): dafür die "
    "schwächsten Angreifer, gerade so viele, wie nötig; kein Chump-Block zum Schutz von Jace.",
    "Fähigkeiten mit Kosten (nur Mana und {T}): „Activate only as a sorcery“ nur in der eigenen Main Phase, „only "
    "during your turn“ nur im eigenen Zug, sonst jederzeit. Freies Mana: Mana, nach dessen Einsatz jede bezahlbare "
    "Instant-, Flash- oder Landcycling-Karte der Hand bezahlbar bleibt.",
    "Pumps und verliehene Schlüsselwörter bis Rundenende: als Angreifer nach den Blockern bei Lethal (auch mit Treasure), "
    "sonst mit freiem Mana, wenn der Kampf besser wird (mehr Schaden, Kreatur überlebt, Blocker stirbt); Flying und "
    "Menace schon vor dem Angriff, wenn dadurch mehr durchkommt. Als Verteidiger vor und nach den Blockern, wenn der "
    "Block besser wird (z. B. Reach gegen einen Flieger).",
    "+1/+1-Marken und Empower durch Fähigkeiten: im eigenen Zug vor dem Angriff mit freiem Mana, sonst mit dem Rest am "
    "Ende des gegnerischen Zugs (nach Instants, Flash und Landcycling, ohne Treasure); Marken vor Empower, auf die "
    "stärkste passende Kreatur.",
    "Landcycling: Fehlt bis Runde 3 im eigenen Zug ein Land für den Landdrop, wird sofort gecycelt. Sonst am Ende des "
    "gegnerischen Zugs mit dem offenen Mana, das Instants und Flash übrig lassen (bis 6 Länder auf Feld und Hand, nicht "
    "die letzte Handkarte, nicht wenn die Karte nächste Runde spielbar ist).",
    "Weitere Auslöser: Kampfschaden am Spieler zieht Karten (Frostbite Pyromental), Opfern zu Beginn des Endsegments, "
    "Leben und Marken, wenn eigene Kreaturen ins Spiel kommen (Greenhouse Propagator, Mabel: auf die stärkste Kreatur, "
    "die in diesem Zug kam), Team-Pump nach Artefakten (Craterclaw Colossus), Kostensenkung für Nichtkreatur-Zauber "
    "(Geist of Saint Thalia), Marken bei Zaubern mit Ziel beim Gegner (Danitha), Empower X beim Angriff "
    "(X = eigene Kreaturen).",
    "Fähigkeiten mit Sonderkosten: „Discard this card“ als Removal von der Hand wie ein Instant (Sureshot Sower, kein "
    "Zauber); „Exile this card from your graveyard“ wie Marken und Empower (Campus Crier). Surveil-Fähigkeiten am Ende "
    "des gegnerischen Zugs; im eigenen Zug nur, wenn eine Kreatur dadurch trotz Defender angreifen darf "
    "(Surveillance Phantasm, auch nach Surveil durch Karten oder Jace).",
    "Token: Tenured Tethermage opfert immer ein Land (farblos zuerst, sonst das, dessen Farben am häufigsten vorkommen; "
    "bei Gleichstand ein getapptes, dann ein Basic Land; ein ungetapptes nimmt sein offenes Mana mit) für zwei Heartwood-Token "
    "(Mana ab dem nächsten Zug); „Tap two untapped artifacts“ am Ende des gegnerischen Zugs mit Artefakten, die nicht "
    "mehr gebraucht werden. Vraska: Sculpture-Token bei jedem Nichtkreatur-Zauber, nutzbar wie Treasure (ab dem nächsten "
    "eigenen Zug), Artefaktkreaturen mit Vigilance. Token kommen nicht in den Friedhof.",
    "Primal Witchstalker: Mill 4, dann das Land aus dem Friedhof mit den meisten neuen Farben. Enlightened Confidant: "
    "nach Lebensgewinn Surveil 1; ein abgelegtes Land kommt auf die Hand. Null Summoner: exiliert aus der Hand des "
    "Gegners zuerst das teuerste Removal, sonst die teuerste Nichtland-Karte; ab 7 Karten im eigenen Friedhof wirkt er "
    "sie selbst mit Mana jeder Art. Sie geht danach in den Friedhof bzw. auf die Hand ihres Besitzers.",
    "Kreatur-Token aus Zaubern, Prepared-Kopien, Betreten und Fähigkeiten (z. B. Cadet, Ingris mit Haste) liegen als "
    "Kreaturen auf dem Feld; sterben sie oder gehen sie auf die Hand, verschwinden sie.",
    "Leben: Landfall-Lebensgewinn (Koth of the Homestead). Lyra zählt Lebensgewinne, nicht Leben: zwei Kreaturen mit "
    "Lifelink lösen zweimal aus, eine einmal; die Marken gibt es nach dem Kampfschaden nur für Engel, die noch leben. "
    "Thalia, the Survivor: Nichtkreatur-Zauber des anderen Spielers kosten {1} mehr (auch Prepared-Kopien und "
    "exilierte Karten).",
    "Weitere Effekte: Schaden je Angreifer beim Angriff (Ingris Stingerquill), Leben beim Betreten, Sterben und Wirken "
    "(Apex Witchstalker, Extended Absence; Schaden und Leben von Instants auch im Zug des Gegners), Prowess. "
    "Zusatzkosten „sacrifice … or pay {N}“ zahlen wir immer mit Mana (Silence the Echo: {3} mehr).",
    "Legend-Regel: je Spieler nur ein legendäres Permanent gleichen Namens (die stärkere Kreatur bleibt); ein zweites "
    "Exemplar wird nicht gewirkt. Handlimit: am Ende des eigenen Zugs auf 7 Karten abwerfen. Winter: wir opfern "
    "unsere schwächste andere Kreatur, nur wenn der Gegner eine Kreatur hat; er opfert seine schwächste.",
    "Hexproof: Kreaturen mit Hexproof sind kein Ziel für Zauber und Fähigkeiten des Gegners (Ruric Thar, bis er "
    "Kampfschaden zugefügt hat); Effekte ohne Ziel wie Schaden an allen Kreaturen oder Edikte treffen sie trotzdem. "
    "Flashback: Sorceries aus dem Friedhof in der Main Phase wie Handkarten, Instants auch im Zug des Gegners (mit "
    "„Discard a card“ wird die Karte abgeworfen, die wir sonst auch abwerfen würden); danach ins Exil. Karten, die erst "
    "in diesem Zug in den Friedhof kamen, gehen erst im nächsten Zug.",
    "Aus dem Friedhof zurück: Zauber holen die stärkste passende Karte (höchster Manawert, dann Power; Länder mit den "
    "meisten neuen Farben) bzw. alle passenden; ohne passende Karte werden sie nicht gewirkt. Fähigkeiten aus dem "
    "Friedhof (Blessed Ghoul, Theoretical Necromancer, Gallia, Grim Repriser) wie Marken: mit freiem Mana im eigenen Zug, "
    "sonst mit dem Rest am Ende des gegnerischen Zugs. Darklight Phoenix kehrt zu Beginn des eigenen Kampfs zurück, "
    "wenn in diesem Zug zwei oder mehr Kreaturen gestorben sind. Finality: stirbt die Kreatur, wird sie exiliert.",
    "Betreten-Effekte („When this creature enters“, 603.6a) wirken bei jedem Weg ins Spiel: gewirkt, mit Flash, als "
    "Token oder aus dem Friedhof. Auslöser beim Wirken („whenever you cast“, „if you cast it“, Prowess) nur beim Wirken.",
    "X-Kosten (Fblthp): X ist das freie Mana nach den übrigen Zaubern der Main Phase, höchstens so viel, wie es "
    "nutzt; aus dem Friedhof zurück ist X = 0. Fblthp sucht zuerst Basic Lands mit neuen Farben; seine Power ist die "
    "Zahl der Basic-Land-Typen unter unseren Ländern. Massacre Girl: Tod einer anderen eigenen Kreatur (auch im selben "
    "Moment wie sie selbst) gibt 1 Schaden am Gegner und 1 Leben; jeder Schaden außerhalb des Kampfs am Gegner gibt "
    "ihr eine Marke.",
    "Modale Karten („Choose one/two —“): jeder Aufzählungspunkt ist ein Modus; gewählt werden die wertvollsten: "
    "Lethal, Removal (tötet), Karte ziehen, Token, Marken/Pumps, Schaden, Leben. Modale Instants: Removal-Modi wie "
    "Removal-Instants, Pumps und Schlüsselwörter als Kampftrick, sonst am Ende des gegnerischen Zugs ein Wert-Modus "
    "(z. B. Cadet, Karte ziehen). Counterspells und Mana-Modi werden nicht genutzt.",
    "Removal mit Bedingungen: nur passende Farben (Essence Burn: schwarz oder grün, stirbt das Ziel, wird es "
    "exiliert; Flourishing Grapple: rot oder weiß, unsere stärkste Kreatur beißt, ohne Rückschlag). Zurück in die "
    "Bibliothek (Plan for All Outcomes): der Besitzer legt die Karte oben hin, wenn er sie im nächsten Zug wieder "
    "wirken kann (Manawert höchstens seine Länder + 1), sonst unten; Token verschwinden (111.7). Abwerfen nach Wahl "
    "(Solve for Disappointment): wir nehmen die bleibende Karte, die er nächste Runde wirken könnte, mit dem "
    "höchsten Manawert (Gleichstand: höchster Removal-Score), sonst die teuerste.",
    "Nichtkreatur-Zauber: Marke (Chandra's Emberling), alle +1/+0 (Winter, Team Player), Prowess zählt jedes "
    "Exemplar (702.108b, Ruric Thar). Lebensgewinn: Marke auf sich (Unflinching Hortimancer), einmal pro Zug eine "
    "Karte (Bloombrute), Loyalty auf einen vorhandenen Jace (Way of the Mentor). Angriff: Schaden und Leben "
    "(Screeching Soulbreaker); Afterthought Sentry exiliert aus dem Friedhof des Gegners zuerst eine Karte, die sich "
    "selbst nutzt (zurückholen, Phoenix, Flashback, Fähigkeit), sonst seine teuerste Kreatur.",
    "Statische Effekte: First Strike im eigenen Zug (Skilled Battlecarver), Threshold +1/+1 (Void Extrapolator), "
    "Flying und Haste nach Schaden außerhalb des Kampfs am Gegner (Whiplash Wordsmith; kommt dann schon in Main 1, "
    "auch zusammen mit seiner Vicious-Verse-Kopie), Haste für Thopter (Saheeli), Vigilance mit Marke (Vigorbloom "
    "Vanguard), Trample für andere (Ghalta the Unstoppable), Defender greift an (Ghalta the Immovable), Marken beim "
    "Betreten und beim Tod weitergeben (Graft Surgeon), Karte ziehen, wenn ein gegnerischer Zauber sie zum Ziel hat "
    "(Ruric Thar). Kostensenkung (601.2f, auch im Goldfish): Ghalta um die höchste Power bzw. Toughness, Wrath of the "
    "Bloodmane mit legendärer Kreatur, Traxos, wenn in diesem Zug zuerst ein Nichtkreatur-Zauber gewirkt wird, Salinae um die Devotion zu Blau (700.5).",
    "Scry/Surveil-Auslöser: Prudent Fateseer (alle +1/+0) und Saheeli, Consul of Oversight (Thopter) einmal pro Zug, "
    "Proft bei jedem Surveil ({2} mit freiem Mana: Marke und eine Karte). Bringt ein Surveil im Kampf etwas "
    "(Fateseer, Desperate Futurescribe), surveilt Jace mit weniger als 3 Loyalty schon vor dem Kampf; "
    "Surveil-Fähigkeiten mit freiem Mana vor dem Angriff, wenn dadurch mehr Schaden durchkommt. Futurescribe: zu "
    "Beginn des eigenen Kampfs bekommt der stärkste andere Angreifer +1/+1, nach einem Surveil eine Marke.",
    "Tod und Opfern: Way of the Necromancer gibt einem vorhandenen Jace je gestorbene eigene Kreatur eine Loyalty, "
    "Edgar, Ancient Bloodlord 1 Leben je andere gestorbene Kreatur. Der Jace-Token stirbt mit 0 Loyalty (704.5i, "
    "700.4) und löst Edgar und Massacre Girl aus. Edgar opfert ({2}, Marke und Menace): einen Blocker, der stirbt, "
    "ohne den Angreifer zu töten (der Angreifer bleibt geblockt, 509.1h; nicht gegen Trample); eine Kreatur, auf die "
    "ein gegnerisches Removal zielt (Destroy, Schaden, −X/−X, Marken, Lock; der Zauber hat dann kein Ziel mehr, "
    "608.2b); vor dem Angriff die schwächsten anderen Kreaturen (Token zuerst), wenn das Lethal ergibt – gerechnet "
    "ohne den Schaden der Geopferten.",
    "Ziehen per Fähigkeit: Loot (ziehen, dann abwerfen) am Ende des gegnerischen Zugs; Arni, Humble Scribe lootet "
    "auch im eigenen Zug vor einer Nicht-Token-Kreatur, die ihn wieder enttappt. Rummage (erst abwerfen: Hallway "
    "Heckler, Improvised Act) nur mit überzähligem Land; Marwyn, the Clearcutter opfert ein Land ab 6 Ländern auf dem "
    "Feld, wenn es mehr sind als der höchste Manawert der Hand. {T}-Fähigkeiten nur von Kreaturen, die seit Beginn "
    "des eigenen Zugs da sind (302.6).",
    "Ausweichen mit {T}-Fähigkeiten (Eardrum Rattler: unblockbar für Power bis 2; Tomik: Flying für eine Kreatur mit "
    "Marke) vor dem Angriff, wenn insgesamt mehr Schaden durchkommt, obwohl die Quelle nicht angreift. Pia: +X/+0, X = "
    "unsere Artefakte (auch Treasure). Arni, Renowned Champion wächst um die Power jeder neuen Kreatur; kann er "
    "angreifen, kommen Kreaturen schon in Main 1. Gideon the Oathless: 1 Schaden für jede Kreatur und jede "
    "Jace-Aktivierung des Gegners.",
    "Ward (702.21): Ziel ist die gefährlichste Kreatur, deren Ward wir zahlen können, sonst die nächstbeste; in der "
    "Main Phase werden die Ward-Kosten wie Zusatzkosten eingeplant (ohne bezahlbares Ziel wird der Zauber nicht "
    "gewirkt). „Discard a card“ zahlen wir mit der Karte, die wir sonst auch abwerfen würden. Gilt auch für Removal "
    "beim Betreten und Lock-Auras, für beide Seiten.",
    "Ghalta the Immovable: unsere Kreaturen mit mehr Toughness als Power machen Kampfschaden in Höhe ihrer "
    "Toughness (als Angreifer und Blocker, auch für Lifelink, Trample, Angriffs- und Blockplanung und Lethal); "
    "Defender greift an. Fight und „damage equal to its power“ bleiben bei der Power.",
    "−N/−0-Kampftricks (Icy Reception) nach den Blocks: als Verteidiger auf einen Angreifer, wenn dadurch ein "
    "Blocker überlebt, gegen Lethal oder wenn ein ungeblockter Angreifer mindestens 4 Schaden weniger macht; als "
    "Angreifer auf einen Blocker, wenn unser Angreifer dadurch überlebt. Counterspell-Modi werden nicht genutzt. "
    "Cryotheory Adept aus dem Friedhof (Sorcery-Zeit, freies Mana): tappt die gefährlichste Kreatur des Gegners, "
    "die blocken könnte oder 3+ Kampfschaden macht; die Stun-Marke hält sie beim nächsten Untap getappt (122.1g).",
    "Blazing Crescendo: die oberste Karte ins Exil, bis Ende unseres nächsten Zugs in der Main Phase spielbar "
    "(Länder als Landdrop). Lyra, Tolarian Archangel: am Ende jedes Zugs ein 3/3-Engel mit Flying, wenn wir in "
    "diesem Zug 3 oder mehr Karten gezogen haben (alle Ziehungen zählen); ihre Fähigkeit vor dem Angriff mit freiem "
    "Mana, wenn sie angreift und kein Blocker sie aufhalten kann. Ausrüstung (Warrior's Blades): vor dem Angriff "
    "mit freiem Mana an den stärksten Angreifer (Gleichstand: meiste Marken, Equip {1} billiger je Marke); "
    "umgehängt nur, wenn die bisherige Kreatur nicht angreifen kann; stirbt sie, bleibt die Ausrüstung liegen.",
    "Counterspells (701.6): Vor dem Auflösen jedes Zaubers darf der andere Spieler kontern. Gekontert wird nur, "
    "1. was Lethal bringt (Schaden am Spieler, Kampftrick oder Kreatur mit Haste, mit denen der Angriff Lethal wird), "
    "2. Removal auf unsere gefährlichste Kreatur (auch Massenremoval, das sie tötet; keine Edikte), 3. eine Kreatur "
    "ab Manawert 3. Der billigste passende Counterspell (Farbe, Kreatur/Nichtkreatur); „unless its controller pays "
    "{N}“ nur, wenn der Zaubernde nicht zahlen kann (er zahlt, wenn er kann, plant es aber nicht ein). Ab Runde 5 "
    "halten wir Mana für den billigsten Counterspell frei (mit Removal zusammen, wenn das Mana reicht, sonst nur den "
    "Counterspell). Gekonterte Zauber gehen in den Friedhof (Flashback: Exil); Auslöser beim Wirken passieren "
    "trotzdem. Countersculpt: „behold a Jace“ mit Jace-Token oder Jace-Karte auf der Hand, sonst {1} mehr. "
    "Fähigkeiten sind keine Zauber und können nicht gekontert werden.",
    "Festgelegt: keine Gegenkonter. Ein Counterspell ist keiner der drei Gründe, also wird er selbst nie gekontert "
    "(bewusst so gewählt, kann später erweitert werden).",
    "Splinter Twin: kommt auf eine eigene Kreatur mit Betreten-Effekt (höchster Removal-Score, dann Manawert), sonst "
    "auf die gefährlichste nicht legendäre; legendäre nur, wenn ihr Betreten-Effekt Lethal bringt. Gewirkt wird Twin "
    "nur, wenn die Kreatur schon liegt. Die Kopie (707.2: nur aufgedruckte Werte, dazu Haste) entsteht am Ende des "
    "gegnerischen Zugs; nach 513.2 lebt sie bis zu unserem Zugende und greift neben dem enttappten Original an. Im "
    "eigenen Zug nur, wenn sie Lethal bringt. Betreten-Effekte der Kopie wirken (603.6a), „if you cast it“ nicht; "
    "eine legendäre Kopie stirbt nach ihrem Effekt an der Legend-Regel. Twin geht mit der Kreatur in den Friedhof "
    "(704.5m). Im Goldfish genauso, gegen einen Gegner, der nichts tut.",
    "Verliehene Loyalty-Fähigkeiten (Way of the …, Sanctum Lurker, Kiora, Avatar) für den Jace-Token: eine "
    "Aktivierung pro Zug (606.3), Minus-Kosten nur mit genug Loyalty (606.6). Wahl: Lethal (Schaden am Gegner, oder "
    "Warlord tötet den Blocker, der Lethal verhindert) > Removal (Warlord tötet die gefährlichste Kreatur) > großes "
    "Token (Leviathan vor Beast; Deathbringer opfert eine Kreatur unter 4/4, Token zuerst; Avatar ab 4 Ländern) > "
    "Ziehen > Cadet und Surveil > Plus-Fähigkeit (Lurker; Pyromancer nur, wenn das {R} einen Zauber ermöglicht) > "
    "Surveil. Ziehen zu Beginn des Zugs, Lethal/Removal/Mana/Marken in Main 1 vor dem Zaubern (mit Kiora jede "
    "Fähigkeit), sonst nach Main 2. Way of the Mind Sculptor: Karte bei −2 oder mehr; Way of the Paradox: 1 Leben "
    "und ein weiterer Landdrop (dann wird schon zu Beginn des Zugs aktiviert); Kiora: nach einer Aktivierung wird "
    "der stärkste Angreifer enttappt und unblockbar. Sanctum Lurker: Jace bleibt mit 0 Loyalty liegen (nie "
    "negativ), stirbt aber, wenn Lurker geht. Im Goldfish dieselbe Wahl ohne Token.",
    "Way of the Cryomancer (−3: den nächsten Instant/Sorcery dieses Zugs kopieren): nur in Main 1 vor dem Zaubern, "
    "bewertet wird der erste geplante Instant/Sorcery: Lethal (Schaden doppelt reicht) 8, Removal mit einem zweiten "
    "gültigen Ziel 6, Ziehen 4, sonst 2; echte Planeswalker nur für Lethal oder Removal. Die Kopie wird nicht gewirkt "
    "(707.10: kein Prowess, kein „whenever you cast“), löst zuerst auf und wählt neue Ziele (707.10c); Empower gehört "
    "zum Effekt und zählt mit. Mit Cryomancer und Instant/Sorcery auf der Hand zieht der Jace-Token nicht schon zu "
    "Beginn des Zugs. Jace's Machinations: am Ende des gegnerischen Zugs (Empower 8), danach je eine weitere "
    "Aktivierung des Jace-Tokens und jedes echten Jace-Planeswalkers (606.3 zählt je Zug), andere Planeswalker nicht. "
    "Im Goldfish genauso, die Kopie aber nur für Schaden.",
    "Tomik, Orzhov Lawmage: höchstens ein Angreifer je Planeswalker seines Spielers, der schwächste, der ihn tötet, "
    "sonst der stärkste; auf den Jace-Token nur ein einzelner Angreifer, der reicht. Entrust the Spark: nur mit "
    "Jace-Token, der geopfert wird (stirbt, 700.4), nie ein echter Planeswalker; geholt wird der Planeswalker mit dem "
    "höchsten Manawert ohne Legend-Konflikt, er darf im selben Zug aktivieren. Loyal Tutor: am Ende des gegnerischen "
    "Zugs, wenn kein Planeswalker auf der Hand ist; oben auf die Bibliothek kommt der teuerste, den wir nächste Runde "
    "bezahlen können (Länder + 1), sonst der billigste. Teyo legt seine Marke nie auf einen Planeswalker. Im Goldfish "
    "Entrust und Loyal Tutor genauso.",
    "Planeswalker-Umfeld: Liliana the Faultless (1 Leben) und Liliana the Repentant (Mill 2) lösen auch aus, wenn ein "
    "Planeswalker kommt, ebenso ein neu erschaffener Jace-Token. Liliana the Repentant, Exhaust {5}{B} (einmal, 702.177): "
    "in Main 2 mit übrigem Mana, holt die Kreatur oder den Planeswalker mit dem höchsten Manawert, mindestens 4. Mabel, "
    "Bitter Recluse entfernt bis zu 3 Marken: gegnerischer Planeswalker oder Jace-Token mit höchstens 3 Loyalty (stirbt) "
    "> gegnerische Kreatur mit den meisten +1/+1-Marken > gegnerischer Planeswalker mit der meisten Loyalty > eigene "
    "Kreatur mit Stun-Marken. Tam, the Possibility: Planeswalker-Zauber {1} billiger (601.2f, Manawert bleibt). Rewrite "
    "Regrets: Kreatur oder Planeswalker bis Manawert 6 zurück, Empower 2.",
    "Kleinere FRA-Effekte: Mill beim Betreten bzw. als Zauber (Dark Matter Manipulator, Omit Variables); Threshold "
    "+1/+0 und Flying (Theorix Metamage), +2/+0 je volle 7 Karten im Friedhof (Dark Matter Manipulator); Ziehen beim "
    "Sterben (Simulacrum Shaper) und je Farbe unter den anderen Artefakten (Karn, Gilded Guardian); Loot beim Angriff "
    "(Sphinx of False Conclusions); First Strike für alle bis Rundenende (Artifist Acumen); Vigilance mit Jace (Mind "
    "Meanderer); Token +1/+0 und Vigilance (Gideon's Memorial); Roiling Canopy +3/+3 auf die beste Kreatur, wenn ein "
    "Forest kommt und 5 andere liegen; Hapatra tappt beim Betreten die gefährlichste gegnerische Kreatur mit "
    "Stun-Marke; Solarium Sentry 2 Leben bei Zaubern des Gegners bis Manawert 2; Titanbones 3 Leben beim Abwerfen; Eye "
    "of Jace Surveil 1 im Upkeep, ab 7 im Friedhof opfern (2 Schaden, 2 Leben); Enroot legt das häufigste Land in den "
    "Friedhof. Germinate Recruits in Main 2 bzw. am Ende des gegnerischen Zugs, wenn in diesem Zug mindestens 2 Leben "
    "gewonnen wurden. Room of Refuge in Main 2 mit übrigem Mana, wenn danach mindestens 6 Länder bleiben und nichts "
    "auf der Hand mehr Länder braucht. Solitary Cell wirft am Ende des gegnerischen Zugs nur eine nutzlose legendäre "
    "Karte ab (Namensvetter liegt schon oder mindestens 3 Mana teurer als unsere Länder). Theorist's Proxy opfert sich "
    "nie, er bleibt Blocker.",
    "Weitere FRA-Effekte: Simulacrum Shaper sucht ein Basic Land getappt aufs Feld (neue Farbe zuerst); Gardenize "
    "sammelt Charge-Marken für eigene Tode und gibt {G} je Marke in Main 1; Sphinx of False Conclusions wird beim "
    "Sterben als Token kopiert (707.2, die Kopie nicht mehr); Command the Stage: Cadet und eine Marke auf jedes andere "
    "Wizard-Token, zurück auf die Hand im Upkeep, wenn ein Gegner im letzten Zug Schaden außerhalb des Kampfs bekam; "
    "Verdant Kraken: in jedem Upkeep (beider Spieler) ein 3/3 Forest Tentacle mit {T}: {G} (ein Land: Landfall); "
    "Danitha, Sword of Hope "
    "zieht einmal pro Zug bei Equipment oder Zaubern auf eigene Kreaturen; Yoshimaru: eine +1/+1-Marke mehr (614.1, "
    "auch beim Betreten, 122.6); Bloodline Recollector wird im Endsegment prepared, wenn 3 Kreaturen gestorben sind; "
    "Infinite Coursework tappt und macht unprepared; Garruk, Veiled Butcher: gegnerische Kreaturen werden exiliert "
    "statt zu sterben (kein „dies“, 614.6). Lock-Auras auf gegnerischen Kreaturen brauchen keine eigene Kreatur "
    "(303.4a). Guiding Hydra nur mit mindestens 2 anderen eigenen Kreaturen, X = alles freie Mana (mindestens 1); zu "
    "Kampfbeginn gibt sie eine Marke an jede andere Kreatur, wenn mindestens 2 profitieren. Curse-Marred Demon sucht "
    "nie ein Land, sondern die teuerste Karte, die wir nächste Runde spielen können (sonst die billigste), dann wird "
    "zufällig abgeworfen. Pia wirft nur ein Land ab, wenn wir mehr Länder haben als die teuerste Karte des Decks "
    "kostet, und holt die teuerste Verzauberung, die wir nächste Runde spielen können.",
    "Regeln und Pflicht-Effekte aus FRA: Medic's Kitesail (Flying, 1 Leben beim Angriff), Hunter's Axe (+2/+0); "
    "„attacks alone“ (506.5): Jiang Yanggu, Alone wirft ab (wie beim Handlimit), zieht und gibt eine Marke je in diesem "
    "Zug abgeworfener Karte, Yuriko gibt Double Strike; Yuriko sperrt im Kampf alle Zauber und Fähigkeiten außer Mana "
    "(beide Seiten); Seasoned Cryomancer zieht 2, wirft 2 ab und stunt je Nichtland-Karte die gefährlichste gegnerische "
    "Kreatur; Draconic Visitor: Treasure, Heartwood und Lotus werden zu 5/5-Dragons (614.1); Kwia Vigorbloom: Lotus "
    "bei Lebensgewinn (einmal pro Zug), eingesetzt wie Treasure nur, wenn er mehr ermöglicht; Loot, the Nexus: Mana je "
    "verschiedener Power; Tarmogoyf (Kartentypen in allen Friedhöfen); Loot, the Anomaly macht Schaden trotz negativer "
    "Power; Traxos enttappt nicht, nur beim Wirken eines Artefakt- oder Kreaturzaubers; Samut, Tyrant of Naktamun: "
    "unsere Instants und Sorceries haben Split Second (702.61), sie werden nicht gekontert; Karn, Argent Defender: "
    "Artefakte und Kreaturen lösen beim Betreten nichts aus (auch sein eigenes Betreten); Return to the Light Realms "
    "holt alle Nichtland-Permanents zurück.",
    "Spielentscheidungen aus FRA: Hunter's Axe wählt beim Angriff Deathtouch, wenn ein möglicher Blocker sonst "
    "überlebt, sonst Trample; Gideon's Memorial wird aus der Hand gegen einen Angreifer oder Blocker eingesetzt, der "
    "sonst eine unserer Kreaturen tötet und an 4 Schaden stirbt; Loot, the Anomaly opfert nur für Lethal; eigene "
    "Auras mit Bonus (z. B. Ferocity of the Hunt, auch mit Flash in Main 1) kommen auf die gefährlichste Kreatur, die "
    "angreifen kann, Ferocity holt sie nach dem Tod getappt zurück; Proctor of Potential kommt in Main 2 nach "
    "Scry/Surveil zurück; Hungering Puppetbeast opfert Heartwood-Token, deren Mana offen ist (Haste vor dem ersten "
    "Angriff, sonst Trample); Identity Echo tauscht in Main 2 eine eigene Kreatur bis Manawert 2 gegen die nächste "
    "Kreatur der Bibliothek; Hexhaven Dueling Arena ({2} nach dem Angriff, sonst {4}) und Codie machen Kreaturen mit "
    "Zauberhälfte prepared; Flickering Hound blinkt die Kreatur mit dem wertvollsten Betreten-Effekt (Removal vor "
    "Ziehen vor Token); Rescue Girl holt eine solche Kreatur nur zurück, wenn sie sofort neu gewirkt werden kann; Hall "
    "of Echoes wird mit 5 freiem Mana eine angreifende Kopie der stärksten Kreatur (nicht im Zug, in dem es gelegt "
    "wurde); Hexhaven Invigorator sucht bei Schaden so viele Länder wie möglich (neue Farben zuerst); Puppet Crafting "
    "belebt ein Token-Artefakt bzw. das billigste Nichtkreatur-Artefakt als 5/5; Seasoned Cryomancer zieht "
    "aus dem Friedhof am Ende des gegnerischen Zugs mit freiem Mana zwei Karten.",
    "FRA-Paket E: Emrakul, the Exigent Doom ist kostenlos, wenn die Länder allein sie bezahlen (das Wirken enttappt sie "
    "wieder); sie wird in Main 2 für {3} aus der Hand exiliert, wenn das Mana sonst ungenutzt bliebe und sie auch mit zwei "
    "weiteren Landdrops nicht normal gewirkt werden kann – das Land, das am wenigsten fehlt, liefert dann {C}{C}, bis "
    "Emrakul aus dem Exil gewirkt wird. Ward „drei bleibende Karten opfern“ zahlt eine Seite nur, wenn sie sonst an der "
    "Kreatur stirbt (Token, überzählige Länder, schwächste Kreaturen zuerst). Omnipresence macht Handkarten bis zur Zahl "
    "der eigenen Kreaturen kostenlos (die teuersten zuerst) und wird nur mit mindestens zwei Kreaturen und einer dadurch "
    "kostenlosen Karte gewirkt oder als letzte Nicht-Landkarte. Uldaros Theorix kopiert je Kartentyp eine Karte aus dem "
    "Friedhof bis Manawert 6 (Removal mit Ziel zuerst, dann der höchste Manawert, dann Kreaturen; bleibende Karten werden "
    "Token). Codie kopiert jeden gewirkten prepared-Zauber. Fblthp, Impossibly Lost zieht nach Kampfschaden im eigenen "
    "Zug zwei, gewinnt bei leerer Bibliothek und wird in die Bibliothek gemischt.",
    "FRA-Paket F: „It gains …“ nach Marken (Konstrari Charm: Trample, Tam's Resistance: Vigilance) und „Untap it“ "
    "(Tethermage's Advantage) wirken auf die Kreatur, die die Marken bzw. den Pump bekommt; Overwrite the Multiverse "
    "gibt Empower X für alle exilierten Kreaturen, Violent Echoes für den Schaden über die restliche Toughness bzw. "
    "Loyalty hinaus; Avatar of Burgeoning Echoes gibt bei jedem eigenen Landdrop Empower 2; das {C} von Heartwood "
    "Crafter bezahlt nur Prepared-Kopien; Gideon's Memorial macht Planeswalker-Zauber um {1} billiger (sein Mana zählt "
    "nur für sie).",
    "FRA-Paket G: Aerid Konstrari zahlt {6} vor dem Angriff nur für Lethal oder gegen einen Blocker, den Aerid sonst "
    "nicht besiegt, sonst am Ende des gegnerischen Zugs für den Heartwood-Token; Yoshimaru legt mit {6} eine Marke (durch "
    "Yoshimaru zwei) auf eine legendäre Kreatur – im Kampf für Lethal, einen besseren Block oder gegen Lethal, sonst am "
    "Ende des gegnerischen Zugs auf die gefährlichste; Hapatra enttappt in Main 2 den stärksten Angreifer; Teyo, "
    "Diamondblade Mage ist Kampftrick (Deathtouch und Marke auf eine Kampfkreatur) oder Flash-Blocker mit Deathtouch und "
    "Marke auf sich selbst (auch als Tausch gegen einen gefährlicheren Angreifer), sonst Flash am Ende des gegnerischen "
    "Zugs; Teyo, Lightshield Expert (Kreatur ab Manawert 3 oder unsere gefährlichste) und Liliana the Faultless (ab "
    "Manawert 3, nur mit überzähliger Karte) geben Hexproof als Antwort auf Removal; Jace, Reality Sculptor exiliert ab 25 "
    "Loyalty auf unseren Jaces die Bibliothek des Gegners bis auf eine Karte.",
    "Echte Planeswalker (L2): kommen mit ihrer aufgedruckten Loyalty (306.5b), eine Loyalty-Fähigkeit pro Zug "
    "(606.3), Minus-Kosten nur mit genug Loyalty (606.6), −X so groß wie möglich ohne zu sterben, Tod bei 0 "
    "(704.5i, mit Sanctum Lurker nicht); aus dem Friedhof aufs Feld zurück als neues Objekt mit voller Loyalty "
    "(400.7). Wahl: Lethal > Ultimate (−6 oder mehr) oder Emblem > Removal > großes Token "
    "(ab 4/4) > Ziehen > kleines Token > Plus mit Wert > Plus ohne Wert; eine Minus-Fähigkeit, die auf 0 bringt, nur "
    "für Lethal, Ultimate oder Removal. Ein Emblem „whenever you cast a spell“ nur mit einem Zauber auf der Hand. "
    "Zeitpunkt: vorhandene Planeswalker in Main 1 vor dem Zaubern (Team-Pump und Angriffs-Buff erst direkt vor dem "
    "Kampf), frisch gewirkte nach den Zaubern aus Main 1, sonst nach Main 2. Verliehene Fähigkeiten (Way of the …) "
    "und Auslöser bei Aktivierungen (Ajani Unrelenting: Cadet auch für den Jace-Token, Mind Sculptor, Paradox, "
    "Gideon, Tethermage, Mentor, Necromancer) gelten auch für sie. Angriff: echte Planeswalker des Gegners immer, mit "
    "so wenig Schaden wie nötig (der kleinste Angreifer, der reicht, sonst die schwächsten bis es reicht; reicht "
    "alles nicht, greift alles Übrige ihn an); Lethal auf den Spieler geht vor; Schaden nimmt Loyalty (120.3c). "
    "Removal „creature or planeswalker“: ein echter Planeswalker, wenn es ihn tötet und der Gegner keine Kreatur mit "
    "Power 4+ hat; der Jace-Token nur ab 5 Loyalty und ohne Kreatur als Ziel. Chandra, Torch of Defiance +1: "
    "nach den Zaubern aus Main 1 wird die exilierte Karte mit dem freien Mana gewirkt, wenn sie kein Land ist (und ein "
    "Ziel hat); sonst oder wenn die 2 Schaden Lethal sind, gibt es die 2 Schaden. Hat ein Zauber beim Auflösen kein "
    "Ziel mehr (z. B. durch ein Emblem beim Wirken getötet), wirkt er nicht (608.2b). "
    "Im Goldfish ohne Token und Removal (Schaden, Ziehen, Mana, Marken, Embleme, Empower).",
    "Heartwood-Token (111.10x, Artefakt mit {T}: {R} oder {G}) aus Soul Tether, Aerid Konstrari, Hungering "
    "Puppetbeast: sofort Mana (Artefakt, keine Einsatzverzögerung, 302.6 gilt nur für Kreaturen), auch für weitere "
    "Zauber in derselben Main Phase (Manastein zuerst: eine Karte, die sofort Mana liefert, wird zuerst "
    "eingeplant, wenn ihr Mana eine bessere Kombination ergibt; Kreaturen ohne Haste nicht); entsteht er mitten "
    "im Zug (Aerid stirbt), ist sein Mana offen. Statische Team-Effekte, auch von Verzauberungen: Samut (alle haben "
    "Haste), Ajani's Anguish (Trample), Tetsuko Umezawa, Fugitive (Power oder Toughness höchstens 1: unblockbar), "
    "Gallia (Haste mit Marke), Master of Barbs (+1/+0 bei Schaden außerhalb des Kampfs am Gegner). Scry/Surveil: "
    "Denzilore (Marke auf jede Kreatur) und Diviner of Victory (+1/+1) bei jedem Surveil; Proctor of Potential "
    "surveilt, wenn eine eigene Kreatur kommt. Abwerfen (701.9): Tinybones schädigt bei jedem Abwerfen eines "
    "Spielers; Loot als Effekt (Divining Duelist, Echoverse Fulcrum) und als Artefakt-Fähigkeit (Murmuring Volume). "
    "Jiang Yanggu: legendäres Token Mowu, eigene Token enttappen am Zugende. Proft, Sinister Mastermind erst ab "
    "Threshold wirkbar (601.3). „You lose N life“ beim Auflösen.",
    "Exil bis zum Verlassen (610.3; Memory Trap, Solitary Cell): die gefährlichste passende Kreatur, sonst ein "
    "Nichtkreatur-Permanent. Verlässt die Falle das Spielfeld, kommt die Karte unter der Kontrolle ihres Besitzers "
    "zurück (610.3c) als neues Objekt (400.7: ohne Marken, mit Einsatzverzögerung, Betreten-Effekte wirken); Token "
    "nicht (111.8). Nichtkreatur-Ziele: 1. Falle mit unserer Karte, 2. Lock-Aura auf unserer Kreatur, 3. Splinter "
    "Twin oder Ausrüstung an seiner Kreatur, 4. sonstige Verzauberungen/Artefakte (Way of … vor anderen, dann "
    "Manawert), nie Token. Budding Insurgent opfert sich nur für Rang 1–3 (Karte bei legendärer Verzauberung); "
    "Archive Arbiter zerstört bei Rang 1–4, sonst 4 Leben. Lock-Auras geben die Kreatur frei, wenn sie gehen, und "
    "gehen, wenn die Kreatur geht (704.5m). Clash of Elements wie Plan for All Outcomes, oben mit 2 Schaden; Vraska, "
    "the Cutting Glare ab 6 Ländern (der Gegner bekommt ein Treasure); Living Library mit 6 offenem Mana gegen die "
    "gefährlichste Kreatur (in die Bibliothek gemischt); The Echoverse Fulcrum, wenn die gegnerischen Kreaturen "
    "(Manawert + Power) mindestens doppelt so viel wert sind wie unsere.",
    "Indestructible (702.12b): tödlicher Schaden, Deathtouch und „destroy“ (auch Massen-Destroy) töten die Kreatur "
    "nicht; Toughness 0 (−X/−X), Opfern, Exil und Bounce schon. Removal mit „destroy“ oder Schaden wählt kein "
    "unzerstörbares Ziel. Bedingte Fähigkeiten gelten, solange die Bedingung erfüllt ist: „as long as you control "
    "another <Typ>“, Infusion („if you gained life this turn“), Kreaturenkarten im Friedhof; Schlüsselwörter für "
    "eigene Kreaturen mit +1/+1-Marke. Ausrüstung und Auras verleihen auch Ward, Hexproof, Indestructible und "
    "Unblockbarkeit.",
    "Ausrüstung beim Betreten („attach it to target creature you control“, auch nur an einen Typ oder an ein neues "
    "Token) und Equipment-Token (Axe): kostenlos an den stärksten Angreifer, sonst an die gefährlichste eigene "
    "Kreatur (Regel wie beim Equip). „Equip <Typ> {N}“ nur für Kreaturen dieses Typs bzw. billiger für sie. Zu Beginn "
    "des eigenen Kampfs kommen Marken auf die eigene Kreatur, die angreifen kann (die gefährlichste); „target "
    "attacking creature gains …“ trifft den gefährlichsten Angreifer. Angriffs-Auslöser mit Pump und Schlüsselwörtern "
    "(auch „attacks alone“ und „each equipped attacking creature“).",
    "Auslöser „Whenever you cast …“ (Nichtkreatur-, Instant/Sorcery-, Kreatur-, mehrfarbige Zauber, Zauber eines "
    "Typs oder einer Farbe, Zauber mit Kreatur als Ziel (Repartee) bzw. mit eigener Kreatur als Ziel): Pump, "
    "Schlüsselwörter, Marken (auf sich, alle, alle anderen, eine eigene Kreatur wie zu Kampfbeginn), Schaden an "
    "jedem Gegner, Schaden an „any target“ (Regel wie bei Removal-Schaden), Leben, Ziehen, Abwerfen, Token, Surveil, "
    "unblockbar; X nach ausgegebenem Mana bzw. Manawert. Opus: ab 5 ausgegebenem Mana (billigste Bezahlung nach "
    "Kostensenkung) die großen Effekte statt bzw. zusätzlich. Als Ziel zählen Removal auf eine Kreatur (nicht „any "
    "target“), Pumps, Marken, −N/−0 und verliehene Schlüsselwörter.",
    "Fahrzeuge und Crew (702.122): Tappen für Crew ist keine {T}-Kosten, auch frische Kreaturen crewen. Angriff: "
    "nur Fahrzeuge, die seit Beginn des Zugs da sind; gecrewt wird mit Kreaturen, die in diesem Zug nicht angreifen "
    "können (frisch, Defender), oder wenn das Fahrzeug mehr Schaden macht als die Kreaturen, die dafür tappen; greift "
    "es dann doch nicht an, wird die Crew zurückgenommen. Im Zug des Gegners crewen Kreaturen, die nach den "
    "Block-Regeln nicht blocken, wenn das Fahrzeug danach nach denselben Regeln blockt. Am Rundenende ist es wieder "
    "ein Artefakt (getappt, wenn es angegriffen hat). „Tap target creature defending player controls“ beim Angriff: "
    "der gefährlichste Blocker, der unseren stärksten Angreifer aufhalten würde (tötet oder überlebt ihn), sonst der "
    "gefährlichste, der ihn blocken kann; nie mit Hexproof, Ward nur, wenn wir zahlen können.",
    "Station (702.184, 721): Charge-Marken durch Tappen einer anderen eigenen Kreatur (ihre Power, auch frische "
    "Kreaturen), nur in Main 2: Kreaturen, die danach nicht gegen einen tödlichen Gegenangriff fehlen, die stärksten "
    "zuerst, bis die höchste Stufe erreicht ist; zuerst das Raumschiff, das seiner nächsten Stufe am nächsten ist. Ab "
    "{N+} gelten Schlüsselwörter und „(Other) creatures you control get +N/+N“; ab der Stufe mit P/T ist das "
    "Raumschiff eine Artefaktkreatur (greift an, wenn es seit Beginn des Zugs da ist). Die Marken bleiben, bis es das "
    "Spielfeld verlässt. Planeten (Länder mit Station) werden nicht gestationt.",
    "Face a dilemma (TRK): wer Modi wählt, steht vor einem Dilemma – bei modalen Zaubern beim Wirken (700.2a, auch "
    "wenn sie gekontert werden), bei modalen Betreten-Auslösern bei jedem Betreten (700.2b, 603.6a); einmal je Zauber "
    "bzw. Auslöser, egal wie viele Modi. Dann lösen eigene „Whenever you face a dilemma“-Auslöser aus (Leben, "
    "Ziehen, Marken usw. wie bei „Whenever you cast …“). Nur im Kampfmodell, der Goldfish wählt keine Modi.",
    "Strange new worlds (TRK): X = Zahl der eigenen Länder mit verschiedenen Namen, immer im Moment der Wirkung "
    "gezählt (Stärke/Widerstand laufend). Token, Leben und Ziehen beim Betreten bzw. Auflösen, Kosten {X} weniger "
    "für Zauber und Fähigkeiten, „+X/+0“ beim Angriff. The Destruction of Praxis nur, wenn es nach Manawert mehr "
    "gegnerische als eigene Kreaturen tötet (oder ab X = 6 die Token bringt, ohne eigene zu töten). Suus Mahna "
    "tappt zu Beginn des eigenen Kampfs den Blocker, der unseren stärksten Angreifer aufhalten würde (wie „tap target "
    "creature defending player controls“). Warp Speed: Länder kommen ungetappt, beim Betreten ein Basic Land auf die "
    "Hand, Opfern zum Ziehen am Ende des gegnerischen Zugs mit übrigem Mana. Ensign Pavel Chekov: der Gegner "
    "exiliert X Karten, von den Ländern darunter bleibt eines für uns spielbar (das mit den meisten fehlenden Farben, "
    "dann ein neuer Name). Branching Timeline legt die Permanents von oben getappt ins Spiel.",
    "Beam me up (TRK): Sorceries aus dem Friedhof in der eigenen Main Phase wie Flashback, zusätzlich geht eine "
    "eigene Kreatur auf die Hand: die mit dem wertvollsten Betreten-Effekt, sonst die billigste, Token zuletzt; nie "
    "eine, ohne die ein tödlicher Gegenangriff möglich wird. Scotty: jede Sorcery im Friedhof hat Beam me up zu ihren "
    "Manakosten, Scotty selbst geht dafür nicht zurück (Instants über Scotty nicht).",
    "Sagas (715): beim Betreten Kapitel I, nach jedem eigenen Draw Step das nächste, nach dem letzten wird die Saga "
    "geopfert. Kapitel wirken wie kleine Zauber (Removal, Ziehen, Leben, Token, Zurückholen). Investigate: Clue-Token "
    "({2}, opfern: ziehen) am Ende des gegnerischen Zugs mit übrigem Mana. „Sacrifices a nontoken creature“: die "
    "schwächste; „nontoken permanent“: ab 6 Ländern ein Land, sonst die schwächste Kreatur, sonst das billigste "
    "Permanent. „You may sacrifice an artifact or creature“ für zwei 2/2: Clue, Treasure, sonst eine Kreatur unter "
    "4 Stärke+Widerstand. „You may exile a card from your hand“: nur ein überzähliges Land. The City on the Edge of "
    "Forever wird nur gewirkt, wenn der Gegner an Kreaturen und Artefakten mindestens 3 Manawert vorne liegt; "
    "Kapitel I phast alle Artefakte und Kreaturen aus, bis der Human-Token geht (er blockt nie; Kapitel III opfert "
    "lieber einen anderen Token, solange die Gegnerseite mehr wert ist). The Inner Light II wählt die stärkste "
    "Kreatur, die kein Gegner blocken kann. Those Old Scientists III mischt gegnerische Karten mit Friedhofs-Nutzen "
    "in seine Bibliothek. The Wrath of Khan I: überlebt das Ziel die 4 Schaden (sonst die gefährlichste Kreatur), "
    "übernehmen wir es bis Rundenende, enttappt und mit Haste.",
    "Länder und Token (TRK): Planeten-Länder geben beim Betreten Leben; Länder mit „When this land enters untapped, "
    "choose one“ wählen ihren Modus nur, wenn sie ungetappt kommen (Rang wie bei modalen Karten; Flying oder Pump für "
    "den besten Angreifer, The Unicomplex legt die teuerste Kreatur aus dem Friedhof oben auf die Bibliothek). "
    "New-Planet-Token kommen getappt (Mana jeder Farbe ab dem nächsten Zug) und lösen Landfall aus. Anomalien und "
    "Unexplored Territory opfern sich am Ende des gegnerischen Zugs mit übrigem Mana (vor Clues und Food), Schaden nur, "
    "wenn er eine Kreatur tötet; Saurian Explorer erst in Main 2 mit Mana, das sonst ungenutzt bliebe. Genesis "
    "Effect zerstört ein farbloses, sonst das entbehrlichste eigene Land. Landsuche aufs Feld: neue Farben zuerst, "
    "auch Planet-Karten. Food ({2}, opfern: 3 Leben) am Ende des gegnerischen Zugs. Anthems („(Other/Artifact) "
    "creatures you control get +N/+N“) gelten laufend. „Can't block“, „can't attack alone“, Ausweichen nach Power "
    "bzw. vor Artefaktkreaturen. Saru und Shields Up! antworten auf Removal wie Teyo (Ziel ab Manawert 3 oder unsere "
    "gefährlichste Kreatur). Tal Shiar Operative: Deathtouch für den gefährlichsten Angreifer, wenn der Verteidiger "
    "blocken kann, sonst Surveil. Red Alert! und Guidance Failure kosten weniger, solange wir angegriffen werden. "
    "„When this creature dies, it deals N damage to any target“: Lethal, sonst die gefährlichste Kreatur, die "
    "stirbt, sonst der Gegner.",
    "Gesamtstärke (TRK): „Whenever you attack while creatures you control have total power 8 or greater“ löst einmal "
    "aus, wenn wir mit mindestens einer Kreatur angreifen (508.1m); es zählt die Stärke aller eigenen Kreaturen direkt "
    "nach dem Erklären der Angreifer, auch der zu Hause gebliebenen. Marke (Hologram Janeway) und Pump (Una "
    "Chin-Riley) gehen an den gefährlichsten Angreifer; La'An: der Blocker, der unseren stärksten Angreifer aufhalten "
    "würde, kann nicht blocken (wie beim Tappen); Worf verdoppelt seine Power (701.10b); Kirk exiliert die oberste "
    "Karte, sie wird in Main 2 gespielt (ein Land, wenn wir noch keins gelegt haben, sonst wenn das übrige Mana "
    "reicht). Cantankerous Captain: zu Kampfbeginn +1/+0 für unsere beste Angreiferin, Menace ab Gesamtstärke 8 nach "
    "dem Pump.",
    "Borg und Artefaktkreaturen (TRK): „Artifact creatures you control have …“ gilt laufend (auch als Station-Stufe "
    "des Borg Cube); Collective Drone zählt die eigenen Artefaktkreaturen. Hive Mind Coprocessor: nach Kampfschaden "
    "am Spieler 1 Leben zahlen und ziehen, solange wir danach mehr als 5 Leben haben; Antagonist Incorporator: {1} "
    "für ein Borg-Token nur mit Mana, das sonst ungenutzt bliebe. Organic Avulsion Unit: Menace vor dem Angriff mit "
    "freiem Mana, wenn der Gegner einen ungetappten Blocker hat. Collation Trimatrix: am Ende des gegnerischen Zugs "
    "drei ungetappte Artefaktkreaturen tappen (die schwächsten), solange wir danach mehr als 5 Leben haben. "
    "Assimilate: die Karte kommt mit einer +1/+1-Marke als Borg-Artefaktkreatur unter unsere Kontrolle, gehört aber "
    "weiter ihrem Besitzer. Death Is Irrelevant nimmt im Endsegment die wertvollste Kreaturenkarte aus einem Friedhof "
    "(Manawert, dann Stärke und Widerstand, bei Gleichstand die gegnerische). Borg Cube: beim Betreten bzw. Angriff "
    "eine mit ihm exilierte Karte assimilieren, sonst die gefährlichste gegnerische Kreatur exilieren; Affinity "
    "für Artefaktkreaturen.",
    "Sterben und Friedhof (TRK): Excalbian Gamemaster legt je eigener gestorbener Kreatur (auch sich selbst) eine Marke "
    "auf die gefährlichste eigene; „another creature dies“ zählt auch gegnerische Kreaturen (Survivalist und Zek nur "
    "einmal je Zug, Gowron je Kreatur); Sarcophagus bekommt je Tod eine Charge-Marke. „Whenever one or more cards "
    "leave your graveyard“ löst einmal je Vorgang aus, „Whenever a card leaves … only once each turn“ einmal je Zug. "
    "Storied Veteran und mit Overflow Submatrix einmal je Zug die teuerste Artefaktkreatur werden aus dem Friedhof "
    "wie Handkarten gewirkt und kommen mit Finality-Marke (gekontert zurück in den Friedhof). U.S.S. Reliant holt beim "
    "Betreten und bei Kampfschaden die beste Kreatur bis Manawert 4 mit Finality-Marke. Am Ende des gegnerischen Zugs "
    "mit übrigem Mana: Relentless Drednok (nur über 6 Leben), Daniels und Cybernetic Specialist (nur, wenn danach ein "
    "eigener Friedhofs-Auslöser auslöst). Sylvia Tilly exiliert zu Kampfbeginn mit freiem Mana die unnützeste "
    "Friedhofskarte (Länder zuerst, Karten mit eigener Friedhofs-Fähigkeit zuletzt). Photosynthetic Physician nur in "
    "der eigenen Main Phase.",
    "Tappen und Stun (TRK): „When … enters, tap target creature an opponent controls (and put a stun counter on it)“ "
    "trifft in unserem Zug den Blocker, der unseren stärksten Angreifer aufhalten würde, sonst die gefährlichste "
    "Kreatur; Vexing Drone kommt dafür schon in Main 1. „Whenever ~ becomes tapped“ löst bei jedem Tappen aus "
    "(Angriff, Crew, Station, Kosten), es wird nicht extra getappt. Hemmer: eigene Raumschiffe haben im eigenen Zug "
    "Hexproof. DOT-7 Repair Squad (freies Mana, einmal je Zug) und D'Vana Tendi ({T}) enttappen in Main 2 unsere "
    "gefährlichste getappte Kreatur als Blocker, wenn der Gegner angreifen kann. Tal Shiar Analyst pingt am Ende des "
    "gegnerischen Zugs, im eigenen Zug nur als Lethal. Marooned: wir zahlen die {3} immer (Lock). Species 8472 ist "
    "kein Ziel für Fähigkeiten gegnerischer Artefakte. MACO Strike Team: getapptes Officer-Token, wenn der Gegner "
    "eine eigene Kreatur als Ziel wählt.",
    "Federation (TRK): X = Zahl der Kreaturtypen unter den eigenen Nicht-Borg-Kreaturen, im Moment der Wirkung "
    "gezählt. Saavik kommt nur mit Flash gegen einen Angreifer, den ihr Schaden tötet (am Ende des gegnerischen Zugs "
    "nicht). Hoshi Sato: aus den obersten X ein Land, wenn keins auf der Hand ist und weniger als 5 liegen, sonst die "
    "teuerste bald wirkbare Karte; der Rest unter die Bibliothek. Captain Archer pumpt vor dem Angriff mit freiem Mana "
    "den gefährlichsten anderen Angreifer um +X/+X. Sarek zieht zu Kampfbeginn je fünf Typen eine Karte. Infinite "
    "Diversity nur mit einem Instant/Sorcery im Friedhof; kopiert wird nach dem Rang der Modi (Lethal, Removal, "
    "Ziehen, Token, Marken, Schaden, Leben). Starfleet Academy: beim Bilden des Manas zu Zugbeginn X gezählt; lohnt "
    "es sich (X größer als die Academy und fünf weitere Mana), gibt es X Mana der Farbe, die die Hand am meisten "
    "braucht.",
    "Quest-Missionen (TRK): jede Mission zählt ihre eigenen Quest-Marken; erst die Marke, dann der Effekt, ab der "
    "Schwelle der stärkere. Conquest: Borg-Token, wenn ein nicht-Token-Artefakt kommt; Anthropological: bei jedem "
    "Nichtkreatur-Zauber ziehen, bis 3 Marken danach abwerfen; Vengeance: bei jedem Tod (auch gegnerischer Kreaturen) "
    "verliert der Gegner 1 Leben, ab 7 Marken 2; Exploratory: bei Landfall bis zur ersten Nichtland-Karte exilieren, "
    "die in Main 2 gespielt wird (wie bei Kirk), ab 5 Marken {R}{R}; Support: Marke auf jede eigene Kreatur, die "
    "kommt, ab 5 Marken zwei.",
    "Kartenfluss (TRK): von den obersten Karten (Rutherford, Coffee, Spock, Pattern Buffer) wird die passende Karte "
    "genommen wie bei Hoshi Sato (ein Land, wenn die Hand keins hat und weniger als 5 liegen, sonst die teuerste bald "
    "wirkbare). Voyager und Hit It! legen die Länder getappt (Landfall ohne Mana), Hit It! zuerst eine neue Farbe. "
    "Federation Resupply und Bounty suchen die teuerste bald wirkbare Karte. Khan und Automated Warfare System opfern "
    "nur einen Clue, sonst einen nicht angreifenden Kreatur-Token mit Stärke höchstens 1, sonst ein Food. Mr. Spock "
    "verdoppelt jedes Ziehen (mehrere Spocks jeweils), Data bekommt je gezogene Karte eine Marke. Phlox zählt +1/+1- "
    "und Stun-Marken. Dal R'El gibt {R} oder {G} nur beim eigenen Landdrop.",
    "Kicker (TRK, 702.33): Highly Illogical kontert ohne Kicker nur Zauber mit Manawert 2 oder weniger, größere "
    "nur, wenn auch die {1}{U} des Kickers offen sind. Eject the Warp Core opfert nur, wenn −2/−2 nicht reicht "
    "(Clue, sonst kleiner Kreatur-Token, sonst Food, wie bei Khan), dann −6/−6. Mirror Universe Intrusion kopiert "
    "die gefährlichste gegnerische Kreatur mit Menace; mit Kicker jede, wenn das Mana reicht und der Gegner "
    "mindestens zwei Kreaturen hat.",
    "Tappen (TRK): Brad Boimler wird nur nebenbei getappt (Angriff, Crew, Station); danach kommt bis Rundenende auf "
    "jede +1/+1-, Charge- und Quest-Marke eine mehr. Picard (sieben Officers) und Worf (zwei Artefakte oder "
    "Kreaturen) tappen in Main 2 wie bei Station: nur, was nicht angegriffen hat und nicht gegen einen tödlichen "
    "Gegenangriff fehlt, die schwächsten zuerst; Worf zuerst Clues und Nichtkreatur-Artefakte; Picard holt das "
    "teuerste Raumschiff. Kira Nerys: Kreaturen, die nach dem Erklären der Angreifer kommen, greifen mit an. Nog "
    "steigt in Main 2 mit sonst ungenutztem Mana auf (Scout, dann Officer: Länder aus dem Friedhof, ein Landdrop "
    "mehr).",
    "Marken und Leben (TRK): Pure Energy legt beide Marken auf die beste Kreatur; Picard, Leading by Example "
    "pumpt in Main 1 mit freiem Mana die gefährlichste andere angriffsbereite Kreatur (Picard greift dann nicht "
    "an); Jadzia Dax gibt ihr {G} in Main 1, Transfer Symbiont ist ein Kampftrick aus der Hand; General Chang "
    "opfert wie Edgar (gegen Removal, sterbende Blocker). Crystalline Entity wird nur gewirkt, wenn der Gegner "
    "mindestens so viel Manawert an Nichtartefakt-Kreaturen verliert wie wir. Tea, Earl Grey, Hot und Savvy "
    "Profiteer am Ende des gegnerischen Zugs mit sonst ungenutztem Mana; Tea macht Schaden, außer wir haben 10 "
    "oder weniger Leben und der Schaden ist nicht tödlich. Quark: Treasure in jedem Upkeep, nicht nutzbar.",
    "Kampfbeginn und Modi (TRK): D-7 Battle Cruiser (ab 3 Marken) und L'Rell erschaffen zu Kampfbeginn ein "
    "2/1-Token mit Haste, das im Endsegment geopfert wird; L'Rell opfert es vorher mit sonst ungenutztem Mana für "
    "Surveil. Captain Kirk wählt den wertvollsten Modus, ohne Handkarten alle. Kobayashi Maru Scenario wird nur "
    "gewirkt, wenn unsere Kreaturen das Leben des Gegners in höchstens drei Angriffen schaffen; Modi: Hail mit "
    "Ziel, sonst Sensors, dann Transport, im vierten Upkeep verloren. Sisko: ein Officer je Dilemma; die "
    "Fünffarben-Fähigkeit vor dem Angriff mit freiem Mana ab zwei Officers, alle sinnvollen Zauber von den "
    "obersten fünf gratis, teuerste zuerst. The Naked Time III opfert ein Land der häufigsten Farbe.",
    "Opfern und Friedhof (TRK): Gowron und Kirk, Commanding Officer opfern nur, was ohnehin stirbt (Removal, "
    "sterbender Blocker); Kirk zerstört dabei das wertvollste Artefakt bzw. die wertvollste Verzauberung des "
    "Gegners. Dahar Master opfert nur Clue, kleinen Token oder Food, und nur für einen Kill oder Lethal; Targ "
    "Wrangler opfert Clue, Food, Treasure, kleinen Token, dann das billigste Nichtkreatur-Permanent. Dr. McCoy "
    "rettet Kreaturen mit Marken vor Zerstörung. The Needs of the Many gegen einen tödlichen Angriff oder "
    "Massenremoval, das mindestens zwei unserer Kreaturen tötet. Tell Me What You See: der Gegner verliert 4 "
    "Leben, außer er hätte danach 4 oder weniger. Exil-Removal exiliert jetzt (statt Friedhof); Khan, Vengeful "
    "Heart bleibt im Exil wirkbar (Exil-Removal, Finality, verfallene Impulse).",
    "Gegnerhand und Interaktion (TRK): Salt Vampire und Zero nehmen aus der Hand des Gegners Removal zuerst, sonst "
    "die teuerste Nichtland-Karte. Nyota Uhura und Kai Winn wählen nur nach Gesehenem (Feld, Friedhof des "
    "Gegners): häufigster Manawert (sonst 3) bzw. häufigster Name (sonst keiner). Brazen Bluff wie ein "
    "Counterspell; der Gegner gibt seinen Zauber auf, wenn unsere beste Nichtkreatur-Karte mindestens so viel "
    "Manawert hat, sonst wirken wir sie gratis. V'Ger: Ziehen, ab zwei gegnerischen Kreaturen -1/-0. Peace in Our "
    "Time: ziehen nur, wenn man ohnehin nicht angreift, nie für den Sieg des Gegners. Engineered Explosives: "
    "Farbzahl mit dem größten Vorsprung, ab dem nächsten Zug in Main 2 opfern, wenn es noch lohnt. Dominion "
    "Infiltration: X aus dem offenen Mana, die gefährlichsten Kreaturen.",
    "Charge-Marken und Artefakte (TRK): Geordi La Forge verdoppelt Charge-Marken, Zefram Cochrane gibt Raumschiffen "
    "zwei mehr und wirkt einmal je Zug ein Artefakt von oben; Warp Core in Main 2 auf das Raumschiff, das seiner "
    "nächsten Stufe am nächsten ist; Isolinear Processor: {C} nur für Artefakt-Zauber, Loot am Ende des "
    "gegnerischen Zugs. Combadge macht beim Wirken eine Kopie, beide an verschiedene Kreaturen. Data zieht am Ende "
    "des gegnerischen Zugs mit Stun-Marken, dann eigenen Marken (bleibt mindestens 3/3). Dathon: Mission, Peace, "
    "Saga (nicht vor dem letzten Kapitel). Gwyndala: vor dem Angriff wird ein angelegter "
    "Equipment-Token bis Rundenende zur Kopie der besten anderen eigenen Ausrüstung, wenn das mehr bringt.",
    "Bibliothek, Länder, Blink (TRK): Ghost of Illyria exiliert bis zum Endsegment ein eigenes Permanent mit Wert "
    "beim Betreten (Nichtkreaturen und Kreaturen, die nicht angreifen können, zuerst); Miles O'Brien gibt die "
    "billigste solche Kreatur auf die Hand und zieht im Endsegment, wenn in diesem Zug ein Permanent auf die Hand "
    "kam. Q wirkt in Main 2 Kopien (überzähliges Land zuerst exilieren, nie die letzte bald wirkbare Karte). Will "
    "Riker legt zu Kampfbeginn zwei Länder ungetappt, im Endsegment geopfert. Janeway: ein Landdrop mehr, "
    "Explore (Karte bleibt oben, wenn bald wirkbar). Pike: Länder von oben. Genesis Device tauscht in Main 2 alle "
    "Länder, für die die Bibliothek Ersatz hat, wenn eine Farbe fehlt (dünnt die Bibliothek aus). Discover wirkt "
    "die Karte gratis. Deep Space 9 legt Permanents von oben ins Spiel. The Holodeck: einmal je Zug das teuerste "
    "bald wirkbare Permanent aus dem Friedhof.",
    "Kopien und Verdoppler (TRK): Dr. Beverly Crusher verdoppelt Lebensgewinn-Auslöser, Dr. M'Benga Marken auf "
    "eigene Kreaturen (andere mit Marken haben Hexproof). Holo-Engineer macht aus jedem eigenen Token (auch "
    "Treasure) eine 3/3-Illusion. Troubling Tribbles kopieren sich in jedem Upkeep (höchstens 20). Dominion Saboteur kommt als "
    "Kopie der stärksten Kreatur auf dem Feld (mit ihren Marken). Gray and Adira kopieren nach einem "
    "Nichtkreatur-Zauber die gefährlichste eigene Kreatur mit Haste. Replicator kopiert in Main 2 den "
    "gefährlichsten Kreatur-Token (sonst Treasure, Clue, Food). Georgiou: kein Verlieren bei 0 Leben, solange sie "
    "lebt. Lwaxana Troi: vor dem Angriff auf die eigene Kreatur mit den meisten "
    "Angriffs- und Kampfschaden-Auslösern (nur diese werden verdoppelt); sie bleibt getappt, solange das Ziel lebt.",
    "Alchemy (YFRA): „perpetually“ ändert die Karte selbst (bleibt in Friedhof und Hand). Conjure benannter Karten "
    "(Kraken Hatchling, Mind Stone, Aria of Flame) mit ihren Texten von Scryfall. Avoided Stairwurm −1/−1 je "
    "Kreaturenkarte in der Bibliothek; Zimone macht Schaden wie mit positiver Power und wird prepared, sobald Karten "
    "aus der Bibliothek in den Friedhof kommen (Mill, Surveil), Simple Subtraction wie andere −N/−0-Kampftricks, aber "
    "perpetuell; Dina wächst bei jedem Lebensgewinn; Asymmetry Sage gibt Grund-Power 3 der eigenen Kreatur, die am "
    "meisten gewinnt (angriffsbereite zuerst; Kopien lösen nicht aus); Sparks Ablaze verbilligt den nächsten "
    "Planeswalker; Paradox Kraken gibt Kraken Hatchling, egal wie er in den Friedhof kommt; Boisterous Clique "
    "exiliert wie beim Abwerfen-Lassen gewählt, der Gegner bekommt Mind Stone; Searing Soloist: rote Quellen 1 Schaden "
    "mehr (Kampf, Removal, Aria), Aria trifft immer den Gegner; Killian: Seek nach Schaden ausserhalb des Kampfs, "
    "abgeworfen im nächsten Endsegment, wenn nicht gewirkt.",
    "SOS-Paket A: Lebensverlust ist kein Schaden (120.3 gegen 119.3) – „each opponent loses N life and you gain N "
    "life“ beim Betreten und Angriff, „you gain N life“ beim Angriff; „Each player loses N life“ trifft beide. Loot "
    "mit zwei Karten (erst ziehen, dann abwerfen), Rummage beim Betreten nur mit einem entbehrlichen Land, „enters or "
    "attacks, you may draw … discard“ immer. Snooping Page zieht nach Kampfschaden und verliert 1 Leben. Rapier Wit "
    "vor dem eigenen Angriff nur gegen einen Blocker, der einen Angreifer aufhalten würde (mit Stun-Marke), sonst am "
    "Ende des gegnerischen Zugs (tappt einen Blocker für unseren Zug, ohne Stun); Rejoinder enttappt im eigenen Zug eine eigene Mana-Kreatur, wenn damit eine weitere Handkarte wirkbar wird, sonst tappt er; "
    "Procrastinate mit X = allem freien Mana, 2X Stun-Marken; Vibrant Outburst tappt nach dem Schaden die "
    "gefährlichste andere Kreatur. Essence Scatter kontert nur Kreaturzauber. Practiced Offense: nur mit Angreifer gewirkt, Double Strike für den stärksten. Seize the Spoils: Abwerfen als Zusatzkosten (601.2f), nur mit "
    "einer weiteren Handkarte.",
    "SOS-Paket B (Prepared): Kreaturen werden auch durch Auslöser prepared – Angriff (Encouraging Aviator; Emeritus "
    "of Abundance mit 8+ Ländern; Emeritus of Ideation exiliert acht Friedhofskarten, Länder und billige zuerst), "
    "Landfall, eigener Kreaturzauber (nicht die Kreatur selbst), Token kommen ins Spiel, erstes Leben im Zug, dritter "
    "Zauber im Zug, Karten verlassen den Friedhof, Beginn der ersten Main Phase (Lluwen exiliert dann die schwächste "
    "Kreaturenkarte), zweite Main Phase nach 2+ Leben, jedes Endsegment mit mehr Handkarten beim Gegner, eigenes "
    "Endsegment nach 2+ gestorbenen Kreaturen, Upkeep mit 3+ Kreaturenkarten im Friedhof (nach Surveil 1). Harmonized "
    "Trio tappt sich und zwei andere am Ende des gegnerischen Zugs. Emeritus of Truce gibt das Inkling dem Gegner, wenn "
    "er dadurch mehr Kreaturen hat und eine Kreatur, die Swords to Plowshares lohnt, sonst uns. Instant-Hälften werden "
    "als Kopie gewirkt: Removal wie Removal-Instants (Swords, Lightning Bolt), Ziehen am Ende des gegnerischen Zugs "
    "(Brainstorm, Ancestral Recall), Jump vor dem Angriff für einen sonst aufgehaltenen Angreifer. „Target player "
    "draws“: wir ziehen (auch im Goldfish); Secret Rendezvous nur mit weniger als drei anderen Handkarten (auch der Gegner zieht). Biblioplex Tomekeeper macht die eigene "
    "Kreatur mit der teuersten Zauberhälfte prepared, sonst eine gegnerische unprepared. Reanimate holt die teuerste "
    "Kreatur aus beiden Friedhöfen, die uns nicht tötet.",
    "SOS-Paket C (Leben, Infusion): Pest-Token (1/1) gewinnen beim Angriff 1 Leben. Bogwater Lumaret: 1 Leben für "
    "sich und jede weitere eigene Kreatur. Comforting Counsel zählt jeden Lebensgewinn als Wachstumsmarke, ab fünf "
    "+3/+3 für das Team; Blech legt je Lebensgewinn eine Marke auf jeden eigenen Pest, Bat, Insect, Snake und "
    "Spider. Arnyn (nur Kreaturen mit Power oder Toughness 1 oder weniger) und Cauldron of Essence: Lebensverlust "
    "beim Gegner und Leben, wenn eine eigene Kreatur stirbt. Essenceknit Scholar zieht im eigenen Endsegment, wenn in "
    "diesem Zug eine eigene Kreatur starb. Infusion (in diesem Zug Leben gewonnen): Foolish Fate 3 Lebensverlust, "
    "Poisoner's Apprentice −4/−4 auf die gefährlichste Kreatur, die daran stirbt, Old-Growth Educator zwei Marken, "
    "Efflorescence dazu Trample und Indestructible, Moseo holt im Endsegment die teuerste Kreatur bis Manawert = "
    "gewonnenes Leben, Follow the Lumarets nimmt zwei Kreaturen/Länder statt einer. Tragedy Feaster opfert ohne "
    "Lebensgewinn im Endsegment ein Token, sonst ab fünf Ländern ein entbehrliches Land, sonst die schwächste "
    "Kreatur. Stream of Life: X = alles freie Mana, wir gewinnen das Leben.",
    "SOS-Paket D (Friedhof): verlassen Karten den eigenen Friedhof, bekommt Owlin Historian +1/+1, Spirit Mascot "
    "eine Marke, Ark of Hunger (Artefakt) macht 1 Schaden und gibt 1 Leben. „If a card left your graveyard this "
    "turn“ (gezählt ab Zugbeginn): Primary Research zieht im eigenen Endsegment, Living History gibt dem stärksten "
    "Angreifer +2/+0, Wilt in the Heat kostet {2} weniger. Aus dem Friedhof: Stone Docent (Leben und Surveil 1), "
    "Summoned Dromedary (auf die Hand) nur in der eigenen Main Phase – „activate only as a sorcery“ gilt jetzt für "
    "alle Friedhofs-Fähigkeiten; Postmortem Professor exiliert den billigsten Instant/Sorcery; Killian's Confidence "
    "kommt nach Kampfschaden am Spieler mit offenem Mana auf die Hand. Rubble Rouser tappt am Ende des gegnerischen "
    "Zugs, exiliert eine Karte (Länder und billige zuerst) und macht 1 Schaden (das Mana verfällt), im eigenen Zug "
    "(Main 2) nur für Lethal. Zu Beginn des Kampfs exilieren Ascendant Dustspeaker/Startled Relic Sloth eine eigene "
    "Karte, wenn wir davon etwas haben, sonst die nützlichste des Gegners. Cauldron of Essence opfert die "
    "schwächste Kreatur (Token zuerst) für eine Kreaturenkarte mit mindestens 2 Manawert mehr. Zealous Lorecaster, "
    "Wisdom of Ages (das Modell kennt kein Handkartenlimit) und Divergent Equation (X so groß, wie Mana und Karten "
    "reichen) holen Instants/Sorceries; „Exile <Name>“ schickt den Zauber ins Exil, ohne dass er den Friedhof "
    "verlässt. Forum Necroscribe (Repartee) holt die stärkste Kreaturenkarte; Practiced Scrollsmith exiliert die "
    "teuerste Nichtkreatur-Nichtland-Karte (bis Ende des nächsten eigenen Zugs wirkbar); Ancestral Anger zählt die "
    "Exemplare, die schon im Friedhof liegen. Sundering Archaic legt am Ende des gegnerischen Zugs mit freiem Mana "
    "({2}) nutzbare Karten aus dem Friedhof des Gegners unter seine Bibliothek (Flashback, Friedhofs-Fähigkeiten; "
    "seine beste Kreaturenkarte nur, wenn er sichtbar etwas zum Reanimieren hat).",
    "SOS-Paket E (Increment, Fractals): Increment – wirken wir einen Zauber und ist das ausgegebene Mana (bei {X} mit "
    "X) größer als Power oder Toughness der Kreatur, bekommt sie eine +1/+1-Marke (nicht durch sich selbst). Pensive "
    "Professor zieht, Berta gibt ein Mana jeder Farbe, wenn Marken auf sie kommen (nur Marken aus Increment und "
    "SOS-Effekten). Fractals sind 0/0-Token mit Marken: Fractal Anomaly (X = in diesem Zug gezogene Karten, in Main 2), "
    "Oracle's Gift (X = alles freie Mana halbiert, X Marken auch auf vorhandene Fractals), Emil und Berta am Ende des "
    "gegnerischen Zugs, Fractal Tender in jedem Endsegment nach einer Marke, Ambitious Augmenter beim Tod mit seinen "
    "Marken. Scolding Administrator gibt seine Marken beim Tod weiter. Tester of the Tangential verschiebt zu "
    "Kampfbeginn seine Marken mit freiem Mana auf den stärksten Angreifer, wenn er selbst nicht angreifen kann. "
    "Matterbending Mage ist nach einem Zauber mit {X} unblockbar. Homesickness tappt zwei Kreaturen mit Stun-Marke.",
    "SOS-Paket F (Prismari): Opus ab 5 ausgegebenem Mana – Exhibition Tidecaller lässt den Gegner 3 bzw. 10 Karten "
    "millen, Molten-Core Maestro gibt {R} in Höhe seiner Power, Elemental Mascot exiliert die oberste Karte (bis Ende "
    "des nächsten eigenen Zugs spielbar). Converge: Farben = verschiedene Farben der eigenen Länder, höchstens der "
    "Manawert (Marken der Archaics, +1/+0 je Farbe des Zaubers, Marken für Kreaturzauber, X ziehen und zwei abwerfen, "
    "gegnerische Kreatur bis Manawert X exilieren, X abwerfen lassen). Mana nur für Instants/Sorceries "
    "(Hydro-Channeler, Tablet of Discovery, Abstract Paintmage, Resonating Lute je Land) zählt als Kostensenkung, für "
    "Opus aber als ausgegeben. Topiary Lecturer gibt {G} in Höhe seiner Power. Kostensenkungen: Ajani's Response gegen "
    "eine getappte Kreatur, Brush Off gegen Instants/Sorceries, Orysa ab Gesamt-Toughness 10, The Dawning Archaic je "
    "Instant/Sorcery im Friedhof. Diary of Dreams zählt Seitenmarken und zieht am Ende des gegnerischen Zugs; "
    "Resonating Lute zieht mit 7+ Handkarten; Potioner's Trove (2 Leben) und Sanar (Treasure) im eigenen Endsegment "
    "nach einem Instant/Sorcery; Rapturous Moment: 3 ziehen, 2 abwerfen, das Mana bleibt für Instants.",
    "SOS-Paket G (Kartenfluss): Flow State nimmt zwei Karten, wenn ein Instant und eine Sorcery im Friedhof liegen; "
    "Zimone's Experiment legt bis zu zwei Kreaturen/Länder (Länder zuerst, solange weniger als sechs da sind; Länder "
    "getappt aufs Feld); Paradox Surveyor nimmt ein Land oder eine Karte mit {X}; Stirring Honormancer sieht so viele "
    "Karten an, wie wir Kreaturen haben. Visionary's Dance wird aus der Hand abgeworfen (oberste zwei), solange uns "
    "noch mehr als zwei Länder zum Wirken fehlen. Geometer's Arthropod sieht nach einem X-Zauber die obersten X an. "
    "Dina's Guidance sucht eine Kreatur auf die Hand; Planar Engineering opfert die zwei entbehrlichsten Länder für "
    "vier Basic Lands (nur mit zwei Ländern und vier Basic Lands in der Bibliothek). Embrace the Paradox legt danach "
    "ein Land aus der Hand; Mind into Matter (X = alles freie Mana) legt das teuerste Permanent bis Manawert X; "
    "Mathemagics zieht 2^X (nie die ganze Bibliothek); Colossus of the Blood Age wirft beim Tod überzählige Länder ab. "
    "Tablet of Discovery und Ark of Hunger (einmal je Zug in Main 1): die oberste Karte ist in diesem Zug spielbar. "
    "Bind to Life holt die teuerste Kreatur der sieben gemillten Karten; Mind Roots nimmt ein abgeworfenes Land.",
    "SOS-Paket H (Interaktion): Matterbending Mage schickt beim Betreten die gefährlichste gegnerische Kreatur auf "
    "die Hand, Run Behind legt sie in die Bibliothek (oben, wenn der Besitzer sie bald wieder wirken kann), "
    "Shattered Acolyte opfert sich gegen ein Artefakt oder eine Verzauberung (für {1}). Withering Curse gibt allen "
    "Kreaturen −2/−2, mit Lebensgewinn zerstört es alle. Vicious Rivalry wählt das X mit dem größten Vorteil "
    "(Manawert gegnerischer minus eigener Kreaturen minus X/2) und nur, wenn er größer als 2 ist. Ennis exiliert "
    "beim Betreten die eigene Kreatur mit dem wertvollsten Betreten bis zum nächsten Endsegment und bekommt dann "
    "eine Marke; Conciliator's Duelist (Repartee) exiliert im eigenen Zug den Blocker, der einen Angreifer "
    "aufhalten würde. Professor Dellian Fel: 0 zieht und verliert 1 Leben, −3 zerstört die gefährlichste Kreatur, "
    "−6 Emblem (Lebensgewinn → der Gegner verliert so viel). Ral Zarek: −1 nur der Gegner wirft ab, −2 holt die "
    "teuerste Kreatur bis Manawert 3, −7 fünf Münzen, der Gegner setzt so viele Züge aus. Rabid Attack: +1/+0 als "
    "Kampftrick, stirbt eine der Kreaturen, ziehen. Slumbering Trudge mit X bis 3. Molten Note: Schaden X+2 an die "
    "gefährlichste Kreatur, die daran stirbt. Steal the Show: überzählige Länder neu ziehen und Schaden in Höhe der "
    "Instants/Sorceries im Friedhof. Rocket Volley zerstört ein Nichtstandardland des Gegners (nur dann gewirkt).",
    "SOS-Paket I (Kopieren): Kopien lösen vor dem Original auf und wählen eigene Ziele. Lumaret's Favor kopiert sich "
    "mit Lebensgewinn, Social Snub (jeder opfert seine schwächste Kreatur; nur, wenn unsere nicht mehr wert ist) kopiert "
    "sich, wenn der Gegner mindestens zwei und nicht weniger Kreaturen hat als wir; Striking Palette kopiert den "
    "nächsten Instant/Sorcery des Zugs. Bei lohnenden Zaubern (Removal, Ziehen, Token, Schaden, Rückholen, Suchen) "
    "opfert Mica einen Treasure, Aziza tappt außerhalb des eigenen Zugs drei Kreaturen, Choreographed Sparks kommt mit "
    "offenem Mana aus der Hand; im eigenen Zug kopiert Sparks auch eine Kreatur ab Power 3 (Token mit Haste, im "
    "Endsegment geopfert). Flashback (die Karte) wirkt den lohnendsten Instant/Sorcery aus dem Friedhof (Sorceries "
    "nur in der eigenen Main Phase, danach Exil); The Dawning Archaic wirkt beim Angriff einen kostenlos; Group Project "
    "kommt in Main 2 per Flashback durch drei ungetappte Kreaturen. Nita opfert ein Token für einen lohnenden Zauber "
    "aus dem Friedhof des Gegners, danach eine Marke auf jede eigene Kreatur. Applied Geometry und Echocasting "
    "Symposium kopieren die stärkste eigene Kreatur (Applied Geometry als 0/0 mit sechs Marken).",
    "SOS-Paket J (schwerste Einzelkarten): Paradigm – die Lesson geht nach dem ersten Auflösen ins Exil, danach "
    "wird in jeder ersten Main Phase eine Kopie kostenlos gewirkt, wenn sie etwas bringt (Ziel im Friedhof, eigene "
    "Kreatur, genug Leben, Bibliothek). Improvisation Capstone wirkt die Zauber der exilierten Karten kostenlos. "
    "Prismari: Storm (eine Kopie je vorher in diesem Zug gewirktem Zauber); Quandrix: Cascade für sich und für "
    "Instants/Sorceries (keine Kaskade aus einer Kaskade); Silverquill: Casualty 1 mit einem Token oder einer "
    "Kreatur bis Manawert 2 bei lohnenden Zaubern; Witherbloom: Affinity für Kreaturen, auch für "
    "Instants/Sorceries. Zaffai wirkt einmal je eigenem Zug in Main 1 den teuersten lohnenden Instant/Sorcery "
    "gratis. Fix What's Broken wählt das X mit den meisten zurückgeholten Karten (mindestens 4 wert); Moment of "
    "Reckoning zerstört zuerst die gefährlichsten Kreaturen, die übrigen Modi holen Permanents zurück; Pox Plague "
    "nur mit mindestens zwei Kreaturen Rückstand (geopfert werden zuerst überzählige Länder ab fünf, dann die "
    "schwächsten Kreaturen). Page, Loose Leaf wirft am Ende des gegnerischen Zugs eine zweite Page ab. Fractalize "
    "als Kampftrick: gegnerische Kreatur mit X = 0 zu 1/1 oder eigene mit allem freien Mana zu (X+1)/(X+1). "
    "Seething Song (Ritual als Kopie von Blazing Firesinger) nur in der eigenen Main Phase, wenn das Mana mehr "
    "wirkbar macht.",
    "Face Yourself (FRA): Token-Kopien aller Kreaturen des Spielers mit den stärkeren Kreaturen (eigene legendäre "
    "nicht), mit Haste und Betreten-Effekten; gewirkt nur für Lethal oder mit eigenem Planeswalker (auch Jace-Token), "
    "sonst werden die Kopien zu Beginn des Endsegments geopfert. Hit It! erkennt auch den neuen Wortlaut „look at the "
    "top five“.",
    "Stardates (SDS, Bonusblatt in TRK-Boostern): Sheoldred, the Apocalypse gibt bzw. kostet je gezogene Karte 2 "
    "Leben (jedes Ziehen, auch der Draw Step). Torbran: rote Quellen machen dem Gegner und seinen Permanents 2 "
    "Schaden mehr (Kampfschaden, Removal-Schaden, Schaden beim Wirken; eigene Kreaturen bei Massenschaden nicht). "
    "Rishkar: eigene Kreaturen mit irgendeiner Marke haben {T}: {G}. Bristly Bill: Landfall-Marke auf die eigene "
    "Kreatur wie bei Syndicate Liquidators, Verdoppeln als Fähigkeit nach den Regeln für Marken. Mikaeus: {T}, "
    "eine Marke entfernen: Marke auf jede andere eigene Kreatur. Ertai Resurrected: Flash-Kreatur mit Zerstören "
    "beim Betreten (das Ziel wie bei Removal, sein Kontrolleur zieht) oder als Counterspell nach den "
    "Counter-Regeln (Ertai kommt ins Spiel, der Zaubernde zieht; dann kein Zerstören). Decree of Pain zieht je "
    "zerstörte Kreatur; Cycling ({3}{B}{B}, −2/−2 für alle) mit offenem Mana am Ende des gegnerischen Zugs, wenn "
    "es mindestens zwei gegnerische Kreaturen tötet und mehr Manawert beim Gegner als bei uns. Mogis: im Upkeep "
    "des Gegners 2 Schaden (mit Torbran 4); der Gegner opfert seine schwächste Kreatur nur, wenn der Schaden "
    "tödlich wäre. Ab Devotion 7 zu Schwarz und Rot ist Mogis eine 7/5-Kreatur (geprüft zu Zugbeginn und vor dem "
    "Kampf). Jhoira: historic = legendär, Artefakt oder Saga (700.6).",
    "SDS-Länder: Minamo enttappt am Ende des eigenen Zugs eine getappte eigene legendäre Kreatur als Blocker ({U} "
    "und Minamos Tap, nur wenn der Gegner Kreaturen hat; die mit der höchsten Toughness). Shizo gibt vor dem "
    "Angriff der stärksten eigenen legendären Kreatur Fear (702.36), wenn sie sonst geblockt werden könnte, aber "
    "keine schwarze oder Artefaktkreatur blocken kann. Phyrexian Tower liefert frei nur {C}; für {B}{B} opfert er "
    "nur einen kleinen Kreatur-Token (Stärke höchstens 1), wenn das in der Main Phase mehr ermöglicht. Talon Gates "
    "liefert frei nur {C}; der Filter ({1}, {T}: eine Farbe) wird wie Treasure nur genutzt, wenn er mehr "
    "ermöglicht (auch im Goldfish). Beim Betreten phast die gefährlichste gegnerische Kreatur aus (bis zum "
    "nächsten Untap ihres Kontrolleurs, 702.26a); mit 4 offenem Mana kommt Gates am Ende des gegnerischen Zugs aus "
    "der Hand aufs Feld (kein Landdrop), die Kreatur fehlt dann in unserem ganzen Zug.",
    "SDS-Fähigkeiten: Kenrith gibt für {R} allen Kreaturen Trample und Haste, wenn dadurch vor dem Angriff mehr "
    "Schaden durchkommt (z. B. eine neue Kreatur angreifen kann) oder im Kampf ein Angreifer mehr Schaden macht; "
    "Ziehen ({3}{U}), 5 Leben ({2}{W}) und Reanimieren ({4}{B}, nur eigene Kreaturenkarten – eine fremde käme unter "
    "die Kontrolle ihres Besitzers) mit offenem Mana am Ende des gegnerischen Zugs, Reanimieren zuerst. Loot holt "
    "am Ende des gegnerischen Zugs aus den obersten sechs Karten die teuerste Kreatur mit Manawert höchstens Länder "
    "aufs Feld, der Rest kommt zufällig unter die Bibliothek. Captain Sisay sucht am Ende des gegnerischen Zugs die "
    "teuerste legendäre Karte, die bald bezahlbar ist; Sisay, Weatherlight Captain hat +1/+1 je Farbe unter den "
    "anderen eigenen legendären Permanents und holt für {W}{U}{B}{R}{G} ein legendäres Permanent mit Manawert unter "
    "ihrer Power aufs Feld. Drivnod: Tod-Auslöser eigener Permanents lösen zweimal aus (auch wenn Drivnod im selben "
    "Moment stirbt, 603.10a); die Indestructible-Marke kauft er, sobald drei Kreaturenkarten im Friedhof liegen "
    "(die schwächsten), {B/P} mit freiem {B}, sonst mit 2 Leben, solange mindestens 10 Leben bleiben. Prosper "
    "exiliert im eigenen Endsegment die oberste Karte, sie ist bis zum Ende des nächsten eigenen Zugs spielbar; "
    "jede aus dem Exil gespielte Karte bringt ein Treasure. Stella Lee: beim zweiten Zauber im Zug ebenso die "
    "oberste Karte ins Exil; ab dem dritten Zauber kopiert sie mit {T} einen lohnenden Instant oder Sorcery.",
    "SDS Paket E: Riku gibt bei jedem eigenen modalen Zauber so viele Modi wie der Zauber gewählte: zuerst einen "
    "1/1-Bird mit Flying, dann eine Marke und Trample für Riku, dann die oberste Karte ins Exil (bis zum Ende des "
    "nächsten eigenen Zugs spielbar). Isshin: die modellierten Angriffs-Auslöser eigener Permanents lösen zweimal "
    "aus (Pumps, Tappen, Gesamtstärke, Discover, Schaden beim Angriff, Empower). Flare of Fortitude wird wie The "
    "Needs of the Many gegen einen tödlichen Angriff und gegen Massenremoval mit mindestens zwei Opfern gewirkt; "
    "ohne Mana opfert sie die schwächste eigene weiße Nicht-Token-Kreatur (alternative Kosten, 118.9). Empress "
    "Galina übernimmt sobald möglich (eigene Main Phase vor dem Angriff, Ende des gegnerischen Zugs) die "
    "gefährlichste legendäre Kreatur des Gegners ohne Hexproof, die bei uns erst im nächsten Zug angreifen darf. "
    "Thada Adel: Islandwalk (702.14); trifft sie den Spieler, kommt das teuerste bezahlbare Artefakt aus seiner "
    "Bibliothek ins Exil und wird in Main 2 gewirkt, wenn das Mana reicht. Bruvac: Gegner millen doppelt so viele "
    "Karten.",
    "SOS-Länder: Die Tri-Länder surveilen am Ende des gegnerischen Zugs, wenn das übrige Mana die Kosten "
    "({2}{X}{Y}) zahlt und das Land noch ungetappt ist. Skycoach Waypoint macht in Main 2 wie die Hexhaven Dueling "
    "Arena eine Kreatur mit Zauberhälfte prepared ({3}). Terramorphic Expanse wird sofort geopfert und holt das "
    "Basic Land der Farbe, die der Hand am meisten fehlt, getappt. Great Hall of the Biblioplex liefert frei nur "
    "{C}; für 1 Leben jede Farbe, wenn dadurch mehr Instants oder Sorceries wirkbar sind. Bewusst nicht modelliert: "
    "die Kreatur-Fähigkeit der Great Hall und Petrified Hamlet. Kirk, Commanding Officer zahlt für sein Opfern "
    "jetzt ebenfalls die {2}.",
    "Noch nicht im Kampf: weitere Auslöser und Fähigkeiten (siehe Modell-Abdeckung). Solche Karten werden gewirkt, "
    "wirken aber nur mit den schon modellierten Effekten.",
]

CSS = """
.proto td{vertical-align:top;font-size:12.5px;padding:5px 6px}
.proto th{white-space:normal;vertical-align:bottom;padding:5px 6px}
.proto tr.p-Wir td:first-child,.proto tr.p-Wir td:nth-child(2){border-left:3px solid var(--play)}
.proto tr.p-Gegner td:first-child,.proto tr.p-Gegner td:nth-child(2){border-left:3px solid var(--draw)}
.proto .dead{color:var(--bad);font-weight:600}
.proto .small{font-size:12px;color:var(--muted)}
.gfilter{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:8px;font-size:13px}
.gfilter select{font:inherit;padding:3px 8px;border-radius:8px;border:1px solid var(--line);background:var(--panel);color:var(--text)}
.glist{max-height:340px;overflow:auto}
.glist tr.game{cursor:pointer}
.glist tr.game:hover td{background:var(--chip)}
.glist tr.game.sel td{background:var(--chip);font-weight:600}
.res-win{color:var(--good);font-weight:600}.res-loss{color:var(--bad);font-weight:600}
.mull{color:var(--bad);font-weight:700}
.hands{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px;margin:8px 0 12px}
.kpi .v .vs{font-size:14px;color:var(--muted);font-weight:600;margin:0 4px}
.kpi .v small{font-size:12px;color:var(--muted);font-weight:600;margin-right:2px}
"""


def _avg(xs):
    return f"{sum(xs) / len(xs):.1f}" if xs else "–"


def _fastest(results, key):
    """(Spiel, Modus) mit der kleinsten Runde ueber beide Modi oder (None, None)."""
    best = None
    for mode in MODES:
        g = results[mode][key]
        if g and (best is None or g["round"] < best[0]["round"]):
            best = (g, mode)
    return best or (None, None)


def _attacks_html(attacks):
    out = []
    for at in attacks:
        att = esc(at["attacker"]) + (' <span class="dead">†</span>' if at["attacker_dies"] else "")
        if at.get("jace"):
            att += t(" (auf Jace)")
        if at.get("walker"):
            att += t(" (auf {w})", w=esc(at["walker"]))
        if not at["blockers"]:
            out.append(f"{att} → " + t("ungeblockt"))
        else:
            bl = ", ".join(esc(b) + (' <span class="dead">†</span>' if d else "")
                           for b, d in zip(at["blockers"], at["blockers_die"]))
            out.append(f"{att} ✕ {bl}")
    return "<br>".join(out) or "–"


def _title(title):
    """Titel eines Protokolls in der Sprache (auch "Spiel N: Ergebnis" aus dem Kampf-Server)."""
    if is_en():
        m = re.match(r"Spiel (\d+): (.*)$", title)
        if m:
            return t("Spiel {n}: {label}", n=m.group(1), label=t(m.group(2)))
    return t(title)


def _protocol(game, mode, title):
    """Zugprotokoll eines Spiels."""
    hands = "".join(
        f'<div class="panel"><b>{t("Starthand {who}", who=esc(t(who)))}</b>'
        f'{" <span class=small>(" + t("{n} Mulligan", n=game["mulligans"][who]) + ")</span>" if game["mulligans"][who] else ""}'
        f'<div class="small" style="margin-top:4px">{esc(", ".join(game["opening"][who]))}</div></div>'
        for who in ("Wir", "Gegner"))
    rows = []
    for e in game["log"]:
        life = e.get("life") or {}
        board = e.get("board") or {}
        dmg = str(e["damage"]) + (" + " + t("{n} direkt", n=e["face"]) if e["face"] else "")
        cls = f'p-{e["player"]}'
        cells = [f'<td>{e["round"]}</td>', f'<td class="l"><b>{esc(t(e["player"]))}</b></td>',
                 f'<td class="l">{esc(e["drew"] or "–")}</td>', f'<td class="l">{esc(e["land"] or "–")}</td>',
                 f'<td class="l">{esc(", ".join(e["main1"]) or "–")}</td>',
                 f'<td class="l">{_attacks_html(e["attacks"])}</td>',
                 f'<td class="l">{esc(", ".join(e["main2"]) or "–")}</td>',
                 f'<td class="l small">{"<br>".join(esc(x) for x in e.get("events", [])) or "–"}</td>',
                 f'<td>{dmg}</td>',
                 f'<td>{life.get("Wir", "–")} / {life.get("Gegner", "–")}</td>',
                 f'<td class="l small">{esc(t("Wir"))}: {esc(", ".join(board.get("Wir", [])) or "–")}<br>'
                 f'{esc(t("Gegner"))}: {esc(", ".join(board.get("Gegner", [])) or "–")}'
                 + (f'<br><b>{esc(e["note"])}</b>' if e.get("note") else "") + '</td>']
        rows.append(f'<tr class="{cls}">' + "".join(cells) + "</tr>")
    head = "".join(f'<th class="{"l" if i in (1, 2, 3, 4, 5, 6, 7, 10) else ""}">{h}</th>' for i, h in enumerate(
        [t(x) for x in ("Runde", "Spieler", "Zieht", "Land", "Main 1", "Kampf († = stirbt)", "Main 2",
                        "Removal, Instants, Flash", "Schaden", "Leben Wir / Gegner", "Feld danach")]))
    return (f'<div class="note" style="margin:0 0 6px"><b>{esc(_title(title))}</b> '
            + t("in Runde {n}", n=game["round"]) + f' ({esc(mode)})</div><div class="hands">{hands}</div>'
            f'<div class="panel"><div class="tw"><table class="proto"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div></div>')


SWITCH_JS = """<script>
document.documentElement.classList.add('js');
document.querySelectorAll('.gsw button').forEach(function(b){  // Farben wie im Drafthelper
  var t=b.textContent.trim().toLowerCase();
  if(t==='splash')b.classList.add('v-splash');else if(t==='nosplash')b.classList.add('v-nosplash');});
function showGroup(g){
  document.querySelectorAll('[data-g]').forEach(function(e){e.classList.toggle('on',e.getAttribute('data-g')===g)});
}
document.querySelectorAll('.gsw button').forEach(function(b){b.addEventListener('click',function(){
  var g=b.getAttribute('data-g'),sec=b.getAttribute('data-sec');
  var top=b.closest('section').getBoundingClientRect().top;
  showGroup(g);
  var target=document.getElementById(g==='0'?sec:sec+'-'+g);
  if(target)window.scrollTo({top:window.scrollY+target.getBoundingClientRect().top-top,behavior:'instant'});});});
</script>"""


MULL_WARN = 0.05  # Hinweis, wenn mehr als 5 % der Spiele durch Mulligan-Aufgabe verloren gehen

SPECIALS = [  # (Schluessel, Abschnitt, Titel, Auswahl ueber beide Modi)
    ("fastest_win", "sieg", "Schnellster Sieg", lambda g: g["round"]),
    ("fastest_loss", "niederlage", "Schnellste Niederlage", lambda g: g["round"]),
    ("closest_win", "knapp-sieg", "Knappster Sieg", lambda g: (_end_life(g, "Wir"), g["round"])),
    ("closest_loss", "knapp-niederlage", "Knappste Niederlage", lambda g: (_end_life(g, "Gegner"), -g["round"])),
    ("comeback_win", "gedreht-sieg", "Gedrehter Sieg", lambda g: (-_max_gap(g, "Wir"), g["round"])),
    ("comeback_loss", "gedreht-niederlage", "Gedrehte Niederlage", lambda g: (-_max_gap(g, "Gegner"), g["round"])),
    ("longest_game", "laengstes", "Längstes Spiel", lambda g: (-g["round"], -len(g["log"]))),
]
SPECIAL_NOTE = {
    "closest_win": "Sieg mit den wenigsten eigenen Lebenspunkten am Ende",
    "closest_loss": "Niederlage, bei der der Gegner am Ende die wenigsten Lebenspunkte hatte",
    "comeback_win": "Sieg nach dem größten Rückstand an Lebenspunkten",
    "comeback_loss": "Niederlage nach dem größten Vorsprung an Lebenspunkten",
    "longest_game": "Spiel mit den meisten Runden – egal, ob Sieg, Niederlage oder Unentschieden an der Rundengrenze",
}
RESULT_LABEL = {"a": "Sieg", "b": "Niederlage", None: "Unentschieden"}
MODE_KEY = {"On the Play": "play", "On the Draw": "draw"}

GAMES_JS = """<script>
(function(){
  var served=location.protocol.indexOf('http')===0;
  document.querySelectorAll('.gamesbox').forEach(function(box){
    var view=box.querySelector('.gameview');
    function filter(){
      var m=box.querySelector('.fmode').value,r=box.querySelector('.fres').value;
      box.querySelectorAll('tr.game').forEach(function(tr){
        var ok=(m===''||tr.getAttribute('data-m')===m)&&(r===''||tr.getAttribute('data-r')===r);
        tr.style.display=ok?'':'none'});
    }
    box.querySelector('.fmode').addEventListener('change',filter);
    box.querySelector('.fres').addEventListener('change',filter);
    box.querySelectorAll('tr.game').forEach(function(tr){tr.addEventListener('click',function(){
      box.querySelectorAll('tr.game.sel').forEach(function(x){x.classList.remove('sel')});tr.classList.add('sel');
      if(!served){view.innerHTML='<p class="muted">Das Protokoll einzelner Spiele gibt es nur, solange draftgott läuft '+
        '(Drafthelper oder Analyse). Die besonderen Spiele stehen oben.</p>';return}
      view.innerHTML='<p class="muted">Lade Protokoll …</p>';
      fetch('game?d='+tr.getAttribute('data-d')+'&e='+tr.getAttribute('data-e')+'&m='+tr.getAttribute('data-m')+
        '&n='+tr.getAttribute('data-n')).then(function(r){return r.text()}).then(function(h){view.innerHTML=h;
        view.scrollIntoView({block:'nearest'})}).catch(function(){view.innerHTML='<p class="muted">Fehler beim Laden.</p>'});
    })});
  });
})();
</script>"""


GAMES_JS_EN = {  # woertliche Ersetzungen fuer GAMES_JS (nur die sichtbaren Texte)
    "Das Protokoll einzelner Spiele gibt es nur, solange draftgott läuft ":
        "The log of individual games is only available while draftgott is running ",
    "(Drafthelper oder Analyse). Die besonderen Spiele stehen oben.":
        "(Draft Helper or analysis). The special games are shown above.",
    "Lade Protokoll …": "Loading log …",
    "Fehler beim Laden.": "Error while loading.",
}


def protocol_html(game, mode, title):
    """Protokoll eines einzelnen Spiels (fuer die Spieleliste auf Abruf)."""
    return _protocol(game, mode, title)


def _pct(n, d):
    return f"{n / d:.0%}" if d else "–"


def _kpi_tiles(decks):
    """Kacheln: Siegquote je Gegner (und Variante), Play und Draw."""
    multi = len(decks) > 1
    tiles = []
    for dd in decks:
        for b in dd.get("battles") or []:
            vals = []
            for mode in MODES:
                r = b["results"][mode]
                vals.append(f'<small>{"Play" if mode == MODES[0] else "Draw"}</small>{r["wins"] / (r["games"] or 1):.0%}')
            head = (f'{esc(dd["name"])} · ' if multi else "") + t("gegen {e}", e=esc(b["enemy"]))
            tiles.append(f'<div class="panel kpi"><div class="l">{head}</div>'
                         f'<div class="v">{vals[0]}<span class="vs">/</span>{vals[1]}</div>'
                         f'<div class="s">{t("Siege On the Play / On the Draw")}</div></div>')
    return f'<div class="grid g4" style="margin-bottom:14px">{"".join(tiles)}</div>' if tiles else ""


def _overview(decks):
    rows, warnings = [], []
    draws = any(b["results"][m]["draws"] for dd in decks for b in dd.get("battles") or [] for m in MODES)
    for dd in decks:
        for b in dd.get("battles") or []:
            for mode in MODES:
                r = b["results"][mode]
                n = r["games"] or 1
                played = n - r["mull_losses"]
                mull = (f'<td class="bad">{r["mull_losses"]} ({_pct(r["mull_losses"], n)})</td>'
                        if r["mull_losses"] else '<td class="muted">0</td>')
                rows.append([f'<td class="l"><b>{esc(dd["name"])}</b></td>', f'<td class="l">{esc(b["enemy"])}</td>',
                             h_mode(mode), h_bar_cell(r["wins"] / n, f'{r["wins"] / n:.0%}', LABEL_CLASS.get(mode, "")),
                             f'<td>{r["losses"] / n:.0%}</td>', mull]
                            + ([f'<td>{r["draws"] / n:.0%}</td>'] if draws else [])
                            + [f'<td>{_pct(r["wins"], played)}</td>',
                               f'<td>{_avg(r["win_rounds"])}</td>', f'<td>{_avg(r["loss_rounds"])}</td>'])
                if r["mull_losses"] / n > MULL_WARN:
                    warnings.append(f'{esc(dd["name"])} ({esc(mode)}): ' + t(
                        "{a} von {n} Spielen ({p}) geben wir schon beim Mulligan auf",
                        a=r["mull_losses"], n=n, p=f'{r["mull_losses"] / n:.0%}'))
    games = next((b["results"][MODES[0]]["games"] for dd in decks for b in dd.get("battles") or []), 0)
    warn = ('<div class="warnbox"><b>' + t("Mulligan-Aufgaben:") + '</b> ' + "; ".join(warnings) + '. '
            + t("Die Hand fiel dabei unter die Mindestzahl an Karten (<code>--min-handkarten</code>).")
            + '</div>') if warnings else ""
    heads = [t(x) for x in (["Deck", "Gegner", "", "Siege", "Niederlagen", "davon durch Mulligan"]
                            + (["Unentschieden"] if draws else [])
                            + ["Siege ohne Mulligan-Aufgaben", "Ø Runde Sieg", "Ø Runde Niederlage"])]
    return (_kpi_tiles(decks) + warn + '<div class="panel">' + h_table(heads, rows, extra='class="wrap"',
                                                                        left=(0, 1, 2))
        + '<div class="note">' + t(
            "{games} Spiele je Deck und Modus. Runde = Zahl der eigenen Züge. „davon durch Mulligan“: "
            "Niederlagen, weil unsere Hand unter die Mindestzahl fiel (der Gegner gibt nie auf). „Siege ohne "
            "Mulligan-Aufgaben“: Siege unter den Spielen, die wirklich gespielt wurden. Mulligan-Aufgaben zählen nicht "
            "bei Runden, Kennzahlen und besonderen Spielen.", games=games) + '</div></div>')


def _verlauf(b):
    res = b["results"]
    rounds = max([max(r["win_by_round"], default=0) for r in res.values()] + [6])
    xs = list(range(1, rounds + 1))
    cum = {}
    for mode in MODES:
        r = res[mode]
        total, acc, vals = r["games"] or 1, 0, []
        for x in xs:
            acc += r["win_by_round"].get(x, 0)
            vals.append(acc / total)
        cum[mode] = vals
    charts = [f'<div class="panel"><b>{t("Siege bis Runde N")}</b> <span class="muted">({t("Anteil aller Spiele")})</span>'
              f'{svg_lines(xs, cum)}</div>']
    for mode in MODES:
        curve = res[mode]["life_curve"]
        n = len(curve["Wir"])
        if not n:
            charts.append(f'<div class="panel"><b>{t("Lebenspunkte {m}", m=esc(mode))}</b><p class="muted">{t("keine Spiele")}</p></div>')
            continue
        top = max(20, max(curve["Wir"] + curve["Gegner"]))
        charts.append(f'<div class="panel"><b>{t("Lebenspunkte je Runde – {m}", m=esc(mode))}</b> '
                      f'<span class="muted">({t("Ø über alle gespielten Spiele, nach Spielende der letzte Stand")})</span>'
                      + svg_lines(list(range(1, n + 1)), {t(k): v for k, v in curve.items()}, ymax=top,
                                  fmt=lambda v: f"{v:.0f}", classes={t("Wir"): "play", t("Gegner"): "draw"})
                      + f'<div class="legend"><span><span class="dot play"></span>{t("Wir")}</span>'
                        f'<span><span class="dot draw"></span>{t("Gegner")}</span></div></div>')
    rows = []
    for mode in MODES:
        r = res[mode]
        rows.append([h_mode(mode), f'<td>{_avg(r["end_life_win"])}</td>', f'<td>{_avg(r["end_life_loss"])}</td>',
                     f'<td>{r["combat_damage"]["Wir"]:.1f} / {r["combat_damage"]["Gegner"]:.1f}</td>',
                     f'<td>{r["direct_damage"]["Wir"]:.1f} / {r["direct_damage"]["Gegner"]:.1f}</td>',
                     f'<td>{r["deaths"]["Wir"]:.1f} / {r["deaths"]["Gegner"]:.1f}</td>'])
    table = ('<div class="panel"><b>' + t("Kennzahlen je Spiel") + '</b>' + h_table(
        [t(x) for x in ("", "Ø Leben am Ende (Sieg, unsere)", "Ø Leben am Ende (Niederlage, Gegner)",
                        "Ø Kampfschaden Wir / Gegner", "Ø direkter Schaden Wir / Gegner",
                        "Ø gestorbene Kreaturen Wir / Gegner")], rows)
             + '<div class="note">' + t("Direkter Schaden: Burn, Landfall, „any target“ an den Gegner. Ohne Spiele, die "
                                        "durch Mulligan entschieden wurden.") + '</div></div>')
    return f'<div class="grid g2">{"".join(charts)}</div>{table}'


def _games_list(d_idx, e_idx, b):
    rows = []
    for mode in MODES:
        for g in b["results"][mode]["games_list"]:
            if g["mulligan_loss"]:
                res, cls, rkey = t("Aufgabe (Mulligan)"), "mull", "mull"
            elif g["winner"] == "a":
                res, cls, rkey = t("Sieg"), "res-win", "win"
            elif g["winner"] == "b":
                res, cls, rkey = t("Niederlage"), "res-loss", "loss"
            else:
                res, cls, rkey = t("Unentschieden"), "muted", "draw"
            mull = f'{g["mulligans"]["Wir"]} / {g["mulligans"]["Gegner"]}'
            rows.append(f'<tr class="game" data-d="{d_idx}" data-e="{e_idx}" data-m="{MODE_KEY[mode]}" '
                        f'data-n="{g["n"]}" data-r="{rkey}"><td>{g["n"] + 1}</td>{h_mode(mode)}'
                        f'<td class="l {cls}">{res}</td><td>{g["round"] or "–"}</td>'
                        f'<td>{g["life"]["Wir"]} / {g["life"]["Gegner"]}</td><td>{mull}</td></tr>')
    head = "".join(f'<th class="{"l" if i == 2 else ""}">{h}</th>' for i, h in enumerate(
        [t(x) for x in ("Nr.", "Modus", "Ergebnis", "Runde", "Leben Wir / Gegner", "Mulligans Wir / Gegner")]))
    filters = ('<div class="gfilter">' + t("Modus") + ' <select class="fmode"><option value="">' + t("alle") + '</option>'
               '<option value="play">On the Play</option><option value="draw">On the Draw</option></select>'
               + t("Ergebnis") + ' <select class="fres"><option value="">' + t("alle") + '</option><option value="win">'
               + t("Siege") + '</option><option value="loss">' + t("Niederlagen") + '</option><option value="mull">'
               + t("Aufgabe (Mulligan)") + '</option><option value="draw">' + t("Unentschieden") + '</option></select>'
               '<span class="muted">' + t("Klick auf ein Spiel zeigt sein Protokoll (solange draftgott läuft).")
               + '</span></div>')
    return (f'<div class="panel gamesbox">{filters}<div class="glist tw"><table><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div><div class="gameview" id="gameview"></div></div>')


def _nav_links(items):
    """Links der Seitenleiste; Abschnitte je Gegner in einer einklappbaren Gruppe."""
    out, groups = [], {}
    for item in items:
        sid, label = item[0], item[1]
        enemy = item[2] if len(item) > 2 else None
        if enemy is None:
            out.append(f'<a href="#{sid}">{esc(label)}</a>')
        else:
            if enemy not in groups:
                groups[enemy] = []
                out.append(enemy)
            groups[enemy].append(f'<a href="#{sid}">{esc(label)}</a>')
    return "".join(x if x.startswith("<a") else
                   f'<details open><summary>{t("gegen {e}", e=esc(x))}</summary>{"".join(groups[x])}</details>' for x in out)


def _side_kpis(decks):
    """Siegquote je Gegner (Play / Draw) fuer die Seitenleiste; bei mehreren Varianten je Variante umschaltbar."""
    blocks = []
    for i, dd in enumerate(decks):
        rows = []
        for b in dd.get("battles") or []:
            cells = [f'<td class="l">{esc(b["enemy"])}</td>']
            for mode in MODES:
                r = b["results"][mode]
                cells.append(f'<td>{r["wins"] / (r["games"] or 1):.0%}</td>')
            rows.append(cells)
        table = h_table([t("Gegner"), "Play", "Draw"], rows) if rows else '<p class="muted">–</p>'
        if len(decks) > 1:
            blocks.append(f'<div class="sidekpi grpkpi{" on" if i == 0 else ""}" data-g="{i}">'
                          f'<div class="kvar">{esc(dd["name"])}</div>{table}</div>')
        else:
            blocks.append(f'<div class="sidekpi">{table}</div>')
    return "".join(blocks)


def render_battle_html(decks, args):
    enemies = []
    for dd in decks:
        for b in dd.get("battles") or []:
            if b["enemy"] not in enemies:
                enemies.append(b["enemy"])
    title = t("Kampf gegen {e}", e=", ".join(enemies))
    multi = len(decks) > 1
    names = [d["name"] for d in decks]
    games = next((b["results"][MODES[0]]["games"] for dd in decks for b in dd.get("battles") or []), 0)
    sections = [h_section("uebersicht", t("Übersicht"), t("Wie oft gewinnen wir?"), _overview(decks))]
    nav = [("uebersicht", t("Übersicht"))]

    groups, navs = [], []
    for i, dd in enumerate(decks):
        suffix = "" if i == 0 else f"-{i}"
        secs, nv = [], []

        def add(base, heading, body, hint="", short=None, enemy=None):
            html = h_section(base + suffix, heading, hint, body)
            if multi:
                buttons = "".join(f'<button type="button" data-g="{k}" data-sec="{base}" '
                                  f'class="{"on" if k == i else ""}">{esc(n)}</button>' for k, n in enumerate(names))
                html = html.replace("</h2>", f'<span class="gsw">{buttons}</span></h2>', 1)
            secs.append(html)
            nv.append((base + suffix, short or heading, enemy))

        for e_idx, b in enumerate(dd.get("battles") or []):
            tag = "" if e_idx == 0 else str(e_idx)
            vs = " " + t("gegen {e}", e=b["enemy"]) if len(enemies) > 1 else ""
            add("verlauf" + tag, t("Verlauf und Kennzahlen") + vs, _verlauf(b), short=t("Verlauf und Kennzahlen"),
                enemy=b["enemy"])
            for key, sid, label, order in SPECIALS:
                cands = [(b["results"][m][key], m) for m in MODES if b["results"][m].get(key)]
                if cands:
                    game, mode = min(cands, key=lambda gm: order(gm[0]))
                    label = t(label)
                    head = f"{label} ({t(RESULT_LABEL[game['winner']])})" if key == "longest_game" else label
                    body = _protocol(game, mode, head)
                else:
                    what = t("kein Spiel" if key == "longest_game" else "kein Sieg" if "win" in key
                             else "keine Niederlage")
                    body = ('<div class="panel"><p class="muted">'
                            + t("In keinem Spiel gegen {e} ({what}).", e=esc(b["enemy"]), what=what) + '</p></div>')
                add(sid + tag, label + vs, body, t(SPECIAL_NOTE[key]) if key in SPECIAL_NOTE else "", short=label,
                    enemy=b["enemy"])
            add("spiele" + tag, t("Alle Spiele") + vs, _games_list(i, e_idx, b), short=t("Alle Spiele"),
                enemy=b["enemy"])
        if multi:
            groups.append(f'<div class="grp{" on" if i == 0 else ""}" data-g="{i}">'
                          f'<h2 class="gh">{t("Details: {n}", n=esc(dd["name"]))}</h2>{"".join(secs)}</div>')
            navs.append(f'<div class="in grpnav{" on" if i == 0 else ""}" data-g="{i}">' + _nav_links(nav + nv) + "</div>")
        else:
            groups += secs
            nav += nv
    rules = h_section("regeln", t("So funktioniert der Kampf"), "",
                      '<div class="panel"><ul class="ass">' + "".join(f"<li>{t(r)}</li>" for r in RULES) + "</ul></div>")
    if multi:
        nav_html = "".join(navs)
    else:
        nav_html = '<div class="in">' + _nav_links(nav) + "</div>"
    nav_html += '<div class="in"><a href="#regeln">' + t("So funktioniert der Kampf") + '</a></div>'
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M" if is_en() else "%d.%m.%Y %H:%M")
    chips = [t("{n} Spiele je Modus", n=games), t("Rundengrenze {n}", n=getattr(args, 'kampf_runden', 20)),
             t("Varianten: {v}", v=", ".join(names))] + (
        [f"Seed {args.seed}"] if getattr(args, "seed", None) is not None else [])
    side_html = (f'<h3>{t("Siegquote")}</h3>{_side_kpis(decks)}<div class="navsep"></div><h3>{t("Abschnitte")}</h3>{nav_html}'
                 f'<div class="navsep"></div><h3>{t("Einstellungen")}</h3>'
                 f'<div class="chips">{"".join(f"<span class=chip>{esc(c)}</span>" for c in chips)}</div>')
    return (f'<!DOCTYPE html><html lang="{html_lang()}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)} – {t("MTG Simulation")}</title><style>{HTML_CSS}{CSS}{theme_css()}</style></head><body>'
            f'<header class="top" id="top"><h1>{esc(title)}</h1>'
            f'<span class="sub">{t("Kampf-Simulation · erstellt am {stamp}", stamp=stamp)}</span>'
            '<a id="backlink" class="btn" href="report" style="display:none;margin-left:auto">' + t("← Zurück zum Bericht") + '</a>'
            '</header>'
            f'<div class="layout"><nav>{side_html}</nav><main>{"".join(sections)}{"".join(groups)}{rules}</main></div>'
            f'<footer>{t("Erzeugt mit mtg_sim.py · Kartendaten von Scryfall")}</footer>'
            + LAYOUT_JS + (SWITCH_JS if multi else "") + tr_block(GAMES_JS, GAMES_JS_EN)
            + "<script>if(location.protocol.indexOf('http')===0)document.getElementById('backlink').style.display="
              "'inline-block'</script></body></html>")
