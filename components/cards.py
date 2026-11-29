"""Kartenmodell: Card und die Auswertung der Scryfall-Daten (Laender, Landcycling, Empower Jace, Planeswalker-Tags)."""
import re
from typing import NamedTuple

from components.i18n import t
from components.mana import cost_alternatives, mana_value
from components.removal import _classify, _spec_from, discard_count, has_flash, removal_info, removal_spec


class Card(NamedTuple):
    is_land: bool
    mv: int             # Manawert
    alts: tuple         # Zahlungswege: ((generisch, ((Farbe, Anzahl), ...)), ...)
    land_colors: tuple  # Farben, die ein Land erzeugen kann
    is_creature: bool
    is_aura: bool
    power: int          # Basiswerte; '*' wird als 0 gezaehlt
    toughness: int
    haste: bool = False
    tap_mode: str = "no"      # Landlogik: no / tapped / tapped? / fast / slow / check
    tap_arg: tuple = ()        # bei 'check': Landtypen, die das Land untapped machen
    land_types: tuple = ()     # Landtypen (plains, island, ...) fuer Check-Lands
    name: str = ""
    is_basic: bool = False     # Basic Land?
    cycle_alts: tuple = ()     # Kosten des (Basic-)Landcyclings als Zahlungswege
    cycle_target: str = ""     # "basic", "land" oder Landtyp (plains, island, ...)
    cycle_mv: int = 0          # Manawert der Cycling-Kosten
    is_instant_sorcery: bool = False
    is_planeswalker: bool = False
    empower: tuple = ()        # Effekte: (Seite, Art, Wert, Ausloeser, Kosten, Tap, nicht_modelliert, X)
    empower_text: str = ""     # erkannte Textzeilen (zur Kontrolle im Bericht)
    pw_tags: tuple = ()        # jace / pw_help / pw_removal / is_pw
    defender: bool = False     # Kreatur mit Defender: kann nicht angreifen
    is_jace: bool = False      # Planeswalker mit Untertyp Jace (fuer "behold a Jace")
    draws: int = 0             # Karten, die der Zauber (bzw. die Kreatur beim Betreten) sofort zieht
    surveil: int = 0           # Surveil N beim Wirken bzw. Betreten (auch Laender)
    prepared: tuple = ()       # Prepared: (Modus "enters"/"upkeep"/"both", Card der Zauberhaelfte)
    is_copy: bool = False      # Kopie einer Prepared-Zauberhaelfte (verbraucht keine Handkarte)
    mana_src: tuple = ()       # Mana-Faehigkeit "{T}: Add ...": je Mana ein Farbtupel (wie land_colors)
    treasure: int = 0          # Treasure-Token beim Wirken bzw. Betreten
    modes: tuple = ()          # Effekte beim Wirken/Betreten je Modus: ("face", n), ("counter", n, Ziele),
    #                            ("counter_all", n), ("pump", n), ("pump_all", n)  (siehe effect_modes)
    landfall: tuple = ()       # bei jedem eigenen Land: ("face", n), ("mountain_mana", "R"), ("type_counter", Typ, n)
    endstep_counters: int = 0  # Marken am Rundenende, wenn in der Runde kein Zauber gewirkt wurde (Edgar)
    loyalty_counter: int = 0   # Marken, wenn Loyalty auf einen Planeswalker kommt (Inspired Tethermage)
    gy_x: bool = False         # Wert haengt vom hoechsten Manawert im Friedhof ab (Hapatra)
    kw: tuple = ()             # Kampf-Schluesselwoerter der Karte selbst (flying, reach, first strike, ...)
    self_damage: int = 0       # Schaden an uns selbst beim Wirken/Betreten ("damage to each player"), nur im Kampf
    is_instant: bool = False   # Instant (im Kampf ausserhalb der eigenen Main Phase spielbar)
    flash: bool = False        # bleibende Karte mit Flash
    removal: tuple = ()        # Removal im Kampf (removal.removal_spec)
    discard: int = 0           # der Gegner wirft beim Wirken/Betreten Karten ab
    abilities: tuple = ()      # aktivierbare Faehigkeiten im Kampf (parse_abilities)
    pump_tough: tuple = ()     # je Modus: Toughness der Pumps ("pump"/"pump_all") in ihrer Reihenfolge (+P/+T)
    legendary: bool = False    # Legendary im Typ
    is_artifact: bool = False  # Artifact im Typ
    combat_draw: int = 0       # zieht N Karten, wenn die Kreatur einem Spieler Kampfschaden zufuegt
    end_sacrifice: bool = False  # wird zu Beginn des Endsegments geopfert
    end_sacrifice_pw: bool = False  # Face Yourself: zu Beginn jedes Endsegments ohne Planeswalker geopfert
    ally_enter_life: int = 0   # Leben, wenn eine andere eigene Kreatur ins Spiel kommt
    enter_counter: int = 0     # Marken auf eine Kreatur, die in diesem Zug kam, wenn sie oder eine andere kommt (Mabel)
    artifact_pump: tuple = ()  # beim Betreten: eigene Kreaturen +X/+0 (X = Artefakte) und diese Schluesselwoerter
    spell_discount: int = 0    # Nichtkreatur-Zauber kosten {N} weniger
    target_cast_counter: int = 0  # Marken auf sich, wenn man einen Zauber mit Ziel beim Gegner wirkt (Danitha)
    targets_opp: bool = False  # Zauber mit Ziel beim Gegner (Spieler oder seine Kreatur)
    hand_removal: tuple = ()   # "Kosten, Discard this card: Removal" - (Zahlungswege, Removal-Spec)
    gy_ability: tuple = ()     # "Kosten, Exile this card from your graveyard: Effekt" - (Zahlungswege, Effekte)
    gy_draw: tuple = ()        # "Kosten, Exile this card from your graveyard: Draw N cards" - (Zahlungswege, N)
    surveil_attack: bool = False  # Defender gilt nicht, wenn man in diesem Zug gesurveilt hat
    is_token: bool = False     # Token (kommt nicht in den Friedhof)
    sac_mana: bool = False     # "{T}, Sacrifice this token: Add one mana of any color" (Sculpture: wie Treasure)
    land_to_tokens: tuple = ()  # beim Betreten Land opfern, dafuer Token: (Anzahl, Token-Card) (Tenured Tethermage)
    tap_artifacts: tuple = ()  # "Tap N untapped artifacts you control: Effekt" - (N, Effekte)
    cast_token: object = None  # bei jedem Nichtkreatur-Zauber ein Token (Card) (Vraska)
    artifact_vigilance: bool = False  # eigene Artefaktkreaturen haben Vigilance
    mill_land: int = 0         # beim Betreten Mill N, dann ein Land aus dem Friedhof getappt ins Spiel
    confidant: bool = False    # Endsegment: nach Lebensgewinn Surveil 1, abgelegte Karte mit MW <= Gewinn auf die Hand
    null_summoner: bool = False  # beim Wirken: Nichtland-Karte aus der Hand des Gegners exilen, ab Threshold wirken
    creature_types: tuple = ()  # Kreaturtypen (klein geschrieben, z. B. ("angel", "knight"))
    creates_tokens: tuple = ()  # Kreatur-Token beim Wirken bzw. Betreten: ((Anzahl, Token-Card), ...)
    lifegain_counter: tuple = ()  # bei jedem Lebensgewinn Marken auf jede eigene Kreatur eines Typs: (n, Typ) (Lyra)
    opp_spell_tax: int = 0     # Nichtkreatur-Zauber der Gegner kosten {N} mehr (Thalia, the Survivor)
    landfall_life: int = 0     # Landfall: N Leben (Koth of the Homestead)
    attack_ping: int = 0       # jede eigene angreifende Kreatur macht N Schaden an jedem Gegner (Ingris Stingerquill)
    etb_life: int = 0          # N Leben beim Betreten
    death_life: int = 0        # N Leben, wenn die Kreatur stirbt
    spell_life: int = 0        # N Leben beim Wirken (Instant/Sorcery)
    extra_cost: int = 0        # Zusatzkosten {N} ("sacrifice ... or pay {N}": wir zahlen immer)
    prowess: bool = False      # +1/+1 bis Rundenende bei jedem eigenen Nichtkreatur-Zauber
    edict_cost: bool = False   # Edikt nur, wenn wir selbst eine Kreatur opfern (Winter, Tormented Loner)
    gy_power: tuple = ()       # +1/+0 je Karte dieser Typen im eigenen Friedhof, z. B. ("creature", "planeswalker")
    hexproof_until_damage: bool = False  # Hexproof, solange die Kreatur keinen Kampfschaden zugefuegt hat (Ruric Thar)
    flashback: tuple = ()      # Flashback-Kosten (Mana) als Zahlungswege
    flashback_discard: bool = False  # Flashback verlangt zusaetzlich, eine Karte abzuwerfen (Twinned Vision)
    alt_draws: int = 0         # zieht so viele statt draws, wenn nicht aus der Hand gewirkt
    reanimate: tuple = ()      # Zauber holt aus dem Friedhof: (target/all, creature/permanent/land, max. MW, Ziel, Marken)
    gy_return: tuple = ()      # "Kosten: Return this card from your graveyard to ...": (Zahlungswege, Ziel, getappt,
    #                            Marken, Zusatzkosten "exile_creature", Bedingung "noncombat")
    finality: bool = False     # kommt mit Finality-Marke zurueck: stirbt sie, wird sie exiliert
    phoenix: bool = False      # zu Beginn des eigenen Kampfs zurueck, wenn in diesem Zug 2+ Kreaturen starben
    combat_land_return: bool = False  # Kampfschaden am Spieler: Land aus dem Friedhof auf die Hand
    domain_power: bool = False  # Power = Zahl der Basic-Land-Typen unter den eigenen Laendern (Fblthp)
    x_search_basics: bool = False  # beim Betreten bis zu X Basic Lands mit verschiedenen Namen auf die Hand (Fblthp)
    ally_death_ping: tuple = ()  # stirbt eine andere eigene Kreatur: (Schaden am Gegner, Leben) (Massacre Girl)
    noncombat_counter: int = 0   # Marken, wenn ein Gegner Schaden ausserhalb des Kampfs bekommt (Massacre Girl)
    choices: tuple = ()        # modale Karte ("Choose one/two —"): (Anzahl, (Modus als Card, ...)) - nur im Kampf
    is_mode: bool = False      # diese Card ist ein Modus einer modalen Karte
    grant_kw: tuple = ()       # Zauber: "target creature ... gains <Schluesselwoerter> until end of turn" (Kampftrick)
    removal_exile: bool = False  # Removal: stirbt das Ziel in diesem Zug, wird es exiliert (Essence Burn)
    removal_points: float = 0.0  # Removal-Score der Karte (removal.removal_info), z. B. fuer die Auswahl beim Abwerfen
    hand_pick: str = ""        # wir waehlen eine Karte aus der Hand des Gegners, er wirft sie ab: "permanent"/"nonland"
    cast_counter: int = 0      # Nichtkreatur-Zauber: +1/+1-Marken auf sich (Chandra's Emberling)
    cast_team_pump: int = 0    # Nichtkreatur-Zauber: eigene Kreaturen +N/+0 bis Rundenende (Winter, Team Player)
    type_haste: str = ""       # eigene Kreaturen dieses Typs haben Haste (Saheeli: "thopter")
    lifegain_draw: int = 0     # Lebensgewinn: N Karten ziehen, einmal pro Zug (Bloombrute)
    lifegain_loyalty: int = 0  # Lebensgewinn: Loyalty auf jeden eigenen Planeswalker (Way of the Mentor)
    attack_drain: tuple = ()   # greift sie an: (Schaden an jedem Gegner, Leben) (Screeching Soulbreaker)
    attack_exile_gy: bool = False  # greift sie an: bis zu eine Karte aus einem Friedhof exilen (Afterthought Sentry)
    own_turn_kw: tuple = ()    # Schluesselwoerter nur im eigenen Zug (Skilled Battlecarver)
    threshold_bonus: int = 0   # +N/+N ab 7 Karten im eigenen Friedhof (Void Extrapolator)
    noncombat_kw: tuple = ()   # Schluesselwoerter, solange ein Gegner in diesem Zug Schaden ausserhalb des Kampfs bekam
    counter_vigilance: bool = False  # eigene Kreaturen mit +1/+1-Marke haben Vigilance (Vigorbloom Vanguard)
    enters_counters: int = 0   # kommt mit N +1/+1-Marken ins Spiel (Graft Surgeon)
    death_counters_move: bool = False  # stirbt sie, gehen ihre Marken auf eine eigene Kreatur (Graft Surgeon)
    targeted_draw: int = 0     # wird sie Ziel eines gegnerischen Zaubers: N Karten ziehen (Ruric Thar, Biomagus)
    self_discount: tuple = ()  # eigene Kostensenkung: ("legendary", n), ("noncreature", n), ("power",), ("toughness",)
    team_kw: tuple = ()        # andere eigene Kreaturen haben diese Schluesselwoerter (Ghalta the Unstoppable)
    defender_attack: bool = False  # eigene Kreaturen greifen trotz Defender an (Ghalta the Immovable)
    surveil_team_pump: int = 0  # Scry/Surveil: eigene Kreaturen +N/+0 bis Rundenende, einmal pro Zug (Prudent Fateseer)
    surveil_tokens: tuple = ()  # Scry/Surveil: Token, einmal pro Zug (Saheeli, Consul of Oversight)
    surveil_pay: int = 0       # Scry/Surveil: {N} zahlen fuer +1/+1-Marke und eine Karte (Proft)
    combat_buff: int = 0       # Beginn des eigenen Kampfs: andere eigene Kreatur +N/+N, nach Surveil als Marke
    death_loyalty: int = 0     # eigene Kreatur stirbt: Loyalty auf jeden eigenen Planeswalker (Way of the Necromancer)
    ally_death_life: int = 0   # andere eigene Kreatur oder Planeswalker stirbt: N Leben (Edgar, Ancient Bloodlord)
    sac_counter: tuple = ()    # "{N}, Sacrifice another creature: Marke auf sich, Schluesselwoerter": (Kosten, n, kw)
    draw_abilities: tuple = ()  # Ziehen per Faehigkeit: ((Kosten, Tap, "loot"/"rummage"/"sac_land"), ...)
    ally_untap: bool = False   # andere eigene Nicht-Token-Kreatur kommt ins Spiel: enttappt sich (Arni, Humble Scribe)
    rummage_spell: bool = False  # Zauber "You may discard a card. If you do, draw a card." (Improvised Act)
    ally_enter_pump: bool = False  # andere eigene Kreatur kommt: +X/+0 bis Rundenende, X = ihre Power (Arni, Champion)
    opp_enter_ping: int = 0    # Kreatur des Gegners kommt ins Spiel: N Schaden an ihm (Gideon the Oathless)
    opp_loyalty_ping: int = 0  # Gegner aktiviert eine Loyalty-Faehigkeit: N Schaden an ihm (Gideon the Oathless)
    ward: tuple = ()           # Ward (702.21): ("mana", n) oder ("discard",)
    toughness_damage: bool = False  # eigene Kreaturen mit Toughness > Power machen Kampfschaden nach Toughness (Ghalta)
    debuff: int = 0            # "Target creature gets -N/-0 until end of turn" (Icy Reception, als Kampftrick)
    impulse: int = 0           # oberste N Karten ins Exil, bis Ende des naechsten eigenen Zugs spielbar (Blazing Crescendo)
    impulse_mark: bool = False  # diese Karte liegt im Exil und ist voruebergehend spielbar (nur intern)
    draw3_token: object = None  # jedes Endsegment: 3+ Karten in diesem Zug gezogen -> dieses Token (Lyra, Tolarian)
    combat_draw_ability: tuple = ()  # "Kosten: Until end of turn, whenever ~ deals combat damage to a player, draw N"
    equip: tuple = ()          # Ausruestung: (Equip-Kosten, +P, +T, {1} billiger je +1/+1-Marke am Ziel)
    counter: tuple = ()        # Counterspell: (Art any/noncreature/creature_or_legendary, Farben, unless-Kosten N)
    behold_jace: bool = False  # Zusatzkosten "behold a Jace or pay {N}": mit Jace entfallen sie (Countersculpt)
    uncounterable: bool = False  # "This spell can't be countered."
    twin: bool = False         # Aura: verzauberte Kreatur kopiert sich mit Haste bis zum naechsten Endsegment (Splinter Twin)
    walker_grants: tuple = ()  # "Planeswalkers you control have [Kosten]: Effekt": ((Kosten, Effekte), ...)
    walker_no_death: bool = False  # Planeswalker sterben nicht bei 0 Loyalty (Sanctum Lurker)
    loyalty_draw: int = 0      # Loyalty-Aktivierung mit 2+ entfernten Marken: N Karten (Way of the Mind Sculptor)
    loyalty_paradox: bool = False  # Loyalty-Aktivierung: 1 Leben und ein zusaetzlicher Landdrop (Way of the Paradox)
    kiora_attack: bool = False  # Angriff nach einer Loyalty-Aktivierung: ein Angreifer enttappt und unblockbar (Kiora)
    heartwood: int = 0         # Heartwood-Token beim Wirken bzw. Betreten (111.10x: Artefakt "{T}: Add {R} or {G}")
    death_heartwood: int = 0   # Heartwood-Token, wenn die Kreatur stirbt (Aerid Konstrari)
    team_kw_all: tuple = ()    # "Creatures you control have ..." (auch die Quelle selbst; Samut, Ajani's Anguish)
    small_unblockable: bool = False  # eigene Kreaturen mit Power oder Toughness <= 1 unblockbar (Tetsuko, Fugitive)
    counter_haste: bool = False  # andere eigene Kreaturen mit +1/+1-Marke haben Haste (Gallia)
    noncombat_team_pump: int = 0  # Gegner bekommt Schaden ausserhalb des Kampfs: eigene Kreaturen +N/+0 (Master of Barbs)
    surveil_counter_all: int = 0  # Scry/Surveil: N Marken auf jede eigene Kreatur (Denzilore Fatehold)
    surveil_self_pump: tuple = ()  # Scry/Surveil: +P/+T bis Rundenende auf sich (Diviner of Victory)
    enter_surveil: int = 0     # sie oder eine andere eigene Kreatur kommt ins Spiel: Surveil N (Proctor of Potential)
    discard_ping: int = 0      # ein Spieler wirft ab: N Schaden an jedem Gegner (Tinybones)
    loot: int = 0              # "Draw a card, then discard a card" beim Wirken/Betreten bzw. als Modus
    end_untap_tokens: bool = False  # eigenes Endsegment: alle eigenen Token enttappen (Jiang Yanggu, Never Alone)
    cast_threshold: bool = False  # nur wirkbar ab 7 Karten im Friedhof (601.3; Proft, Sinister Mastermind)
    life_loss: int = 0         # "You lose N life" beim Aufloesen
    exile_until: bool = False  # Removal: Exil, bis diese Karte das Spielfeld verlaesst (610.3; Memory Trap)
    sac_perm_removal: str = ""  # "Sacrifice this creature: Destroy target artifact or enchantment" (Budding Insurgent)
    sac_perm_draw: bool = False  # ... und eine Karte, wenn es eine legendaere Verzauberung war
    perm_destroy: str = ""     # Effekt: Nichtkreatur-Permanent zerstoeren: "noncreature" / "artifact_enchantment"
    tuck_top_damage: int = 0   # Bibliothek: legt der Besitzer sie oben hin, bekommt er N Schaden (Clash of Elements)
    etb_lands_needed: int = 0  # Removal beim Betreten nur mit so vielen Laendern (Vraska, the Cutting Glare)
    victim_treasure: int = 0   # der Gegner bekommt Treasure-Token (Vraska, the Cutting Glare)
    sac_removal: tuple = ()    # "{N}, Sacrifice this creature: Removal" (Living Library): (Kosten, Removal-Spec)
    sweep_ability: tuple = ()  # "{N}, {T}, Exile this: Destroy all creatures" (Echoverse Fulcrum): Kosten
    loyalty_start: int = 0     # Planeswalker: aufgedruckte Loyalty (306.5b)
    pw_abilities: tuple = ()   # Planeswalker: ((Kosten oder "X", Effekte), ...)
    pw_static: tuple = ()      # Planeswalker-Ausloeser: opp_draw, big_enter_draw, lifegain_loyalty
    activation_tokens: tuple = ()  # "Whenever you activate a loyalty ability, create ..." (Ajani Unrelenting)
    hits_walkers: bool = False  # Removal darf auch einen Planeswalker treffen ("creature or planeswalker", any target)
    copy_grant: int = 0        # Way of the Cryomancer: Kosten der verliehenen Faehigkeit "copy the next instant/sorcery"
    jace_instant: bool = False  # Jace's Machinations: Jace-Loyalty-Faehigkeiten auch im Zug des Gegners
    tomik_guard: bool = False  # Tomik: hoechstens eine Kreatur greift jeden eigenen Planeswalker an
    entrust: bool = False      # Entrust the Spark: Planeswalker opfern, einen aus der Bibliothek aufs Feld
    pw_tutor: bool = False     # Loyal Tutor: Planeswalker-Karte oben auf die Bibliothek
    enter_pw_too: bool = False  # Ausloeser "another creature or planeswalker you control enters" (Lilianas)
    ally_enter_mill: int = 0   # Mill N, wenn eine andere eigene Kreatur (oder ein Planeswalker) kommt
    exhaust_reanimate: tuple = ()  # Exhaust: (Kosten, Filter) "return target ... from your graveyard to the battlefield"
    etb_remove_counters: int = 0  # Betreten: bis zu N Marken von einer Kreatur oder einem Planeswalker entfernen
    pw_discount: int = 0       # Planeswalker-Zauber kosten {N} weniger (Tam)
    mill_self: int = 0         # Mill N als Zauber bzw. beim Betreten (Dark Matter Manipulator, Omit Variables)
    gy_step_power: tuple = ()  # (Schritt, +N/+0): je volle Schritt Karten im Friedhof (Dark Matter Manipulator)
    threshold_power: int = 0   # Threshold: +N/+0 (Theorix Metamage)
    threshold_kw: tuple = ()   # Threshold: Schluesselwoerter (Theorix Metamage: flying)
    death_draw: int = 0        # "When this creature dies, draw a card" (Simulacrum Shaper)
    etb_artifact_colors_draw: bool = False  # Karn, Gilded Guardian: je Farbe unter den anderen eigenen Artefakten
    attack_loot: bool = False  # Angriff: ziehen, dann abwerfen (Sphinx of False Conclusions)
    team_grant: tuple = ()     # Zauber: alle eigenen Kreaturen bekommen Schluesselwoerter bis Rundenende (Artifist Acumen)
    jace_vigilance: bool = False  # Vigilance, solange ein Jace liegt (Mind Meanderer)
    token_pump: int = 0        # eigene Kreatur-Token +N/+0 (Gideon's Memorial)
    token_kw: tuple = ()       # eigene Kreatur-Token haben diese Schluesselwoerter (Gideon's Memorial)
    forest_pump: int = 0       # Land: Forest kommt, 5 andere Forests -> eigene Kreatur +N/+N (Roiling Canopy)
    etb_stun_opp: bool = False  # Betreten: gegnerische Kreatur tappen, Stun-Marke (Hapatra, the Desert Frost)
    opp_cheap_cast_life: tuple = ()  # (Manawert, Leben): Gegner wirkt einen billigen Zauber (Solarium Sentry)
    discard_life: int = 0      # "When you discard this card, you gain N life" (Titanbones)
    upkeep_surveil: int = 0    # Upkeep: Surveil N (Eye of Jace)
    eye_threshold: tuple = ()  # danach ab 7 im Friedhof opfern: (Schaden, Leben) (Eye of Jace)
    land_to_graveyard: bool = False  # Land aus der Bibliothek in den Friedhof (Enroot)
    life_tokens: object = None  # X Token, X = Leben in diesem Zug (Germinate Recruits): die Token-Karte
    land_sac_counters: tuple = ()  # Land: (Kosten, N) "{5}, {T}, Sacrifice this land: N +1/+1 counters" (Room of Refuge)
    legend_discard_draw: tuple = ()  # Kosten "{1}, {T}, Discard a legendary card: Draw a card" (Solitary Cell)
    etb_basic_tapped: bool = False  # Betreten: Basic Land getappt aufs Feld suchen (Simulacrum Shaper)
    charge_on_death: bool = False  # Gardenize: Charge-Marke je eigener gestorbener Kreatur, {G} je Marke in Main 1
    death_token_copy: bool = False  # "When this creature dies, if it isn't a token, create a token copy" (Sphinx)
    wizard_token_counters: int = 0  # Command the Stage: Marke auf jedes andere eigene Wizard-Token
    stage_token: object = None  # Command the Stage: das Token aus "Create ..., then put ..."
    noncombat_recur: bool = False  # Command the Stage: aus dem Friedhof zurueck, wenn der Gegner Schaden bekam
    upkeep_token: object = None  # jedes Upkeep ein Token fuer uns (Verdant Kraken): die Token-Karte
    own_target_draw: bool = False  # Danitha, Sword of Hope: Equipment oder Zauber auf eigene Kreatur -> ziehen
    counter_plus_one: bool = False  # Yoshimaru: eine +1/+1-Marke mehr auf eigene Kreaturen
    unprepare: bool = False    # Infinite Coursework: die verzauberte Kreatur wird unprepared
    opp_exile_instead: bool = False  # Garruk, Veiled Butcher: gegnerische Kreaturen werden exiliert statt zu sterben
    x_counters: bool = False   # "enters with X +1/+1 counters" (Guiding Hydra)
    hydra_spread: bool = False  # Kampfbeginn: eine Marke von sich an jede andere eigene Kreatur (Guiding Hydra)
    etb_tutor_any: bool = False  # Betreten: eine Karte suchen, dann zufaellig abwerfen (Curse-Marred Demon)
    etb_discard_enchant: bool = False  # Betreten: abwerfen, dann eine Verzauberung suchen (Pia, Aether Ascetic)
    is_enchantment: bool = False  # Verzauberung (Typzeile)
    equip_kw: tuple = ()       # Ausruestung: Schluesselwoerter der ausgeruesteten Kreatur (Medic's Kitesail)
    equip_attack_life: int = 0  # Ausruestung: "Whenever this creature attacks, you gain N life"
    alone_loot: bool = False   # Jiang Yanggu, Alone: allein angreifen -> abwerfen, ziehen, Marken je Abwurf
    alone_double_strike: bool = False  # Yuriko: allein angreifen -> Double Strike bis Rundenende
    combat_lock: bool = False  # Yuriko: im Kampf keine Zauber und keine Faehigkeiten ausser Mana
    etb_loot_stun: bool = False  # Seasoned Cryomancer: 2 ziehen, 2 abwerfen, Stun je Nichtland-Karte
    artifact_tokens_dragons: bool = False  # Draconic Visitor: Artefakt-Token werden zu 5/5-Dragons mit Flying
    lifegain_lotus: bool = False  # Kwia Vigorbloom: Lebensgewinn -> Lotus-Token (einmal pro Zug)
    nexus_mana: bool = False   # Loot, the Nexus: {T}: ein Mana je verschiedener Power eigener Kreaturen
    goyf: bool = False         # Tarmogoyf: Power = Kartentypen in allen Friedhoefen, Toughness = Power + 1
    abs_damage: bool = False   # Loot, the Anomaly: negative Power macht Schaden wie positive
    no_untap: bool = False     # Traxos: enttappt nicht im Untap Step
    untap_on_cast: bool = False  # Traxos: enttappt, wenn wir einen Artefakt- oder Kreaturzauber wirken
    split_second: bool = False  # Samut, Tyrant of Naktamun: unsere Instants/Sorceries haben Split Second
    no_enter_triggers: bool = False  # Karn, Argent Defender: Artefakte/Kreaturen loesen beim Betreten nichts aus
    equip_attack_choice: tuple = ()  # Ausruestung: beim Angriff Schluesselwort nach Wahl (Hunter's Axe)
    hand_combat_bolt: tuple = ()  # aus der Hand abwerfen: (Kosten, N) Schaden an Angreifer/Blocker (Gideon's Memorial)
    threshold_sac_minus: bool = False  # Loot, the Anomaly: Threshold, Kreatur opfern: -2/-0
    aura_pump: tuple = ()      # eigene Aura: verzauberte Kreatur +P/+T
    aura_kw: tuple = ()        # eigene Aura: Schluesselwoerter der verzauberten Kreatur
    aura_return: bool = False  # Aura: stirbt die Kreatur, kommt sie getappt zurueck (Ferocity of the Hunt)
    artifact_sac_counter: tuple = ()  # Kosten: ein anderes Artefakt opfern -> Marke und Schluesselwort (Puppetbeast)
    identity_echo: tuple = ()  # Kosten: eigene Kreatur exilieren, naechste Kreatur der Bibliothek (Identity Echo)
    arena_prepare: tuple = ()  # Land: (Kosten nach Angriff, sonst): Kreatur wird prepared (Hexhaven Dueling Arena)
    codie_prepare: tuple = ()  # Kosten "{T}: each creature you control becomes prepared" (Codie)
    cast_blink: bool = False   # Flickering Hound: Kreaturzauber gewirkt -> andere eigene Kreatur blinken
    rescue_bounce: bool = False  # Rescue Girl: {T}: eigenes Permanent auf die Hand (nur im eigenen Zug)
    hall_copy: tuple = ()      # Land: Kosten "this land becomes a copy of target creature you control" (Hall of Echoes)
    damage_ramp: bool = False  # Hexhaven Invigorator: bekommt Schaden -> so viele Laender getappt suchen
    animate_artifact: tuple = ()  # Aura: verzaubertes Artefakt wird P/T-Kreatur (Puppet Crafting)
    cast_untap_lands: bool = False  # "When you cast this spell, untap all lands you control" (Emrakul)
    hand_exile_land: tuple = ()  # Kosten "Exile this card from your hand: Target land gains {T}: Add {C}{C}" (Emrakul)
    omni_free: bool = False    # Omnipresence: Handkarten bis Manawert = Zahl der eigenen Kreaturen kostenlos
    uldaros_cast: int = 0      # Uldaros Theorix: Kopien aus dem Friedhof bis zu diesem Gesamt-Manawert kostenlos
    codie_copy: bool = False   # Codie: "Whenever you cast a prepared spell, copy it"
    fblthp_lost: int = 0       # Fblthp, Impossibly Lost: Kampfschaden im eigenen Zug -> N ziehen, in die Bibliothek
    untap_target: bool = False  # Kampftrick: "Untap it" (Tethermage's Advantage)
    empower_x: str = ""        # Empower X: "exiled" (exilierte Kreaturen) bzw. "excess" (ueberschuessiger Schaden)
    memorial_pw_mana: int = 0  # Gideon's Memorial: Mana nur fuer Planeswalker-Zauber (wie {1} Kostensenkung)
    restricted_mana: tuple = ()  # "{T}: Add {C}. This mana can't be spent to cast spells from your hand" (Crafter)
    aerid_pump: tuple = ()     # Aerid Konstrari: Kosten "Heartwood-Token, dann +X/+0 (X = eigene Artefakte)"
    yoshi_counter: tuple = ()  # Yoshimaru: Kosten "+1/+1-Marke auf eine legendaere Kreatur"
    hapatra_untap: tuple = ()  # Hapatra: Kosten "Untap target creature"
    etb_grant: tuple = ()      # Teyo: beim Betreten bekommt ein eigenes Permanent das Schluesselwort und eine Marke
    liliana_hexproof: tuple = ()  # Liliana the Faultless: Kosten (dazu Tap, abwerfen) "andere Kreatur Hexproof"
    # Grundlagen fuer kommende Sets (foundation_traits)
    cond_static: tuple = ()    # bedingte Statik: ((Bedingung, "self"/"team", +P, +T, Schluesselwoerter), ...)
    #                            Bedingung: ("another", Typ), ("gained",), ("gy_creatures", N)
    counter_kw: tuple = ()     # eigene Kreaturen mit +1/+1-Marke haben diese Schluesselwoerter (auch die Quelle)
    combat_counter: tuple = ()  # Beginn des eigenen Kampfs: (N Marken auf eine eigene Kreatur, Schluesselwoerter)
    attack_self: tuple = ()    # greift sie an: (+P, +T bis Rundenende, Schluesselwoerter, nur wenn allein)
    attack_target: tuple = ()  # greift sie an: eine angreifende Kreatur bekommt (+P, +T, Schluesselwoerter) (Nori)
    alone_kw: tuple = ()       # eine eigene Kreatur greift allein an: sie bekommt diese Schluesselwoerter
    equipped_attack_kw: tuple = ()  # greift sie an: jede ausgeruestete Angreiferin bekommt diese Schluesselwoerter
    grant_ward: int = 0        # Ausruestung/Aura: die Kreatur hat Ward {N}
    equip_etb: tuple = ()      # Ausruestung: beim Betreten anlegen: (Schluesselwoerter, enttappen, Typ oder "token")
    equip_token: tuple = ()    # beim Betreten ein Equipment-Token: (Token-Card, anlegen: ""/"self"/"target")
    equip_carrier: object = None  # Ausruestung: beim Betreten dieses Kreatur-Token, sie wird daran angelegt
    equip_typed: tuple = ()    # "Equip <Typ> {N}": (Typ, Zahlungswege) fuer Kreaturen dieses Typs
    cast_trig: tuple = ()      # "Whenever you cast ...": ((Filter, Effekte, Effekte ab 5 Mana, "instead"/"also"/""),)
    dilemma_trig: tuple = ()   # "Whenever you face a dilemma, ...": Effekte wie bei cast_trig (nur Kampfmodell)
    snw: tuple = ()            # TRK Strange new worlds (X = verschieden benannte Laender) und Warp Speed, siehe snw_traits
    beam: tuple = ()           # TRK Beam me up: Kosten (Zahlungswege) fuer das Wirken aus dem Friedhof (+ Kreatur zurueck)
    scotty: bool = False       # Scotty, Miracle Worker: Sorceries im Friedhof haben Beam me up zu ihren Manakosten
    saga: tuple = ()           # Saga (715): (letztes Kapitel, ((Kapitel, Kapitel als Card oder None, Bausteine), ...))
    vehicle: tuple = ()        # Fahrzeug: (Crew N, Power, Toughness, Kampf-Schluesselwoerter)
    attack_tap: bool = False   # greift sie an: eine Kreatur des Verteidigers tappen
    equip_attack_tap: bool = False  # Ausruestung: greift die Kreatur an, eine Kreatur des Verteidigers tappen
    # Alchemy (YFRA)
    conjured: bool = False     # beschworene Karte (nicht aus dem Startdeck)
    lib_creature_minus: bool = False  # -1/-1 je Kreaturenkarte in der eigenen Bibliothek (Avoided Stairwurm)
    debuff_perpetual: bool = False  # -N/-0 perpetuell statt bis Rundenende (Simple Subtraction)
    lifegain_perpetual: int = 0  # Lebensgewinn: perpetuell +N/+N auf sich (Dina, Flesh Sower)
    next_pw_discount: int = 0  # der naechste Planeswalker-Zauber kostet {N} weniger (Sparks Ablaze)
    gy_conjure: str = ""       # kommt sie von irgendwo in den Friedhof: diese Karte auf die Hand (Paradox Kraken)
    hand_pick_gift: str = ""   # hand_pick exiliert, der Gegner bekommt diese Karte auf die Hand (Boisterous Clique)
    etb_conjure: str = ""      # beim Betreten diese Karte aufs Feld beschwoeren (Searing Soloist)
    red_plus_one: bool = False  # eigene rote Quellen machen 1 Schaden mehr (Searing Soloist)
    noncombat_seek: bool = False  # Schaden ausserhalb des Kampfs am Gegner: Seek MW = Schaden, Endsegment abwerfen
    opp_etb_life: int = 0      # beim Betreten bekommt jeder Gegner N Leben (Aria of Flame)
    verse: bool = False        # Aria of Flame: Instant/Sorcery -> Vers-Marke, Schaden = Vers-Marken
    station: tuple = ()        # Station (702.184, 721): (Kreatur ab N Marken oder 0, P, T,
    #                            ((N, Schluesselwoerter, Team-Pump (P, T, "others"/"all") oder None), ...))
    # TRK Pakete A und B (Nutzer 2026-11-01)
    modes_untapped: bool = False  # Land: die Modi ("choose one") nur, wenn es ungetappt ins Spiel kommt
    gy_top_creature: bool = False  # Kreaturenkarte aus dem eigenen Friedhof oben auf die Bibliothek (The Unicomplex)
    food: int = 0              # Food-Token beim Betreten ({2}, {T}, opfern: 3 Leben)
    cant_block: bool = False   # "This creature can't block"
    cant_attack_alone: bool = False  # "This creature can't attack alone" (506.5)
    evade_power: int = 0       # kann nicht von Kreaturen mit Power <= N geblockt werden
    evade_artifact: bool = False  # kann nicht von Artefaktkreaturen geblockt werden
    etb_grant_plain: bool = False  # etb_grant fuer eine andere eigene Kreatur, ohne Marke (Saru)
    protect_spell: tuple = ()  # Instant: eigene Kreatur bekommt diese Schluesselwoerter (Antwort auf Removal)
    protect_counter: int = 0   # ... und so viele +1/+1-Marken (Shields Up!)
    aura_etb_kw: tuple = ()    # Aura: beim Betreten bekommt die Kreatur diese Schluesselwoerter bis Rundenende
    attack_choices: tuple = ()  # greift sie an, "choose one": (Anzahl, (Modus als Card, ...)) (Tal Shiar Operative)
    death_bolt: int = 0        # stirbt sie: N Schaden an ein beliebiges Ziel
    death_tokens: tuple = ()   # stirbt sie: diese Token ((Anzahl, Token-Card), ...)
    planet_tokens: int = 0     # New-Planet-Token beim Wirken bzw. Betreten (getappt, Mana jeder Farbe)
    attack_planet: bool = False  # "Whenever you attack": ein New-Planet-Token (Stable Wormhole)
    planet_ability: tuple = ()  # "{N}: New-Planet-Token, nur als Hexerei": Zahlungswege (Saurian Explorer)
    land_swap: bool = False    # "Destroy target land you control" (Genesis Effect): ein eigenes Land weg
    land_sac_ability: tuple = ()  # Land "{K}, {T}, Sacrifice this land: Effekt": (Zahlungswege, Effekt als Card,
    #                               New-Planet-Token ja/nein) (Anomalien, Unexplored Territory)
    mill_take: str = ""        # nach dem Mill eine Karte dieser Art aus den gemillten auf die Hand ("permanent")
    opp_loss: int = 0          # jeder Gegner verliert N Leben (kein Schaden)
    basic_type: str = ""       # Landsuche aufs Feld (etb_basic_tapped) nur mit diesem Landtyp (z. B. "mountain")
    basic_planet: bool = False  # Landsuche aufs Feld: auch Planet-Karten ("basic land card or Planet card")
    etb_basic_hand: str = ""   # beim Betreten Basic Land ("basic") bzw. eines Typs ("plains") auf die Hand
    # TRK Paket C
    attack_power: tuple = ()   # "Whenever you attack while creatures you control have total power N or greater":
    #                            (N, Effekte) mit ("counter_target", n), ("counter_self", n), ("untap_self",),
    #                            ("attacker_pump", P, T, Schluesselwoerter), ("no_block",), ("impulse",),
    #                            ("double_power",)
    combat_pump_power: tuple = ()  # Kampfbeginn: eigene Kreatur +P/+0, ab Gesamtstaerke N dazu Schluesselwoerter:
    #                                (P, Schluesselwoerter, N) (Cantankerous Captain)
    # TRK Paket E (Borg, Artefaktkreaturen)
    end_assimilate: bool = False  # eigenes Endsegment: Kreaturenkarte aus einem Friedhof assimilieren
    artifact_count_power: bool = False  # Power = Zahl der eigenen Artefaktkreaturen (Collective Drone)
    artifact_hit_draw: bool = False  # Artefaktkreaturen: Kampfschaden am Spieler, 1 Leben zahlen: ziehen
    artifact_hit_token: tuple = ()  # Artefaktkreaturen: Kampfschaden am Spieler, Kosten zahlen: Token (Kosten, Token)
    artifact_kw_ability: tuple = ()  # "{K}: Artifact creatures you control gain ...": (Zahlungswege, Schluesselwoerter)
    tap3_draw: int = 0         # "Tap N untapped artifact creatures you control: draw, lose 1 life" (Trimatrix)
    cube_assimilate: bool = False  # Borg Cube: beim Betreten/Angriff exilierte Karte assimilieren, sonst exilieren
    # TRK Paket H (Sterben und Friedhof)
    death_ally_counter: int = 0  # sie oder eine andere eigene Kreatur stirbt: N Marken auf eine eigene Kreatur
    death_watch_counter: tuple = ()  # eine andere Kreatur stirbt: (N Marken auf sich, nur einmal je Zug)
    death_watch_treasure: bool = False  # eine andere Kreatur stirbt: Treasure, einmal je Zug (Grand Nagus Zek)
    treasure_pump: bool = False  # +1/+1 je eigenem Treasure (Grand Nagus Zek)
    death_charge: bool = False  # eine Kreatur stirbt: Charge-Marke, solange sie keine Kreatur ist (Sarcophagus)
    gy_leave: tuple = ()       # Karten verlassen den eigenen Friedhof: (Art, Wert, nur einmal je Zug) mit Art "drain",
    #                            "token", "tapped_token" (Wert: Token-Card), "draw"
    upkeep_surveil: int = 0    # zu Beginn des eigenen Upkeeps Surveil N (Vash)
    gy_cast: bool = False      # aus dem Friedhof wirkbar, kommt mit Finality-Marke (Storied Veteran)
    overflow_cast: bool = False  # einmal je eigenem Zug eine Artefaktkreatur aus dem Friedhof (Overflow Submatrix)
    from_gy: bool = False      # diese Card ist die Friedhofs-Version einer Karte (nur intern bei der Planung)
    reliant_return: int = 0    # beim Betreten / Kampfschaden am Spieler: Kreatur bis Manawert N aus dem Friedhof
    gy_draw_loss: int = 0      # gy_draw: dazu N Leben verlieren (Relentless Drednok)
    gy_ability_sorcery: bool = False  # gy_ability nur als Hexerei (Photosynthetic Physician)
    gy_bottom_life: tuple = ()  # "{K}, Put this card from your graveyard on the bottom of your library: N Leben"
    gy_bottom_ability: tuple = ()  # "{K}, {T}: Put target card from your graveyard on the bottom of your library"
    combat_exile_counter: tuple = ()  # Kampfbeginn: {K} und eine Friedhofskarte exilieren: Marke (Sylvia Tilly)
    etb_mill_land: int = 0     # Betreten: Mill N, dann ein Land aus dem Friedhof auf die Hand, sonst Treasure
    # TRK Paket J (Tappen und Stun)
    etb_tap_opp: int = 0       # Betreten: gegnerische Kreatur tappen (1), dazu Stun-Marke (2)
    became_tapped: tuple = ()  # "Whenever ~ becomes tapped": ("life", n), ("draw_if_gear", n),
    #                            ("surveil_or_draw", n, Power), ("promotion", Marken, Schaden), ("loot",)
    spacecraft_hexproof: bool = False  # im eigenen Zug haben eigene Raumschiffe Hexproof (Hemmer)
    untap_ability: tuple = ()  # "Untap target creature / another target permanent": (Zahlungswege, sich tappen)
    tap_ping: int = 0          # "{T}: N damage to each opponent" (Tal Shiar Analyst)
    cast_untap: bool = False   # Nichtkreatur-Zauber: enttappt sich (Tal Shiar Analyst)
    artifact_shroud: bool = False  # kein Ziel von Faehigkeiten gegnerischer Artefakte (Species 8472)
    target_token: object = None  # eigene Kreatur wird Ziel des Gegners: dieses Token getappt (MACO Strike Team)
    # TRK Paket F (Federation: X = Kreaturtypen unter den eigenen Nicht-Borg-Kreaturen)
    fed_dig: bool = False      # Betreten: oberste X Karten ansehen, eine auf die Hand (Hoshi Sato)
    fed_pump: tuple = ()       # "{K}, {T}: Target creature you control gets +X/+X", nur als Hexerei (Captain Archer)
    fed_draw: bool = False     # Kampfbeginn: je fuenf Typen eine Karte, ab drei Karten zwei Marken auf alle (Sarek)
    fed_copy: bool = False     # Instant/Sorcery aus dem Friedhof exilieren und X-mal kopieren (Infinite Diversity)
    fed_mana: int = 0          # Land "{N}, {T}: X Mana einer Farbe" (Starfleet Academy): N
    # TRK Paket G (Quest-Missionen)
    mission: tuple = ()        # (Ausloeser, Token-Card oder None, Schwelle): "artifact_enters", "noncreature_cast",
    #                            "creature_dies", "landfall", "creature_enters"
    # TRK Paket I (Kartenfluss)
    top_dig: tuple = ()        # oberste N ansehen, eine passende auf die Hand: (N, Filter, Rest in den Friedhof);
    #                            Filter "artifact", "plains_perm3", "noncreature_nonland", "any" (muss nehmen)
    reveal_lands: tuple = ()   # Laender von oben getappt aufs Feld: ("until", 2) bis zwei Laender, ("top", 5) eins
    tutor: tuple = ()          # Bibliothek nach einer Karte dieser Typen durchsuchen, auf die Hand ("aura", "whale")
    sac_draw: tuple = ()       # "you may sacrifice another creature or artifact. If you do, draw N": ("etb"/"attack", N)
    draw_double: bool = False  # Mr. Spock: "If you would draw a card, draw two cards instead" (614.1)
    draw_counter: bool = False  # Data: je gezogene Karte eine +1/+1-Marke
    counter_hit_draw: bool = False  # Phlox: eigene Kreatur mit Marke trifft den Spieler: ziehen
    equip_attack_surveil: int = 0  # Tricorder: ausgeruestete Kreatur greift an: Surveil N
    main1_loot_lands: int = 0  # Seven of Nine: Main 1 ziehen, abwerfen ausser mit N verschieden benannten Laendern
    double_life_draw: bool = False  # Live Long and Prosper
    enchant_cast_draw: bool = False  # Dathon: Verzauberung gewirkt: ziehen, Saga: 2 Schaden an jedem Gegner
    landfall_mana: tuple = ()  # Dal R'El: Landfall, eine Mana-Einheit (Farben zur Wahl)
    kicker: tuple = ()  # Kicker mit Mana (702.33): Zahlungswege der Zusatzkosten
    kicker_sac: bool = False  # Eject the Warp Core: Kicker durch Opfern eines Artefakts oder einer Kreatur
    counter_mv: int = 0  # Highly Illogical: ohne Kicker nur Zauber mit hoechstens diesem Manawert
    mirror_copy: bool = False  # Mirror Universe Intrusion: Kopie mit Menace, mit Kicker von jeder Kreatur
    face_copy: bool = False  # Face Yourself (FRA): Token-Kopien aller Kreaturen eines Spielers mit Haste
    officer_tutor: tuple = ()  # Picard: (N Officers tappen, Charge-Marken) - Raumschiff aus der Bibliothek
    tap2_counter: bool = False  # Worf: zwei Artefakte/Kreaturen tappen: +1/+1-Marke (nur als Sorcery)
    kira_attack: bool = False  # Kira Nerys: Kreaturen kommen waehrend unseres Angriffs angreifend ins Spiel
    kira_pump: int = 0  # Kira Nerys: andere eigene Kreatur kommt: +N/+N bis Rundenende
    nog_levels: bool = False  # Nog als Rogue: {1} Scout, dann {3} Officer
    nog_officer: bool = False  # Nog als Officer: Laender aus dem Friedhof, ein zusaetzlicher Landdrop
    ally_enter_counter: int = 0  # Deanna Troi: andere eigene Kreaturen kommen mit N zusaetzlichen +1/+1-Marken
    officer_token_power: int = 0  # Academy Instructor: +N/+0 je eigenem Officer-Token
    etb_mana: int = 0  # Modus beim Betreten: N Mana einer Farbe (Culber and Stamets)
    sac_klingon: tuple = ()  # General Chang: Kosten von "Sacrifice a creature: Marke auf jeden Klingonen"
    main1_counter_mana: bool = False  # Jadzia Dax: Main 1 Marke auf sich, dann {G} je Marke
    channel_counter: tuple = ()  # Jadzia Dax (Transfer Symbiont): (Kosten, N Marken) aus der Hand abwerfen
    creature_enter_life: int = 0  # Sickbay: eigene Kreatur kommt: N Leben
    lead_pump: tuple = ()  # Picard, Leading by Example: Kosten von "{T}: andere Kreatur +X/+X" (X = seine Power)
    tea_ability: tuple = ()  # Tea, Earl Grey, Hot: (Kosten, Schaden an den Gegner, Leben) beim Opfern
    end_discard: int = 0  # Armus: im eigenen Endsegment wirft der Gegner N Karten ab
    pump_death_draw: bool = False  # A Good Day to Die: stirbt die Kreatur in diesem Zug, ziehen
    treasure_ability: tuple = ()  # Savvy Profiteer: Kosten von "{T}: Treasure"
    quark: bool = False  # Quark: Treasure in jedem Upkeep, Treasure duerfen nicht geopfert werden
    team_mana: tuple = ()  # Rok-Tahk: eigene Kreaturen haben "{T}: Add ..." (Mana-Einheiten)
    dukat: bool = False  # Gul Dukat: in jedem Endsegment verliert der Gegner sein in diesem Zug verlorenes Leben
    station_combat_token: tuple = ()  # D-7 Battle Cruiser: (Stufe, Token) zu Kampfbeginn, im Endsegment geopfert
    combat_token: object = None  # L'Rell: Token zu Kampfbeginn (Haste, im Endsegment geopfert)
    sac_surveil: tuple = ()  # L'Rell: (Kosten, N) - andere Kreatur oder Artefakt opfern: Surveil N
    modes_all_empty_hand: bool = False  # Captain Kirk: ohne Handkarten alle Modi
    discard_first: bool = False  # Modus "Discard a card, then draw a card" (Captain Kirk)
    kobayashi: object = None  # Kobayashi Maru Scenario: das Officer-Token des Modus Transport
    end_dilemma_tokens: object = None  # Captain Benjamin Sisko: Token je Dilemma in diesem Zug im Endsegment
    sac_trample_draw: bool = False  # Gowron: andere Kreatur opfern: Trample, bei einem Klingonen ziehen, 1 Leben
    self_sac_destroy: tuple = ()  # Kirk, Commanding Officer: Kosten von "sich opfern: Artefakt/Verzauberung zerstoeren"
    dahar_sac: bool = False  # Dahar Master: der Schaden beim Betreten nur, wenn ein Nichtland-Permanent geopfert wird
    targ_sac: bool = False  # Targ Wrangler: hat er angegriffen, im Endsegment ein Nichtland-Permanent opfern
    mccoy_save: bool = False  # Dr. McCoy, Surly Surgeon: andere Kreatur mit Marke: Marken weg statt zerstoert
    bones_return: bool = False  # Bones McCoy (Modus): Nicht-Doctor-Permanent aus dem Friedhof auf die Hand
    bones_protect: bool = False  # Bones McCoy (Modus): stirbt die Kreatur in diesem Zug, kommt sie mit Marke zurueck
    gy_hate: bool = False  # Raffi Musiker (Modus): eine Karte aus einem Friedhof exilieren
    etb_clue: int = 0  # Raffi Musiker (Modus): Investigate beim Betreten
    lorca_return: tuple = ()  # Gabriel Lorca: Kosten, um ihn bei einem Dilemma aus dem Friedhof zu holen
    needs_many: bool = False  # The Needs of the Many: Kreatur opfern, Team Hexproof/Indestructible, kein Schaden
    threshold_exile: bool = False  # De-evolve: ab Threshold die verzauberte Kreatur in jedem Upkeep exilieren
    tell_me: tuple = ()  # Tell Me What You See: (Leben, Surveil), sonst ziehen wir
    dilemma_bounce_self: bool = False  # Tell Me What You See: bei einem Dilemma zurueck auf die Hand
    cast_from_exile: bool = False  # Khan, Vengeful Heart: aus dem eigenen Exil wirkbar
    exile_removal: bool = False  # Removal-Zauber exiliert statt zu zerstoeren ("Exile target creature")
    sac_creature_cost: bool = False  # Zusatzkosten: eine Kreatur opfern (The Needs of the Many)
    opp_minus_power: int = 0  # V'Ger (Modus): gegnerische Kreaturen -N/-0 bis zu unserem naechsten Zug
    hand_exile: str = ""  # Salt Vampire ("draw": er zieht) bzw. Zero ("tax": spielbar fuer {2} mehr)
    kai_name: bool = False  # Kai Winn: gewaehlter Name; zaubert der Gegner ihn, verliert er 3 Leben
    uhura_number: bool = False  # Nyota Uhura: gewaehlte Zahl; zaubert der Gegner diesen Manawert, ziehen wir
    bluff: bool = False  # Brazen Bluff: gegen einen gegnerischen Nichtkreatur-Zauber
    caretaker: bool = False  # The Caretaker: nach einem Dilemma im Endsegment eine Karte des Gegners gratis
    threaten_mv: int = 0  # Worf, Intelligence Contractor: gegnerische Kreatur bis Manawert N bis Rundenende
    sunburst_bomb: bool = False  # Engineered Explosives: Sunburst, opfern: Nichtland-Permanents mit MW = Marken
    peace: bool = False  # Peace in Our Time
    infiltrate: bool = False  # Dominion Infiltration: X Kopien gegnerischer Kreaturen mit Haste
    charge_double: bool = False  # Geordi La Forge: Charge-Marken auf eigene Artefakte doppelt
    zefram_top: bool = False  # Zefram Cochrane: einmal je eigenem Zug ein Artefakt von oben wirken
    zefram_charge: int = 0  # Zefram Cochrane: eigene Raumschiffe kommen mit N Marken mehr
    cloak_hexproof: bool = False  # Romulan Bird-of-Prey: Hexproof, solange es keine Kreatur ist
    cast_charge: int = 0  # Romulan Bird-of-Prey: Nichtkreatur-Zauber: N Charge-Marken, solange keine Kreatur
    charge_impulse: bool = False  # Enterprise-D: erste Charge-Marken im Zug: oberste Karte exilieren, spielbar
    warp_charge: tuple = ()  # Warp Core: (Kosten, N) - {T}: N Charge-Marken auf ein Raumschiff
    artifact_mana: tuple = ()  # Isolinear Processor: Mana nur fuer Artefakt-Zauber
    cast_copy: bool = False  # Combadge: beim Wirken eine Token-Kopie
    communicator_unblock: bool = False  # Combadge: Communicator, unblockbar mit einer zweiten
    data_counter: bool = False  # Lt. Cmdr. Data: jeder Nichtkreatur-Zauber: Marke
    data_draw: tuple = ()  # Lt. Cmdr. Data: (Kosten, N Marken entfernen) - ziehen
    dathon_counter: tuple = ()  # Dathon: Kosten von "noch eine Marke auf eine eigene Verzauberung"
    seven_79: tuple = ()  # Seven of Nine: Kosten von "Grund-P/T 7/9" (ab 7 verschieden benannten Laendern)
    ghost_blink: bool = False  # Ghost of Illyria: eigenes Nichtland-Permanent bis zum Endsegment exilieren
    miles_bounce: bool = False  # Miles O'Brien: eigene Kreatur oder eigenes Artefakt auf die Hand
    returned_draw: bool = False  # Miles O'Brien: ziehen, wenn in diesem Zug ein Permanent auf die Hand kam
    q_stack: bool = False  # Q: Nichtland-Karte von oben exilieren, Kopien davon wirken
    riker_lands: int = 0  # Will Riker: zu Kampfbeginn N Laender von oben, im Endsegment geopfert
    extra_land: int = 0  # "You may play an additional land on each of your turns" (Janeway)
    explore_enter: bool = False  # Captain Janeway: kommt eine eigene Kreatur, explort sie
    top_lands: bool = False  # Captain Pike: Laender von oben spielen
    genesis_swap: tuple = ()  # Genesis Device: Kosten von "Laender opfern, ebenso viele suchen"
    discover: int = 0  # U.S.S. Discovery: Discover N beim Betreten und Angriff
    ds9_reveal: int = 0  # Deep Space 9: beim Betreten und im Upkeep N Karten, Permanents ins Spiel
    holodeck: bool = False  # The Holodeck: einmal je eigenem Zug ein Permanent aus dem Friedhof spielen
    lifegain_double: bool = False  # Dr. Beverly Crusher: Lebensgewinn-Ausloeser eigener Permanents doppelt
    tribble_copy: bool = False  # Troubling Tribbles: im Upkeep eine Token-Kopie
    saboteur_copy: bool = False  # Dominion Saboteur: kommt als Kopie (nicht legendaer) mit den Marken
    georgiou: bool = False  # Georgiou: kein Verlieren bei 0 Leben; Endsegment 3 Leben, ziehen, ggf. 10 Officers
    mbenga: bool = False  # Dr. M'Benga: Marken auf eigene Kreaturen doppelt, andere mit Marken Hexproof
    holo_tokens: object = None  # Holo-Engineer: eigene Token werden stattdessen diese 3/3-Illusion
    gray_copy: bool = False  # Gray and Adira: nach Nichtkreatur-Zauber zu Kampfbeginn eine Kopie mit Haste
    token_copy: bool = False  # Replicator: {2}, {T}: getappte Kopie eines eigenen Tokens
    phase_lock: bool = False  # The City on the Edge of Forever: Human-Token "Permanents can't phase in"
    sisko_dig: tuple = ()  # Captain Benjamin Sisko: Kosten von "Top 5 exilieren, Zauber bis MV = Officers gratis"
    gwyndala_copy: tuple = ()  # Gwyndala: Kosten von "Equipment-Token werden Kopie einer Ausruestung"
    lwaxana_echo: tuple = ()  # Lwaxana Troi: Kosten von "Ausloeser einer anderen Kreatur doppelt, solange getappt"
    # SOS Paket A (Nutzer 2026-11-14), siehe cards_sos.py
    attack_life: tuple = ()  # greift sie an: (Lebensverlust jedes Gegners, eigener Lebensgewinn) (Shopkeeper's Bane)
    etb_rummage: bool = False  # Betreten: "you may discard a card. If you do, draw a card." (Rubble Rouser)
    combat_draw_loss: int = 0  # combat_draw: dazu N Leben verlieren (Snooping Page)
    tap_spell: tuple = ()  # Zauber tappt eine gegnerische Kreatur: (Stun im eigenen Zug, Stun sonst, Stun je X)
    kw_choice: tuple = ()  # "gains your choice of A or B until end of turn": (A, B) (Practiced Offense)
    discard_cost: int = 0  # Zusatzkosten: N Karten abwerfen (Seize the Spoils)
    # SOS Paket B (Prepared)
    prepare_on: tuple = ()  # Ausloeser, die die Kreatur prepared machen (cards_sos.prepare_triggers)
    brainstorm: int = 0  # nach dem Ziehen N Handkarten oben auf die Bibliothek (Brainstorm)
    reanimate_any: bool = False  # Kreaturenkarte aus irgendeinem Friedhof aufs Feld, Leben = Manawert (Reanimate)
    tomekeeper: bool = False  # Betreten: eine Kreatur prepared oder unprepared machen (Biblioplex Tomekeeper)
    opp_draws: int = 0  # der Gegner zieht N Karten ("you and target opponent each draw", Secret Rendezvous)
    # SOS Paket C (Leben, Infusion)
    growth_counter: bool = False  # Lebensgewinn: Wachstumsmarke (Comforting Counsel; Statik ueber cond_static "growth")
    lifegain_counter_types: tuple = ()  # Lebensgewinn: (N Marken, Kreaturtypen) auf jede eigene Kreatur dieser Typen
    death_drain: tuple = ()  # eigene Kreatur stirbt: (Lebensverlust Gegner, Leben, nur Power/Toughness <= 1)
    end_death_draw: int = 0  # eigenes Endsegment: N ziehen, wenn in diesem Zug eine eigene Kreatur starb
    infusion_loss: int = 0  # Removal: mit Lebensgewinn verliert der Kontrolleur N Leben (Foolish Fate)
    infusion_debuff: int = 0  # Betreten mit Lebensgewinn: gegnerische Kreatur -N/-N (Poisoner's Apprentice)
    infusion_counters: int = 0  # Betreten mit Lebensgewinn: N Marken auf sich (Old-Growth Educator)
    infusion_kw: tuple = ()  # Kampftrick mit Lebensgewinn: dazu diese Schluesselwoerter (Efflorescence)
    infusion_sacrifice: bool = False  # eigenes Endsegment ohne Lebensgewinn: ein Permanent opfern (Tragedy Feaster)
    infusion_reanimate: bool = False  # eigenes Endsegment mit Lebensgewinn: Kreatur bis MW = Leben zurueck (Moseo)
    dig_infusion: bool = False  # top_dig: mit Lebensgewinn zwei statt einer Karte (Follow the Lumarets)
    x_life: bool = False  # "Target player gains X life": wir, X = freies Mana (Stream of Life)
    # SOS Paket D (Friedhof)
    end_gy_draw: int = 0  # eigenes Endsegment: N ziehen, wenn in diesem Zug eine Karte den Friedhof verliess
    attack_gy_pump: tuple = ()  # "Whenever you attack", Karte verliess den Friedhof: ein Angreifer +P/+T (Living History)
    gy_combat_return: tuple = ()  # im Friedhof: nach Kampfschaden am Spieler Kosten zahlen, auf die Hand (Killian's Conf.)
    rubble_ping: bool = False  # "{T}, Exile a card from your graveyard: Add {R}. ... 1 damage to each opponent"
    cauldron_reanimate: tuple = ()  # Kosten von "{T}, Sacrifice a creature: Return target creature card ..." (Hexerei)
    combat_exile_gy: bool = False  # Kampfbeginn: bis zu eine Karte aus einem Friedhof exilieren
    x_regrowth: bool = False  # "Return up to X target instant and/or sorcery cards" (Divergent Equation)
    self_exile: bool = False  # "Exile <Name>.": der Zauber geht ins Exil statt in den Friedhof
    scrollsmith: bool = False  # Betreten: Nichtkreatur-Nichtland-Karte aus dem Friedhof exilieren, bis Ende des
    #                            naechsten eigenen Zugs wirkbar (Practiced Scrollsmith)
    named_gy_pump: bool = False  # +X/+0 und Trample, X = 1 + gleichnamige Karten im Friedhof (Ancestral Anger)
    # SOS Paket E (Increment, Fractals)
    increment: bool = False  # Increment: ausgegebenes Mana > Power oder Toughness -> +1/+1-Marke
    x_cost: bool = False  # {X} in den Manakosten
    counter_draw: int = 0  # Marken kommen auf sie: N ziehen (Pensive Professor)
    counter_mana: bool = False  # Marken kommen auf sie: ein Mana jeder Farbe (Berta)
    fractal_tender: int = 0  # jedes Endsegment, wenn in diesem Zug eine Marke auf sie kam: Fractal mit N Marken
    death_fractal: bool = False  # stirbt sie mit Marken: Fractal-Token mit diesen Marken (Ambitious Augmenter)
    tester_move: bool = False  # Kampfbeginn: {X} zahlen, X Marken auf eine andere Kreatur (Tester of the Tangential)
    fractal_drawn: bool = False  # Fractal mit X Marken, X = in diesem Zug gezogene Karten (Fractal Anomaly)
    fractal_gift: bool = False  # X Fractals, dann X Marken auf jeden eigenen Fractal (Oracle's Gift)
    fractal_ability: tuple = ()  # (Kosten, "snw"/"x"): {T}-Faehigkeit Fractal mit X Marken (Emil, Berta)
    x_cast_unblockable: bool = False  # Zauber mit {X} gewirkt: unblockbar bis Rundenende (Matterbending Mage)
    tap_targets: int = 1  # tap_spell: so viele Kreaturen (Homesickness)
    # SOS Paket F (Opus, Converge, Mana)
    converge_counters: bool = False  # kommt mit einer Marke je Farbe des ausgegebenen Manas
    converge_creature_counters: bool = False  # Kreaturzauber: so viele zusaetzliche Marken wie Farben (Wildgrowth)
    converge_draw: int = 0  # Betreten: X ziehen (X = Farben), dann N abwerfen (Transcendent Archaic)
    converge_exile: bool = False  # Betreten: gegnerische Kreatur mit Manawert <= X exilieren (Sundering Archaic)
    converge_discard: bool = False  # der Gegner wirft X Karten ab (Arcane Omens)
    instsorc_mana: object = 0  # Mana nur fuer Instants/Sorceries (als Kostensenkung): N oder "lands" (je Land 1)
    hand7_draw: bool = False  # "{T}: Draw a card. Activate only if you have seven or more cards in your hand"
    power_mana: bool = False  # "{T}: Add an amount of {G} equal to this creature's power" (Topiary Lecturer)
    counter_alts_instsorc: tuple = ()  # Counterspell gegen Instant/Sorcery billiger: diese Zahlungswege (Brush Off)
    diary: bool = False  # Diary of Dreams: Seitenmarke je Instant/Sorcery, "{5}, {T}: Draw" je Marke {1} billiger
    instsorc_life: int = 0  # "{T}: You gain N life", nur nach einem Instant/Sorcery in diesem Zug (Potioner's Trove)
    instsorc_treasure: bool = False  # "{T}: Create a Treasure token", nur nach einem Instant/Sorcery (Sanar)
    discard_after: int = 0  # nach dem Ziehen N abwerfen (Rapturous Moment)
    add_mana: tuple = ()  # Mana beim Aufloesen (Mana-Einheiten), fuer Instants danach (Rapturous Moment)
    # SOS Paket G (Kartenfluss, Suche)
    dig_two_gy: bool = False  # top_dig: zwei statt einer, wenn ein Instant und eine Sorcery im Friedhof liegen
    dig_creatures: bool = False  # top_dig: N = Zahl der eigenen Kreaturen (Stirring Honormancer)
    zimone: bool = False  # oberste 5: bis zu zwei Kreaturen/Laender, Laender getappt aufs Feld, Kreaturen auf die Hand
    hand_dig: tuple = ()  # Kosten von "Discard this card: oberste 2, eine auf die Hand, eine in den Friedhof"
    x_dig: bool = False  # Zauber mit {X} gewirkt: oberste X ansehen, eine auf die Hand (Geometer's Arthropod)
    land_from_hand: bool = False  # nach dem Ziehen ein Land aus der Hand getappt aufs Feld (Embrace the Paradox)
    mind_matter: bool = False  # X ziehen, dann ein Permanent bis Manawert X aus der Hand getappt aufs Feld
    planar: bool = False  # zwei Laender opfern, vier Basic Lands getappt suchen (Planar Engineering)
    colossus_death: bool = False  # stirbt sie: beliebig viele abwerfen, so viele plus eins ziehen
    mathemagics: bool = False  # 2^X Karten ziehen
    mill_play: int = 0  # Betreten: N millen, in diesem Zug spielbar (Tablet of Discovery)
    mill_play_ability: bool = False  # "{T}: Mill a card. You may play that card this turn." (Ark of Hunger)
    bind_life: bool = False  # sieben millen, eine Kreatur davon aufs Feld (Bind to Life)
    mind_roots: bool = False  # der Gegner wirft zwei ab, ein Land davon getappt zu uns (Mind Roots)
    # SOS Paket H (Interaktion)
    infusion_wrath: bool = False  # mit Lebensgewinn: alle Kreaturen zerstoeren statt des Removals (Withering Curse)
    rivalry: bool = False  # X Leben zahlen, alle Artefakte und Kreaturen mit Manawert <= X zerstoeren
    ennis_blink: bool = False  # Betreten: eigene Kreatur bis zum naechsten Endsegment exilieren (Ennis)
    exile_counter: bool = False  # eigenes Endsegment: Marke, wenn in diesem Zug Karten ins Exil kamen (Ennis)
    trick_death_draw: bool = False  # Kampftrick: stirbt eine der Kreaturen in diesem Zug, ziehen (Rabid Attack)
    trudge: bool = False  # kommt mit 3 - X Stun-Marken, bei X <= 2 getappt (Slumbering Trudge)
    molten_note: bool = False  # Schaden = ausgegebenes Mana (X + 2) an eine Kreatur, eigene Kreaturen enttappen
    steal_show: bool = False  # ueberzaehlige Laender abwerfen und neu ziehen, Schaden = Instants/Sorceries im Friedhof
    land_destroy: bool = False  # "Destroy target nonbasic land" (Rocket Volley)
    # SOS Paket I (Kopieren, aus dem Friedhof wirken)
    sparks: bool = False  # Choreographed Sparks: eigenen Instant/Sorcery oder Kreaturzauber kopieren (Haste-Token)
    uncopyable: bool = False  # "This spell can't be copied."
    mica_copy: bool = False  # Instant/Sorcery gewirkt: Artefakt (Treasure) opfern, kopieren (Mica)
    copy_next_spell: bool = False  # der naechste Instant/Sorcery in diesem Zug wird kopiert (Striking Palette)
    self_copy_infusion: bool = False  # beim Wirken mit Lebensgewinn kopiert (Lumaret's Favor)
    aziza_copy: bool = False  # Instant/Sorcery gewirkt: drei Kreaturen tappen, kopieren (Aziza)
    self_copy_creature: bool = False  # beim Wirken mit eigener Kreatur kopierbar (Social Snub)
    each_sacrifice: bool = False  # jeder Spieler opfert eine Kreatur (Social Snub)
    flashback_grant: bool = False  # Instant/Sorcery im Friedhof bekommt Flashback zu den Manakosten (Flashback)
    dawning_attack: bool = False  # greift sie an: Instant/Sorcery aus dem Friedhof kostenlos, danach Exil
    flashback_tap3: bool = False  # Flashback durch Tappen von drei eigenen Kreaturen (Group Project)
    nita: bool = False  # Nita: Zauber des Gegners aus seinem Friedhof wirken, dann Marken auf jede eigene Kreatur
    applied_geometry: bool = False  # Token-Kopie einer eigenen Kreatur als 0/0-Fractal mit sechs Marken
    token_copy_creature: bool = False  # Token-Kopie einer eigenen Kreatur (Echocasting Symposium)
    # SOS Paket J (schwerste Einzelkarten)
    pay_x_life: bool = False  # Zusatzkosten "pay X life" (Vicious Rivalry, Fix What's Broken; X waehlt der Effekt)
    paradigm: bool = False  # Lesson mit Paradigm: nach dem ersten Aufloesen ins Exil, jede erste Main Phase gratis
    capstone: bool = False  # Improvisation Capstone: oberste Karten bis Manawert 4 exilieren, Zauber davon gratis
    fractalize: bool = False  # Kreatur bekommt Grund-P/T X+1 bis Rundenende (Kampftrick)
    pox: bool = False  # Pox Plague: jeder verliert die Haelfte von Leben, Hand und Permanents
    fix_broken: bool = False  # Fix What's Broken: Artefakte und Kreaturen mit Manawert X aus dem Friedhof
    reckoning: bool = False  # Moment of Reckoning: bis zu vier Modi (zerstoeren / zurueckholen)
    storm_grant: bool = False  # eigene Instants/Sorceries haben Storm (Prismari)
    cascade: bool = False  # Cascade (Quandrix selbst)
    cascade_grant: bool = False  # eigene Instants/Sorceries aus der Hand haben Cascade (Quandrix)
    casualty_grant: bool = False  # eigene Instants/Sorceries haben Casualty 1 (Silverquill)
    affinity_grant: bool = False  # eigene Instants/Sorceries haben Affinity fuer Kreaturen (Witherbloom)
    zaffai: bool = False  # einmal je eigenem Zug einen Instant/Sorcery aus der Hand gratis
    grandeur: bool = False  # Page, Loose Leaf: zweite Page abwerfen, bis zu einem Instant/Sorcery aufdecken
    untap_option: bool = False  # "You may tap or untap target creature": eigene Mana-Kreatur enttappen (Rejoinder)
    # SDS (Stardates, Bonusblatt in TRK)
    draw_life: int = 0  # Sheoldred: "Whenever you draw a card, you gain N life"
    opp_draw_loss: int = 0  # Sheoldred: "Whenever an opponent draws a card, they lose N life"
    red_plus_two: bool = False  # Torbran: eigene rote Quellen machen Gegnern und ihren Permanents 2 Schaden mehr
    team_counter_mana: tuple = ()  # Rishkar: eigene Kreaturen mit einer Marke haben "{T}: Add {G}" (Manaeinheiten)
    removal_draw: bool = False  # Ertai: "Destroy ... Its controller draws a card"
    countered_draw: bool = False  # Ertai: "Counter target spell ... Its controller draws a card"
    sweep_draw: bool = False  # Decree of Pain: eine Karte je so zerstoerter Kreatur
    cycling: tuple = ()  # Decree of Pain: Cycling-Kosten (nur mit cycle_sweep, Cycling allein ist nicht modelliert)
    cycle_sweep: int = 0  # Decree of Pain: "When you cycle this card, all creatures get -N/-N until end of turn"
    upkeep_punish: int = 0  # Mogis: im Upkeep jedes Gegners N Schaden, ausser er opfert eine Kreatur
    god_devotion: tuple = ()  # Theros-Gott: (Farben, N) - nur ab Devotion N eine Kreatur (Mogis)
    god_pt: tuple = ()  # Theros-Gott als Kreatur: (Power, Toughness, Schluesselwoerter)
    untap_legendary: tuple = ()  # Land Minamo: Kosten von "{U}, {T}: Untap target legendary permanent"
    fear_legendary: tuple = ()  # Land Shizo: Kosten von "{B}, {T}: Target legendary creature gains fear"
    tower_sac_mana: tuple = ()  # Land Phyrexian Tower: "{T}, Sacrifice a creature: Add {B}{B}" (Manaeinheiten)
    filter_any: bool = False  # Land Talon Gates: "{1}, {T}: Add one mana of any color"
    hand_land: tuple = ()  # Land Talon Gates: Kosten von "{4}: Put this card from your hand onto the battlefield"
    etb_phase_out: bool = False  # Land Talon Gates: "When this land enters, up to one target creature phases out"
    legend_colors_pt: bool = False  # Sisay: +1/+1 je Farbe unter anderen eigenen legendaeren Permanents
    death_double: bool = False  # Drivnod: Tod-Ausloeser eigener Permanents loesen ein weiteres Mal aus
    gy_indestructible: tuple = ()  # Drivnod: (Farbe der Phyrexian-Symbole, deren Anzahl, Kreaturenkarten exilieren)
    end_impulse: int = 0  # Prosper: eigenes Endsegment oberste N Karten ins Exil, bis Ende des naechsten Zugs spielbar
    exile_play_treasure: bool = False  # Prosper: "Whenever you play a card from exile, create a Treasure token"
    second_spell_impulse: int = 0  # Stella Lee: zweiter Zauber im Zug -> oberste Karte ins Exil, spielbar
    stella_copy: bool = False  # Stella Lee: {T}: eigenen Instant/Sorcery kopieren, ab drei Zaubern in diesem Zug
    riku_modal: bool = False  # Riku: eigener modaler Zauber -> bis zu X von Exil/Marke+Trample/Bird-Token
    attack_double: bool = False  # Isshin: Angriffs-Ausloeser eigener Permanents loesen ein weiteres Mal aus
    alt_sac_white: bool = False  # Flare of Fortitude: statt Mana eine eigene weisse Nicht-Token-Kreatur opfern
    galina_steal: tuple = ()  # Empress Galina: Kosten von "{U}{U}, {T}: Gain control of target legendary permanent"
    landwalk: str = ""  # Landwalk (702.14): Landtyp, z. B. "island" (Thada Adel)
    thada_steal: bool = False  # Thada Adel: Kampfschaden am Spieler -> Artefakt aus seiner Bibliothek, in diesem Zug spielbar
    opp_mill_double: bool = False  # Bruvac: Gegner millen doppelt so viele Karten
    # SOS-Todos (2026-11-29)
    ritual_mana: tuple = ()  # Ritual (Seething Song): Mana beim Aufloesen, nur fuer die Main Phase (battle.ritual_mana)
    gy_hate_bottom: tuple = ()  # Sundering Archaic: Kosten von "Put target card from a graveyard on the bottom ..."
    sac_perm_cost: tuple = ()  # Mana-Kosten zu sac_perm_removal (Shattered Acolyte: {1})
    land_surveil: tuple = ()  # Land: Kosten von "<Mana>, {T}: Surveil 1" (SOS-Tri-Laender)
    prepare_land: tuple = ()  # Land: Kosten von "<Mana>, {T}: Target creature becomes prepared" (Skycoach Waypoint)
    fetch_basic: bool = False  # Land: "{T}, Sacrifice: basic land onto the battlefield tapped" (Terramorphic Expanse)
    hall_instsorc: bool = False  # Land: "{T}, Pay 1 life: any color, only for instants/sorceries" (Great Hall)


LANDCYCLE_RE = re.compile(
    r"(basic land|plains|island|swamp|mountain|forest|land)cycling\s*((?:\{[^}]+\})+)", re.I)
TAPPED_RE = re.compile(r"enters( the battlefield)? tapped")


def land_tap_info(card, front):
    """Liest aus dem Kartentext, ob/wann ein Land getappt ins Spiel kommt.
    Modi: no (nie), tapped (immer), tapped? (Bedingung nicht modelliert -> wie 'tapped' gezaehlt),
          fast (untapped, wenn hoechstens 2 andere Laender), slow (untapped ab 2 anderen Laendern),
          check (untapped, wenn du einen der genannten Landtypen kontrollierst),
          planeswalker (untapped, wenn du einen Planeswalker kontrollierst),
          jace (untapped, wenn du einen Jace kontrollierst oder eine Jace-Karte von der Hand zeigst)."""
    text = (front.get("oracle_text") or card.get("oracle_text") or "").lower()
    if not TAPPED_RE.search(text):
        return "no", ()
    if "pay 2 life" in text:        # Shock-Land: Leben wird bezahlt
        return "no", ()
    if "two or fewer other lands" in text:
        return "fast", ()
    if "two or more other lands" in text:
        return "slow", ()
    if re.search(r"unless you control an? planeswalker", text):
        return "planeswalker", ()
    if "behold a jace" in text:
        return "jace", ()
    m = re.search(r"unless you control ((?:an? [a-z]+(?:,? or |, | or )?)+)", text)
    if m:
        types = tuple(sorted(set(re.findall(r"an? ([a-z]+)", m.group(1)))))
        if types:
            return "check", types
    return ("tapped?" if "unless" in text else "tapped"), ()


def enters_tapped(land, battlefield, walker=False, jace=False):
    """Kommt dieses Land mit den bereits liegenden Laendern getappt ins Spiel?
    walker: ein Planeswalker liegt auf dem Tisch; jace: ein Jace liegt auf dem Tisch oder eine Jace-Karte ist auf der
    Hand (nur fuer Laender mit Planeswalker- bzw. Jace-Bedingung von Bedeutung)."""
    mode = land.tap_mode
    if mode == "no":
        return False
    if mode == "fast":
        return len(battlefield) > 2
    if mode == "slow":
        return len(battlefield) < 2
    if mode == "check":
        return not any(set(l.land_types) & set(land.tap_arg) for l in battlefield)
    if mode == "planeswalker":
        return not walker
    if mode == "jace":
        return not jace
    return True  # tapped / tapped?


def tap_tag(mode, arg):
    return {
        "no": "",
        "tapped": t("   [getappt]"),
        "tapped?": t("   [getappt (Bedingung nicht modelliert)]"),
        "fast": t("   [getappt ab dem 4. Land]"),
        "slow": t("   [getappt, solange weniger als 2 andere Laender]"),
        "check": t("   [getappt, ausser du kontrollierst: {lands}]", lands="/".join(arg)),
        "planeswalker": t("   [getappt, ausser du kontrollierst einen Planeswalker]"),
        "jace": t("   [getappt, ausser du kontrollierst oder zeigst einen Jace]"),
    }[mode]


_DRAW_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
_DRAW_N = r"(a|an|one|two|three|four|five|six|seven|\d+) cards?\."
# Zauber: "Draw N cards." am Zeilenanfang (Twinned Vision: nicht von der Hand gewirkt kommt nie vor)
DRAW_SPELL_RE = re.compile(r"^draw " + _DRAW_N +
                           r"(\s*if this spell wasn't cast from your hand, draw [^.]* instead\.)?(?=\s|$)")
# Bleibende Karte: "When this creature enters, draw N cards."
DRAW_ETB_RE = re.compile(r"^when (this [a-z]+|~) enters, draw " + _DRAW_N + r"(?=\s|$)")


def _name_to_tilde(low, name):
    """Ersetzt den Kartennamen (als ganzes Wort) durch "~", damit Texte wie "When <Name> enters" erkannt werden."""
    if not name:
        return low
    return re.sub(r"(?<![a-z])" + re.escape(name.lower()) + r"(?![a-z])", "~", low)


def draw_line(line, spell_face, name=""):
    """Erkennt Ziehen mit fester Zahl am Anfang einer Textzeile (ohne Erinnerungstext). Gibt (Anzahl, Resttext in
    Kleinbuchstaben) zurueck; (0, Zeile) wenn nichts Modelliertes darin steht."""
    low = _name_to_tilde(line.lower().strip(), name)
    m = (DRAW_SPELL_RE if spell_face else DRAW_ETB_RE).match(low)
    if not m:
        return 0, low
    word = m.group(1) if spell_face else m.group(2)
    return _DRAW_NUM.get(word) or int(word), low[m.end():].strip()


def parse_draws(card, type_line):
    """Summe der modellierten Draw-Effekte der Vorderseite."""
    front = (card.get("card_faces") or [card])[0]
    text = front.get("oracle_text") or card.get("oracle_text") or ""
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    total = 0
    for raw in text.split("\n"):
        total += draw_line(re.sub(r"\([^)]*\)", "", raw), spell_face, card.get("name", ""))[0]
    return total


# Surveil N: im Zauber als eigener Satz, bei bleibenden Karten (auch Laendern) beim Betreten
SURVEIL_SPELL_RE = re.compile(r"(?:^|(?<=\. ))surveil (\d+)\.(?=\s|$)")
SURVEIL_ETB_RE = re.compile(r"^when (this [a-z]+|~) enters, surveil (\d+)\.(?=\s|$)")


def surveil_line(line, spell_face, name=""):
    """Erkennt Surveil mit fester Zahl in einer Textzeile (ohne Erinnerungstext). Gibt (Anzahl, Resttext in
    Kleinbuchstaben) zurueck; (0, Zeile) wenn nichts Modelliertes darin steht."""
    low = _name_to_tilde(line.lower().strip(), name)
    m = SURVEIL_SPELL_RE.search(low) if spell_face else SURVEIL_ETB_RE.match(low)
    if not m:
        return 0, low
    return int(m.group(1 if spell_face else 2)), (low[:m.start()] + low[m.end():]).strip()


def parse_surveil(card, type_line):
    """Summe der modellierten Surveil-Effekte der Vorderseite."""
    front = (card.get("card_faces") or [card])[0]
    text = front.get("oracle_text") or card.get("oracle_text") or ""
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    return sum(surveil_line(re.sub(r"\([^)]*\)", "", raw), spell_face, card.get("name", ""))[0]
               for raw in text.split("\n"))


ANY_COLOR = ("B", "G", "R", "U", "W")
_MANA_ABILITY_RE = re.compile(r"^\{t\}: add (.+?)\.?$")
_NUMBER = {"one": 1, "two": 2, "three": 3}


def mana_ability_units(line):
    """Mana-Faehigkeit ohne Zusatzkosten ("{T}: Add {G}.", "{T}: Add {R} or {G}.", "{T}: Add one mana of any color.",
    "{T}: Add {C}{C}."). Gibt je Mana ein Farbtupel zurueck, sonst ()."""
    m = _MANA_ABILITY_RE.match(line.lower().strip())
    if not m:
        return ()
    what = m.group(1).strip()
    if re.fullmatch(r"(\{[wubrgc]\})+", what):
        return tuple((sym.upper(),) for sym in re.findall(r"\{([wubrgc])\}", what))
    if re.fullmatch(r"\{[wubrg]\}(, \{[wubrg]\})*,? or \{[wubrg]\}", what):
        return (tuple(sorted({sym.upper() for sym in re.findall(r"\{([wubrg])\}", what)})),)
    m = re.fullmatch(r"(one|two|three) mana of any (?:one )?color", what)
    if m:
        return (ANY_COLOR,) * _NUMBER[m.group(1)]
    return ()


_TREASURE_ETB_RE = re.compile(r"^when (this [a-z]+|~) enters, create (a|an|one|two|three) treasure tokens?\.")
_TREASURE_SPELL_RE = re.compile(r"(?:^|(?<=\. ))create (a|an|one|two|three) treasure tokens?\.")


def treasure_line(line, spell_face, name=""):
    """Treasure-Token beim Betreten bzw. als Satz eines Zaubers (fester Wert); sonst 0."""
    low = _name_to_tilde(line.lower().strip(), name)
    m = (_TREASURE_SPELL_RE.search(low) if spell_face else _TREASURE_ETB_RE.match(low))
    if not m:
        return 0
    word = m.group(1 if spell_face else 2)
    return {"a": 1, "an": 1}.get(word) or _NUMBER[word]


def parse_mana(card, type_line):
    """(Manaquellen-Tupel, Treasure) der Vorderseite."""
    front = (card.get("card_faces") or [card])[0]
    text = front.get("oracle_text") or card.get("oracle_text") or ""
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    units, treasures = (), 0
    for raw in text.split("\n"):
        line = re.sub(r"\([^)]*\)", "", raw).strip()
        if not spell_face:
            units += mana_ability_units(line)
        treasures += treasure_line(line, spell_face, card.get("name", ""))
    return units, treasures


_EFFECT_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4}
_FACE_RE = re.compile(r"(?<![a-z])(?:~|it|this [a-z]+) deals (\d+) damage to (?:each opponent|target opponent|target player|"
                      r"each player|any target|target player or planeswalker|target opponent or planeswalker)\b")
_COUNTER_ALL_RE = re.compile(r"\bput (a|an|one|two|three|\d+) \+1/\+1 counters? on each creature "
                             r"(?:you control|target player controls)\b")
_COUNTER_RE = re.compile(r"\bput (a|an|one|two|three|\d+) \+1/\+1 counters? on (up to one target creature|"
                         r"another target creature|target creature(?: you control)?|each of (?:one or two|up to two) "
                         r"target creatures|it)\b")
_PUMP_RE = re.compile(r"\b(?:up to one |another )?target creature(?: you control)? gets \+(\d+)/\+(\d+)[^.]*?"
                      r"until end of turn")
_PUMP_ALL_RE = re.compile(r"\bcreatures you control get \+(\d+)/\+(\d+)[^.]*?until end of turn")
_ETB_EFFECT_RE = re.compile(r"^when (?:this [a-z]+|~) enters,\s*(.*)$")
_LANDFALL_FACE_RE = re.compile(r"^(?:landfall — )?whenever a land you control enters, ~ deals (\d+) damage to each "
                               r"opponent\.")
_LANDFALL_MANA_RE = re.compile(r"\bif that land is a mountain, add \{r\}\.")
_LANDFALL_LIFE_RE = re.compile(r"^(?:landfall — )?whenever a land you control enters, you gain (a|one|two|three|\d+) "
                               r"life")
_TYPE_COUNTER_RE = re.compile(r"^whenever an? (plains|island|swamp|mountain|forest) you control enters, put a \+1/\+1 "
                              r"counter on target creature\.$")
_LANDFALL_PUMP_RE = re.compile(r"^(?:landfall — )?whenever a land you control enters, (?:~|this creature) gets "
                               r"\+(\d+)/\+(\d+) until end of turn\.?$")
_LANDFALL_TOKEN_RE = re.compile(r"^(?:landfall — )?whenever a land you control enters, (create (?:a|an|one|two) \d+/\d+ "
                                r"[a-z ]+? creature tokens?)( with \"this token can't block\.\")?\.?$")
_ENDSTEP_RE = re.compile(r"^at the beginning of your end step, if you didn't cast a spell this turn, put "
                         r"(a|an|one|two|three|\d+) \+1/\+1 counters? on (?:~|this creature)\.$")
_LOYALTY_COUNTER_RE = re.compile(r"^whenever you put one or more loyalty counters on a planeswalker, put "
                                 r"(a|an|one|two|\d+) \+1/\+1 counters? on (?:~|this creature)\.$")


def _count(word):
    return _EFFECT_NUM.get(word) or int(word)


def _effect_atoms(text, full=False):
    """Modellierte Effekte in einem Text (Reihenfolge wie im Text). full: Pumps mit Toughness ("pump", P, T)."""
    found = []
    for m in _FACE_RE.finditer(text):
        found.append((m.start(), ("face", int(m.group(1)))))
    for m in _COUNTER_ALL_RE.finditer(text):
        found.append((m.start(), ("counter_all", _count(m.group(1)))))
    rest = _COUNTER_ALL_RE.sub(lambda m: " " * len(m.group(0)), text)
    for m in _COUNTER_RE.finditer(rest):
        targets = 2 if ("one or two" in m.group(2) or "up to two" in m.group(2)) else 1
        found.append((m.start(), ("counter", _count(m.group(1)), targets)))
    for m in _PUMP_ALL_RE.finditer(text):
        found.append((m.start(), ("pump_all", int(m.group(1))) + ((int(m.group(2)),) if full else ())))
    for m in _PUMP_RE.finditer(text):
        found.append((m.start(), ("pump", int(m.group(1))) + ((int(m.group(2)),) if full else ())))
    return [a for _pos, a in sorted(found, key=lambda f: f[0])]


_NOT_SHORT_NAMES = {"the", "way", "a", "an", "of"}


def _short_name(name, type_line, text):
    """201.5c: verkuerzter Name einer legendaeren Karte im eigenen Text ("When Kiora enters" bei Kiora of Fire and
    Ashes): das erste Wort des Namens, wenn es im Text grossgeschrieben vorkommt (keine Artikel)."""
    if "Legendary" not in type_line:
        return ""
    first = name.split(",")[0].split(" // ")[0].split(" ")[0]
    if not first or first.lower() in _NOT_SHORT_NAMES or first == name.split(",")[0]:
        return ""
    return first if re.search(r"(?<![A-Za-z])" + re.escape(first) + r"(?![A-Za-z])", text) else ""


def _clean_lines(card):
    """(Rohzeile, kleingeschrieben mit ~ fuer den Namen) der Vorderseite, ohne Erinnerungstext."""
    front = (card.get("card_faces") or [card])[0]
    text = front.get("oracle_text") or card.get("oracle_text") or ""
    name = front.get("name") or card.get("name") or ""
    short = _short_name(name, front.get("type_line") or card.get("type_line") or "", text)
    for raw in text.split("\n"):
        low = re.sub(r"\([^)]*\)", "", raw).strip().lower()
        for nm in (name, name.split(",")[0], name.split(" // ")[0]):
            low = _name_to_tilde(low, nm)
        if short:  # nicht in "Ajani's Pridemate" (ein anderes Objekt)
            low = re.sub(r"(?<![a-z])" + re.escape(short.lower()) + r"(?![a-z'’])", "~", low)
        yield raw, low


def pump_toughness(card, type_line):
    """Toughness der Pumps je Modus (gleiche Reihenfolge wie effect_modes), () ohne Pumps."""
    out = tuple(tuple(a[2] for a in m if a[0] in ("pump", "pump_all")) for m in effect_modes(card, type_line, True))
    return out if any(out) else ()


def effect_modes(card, type_line, full=False):
    """Effekte beim Wirken (Instant/Sorcery) bzw. beim Betreten ("When this ... enters,") je Modus.
    Modale Karten ("Choose one" mit Aufzaehlung): ein Modus je Aufzaehlungspunkt mit modellierten Effekten."""
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    common, bullets, in_etb = [], [], False
    for raw, low in _clean_lines(card):
        bullet = raw.strip().startswith("•")
        body = low.lstrip("•").strip()
        if bullet:
            if spell_face or in_etb:
                atoms = _effect_atoms(body, full)
                if atoms:
                    bullets.append(atoms)
            continue
        in_etb = False
        if spell_face:
            if re.match(r"^(when|whenever|at the beginning)\b", body):
                continue
            common += _effect_atoms(body, full)
        else:
            m = _ETB_EFFECT_RE.match(body)
            if m:
                in_etb = True
                common += _effect_atoms(m.group(1), full)
    if bullets:
        return tuple(tuple(common + b) for b in bullets)
    return (tuple(common),) if common else ()


_SELF_DAMAGE_RE = re.compile(r"(?<![a-z])(?:~|it|this [a-z]+) deals (\d+) damage to each player\b")


def self_damage(card, type_line):
    """Schaden, den eine Karte beim Wirken bzw. Betreten auch uns selbst zufuegt ("deals N damage to each player")."""
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    total = 0
    for _raw, low in _clean_lines(card):
        body = low
        if not spell_face:
            m = _ETB_EFFECT_RE.match(low)
            if not m:
                continue
            body = m.group(1)
        elif re.match(r"^(when|whenever|at the beginning)\b", low):
            continue
        total += sum(int(m.group(1)) for m in _SELF_DAMAGE_RE.finditer(body))
    return total


def board_triggers(card):
    """(Landfall-Effekte, Marken am Rundenende, Marken bei Loyalty, Friedhof-X) der Vorderseite."""
    landfall, endstep, loyalty, gy_x = [], 0, 0, False
    for _raw, low in _clean_lines(card):
        m = _LANDFALL_FACE_RE.match(low)
        if m:
            landfall.append(("face", int(m.group(1))))
            if _LANDFALL_MANA_RE.search(low):
                landfall.append(("mountain_mana", "R"))
        m = _TYPE_COUNTER_RE.match(low)
        if m:
            landfall.append(("type_counter", m.group(1), 1))
        m = _LANDFALL_PUMP_RE.match(low)
        if m:  # TRK Planetary Patrol: bis Rundenende
            landfall.append(("self_pump", int(m.group(1)), int(m.group(2))))
        m = _LANDFALL_TOKEN_RE.match(low)
        if m:  # TRK Cleveland Booker: Token, auf Wunsch mit "This token can't block."
            tokens = _tokens_in(m.group(1) + ".")
            if tokens:
                landfall.append(("tokens", tuple((n, t._replace(cant_block=bool(m.group(2)))) for n, t in tokens)))

        m = _ENDSTEP_RE.match(low)
        if m:
            endstep += _count(m.group(1))
        m = _LOYALTY_COUNTER_RE.match(low)
        if m:
            loyalty += _count(m.group(1))
        if "greatest mana value among cards in your graveyard" in low:
            gy_x = True
    return tuple(landfall), endstep, loyalty, gy_x


def modelled_effect_rest(line, spell_face, name=""):
    """Fuer die Modell-Abdeckung: (gefunden, Resttext) - Saetze mit modellierten Effekten (Schaden an den Gegner,
    Marken, Pumps, Landfall, Rundenende, Loyalty) werden entfernt."""
    low = re.sub(r"\([^)]*\)", "", line).strip().lower().lstrip("•").strip()
    for nm in (name, name.split(",")[0], name.split(" // ")[0]):
        low = _name_to_tilde(low, nm)
    if (_LANDFALL_FACE_RE.match(low) or _TYPE_COUNTER_RE.match(low) or _ENDSTEP_RE.match(low)
            or _LOYALTY_COUNTER_RE.match(low)):
        return True, ""
    prefix, body = "", low
    if not spell_face:
        m = _ETB_EFFECT_RE.match(low)
        if not m:
            return False, low
        prefix, body = low[:m.start(1)], m.group(1)
    elif re.match(r"^(when|whenever|at the beginning)\b", low):
        return False, low
    sentences = re.split(r"(?<=\.)\s+", body)
    kept = [s_ for s_ in sentences if not _effect_atoms(s_)]
    if len(kept) == len(sentences):
        return False, low
    rest = " ".join(kept).strip()
    return True, (prefix + rest) if rest else ""


COMBAT_KEYWORDS = ("flying", "reach", "first strike", "double strike", "deathtouch", "trample", "menace",
                   "lifelink", "vigilance", "hexproof", "indestructible")
GRANTABLE = COMBAT_KEYWORDS + ("haste",)  # verleihbar (Haste hat die Karte selbst als eigenes Feld)


def grant_list(text):
    """Liste verliehener Faehigkeiten ("flying, trample and ward {1}", "hexproof and can't be blocked"):
    (Schluesselwoerter, Ward-Kosten) oder None, wenn etwas davon nicht modelliert ist. "Can't be blocked" wird zu
    "unblockable"."""
    kws, ward = [], 0
    for k in re.split(r",\s*(?:and\s+)?|\s+and\s+", text.strip().rstrip(".")):
        k = k.strip()
        m = re.fullmatch(r"ward \{(\d+)\}", k)
        if m:
            ward = int(m.group(1))
        elif k == "can't be blocked":
            kws.append("unblockable")
        elif k in GRANTABLE:
            kws.append(k)
        else:
            return None
    return tuple(kws), ward


def combat_keywords(card):
    """Kampf-Schluesselwoerter, die die Vorderseite selbst als Schluesselwort-Zeile hat (Verleihen zaehlt nicht)."""
    found = set()
    for raw, _low in _clean_lines(card):
        line = re.sub(r"\([^)]*\)", "", raw).strip()
        tokens = [t.strip().lower() for t in line.split(",") if t.strip()]
        tokens = [t for t in tokens if not re.fullmatch(r"ward(?: \{\d+\}|—.+)", t)]  # "ward {2}" in der Zeile
        if tokens and all(re.fullmatch(r"[a-z ]{2,20}", t) for t in tokens):
            found |= set(tokens) & set(COMBAT_KEYWORDS)
    return tuple(k for k in COMBAT_KEYWORDS if k in found)


_ABILITY_RE = re.compile(r"^((?:\{[^}]+\}|,|\s)+):\s*(.+)$")
_SELF = r"(?:~|this creature|it)"
_ABILITY_SUBJECTS = ((re.compile(rf"^{_SELF} "), "self"),
                     (re.compile(r"^target creature with a \+1/\+1 counter on it "), "target_counter"),
                     (re.compile(r"^target creature(?: you control)? "), "target"),
                     (re.compile(r"^creatures you control "), "all"),
                     (re.compile(r"^all creatures "), "every"))  # SDS Kenrith: auch die des Gegners
_ABILITY_PUMP_RE = re.compile(r"^(?:gets? \+(\d+)/([+-]\d+))?(?:,? and )?(?:gains? ([a-z ,]+?))? until end of turn\.?$")
_ABILITY_COUNTER_RE = re.compile(r"^put (a|an|one|two|three|\d+) \+1/\+1 counters? on (~|this creature|target creature"
                                 r"(?: you control)?|target nonlegendary creature|each creature you control with a "
                                 r"\+1/\+1 counter on it)\.?$")
_ABILITY_COUNTER_SCOPE = {"~": "self", "this creature": "self", "target creature": "target",
                          "target creature you control": "target", "target nonlegendary creature": "nonlegendary"}
_ABILITY_EMPOWER_RE = re.compile(r"^empower jace (\d+)\.?$")
_ABILITY_STUN_RE = re.compile(r"^tap target creature and put a stun counter on it\.(?: activate only as a sorcery\.?)?$")
_ABILITY_UNBLOCKABLE_RE = re.compile(r"^another target creature you control with power (\d+) or less can't be blocked "
                                     r"this turn\.?$")
_ABILITY_PUMP_ARTIFACTS_RE = re.compile(r"^target creature gets \+x/\+0 until end of turn, where x is the number of "
                                        r"artifacts you control\.?$")
_ABILITY_SURVEIL_RE = re.compile(r"^surveil (\d+)\.?$")
_ABILITY_DOUBLE_RE = re.compile(r"^double the number of \+1/\+1 counters on each creature you control\.?$")
_ABILITY_RETURN_RE = re.compile(r"^return (another )?target (creature|land|permanent) card from your graveyard to your "
                                r"hand\.?$")
# SDS Paket D: Kenrith, Loot, Captain Sisay, Sisay, Weatherlight Captain
_ABILITY_PLAYER_LIFE_RE = re.compile(r"^target player gains (\d+) life\.?$")
_ABILITY_PLAYER_DRAW_RE = re.compile(r"^target player draws (a|one|two|three|\d+) cards?\.?$")
_ABILITY_REANIMATE_RE = re.compile(r"^put target creature card from a graveyard onto the battlefield under its owner's "
                                   r"control\.?$")
_ABILITY_DIG_RE = re.compile(r"^look at the top (six|\d+) cards of your library\. you may reveal a creature card with "
                             r"mana value less than or equal to the number of lands you control from among them and "
                             r"put it onto the battlefield\. put the rest on the bottom in a random order\.?$")
_ABILITY_TUTOR_LEGEND_RE = re.compile(r"^search your library for a legendary card, reveal that card, put it into your "
                                      r"hand, then shuffle\.?$")
_ABILITY_TUTOR_BF_RE = re.compile(r"^search your library for a legendary permanent card with mana value less than ~'s "
                                  r"power, put that card onto the battlefield, then shuffle\.?$")


def _ability_atoms(body):
    """Effekte einer aktivierbaren Faehigkeit: ("pump", +P, +T, Ziel), ("grant", Schluesselwoerter, Ziel),
    ("counter", n, Ziel), ("empower", n). Ziel: self / target / all / nonlegendary / countered. None, wenn der Text
    nicht vollstaendig modelliert ist."""
    m = _ABILITY_EMPOWER_RE.match(body)
    if m:
        return (("empower", int(m.group(1))),)
    if _ABILITY_STUN_RE.match(body):  # Cryotheory Adept (aus dem Friedhof)
        return (("stun", 1),)
    m = _ABILITY_UNBLOCKABLE_RE.match(body)
    if m:  # Eardrum Rattler
        return (("grant", ("unblockable",), f"pow_le_{m.group(1)}"),)
    if _ABILITY_PUMP_ARTIFACTS_RE.match(body):  # Pia, Determined Rebuilder
        return (("pump", "artifacts", 0, "target"),)
    m = _ABILITY_SURVEIL_RE.match(body)
    if m:
        return (("surveil", int(m.group(1))),)
    m = _ABILITY_RETURN_RE.match(body)
    if m:
        return (("return", m.group(2), "hand", bool(m.group(1))),)
    if _ABILITY_DOUBLE_RE.match(body):  # SDS Bristly Bill
        return (("double", "all"),)
    m = _ABILITY_PLAYER_LIFE_RE.match(body)
    if m:  # SDS Kenrith: wir waehlen uns selbst
        return (("life", int(m.group(1))),)
    m = _ABILITY_PLAYER_DRAW_RE.match(body)
    if m:
        return (("draw", _count(m.group(1))),)
    if _ABILITY_REANIMATE_RE.match(body):  # SDS Kenrith: nur eigene Kreaturenkarten lohnen
        return (("reanimate_gy",),)
    m = _ABILITY_DIG_RE.match(body)
    if m:  # SDS Loot
        return (("dig_creature", _NUM_WORDS.get(m.group(1)) or int(m.group(1))),)
    if _ABILITY_TUTOR_LEGEND_RE.match(body):  # SDS Captain Sisay
        return (("tutor_hand", "legendary"),)
    if _ABILITY_TUTOR_BF_RE.match(body):  # SDS Sisay, Weatherlight Captain
        return (("tutor_bf", "legendary_lt_power"),)
    if body.startswith("create "):
        first, _, rest = body.partition(". ")
        tokens = _tokens_in(first if first.endswith(".") else first + ".")
        if len(tokens) != 1:
            return None
        atoms = [("token",) + tokens[0]]
        rest = rest.strip()
        if rest == "then creatures you control gain haste until end of turn.":
            atoms.append(("grant", ("haste",), "all"))
        elif rest:
            return None
        return tuple(atoms)
    m = _ABILITY_COUNTER_RE.match(body)
    if m:
        scope = _ABILITY_COUNTER_SCOPE.get(m.group(2), "countered")
        return (("counter", _count(m.group(1)), scope),)
    for subj, scope in _ABILITY_SUBJECTS:
        sm = subj.match(body)
        if not sm:
            continue
        m = _ABILITY_PUMP_RE.match(body[sm.end():])
        if not m or not (m.group(1) or m.group(3)):
            return None
        atoms = []
        if m.group(1):
            atoms.append(("pump", int(m.group(1)), int(m.group(2)), scope))
        if m.group(3):
            kws = tuple(k.strip() for k in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(3)) if k.strip())
            if not all(k in GRANTABLE for k in kws):  # Haste wirkt ueber can_attack (SDS Kenrith)
                return None
            atoms.append(("grant", kws, scope))
        return tuple(atoms)
    return None


def parse_abilities(card):
    """Aktivierbare Faehigkeiten der Vorderseite, deren Kosten nur aus Mana und {T} bestehen:
    ((Zahlungswege, Manawert, Tap, Tempo, Effekte), ...). Tempo: instant / sorcery ("Activate only as a sorcery") /
    own_turn ("Activate only during your turn"). Mana-Faehigkeiten zaehlen nicht dazu."""
    out = []
    for raw, low in _clean_lines(card):
        if _MIKAEUS_RE.match(low):  # SDS Mikaeus: Kosten {T} und eine eigene +1/+1-Marke
            out.append((((0, ()),), 0, True, "instant", (("uncounter", 1, "self"), ("counter", 1, "others"))))
            continue
        m = _ABILITY_RE.match(low)
        if not m or "add {" in low:
            continue
        head = raw.split(":", 1)[0]
        tap = "{t}" in m.group(1)
        mana = "".join(re.findall(r"\{[^}]+\}", head.replace("{T}", "")))
        body = m.group(2).strip()
        speed = "instant"
        if "activate only as a sorcery" in body:
            speed = "sorcery"
        elif "activate only during your turn" in body:
            speed = "own_turn"
        body = re.sub(r"\s*activate only[^.]*\.", "", body).strip()
        atoms = _ability_atoms(body)
        if atoms:
            out.append((cost_alternatives(mana) if mana else ((0, ()),), mana_value(mana) if mana else 0, tap, speed,
                        atoms))
    return tuple(out)


_MIKAEUS_RE = re.compile(r"^\{t\}, remove a \+1/\+1 counter from ~: put a \+1/\+1 counter on each other creature you "
                         r"control\.?$")
_SUBJ = r"(?:~|this creature)"
_COMBAT_DRAW_RE = re.compile(rf"^whenever {_SUBJ} deals combat damage to a player, draw (a|an|one|two|three|\d+) cards?")
_END_SAC_RE = re.compile(rf"^at the beginning of (?:the|your) end step, sacrifice {_SUBJ}\.?$")
_ALLY_LIFE_RE = re.compile(r"^whenever another creature (?:or planeswalker )?you control enters, you gain "
                           r"(a|one|two|three|\d+) life")
_ENTER_COUNTER_RE = re.compile(r"^whenever (?:~|this creature) or another creature you control enters, put "
                               r"(a|an|one|two|three|\d+) \+1/\+1 counters? on target creature that entered this turn")
_ARTIFACT_PUMP_RE = re.compile(rf"^when {_SUBJ} enters, creatures you control gain ([a-z ,]+?) and get \+x/\+0 until "
                               r"end of turn, where x is the number of artifacts you control")
_DISCOUNT_RE = re.compile(r"^noncreature spells you cast cost \{(\d+)\} less to cast")
_TARGET_CAST_RE = re.compile(r"^whenever you cast a spell that targets [^,]*opponent[^,]*, put (a|an|one|two|\d+) "
                             r"\+1/\+1 counters? on ~")
_SURVEIL_ATTACK_RE = re.compile(r"^as long as you've (?:scried or )?surveilled this turn, " + _SUBJ +
                                r" can attack as though it didn't have defender")
_HAND_REMOVAL_RE = re.compile(r"^((?:\{[^}]+\})+),\s*discard (?:~|this card):\s*(.+)$")
_GY_ABILITY_RE = re.compile(r"^((?:\{[^}]+\})+),\s*exile (?:~|this card) from your graveyard:\s*(.+)$")


_LAND_TOKENS_RE = re.compile(r"you may sacrifice a land\. if you do, create (a|an|one|two|three) tapped ([a-z]+) "
                             r"tokens?\. \(they're [a-z ]+ artifacts? with \"\{t\}: add ((?:\{[wubrg]\}(?: or )?)+)\.\"\)")
_TAP_ARTIFACTS_RE = re.compile(r"^tap (a|an|one|two|three|\d+) untapped artifacts you control:\s*(.+)$")
_CAST_TOKEN_RE = re.compile(r"^whenever you cast a noncreature spell, create an? (\d+)/(\d+) colorless ([a-z]+) "
                            r"(treasure )?artifact creature token")
_ARTIFACT_VIGILANCE_RE = re.compile(r"^artifact creatures you control have vigilance")
_MILL_LAND_RE = re.compile(r"^when (?:~|this creature) enters, mill (a|one|two|three|four|\d+) cards?\. when you do, "
                           r"return target land card from your graveyard to the battlefield tapped")
_CONFIDANT_RE = re.compile(r"^at the beginning of your end step, if you gained life this turn, surveil 1\. if you put "
                           r"a card with mana value less than or equal to the amount of life you gained this turn into "
                           r"your graveyard this way, put that card into your hand")
_LIFEGAIN_COUNTER_RE = re.compile(r"^whenever you gain life, put (a|an|one|two|\d+) \+1/\+1 counters? on each ([a-z]+) "
                                  r"you control")
_OPP_TAX_RE = re.compile(r"^noncreature spells your opponents cast cost \{(\d+)\} more to cast")
_NULL_SUMMONER_RE = re.compile(r"^when (?:~|this creature) enters, if you cast it, target opponent reveals their hand\. "
                               r"you choose a nonland card from it\. exile that card")


def token_card(name, creature=False, power=0, toughness=0, artifact=True, mana_src=(), sac_mana=False, kw=(), types=()):
    return Card(False, 0, (), (), creature, False, power, toughness, name=name, is_artifact=artifact, is_token=True,
                mana_src=mana_src, sac_mana=sac_mana, kw=kw, creature_types=types)


_COLOR_WORDS = r"(?:colorless|white|blue|black|red|green)(?: and (?:white|blue|black|red|green))?"
_CREATE_TOKEN_RE = re.compile(r"\bcreate (a|an|one|two|three) (\d+)/(\d+) (?:" + _COLOR_WORDS + r" )?([a-z ]+?) "
                              r"creature tokens?(?: named ([a-z]+))?(?: with ([a-z ,]+?))?\.")


_NAMED_TOKEN_RE = re.compile(r"\bcreate ([a-z]+), a (legendary )?(\d+)/(\d+) (?:" + _COLOR_WORDS +
                             r" )?([a-z ]+?) creature token(?: with ([a-z ,]+?))?\.")


def _tokens_in(text):
    """Kreatur-Token in einem Text: [(Anzahl, Token-Card)]."""
    out = []
    for m in _NAMED_TOKEN_RE.finditer(text):
        kws = tuple(k.strip() for k in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(6) or "")
                    if k.strip() in COMBAT_KEYWORDS)
        token = token_card(m.group(1).capitalize(), True, int(m.group(3)), int(m.group(4)), False, kw=kws,
                           types=tuple(m.group(5).split()))
        out.append((1, token._replace(legendary=bool(m.group(2)))))
    for m in _CREATE_TOKEN_RE.finditer(text):
        types = m.group(4).split()
        artifact = "artifact" in types
        types = tuple(t for t in types if t != "artifact")
        kws = tuple(k.strip() for k in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(6) or "")
                    if k.strip() in COMBAT_KEYWORDS)
        name = m.group(5).capitalize() if m.group(5) else " ".join(t.capitalize() for t in types)
        token = token_card(name, True, int(m.group(2)), int(m.group(3)), artifact, kw=kws, types=types)
        if "it gains haste" in text[m.end():m.end() + 40] or "haste" in re.split(r",\s*(?:and\s+)?|\s+and\s+",
                                                                                 m.group(6) or ""):
            token = token._replace(haste=True)
        out.append((_count(m.group(1)), token))
    return out


def creates_tokens(card, type_line):
    """Kreatur-Token beim Wirken (Instant/Sorcery) bzw. beim Betreten ("When this ... enters, create ...")."""
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    out = []
    for _raw, low in _clean_lines(card):
        if spell_face:
            if not re.match(r"^(when|whenever|at the beginning)\b", low):
                out += _tokens_in(low)
        else:
            m = _ETB_EFFECT_RE.match(low)
            if m:
                out += _tokens_in(m.group(1))
    return tuple(out)


def token_triggers(card):
    """Token, Mill, Enlightened Confidant und Null Summoner (Stufe 4b, Paket C) als dict mit den Card-Feldern."""
    out = {}
    for raw, low in _clean_lines(card):
        m = _LAND_TOKENS_RE.search(raw.lower())
        if m:
            colors = tuple(sorted(c.upper() for c in re.findall(r"\{([wubrg])\}", m.group(3))))
            out["land_to_tokens"] = (_count(m.group(1)), token_card(m.group(2).capitalize(), mana_src=(colors,)))
        m = _TAP_ARTIFACTS_RE.match(low)
        if m:
            atoms = _ability_atoms(m.group(2).strip())
            if atoms:
                out["tap_artifacts"] = (_count(m.group(1)), atoms)
        m = _CAST_TOKEN_RE.match(low)
        if m:
            out["cast_token"] = token_card(m.group(3).capitalize(), True, int(m.group(1)), int(m.group(2)),
                                           sac_mana=bool(m.group(4)) and "sacrifice this token: add one mana" in low,
                                           types=(m.group(3),),
                                           kw=("flying",) if "creature token with flying" in low else ())
        if _ARTIFACT_VIGILANCE_RE.match(low):
            out["artifact_vigilance"] = True
        m = _MILL_LAND_RE.match(low)
        if m:
            out["mill_land"] = _count(m.group(1))
        if _CONFIDANT_RE.match(low):
            out["confidant"] = True
        if _NULL_SUMMONER_RE.match(low):
            out["null_summoner"] = True
        m = _LANDFALL_LIFE_RE.match(low)
        if m:
            out["landfall_life"] = _EFFECT_NUM.get(m.group(1)) or int(m.group(1))
        m = _LIFEGAIN_COUNTER_RE.match(low)
        if m:
            out["lifegain_counter"] = (_count(m.group(1)), m.group(2))
        m = _OPP_TAX_RE.match(low)
        if m:
            out["opp_spell_tax"] = int(m.group(1))
    return out


def battle_triggers(card):
    """Weitere Ausloeser und Faehigkeiten fuer den Kampf (Stufe 4b), als dict mit den Card-Feldern."""
    out = {}
    for raw, low in _clean_lines(card):
        m = _COMBAT_DRAW_RE.match(low)
        if m:
            out["combat_draw"] = _count(m.group(1))
        if _END_SAC_RE.match(low):
            out["end_sacrifice"] = True
        m = _ALLY_LIFE_RE.match(low)
        if m:
            out["ally_enter_life"] = _EFFECT_NUM.get(m.group(1)) or int(m.group(1))
            if "or planeswalker" in low.split(",")[0]:
                out["enter_pw_too"] = True
        m = re.match(r"^whenever another creature or planeswalker you control enters, mill (a|one|two|three|\d+) cards?",
                     low)
        if m:
            out["ally_enter_mill"] = _count(m.group(1))
            out["enter_pw_too"] = True
        m = re.match(r"^exhaust — ((?:\{[^}]+\})+): return target creature or planeswalker card from your graveyard to the "
                     r"battlefield", low)
        if m:
            out["exhaust_reanimate"] = (cost_alternatives(m.group(1).upper()), "creature_pw")
        m = re.match(r"^when (?:~|this creature) enters, remove up to (one|two|three|\d+) counters? from another target "
                     r"creature or planeswalker", low)
        if m:
            out["etb_remove_counters"] = _count(m.group(1))
        m = re.match(r"^planeswalker spells you cast cost \{(\d+)\} less to cast", low)
        if m:
            out["pw_discount"] = int(m.group(1))
        m = _ENTER_COUNTER_RE.match(low)
        if m:
            out["enter_counter"] = _count(m.group(1))
        m = _ARTIFACT_PUMP_RE.match(low)
        if m:
            kws = tuple(k.strip() for k in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(1)) if k.strip())
            if all(k in COMBAT_KEYWORDS for k in kws):
                out["artifact_pump"] = kws
        m = _DISCOUNT_RE.match(low)
        if m:
            out["spell_discount"] = int(m.group(1))
        m = _TARGET_CAST_RE.match(low)
        if m:
            out["target_cast_counter"] = _count(m.group(1))
        if _SURVEIL_ATTACK_RE.match(low):
            out["surveil_attack"] = True
        head = raw.split(":", 1)[0]
        mana = "".join(re.findall(r"\{[^}]+\}", head))
        m = _HAND_REMOVAL_RE.match(low)
        if m:
            res = _classify(m.group(2))
            spec = _spec_from(m.group(2), res[1]) if res else None
            if spec:
                out["hand_removal"] = (cost_alternatives(mana), spec + ("spell", False))
        m = _GY_ABILITY_RE.match(low)
        if m:
            atoms = _ability_atoms(m.group(2).strip())
            if atoms:
                out["gy_ability"] = (cost_alternatives(mana), atoms)
            d = re.match(r"^draw (a|an|one|two|three|four|five) cards?\.?$", m.group(2).strip())
            if d:
                out["gy_draw"] = (cost_alternatives(mana), _DRAW_NUM[d.group(1)])
    return out


_ATTACK_PING_RE = re.compile(r"^whenever a creature you control attacks, that creature deals (\d+) damage to each "
                             r"opponent")
_ETB_DEATH_LIFE_RE = re.compile(r"^when (?:~|this creature) (enters or dies|enters|dies), you gain (a|one|two|three|\d+) "
                                r"life\.?$")
_SPELL_LIFE_RE = re.compile(r"\byou gain (a|one|two|three|\d+) life\b")
_EDICT_COST_RE = re.compile(r"^when (?:~|this creature) enters, you may sacrifice an? (?:creature|creature or "
                            r"planeswalker)\. when you do, each opponent sacrifices")
_GY_POWER_RE = re.compile(r"^(?:~|this creature) gets \+1/\+0 for each ((?:creature|planeswalker|artifact|land|instant|"
                          r"sorcery)(?: and (?:creature|planeswalker|artifact|land|instant|sorcery))*) cards? in your "
                          r"graveyard")
_HEXPROOF_UNTIL_RE = re.compile(r"^(?:~|this creature) has hexproof as long as (?:it|they) (?:hasn't|haven't) dealt "
                                r"combat damage yet")
_FLASHBACK_RE = re.compile(r"^flashback(?: |—)((?:\{[^}]+\})+)(, discard a card)?\.?$")
_ALT_DRAWS_RE = re.compile(r"if this spell wasn't cast from your hand, draw (a|one|two|three) cards? instead")
_REANIMATE_RE = re.compile(r"\breturn (target|all) (creature or planeswalker|nonland permanent|creature|permanent|land) "
                           r"cards?"
                           r"(?: with mana value (\d+) or less)? "
                           r"from your graveyard to (the battlefield|your hand)( tapped)?( with an additional \+1/\+1 "
                           r"counter on (?:it|them))?")
_GY_RETURN_RE = re.compile(r"^((?:\{[^}]+\})+)(, exile another creature card from your graveyard)?: return this card "
                           r"from your graveyard to (the battlefield|your hand)( tapped)?(?: with (?:a|an) "
                           r"(\+1/\+1|finality) counter on (?:it|her|him|them))?\.( activate only if (?:an opponent "
                           r"has been dealt noncombat damage|you've scried or surveilled) this turn\.| activate only "
                           r"if there are more cards in your graveyard than your library and only as a sorcery\.)?$")
_PHOENIX_RE = re.compile(r"^at the beginning of combat on your turn, if two or more creatures died this turn, return "
                         r"this card from your graveyard to the battlefield")
_DOMAIN_POWER_RE = re.compile(r"^domain — (?:~|this creature)'s power is equal to the number of basic land types among "
                              r"lands you control")
_X_SEARCH_RE = re.compile(r"^when (?:~|this creature) enters, search your library for up to x basic land cards with "
                          r"different names, reveal them, put them into your hand")
_ALLY_DEATH_RE = re.compile(r"^whenever another creature(?: or planeswalker)? you control dies, (?:~|this creature) deals "
                            r"(\d+) damage to target opponent and you gain (\d+) life")
_NONCOMBAT_COUNTER_RE = re.compile(r"^whenever an opponent is dealt noncombat damage, put (a|an|one|two|\d+) \+1/\+1 "
                                   r"counters? on (?:~|this creature)")
_COMBAT_LAND_RE = re.compile(r"^whenever (?:~|this creature) deals combat damage to a player, return target land card "
                             r"from your graveyard to your hand")
_EXTRA_COST_RE = re.compile(r"^as an additional cost to cast this spell, [^.]*\bpay \{(\d+)\}")


_GRANT_KW_RE = re.compile(r"\btarget creature(?: you control)? (?:gets [^.]*? and )?gains ([a-z ,]+?) until end of turn"
                          r"|\btarget creature[^.]*\. it gains ([a-z ,]+?) until end of turn")
_CHOOSE_RE = re.compile(r"^(?:when (?:~(?: [a-z]+)?|(?!this )[a-z.]+(?: [a-z.]+)?|this creature|this land) "
                        r"enters?(?: untapped)?, )?choose "
                        r"(one|two|three) —$")
_MODE_WORD_RE = re.compile(r"^[A-Z][A-Za-z' ]{0,30} — (?=[A-Z])")
_YOU_DRAW_LIFE_RE = re.compile(r"^you draw (a|an|one|two|three) cards? and gain (\d+) life\.", re.I)


def grant_keywords(card, type_line):
    """Zauber, die einer Kreatur Kampf-Schluesselwoerter bis Rundenende geben (fuer Kampftricks im Kampf)."""
    if not ("Instant" in type_line or "Sorcery" in type_line):
        return ()
    found = []
    for _raw, low in _clean_lines(card):
        if re.match(r"^(when|whenever|at the beginning)\b", low):
            continue
        for m in _GRANT_KW_RE.finditer(low):
            for k in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(1) or m.group(2)):
                if k.strip() in COMBAT_KEYWORDS and k.strip() not in found:
                    found.append(k.strip())
    return tuple(found)


def modal_choices(card, type_line):
    """Modale Karten: jeder Aufzaehlungspunkt nach "Choose one/two —" (auch "When this creature enters, choose two —")
    wird eine eigene Card mit genau diesem Text, gelesen mit denselben Bausteinen."""
    front = (card.get("card_faces") or [card])[0]
    lines = (front.get("oracle_text") or card.get("oracle_text") or "").split("\n")
    name = front.get("name") or card.get("name") or ""
    for i, raw in enumerate(lines):
        low = re.sub(r"\([^)]*\)", "", raw).strip().lower()
        for nm in (name, name.split(",")[0]):
            low = _name_to_tilde(low, nm)
        m = _CHOOSE_RE.match(low)
        if not m:
            continue
        etb = low.startswith("when ")
        subs = []
        for bullet in lines[i + 1:]:
            if not bullet.strip().startswith("•"):
                break
            text = bullet.strip().lstrip("•").strip()
            text = _MODE_WORD_RE.sub("", text)  # TRK: "Interfere — Counter target spell ..."
            text = _YOU_DRAW_LIFE_RE.sub(lambda mm: f"Draw {mm.group(1)} card{'s' if mm.group(1) not in ('a', 'an', 'one') else ''}. "
                                         f"You gain {mm.group(2)} life.", text)
            sub_type = front.get("type_line") or card.get("type_line", "")
            subject = "this creature"
            if "Land" in sub_type.split("—")[0]:  # Modus eines Landes: wie ein Permanent lesen (kein Land-Parser)
                sub_type, subject = "Enchantment", "this enchantment"
            if etb:
                text = f"When {subject} enters, " + text[0].lower() + text[1:]
            raw_sub = {"name": card["name"], "type_line": sub_type,
                       "mana_cost": front.get("mana_cost") or card.get("mana_cost", ""), "cmc": card.get("cmc", 0),
                       "colors": card.get("colors", []), "oracle_text": text, "keywords": [], "layout": "normal",
                       "power": front.get("power") or card.get("power"),
                       "toughness": front.get("toughness") or card.get("toughness")}
            subs.append(card_info(raw_sub)[0]._replace(is_mode=True))
        if subs:
            return (_count(m.group(1)), tuple(subs))
    return ()


def life_and_costs(card, type_line, keywords):
    """Ingris-Schaden beim Angriff, Leben beim Betreten/Sterben/Wirken, Zusatzkosten und Prowess."""
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    out = {}
    if "Prowess" in keywords:  # "Prowess, prowess" loest zweimal aus (702.108b)
        out["prowess"] = max([1] + [low.count("prowess") for _raw, low in _clean_lines(card)
                                    if re.fullmatch(r"prowess(?:, prowess)*", low)])
    for _raw, low in _clean_lines(card):
        m = _ATTACK_PING_RE.match(low)
        if m:
            out["attack_ping"] = int(m.group(1))
        m = _ETB_DEATH_LIFE_RE.match(low)
        if m:
            n = _EFFECT_NUM.get(m.group(2)) or int(m.group(2))
            if "enters" in m.group(1):
                out["etb_life"] = n
            if "dies" in m.group(1):
                out["death_life"] = n
        if spell_face and not re.match(r"^(when|whenever|at the beginning)\b", low):
            gain = sum(_EFFECT_NUM.get(m.group(1)) or int(m.group(1)) for m in _SPELL_LIFE_RE.finditer(low))
            if gain:
                out["spell_life"] = out.get("spell_life", 0) + gain
        m = _EXTRA_COST_RE.match(low)
        if m:
            out["extra_cost"] = int(m.group(1))
        if _EDICT_COST_RE.match(low):
            out["edict_cost"] = True
        if _HEXPROOF_UNTIL_RE.match(low):
            out["hexproof_until_damage"] = True
        m = _FLASHBACK_RE.match(low)
        if m and spell_face:
            out["flashback"] = cost_alternatives(m.group(1).upper())
            if m.group(2):
                out["flashback_discard"] = True
        m = _ALT_DRAWS_RE.search(low)
        if m:
            out["alt_draws"] = _count(m.group(1))
        if ((spell_face and not re.match(r"^(when|whenever|at the beginning)\b", low)) or
                (not spell_face and _ETB_EFFECT_RE.match(low))) and not _MILL_LAND_RE.match(low):
            m = _REANIMATE_RE.search(low)  # Primal Witchstalker (Mill + Land) ist eigene Logik
            if m:
                out["reanimate"] = (m.group(1), {"creature or planeswalker": "creature_pw",
                                                 "nonland permanent": "nonland_permanent"}.get(m.group(2), m.group(2)),
                                    int(m.group(3)) if m.group(3) else 99,
                                    "battlefield" if m.group(4) == "the battlefield" else "hand",
                                    1 if m.group(6) else 0)
        m = _GY_RETURN_RE.match(low)
        if m:
            head = _raw.split(":", 1)[0]
            mana = "".join(re.findall(r"\{[^}]+\}", head))
            out["gy_return"] = (cost_alternatives(mana), "battlefield" if m.group(3) == "the battlefield" else "hand",
                                bool(m.group(4)), 1 if m.group(5) == "+1/+1" else 0,
                                "exile_creature" if m.group(2) else "",
                                "" if not m.group(6) else "surveilled" if "surveilled" in m.group(6)
                                else "gy_gt_lib" if "more cards in your graveyard" in m.group(6) else "noncombat")
            if m.group(5) == "finality":
                out["finality"] = True
        if _PHOENIX_RE.match(low):
            out["phoenix"] = True
        if _COMBAT_LAND_RE.match(low):
            out["combat_land_return"] = True
        if _DOMAIN_POWER_RE.match(low):
            out["domain_power"] = True
        if _X_SEARCH_RE.match(low):
            out["x_search_basics"] = True
        m = _ALLY_DEATH_RE.match(low)
        if m:
            out["ally_death_ping"] = (int(m.group(1)), int(m.group(2)))
        m = _NONCOMBAT_COUNTER_RE.match(low)
        if m:
            out["noncombat_counter"] = _count(m.group(1))
        m = _GY_POWER_RE.match(low)
        if m:
            out["gy_power"] = tuple(m.group(1).split(" and "))
    return out


_KW_LIST = r"([a-z ,]+?)\.?$"
_PACKAGE_S_RES = {
    "cast_counter": re.compile(r"^whenever you cast a noncreature spell, put (a|an|one|two|\d+) \+1/\+1 counters? on "
                               r"(?:~|this creature)"),
    "cast_team_pump": re.compile(r"^whenever you cast a noncreature spell, creatures you control get \+(\d+)/\+0 until "
                                 r"end of turn"),
    "type_haste": re.compile(r"^([a-z]+?)s you control have haste\.?$"),
    "lifegain_self": re.compile(r"^whenever you gain life, put (a|an|one|two|\d+) \+1/\+1 counters? on "
                                r"(?:~|this creature)"),
    "lifegain_draw": re.compile(r"^whenever you gain life, draw (a|one|two) cards?\. this ability triggers only once "
                                r"each turn"),
    "lifegain_loyalty": re.compile(r"^whenever you gain life, put (a|one|two) loyalty counters? on each planeswalker you "
                                   r"control"),
    "attack_drain": re.compile(r"^whenever (?:~|this creature) attacks, (?:it|~|this creature) deals (\d+) damage to "
                               r"each opponent and you gain (\d+) life"),
    "attack_exile_gy": re.compile(r"^whenever (?:~|this creature) attacks, exile up to one target card from a "
                                  r"graveyard"),
    "own_turn_kw": re.compile(r"^during your turn, (?:~|this creature) has " + _KW_LIST),
    "threshold_bonus": re.compile(r"^threshold — (?:~|this creature) gets \+(\d+)/\+\d+ as long as there are seven or "
                                  r"more cards in your graveyard"),
    "noncombat_kw": re.compile(r"^as long as an opponent was dealt noncombat damage this turn, (?:~|this creature) has "
                               + _KW_LIST),
    "counter_vigilance": re.compile(r"^each creature you control with a \+1/\+1 counter on it has vigilance"),
    "enters_counters": re.compile(r"^(?:~|this creature) enters with (a|an|one|two|three|\d+) \+1/\+1 counters? on "
                                  r"it"),
    "death_counters_move": re.compile(r"^when (?:~|this creature) dies, put its counters on (?:up to one )?target "
                                      r"creature you control"),
    "targeted_draw": re.compile(r"^whenever (?:~|this creature) becomes the target of a spell or ability an opponent "
                                r"controls, draw (a|one|two) cards?"),
    "discount_fixed": re.compile(r"^this spell costs \{(\d+)\} less to cast if you( control a legendary creature|"
                                 r"'ve cast a noncreature spell this turn)"),
    "discount_x": re.compile(r"^this spell costs \{x\} less to cast, where x is the greatest (power|toughness) among "
                             r"creatures you control"),
    "discount_devotion": re.compile(r"^this spell costs \{x\} less to cast, where x is your devotion to (white|blue|"
                                    r"black|red|green)(?: and (white|blue|black|red|green))?\.?$"),
    "team_kw": re.compile(r"^other creatures you control have " + _KW_LIST),
    "defender_attack": re.compile(r"^creatures you control can attack as though they didn't have defender"),
    "hand_pick": re.compile(r"\b(?:target opponent|that player) reveals their hand\. you choose an? (nonland permanent|"
                            r"nonland) card from it\. (?:that player|they) discards? that card"),
    "removal_exile": re.compile(r"\bif that (?:permanent|creature) would die this turn, exile it instead"),
}


_PACKAGE_M_RES = {
    "surveil_team_pump": re.compile(r"^whenever you scry or surveil, creatures you control get \+(\d+)/\+0 until end of "
                                    r"turn\. this ability triggers only once each turn"),
    "surveil_tokens": re.compile(r"^whenever you scry or surveil, (create [^.]*\.) this ability triggers only once "
                                 r"each turn"),
    "surveil_pay": re.compile(r"^whenever you scry or surveil, you may pay \{(\d+)\}\. if you do, put a \+1/\+1 counter "
                              r"on (?:~|this creature) and draw a card"),
    "combat_buff": re.compile(r"^at the beginning of combat on your turn, another target creature you control gets "
                              r"\+(\d+)/\+\d+ until end of turn\. if you've scried or surveilled this turn, put an? "
                              r"\+1/\+1 counters? on that creature instead"),
    "death_loyalty": re.compile(r"^whenever a creature you control dies, put (a|one|two) loyalty counters? on each "
                                r"planeswalker you control"),
    "ally_death_life": re.compile(r"^whenever another creature or planeswalker you control dies, you gain (\d+) life\.?$"),
    "sac_counter": re.compile(r"^((?:\{[^}]+\})+), sacrifice another creature(?: or planeswalker)?: put (a|an|one|two) "
                              r"\+1/\+1 counters? on (?:~|this creature)\. (?:he|she|it|they) gains? " + _KW_LIST),
}


_PACKAGE_M2_RES = {
    "loot": re.compile(r"^\{t\}: draw a card, then discard a card\.?$"),
    "rummage": re.compile(r"^((?:\{[^}t]+\})*)(?:, )?\{t\}, discard a card: draw a card\.?$"),
    "sac_land": re.compile(r"^((?:\{[^}]+\})+), \{t\}, sacrifice an artifact or land: draw a card\.?$"),
    "ally_untap": re.compile(r"^whenever another nontoken creature you control enters, untap (?:~|this creature)"),
    "rummage_spell": re.compile(r"^you may discard a card\. if you do, draw a card\.?$"),
    "ally_enter_pump": re.compile(r"^whenever another creature you control enters, (?:~|this creature) gets \+x/\+0 "
                                  r"until end of turn, where x is that creature's power"),
    "opp_enter_ping": re.compile(r"^whenever a creature an opponent controls enters, (?:~|this creature|[a-z]+) deals (\d+) "
                                 r"damage to that player"),
    "opp_loyalty_ping": re.compile(r"^whenever an opponent activates a loyalty ability, (?:~|this creature|[a-z]+) deals (\d+) "
                                   r"damage to that player"),
    "ward": re.compile(r"^ward(?: \{(\d+)\}|—discard a card|—sacrifice (two|three|four) permanents)\.?$"),
    "toughness_damage": re.compile(r"^each creature you control with toughness greater than its power assigns combat "
                                   r"damage equal to its toughness rather than its power"),
}


_PACKAGE_M3_RES = {
    "debuff": re.compile(r"^target creature gets -(\d+)/-0 until end of turn\.?$"),
    "impulse": re.compile(r"^exile the top card of your library\. until the end of your next turn, you may play that "
                          r"card"),
    "draw3_token": re.compile(r"^at the beginning of each end step, if you've drawn three or more cards this turn, "
                              r"(create [^.]*\.)"),
    "combat_draw_ability": re.compile(r"^((?:\{[^}]+\})+): until end of turn, whenever (?:~|this creature|[a-z]+) "
                                      r"deals combat damage to a player, draw (a|one|two|three) cards?"),
    "equip_pump": re.compile(r"^equipped creature gets \+(\d+)/\+(\d+)(?: and has (.+?))?\.?$"),
    "equip_cost": re.compile(r"^equip ((?:\{[^}]+\})+)\.?( this ability costs \{1\} less to activate for each "
                             r"\+1/\+1 counter on the creature it targets\.?)?$"),
    "equip_has": re.compile(r"^equipped creature has (.+?)\.?$"),
    "equip_typed": re.compile(r"^equip ([a-z]+) ((?:\{[^}]+\})+)\.?$"),
    "etb_gain": re.compile(r"^when (?:this [a-z]+|~) enters,[^.]* you gain (\d+) life"),
}


def package_m3_traits(card, type_line):
    """Paket M, Teil 3: Kampftrick -N/-0, Exil spielbar, Lyra, Ausruestung, Leben beim Betreten (Nichtkreaturen)."""
    out = {}
    res = _PACKAGE_M3_RES
    pump = cost = None
    for raw, low in _clean_lines(card):
        m = res["debuff"].match(low)
        if m:
            out["debuff"] = int(m.group(1))
        if res["impulse"].match(low):
            out["impulse"] = 1
        m = res["draw3_token"].match(low)
        if m and _tokens_in(m.group(1)):
            out["draw3_token"] = _tokens_in(m.group(1))[0][1]
        m = res["combat_draw_ability"].match(low)
        if m:
            out["combat_draw_ability"] = (cost_alternatives(m.group(1).upper()), _count(m.group(2)))
        m = res["equip_pump"].match(low) or res["equip_has"].match(low)
        if m and m.re is res["equip_has"] and grant_list(m.group(1)) is None:
            m = None  # z. B. "Equipped creature has prowess" (nicht modelliert)
        if m:
            pump = (int(m.group(1)), int(m.group(2))) if m.re is res["equip_pump"] else (0, 0)
            rest = m.group(m.re.groups) or ""
            granted = grant_list(rest) if rest else None
            if granted is not None:  # "has flying and ward {1}", "has hexproof and can't be blocked"
                if granted[0]:
                    out["equip_kw"] = granted[0]
                if granted[1]:
                    out["grant_ward"] = granted[1]
            else:
                kws = tuple(k for k in re.findall(r"^([a-z ]+?)(?: and \"|$)", rest)[:1] if k in COMBAT_KEYWORDS)
                if kws:
                    out["equip_kw"] = kws
            ml = re.search(r"whenever this creature attacks, you gain (\d+) life", rest)
            if ml:
                out["equip_attack_life"] = int(ml.group(1))
        m = res["equip_cost"].match(low)
        if m:
            cost = (cost_alternatives(m.group(1).upper()), bool(m.group(2)))
        m = res["equip_typed"].match(low)
        if m:  # "Equip Wizard {1}": nur fuer Kreaturen dieses Typs
            out["equip_typed"] = (m.group(1), cost_alternatives(m.group(2).upper()))
        m = res["etb_gain"].match(low)
        if m and "Creature" not in type_line:
            out["etb_life"] = int(m.group(1))
    if pump and cost:
        out["equip"] = (cost[0], pump[0], pump[1], cost[1])
    elif pump and out.get("equip_typed"):  # nur "Equip <Typ> {N}": nur an Kreaturen dieses Typs
        out["equip"] = (out["equip_typed"][1], pump[0], pump[1], False)
        out["equip_typed"] += (True,)
    return out


_COLOR_LETTER = {"white": "W", "blue": "U", "black": "B", "red": "R", "green": "G"}
_COUNTERSPELL_RE = re.compile(r"^counter target (?:(white|blue|black|red|green) or (white|blue|black|red|green) |"
                              r"(white|blue|black|red|green) |(creature or legendary) |(noncreature) )?spell"
                              r"(?: unless its controller pays \{(\d+)\})?\.")
_BEHOLD_RE = re.compile(r"^as an additional cost to cast this spell, behold a jace or pay \{\d+\}")
_UNCOUNTERABLE_RE = re.compile(r"^this spell can't be countered")
_TWIN_RE = re.compile(r"^enchanted creature has \"\{t\}: create a token that's a copy of this creature, except it has "
                      r"haste\. exile that token at the beginning of the next end step\.\"")


_GRANT_RE = re.compile(r'^planeswalkers you control have "\[([+−-]?\d+)\]: (.+?)"\.?$')
_GRANT_BOLT_RE = re.compile(r"^this planeswalker deals (\d+) damage to up to one target creature or planeswalker and "
                            r"(\d+) damage to target player\.$")
_GRANT_FACE_RE = re.compile(r"^this planeswalker deals (\d+) damage to each opponent and you gain (\d+) life\.$")
_GRANT_MANA_RE = re.compile(r"^add \{([wubrg])\}\.$")
_GRANT_LANDS_RE = re.compile(r"^put a \+1/\+1 counter on target creature for each land you control\.$")
_GRANT_SAC_RE = re.compile(r"^you may sacrifice a creature\. if you do, (create [^.]*\.)$")


def _grant_atoms(body):
    """Effekte einer verliehenen Loyalty-Faehigkeit, None wenn nicht modelliert (z. B. Way of the Cryomancer)."""
    m = _GRANT_BOLT_RE.match(body)
    if m:
        return (("bolt", int(m.group(1)), int(m.group(2))),)
    m = _GRANT_FACE_RE.match(body)
    if m:
        return (("face", int(m.group(1))), ("life", int(m.group(2))))
    m = _GRANT_MANA_RE.match(body)
    if m:
        return (("mana", (m.group(1).upper(),)),)
    if _GRANT_LANDS_RE.match(body):
        return (("counter_lands",),)
    m = _GRANT_SAC_RE.match(body)
    if m and len(_tokens_in(m.group(1))) == 1:
        return (("sac_token", _tokens_in(m.group(1))[0][1]),)
    if body.startswith("create "):
        first, _, rest = body.partition(". ")
        tokens = _tokens_in(first if first.endswith(".") else first + ".")
        if len(tokens) != 1:
            return None
        atoms = [("token",) + tokens[0]]
        rest = rest.strip()
        m = re.fullmatch(r"surveil (\d+)\.", rest)
        if m:
            atoms.append(("surveil", int(m.group(1))))
        elif rest:
            return None
        return tuple(atoms)
    return None


def walker_traits(card):
    """L2a: verliehene Loyalty-Faehigkeiten und Ausloeser bei Loyalty-Aktivierungen."""
    out, grants = {}, []
    for _raw, low in _clean_lines(card):
        m = _GRANT_RE.match(low)
        if m:
            atoms = _grant_atoms(m.group(2).strip())
            if atoms:
                grants.append((int(m.group(1).replace("−", "-")), atoms))
            elif m.group(2).startswith("when you next cast an instant or sorcery spell this turn, copy that spell"):
                out["copy_grant"] = int(m.group(1).replace("−", "-"))
        if low.startswith("until end of turn, you may activate loyalty abilities of jace planeswalkers you control on "
                          "any player's turn"):
            out["jace_instant"] = True
        if low.startswith('planeswalkers you control have "no more than one creature can attack this planeswalker'):
            out["tomik_guard"] = True
        if low.startswith("you may sacrifice a planeswalker. if you do, search your library for a planeswalker card, "
                          "put it onto the battlefield"):
            out["entrust"] = True
        if low.startswith("search your library for a planeswalker card, reveal it, then shuffle and put that card on "
                          "top"):
            out["pw_tutor"] = True
        if low.startswith("planeswalkers you control aren't put into their owners' graveyards for having 0 loyalty"):
            out["walker_no_death"] = True
        if low.startswith("whenever you activate a loyalty ability, if you removed two or more loyalty counters to "
                          "activate it, draw a card"):
            out["loyalty_draw"] = 1
        if low.startswith("whenever you activate a loyalty ability, you gain 1 life. you may play an additional land "
                          "this turn"):
            out["loyalty_paradox"] = True
        if low.startswith("whenever you attack, if you've activated a loyalty ability this turn, untap target "
                          "attacking creature. it can't be blocked this turn"):
            out["kiora_attack"] = True
    if grants:
        out["walker_grants"] = tuple(grants)
    return out


HEARTWOOD = token_card("Heartwood", mana_src=(("G", "R"),))
_A_RES = {
    "heartwood": re.compile(r"\bcreate (a|one|two|three) heartwood tokens?"),
    "team_kw_all": re.compile(r"^creatures you control have ([a-z ,]+?)\.?$"),
    "small_unblockable": re.compile(r"^creatures you control with power or toughness 1 or less can't be blocked"),
    "counter_haste": re.compile(r"^each other creature you control with a \+1/\+1 counter on it has haste"),
    "noncombat_team_pump": re.compile(r"^whenever one or more opponents are dealt noncombat damage, creatures you "
                                      r"control get \+(\d+)/\+0 until end of turn"),
    "surveil_counter_all": re.compile(r"^whenever you scry or surveil, put (a|an|one|two) \+1/\+1 counters? on each "
                                      r"creature you control"),
    "surveil_self_pump": re.compile(r"^whenever you scry or surveil, (?:~|this creature) gets \+(\d+)/\+(\d+) until "
                                    r"end of turn\.?$"),
    "enter_surveil": re.compile(r"^whenever (?:~|this creature) or another creature you control enters, surveil (\d+)"),
    "discard_ping": re.compile(r"^whenever a player discards one or more cards, (?:~|[a-z]+) deals (\d+) damage to each "
                               r"opponent"),
    "loot": re.compile(r"^(?:when (?:~|this [a-z]+) enters, )?draw a card, then discard a card\.?$"),
    "end_untap_tokens": re.compile(r"^at the beginning of your end step, untap all tokens you control"),
    "cast_threshold": re.compile(r"^threshold — you can't cast this spell unless there are seven or more cards in your "
                                 r"graveyard"),
    "life_loss": re.compile(r"\byou lose (\d+) life\b"),
}


def package_a_traits(card, type_line):
    """Paket A: Heartwood, statische Team-Effekte, Scry/Surveil- und Betreten-Ausloeser, Abwerfen, Kleinkram."""
    out = {}
    res = _A_RES
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    for _raw, low in _clean_lines(card):
        trigger = bool(re.match(r"^(when|whenever|at the beginning)\b", low))
        m = res["heartwood"].search(low)
        if m and "sacrifice a land" not in low and '"' not in low:
            head = low.split(",")[0]
            if spell_face and not trigger:
                out["heartwood"] = out.get("heartwood", 0) + _count(m.group(1))
            elif trigger and "enters" in head:
                out["heartwood"] = _count(m.group(1))
            if trigger and "dies" in head:
                out["death_heartwood"] = _count(m.group(1))
        m = res["team_kw_all"].match(low)
        if m and _keyword_list(m.group(1)):
            out["team_kw_all"] = _keyword_list(m.group(1))
        if res["small_unblockable"].match(low):
            out["small_unblockable"] = True
        if res["counter_haste"].match(low):
            out["counter_haste"] = True
        m = res["noncombat_team_pump"].match(low)
        if m:
            out["noncombat_team_pump"] = int(m.group(1))
        m = res["surveil_counter_all"].match(low)
        if m:
            out["surveil_counter_all"] = _count(m.group(1))
        m = res["surveil_self_pump"].match(low)
        if m:
            out["surveil_self_pump"] = (int(m.group(1)), int(m.group(2)))
        m = res["enter_surveil"].match(low)
        if m:
            out["enter_surveil"] = int(m.group(1))
        m = res["discard_ping"].match(low)
        if m:
            out["discard_ping"] = int(m.group(1))
        if res["loot"].match(low) and (spell_face or low.startswith("when")):
            out["loot"] = 1
        if res["end_untap_tokens"].match(low):
            out["end_untap_tokens"] = True
        if res["cast_threshold"].match(low):
            out["cast_threshold"] = True
        m = res["life_loss"].search(low)
        if m and spell_face and not trigger:
            out["life_loss"] = int(m.group(1))
    return out


_NUM_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
_B1_RES = {
    "exile_until": re.compile(r"\buntil this (?:enchantment|artifact|creature) leaves the battlefield"),
    "sac_perm": re.compile(r"^sacrifice (?:~|this creature): destroy target artifact or enchantment\."),
    "perm_destroy": re.compile(r"(?:^|, )destroy target (noncreature, nonland permanent|artifact or enchantment)\.?$"),
    "tuck_top": re.compile(r"its owner may put it on top of their library\. if they do, ~ deals (\d+) damage to them"),
    "etb_lands": re.compile(r"^when (?:~|this creature) enters, if you control (\w+) or more lands"),
    "victim_treasure": re.compile(r"\bthey create a treasure token"),
    "sac_removal": re.compile(r"^((?:\{[^}]+\})+), sacrifice (?:~|this creature): choose target creature or "
                              r"planeswalker an opponent controls\. its owner shuffles it into their library"),
    "sweep_ability": re.compile(r"^((?:\{[^}]+\})+), \{t\}, exile (?:~|this [a-z]+): destroy all creatures\. activate "
                                r"only as a sorcery"),
}


def b1_traits(card, type_line):
    """B1: Exil bis zum Verlassen, Removal gegen Nichtkreatur-Permanents, Bibliothek mit Schaden, Bedingungen."""
    out = {}
    res = _B1_RES
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    for _raw, low in _clean_lines(card):
        if res["exile_until"].search(low):
            out["exile_until"] = True
        if res["sac_perm"].match(low):
            out["sac_perm_removal"] = "artifact_enchantment"
            if "legendary enchantment, draw a card" in low:
                out["sac_perm_draw"] = True
        m = res["perm_destroy"].search(low)
        if m and (spell_face or low.startswith("when")) and not res["sac_perm"].match(low):
            out["perm_destroy"] = "noncreature" if m.group(1).startswith("noncreature") else "artifact_enchantment"
        m = res["tuck_top"].search(low)
        if m:
            out["tuck_top_damage"] = int(m.group(1))
        m = res["etb_lands"].match(low)
        if m:
            out["etb_lands_needed"] = _NUM_WORDS.get(m.group(1)) or int(m.group(1))
        if res["victim_treasure"].search(low):
            out["victim_treasure"] = 1
        m = res["sac_removal"].match(low)
        if m:
            out["sac_removal"] = (cost_alternatives(m.group(1).upper()), ("shuffle", 0, (), False, "spell", False))
        m = res["sweep_ability"].match(low)
        if m:
            out["sweep_ability"] = cost_alternatives(m.group(1).upper())
    return out


_PW_LINE_RE = re.compile(r"^([+−-]?)(\d+|x): (.+)$")
_PRIDEMATE_RE = re.compile(r"create a 2/2 white cat soldier creature token named ajani's pridemate with \"whenever you "
                           r"gain life, put a \+1/\+1 counter on this token\.\"")
_PW_ATOMS = [
    (re.compile(r"^for each opponent, return up to one target artifact or creature that player controls to its "
                r"owner's hand\.$"), lambda m: (("bounce",),)),
    (re.compile(r"^draw three cards\. then put x \+1/\+1 counters on each creature you control, where x is the number "
                r"of cards in your hand\.$"), lambda m: (("draw", 3), ("counters_hand",))),
    (re.compile(r"^untap up to two target lands\.$"), lambda m: (("untap_lands", 2),)),
    (re.compile(r"^until your next turn, whenever one or more creatures attack one of your opponents, those creatures "
                r"get \+(\d+)/\+(\d+) and gain trample until end of turn\.$"),
     lambda m: (("attack_buff", int(m.group(1)), int(m.group(2))),)),
    (re.compile(r"^up to one target creature gets -(\d+)/-(\d+) until your next turn\.$"),
     lambda m: (("lasting_debuff", int(m.group(1)), int(m.group(2))),)),
    (re.compile(r"^each player sacrifices a creature of their choice\. if you sacrificed a creature this way, (create "
                r"[^.]*\.)$"), lambda m: (("edict_both", _tokens_in(m.group(1))[0][1]),)),
    (re.compile(r"^each opponent discards two cards\. for each opponent who didn't discard two nonland cards this way, "
                r"you draw a card\.$"), lambda m: (("opp_discard", 2),)),
    (re.compile(r"^you gain (\d+) life\.$"), lambda m: (("life", int(m.group(1))),)),
    (re.compile(r'^you get an emblem with "creatures you control get \+(\d+)/\+(\d+)\."$'),
     lambda m: (("emblem", "team", int(m.group(1)), int(m.group(2))),)),
    (re.compile(r'^you get an emblem with "whenever you cast a spell, draw a card\."$'),
     lambda m: (("emblem", "cast_draw"),)),
    (re.compile(r'^you get an emblem with "whenever you cast a spell, this emblem deals (\d+) damage to any target\."$'),
     lambda m: (("emblem", "cast_damage", int(m.group(1))),)),
    (re.compile(r"^creatures you control get \+(\d+)/\+(\d+) and gain haste until end of turn\.$"),
     lambda m: (("team_pump", int(m.group(1)), int(m.group(2)), ("haste",)),)),
    (re.compile(r"^discard your hand, then draw a card for each creature you control\.$"),
     lambda m: (("wheel_creatures",),)),
    (re.compile(r"^(?:~|[a-z]+) deals (\d+) damage to each creature except for tokens you control\.$"),
     lambda m: (("sweep_except_tokens", int(m.group(1))),)),
    (re.compile(r"^surveil (\d+)\.(?: if you put a noncreature, nonland card into your graveyard this way, put that "
                r"card into your hand\.)?$"), lambda m: (("surveil", int(m.group(1))),)),
    (re.compile(r"^add ((?:\{[wubrg]\})+)\.(?: spend this mana only to cast a noncreature spell\.)?$"),
     lambda m: tuple(("mana", (c.upper(),)) for c in re.findall(r"\{([wubrg])\}", m.group(1)))),
    (re.compile(r"^tap target artifact or creature\. put x stun counters on it\.$"), lambda m: (("stun_x",),)),
    (re.compile(r"^exile the top card of your library\. you may cast that card\. if you don't, (?:~|[a-z]+) deals "
                r"(\d+) damage to each opponent\.$"), lambda m: (("mill_top",), ("face", int(m.group(1))))),
    (re.compile(r"^(?:~|[a-z]+) deals (\d+) damage to target creature\.$"), lambda m: (("bolt_creature", int(m.group(1))),)),
    (re.compile(r"^empower (?:jace|~) x, where x is the number of islands you control\.$"), lambda m: (("empower_islands",),)),
    (re.compile(r"^until your next turn, whenever a creature attacks you or a planeswalker you control, it gets "
                r"-(\d+)/-0 until end of turn\.$"), lambda m: (("shield", int(m.group(1))),)),
    (re.compile(r"^exile all but the bottom card of each opponent's library\. activate only if there are "
                r"(twenty-five|\d+) or more loyalty counters among jaces you control\.$"),
     lambda m: (("library_exile", 25 if m.group(1) == "twenty-five" else int(m.group(1))),)),
]


def _pw_atoms(body):
    """Effekte einer Loyalty-Faehigkeit eines echten Planeswalkers, None wenn nicht modelliert."""
    if _PRIDEMATE_RE.match(body):
        token = token_card("Ajani's Pridemate", True, 2, 2, False, types=("cat", "soldier"))
        return (("token", 1, token._replace(lifegain_counter=(1, "self"))),)
    for rx, build in _PW_ATOMS:
        m = rx.match(body)
        if m:
            return build(m)
    if body.startswith("create "):
        tokens = _tokens_in(body)
        if len(tokens) == 1 and body.endswith("."):
            return (("token",) + tokens[0],)
    return None


def easy_traits(card, type_line):
    """Paket leichte FRA-Mechaniken (Mill, Threshold-Boni, Ziehen beim Sterben, Loot beim Angriff, Team-Schluesselwort,
    Token-Bonus, Landfall eines Landes, Stun, Leben, Eye of Jace, Enroot, Germinate Recruits, Room of Refuge,
    Solitary Cell)."""
    out = {}
    spell_face = "Instant" in type_line or "Sorcery" in type_line
    if "Enchantment" in type_line.split("—")[0]:
        out["is_enchantment"] = True
    for _raw, low in _clean_lines(card):
        m = re.match(r"^(?:when (?:~|this creature) enters, )?mill (a|one|two|three|four|\d+) cards?\.?$", low)
        if m and (spell_face or low.startswith("when ")):
            out["mill_self"] = _count(m.group(1))
        m = re.match(r"^(?:~|this creature) gets \+(\d+)/\+0 for every seven cards in your graveyard", low)
        if m:
            out["gy_step_power"] = (7, int(m.group(1)))
        m = re.match(r"^threshold — (?:~|this creature) gets \+(\d+)/\+0 and has ([a-z ]+?) as long as there are "
                     r"seven or more cards in your graveyard", low)
        if m and m.group(2) in COMBAT_KEYWORDS:
            out["threshold_power"], out["threshold_kw"] = int(m.group(1)), (m.group(2),)
        m = re.match(r"^when (?:~|this creature) dies, draw (a|one|two) cards?\.?$", low)
        if m:
            out["death_draw"] = _count(m.group(1))
        if low.startswith("when ~ enters, draw a card for each color among other artifacts you control"):
            out["etb_artifact_colors_draw"] = True
        if re.match(r"^whenever (?:~|this creature) attacks, draw a card, then discard a card", low):
            out["attack_loot"] = True
        m = re.match(r"^creatures you control gain ([a-z ,]+?) until end of turn\.?$", low)
        if m and spell_face:
            kws = tuple(k.strip() for k in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(1)) if k.strip())
            if kws and all(k in COMBAT_KEYWORDS for k in kws):
                out["team_grant"] = kws
        if re.match(r"^(?:~|this creature) has vigilance as long as you control a jace planeswalker", low):
            out["jace_vigilance"] = True
        m = re.match(r"^creature tokens you control get \+(\d+)/\+0 and have ([a-z ]+?)\.?$", low)
        if m and m.group(2) in COMBAT_KEYWORDS:
            out["token_pump"], out["token_kw"] = int(m.group(1)), (m.group(2),)
        m = re.match(r"^whenever a forest you control enters, if you control at least five other forests, target "
                     r"creature you control gets \+(\d+)/\+\d+ until end of turn", low)
        if m:
            out["forest_pump"] = int(m.group(1))
        if re.match(r"^when ~ enters, for each opponent, tap up to one target creature that player controls\. put a "
                    r"stun counter on each of those creatures", low):
            out["etb_stun_opp"] = True
        m = re.match(r"^whenever an opponent casts a spell with mana value (\d+) or less, you gain (\d+) life", low)
        if m:
            out["opp_cheap_cast_life"] = (int(m.group(1)), int(m.group(2)))
        m = re.match(r"^when you discard this card, you gain (\d+) life", low)
        if m:
            out["discard_life"] = int(m.group(1))
        m = re.match(r"^at the beginning of your upkeep, surveil (\d+)\. then if there are seven or more cards in your "
                     r"graveyard, sacrifice this artifact, it deals (\d+) damage to each opponent, and you gain (\d+) "
                     r"life", low)
        if m:
            out["upkeep_surveil"] = int(m.group(1))
            out["eye_threshold"] = (int(m.group(2)), int(m.group(3)))
        if low.startswith("search your library for a land card, put it into your graveyard, then shuffle"):
            out["land_to_graveyard"] = True
        m = re.match(r"^create x (.+?) creature tokens named ([a-z]+), where x is the amount of life you gained this "
                     r"turn\.?$", low)
        if m:
            tokens = _tokens_in(f"create a {m.group(1)} creature token named {m.group(2)}.")
            if tokens:
                out["life_tokens"] = tokens[0][1]
        m = re.match(r"^((?:\{[^}]+\})+), \{t\}, sacrifice this land: put (a|one|two|three|\d+) \+1/\+1 counters? on "
                     r"target creature", low)
        if m:
            out["land_sac_counters"] = (cost_alternatives(m.group(1).upper()), _count(m.group(2)))
        m = re.match(r"^((?:\{[^}]+\})+), \{t\}, discard a legendary card: draw a card", low)
        if m:
            out["legend_discard_draw"] = cost_alternatives(m.group(1).upper())
        if re.match(r"^when (?:~|this creature) enters, you may search your library for a basic land card, put that "
                    r"card onto the battlefield tapped", low):
            out["etb_basic_tapped"] = True
        if low.startswith("whenever a creature you control dies, put a charge counter on this enchantment") or \
                low.startswith("at the beginning of your first main phase, add {g} for each charge counter"):
            out["charge_on_death"] = True
        if re.match(r"^when (?:~|this creature) dies, if it isn't a token, create a token that's a copy of it", low):
            out["death_token_copy"] = True
        m = re.match(r"^(create .+? token named [a-z]+), then put a \+1/\+1 counter on each other wizard token you "
                     r"control\.?$", low)
        if m:
            out["wizard_token_counters"] = 1
            tokens = _tokens_in(m.group(1) + ".")
            if tokens:
                out["stage_token"] = tokens[0][1]
        if re.match(r"^at the beginning of each upkeep, if an opponent was dealt noncombat damage last turn, return "
                    r"this card from your graveyard to your hand", low):
            out["noncombat_recur"] = True
        m = re.match(r"^at the beginning of each player's upkeep, you create a (\d+)/(\d+) green forest tentacle land "
                     r"creature token", low)
        if m:
            out["upkeep_token"] = token_card("Forest Tentacle", True, int(m.group(1)), int(m.group(2)), False,
                                             mana_src=(("G",),), types=("tentacle",))._replace(land_types=("forest",))
        if low.startswith("whenever you cast an equipment spell or a spell that targets a creature you control, draw a "
                          "card"):
            out["own_target_draw"] = True
        if low.startswith("if one or more +1/+1 counters would be put on a creature you control, that many plus one"):
            out["counter_plus_one"] = True
        if re.match(r"^when this aura enters, tap enchanted creature\. it becomes unprepared", low):
            out["unprepare"] = True
        if low.startswith("if a creature an opponent controls would die, exile it instead"):
            out["opp_exile_instead"] = True
        if low.startswith("whenever a creature you control attacks a player alone, discard a card, then draw a card. "
                          "then put a +1/+1 counter on that creature for each card you've discarded this turn"):
            out["alone_loot"] = True
        if low.startswith("whenever a creature you control attacks a player alone, it gains double strike until end "
                          "of turn"):
            out["alone_double_strike"] = True
        if low.startswith("during combat, players can't cast spells or activate abilities that aren't mana "
                          "abilities"):
            out["combat_lock"] = True
        if re.match(r"^when (?:~|this creature) enters, draw two cards, then discard two cards\. when you discard "
                    r"one or more nonland cards this way, tap up to that many target creatures and put a stun counter "
                    r"on each of them", low):
            out["etb_loot_stun"] = True
        if low.startswith("if one or more artifact tokens would be created under your control, that many 5/5 red "
                          "dragon creature tokens with flying are created instead"):
            out["artifact_tokens_dragons"] = True
        if low.startswith('whenever you gain life, create a colorless artifact token named lotus with "{t}, sacrifice '
                          'this token: add three mana of any one color."'):
            out["lifegain_lotus"] = True
        if low.startswith("{t}: choose a color. add one mana of that color for each different power among creatures "
                          "you control"):
            out["nexus_mana"] = True
        if low.startswith("~'s power is equal to the number of card types among cards in all graveyards"):
            out["goyf"] = True
        if low.startswith("if ~'s power is negative, he assigns combat damage as though his power were positive") \
                or re.match(r"^~ assigns combat damage as though (?:her|his|its) power were positive", low):
            out["abs_damage"] = True
        if low.startswith("~ doesn't untap during your untap step"):
            out["no_untap"] = True
        if low.startswith("whenever you cast an artifact or creature spell, untap ~"):
            out["untap_on_cast"] = True
        if low.startswith("instant and sorcery spells you control have split second"):
            out["split_second"] = True
        if low.startswith("artifacts and creatures entering the battlefield don't cause abilities to trigger"):
            out["no_enter_triggers"] = True
        if 'whenever this creature attacks, it gains your choice of trample or deathtouch until end of turn' in low \
                and low.startswith("equipped creature gets"):
            out["equip_attack_choice"] = ("trample", "deathtouch")
        m = re.match(r"^((?:\{[^}]+\})+), discard this card: it deals (\d+) damage to target attacking or blocking "
                     r"creature", low)
        if m:
            out["hand_combat_bolt"] = (cost_alternatives(m.group(1).upper()), int(m.group(2)))
        if re.match(r"^threshold — sacrifice another creature or planeswalker: ~ gets -2/-0 until end of turn", low):
            out["threshold_sac_minus"] = True
        m = re.match(r"^enchanted creature gets \+(\d+)/\+(\d+)(?: and has ([a-z ,{}0-9']+?))?\.?$", low)
        if m and "Aura" in type_line:
            out["aura_pump"] = (int(m.group(1)), int(m.group(2)))
            granted = grant_list(m.group(3)) if m.group(3) else None
            if granted is not None:  # auch "trample and ward {1}"
                if granted[0]:
                    out["aura_kw"] = granted[0]
                if granted[1]:
                    out["grant_ward"] = granted[1]
        if low.startswith("when enchanted creature dies, return that card to the battlefield tapped under its "
                          "owner's control"):
            out["aura_return"] = True
        m = re.match(r"^((?:\{[^}]+\})+), sacrifice another artifact: put a \+1/\+1 counter on (?:~|this creature)\. "
                     r"it gains your choice of trample, hexproof, or haste until end of turn", low)
        if m:
            out["artifact_sac_counter"] = cost_alternatives(m.group(1).upper())
        m = re.match(r"^((?:\{[^}]+\})+): exile target creature or planeswalker you control\. reveal cards from the "
                     r"top of your library until you reveal a creature or planeswalker card", low)
        if m:
            out["identity_echo"] = cost_alternatives(m.group(1).upper())
        m = re.match(r"^\{(\d+)\}, \{t\}: target creature that attacked this turn becomes prepared", low)
        if m:
            out["arena_prepare"] = (int(m.group(1)), 4)
        m = re.match(r"^((?:\{[^}]+\})+), \{t\}: each creature you control becomes prepared", low)
        if m:
            out["codie_prepare"] = cost_alternatives(m.group(1).upper())
        if low.startswith("whenever you cast a creature spell, exile up to one other target creature you control, then "
                          "return that card to the battlefield"):
            out["cast_blink"] = True
        if low.startswith("{t}: return another target permanent you control to its owner's hand. activate only during "
                          "your turn"):
            out["rescue_bounce"] = True
        m = re.match(r"^((?:\{[^}]+\})+): this land becomes a copy of target creature you control until end of turn",
                     low)
        if m:
            out["hall_copy"] = cost_alternatives(m.group(1).upper())
        if re.match(r"^whenever (?:~|this creature) is dealt damage, you may search your library for up to that many "
                    r"land cards, put them onto the battlefield tapped", low):
            out["damage_ramp"] = True
        m = re.match(r"^enchanted permanent is a construct creature with base power and toughness (\d+)/(\d+)", low)
        if m:
            out["animate_artifact"] = (int(m.group(1)), int(m.group(2)))
        if re.match(r"^(?:~|this creature) enters with x \+1/\+1 counters on it", low):
            out["x_counters"] = True
        if re.match(r"^at the beginning of combat on your turn, you may remove a \+1/\+1 counter from (?:~|this "
                    r"creature)\. if you do, put a \+1/\+1 counter on each other creature you control", low):
            out["hydra_spread"] = True
        if re.match(r"^when (?:~|this creature) enters, search your library for a card, put it into your hand, "
                    r"shuffle, then discard a card at random", low):
            out["etb_tutor_any"] = True
        if re.match(r"^when ~ enters, you may discard a card\. if you do, search your library for an enchantment card",
                    low):
            out["etb_discard_enchant"] = True
        if low == "when you cast this spell, untap all lands you control.":
            out["cast_untap_lands"] = True
        m = re.match(r'^((?:\{[^}]+\})+), exile this card from your hand: target land gains "\{t\}: add \{c\}\{c\}" '
                     r"until this card is cast from exile\. you may cast this card for as long as it remains exiled", low)
        if m:
            out["hand_exile_land"] = cost_alternatives(m.group(1).upper())
        if low.startswith("you may cast spells with mana value less than or equal to the number of creatures you "
                          "control from your hand without paying their mana costs"):
            out["omni_free"] = True
        m = re.match(r"^when ~ enters, if you cast (?:him|her|it|them), exile up to one target nonland card of each "
                     r"card type from your graveyard\. copy those cards\. you may cast any number of spells with total "
                     r"mana value (\d+) or less from among the copies without paying their mana costs", low)
        if m:
            out["uldaros_cast"] = int(m.group(1))
        if low.startswith("whenever you cast a prepared spell, copy it"):
            out["codie_copy"] = True
        m = re.match(r"^when one or more of your opponents are dealt combat damage during your turn, draw (a|one|two|"
                     r"three) cards?\. if your library has no cards in it, you win the game\. ~'s owner shuffles", low)
        if m:
            out["fblthp_lost"] = _count(m.group(1))
        if spell_face and "target creature" in low and re.search(r"\. untap it\.?$", low):
            out["untap_target"] = True
        if re.search(r"empower jace x, where x is the number of creatures exiled this way", low):
            out["empower_x"] = "exiled"
        if re.search(r"if excess damage was dealt to that permanent this way, empower jace x, where x is that excess "
                     r"damage", low):
            out["empower_x"] = "excess"
        if low.startswith("{t}: add one mana of any color. spend this mana only to cast a planeswalker spell"):
            out["memorial_pw_mana"] = 1
        if low.startswith("{t}: add {c}. this mana can't be spent to cast spells from your hand"):
            out["restricted_mana"] = (("C",),)
        m = re.match(r"^((?:\{[^}]+\})+): create a heartwood token\. then (?:~|[a-z ]+) gets \+x/\+0 until end of "
                     r"turn, where x is the number of artifacts you control", low)
        if m:
            out["aerid_pump"] = cost_alternatives(m.group(1).upper())
        m = re.match(r"^((?:\{[^}]+\})+): put a \+1/\+1 counter on target legendary creature\.?$", low)
        if m:
            out["yoshi_counter"] = cost_alternatives(m.group(1).upper())
        m = re.match(r"^((?:\{[^}]+\})+): untap target creature\.?$", low)
        if m:
            out["hapatra_untap"] = cost_alternatives(m.group(1).upper())
        m = re.match(r"^when ~ enters, target permanent you control gains (deathtouch|hexproof) until end of turn\. put "
                     r"a \+1/\+1 counter on it if it's a creature", low)
        if m:
            out["etb_grant"] = (m.group(1),)
        m = re.match(r"^((?:\{[^}]+\})+), \{t\}, discard a card: another target creature or planeswalker you control "
                     r"gains hexproof until end of turn", low)
        if m:
            out["liliana_hexproof"] = cost_alternatives(m.group(1).upper())
    return out


def walker_card_traits(card, type_line, spec):
    """L2: Start-Loyalty, Loyalty-Faehigkeiten und Ausloeser echter Planeswalker; Removal gegen Planeswalker."""
    out, abilities, static = {}, [], []
    front = (card.get("card_faces") or [card])[0]
    if "Planeswalker" in type_line:
        raw = front.get("loyalty") or card.get("loyalty") or ""
        if str(raw).isdigit():
            out["loyalty_start"] = int(raw)
        for _raw, low in _clean_lines(card):
            m = _PW_LINE_RE.match(low)
            if m:
                atoms = _pw_atoms(m.group(3).strip())
                if atoms:
                    cost = "X" if m.group(2) == "x" else (-1 if m.group(1) in "−-" and m.group(1) else 1) * int(m.group(2))
                    abilities.append((cost, atoms))
                continue
            if low.startswith("at the beginning of each opponent's draw step, you draw a card"):
                static.append("opp_draw")
            if re.match(r"^whenever you gain life, put a loyalty counter on (?:~|[a-z]+)\.?$", low):
                static.append("lifegain_loyalty")
            m = re.match(r"^whenever you activate a loyalty ability, (create [^.]*\.)", low)
            if m and _tokens_in(m.group(1)):
                out["activation_tokens"] = tuple(_tokens_in(m.group(1)))
    for _raw, low in _clean_lines(card):
        if low.startswith("whenever a creature you control with power 4 or greater enters, draw a card"):
            static.append("big_enter_draw")
    if abilities:
        out["pw_abilities"] = tuple(abilities)
    if static:
        out["pw_static"] = tuple(static)
    if spec and spec[0] in ("destroy", "damage"):
        text = " ".join(low for _raw, low in _clean_lines(card))
        if "or planeswalker" in text or spec[3]:
            out["hits_walkers"] = True
    return out


def counter_traits(card):
    """Counterspells (L1): Art, Farbbedingung, "unless its controller pays {N}"; Behold a Jace; nicht konterbar."""
    out = {}
    for _raw, low in _clean_lines(card):
        m = _COUNTERSPELL_RE.match(low)
        if m:
            colors = tuple(sorted(_COLOR_LETTER[c] for c in m.group(1, 2, 3) if c))
            kind = "creature_or_legendary" if m.group(4) else "noncreature" if m.group(5) else "any"
            out["counter"] = (kind, colors, int(m.group(6)) if m.group(6) else 0)
        if _BEHOLD_RE.match(low):
            out["behold_jace"] = True
        if _UNCOUNTERABLE_RE.match(low):
            out["uncounterable"] = True
        if _TWIN_RE.match(low):
            out["twin"] = True
    return out


def package_m2_traits(card):
    """Paket M, Teil 2: Loot/Rummage, Enttappen, Ausloeser beim Betreten anderer Kreaturen, Ward."""
    out = {}
    res = _PACKAGE_M2_RES
    draws = []
    for raw, low in _clean_lines(card):
        if res["loot"].match(low):
            draws.append((((0, ()),), True, "loot"))
        m = res["rummage"].match(low)
        if m:
            draws.append((cost_alternatives(m.group(1).upper()) if m.group(1) else ((0, ()),), True, "rummage"))
        m = res["sac_land"].match(low)
        if m:
            draws.append((cost_alternatives(m.group(1).upper()), True, "sac_land"))
        if res["ally_untap"].match(low):
            out["ally_untap"] = True
        if res["rummage_spell"].match(low):
            out["rummage_spell"] = True
        if res["ally_enter_pump"].match(low):
            out["ally_enter_pump"] = True
        m = res["opp_enter_ping"].match(low)
        if m:
            out["opp_enter_ping"] = int(m.group(1))
        m = res["opp_loyalty_ping"].match(low)
        if m:
            out["opp_loyalty_ping"] = int(m.group(1))
        m = res["ward"].match(low) or next((res["ward"].match(t.strip()) for t in low.split(",")[1:]
                                             if res["ward"].match(t.strip())), None)  # Schluesselwortzeile
        if m:
            out["ward"] = ("mana", int(m.group(1))) if m.group(1) else ("sac", _count(m.group(2))) if m.group(2)                 else ("discard",)
        if res["toughness_damage"].match(low):
            out["toughness_damage"] = True
    if draws:
        out["draw_abilities"] = tuple(draws)
    return out


def package_m_traits(card):
    """Paket M: Ausloeser bei Scry/Surveil, Beginn des Kampfs, Tod und Opfern (als dict mit den Card-Feldern)."""
    out = {}
    res = _PACKAGE_M_RES
    for raw, low in _clean_lines(card):
        m = res["surveil_team_pump"].match(low)
        if m:
            out["surveil_team_pump"] = int(m.group(1))
        m = res["surveil_tokens"].match(low)
        if m and _tokens_in(m.group(1)):
            out["surveil_tokens"] = tuple(_tokens_in(m.group(1)))
        m = res["surveil_pay"].match(low)
        if m:
            out["surveil_pay"] = int(m.group(1))
        m = res["combat_buff"].match(low)
        if m:
            out["combat_buff"] = int(m.group(1))
        m = res["death_loyalty"].match(low)
        if m:
            out["death_loyalty"] = _count(m.group(1))
        m = res["ally_death_life"].match(low)
        if m:
            out["ally_death_life"] = int(m.group(1))
        m = res["sac_counter"].match(low)
        if m:
            kws = re.sub(r" until end of turn$", "", m.group(3).strip())
            out["sac_counter"] = (cost_alternatives(m.group(1).upper()), _count(m.group(2)), _keyword_list(kws))
    return out


def _keyword_list(text):
    kws = tuple(k.strip() for k in re.split(r",\s*(?:and\s+)?|\s+and\s+", text) if k.strip())
    return kws if kws and all(k in COMBAT_KEYWORDS or k == "haste" for k in kws) else ()


def package_s_traits(card):
    """Paket S: Ausloeser bei Nichtkreatur-Zaubern, Lebensgewinn und Angriff, kleine statische Effekte,
    Kostensenkung, Abwerfen nach Wahl, Exil statt Sterben (als dict mit den Card-Feldern)."""
    out = {}
    res = _PACKAGE_S_RES
    for _raw, low in _clean_lines(card):
        m = res["cast_counter"].match(low)
        if m:
            out["cast_counter"] = _count(m.group(1))
        m = res["cast_team_pump"].match(low)
        if m:
            out["cast_team_pump"] = int(m.group(1))
        m = res["type_haste"].match(low)
        if m and m.group(1) not in ("creature", "other creature"):
            out["type_haste"] = m.group(1)
        m = res["lifegain_self"].match(low)
        if m:
            out["lifegain_counter"] = (_count(m.group(1)), "self")
        m = res["lifegain_draw"].match(low)
        if m:
            out["lifegain_draw"] = _count(m.group(1))
        m = res["lifegain_loyalty"].match(low)
        if m:
            out["lifegain_loyalty"] = _count(m.group(1))
        m = res["attack_drain"].match(low)
        if m:
            out["attack_drain"] = (int(m.group(1)), int(m.group(2)))
        if res["attack_exile_gy"].match(low):
            out["attack_exile_gy"] = True
        m = res["own_turn_kw"].match(low)
        if m and _keyword_list(m.group(1)):
            out["own_turn_kw"] = _keyword_list(m.group(1))
        m = res["threshold_bonus"].match(low)
        if m:
            out["threshold_bonus"] = int(m.group(1))
        m = res["noncombat_kw"].match(low)
        if m and _keyword_list(m.group(1)):
            out["noncombat_kw"] = _keyword_list(m.group(1))
        if res["counter_vigilance"].match(low):
            out["counter_vigilance"] = True
        m = res["enters_counters"].match(low)
        if m:
            out["enters_counters"] = _count(m.group(1))
        if res["death_counters_move"].match(low):
            out["death_counters_move"] = True
        m = res["targeted_draw"].match(low)
        if m:
            out["targeted_draw"] = _count(m.group(1))
        m = res["discount_fixed"].match(low)
        if m:
            out["self_discount"] = ("legendary" if "legendary" in m.group(2) else "noncreature", int(m.group(1)))
        m = res["discount_x"].match(low)
        if m:
            out["self_discount"] = (m.group(1),)
        m = res["discount_devotion"].match(low)
        if m:  # Devotion (700.5), NAU Salinae
            names = {"white": "W", "blue": "U", "black": "B", "red": "R", "green": "G"}
            out["self_discount"] = ("devotion", "".join(names[g] for g in m.groups() if g))
        m = res["team_kw"].match(low)
        if m and _keyword_list(m.group(1)):
            out["team_kw"] = _keyword_list(m.group(1))
        if res["defender_attack"].match(low):
            out["defender_attack"] = True
        m = res["hand_pick"].search(low)
        if m:
            out["hand_pick"] = "permanent" if "permanent" in m.group(1) else "nonland"
        if res["removal_exile"].search(low):
            out["removal_exile"] = True
    return out


def targets_opponent(card, type_line, spec):
    """Zauber (Instant, Sorcery, Aura) mit Ziel beim Gegner: Removal auf eine Kreatur oder "target opponent/player"."""
    if not ("Instant" in type_line or "Sorcery" in type_line or "Aura" in type_line):
        return False
    if spec and spec[0] not in ("sweep", "sweep_damage", "edict"):
        return True
    return any("target opponent" in low or "target player" in low for _raw, low in _clean_lines(card))


def prepared_mode(card):
    """Prepared-Karten (Layout "prepare"): "enters prepared" -> "enters", "... becomes prepared" (im Upkeep) ->
    "upkeep", beides -> "both"; sonst "" (Wortlaut unbekannt, nicht modelliert)."""
    faces = card.get("card_faces") or []
    if card.get("layout") != "prepare" or len(faces) < 2:
        return ""
    low = re.sub(r"\([^)]*\)", " ", faces[0].get("oracle_text") or "").lower()
    enters = bool(re.search(r"\benters prepared\b", low))
    upkeep = bool(re.search(r"\bupkeep\b[^.]*\bbecomes prepared\b", low))
    if not enters and not upkeep and re.search(r"whenever one or more cards are put into your graveyard from your "
                                               r"library, [^.]*becomes prepared", low):
        return "mill"  # Zimone the Calculating
    if not enters and not upkeep and re.search(r"at the beginning of each end step, if three or more creatures died "
                                               r"this turn, this creature becomes prepared", low):
        return "deaths3"  # Bloodline Recollector
    if not enters and not upkeep:
        from components.cards_sos import prepare_triggers  # spaet importiert: cards_sos nutzt Helfer aus cards
        if prepare_triggers(card):
            return "trigger"  # SOS: erst ein Ausloeser macht sie prepared (Card.prepare_on)
    return "both" if enters and upkeep else "enters" if enters else "upkeep" if upkeep else ""


def prepared_spell(card):
    """Die Zauberhaelfte einer Prepared-Karte als eigene Karte (Kopie, die keine Handkarte verbraucht)."""
    face = (card.get("card_faces") or [{}, {}])[1]
    raw = {"name": face.get("name", ""), "type_line": face.get("type_line", ""), "mana_cost": face.get("mana_cost", ""),
           "oracle_text": face.get("oracle_text", ""), "colors": face.get("colors") or card.get("colors") or [],
           "keywords": [], "layout": "normal"}
    return card_info(raw)[0]._replace(is_copy=True)


EMPOWER_RE = re.compile(r"empower jace (\d+|x)\b", re.I)
EMPOWER_KIND_LABEL = {"spell": "Zauber", "etb": "beim Betreten", "other_once": "einmaliger Sonderfall",
                      "trigger": "Auslöser", "activated": "bezahlbar", "unknown": "nicht erkannt"}
EMPOWER_ONCE = ("spell", "etb", "other_once")
EMPOWER_RECURRING = ("trigger", "activated")


def classify_empower_line(line, spell_face):
    """Ordnet eine Textzeile mit 'empower Jace' ein. Gibt Liste (Art, Ausloeser, Kosten, Tap, unmodelliert) zurueck."""
    low = re.sub(r"^landfall — ", "", line.lower())  # Faehigkeitswort ohne eigene Regel (207.2c)
    m = re.match(r"^([^:]+):\s*(.*empower jace.*)$", low)
    if m and "{" in m.group(1) and not re.match(r"^(when|whenever|at )", m.group(1).strip()):
        cost_txt = line.split(":", 1)[0]
        tap = "{T}" in cost_txt
        mana = "".join(re.findall(r"\{[^}]+\}", cost_txt.replace("{T}", "")))
        rest = re.sub(r"\{[^}]+\}", "", cost_txt)
        rest = re.sub(r"[\s,]+", " ", rest).strip()
        return [("activated", "", cost_alternatives(mana) if mana else ((0, ()),), tap, bool(rest))]
    if re.match(r"^(when|whenever|at the beginning)\b", low):
        head = low.split(",", 1)[0]
        if low.startswith("when "):
            if "enters" in head:
                out = [("etb", "", (), False, False)]
                if " or attacks" in head:
                    out.append(("trigger", "attack", (), False, False))
                return out
            if "cast this spell" in head:
                return [("spell", "", (), False, False)]
            if any(w in head for w in ("dies", "leaves", "sacrificed", "graveyard", "is exiled")):
                return [("other_once", "", (), False, True)]
            return [("unknown", "", (), False, True)]
        if low.startswith("at the beginning"):
            trig = "turn"
        elif "attack" in head:
            trig = "attack"
        elif re.search(r"\bcasts?\b", head):
            if "noncreature" in head:
                trig = "cast:noncreature"
            elif "instant or sorcery" in head:
                trig = "cast:instant_sorcery"
            elif "creature spell" in head:
                trig = "cast:creature"
            elif "spell" in head:
                trig = "cast:any"
            else:
                trig = "?"
        elif "enters" in head:
            trig = "enter:land" if "land" in head else "enter:creature" if "creature" in head else "enter:any"
        else:
            trig = "?"
        return [("trigger", trig, (), False, trig == "?")]
    if spell_face:
        return [("spell", "", (), False, False)]
    return [("unknown", "", (), False, True)]


def parse_empower(card):
    """Liest alle 'empower Jace'-Effekte einer Karte (alle Seiten). Gibt (Effekte, Textzeilen) zurueck."""
    faces = card.get("card_faces") or [card]
    effects, texts = [], []
    for fi, face in enumerate(faces):
        text = face.get("oracle_text")
        if text is None and len(faces) == 1:
            text = card.get("oracle_text", "")
        tl = (face.get("type_line") or card.get("type_line") or "").split(" // ")[0]
        spell_face = "Instant" in tl or "Sorcery" in tl
        for raw in (text or "").split("\n"):
            line = re.sub(r"\([^)]*\)", "", raw).strip()  # Erinnerungstext entfernen
            found = EMPOWER_RE.findall(line)
            if not found:
                continue
            n = sum(int(v) for v in found if v.lower() != "x")
            xval = any(v.lower() == "x" for v in found)
            texts.append(raw.strip())
            low = line.lower()
            known = "exile this card from your graveyard" in low or re.match(  # Campus Crier, Jace +1 (modelliert)
                r"^[+−-]?\d+: empower jace x, where x is the number of islands you control", low)
            for kind, trig, cost, tap, unmod in classify_empower_line(line, spell_face):
                effects.append((fi, kind, n, trig, cost, tap, unmod and not known, xval))
    return tuple(effects), " / ".join(texts)[:240]


def pw_tags_for(card, front_type):
    """Weitere Jace-/Planeswalker-Bezuege (ohne Empower): jace, pw_help, pw_removal, is_pw."""
    faces = card.get("card_faces") or [card]
    text = " ".join((f.get("oracle_text") or "") for f in faces) if card.get("card_faces") else card.get("oracle_text", "")
    low = re.sub(r"\([^)]*\)", " ", text.lower())  # Erinnerungstext ignorieren
    for nm in {card.get("name", "")} | {f.get("name", "") for f in faces}:
        if nm:
            low = low.replace(nm.lower(), " ")
    low = EMPOWER_RE.sub(" ", low)
    low = re.sub(r"\bempower jace\b", " ", low)
    tags = []
    if "Planeswalker" in front_type:
        tags.append("is_pw")
    if re.search(r"\bjace\b", low):
        tags.append("jace")
    if "planeswalker" in low or "loyalty counter" in low or "proliferate" in low:
        harm = re.sub(r"loyalty counters?", " ", low)
        if (re.search(r"\b(destroys?|exiles?|fights?|deals? [^.\n]*damage|damage to)\b[^.\n]*planeswalker", harm)
                or re.search(r"planeswalker (an opponent controls|you don't control)", harm)):
            tags.append("pw_removal")
        else:
            tags.append("pw_help")
    return tuple(tags)


def empower_tags_text(effects):
    out = []
    for fi, kind, n, trig, cost, tap, unmod, xval in effects:
        label = t(EMPOWER_KIND_LABEL[kind])
        out.append(t("   [Empower Jace {val} · {label}]",
                     val=f"{'X' if xval and not n else n}{'+X' if xval and n else ''}", label=label))
    return "".join(dict.fromkeys(out))


_S = r"(?:~|this creature|it|he|she)"
_N = r"(a|an|one|two|three|four|five|\d+)"
_PREFIX = r"(?:[a-z' ]+ — )?"  # Faehigkeitswort wie "Infusion —", "Repartee —"
_F_RES = {
    "cond_another": re.compile(r"^(?:~|this creature) has (.+?) as long as you control another ([a-z]+)\.$"),
    "cond_another_pump": re.compile(r"^as long as you control another ([a-z]+), (~|this creature) gets \+(\d+)/\+(\d+)"
                                    r"(?: and has (.+?))?\.$"),
    "cond_gained": re.compile(_PREFIX + r"(~|this creature|creatures you control) gets? \+(\d+)/\+(\d+)"
                              r"(?: and ha(?:s|ve) (.+?))? as long as you gained life this turn\.$"),
    "cond_gy": re.compile(r"^as long as there are " + _N + r" or more creature cards in your graveyard, "
                          r"(?:~|this creature) gets \+(\d+)/\+(\d+)\.$"),
    "counter_kw": re.compile(r"^(?:creatures you control with (?:\+1/\+1 )?counters on them have|each creature you "
                             r"control "
                             r"with a \+1/\+1 counter on it has) (.+?)\.$"),
    "combat_counter": re.compile(r"^at the beginning of combat on your turn, put " + _N + r" \+1/\+1 counters? on "
                                 r"target creature you control\.(?: it gains (.+?) until end of turn\.)?$"),
    "attack_self": re.compile(_PREFIX + r"whenever (?:~|this creature) attacks( alone)?, " + _S +
                              r" (?:gets \+(\d+)/\+(\d+)(?: and gains (.+?))?|gains (.+?)) until end of turn\.$"),
    "alone_kw": re.compile(r"^whenever a creature you control attacks alone, it gains (.+?) until end of turn\.$"),
    "attack_target": re.compile(r"^whenever (?:~|this creature) attacks, target attacking creature (?:gets "
                                r"\+(\d+)/\+(\d+)(?: and gains (.+?))?|gains (.+?)) until end of turn\.$"),
    "equipped_attack_kw": re.compile(r"^whenever (?:~|this creature) attacks, each equipped attacking creature gains "
                                     r"(.+?) until end of turn\.$"),
    "equip_etb": re.compile(r"^when this equipment enters, attach it to target ([a-z]+) you control\.(?: (that "
                            r"creature gains (.+?) until end of turn|untap that creature)\.)?$"),
    "equip_etb_token": re.compile(r"^when this equipment enters, (create [^,]+ token), then attach this equipment "
                                  r"to it\.$"),
    "equip_token": re.compile(r"^when (?:~|this creature) enters, create a colorless equipment artifact token named "
                              r"([a-z' ]+) with \"equipped creature gets \+(\d+)/\+(\d+)\" and equip "
                              r"((?:\{[^}]+\})+)\.(?: (when you do, attach it to target creature you control|attach "
                              r"it to ~)\.)?$"),
    "crew": re.compile(r"^crew (\d+)$"),
    "station_tier": re.compile(r"^(\d+)\+ \| (.+)$"),
    "station_team": re.compile(r"^(other )?creatures you control get \+(\d+)/\+(\d+)\.$"),
    "lib_creature_minus": re.compile(r"^(?:~|this creature) gets -1/-1 for each creature card in your library\.$"),
    "debuff_perpetual": re.compile(r"^target creature perpetually gets -(\d+)/-0\.$"),
    "lifegain_perpetual": re.compile(r"^whenever you gain life, (?:~|this creature) perpetually gets \+(\d+)/\+(\d+)\.$"),
    "next_pw_discount": re.compile(r"^the next planeswalker spell you cast costs \{(\d+)\} less to cast\.$"),
    "gy_conjure": re.compile(r"^when this card is put into your graveyard from anywhere, conjure a card named .+ into "
                             r"your hand\.$"),
    "hand_pick_gift": re.compile(r"^when (?:~|this creature) enters, look at all nonland cards in target player's "
                                 r"hand\. you may exile one of those cards\. if you do, that player conjures a card "
                                 r"named .+ into their hand\.$"),
    "etb_conjure": re.compile(r"^when (?:~|this creature) enters, conjure a card named .+ onto the battlefield\.$"),
    "red_plus_one": re.compile(r"^if a red source you control would deal damage to a permanent or player, it deals "
                               r"that much damage plus 1 instead\.$"),
    "noncombat_seek": re.compile(r"^whenever a source you control deals noncombat damage to an opponent, seek a card "
                                 r"with mana value equal to the damage dealt\. discard that card at the beginning of "
                                 r"the next end step\.$"),
    "opp_etb_life": re.compile(r"^when this enchantment enters, each opponent gains (\d+) life\.$"),
    "verse": re.compile(r"^whenever you cast an instant or sorcery spell, put a verse counter on this enchantment, then "
                        r"it deals damage equal to the number of verse counters on it to target player or "
                        r"planeswalker\.$"),
    "attack_tap": re.compile(r"^whenever (~|this creature|equipped creature) attacks, tap target creature defending "
                             r"player controls\.$"),
    "cast": re.compile(_PREFIX + r"whenever you cast (or copy an instant or sorcery spell|an instant or sorcery spell that targets a creature|an instant "
                       r"or sorcery spell|a noncreature spell|a creature or spacecraft spell|a creature spell|a spell that targets a creature you "
                       r"control|a multicolored spell|a spell|an? [a-z]+ spell), (.+)$"),
    "dilemma": re.compile(_PREFIX + r"whenever you face a dilemma, (.+)$"),
}
_CAST_FILTER = {"or copy an instant or sorcery spell": "instsorc",  # Magecraft (Kopien loesen nicht aus)
                "an instant or sorcery spell that targets a creature": "instsorc_creature",
                "an instant or sorcery spell": "instsorc", "a noncreature spell": "noncreature",
                "a creature spell": "creature", "a creature or spacecraft spell": "creature_spacecraft",
                "a spell that targets a creature you control": "own_creature",
                "a multicolored spell": "multicolor", "a spell": "spell"}
_CAST_ATOM_RES = (
    (re.compile(rf"^{_S} gets \+(\d+)/\+(\d+) until end of turn and deals (\d+) damage to each opponent$"),
     lambda m: (("pump", int(m.group(1)), int(m.group(2))), ("face", int(m.group(3))))),
    (re.compile(rf"^{_S} gets \+(\d+)/\+(\d+)(?: and gains (.+?))? until end of turn$"),
     lambda m: (("pump", int(m.group(1)), int(m.group(2))),) + ((("kw", _kw_only(m.group(3))),) if m.group(3)
                                                                else ())),
    (re.compile(rf"^{_S} (?:also )?gains (.+?) until end of turn$"), lambda m: (("kw", _kw_only(m.group(1))),)),
    (re.compile(rf"^put {_N} \+1/\+1 counters? on {_S}$"), lambda m: (("counter", _count(m.group(1))),)),
    (re.compile(rf"^put {_N} \+1/\+1 counters? on each creature you control$"),
     lambda m: (("counter_all", _count(m.group(1))),)),
    (re.compile(rf"^put {_N} \+1/\+1 counters? on each other creature you control$"),
     lambda m: (("counter_others", _count(m.group(1))),)),
    (re.compile(rf"^put {_N} \+1/\+1 counters? on target creature(?: you control)?$"),  # Rutherford: wir waehlen
     lambda m: (("target_counter", _count(m.group(1))),)),
    (re.compile(r"^creatures you control get \+(\d+)/\+(\d+) until end of turn$"),
     lambda m: (("team_pump", int(m.group(1)), int(m.group(2))),)),
    (re.compile(rf"^{_S} deals (\d+) damage to each opponent$"), lambda m: (("face", int(m.group(1))),)),
    (re.compile(rf"^{_S} deals (\d+) damage to any target$"), lambda m: (("bolt", int(m.group(1))),)),
    (re.compile(r"^target creature you control has base power (\d+) until end of turn$"),
     lambda m: (("base_power", int(m.group(1))),)),
    (re.compile(rf"^{_S} deals damage equal to that spell's mana value to any target$"), lambda m: (("bolt", "mv"),)),
    (re.compile(rf"^{_S} gets \+x/\+0 until end of turn, where x is the amount of mana spent to cast that spell$"),
     lambda m: (("pump", "spent", 0),)),
    (re.compile(r"^put x \+1/\+1 counters on target creature you control, where x is that spell's mana value$"),
     lambda m: (("target_counter", "mv"),)),
    (re.compile(r"^each opponent loses (\d+) life and you gain (\d+) life$"),
     lambda m: (("drain", int(m.group(1)), int(m.group(2))),)),
    (re.compile(rf"^(?:you )?draw {_N} cards?$"), lambda m: (("draw", _count(m.group(1))),)),
    (re.compile(rf"^{_S} can't be blocked this turn$"), lambda m: (("unblockable",),)),
    (re.compile(r"^surveil (\d+)$"), lambda m: (("surveil", int(m.group(1))),)),
    (re.compile(r"^(create .+ tokens?(?: with [a-z ,]+)?)$"),
     lambda m: tuple(("token", n, t) for n, t in _tokens_in(m.group(1) + ".")) or None),
)


def _kw_only(text):
    """Nur Schluesselwoerter (ohne Ward), sonst None."""
    granted = grant_list(text or "")
    return granted[0] if granted is not None and granted[0] and not granted[1] else None


def _cast_atoms(text):
    """Effekte eines Ausloesers beim Wirken (Saetze nacheinander) oder None, wenn ein Satz nicht modelliert ist."""
    atoms = []
    for sentence in re.split(r"\.\s+", text.strip().rstrip(".")):
        for rx, build in _CAST_ATOM_RES:
            m = rx.match(sentence.strip())
            if m:
                got = build(m)
                if got is None or any(a[0] == "kw" and a[1] is None for a in got):
                    return None
                atoms += got
                break
        else:
            return None
    return tuple(atoms)


def _cast_trigger(body):
    """(Effekte, Effekte ab 5 Mana, "instead"/"also"/"") fuer den Text nach "Whenever you cast ..., " oder None."""
    if body == "draw a card. then discard a card unless five or more mana was spent to cast that spell.":
        return (("draw", 1), ("discard", 1)), (("draw", 1),), "instead"  # Muse Seeker
    m = re.match(r"^(.*?)\. if five or more mana was spent to cast that spell, (.*?)( instead)?\.$", body)
    if not m:
        atoms = _cast_atoms(body)
        return (atoms, (), "") if atoms else None
    atoms, big = _cast_atoms(m.group(1)), _cast_atoms(m.group(2))
    if not atoms or not big:
        return None
    return atoms, big, "instead" if m.group(3) else "also"


_SDS_RES = {
    "draw_life": re.compile(r"^whenever you draw a card, you gain (\d+) life\.$"),
    "opp_draw_loss": re.compile(r"^whenever an opponent draws a card, they lose (\d+) life\.$"),
    "red_plus_two": re.compile(r"^if a red source you control would deal damage to an opponent or a permanent an "
                               r"opponent controls, it deals that much damage plus 2 instead\.$"),
    "team_counter_mana": re.compile(r'^each creature you control with a counter on it has "\{t\}: add \{([wubrg])\}\."$'),
    "etb_up_to_one": re.compile(r"^when ~ enters, choose up to one —$"),
    "countered_draw": re.compile(r"^•\s*counter target spell, activated ability, or triggered ability\. its controller "
                               r"draws a card\.$"),
    "removal_draw": re.compile(r"^•\s*destroy another target creature or planeswalker\. its controller draws a "
                               r"card\.$"),
    "sweep_draw": re.compile(r"^destroy all creatures\. they can't be regenerated\. draw a card for each creature "
                             r"destroyed this way\.$"),
    "cycling": re.compile(r"^cycling ((?:\{[^}]+\})+)$"),
    "cycle_sweep": re.compile(r"^when you cycle this card, all creatures get -(\d+)/-\1 until end of turn\.$"),
    "upkeep_punish": re.compile(r"^at the beginning of each opponent's upkeep, ~ deals (\d+) damage to that player "
                                r"unless they sacrifice a creature of their choice\.$"),
    "god": re.compile(r"^as long as your devotion to (white|blue|black|red|green)(?: and (white|blue|black|red|green))? "
                      r"is less than (one|two|three|four|five|six|seven|eight|\d+), ~ isn't a creature\.$"),
    # Paket D
    "legend_colors_pt": re.compile(r"^~ gets \+1/\+1 for each color among other legendary permanents you control\.$"),
    "death_double": re.compile(r"^if a creature dying causes a triggered ability of a permanent you control to "
                               r"trigger, that ability triggers an additional time\.$"),
    "gy_indestructible": re.compile(r"^((?:\{([wubrg])/p\})+), exile (two|three|four|\d+) creature cards from your "
                                    r"graveyard: put an indestructible counter on ~\.$"),
    "end_impulse": re.compile(r"^(?:[a-z ]+ — )?at the beginning of your end step, exile the top card of your library\. "
                              r"until the end of your next turn, you may play that card\.$"),
    "exile_play_treasure": re.compile(r"^(?:[a-z ]+ — )?whenever you play a card from exile, create a treasure "
                                      r"token\.$"),
    "second_spell_impulse": re.compile(r"^whenever you cast your second spell each turn, exile the top card of your "
                                       r"library\. until the end of your next turn, you may play that card\.$"),
    "stella_copy": re.compile(r"^\{t\}: copy target instant or sorcery spell you control\. you may choose new targets "
                              r"for the copy\. activate only if you've cast three or more spells this turn\.$"),
    # Paket E
    "riku_modal": re.compile(r"^whenever you cast a modal spell, choose up to x, where x is the number of times you "
                             r"chose a mode for that spell —$"),
    "attack_double": re.compile(r"^if a creature attacking causes a triggered ability of a permanent you control to "
                                r"trigger, that ability triggers an additional time\.$"),
    "alt_sac_white": re.compile(r"^you may sacrifice a nontoken white creature rather than pay this spell's mana "
                                r"cost\.$"),
    "flare_effect": re.compile(r"^until end of turn, your life total can't change, and permanents you control gain "
                               r"hexproof and indestructible\.$"),
    "galina_steal": re.compile(r"^(\{u\}\{u\}), \{t\}: gain control of target legendary permanent\.$"),
    "landwalk": re.compile(r"^(island|swamp|forest|mountain|plains)walk$"),
    "thada_steal": re.compile(r"^whenever ~ deals combat damage to a player, search that player's library for an "
                              r"artifact card and exile it\. then that player shuffles\. until end of turn, you may play "
                              r"that card\.$"),
    "opp_mill_double": re.compile(r"^if an opponent would mill one or more cards, they mill twice that many cards "
                                  r"instead\.$"),
}
_GOD_COUNT = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}


def sds_traits(card, type_line):
    """SDS (Stardates, Bonusblatt in TRK): Sheoldred, Torbran, Rishkar, Ertai, Decree of Pain, Mogis (als dict mit den
    Card-Feldern). Ertais Zerstoeren-Modus liest removal_spec (Modus "choose up to one" beim Betreten)."""
    out, res, modal, lines = {}, _SDS_RES, False, list(_clean_lines(card))
    for _raw, low in lines:
        for key in ("draw_life", "opp_draw_loss", "upkeep_punish"):
            m = res[key].match(low)
            if m:
                out[key] = int(m.group(1))
        if res["red_plus_two"].match(low):
            out["red_plus_two"] = True
        m = res["team_counter_mana"].match(low)
        if m:
            out["team_counter_mana"] = ((m.group(1).upper(),),)
        if res["etb_up_to_one"].match(low):
            modal = True
            continue
        if modal and low.startswith("•"):
            if res["countered_draw"].match(low):
                out["counter"], out["countered_draw"] = ("any", (), 0), True
            if res["removal_draw"].match(low):
                out["removal_draw"] = True
        else:
            modal = False
        if res["sweep_draw"].match(low):
            out["sweep_draw"] = True
        for key in ("legend_colors_pt", "death_double", "exile_play_treasure", "stella_copy"):
            if res[key].match(low):
                out[key] = True
        for key in ("end_impulse", "second_spell_impulse"):
            if res[key].match(low):
                out[key] = 1
        for key in ("attack_double", "alt_sac_white", "thada_steal", "opp_mill_double"):
            if res[key].match(low):
                out[key] = True
        if res["riku_modal"].match(low):  # die drei Modi stehen fest auf der Karte
            out["riku_modal"] = True
        if res["flare_effect"].match(low):  # wie The Needs of the Many (Schaden an uns verhindert)
            out["needs_many"] = True
        m = res["galina_steal"].match(low)
        if m:
            out["galina_steal"] = cost_alternatives(m.group(1).upper())
        m = res["landwalk"].match(low)
        if m:
            out["landwalk"] = m.group(1)
        m = res["gy_indestructible"].match(low)
        if m:  # Drivnod: Phyrexian-Mana zahlt battle.drivnod_counter mit Farbe oder 2 Leben
            out["gy_indestructible"] = (m.group(2).upper(), m.group(1).count("{"),
                                        _NUM_WORDS.get(m.group(3)) or int(m.group(3)))
        m = res["god"].match(low)
        if m:
            names = {"white": "W", "blue": "U", "black": "B", "red": "R", "green": "G"}
            front = (card.get("card_faces") or [card])[0]
            pw = str(front.get("power") or card.get("power") or "0")
            tg = str(front.get("toughness") or card.get("toughness") or "0")
            n = m.group(3)
            out["god_devotion"] = ("".join(names[g] for g in m.groups()[:2] if g), _GOD_COUNT.get(n) or int(n))
            out["god_pt"] = (int(pw) if pw.isdigit() else 0, int(tg) if tg.isdigit() else 0, combat_keywords(card))
    cyc = next((res["cycling"].match(low) for _r, low in lines if res["cycling"].match(low)), None)
    sweep = next((res["cycle_sweep"].match(low) for _r, low in lines if res["cycle_sweep"].match(low)), None)
    if cyc and sweep:  # nur zusammen modelliert (Cycling allein zaehlt nicht)
        out["cycling"], out["cycle_sweep"] = cost_alternatives(cyc.group(1).upper()), int(sweep.group(1))
    return out


_SDS_LAND_RES = {
    "untap_legendary": re.compile(r"^(\{[wubrg]\}), \{t\}: untap target legendary permanent\.$"),
    "fear_legendary": re.compile(r"^(\{[wubrg]\}), \{t\}: target legendary creature gains fear until end of turn\.$"),
    "tower_sac_mana": re.compile(r"^\{t\}, sacrifice a creature: add ((?:\{[wubrg]\})+)\.$"),
    "filter_any": re.compile(r"^\{1\}, \{t\}: add one mana of any color\.$"),
    "hand_land": re.compile(r"^(\{\d+\}): put this card from your hand onto the battlefield\.$"),
    "etb_phase_out": re.compile(r"^when this land enters, up to one target creature phases out\.$"),
}


def sds_land_traits(card):
    """SDS-Laender (Minamo, Shizo, Phyrexian Tower, Talon Gates) als dict mit den Card-Feldern. Liefert ein Land frei
    nur {C} (Tower, Gates), steht nur {C} in land_colors: Farbe gibt es nur ueber Opfern bzw. den Filter."""
    out, res = {}, _SDS_LAND_RES
    lines = [low for _raw, low in _clean_lines(card)]
    for low in lines:
        for key in ("untap_legendary", "fear_legendary", "hand_land"):
            m = res[key].match(low)
            if m:
                out[key] = cost_alternatives(m.group(1).upper())
        m = res["tower_sac_mana"].match(low)
        if m:
            out["tower_sac_mana"] = tuple((c.upper(),) for c in re.findall(r"\{([wubrg])\}", m.group(1)))
        for key in ("filter_any", "etb_phase_out"):
            if res[key].match(low):
                out[key] = True
    if (out.get("tower_sac_mana") or out.get("filter_any")) and "{t}: add {c}." in lines:
        out["land_colors"] = ("C",)
    return out


def foundation_traits(card, type_line):
    """Grundlagen fuer kommende Sets: bedingte Statik, Schluesselwoerter mit Marke, Marken zu Kampfbeginn,
    Angriffs-Ausloeser, Ausruestung beim Betreten und als Token, Ausloeser beim Wirken (als dict mit den Card-Feldern)."""
    out, cond, casts = {}, [], []
    res = _F_RES
    station_kw, tiers, all_tiers = False, [], []
    for raw, low in _clean_lines(card):
        if low == "station":
            station_kw = True
        m = res["station_tier"].match(low)
        if m:  # 722.2a/b: "{N+} | Faehigkeiten"
            all_tiers.append(int(m.group(1)))
            team = res["station_team"].match(m.group(2))
            if _kw_only(m.group(2)):
                tiers.append((int(m.group(1)), _kw_only(m.group(2)), None))
            elif team:
                tiers.append((int(m.group(1)), (), (int(team.group(2)), int(team.group(3)),
                                                    "others" if team.group(1) else "all")))
            elif re.match(r"^artifact creatures you control have ([a-z ,]+?)\.$", m.group(2)) and _kw_words(
                    m.group(2)[len("artifact creatures you control have "):-1]):  # Borg Cube
                tiers.append((int(m.group(1)), (), (0, 0, "artifact",
                                                    _kw_words(m.group(2)[len("artifact creatures you control have "):-1]))))
        m = re.match(r"^artifact creatures you control have ([a-z ,]+?)\.$", low)
        if m and _kw_words(m.group(1)) and _kw_words(m.group(1)) != ("vigilance",):  # artifact_vigilance
            cond.append((("always",), "artifact", 0, 0, _kw_words(m.group(1))))
        m = re.match(r"^(other creatures|creatures|artifact creatures) you control get \+(\d+)/\+(\d+)\.$", low)
        if m:  # Anthem (613.4c): immer an; "artifact" nur fuer Artefaktkreaturen (auch die Quelle)
            cond.append((("always",), {"other creatures": "others", "creatures": "team"}.get(m.group(1), "artifact"),
                         int(m.group(2)), int(m.group(3)), ()))
        named = re.search(r"named ([A-Z][^.]*?) (?:into|onto)", raw)  # Name mit Gross-/Kleinschreibung
        for key in ("gy_conjure", "hand_pick_gift", "etb_conjure"):
            if res[key].match(low) and named:
                out[key] = named.group(1)
                if key == "hand_pick_gift":
                    out["hand_pick"] = "nonland"
        for key in ("lib_creature_minus", "red_plus_one", "noncombat_seek", "verse"):
            if res[key].match(low):
                out[key] = True
        m = res["debuff_perpetual"].match(low)
        if m:
            out["debuff"], out["debuff_perpetual"] = int(m.group(1)), True
        m = res["lifegain_perpetual"].match(low)
        if m and m.group(1) == m.group(2):
            out["lifegain_perpetual"] = int(m.group(1))
        m = res["next_pw_discount"].match(low)
        if m:
            out["next_pw_discount"] = int(m.group(1))
        m = res["opp_etb_life"].match(low)
        if m:
            out["opp_etb_life"] = int(m.group(1))
        m = res["cond_another"].match(low)
        if m and _kw_only(m.group(1)):
            cond.append((("another", m.group(2)), "self", 0, 0, _kw_only(m.group(1))))
        m = res["cond_another_pump"].match(low)
        if m and (not m.group(5) or _kw_only(m.group(5))):
            cond.append((("another", m.group(1)), "self", int(m.group(3)), int(m.group(4)),
                         _kw_only(m.group(5)) if m.group(5) else ()))
        m = res["cond_gained"].match(low)
        if m and (not m.group(4) or _kw_only(m.group(4))):
            cond.append((("gained",), "team" if m.group(1) == "creatures you control" else "self", int(m.group(2)),
                         int(m.group(3)), _kw_only(m.group(4)) if m.group(4) else ()))
        m = res["cond_gy"].match(low)
        if m:
            cond.append((("gy_creatures", _count(m.group(1))), "self", int(m.group(2)), int(m.group(3)), ()))
        m = res["counter_kw"].match(low)
        if m and _kw_only(m.group(1)):
            out["counter_kw"] = _kw_only(m.group(1))
        m = res["combat_counter"].match(low)
        if m and (not m.group(2) or _kw_only(m.group(2))):
            out["combat_counter"] = (_count(m.group(1)), _kw_only(m.group(2)) if m.group(2) else ())
        m = res["attack_self"].match(low)
        if m:
            kws = m.group(4) or m.group(5)
            if not kws or _kw_only(kws):
                out["attack_self"] = (int(m.group(2) or 0), int(m.group(3) or 0), _kw_only(kws) if kws else (),
                                      bool(m.group(1)))
        m = res["alone_kw"].match(low)
        if m and _kw_only(m.group(1)):
            out["alone_kw"] = _kw_only(m.group(1))
        m = res["attack_target"].match(low)
        if m:
            kws = m.group(3) or m.group(4)
            if not kws or _kw_only(kws):
                out["attack_target"] = (int(m.group(1) or 0), int(m.group(2) or 0), _kw_only(kws) if kws else ())
        m = res["equipped_attack_kw"].match(low)
        if m and _kw_only(m.group(1)):
            out["equipped_attack_kw"] = _kw_only(m.group(1))
        if "Equipment" in type_line:
            m = res["equip_etb"].match(low)
            if m and (not m.group(3) or _kw_only(m.group(3))):
                out["equip_etb"] = (_kw_only(m.group(3)) if m.group(3) else (),
                                    m.group(2) == "untap that creature",
                                    "" if m.group(1) == "creature" else m.group(1))
            m = res["equip_etb_token"].match(low)
            tokens = _tokens_in(m.group(1) + ".") if m else []
            if len(tokens) == 1 and tokens[0][0] == 1:  # "create a 2/2 ... token, then attach this Equipment to it"
                out["equip_etb"] = ((), False, "token")
                out["equip_carrier"] = tokens[0][1]
        m = res["equip_token"].match(low)
        if m:
            token = token_card(m.group(1).title())._replace(
                equip=(cost_alternatives(m.group(4).upper()), int(m.group(2)), int(m.group(3)), False))
            attach = "target" if m.group(5) and m.group(5).startswith("when") else "self" if m.group(5) else ""
            out["equip_token"] = (token, attach)
        m = res["crew"].match(low)
        if m and "Vehicle" in type_line:  # 702.122: wird mit Crew bis Rundenende zur Kreatur
            face = (card.get("card_faces") or [card])[0]
            pw, tg = str(face.get("power", card.get("power")) or "0"), str(face.get("toughness", card.get("toughness"))
                                                                          or "0")
            out["vehicle"] = (int(m.group(1)), int(pw) if pw.isdigit() else 0, int(tg) if tg.isdigit() else 0,
                              combat_keywords(card))
        m = res["attack_tap"].match(low)
        if m:
            out["equip_attack_tap" if m.group(1) == "equipped creature" else "attack_tap"] = True
        m = res["cast"].match(low)
        if m and not any(rx.match(low) for rx in (_PACKAGE_S_RES["cast_counter"], _PACKAGE_S_RES["cast_team_pump"],
                                                  _CAST_TOKEN_RE)):  # schon eigene Felder (Paket S, Vraska)
            trig = _cast_trigger(m.group(2))
            if trig:
                kind = _CAST_FILTER.get(m.group(1)) or "type:" + m.group(1).split()[1]  # "a Villain spell"
                casts.append((kind,) + trig)
        m = re.match(r"^beam me up ((?:\{[^}]+\})+)$", low)
        if m and ("Sorcery" in type_line or "Instant" in type_line):  # TRK, wie Flashback mit Zusatzkosten
            out["beam"] = cost_alternatives(m.group(1).upper())
        if low.startswith("during your main phase, each card in your graveyard has beam me up. the beam me up cost is "
                          "equal to that spell's mana cost."):
            out["scotty"] = True
        m = res["dilemma"].match(low)
        if m:  # TRK: "Whenever you face a dilemma" - beim Waehlen der Modi eines Zaubers oder einer Faehigkeit
            atoms = _cast_atoms(m.group(1))
            if atoms:
                out["dilemma_trig"] = atoms
    if station_kw or tiers:
        face = (card.get("card_faces") or [card])[0]
        pw, tg = (str(face.get(k, card.get(k)) or "") for k in ("power", "toughness"))
        has_pt = pw.isdigit() and tg.isdigit()
        out["station"] = (max(all_tiers) if has_pt and all_tiers and station_kw else 0,
                          int(pw) if has_pt else 0, int(tg) if has_pt else 0, tuple(tiers))
    if cond:
        out["cond_static"] = tuple(cond)
    if casts:
        out["cast_trig"] = tuple(casts)
    return out


_SNW_PREFIX = "strange new worlds — "
_SNW_WHERE = r", where x is the number of differently named lands you control"
_SNW_ABILITY_RE = re.compile(r"^((?:\{[^}]+\})+)(, \{t\}|, sacrifice this enchantment)?: (.+?)\. this ability costs \{x\} "
                             r"less to activate" + _SNW_WHERE + r"\.( activate only once each turn\.)?$")
_SNW_RES = (
    (re.compile(r"^~'s power is equal to the number of differently named lands you control\.$"),
     lambda m: ("pt", 1, 0)),
    (re.compile(r"^~'s power and toughness are each equal to the number of differently named lands you control\.$"),
     lambda m: ("pt", 1, 1)),
    (re.compile(r"^when (?:~|this creature) enters, create x (.+?) creature tokens" + _SNW_WHERE + r"\.$"),
     lambda m: ("etb_tokens", _tokens_in(f"create a {m.group(1)} creature token.")[0][1])),
    (re.compile(r"^when (?:~|this creature) enters, you gain life equal to the number of differently named lands you "
                r"control\.$"), lambda m: ("etb_life",)),
    (re.compile(r"^draw x cards" + _SNW_WHERE + r"\. you have no maximum hand size until your next turn\.$"),
     lambda m: ("draw",)),
    (re.compile(r"^this spell costs \{x\} less to cast" + _SNW_WHERE + r"\.$"), lambda m: ("discount",)),
    (re.compile(r"^all creatures get [-−]x/[-−]x until end of turn" + _SNW_WHERE + r"\. if x is (\d+) or more, "
                r"(create .+ tokens?(?: with [a-z ,]+)?)\.$"),
     lambda m: ("sweep", int(m.group(1)), tuple(_tokens_in(m.group(2) + ".")))),
    (re.compile(r"^whenever (?:~|this creature) attacks, creatures you control get \+x/\+0 until end of turn"
                + _SNW_WHERE + r"\.$"), lambda m: ("attack_team",)),
    (re.compile(r"^when (?:~|~ [a-z]+|[a-z]+ ~) enters, each opponent exiles the top x cards of their library"
                + _SNW_WHERE + r"\. for each opponent, choose a land card that player owns exiled this way\. you may "
                r"play the chosen cards for as long as they remain exiled\.$"), lambda m: ("chekov",)),
    (re.compile(r"^reveal the top x cards of your library" + _SNW_WHERE + r"\. put all permanent cards revealed this "
                r"way onto the battlefield tapped and the rest on the bottom of your library in a random order\.$"),
     lambda m: ("branching",)),
)
_WARP_RES = (  # Warp Speed (TRK), kein Strange new worlds
    (re.compile(r"^lands you control enter untapped\.$"), lambda m: ("lands_untapped",)),
    (re.compile(r"^when this enchantment enters, search your library for a basic land card or planet card, reveal "
                r"it, put it into your hand, then shuffle\.$"), lambda m: ("etb_basic",)),
)


def snw_traits(card):
    """TRK Strange new worlds: X ist die Zahl der verschieden benannten Laender, die wir kontrollieren (im Kampfmodell
    beim Wirken bzw. laufend gezaehlt). ("pt", P, T): Stärke/Widerstand = X; ("etb_tokens", Token)/("etb_life",):
    beim Betreten X Token bzw. X Leben; ("draw",): X Karten, kein Handlimit bis zum naechsten Zug; ("discount",):
    kostet {X} weniger; ("sweep", ab, Token): alle Kreaturen -X/-X, ab X >= ab die Token; ("attack_team",): beim
    Angriff eigene Kreaturen +X/+0; ("ability_discount", einmal je Zug): Faehigkeit kostet {X} weniger;
    ("tap_ability", Kosten): "Tap target creature"; ("sac_draw", Kosten, N): opfern und N ziehen. Dazu Warp Speed:
    ("lands_untapped",), ("etb_basic",)."""
    if card.get("card_faces"):
        return ()
    out = []
    for _raw, low in _clean_lines(card):
        for rx, build in _WARP_RES:
            m = rx.match(low)
            if m:
                out.append(build(m))
        if not low.startswith(_SNW_PREFIX):
            continue
        low = low[len(_SNW_PREFIX):]
        m = _SNW_ABILITY_RE.match(low)
        if m:
            costs = cost_alternatives(m.group(1).upper())
            if m.group(2) == ", {t}" and m.group(3) == "tap target creature":
                out.append(("tap_ability", costs))
            elif m.group(2) == ", sacrifice this enchantment" and re.fullmatch(rf"draw {_N} cards?", m.group(3)):
                out.append(("sac_draw", costs, _count(m.group(3).split()[1])))
            elif not m.group(2):
                out.append(("ability_discount", bool(m.group(4))))
            continue
        for rx, build in _SNW_RES:
            m = rx.match(low)
            if m:
                out.append(build(m))
                break
    return tuple(out)


def snw_stripped(card):
    """Die Karte ohne die Zeilen, die snw_traits abbildet; bei Faehigkeiten mit Kostensenkung bleibt die Faehigkeit
    selbst stehen (Astute Terraformer), damit parse_abilities sie liest."""
    keep = []
    for raw in (card.get("oracle_text") or "").split("\n"):
        low = raw.lower()
        if low.startswith(_SNW_PREFIX):
            m = re.match(r"^((?:\{[^}]+\})+: .+?\.) this ability costs \{x\} less", low[len(_SNW_PREFIX):])
            if m:
                keep.append(raw[len(_SNW_PREFIX):len(_SNW_PREFIX) + len(m.group(1))])
            continue
        if any(rx.match(re.sub(r"\([^)]*\)", "", low).strip()) for rx, _b in _WARP_RES):
            continue
        keep.append(raw)
    return dict(card, oracle_text="\n".join(keep))


_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6}
_CHAPTER_RE = re.compile(r"^((?:I|II|III|IV|V|VI)(?:, (?:I|II|III|IV|V|VI))*) — (.+)$")
_CITY_HUMAN = token_card("Human", True, 0, 1, False, types=("Human",))._replace(phase_lock=True,
                                                                               cant_block=True)
# The City on the Edge of Forever: "Permanents can't phase in"; blockt nie (sonst phast alles wieder ein, selbst gesetzt)
_CHAPTER_RES = (  # Kapitel, die der Zauber-Parser nicht liest (TRK)
    (r"investigate\.", lambda m: (("clue", 1),)),
    (r"each opponent sacrifices a nontoken (creature|permanent) of their choice\.", lambda m: (("edict", m.group(1)),)),
    (r"you may exile a card from your hand\. if you do, draw a card\.", lambda m: (("exile_draw",),)),
    (r"draw two cards, then exile a card from your hand\.", lambda m: (("draw", 2), ("exile_hand",))),
    (r"if all cards exiled with this saga share a card type, you gain (\d+) life\.",
     lambda m: (("share_life", int(m.group(1))),)),
    (r"each player draws a card\. this saga deals (\d+) damage to each player\.",
     lambda m: (("each_draw", 1), ("each_damage", int(m.group(1))))),
    (r"you draw two cards and each player loses (\d+) life\.", lambda m: (("draw", 2), ("each_lose", int(m.group(1))))),
    (r"sacrifice a creature token\. if you do, you gain (\d+) life\.", lambda m: (("sac_token_life", int(m.group(1))),)),
    (r"return target green or white creature card from your graveyard to the battlefield\.",
     lambda m: (("reanimate_colors", ("G", "W")),)),
    (r"you gain life equal to the greatest power among creatures you control\. create a treasure token\.",
     lambda m: (("power_life",), ("treasure", 1))),
    (r"draw two cards, then discard two cards\.", lambda m: (("draw", 2), ("discard", 2))),
    (r"return up to one target artifact, instant, or sorcery card from your graveyard to your hand\.",
     lambda m: (("gy_to_hand", ("artifact", "instant", "sorcery")),)),
    (r"exile up to one target nontoken artifact or creature\.", lambda m: (("temp_exile",),)),
    (r"return the exiled card to the battlefield under its owner's control\. you gain (\d+) life\.",
     lambda m: (("return_exiled",), ("life", int(m.group(1))))),
    (r"whenever a creature you control enters this turn, put a \+1/\+1 counter on it and it gains haste until end "
     r"of turn\.", lambda m: (("naked_turn",),)),
    (r"sacrifice a land\.", lambda m: (("sac_land",),)),
    (r"you may sacrifice an artifact or creature\. if you do, (create .+ tokens?)\.",
     lambda m: (("sac_for_tokens", tuple(_tokens_in(m.group(1) + "."))),)),
    (r"all artifacts and creatures phase out\. create a 0/1 white human creature token with \"permanents can't phase "
     r"in\.\"", lambda m: (("phase_out", _CITY_HUMAN),)),
    (r"choose target creature\. whenever it deals combat damage to a player this turn, you draw that many cards\.",
     lambda m: (("inner_light",),)),
    (r"choose up to two target cards in graveyards\. the owners of those cards shuffle them into their libraries\.",
     lambda m: (("gy_shuffle", 2),)),
)
_STEAL_RE = re.compile(r"(.+? deals \d+ damage to target creature an opponent controls\.) at the beginning of the next "
                       r"combat this turn, gain control of that creature until end of turn\. untap it\. it gains haste "
                       r"until end of turn\.", re.I)  # The Wrath of Khan I


def saga_traits(card):
    """Saga (715): jedes Kapitel ("I, II — ...") wie ein Zauber gelesen bzw. mit eigenen Bausteinen (_CHAPTER_RES);
    nur Kapitel mit Wirkung. Letztes Kapitel aus "Sacrifice after N", sonst das hoechste."""
    type_line = card.get("type_line") or ""
    if "Saga" not in type_line or card.get("card_faces"):
        return ()
    text = card.get("oracle_text") or ""
    chapters, last = [], 0
    empty = card_info({"name": card["name"], "type_line": "Sorcery", "oracle_text": "", "layout": "normal"})[0]
    for line in text.split("\n"):
        m = _CHAPTER_RE.match(line.strip())
        if not m:
            continue
        nums = tuple(_ROMAN[n] for n in m.group(1).split(", "))
        last = max(last + 0, *nums)
        body = re.sub(r"\([^)]*\)", "", m.group(2)).strip()
        low = body.lower()
        atoms = next((build(mm) for rx, build in _CHAPTER_RES for mm in [re.fullmatch(rx, low)] if mm), None)
        if atoms is not None:
            chapters.append((nums, None, atoms))
            continue
        steal = _STEAL_RE.fullmatch(body)
        if steal:  # Schaden wie ein Zauber, dazu die Kontrollübernahme, wenn das Ziel ueberlebt
            body = steal.group(1)
        sub = card_info({"name": card["name"], "type_line": "Sorcery", "mana_cost": "", "cmc": 0, "colors": [],
                         "oracle_text": re.sub(r"\bthis saga\b", card["name"], body, flags=re.I), "keywords": [],
                         "layout": "normal"})[0]
        if any(getattr(sub, f) != getattr(empty, f) for f in sub._fields if f != "removal_points"):
            chapters.append((nums, sub, (("steal",),) if steal else ()))
    m = re.search(r"Sacrifice after ((?:I|II|III|IV|V|VI))\.", text)
    return ((_ROMAN[m.group(1)] if m else last), tuple(chapters)) if chapters else ()


NEW_PLANET = Card(True, 0, (), ANY_COLOR, False, False, 0, 0, name="New Planet", land_types=("planet",),
                  is_token=True)  # TRK: getappt, "{T}: Add one mana of any color."
_PLANET = r"create a tapped planet land token named new planet with \"\{t\}: add one mana of any color\.\""
_BASIC_SEARCH = (r"search your library for an? basic (land|plains|island|swamp|mountain|forest) card( or planet card)?, "
                 r"put (?:it|that card) onto the battlefield tapped, then shuffle\.?$")
_FED_WHERE = r", where x is the number of creature types among non-borg creatures you control"
_TRK_RES = {
    "etb_life_land": re.compile(r"^when this land enters, you gain (\d+) life\.?$"),
    "gy_top": re.compile(r"^(?:when this [a-z]+ enters, )?put target creature card from your graveyard on top of your "
                         r"library\.?$"),
    "etb_target_kw": re.compile(r"^when this enchantment enters, target creature (?:gets \+\d+/\+\d+ and )?gains "
                                r"([a-z ,]+?) until end of turn\.?$"),
    "food": re.compile(r"^when (?:~|this [a-z]+) enters, create (a|one|two) food tokens?\.?$"),
    "cant_block": re.compile(r"^(?:~|this creature) can't block\.?$"),
    "cant_attack_alone": re.compile(r"^(?:~|this creature) can't attack alone\.?$"),
    "evade_power": re.compile(r"^(?:~|this creature) can't be blocked by creatures with power (\d+) or less\.?$"),
    "evade_artifact": re.compile(r"^(?:~|this creature) can't be blocked by artifact creatures\.?$"),
    "saru": re.compile(r"^when ~ enters, another target creature you control gains (hexproof) until end of turn\.?$"),
    "protect": re.compile(r"^target (?:artifact or )?creature you control gains ([a-z ,]+?) until end of turn\.(?: if "
                          r"it's a creature, put (a|one|two) \+1/\+1 counters? on it\.)?$"),
    "aura_etb_kw": re.compile(r"^when this aura enters, enchanted creature gains ([a-z ]+?) until end of turn\.?$"),
    "attack_choose": re.compile(r"^whenever (?:~|this creature) attacks, choose one —$"),
    "discount_attacked": re.compile(r"^this spell costs \{(\d+)\} less to cast if (?:a creature is attacking you|it "
                                    r"targets an attacking creature)\.?$"),
    "death_bolt": re.compile(r"^when (?:~|this creature) dies?, (?:it|~|they) deals? (\d+) damage to any target\.?$"),
    "death_tokens": re.compile(r"^when (?:~|this creature) dies?, (create .+ tokens?(?: with [a-z ,]+)?)\.$"),
    "planet_etb": re.compile(r"^when (?:~|this [a-z]+) enters?, " + _PLANET + r"$"),
    "planet_attack": re.compile(r"^whenever you attack, " + _PLANET + r"$"),
    "planet_ability": re.compile(r"^((?:\{[^}]+\})+): " + _PLANET + r" activate only as a sorcery\.$"),
    "land_sac": re.compile(r"^((?:\{[^}]+\})+), \{t\}, sacrifice this land: (.+?)(?: " + _PLANET + r")?$"),
    "mill_take": re.compile(r"^mill (two|three|four|five|\d+) cards\. you may put an? (permanent) card from among them "
                            r"into your hand\.$"),
    "opp_loss": re.compile(r"(?:^|\. )each opponent loses (\d+) life\b"),
    "basic_spell": re.compile(r"^" + _BASIC_SEARCH),
    "basic_etb": re.compile(r"^when (?:~|this [a-z]+) enters, (?:you may )?" + _BASIC_SEARCH),
    "attack_power": re.compile(r"^whenever you attack while creatures you control have total power (\d+) or "
                               r"greater, (.+)$"),
    "combat_pump_power": re.compile(r"^at the beginning of combat on your turn, target creature you control gets "
                                    r"\+(\d+)/\+0 until end of turn\. then that creature gains ([a-z ]+?) until end "
                                    r"of turn if creatures you control have total power (\d+) or greater\.$"),
    "end_assimilate": re.compile(r"^at the beginning of your end step, assimilate target creature card from a "
                                 r"graveyard\.$"),
    "artifact_count_power": re.compile(r"^(?:~|this creature)'s power is equal to the number of artifact creatures you "
                                       r"control\.$"),
    "artifact_hit_draw": re.compile(r"^artifact creatures you control have \"whenever this creature deals combat damage "
                                    r"to a player, you may pay 1 life\. if you do, draw a card\.\"$"),
    "artifact_hit_token": re.compile(r"^artifact creatures you control have \"whenever this creature deals combat damage "
                                     r"to a player, you may pay ((?:\{[^}]+\})+)\. if you do, (create .+ token)\.\"$"),
    "artifact_kw_ability": re.compile(r"^((?:\{[^}]+\})+): artifact creatures you control gain ([a-z ,]+?) until end "
                                      r"of turn\.$"),
    "tap3_draw": re.compile(r"^tap three untapped artifact creatures you control: you draw a card and lose 1 life\.$"),
    "cube": re.compile(r"^whenever this spacecraft enters or attacks, assimilate a creature card exiled with it\. if you "
                       r"can't, exile up to one target creature\.$"),
    "death_ally_counter": re.compile(r"^whenever (?:~|this creature) or another creature you control dies, put (a|one|"
                                     r"two) \+1/\+1 counters? on target creature you control\.$"),
    "death_watch_counter": re.compile(r"^whenever another creature dies, put (a|one|two) \+1/\+1 counters? on (?:~|this "
                                      r"creature)\.( this ability triggers only once each turn\.)?$"),
    "death_watch_treasure": re.compile(r"^whenever another creature dies, create a treasure token\. this ability "
                                       r"triggers only once each turn\.$"),
    "treasure_pump": re.compile(r"^(?:~|this creature) gets \+1/\+1 for each treasure you control\.$"),
    "death_charge": re.compile(r"^whenever a creature dies, if (?:~|this spacecraft) isn't a creature, put a charge "
                               r"counter on it\.$"),
    "gy_leave": re.compile(r"^whenever (?:one or more cards leave|a card leaves) your graveyard, (.+?)\.( this ability "
                           r"triggers only once each turn\.)?$"),
    "upkeep_surveil": re.compile(r"^at the beginning of your upkeep, surveil (\d+)\.$"),
    "gy_cast": re.compile(r"^you may cast this card from your graveyard\. if you do, it enters with a finality counter "
                          r"on it\.$"),
    "overflow_cast": re.compile(r"^once during each of your turns, you may cast an artifact creature spell from your "
                                r"graveyard\. if you cast a spell this way, that artifact creature enters with a finality "
                                r"counter on it\.$"),
    "reliant": re.compile(r"^whenever (?:~|[a-z.' ]+) enters or deals combat damage to a player, return target creature "
                          r"card with mana value (\d+) or less from your graveyard to the battlefield with a finality "
                          r"counter on it\.$"),
    "gy_draw_loss": re.compile(r"^((?:\{[^}]+\})+), exile this card from your graveyard: you draw a card and lose (\d+) "
                               r"life\.$"),
    "gy_token_sorcery": re.compile(r"^((?:\{[^}]+\})+), exile this card from your graveyard: (create [^.]+ tokens?)\. "
                                   r"activate only as a sorcery\.$"),
    "gy_bottom_life": re.compile(r"^((?:\{[^}]+\})+), put this card from your graveyard on the bottom of your library: "
                                 r"you gain (\d+) life\.$"),
    "gy_bottom_ability": re.compile(r"^((?:\{[^}]+\})+), \{t\}: put target card from your graveyard on the bottom of "
                                    r"your library\.$"),
    "etb_surveil": re.compile(r"^when ~ enters, surveil (\d+)\.$"),
    "combat_exile_counter": re.compile(r"^at the beginning of combat on your turn, you may pay ((?:\{[^}]+\})+) and "
                                       r"exile a card from your graveyard\. when you do, put a \+1/\+1 counter on target "
                                       r"creature\.$"),
    "etb_mill_land": re.compile(r"^when (?:~|this creature) enters, mill (two|three|four|\d+) cards\. then return a land "
                                r"card from your graveyard to your hand\. if you can't, create a treasure token\.$"),
    "etb_tap_opp": re.compile(r"^when (?:~|this [a-z]+) enters, tap target creature an opponent controls( and put a "
                              r"stun counter on it)?\.$"),
    "became_tapped": re.compile(r"^(?:[a-z ]+ — )?whenever (?:~|this creature) becomes tapped, (.+)$"),
    "jett_dilemma": re.compile(r"^whenever you face a dilemma, put a \+1/1 counter on ~\.$"),
    "spacecraft_hexproof": re.compile(r"^during your turn, spacecraft you control have hexproof\.$"),
    "untap_target": re.compile(r"^((?:\{[^}]+\})+): untap target creature\. activate only as a sorcery and only once "
                               r"each turn\.$"),
    "untap_another": re.compile(r"^\{t\}: untap another target permanent\.$"),
    "tap_ping": re.compile(r"^\{t\}: (?:~|this creature) deals (\d+) damage to each opponent\.$"),
    "cast_untap": re.compile(r"^whenever you cast a noncreature spell, untap (?:~|this creature)\.$"),
    "marooned": re.compile(r"^when this aura enters, you may pay \{(\d+)\}\. if you do, tap enchanted permanent\.$"),
    "artifact_shroud": re.compile(r"^(?:~|this creature) can't be the target of abilities from artifact sources your "
                                  r"opponents control\.$"),
    "target_token": re.compile(r"^whenever a creature you control becomes the target of a spell or ability an opponent "
                               r"controls, create a tapped (.+ token)\.$"),
    "fed_saavik": re.compile(r"^federation — when ~ enters, (?:she|he|it) deals x damage to target attacking or "
                             r"blocking creature an opponent controls" + _FED_WHERE + r"\.$"),
    "fed_dig": re.compile(r"^federation — when ~ enters, look at the top x cards of your library" + _FED_WHERE + r"\. "
                          r"put one of them into your hand and the rest on the bottom of your library in a random "
                          r"order\.$"),
    "fed_pump": re.compile(r"^federation — ((?:\{[^}]+\})+), \{t\}: target creature you control gets \+x/\+x until end "
                           r"of turn" + _FED_WHERE + r"\. activate only as a sorcery\.$"),
    "fed_draw": re.compile(r"^federation — at the beginning of combat on your turn, draw a card for every five creature "
                           r"types among non-borg creatures you control\. if you draw three or more cards this way, put "
                           r"two \+1/\+1 counters on each creature you control\.$"),
    "fed_copy": re.compile(r"^federation — exile target instant or sorcery card from your graveyard\. copy that card x "
                           r"times" + _FED_WHERE + r"\. you may cast the copies without paying their mana costs\. exile "
                           r"~\.$"),
    "etb_named_token": re.compile(r"^when (?:[a-z]+ )?~(?: [a-z]+)? enters, "
                                  r"(create [a-z]+, a (?:legendary )?\d+/\d+ .+ token\.)$"),
    "top_dig": re.compile(r"^(?:when (?:~|this [a-z]+) enters, )?look at the top (two|three|four|five|six|seven) cards "
                          r"of your library\. (?:you may reveal (an artifact card|a plains card or nonland permanent "
                          r"card with mana value 3 or less|a noncreature, nonland card) from among them and put it into "
                          r"your hand\. put the rest on the bottom(?: of your library)? in (?:a random|any) order|put one "
                          r"of them into your hand and the other into your graveyard)\.$"),
    "reveal_until_lands": re.compile(r"^when (?:~|this [a-z]+) enters, reveal cards from the top of your library until "
                                     r"you reveal two land cards\. put those land cards onto the battlefield tapped and "
                                     r"the rest on the bottom of your library in a random order\.$"),
    "reveal_top_land": re.compile(r"^when (?:~|this [a-z]+) enters, (?:reveal|look at) the top (five|four|three) "
                                  r"cards of your library\. put a land card from among them onto the battlefield tapped "
                                  r"and the rest into your graveyard\.$"),
    "tutor": re.compile(r"^(?:when (?:~|this [a-z]+) enters, )?(?:you may )?search your library for an? ([a-z, ]+?) "
                        r"card, reveal it, put it into your hand, then shuffle\.$"),
    "impulse_top": re.compile(r"^(?:when (?:~|this [a-z]+) enters, )?exile the top (card|two cards) of your library\. "
                              r"until the end of your next turn, you may play (?:that card|those cards)\.$"),
    "sac_draw": re.compile(r"^(when ~ enters|whenever (?:~|this creature) attacks), you may sacrifice another creature "
                           r"or artifact\. if you do, draw (a card|two cards)\.$"),
    "draw_double": re.compile(r"^if you would draw a card, draw two cards instead\.$"),
    "draw_counter": re.compile(r"^whenever you draw a card, put a \+1/\+1 counter on ~\.$"),
    "counter_hit_draw": re.compile(r"^whenever a creature you control with a counter on it deals combat damage to a "
                                   r"player, draw a card\.$"),
    "equip_attack_surveil": re.compile(r"^whenever equipped creature attacks, surveil (\d+)\.$"),
    "main1_loot": re.compile(r"^at the beginning of your first main phase, draw a card\. then discard a card unless you "
                             r"control (five|four|six|seven) or more differently named lands\.$"),
    "double_life_draw": re.compile(r"^double your life total\. draw cards equal to the number of cards in your hand\. "
                                   r"you have no maximum hand size until your next turn\.$"),
    "enchant_cast_draw": re.compile(r"^whenever you cast an enchantment spell, draw a card\. if it's a saga spell, ~ "
                                    r"deals 2 damage to each opponent\.$"),
    "landfall_mana": re.compile(r"^landfall — whenever a land you control enters, add \{([wubrg])\} or "
                                r"\{([wubrg])\}\.$"),
    "sac_land_draw": re.compile(r"^((?:\{[^}]+\})+), sacrifice a land: draw a card\.$"),
    "kicker": re.compile(r"^kicker ((?:\{[^}]+\})+)$"),
    "kicker_sac": re.compile(r"^kicker—sacrifice an artifact or creature\.$"),
    "counter_mv_kicked": re.compile(r"^counter target spell with mana value (\d+) or less\. if this spell was "
                                   r"kicked, instead counter target spell\.$"),
    "officer_tutor": re.compile(r"^tap (seven|\d+) untapped officers you control: search your library for a "
                               r"spacecraft card, put it onto the battlefield with (seven|\d+) charge counters on "
                               r"it, then shuffle\.$"),
    "tap2_counter": re.compile(r"^tap two untapped artifacts and/or creatures you control: put a \+1/\+1 counter "
                              r"on ~\. activate only as a sorcery\.$"),
    "kira_attack": re.compile(r"^if a creature you control would enter while you control an attacking creature, "
                             r"instead it enters tapped and attacking\.$"),
    "kira_pump": re.compile(r"^whenever another creature you control enters, it gets \+(\d+)/\+\1 until end of "
                           r"turn\.$"),
    "nog_scout": re.compile(r'^\{1\}: if ~ is a rogue, he becomes a ferengi scout with base power and toughness '
                           r'3/4 and gains "whenever ~ becomes tapped, surveil 2\."$'),
    "nog_officer": re.compile(r'^\{3\}: if ~ is a scout, he becomes a ferengi officer and gains "you may play '
                             r'lands from your graveyard" and "you may play an additional land on each of your '
                             r'turns\."$'),
    "doctor": re.compile(r"^(?:put a \+1/\+1 counter on target creature you control\. )?untap it\. until end of "
                        r"turn, it gets \+1/\+1 and becomes a doctor\.$"),
    "lf_self_counter": re.compile(r"^landfall — whenever a land you control enters, put (a|one|two|\d+) \+1/\+1 "
                                 r"counters? on (?:~|this creature)\.$"),
    "lf_target_counter": re.compile(r"^landfall — whenever a land you control enters, put (a|one|two|\d+) "
                                   r"\+1/\+1 counters? on target creature(?: you control)?\.$"),
    "lf_burnham": re.compile(r"^landfall — whenever a land you control enters, (?:~|(?:captain|~) burnham) deals (\d+) "
                            r"damage to each opponent\. if this is the second time this ability has resolved this "
                            r"turn, put a \+1/\+1 counter on (?:~|(?:captain|~) burnham)\.$"),
    "ally_enter_counter": re.compile(r"^other creatures you control enter with an additional \+1/\+1 counter on "
                                    r"them\.$"),
    "officer_token_power": re.compile(r"^(?:~|this creature) gets \+1/\+0 for each officer token you control\.$"),
    "distribute_two": re.compile(r"^distribute two \+1/\+1 counters among one or two target creatures\.$"),
    "etb_mana": re.compile(r"^when (?:~|this creature) enters, add two mana of any one color\.$"),
    "sac_klingon": re.compile(r"^((?:\{[^}]+\})+), sacrifice a creature: put a \+1/\+1 counter on each klingon "
                             r"you control\.$"),
    "main1_counter_mana": re.compile(r"^at the beginning of your first main phase, put a \+1/\+1 counter on "
                                    r"(?:~|jadzia dax), then add an amount of \{g\} equal to the number of counters "
                                    r"on her\.$"),
    "channel_counter": re.compile(r"^transfer symbiont — ((?:\{[^}]+\})+), discard this card: put (two|\d+) "
                                 r"\+1/\+1 counters on target creature\.$"),
    "creature_enter_life": re.compile(r"^whenever a creature you control enters, you gain (\d+) life\.$"),
    "sickbay_counters": re.compile(r"^at the beginning of combat on your turn, put x \+1/\+1 counters on target "
                                  r"creature you control, where x is one plus the amount of life you gained this "
                                  r"turn\.$"),
    "lead_pump": re.compile(r"^((?:\{[^}]+\})+), \{t\}: another target creature gets \+x/\+x until end of turn, "
                           r"where x is (?:~|picard)'s power\. activate only as a sorcery\.$"),
    "tea": re.compile(r"^((?:\{[^}]+\})+), \{t\}, sacrifice this artifact: choose one —$"),
    "khan_face": re.compile(r"^when ~ enters, (?:he|she|it|~) deals (\d+) damage to each opponent and each creature "
                           r"your opponents control\.$"),
    "crystal": re.compile(r"^when (?:~|this creature) enters, if you cast it, destroy all nonartifact creatures\.$"),
    "end_discard": re.compile(r"^at the beginning of your end step, target opponent discards (two|\d+) cards\.$"),
    "death_draw": re.compile(r"(?:^|\. )when that creature dies this turn, you draw a card\.$"),
    "treasure_ability": re.compile(r"^((?:\{[^}]+\})+), \{t\}: create a treasure token\.$"),
    "quark": re.compile(r"^(?:you can't sacrifice treasure tokens|at the beginning of each upkeep, create a treasure "
                       r"token)\.$"),
    "team_mana": re.compile(r'^creatures you control have "\{t\}: add ((?:\{[wubrg]\})+)\."$'),
    "dukat": re.compile(r"^at the beginning of each end step, each opponent loses life equal to the life that "
                       r"player lost this turn\. you gain life equal to the life lost this way\.$"),
    "station_combat_token": re.compile(r"^(\d+)\+ \| at the beginning of combat on your turn, (create .+? token) "
                                      r"with haste\. sacrifice it at the beginning of the next end step\.$"),
    "combat_token": re.compile(r"^at the beginning of combat on your turn, (create .+? token) with haste\. "
                              r"sacrifice it at the beginning of the next end step\.$"),
    "sac_surveil": re.compile(r"^((?:\{[^}]+\})+), sacrifice another creature or artifact: surveil (\d+)\.$"),
    "kirk_modes": re.compile(r"^whenever (?:~|(?:captain|~) kirk|captain ~) enters or attacks, choose one\. if you have no "
                            r"cards in hand, choose one or more instead\.$"),
    "discard_draw": re.compile(r"^discard a card, then draw a card\.$"),
    "kobayashi": re.compile(r"^at the beginning of your upkeep, choose one that hasn't been chosen —$"),
    "end_dilemma_tokens": re.compile(r"^at the beginning of your end step, (create a .+? token) for each dilemma "
                                    r"you've faced this turn\.$"),
    "sac_trample_draw": re.compile(r"^sacrifice another creature: ~ gains trample until end of turn\. if you "
                                  r"sacrificed a klingon this way, you draw a card and lose 1 life\.$"),
    "self_sac_destroy": re.compile(r"^((?:\{[^}]+\})+), sacrifice ~: destroy target artifact or enchantment\.$"),
    "dahar_sac": re.compile(r"^when (?:~|this creature) enters, you may sacrifice another nonland permanent\."
                           r"(?: when you do, .+)?$"),
    "targ_sac": re.compile(r"^at the beginning of your end step, if (?:~|this creature) attacked this turn, "
                          r"sacrifice a nonland permanent\.$"),
    "mccoy_save": re.compile(r"^if another creature you control with a \+1/\+1 counter on it would be destroyed, "
                            r"instead remove all \+1/\+1 counters from it and all damage already dealt to it is "
                            r"healed\.$"),
    "bones_return": re.compile(r"^when (?:~|this creature) enters, return target non-doctor permanent card from "
                              r"your graveyard to your hand\.$"),
    "bones_protect": re.compile(r"^when (?:~|this creature) enters, choose up to one other target creature\. when "
                               r"it dies this turn, return that card to the battlefield under its owner's control "
                               r"with a \+1/\+1 counter on it at the beginning of the next end step\.$"),
    "gy_hate": re.compile(r"^when (?:~|this creature) enters, exile up to one target card from a graveyard\. you "
                         r"gain (\d+) life\.$"),
    "etb_clue": re.compile(r"^when (?:~|this creature) enters, investigate\. you lose (\d+) life\.$"),
    "lorca_return": re.compile(r"^whenever you face a dilemma, you may pay ((?:\{[^}]+\})+)\. if you do, return "
                              r"this card from your graveyard to your hand\.$"),
    "needs_cost": re.compile(r"^as an additional cost to cast this spell, sacrifice a creature\.$"),
    "needs_effect": re.compile(r"^creatures you control gain hexproof and indestructible until end of turn\. you "
                              r"gain hexproof until end of turn\. prevent all damage that would be dealt to you this "
                              r"turn\."),
    "threshold_exile": re.compile(r"^threshold — at the beginning of each upkeep, if there are seven or more cards "
                                 r"in your graveyard, exile enchanted creature\.$"),
    "tell_me": re.compile(r"^when this enchantment enters, target opponent may have you draw a card\. if they "
                         r"don't, they lose (\d+) life and you surveil (\d+)\.$"),
    "dilemma_bounce_self": re.compile(r"^whenever you face a dilemma, you may return this enchantment to its "
                                     r"owner's hand\.$"),
    "cast_from_exile": re.compile(r"^you may cast this card from exile\.$"),
    "exile_removal": re.compile(r"\bexile (?:up to one )?target (?:[a-z ,-]*?)(?:creature|permanent)\b"),
    "enters_attacks_choose": re.compile(r"^whenever ~ enters or attacks, choose one —$"),
    "look_draw": re.compile(r"^look at target opponent's hand, then draw a card\.$"),
    "opp_minus_power": re.compile(r"^creatures your opponents control get -(\d+)/-0 until your next turn\.$"),
    "hand_exile_draw": re.compile(r"^when (?:~|this creature) enters, look at target opponent's hand\. you may "
                                 r"choose a nonland card from it\. if you do, that player exiles that card, then "
                                 r"draws a card\.$"),
    "hand_exile_tax": re.compile(r"^when (?:~|this creature) enters, look at target opponent's hand\. you may "
                                r"exile a nonland card from it\. for as long as that card remains exiled, its owner "
                                r"may play it\. a spell cast this way costs \{2\} more to cast\.$"),
    "kai_name": re.compile(r"^(?:as ~ enters, choose a nonland card name|whenever an opponent casts a spell with the "
                          r"chosen name or activates an ability of a source with the chosen name, that player loses "
                          r"3 life)\.$"),
    "uhura_number": re.compile(r"^(?:hailing frequencies — as ~ enters, choose a number between 0 and 10|open a "
                              r"channel — whenever an opponent casts a spell with mana value equal to the chosen "
                              r"number, you draw a card)\.$"),
    "bluff": re.compile(r"^choose target noncreature spell an opponent controls\. that player may exile it\. if "
                       r"they don't, you may cast a noncreature spell from your hand without paying its mana "
                       r"cost\.$"),
    "caretaker": re.compile(r"^at the beginning of each end step, if you faced a dilemma this turn, target opponent "
                           r"exiles cards from the top of their library until they exile a nonland card\. you may "
                           r"cast that card without paying its mana cost\.$"),
    "threaten": re.compile(r"^when ~ enters, for each opponent, gain control of up to one target creature that "
                          r"player controls with mana value (\d+) or less until end of turn\. untap those "
                          r"creatures\. until end of turn, they become warriors in addition to their other types "
                          r"and gain haste\.$"),
    "sunburst_bomb": re.compile(r"^(?:sunburst|\{2\}, sacrifice this artifact: destroy each nonland permanent with "
                               r"mana value equal to the number of charge counters on this artifact\.)$"),
    "peace": re.compile(r"^(?:at the beginning of combat on each player's turn, that player may draw a card\. if "
                       r"they do, they can't attack this turn and you put a peace counter on this enchantment|at the "
                       r"beginning of your upkeep, if this enchantment has twelve or more peace counters on it, you "
                       r"win the game)\.$"),
    "infiltrate": re.compile(r"^choose x target creatures your opponents control\. for each of them, create a token "
                            r"that's a copy of that creature, except it has changeling\. those tokens gain haste\. "
                            r"exile those tokens at the beginning of the next end step\.$"),
    "charge_double": re.compile(r"^if you would put one or more charge counters on an artifact you control, put "
                               r"twice that many charge counters on that artifact instead\.$"),
    "zefram_top": re.compile(r"^(?:you may look at the top card of your library any time|once during each of your "
                            r"turns, you may cast an artifact spell from the top of your library)\.$"),
    "zefram_charge": re.compile(r"^spacecraft you control enter with (two|\d+) additional charge counters on "
                               r"them\.$"),
    "cloak_hexproof": re.compile(r"^cloaking device — as long as this spacecraft isn't a creature, it has "
                                r"hexproof\.$"),
    "cast_charge": re.compile(r"^whenever you cast a noncreature spell, if this spacecraft isn't a creature, put "
                             r"(two|\d+) charge counters on it\.$"),
    "charge_impulse": re.compile(r"^whenever one or more charge counters are put on ~ for the first time each "
                                r"turn, exile the top card of your library\. you may play that card this turn\.$"),
    "warp_charge": re.compile(r"^((?:\{[^}]+\})+), \{t\}: put (two|\d+) charge counters on target spacecraft\. "
                             r"activate only as a sorcery\.$"),
    "artifact_mana": re.compile(r"^\{t\}: add \{c\}\. spend this mana only to cast an artifact spell or activate "
                               r"an ability of an artifact source\.$"),
    "tap_loot": re.compile(r"^((?:\{[^}]+\})+), \{t\}: draw a card, then discard a card\.$"),
    "cast_copy": re.compile(r"^when you cast this spell, copy it\.$"),
    "communicator": re.compile(r'^equipped creature has "whenever this creature attacks while you control another '
                              r'creature with a communicator attached to it, this creature can\'t be blocked this '
                              r'turn\."$'),
    "data_counter": re.compile(r"^whenever a player casts a noncreature spell, put a \+1/\+1 counter on ~\.$"),
    "data_draw": re.compile(r"^((?:\{[^}]+\})+), remove (three|\d+) counters from among creatures you control: "
                           r"draw a card\.$"),
    "dathon_counter": re.compile(r"^((?:\{[^}]+\})+): choose a counter on target enchantment you control\. put "
                                r"another counter of that kind on it\. activate only as a sorcery\.$"),
    "seven_79": re.compile(r"^((?:\{[^}]+\})+): (?:~|seven of nine)'s base power and toughness become 7/9\. "
                          r"activate only if you "
                          r"control (?:seven|~) or more differently named lands\.$"),
    "ghost_blink": re.compile(r"^when (?:~|this creature) enters, exile up to one other target nonland permanent you "
                             r"control\. return that card to the battlefield under its owner's control at the "
                             r"beginning of the next end step\.$"),
    "miles_bounce": re.compile(r"^when ~ enters, return up to one other target creature or artifact you control to "
                              r"its owner's hand\.$"),
    "returned_draw": re.compile(r"^at the beginning of each end step, if a permanent was returned to your hand from "
                               r"the battlefield this turn, draw a card\.$"),
    "q_stack": re.compile(r"^when ~ enters, shuffle your library, then exile cards from the top of your library "
                         r"until you exile a nonland card\. that nonland card gains \"exile a card from your hand: "
                         r"create a copy of this card\."),
    "riker_lands": re.compile(r"^at the beginning of combat on your turn, reveal cards from the top of your library "
                             r"until you reveal (two|\d+) land cards\. put those land cards onto the battlefield and "
                             r"the rest on the bottom of your library in a random order\. sacrifice those lands at "
                             r"the beginning of your next end step\.$"),
    "extra_land": re.compile(r"^you may play an additional land on each of your turns\.$"),
    "explore_enter": re.compile(r"^whenever (?:~|~ [a-z]+|captain [a-z~]+) or another creature you control enters, "
                               r"that creature explores\.$"),
    "top_lands": re.compile(r"^you may play lands from the top of your library\.$"),
    "genesis_swap": re.compile(r"^((?:\{[^}]+\})+), \{t\}, sacrifice ~: sacrifice any number of lands you control, "
                              r"then search your library for up to that many land cards, put them onto the "
                              r"battlefield tapped, then shuffle\. activate only as a sorcery\.$"),
    "discover": re.compile(r"^whenever ~ enters or attacks, discover (\d+)\.$"),
    "ds9_reveal": re.compile(r"^when ~ enters and at the beginning of your upkeep, exile the top (four|\d+) cards of "
                            r"your library\. put all permanent cards exiled this way onto the battlefield\.$"),
    "holodeck": re.compile(r"^once during each of your turns, you may play a permanent card you own from outside the "
                          r"game or from your graveyard\.$"),
    "lifegain_double": re.compile(r"^if you gaining life causes a triggered ability of a permanent you control to "
                                 r"trigger, that ability triggers an additional time\.$"),
    "tribble_copy": re.compile(r"^at the beginning of your upkeep, create a token that's a copy of (?:~|this "
                              r"creature)\.$"),
    "saboteur_copy": re.compile(r"^you may have (?:~|this creature) enter as a copy of any artifact or creature on "
                               r"the battlefield, except it isn't legendary\."),
    "georgiou": re.compile(r"^(?:you don't lose the game for having 0 or less life|at the beginning of your end "
                          r"step, you lose 3 life and draw a card\. then if your life total is 0 or less, create ten "
                          r"1/1 red officer creature tokens)\.$"),
    "mbenga": re.compile(r"^(?:other creatures you control with counters on them have hexproof|if you would put one "
                        r"or more counters on a creature you control, put twice that many of each of those kinds "
                        r"of counters on that creature instead)\.$"),
    "holo_tokens": re.compile(r"^if one or more tokens would be created under your control, that many (3/3 "
                             r"colorless illusion artifact creature tokens) are created instead\.$"),
    "gray_copy": re.compile(r"^at the beginning of combat on your turn, if you've cast a noncreature spell this turn, "
                           r"create a token that's a copy of target creature you control, except it isn't legendary\. "
                           r"it gains haste until end of turn\. sacrifice it at the beginning of the next end step\.$"),
    "token_copy": re.compile(r"^\{2\}, \{t\}: create a tapped token that's a copy of target token you control\.$"),
    "sisko_dig": re.compile(r"^((?:\{[^}]+\})+), \{t\}: exile the top five cards of your library\. you may cast any "
                           r"number of spells with mana value less than or equal to the number of officers you control "
                           r"from among those cards without paying their mana costs\.$"),
    "gwyndala_copy": re.compile(r"^((?:\{[^}]+\})+): each equipment token you control becomes a copy of target "
                               r"equipment you control until end of turn\.$"),
    "lwaxana_echo": re.compile(r"^((?:\{[^}]+\})+), \{t\}: choose another target creature you control\. for as long as "
                              r"~ remains tapped, if a triggered ability of that creature triggers, that ability "
                              r"triggers an additional time\.$"),
    "lwaxana_untap": re.compile(r"^you may choose not to untap ~ during your untap step\.$"),
    "mirror_copy": re.compile(r"^create a token that's a copy of target creature an opponent controls, except it "
                             r"has menace\. if this spell was kicked, instead for each creature target opponent "
                             r"controls, create a token that's a copy of that creature, except it has menace\.$"),
    "face_copy": re.compile(r"^for each creature target player controls, create a token that's a copy of that "
                           r"creature, except it has haste and \"at the beginning of the end step, if you don't control "
                           r"a planeswalker, sacrifice this token\.\"$"),
    "basic_hand": re.compile(r"^when (?:~|this [a-z]+) enters, (?:you may )?search your library for a basic (land|plains|"
                             r"island|swamp|mountain|forest) card, reveal it, put it into your hand, then shuffle\.?$"),
}


def land_produced(card):
    """Farben, die ein Land selbst erzeugt. Scryfall zaehlt in produced_mana auch das Mana erschaffener Token mit
    (Anomalien: New Planet "any color"); dann zaehlen nur die eigenen "{T}: Add"-Zeilen."""
    front = (card.get("card_faces") or [card])[0]
    produced = card.get("produced_mana") or front.get("produced_mana") or []
    text = front.get("oracle_text") or card.get("oracle_text") or ""
    if '"{T}: Add' not in text:
        return produced
    own = set()
    for line in text.split("\n"):
        for unit in mana_ability_units(line.strip()) or ():
            own |= set(unit)
    return [c for c in produced if c in own]


def _sub_card(name, text, type_line="Sorcery"):
    return card_info({"name": name, "type_line": type_line, "mana_cost": "", "cmc": 0, "colors": [],
                      "oracle_text": text, "keywords": [], "layout": "normal"})[0]


def _kw_words(text):
    words = tuple(w.strip() for w in re.split(r",? and |, ", text) if w.strip())
    return words if all(w in GRANTABLE + ("hexproof", "indestructible", "vigilance", "lifelink") for w in words) \
        else None


_ATTACK_POWER_RES = (
    (re.compile(r"^put (a|one|two) \+1/\+1 counters? on target creature$"),
     lambda m: (("counter_target", _count(m.group(1))),)),
    (re.compile(r"^put (a|one|two) \+1/\+1 counters? on (?:~|this creature)$"),
     lambda m: (("counter_self", _count(m.group(1))),)),
    (re.compile(r"^untap it$"), lambda m: (("untap_self",),)),
    (re.compile(r"^target attacking creature gets \+(\d+)/\+(\d+)(?: and gains ([a-z ,]+?))? until end of turn$"),
     lambda m: (("attacker_pump", int(m.group(1)), int(m.group(2)),
                 _kw_words(m.group(3)) if m.group(3) else ()),) if not m.group(3) or _kw_words(m.group(3)) else None),
    (re.compile(r"^target creature can't block this turn$"), lambda m: (("no_block",),)),
    (re.compile(r"^exile the top card of your library$"), lambda m: (("impulse",),)),
    (re.compile(r"^you may play that card this turn$"), lambda m: ()),
    (re.compile(r"^double (?:~|[a-z]+)'s power until end of turn$"), lambda m: (("double_power",),)),
)


def _attack_power_atoms(text):
    """Effekte von "Whenever you attack while ... total power N or greater, ..." oder None, wenn ein Satz fehlt."""
    atoms = []
    for sentence in re.split(r"\.\s+", text.strip().rstrip(".")):
        for rx, build in _ATTACK_POWER_RES:
            m = rx.match(sentence.strip())
            if m:
                got = build(m)
                if got is None:
                    return None
                atoms += got
                break
        else:
            return None
    return tuple(atoms) or None


_QUEST = r"put a quest counter on this enchantment\. "
_MISSION_RES = (
    (re.compile(r"^whenever a nontoken artifact you control enters, " + _QUEST + r"(create .+ token)\. if this "
                r"enchantment has (\w+) or more quest counters on it, create two of those tokens instead\.$"),
     "artifact_enters"),
    (re.compile(r"^whenever you cast a noncreature spell, " + _QUEST + r"draw a card\. then discard a card unless this "
                r"enchantment has (\w+) or more quest counters on it\.$"), "noncreature_cast"),
    (re.compile(r"^whenever a creature dies, " + _QUEST + r"target opponent loses 1 life\. that player loses 2 life "
                r"instead if there are (\w+) or more quest counters on this enchantment\.$"), "creature_dies"),
    (re.compile(r"^(?:landfall — )?whenever a land you control enters, " + _QUEST + r"then exile cards from the top of "
                r"your library until you exile a nonland card\. you may play that card this turn\. if this enchantment "
                r"has (\w+) or more quest counters on it, add \{r\}\{r\}\.$"), "landfall"),
    (re.compile(r"^whenever a creature you control enters, " + _QUEST + r"put a \+1/\+1 counter on that creature\. if "
                r"this enchantment has (\w+) or more quest counters on it, instead put two \+1/\+1 counters on that "
                r"creature\.$"), "creature_enters"),
)


def _mission(low):
    """TRK Quest-Missionen: (Ausloeser, Token oder None, Schwelle) oder ()."""
    for rx, kind in _MISSION_RES:
        m = rx.match(low)
        if not m:
            continue
        word = m.group(m.re.groups)
        n = _NUM_WORDS.get(word) or (int(word) if word.isdigit() else 0)
        token = None
        if kind == "artifact_enters":
            tokens = _tokens_in(m.group(1) + ".")
            if len(tokens) != 1:
                return ()
            token = tokens[0][1]
        return (kind, token, n)
    return ()


def trk_land_token_traits(card, type_line):
    """TRK Pakete A und B: Felder fuer Card._replace (ueberschreiben die anderen Parser). Laender: Leben beim
    Betreten, Modi beim ungetappten Betreten, "Sacrifice this land"-Faehigkeiten; sonst Food, Block-/Angriffs-
    Beschraenkungen, Ausweichen, Schutz, Angriffs-Modus, Kostensenkung gegen Angreifer, Sterbe-Ausloeser, New-Planet-
    Token und Landsuche."""
    out = {}
    res = _TRK_RES
    is_land = "Land" in type_line.split("—")[0]
    spell = "Instant" in type_line or "Sorcery" in type_line
    lines = list(_clean_lines(card))
    for i, (raw, low) in enumerate(lines):
        m = res["etb_life_land"].match(low)
        if m and is_land:
            out["etb_life"] = int(m.group(1))
        if is_land and "enters untapped, choose" in low:
            out["choices"] = modal_choices(card, type_line)
            out["modes_untapped"] = bool(out["choices"])
        if res["gy_top"].match(low):
            out["gy_top_creature"] = True
        m = res["etb_target_kw"].match(low)
        if m and _kw_words(m.group(1)) and not is_land:  # Modus eines Landes (Ni'Var, Q Continuum)
            out["grant_kw"] = _kw_words(m.group(1))
        m = res["land_sac"].match(low)
        if m and is_land and "+1/+1 counter" not in low:  # Room of Refuge hat eigene Regeln (land_sac_counters)
            effect = raw.split(": ", 1)[1]
            effect = re.sub(r"\s*Create a tapped Planet land token named New Planet with \"\{T\}: Add one mana of "
                            r"any color\.\"", "", effect).strip()
            sub = _sub_card(card.get("name", ""), effect)
            out["land_sac_ability"] = (cost_alternatives(m.group(1).upper()), sub, "new planet" in low)
        m = re.match(r"^federation — \{(\d+)\}, \{t\}: choose a color\. add an amount of mana of that color equal to "
                     r"the number of creature types among non-borg creatures you control\.$", low)
        if m and is_land:
            out["fed_mana"] = int(m.group(1))
        if is_land:
            continue
        m = res["food"].match(low)
        if m:
            out["food"] = _count(m.group(1))
        for key in ("cant_block", "cant_attack_alone", "evade_artifact"):
            if res[key].match(low):
                out[key] = True
        m = res["evade_power"].match(low)
        if m:
            out["evade_power"] = int(m.group(1))
        m = res["saru"].match(low)
        if m:
            out["etb_grant"], out["etb_grant_plain"] = (m.group(1),), True
        m = res["protect"].match(low)
        if m and spell and _kw_words(m.group(1)):
            out["protect_spell"] = _kw_words(m.group(1))
            out["protect_counter"] = _count(m.group(2)) if m.group(2) else 0
        m = res["aura_etb_kw"].match(low)
        if m and _kw_words(m.group(1)):
            out["aura_etb_kw"] = _kw_words(m.group(1))
        if res["attack_choose"].match(low):
            subs = []
            for braw, _blow in lines[i + 1:]:
                if not braw.strip().startswith("•"):
                    break
                subs.append(_sub_card(card.get("name", ""), re.sub(r"\([^)]*\)", "", braw.strip().lstrip("•")).strip(),
                                      "Instant")._replace(is_mode=True))
            if subs:
                out["attack_choices"] = (1, tuple(subs))
        m = res["discount_attacked"].match(low)
        if m:
            out["self_discount"] = ("attacked", int(m.group(1)))
        m = res["death_bolt"].match(low)
        if m:
            out["death_bolt"] = int(m.group(1))
        m = res["death_tokens"].match(low)
        if m and _tokens_in(m.group(1) + "."):
            out["death_tokens"] = tuple(_tokens_in(m.group(1) + "."))
        if res["planet_etb"].match(low) or (spell and re.search(_PLANET, low)):
            out["planet_tokens"] = 1
        if spell and re.search(r"(?:^|\. )destroy target land you control\.", low):
            out["land_swap"] = True
        if res["planet_attack"].match(low):
            out["attack_planet"] = True
        m = res["planet_ability"].match(low)
        if m:
            out["planet_ability"] = cost_alternatives(m.group(1).upper())
        m = res["mill_take"].match(low)
        if m and spell:
            out["mill_self"], out["mill_take"] = _NUM_WORDS.get(m.group(1)) or int(m.group(1)), m.group(2)
        m = res["opp_loss"].search(low)
        if m and spell:
            out["opp_loss"] = int(m.group(1))
        m = res["basic_spell"].match(low) if spell else res["basic_etb"].match(low)
        if m:
            out["etb_basic_tapped"] = True
            out["basic_type"] = "" if m.group(1) == "land" else m.group(1)
            out["basic_planet"] = bool(m.group(2))
        for key in ("end_assimilate", "artifact_count_power", "artifact_hit_draw"):
            if res[key].match(low):
                out[key] = True
        if res["cube"].match(low):
            out["cube_assimilate"] = True
        if low == "affinity for artifact creatures":
            out["self_discount"] = ("artifact_creatures",)
        m = res["artifact_hit_token"].match(low)
        if m and _tokens_in(m.group(2) + "."):
            out["artifact_hit_token"] = (cost_alternatives(m.group(1).upper()), _tokens_in(m.group(2) + ".")[0][1])
        m = res["artifact_kw_ability"].match(low)
        if m and _kw_words(m.group(2)):
            out["artifact_kw_ability"] = (cost_alternatives(m.group(1).upper()), _kw_words(m.group(2)))
        if res["tap3_draw"].match(low):
            out["tap3_draw"] = 3
        m = res["death_ally_counter"].match(low)
        if m:
            out["death_ally_counter"] = _count(m.group(1))
        m = res["death_watch_counter"].match(low)
        if m:
            out["death_watch_counter"] = (_count(m.group(1)), bool(m.group(2)))
        for key in ("death_watch_treasure", "treasure_pump", "death_charge", "gy_cast", "overflow_cast"):
            if res[key].match(low):
                out[key] = True
        m = res["gy_leave"].match(low)
        if m:
            body, once = m.group(1), bool(m.group(2))
            dm = re.match(r"^each opponent loses (\d+) life and you gain \1 life$", body)
            tm = re.match(r"^create (a tapped )?(.+ tokens?)$", body)
            tokens = _tokens_in("create a " + tm.group(2) + ".") if tm and tm.group(1) else \
                _tokens_in(body + ".") if tm else []
            if dm:
                out["gy_leave"] = ("drain", int(dm.group(1)), once)
            elif body == "draw a card":
                out["gy_leave"] = ("draw", 1, once)
            elif len(tokens) == 1 and tokens[0][0] == 1:
                out["gy_leave"] = ("tapped_token" if tm.group(1) else "token", tokens[0][1], once)
        m = res["upkeep_surveil"].match(low)
        if m:
            out["upkeep_surveil"] = int(m.group(1))
        m = res["reliant"].match(low)
        if m:
            out["reliant_return"] = int(m.group(1))
        m = res["gy_draw_loss"].match(low)
        if m:
            out["gy_draw"], out["gy_draw_loss"] = (cost_alternatives(m.group(1).upper()), 1), int(m.group(2))
        m = res["gy_token_sorcery"].match(low)
        if m and len(_tokens_in(m.group(2) + ".")) == 1:
            out["gy_ability"] = (cost_alternatives(m.group(1).upper()), (("token",) + _tokens_in(m.group(2) + ".")[0],))
            out["gy_ability_sorcery"] = True
        m = res["gy_bottom_life"].match(low)
        if m:
            out["gy_bottom_life"] = (cost_alternatives(m.group(1).upper()), int(m.group(2)))
        m = res["gy_bottom_ability"].match(low)
        if m:
            out["gy_bottom_ability"] = cost_alternatives(m.group(1).upper())
        m = res["etb_surveil"].match(low)
        if m:  # "When Sylvia Tilly enters" (Kurzname)
            out["surveil"] = int(m.group(1))
        m = res["combat_exile_counter"].match(low)
        if m:
            out["combat_exile_counter"] = cost_alternatives(m.group(1).upper())
        m = res["etb_mill_land"].match(low)
        if m:
            out["etb_mill_land"] = _NUM_WORDS.get(m.group(1)) or int(m.group(1))
        m = res["etb_tap_opp"].match(low)
        if m:
            out["etb_tap_opp"] = 2 if m.group(1) else 1
        m = res["became_tapped"].match(low)
        if m:
            body = m.group(1)
            bm = re.match(r"^you gain (\d+) life\.$", body)
            if bm:
                out["became_tapped"] = ("life", int(bm.group(1)))
            elif body == "if an equipment or spacecraft entered the battlefield under your control this turn, draw a card.":
                out["became_tapped"] = ("draw_if_gear", 1)
            elif re.match(r"^surveil 1\. if (?:her|his|its) power is 4 or greater, instead draw a card\.$", body):
                out["became_tapped"] = ("surveil_or_draw", 1, 4)
            elif body == "draw a card, then discard a card.":
                out["became_tapped"] = ("loot",)
            elif body == ("until end of turn, if one or more counters would be put on a permanent you control, that "
                          "many plus one of each of those kinds of counters are put on that permanent instead."):
                out["became_tapped"] = ("counter_boost",)  # Brad Boimler (614.1)
            else:
                bm = re.match(r"^put a promotion counter on (?:her|him|it)\. then if there are (three|\d+) or more "
                              r"promotion counters on (?:her|him|it), remove those counters and (?:she|he|it) deals "
                              r"(\d+) damage to each opponent\.$", body)
                if bm:
                    out["became_tapped"] = ("promotion", _NUM_WORDS.get(bm.group(1)) or int(bm.group(1)),
                                            int(bm.group(2)))
        if res["jett_dilemma"].match(low):  # Druckfehler "+1/1" bei Scryfall: wie +1/+1
            out["dilemma_trig"] = (("counter", 1),)
        if res["spacecraft_hexproof"].match(low):
            out["spacecraft_hexproof"] = True
        m = res["untap_target"].match(low)
        if m:
            out["untap_ability"] = (cost_alternatives(m.group(1).upper()), False)
        if res["untap_another"].match(low):
            out["untap_ability"] = (((0, ()),), True)
        m = res["tap_ping"].match(low)
        if m:
            out["tap_ping"] = int(m.group(1))
        if res["cast_untap"].match(low):
            out["cast_untap"] = True
        m = res["marooned"].match(low)
        if m:  # wir zahlen immer: das Permanent wird getappt und bleibt es (Lock)
            out["extra_cost"] = int(m.group(1))
        if res["artifact_shroud"].match(low):
            out["artifact_shroud"] = True
        m = res["target_token"].match(low)
        if m and _tokens_in("create a " + m.group(1) + "."):
            out["target_token"] = _tokens_in("create a " + m.group(1) + ".")[0][1]
        if res["fed_saavik"].match(low):  # Menge -4: Federation-X, dazu die eigenen Typen (sie kommt gerade)
            own = tuple(t.lower() for t in type_line.split("—", 1)[1].split()) if "—" in type_line else ()
            out["removal"] = ("damage", -4, (("attacking",), ("fed_self", own)), False, "etb", False)
        for key in ("fed_dig", "fed_draw", "fed_copy"):
            if res[key].match(low):
                out[key] = True
        m = res["fed_pump"].match(low)
        if m:
            out["fed_pump"] = cost_alternatives(m.group(1).upper())
        m = res["etb_named_token"].match(low)
        if m and _tokens_in(m.group(1)):  # "When Captain Archer enters" (Kurzname mit Titel)
            out["creates_tokens"] = tuple(_tokens_in(m.group(1)))
        m = _mission(low)
        if m:
            out["mission"] = m
        m = res["attack_power"].match(low)
        if m:
            atoms = _attack_power_atoms(m.group(2))
            if atoms:
                out["attack_power"] = (int(m.group(1)), atoms)
        m = res["combat_pump_power"].match(low)
        if m and _kw_words(m.group(2)):
            out["combat_pump_power"] = (int(m.group(1)), _kw_words(m.group(2)), int(m.group(3)))
        m = res["basic_hand"].match(low)
        if m:
            out["etb_basic_hand"] = "basic" if m.group(1) == "land" else m.group(1)
        out.update(trk_flow_fields(low, res))
        out.update(trk_kicker_fields(low, res))
        out.update(trk_tap_fields(low, res))
        out.update(trk_r12_fields(low, res, lines))
        out.update(trk_r3_fields(card, low, res, lines, i))
        out.update(trk_r4_fields(card, low, res, lines, spell))
        out.update(trk_r5_fields(card, low, res, lines, i))
        out.update(trk_r6_fields(low, res, lines))
        out.update(trk_r7_fields(low, res))
        out.update(trk_r8_fields(low, res))
        out.update(trk_rest_fields(low, res))
    return out


_DIG_FILTERS = {"an artifact card": "artifact", "a noncreature, nonland card": "noncreature_nonland",
                "a plains card or nonland permanent card with mana value 3 or less": "plains_perm3"}


def trk_flow_fields(low, res):
    """TRK Paket I (Kartenfluss): Felder einer Zeile."""
    out = {}
    m = res["top_dig"].match(low)
    if m:
        n = _NUM_WORDS[m.group(1)]
        out["top_dig"] = (n, _DIG_FILTERS[m.group(2)], False) if m.group(2) else (n, "any", True)
    if res["reveal_until_lands"].match(low):
        out["reveal_lands"] = ("until", 2)
    m = res["reveal_top_land"].match(low)
    if m:
        out["reveal_lands"] = ("top", _NUM_WORDS[m.group(1)])
    m = res["tutor"].match(low)
    if m and not m.group(1).startswith("basic"):
        words = tuple(w for w in re.split(r",? or |, ", m.group(1)) if w)
        if all(w in ("aura", "equipment", "spacecraft", "whale") for w in words):
            out["tutor"] = words
    m = res["impulse_top"].match(low)
    if m:
        out["impulse"] = 1 if m.group(1) == "card" else 2
    m = res["sac_draw"].match(low)
    if m:
        out["sac_draw"] = ("etb" if m.group(1).startswith("when ~") else "attack", 1 if m.group(2) == "a card" else 2)
    for key in ("draw_double", "draw_counter", "counter_hit_draw", "double_life_draw", "enchant_cast_draw"):
        if res[key].match(low):
            out[key] = True
    m = res["equip_attack_surveil"].match(low)
    if m:
        out["equip_attack_surveil"] = int(m.group(1))
    m = res["main1_loot"].match(low)
    if m:
        out["main1_loot_lands"] = _NUM_WORDS[m.group(1)]
    m = res["landfall_mana"].match(low)
    if m:
        out["landfall_mana"] = (m.group(1).upper(), m.group(2).upper())
    m = res["sac_land_draw"].match(low)
    if m:
        out["draw_abilities"] = ((cost_alternatives(m.group(1).upper()), False, "sac_land"),)
    return out


def trk_kicker_fields(low, res):
    """TRK Paket K (Kicker, 702.33): Felder einer Zeile."""
    out = {}
    m = res["kicker"].match(low)
    if m:
        out["kicker"] = cost_alternatives(m.group(1).upper())
    if res["kicker_sac"].match(low):
        out["kicker_sac"] = True
    m = res["counter_mv_kicked"].match(low)
    if m:
        out["counter"], out["counter_mv"] = ("any", (), 0), int(m.group(1))
    if res["mirror_copy"].match(low):
        out["mirror_copy"] = True
    if res["face_copy"].match(low):
        out["face_copy"] = True
    return out


def trk_tap_fields(low, res):
    """TRK Paket D (Tappen als Kosten und Ausloeser): Felder einer Zeile."""
    out = {}
    m = res["officer_tutor"].match(low)
    if m:
        out["officer_tutor"] = (_NUM_WORDS.get(m.group(1)) or int(m.group(1)),
                                _NUM_WORDS.get(m.group(2)) or int(m.group(2)))
    if res["tap2_counter"].match(low):
        out["tap2_counter"] = True
    if res["kira_attack"].match(low):
        out["kira_attack"] = True
    m = res["kira_pump"].match(low)
    if m:
        out["kira_pump"] = int(m.group(1))
    if res["nog_scout"].match(low) or res["nog_officer"].match(low):
        out["nog_levels"] = True
    if res["doctor"].match(low):  # I'm a Doctor, Not a . . .: Marke, enttappen, +1/+1 (der Kreaturtyp zaehlt nicht)
        out["modes"], out["pump_tough"], out["untap_target"] = ((("counter", 1, 1), ("pump", 1)),), ((1,),), True
    return out


def trk_r12_fields(low, res, lines):
    """TRK Pakete R1 (Marken, Landfall) und R2 (Schaden, Leben, Mana): Felder einer Zeile."""
    out = {}
    m = res["lf_self_counter"].match(low)
    if m:
        out["landfall"] = (("self_counter", _count(m.group(1))),)
    m = res["lf_target_counter"].match(low)
    if m:
        out["landfall"] = (("target_counter", _count(m.group(1))),)
    m = res["lf_burnham"].match(low)
    if m:
        out["landfall"] = (("face", int(m.group(1))), ("second_counter", 1))
    if res["ally_enter_counter"].match(low):
        out["ally_enter_counter"] = 1
    if res["officer_token_power"].match(low):
        out["officer_token_power"] = 1
    if res["distribute_two"].match(low):  # Pure Energy: beide Marken auf die beste Kreatur
        out["modes"] = ((("counter", 2, 1),),)
    if res["etb_mana"].match(low):
        out["etb_mana"] = 2
    m = res["sac_klingon"].match(low)
    if m:
        out["sac_klingon"] = cost_alternatives(m.group(1).upper())
    if res["main1_counter_mana"].match(low):
        out["main1_counter_mana"] = True
    m = res["channel_counter"].match(low)
    if m:
        out["channel_counter"] = (cost_alternatives(m.group(1).upper()), _count(m.group(2)))
    m = res["creature_enter_life"].match(low)
    if m:
        out["creature_enter_life"] = int(m.group(1))
    if res["sickbay_counters"].match(low):  # X = 1 + Lebensgewinn in diesem Zug
        out["combat_counter"] = (-1, ())
    m = res["lead_pump"].match(low)
    if m:
        out["lead_pump"] = cost_alternatives(m.group(1).upper())
    m = res["tea"].match(low)
    if m:  # Tea, Earl Grey, Hot: die Modi stehen in den Aufzaehlungspunkten
        text = " ".join(l for _r, l in lines)
        dmg = re.search(r"deals (\d+) damage to target opponent", text)
        life = re.search(r"you gain (\d+) life", text)
        out["tea_ability"] = (cost_alternatives(m.group(1).upper()), int(dmg.group(1)) if dmg else 0,
                              int(life.group(1)) if life else 0)
    m = res["khan_face"].match(low)
    if m:
        out["modes"] = ((("face", int(m.group(1))),),)
    if res["crystal"].match(low):
        out["removal"] = ("sweep", 0, (("nonartifact",),), False, "etb", False)
    m = res["end_discard"].match(low)
    if m:
        out["end_discard"] = _count(m.group(1))
    if res["death_draw"].search(low):
        out["pump_death_draw"] = True
    m = res["treasure_ability"].match(low)
    if m:
        out["treasure_ability"] = cost_alternatives(m.group(1).upper())
    if res["quark"].match(low):
        out["quark"] = True
    m = res["team_mana"].match(low)
    if m:
        out["team_mana"] = tuple((c.upper(),) for c in re.findall(r"\{([wubrg])\}", m.group(1)))
    if res["dukat"].match(low):
        out["dukat"] = True
    return out


def _haste_token(text):
    """Token aus "create ... token" mit Haste, das im naechsten Endsegment geopfert wird."""
    tokens = _tokens_in(text + ".")
    return tokens[0][1]._replace(haste=True, end_sacrifice=True) if tokens else None


def trk_r3_fields(card, low, res, lines, i):
    """TRK Paket R3 (Kampfbeginn und Modi): Felder einer Zeile; i: Index der Zeile (Aufzaehlungspunkte danach)."""
    out = {}
    m = res["station_combat_token"].match(low)
    if m and _haste_token(m.group(2)) is not None:
        out["station_combat_token"] = (int(m.group(1)), _haste_token(m.group(2)))
    m = res["combat_token"].match(low)
    if m and _haste_token(m.group(1)) is not None:
        out["combat_token"] = _haste_token(m.group(1))
    m = res["sac_surveil"].match(low)
    if m:
        out["sac_surveil"] = (cost_alternatives(m.group(1).upper()), int(m.group(2)))
    if res["kirk_modes"].match(low):  # Betreten und Angriff: dieselben Modi
        subs = []
        for braw, _blow in lines[i + 1:]:
            if not braw.strip().startswith("•"):
                break
            subs.append(_sub_card(card.get("name", ""), re.sub(r"\([^)]*\)", "", braw.strip().lstrip("•")).strip(),
                                  "Instant")._replace(is_mode=True))
        out["modes_all_empty_hand"] = True
        if subs:
            out["choices"] = out["attack_choices"] = (1, tuple(subs))
    if res["discard_draw"].match(low):
        out["draws"], out["discard_first"] = 1, True
    if res["kobayashi"].match(low):
        tokens = _tokens_in("create a 1/1 red officer creature token.")
        out["kobayashi"] = tokens[0][1] if tokens else True
    m = res["end_dilemma_tokens"].match(low)
    if m and _tokens_in(m.group(1) + "."):
        out["end_dilemma_tokens"] = _tokens_in(m.group(1) + ".")[0][1]
    return out


def trk_r4_fields(card, low, res, lines, spell):
    """TRK Paket R4 (Opfern und Friedhof): Felder einer Zeile."""
    out = {}
    for key in ("sac_trample_draw", "dahar_sac", "targ_sac", "mccoy_save", "bones_return", "bones_protect",
                "threshold_exile", "dilemma_bounce_self", "cast_from_exile"):
        if res[key].match(low):
            out[key] = True
    m = res["self_sac_destroy"].match(low)
    if m:
        out["self_sac_destroy"] = cost_alternatives(m.group(1).upper())
    m = res["gy_hate"].match(low)
    if m:
        out["gy_hate"], out["etb_life"] = True, int(m.group(1))
    m = res["etb_clue"].match(low)
    if m:
        out["etb_clue"], out["life_loss"] = 1, int(m.group(1))
    m = res["lorca_return"].match(low)
    if m:
        out["lorca_return"] = cost_alternatives(m.group(1).upper())
    if res["needs_cost"].match(low):
        out["sac_creature_cost"] = True
    if res["needs_effect"].match(low):
        out["needs_many"] = True
    m = res["tell_me"].match(low)
    if m:
        out["tell_me"] = (int(m.group(1)), int(m.group(2)))
    if spell and res["exile_removal"].search(low) and " until " not in low:
        out["exile_removal"] = True
    return out


def trk_r5_fields(card, low, res, lines, i):
    """TRK Paket R5 (Gegnerhand und Interaktion): Felder einer Zeile."""
    out = {}
    if res["enters_attacks_choose"].match(low):  # V'Ger: Betreten und Angriff, dieselben Modi
        subs = []
        for braw, _blow in lines[i + 1:]:
            if not braw.strip().startswith("•"):
                break
            subs.append(_sub_card(card.get("name", ""), re.sub(r"\([^)]*\)", "", braw.strip().lstrip("•")).strip(),
                                  "Instant")._replace(is_mode=True))
        if subs:
            out["choices"] = out["attack_choices"] = (1, tuple(subs))
    if res["look_draw"].match(low):
        out["draws"] = 1
    m = res["opp_minus_power"].match(low)
    if m:
        out["opp_minus_power"] = int(m.group(1))
    if res["hand_exile_draw"].match(low):
        out["hand_exile"] = "draw"
    if res["hand_exile_tax"].match(low):
        out["hand_exile"] = "tax"
    for key in ("kai_name", "uhura_number", "bluff", "caretaker", "sunburst_bomb", "peace", "infiltrate"):
        if res[key].match(low):
            out[key] = True
    m = res["threaten"].match(low)
    if m:
        out["threaten_mv"] = int(m.group(1))
    return out


def trk_r6_fields(low, res, lines):
    """TRK Paket R6 (Charge-Marken und Artefakte): Felder einer Zeile."""
    out = {}
    for key in ("charge_double", "zefram_top", "cloak_hexproof", "charge_impulse", "cast_copy", "data_counter"):
        if res[key].match(low):
            out[key] = True
    m = res["zefram_charge"].match(low)
    if m:
        out["zefram_charge"] = _count(m.group(1))
    m = res["cast_charge"].match(low)
    if m:
        out["cast_charge"] = _count(m.group(1))
    m = res["warp_charge"].match(low)
    if m:
        out["warp_charge"] = (cost_alternatives(m.group(1).upper()), _count(m.group(2)))
    if res["artifact_mana"].match(low):
        out["artifact_mana"] = (("C",),)
    m = res["tap_loot"].match(low)
    if m:
        out["draw_abilities"] = ((cost_alternatives(m.group(1).upper()), True, "loot"),)
    if res["communicator"].match(low):  # Combadge: Equip ohne Pump
        out["communicator_unblock"] = True
        eq = next((re.match(r"^equip ((?:\{[^}]+\})+)", l) for _r, l in lines if re.match(r"^equip \{", l)), None)
        if eq:
            out["equip"] = (cost_alternatives(eq.group(1).upper()), 0, 0, False)
    m = res["data_draw"].match(low)
    if m:
        out["data_draw"] = (cost_alternatives(m.group(1).upper()), _count(m.group(2)))
    m = res["dathon_counter"].match(low)
    if m:
        out["dathon_counter"] = cost_alternatives(m.group(1).upper())
    m = res["seven_79"].match(low)
    if m:
        out["seven_79"] = cost_alternatives(m.group(1).upper())
    return out


def trk_r7_fields(low, res):
    """TRK Paket R7 (Bibliothek, Laender, Blink): Felder einer Zeile."""
    out = {}
    for key in ("ghost_blink", "miles_bounce", "returned_draw", "q_stack", "explore_enter", "top_lands",
                "holodeck"):
        if res[key].match(low):
            out[key] = True
    m = res["riker_lands"].match(low)
    if m:
        out["riker_lands"] = _count(m.group(1))
    if res["extra_land"].match(low):
        out["extra_land"] = 1
    m = res["genesis_swap"].match(low)
    if m:
        out["genesis_swap"] = cost_alternatives(m.group(1).upper())
    m = res["discover"].match(low)
    if m:
        out["discover"] = int(m.group(1))
    m = res["ds9_reveal"].match(low)
    if m:
        out["ds9_reveal"] = _count(m.group(1))
    return out


def trk_r8_fields(low, res):
    """TRK Paket R8 (Kopien und Verdoppler): Felder einer Zeile."""
    out = {}
    for key in ("lifegain_double", "tribble_copy", "saboteur_copy", "georgiou", "mbenga", "gray_copy",
                "token_copy"):
        if res[key].match(low):
            out[key] = True
    m = res["holo_tokens"].match(low)
    if m and _tokens_in("create a " + m.group(1)[:-1] + "."):
        out["holo_tokens"] = _tokens_in("create a " + m.group(1)[:-1] + ".")[0][1]
    return out


def trk_rest_fields(low, res):
    """TRK Restpaket (Nutzer 2026-11-06): Sisko, Gwyndala, Lwaxana. "You may choose not to untap" gehoert zu
    Lwaxanas Faehigkeit (ohne sie bleibt sie nie getappt) und setzt dasselbe Feld."""
    out = {}
    for key in ("sisko_dig", "gwyndala_copy", "lwaxana_echo"):
        m = res[key].match(low)
        if m:
            out[key] = cost_alternatives(m.group(1).upper())
    if res["lwaxana_untap"].match(low):
        out["lwaxana_echo"] = ((2, ()),)
    return out


def card_info(card):
    """Wandelt eine Scryfall-Karte in (Card, Anzeigetext) um."""
    saga = saga_traits(card)
    if saga:
        out, shown = _card_info(card)
        return out._replace(saga=saga), shown + t("   [Saga {n} Kapitel]", n=saga[0])
    snw = snw_traits(card)
    if snw:  # TRK: die Zeilen mit X = verschieden benannte Laender liest snw_traits, der Rest wie sonst
        out, shown = _card_info(snw_stripped(card))
        return out._replace(snw=snw), shown + "   [Strange new worlds]"
    return _card_info(card)


def _card_info(card):
    out, shown = _card_info_base(card)
    front = (card.get("card_faces") or [card])[0]
    type_line = (front.get("type_line") or card.get("type_line", "")).split(" // ")[0]
    trk = trk_land_token_traits(card, type_line)
    out = out._replace(**trk) if trk else out
    if out.is_land:
        sds = sds_land_traits(card)
        out = out._replace(**sds) if sds else out
        from components.cards_sos import sos_land_traits
        sos = sos_land_traits(card)
        out = out._replace(**sos) if sos else out
    if not out.is_land:
        from components.cards_sos import sos_traits  # spaet importiert: cards_sos nutzt Helfer aus cards
        sos = sos_traits(card, type_line, out)
        out = out._replace(**sos) if sos else out
    return out, shown


def _card_info_base(card):
    faces = card.get("card_faces") or [card]
    front = faces[0]
    type_line = (front.get("type_line") or card.get("type_line", "")).split(" // ")[0]
    if "Land" in type_line:
        produced = land_produced(card)
        colors = tuple(sorted(set(produced)))
        tap_mode, tap_arg = land_tap_info(card, front)
        subtypes = tuple(sorted(t.lower() for t in type_line.split("—", 1)[1].split())) \
            if "—" in type_line else ()
        ordered = sorted(colors, key="WUBRGC".find)
        shown = t("Land") + " " + ("".join("{%s}" % c for c in ordered) or "(-)") + tap_tag(tap_mode, tap_arg)
        eff, etext = parse_empower(card)
        shown += empower_tags_text(eff)
        surveil = parse_surveil(card, type_line)
        if surveil:
            shown += t("   [Surveil {n}]", n=surveil)
        return (Card(True, 0, (), colors, False, False, 0, 0, False, tap_mode, tap_arg, subtypes,
                     card["name"], is_basic="Basic" in type_line, empower=eff, empower_text=etext,
                     pw_tags=pw_tags_for(card, type_line), surveil=surveil,
                     **{k: v for k, v in easy_traits(card, type_line).items()
                        if k in ("forest_pump", "land_sac_counters", "arena_prepare", "hall_copy")}), shown)

    if card.get("layout") in ("split", "room", "adventure", "flip") and len(faces) > 1:
        used = [f for f in faces if f.get("mana_cost")]  # jede Haelfte ist spielbar
    else:
        used = [front]
    costs = [f.get("mana_cost") or card.get("mana_cost") or "" for f in used]
    alts = tuple(sorted({a for c in costs for a in cost_alternatives(c)}))
    mv = min((mana_value(c) for c in costs), default=0)

    is_creature = "Creature" in type_line and not any(_SDS_RES["god"].match(low) for _r, low in _clean_lines(card))
    is_aura = "Aura" in type_line
    pw = front.get("power") or card.get("power") or "0"
    tg = front.get("toughness") or card.get("toughness") or "0"
    power = int(pw) if re.fullmatch(r"-?\d+", pw) else 0
    tough = int(tg) if re.fullmatch(r"-?\d+", tg) else 0
    cycle_alts, cycle_target, cycle_mv, cycle_tag = (), "", 0, ""
    cm = LANDCYCLE_RE.search(front.get("oracle_text") or card.get("oracle_text") or "")
    if cm:
        kind = cm.group(1).lower()
        cycle_target = {"basic land": "basic", "land": "land"}.get(kind, kind)
        cycle_alts = cost_alternatives(cm.group(2))
        cycle_mv = mana_value(cm.group(2))
        label = {"basic": "Basic Landcycling", "land": "Landcycling"}.get(cycle_target, kind.capitalize() + "cycling")
        cycle_tag = f"   [{label} {cm.group(2)}]"
    keywords = set(card.get("keywords") or []) | set(front.get("keywords") or [])
    haste = is_creature and "Haste" in keywords
    defender = is_creature and "Defender" in keywords
    shown = " // ".join(costs) or "-"
    if is_creature:
        shown += t("   [Kreatur {pt}", pt=f"{pw}/{tg}") + (", Haste" if haste else "") +             (", Defender]" if defender else "]")
    elif is_aura:
        shown += "   [Aura]"
    shown += cycle_tag
    eff, etext = parse_empower(card)
    shown += empower_tags_text(eff)
    draws = parse_draws(card, type_line)
    if draws:
        shown += t("   [Zieht {n}]", n=draws)
    surveil = parse_surveil(card, type_line)
    if surveil:
        shown += t("   [Surveil {n}]", n=surveil)
    mana_src, treasure = parse_mana(card, type_line)
    if mana_src:
        shown += "   [Mana: " + " ".join("{" + "/".join(u) + "}" if len(u) < 5 else "{" + t("beliebig") + "}"
                                    for u in mana_src) + "]"
    if treasure:
        shown += f"   [Treasure {treasure}]"
    modes = effect_modes(card, type_line)
    landfall, endstep, loyalty, gy_x = board_triggers(card)
    prepared = ()
    mode = prepared_mode(card)
    if mode:
        spell = prepared_spell(card)
        prepared = (mode, spell)
        shown += f"   [Prepared: {spell.name} {faces[1].get('mana_cost', '')}]"
    return Card(False, mv, alts, (), is_creature, is_aura,
                power if is_creature else 0, tough if is_creature else 0, haste,
                name=card["name"], cycle_alts=cycle_alts, cycle_target=cycle_target,
                cycle_mv=cycle_mv, is_instant_sorcery=("Instant" in type_line or "Sorcery" in type_line),
                is_planeswalker="Planeswalker" in type_line, empower=eff, empower_text=etext,
                pw_tags=pw_tags_for(card, type_line), defender=defender,
                is_jace=("Planeswalker" in type_line and "Jace" in type_line.split("—")[-1].split()),
                draws=draws, surveil=surveil, prepared=prepared, mana_src=mana_src, treasure=treasure,
                modes=modes, landfall=landfall, endstep_counters=endstep, loyalty_counter=loyalty, gy_x=gy_x,
                kw=combat_keywords(card) if is_creature else (), self_damage=self_damage(card, type_line),
                is_instant="Instant" in type_line, flash="Instant" not in type_line and has_flash(card),
                removal=removal_spec(card), discard=discard_count(card),
                abilities=parse_abilities(card) if not ("Instant" in type_line or "Sorcery" in type_line) else (),
                pump_tough=pump_toughness(card, type_line), legendary="Legendary" in type_line,
                is_artifact="Artifact" in type_line,
                targets_opp=targets_opponent(card, type_line, removal_spec(card)), **battle_triggers(card),
                **token_triggers(card), **life_and_costs(card, type_line, keywords),
                creates_tokens=creates_tokens(card, type_line), choices=modal_choices(card, type_line),
                grant_kw=grant_keywords(card, type_line), **package_s_traits(card), **package_m_traits(card),
                **package_m2_traits(card), **package_m3_traits(card, type_line),
                **counter_traits(card), **walker_traits(card), **package_a_traits(card, type_line),
                **b1_traits(card, type_line), **walker_card_traits(card, type_line, removal_spec(card)),
                **easy_traits(card, type_line), **foundation_traits(card, type_line), **sds_traits(card, type_line),
                removal_points=(removal_info(card) or {}).get("points", 0.0),
                creature_types=(tuple(t.lower() for t in type_line.split("—", 1)[1].split())
                                if is_creature and "—" in type_line else ())), shown
