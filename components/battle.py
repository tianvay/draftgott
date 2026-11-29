"""Kampfmodell (Stufe 1): zwei Spieler mit 20 Leben spielen abwechselnd gegeneinander.

Ablauf eines Zugs: Untap (eigene Kreaturen enttappen), Draw (entfaellt im allerersten Zug des Spiels), Main 1 (Land,
Zauber ausser Kreaturen ohne Haste), Kampf, Main 2 (Kreaturen ohne Haste), End Phase (z. B. Edgar), danach verfaellt
Schaden an Kreaturen und Pumps bis Rundenende. Welche Zauber gespielt werden, entscheidet dieselbe Auswahl wie im
Goldfish (simulation.best_cast).

Angriff (choose_attackers): alles, wenn sicher Lethal; sonst greift eine Kreatur an, solange kein ungetappter Blocker
sie toetet und ueberlebt; zurueckgehalten wird, wenn sonst der Gegenangriff Lethal waere.
Block (choose_blocks): Blocker toetet und ueberlebt -> Tausch, wenn der Angreifer mindestens so viel Manawert hat ->
Doppel-Block, wenn einer der Blocker ueberlebt -> Chump nur gegen Lethal. Niemand kennt die Handkarten des anderen.
Schaden (resolve_combat): First Strike zuerst, Double Strike in beiden Schritten, Deathtouch (1 Schaden reicht, auch
mit Trample), Trample, Lifelink; ein Angreifer verteilt seinen Schaden so, dass moeglichst viele Blocker sterben.
Flying kann nur von Flying oder Reach geblockt werden, Menace nur von zwei oder mehr Kreaturen.
"""
import itertools
import random
from collections import Counter

from components import i18n
from components.mana import devotion, land_key
from components.mulligan import deal_opening
from components.jace import (JaceState, cast_filter_matches, enter_filter_matches, once_effects,
                             recurring_effects, surveil)
from components.simulation import walker_rank
from components.cards import HEARTWOOD, NEW_PLANET, Card, enters_tapped, token_card
from components.conjure import conjure
from components.simulation import (ANY_COLOR, apply_effects, apply_surveils, best_cast_reduced, choose_land,
                                   cost_reduction, do_cycle, enter_value, enters_prepared, free_spells, hand_form,
                                   omni_ok, filter_pool,
                                   landfall_effects, pay_subsets,
                                   plan_cycle, reduced, resolve_draws, tapped_for_mana, usable_now, use_treasures)
from components.landadvice import colors_of_alts

LIFE = 20
LOTUS = token_card("Lotus")  # Kwia Vigorbloom: {T}, Sacrifice: drei Mana einer Farbe
DRAGON = token_card("Dragon", True, 5, 5, False, kw=("flying",), types=("dragon",))  # Draconic Visitor
BIRD = token_card("Bird", True, 1, 1, False, kw=("flying",), types=("bird",))  # SDS Riku of Many Paths
CYCLE_TURNS = 3  # eigener Zug: fehlt bis Runde 3 ein Land fuer den Landdrop, wird sofort gecycelt
CYCLE_CAP = 6    # Ende des gegnerischen Zugs: nur cyceln, solange Laender auf Feld und Hand unter 6 liegen


BASIC_TYPES = {"plains", "island", "swamp", "mountain", "forest"}
_GY_TYPES = {"creature": "is_creature", "planeswalker": "is_planeswalker", "artifact": "is_artifact",
             "land": "is_land", "instant": "is_instant", "sorcery": "is_instant_sorcery"}


class Creature:
    """Eine Kreatur auf dem Feld (Karte, Schritt des Eintritts, getappt, Schaden, Marken, Pump)."""
    __slots__ = ("card", "entered", "_tapped", "_damage", "_bonus", "pump", "land_source", "attacked", "ramp_pending",
                 "base_card", "dead", "touched", "locked", "prepared",
                 "tpump", "extra", "lifted", "owner", "at_jace", "gy", "dealt", "finality", "ctl", "once", "stun", "gear",
                 "tdraw", "auras", "exile_step", "at_pw", "lasting", "crew", "echo", "light")

    def __init__(self, card, entered=0):
        self.card = card
        self.entered = entered
        self.tapped = False
        self.damage = 0
        self.bonus = 0
        self.pump = 0
        self.dead = False
        self.touched = False  # Schaden durch Deathtouch erhalten
        self.locked = False   # Lock-Aura: greift nicht an, blockt nicht
        self.prepared = bool(card.prepared) and card.prepared[0] in ("enters", "both")
        self.tpump = 0        # Toughness-Pump bis Rundenende (Faehigkeiten)
        self.extra = set()    # verliehene Schluesselwoerter bis Rundenende
        self.lifted = False   # Defender gilt in diesem Zug nicht (Surveillance Phantasm nach einem Surveil)
        self.owner = None     # Besitzer, wenn nicht der Kontrolleur (aus dem Exil gewirkt, Null Summoner)
        self.at_jace = False  # greift in diesem Kampf den Jace-Token an statt den Spieler
        self.gy = None        # Friedhof des Kontrolleurs (Power nach Karten im Friedhof, Winter)
        self.dealt = False    # hat schon Kampfschaden zugefuegt (Ruric Thar verliert dann Hexproof)
        self.finality = False  # Finality-Marke: stirbt sie, wird sie exiliert
        self.ctl = None       # Kontrolleur (Player), fuer Power nach Domain (Fblthp)
        self.once = {}        # Ausloeser "only once each turn": Name -> Schritt, in dem er zuletzt ausgeloest hat
        self.stun = 0         # Stun-Marken (122.1g): statt zu enttappen wird eine entfernt
        self.gear = []        # angelegte Ausruestung (Karten aus p.perms)
        self.tdraw = 0        # bis Rundenende: zieht so viele Karten bei Kampfschaden am Spieler (Lyra, Tolarian)
        self.auras = []       # eigene Auras auf dieser Kreatur (Splinter Twin; Karten aus p.perms)
        self.exile_step = None  # Token-Kopie von Splinter Twin: wird im Endsegment dieses Schritts exiliert
        self.land_source = None  # Hall of Echoes: das Land, das bis Rundenende diese Kopie ist
        self.attacked = None  # Schritt, in dem sie zuletzt angegriffen hat (Hexhaven Dueling Arena)
        self.ramp_pending = 0  # Hexhaven Invigorator: erhaltener Schaden, fuer den noch Laender gesucht werden
        self.base_card = None  # Puppet Crafting: die Artefakt-Karte hinter der belebten Kreatur
        self.at_pw = None     # greift in diesem Kampf diesen echten Planeswalker (Walker) an
        self.lasting = []     # -P/-T bis zum naechsten Zug des Verursachers: (P, T, Verursacher, Schritt)
        self.crew = []        # gecrewtes Fahrzeug: die Kreaturen, die dafuer getappt wurden
        self.echo = False     # Ziel von Lwaxana Troi: ihre Angriffs- und Kampfschaden-Ausloeser doppelt
        self.light = None     # The Inner Light II: Schritt, in dem sie fuer Kampfschaden am Spieler ziehen laesst

    @property
    def damage(self):
        """Markierter Schaden."""
        return self._damage

    @damage.setter
    def damage(self, value):
        """Hexhaven Invigorator: erhaltener Schaden wird gemerkt, bury sucht dafuer Laender."""
        old = getattr(self, "_damage", 0)
        if value > old and self.card.damage_ramp:
            self.ramp_pending = getattr(self, "ramp_pending", 0) + value - old
        self._damage = value

    @property
    def tapped(self):
        return self._tapped

    @tapped.setter
    def tapped(self, value):
        """TRK "Whenever ~ becomes tapped": jedes neue Tappen (Angriff, Crew, Station, Kosten) wird vorgemerkt und in
        tap_check ausgewertet."""
        if value and not getattr(self, "_tapped", False) and self.card.became_tapped:
            ctl = getattr(self, "ctl", None)
            if ctl is not None and self.card.became_tapped[0] == "counter_boost":  # Brad Boimler: bis Rundenende
                ctl.counter_boost = ctl.now
            elif ctl is not None:
                ctl.tap_queue.append(self)
        self._tapped = value

    @property
    def bonus(self):
        """+1/+1-Marken."""
        return self._bonus

    @bonus.setter
    def bonus(self, value):
        """Yoshimaru, Beloved Companion (614.1, auch "enters with", 122.6): kommen Marken auf eine eigene Kreatur,
        kommt eine mehr dazu; ebenso in dem Zug, in dem Brad Boimler getappt wurde (eigener Ersatzeffekt)."""
        old = getattr(self, "_bonus", 0)
        ctl = getattr(self, "ctl", None)
        if value > old and ctl is not None:
            value = old + (value - old) * 2 ** sum(1 for c in ctl.creatures if c.card.mbenga and not c.dead)  # M'Benga
            value += any(c.card.counter_plus_one and not c.dead for c in ctl.creatures) + counter_boost(ctl)
        self._bonus = value

    @property
    def power(self):
        base = self.card.power + self.bonus + self.pump
        if self.card.gy_power and self.gy is not None:
            base += sum(1 for g in self.gy if any(getattr(g, _GY_TYPES[t], False) for t in self.card.gy_power))
        if self.card.treasure_pump and self.ctl is not None:  # Grand Nagus Zek
            base += self.ctl.treasures
        if self.card.officer_token_power and self.ctl is not None:  # Academy Instructor
            base += self.card.officer_token_power * sum(1 for c in self.ctl.creatures if c.card.is_token and not c.dead
                                                        and "officer" in c.card.creature_types)
        if self.card.artifact_count_power and self.ctl is not None:  # Collective Drone
            base += sum(1 for c in self.ctl.creatures if c.card.is_artifact and not c.dead)
        if self.card.domain_power and self.ctl is not None:
            base += len({t for land in self.ctl.lands for t in land.land_types} & BASIC_TYPES)
        if self.card.snw and self.ctl is not None:  # Strange new worlds: Power = verschieden benannte Laender
            base += sum(a[1] for a in self.card.snw if a[0] == "pt") * snw_x(self.ctl)
        base += self._threshold() + sum(g.equip[1] for g in self.gear) + self._emblem(1) \
            - sum(d[0] for d in self.lasting) + self._gy_power() + self._token_bonus() + self._goyf() \
            + sum(a.aura_pump[0] for a in self.auras if a.aura_pump)
        p = self.ctl
        if p is not None and (self.card.cond_static or (p.statics or _statics(p))[0]):  # selten: nur dann rechnen
            base += sum(s[2] for s in self._cond())
        if self.card.lib_creature_minus and p is not None:  # Avoided Stairwurm
            base -= sum(1 for c in p.library if c.is_creature)
        if self.card.legend_colors_pt and p is not None:  # SDS Sisay, Weatherlight Captain
            base += legend_colors(p, self)
        return base

    @property
    def toughness(self):
        out = self.card.toughness + self.bonus + self.tpump + self._threshold() + sum(g.equip[2] for g in self.gear) \
            + self._emblem(2) - sum(d[1] for d in self.lasting) + (self._goyf() + 1 if self.card.goyf else 0) \
            + sum(a.aura_pump[1] for a in self.auras if a.aura_pump)
        p = self.ctl
        if self.card.treasure_pump and p is not None:
            out += p.treasures
        if self.card.snw and p is not None:
            out += sum(a[2] for a in self.card.snw if a[0] == "pt") * snw_x(p)
        if p is not None and (self.card.cond_static or (p.statics or _statics(p))[0]):
            out += sum(s[3] for s in self._cond())
        if self.card.lib_creature_minus and p is not None:
            out -= sum(1 for c in p.library if c.is_creature)
        if self.card.legend_colors_pt and p is not None:
            out += legend_colors(p, self)
        return out

    def _cond(self):
        """Bedingte statische Faehigkeiten, die gerade fuer diese Kreatur gelten: eigene ("self") und von eigenen
        Kreaturen und Permanents ("team", Thornfist Striker), z. B. Infusion oder "as long as you control another
        Goblin"."""
        p = getattr(self, "ctl", None)
        if p is None:
            return ()
        own = self.card.cond_static
        team = (p.statics or _statics(p))[0]
        if not own and not team:
            return ()
        out = [s for s in own if s[1] == "self" and _cond_met(p, s[0], self)]
        for src, card in team:
            if src is None or not src.dead:
                out += [s for s in card.cond_static if (s[1] == "team" or (s[1] == "others" and src is not self)
                                                        or (s[1] == "artifact" and self.card.is_artifact))
                        and _cond_met(p, s[0], src)]
        return out

    def _gy_power(self):
        """Threshold +N/+0 (Theorix Metamage) und +N/+0 je volle 7 Karten im Friedhof (Dark Matter Manipulator)."""
        if self.ctl is None:
            return 0
        n = len(self.ctl.graveyard)
        out = self.card.threshold_power if n >= 7 else 0
        if self.card.gy_step_power:
            step, k = self.card.gy_step_power
            out += (n // step) * k
        return out

    def _goyf(self):
        """Tarmogoyf: Kartentypen unter den Karten in allen Friedhoefen (Toughness eins mehr)."""
        if not self.card.goyf or self.ctl is None:
            return 0
        cards = list(self.ctl.graveyard) + (list(self.ctl.opponent.graveyard) if self.ctl.opponent is not None else [])
        types = set()
        for c in cards:
            types |= {t for t, flag in (("artifact", c.is_artifact), ("creature", c.is_creature),
                                         ("enchantment", c.is_enchantment), ("instant", c.is_instant),
                                         ("sorcery", c.is_instant_sorcery and not c.is_instant),
                                         ("land", c.is_land), ("planeswalker", c.is_planeswalker)) if flag}
        return len(types)

    def _token_bonus(self):
        """Gideon's Memorial: eigene Kreatur-Token +N/+0."""
        if not self.card.is_token or self.ctl is None:
            return 0
        return sum(c.token_pump for c in self.ctl.perms) + sum(c.card.token_pump for c in self.ctl.creatures
                                                             if not c.dead)

    def _emblem(self, i):
        """Emblem "Creatures you control get +N/+N" (Ajani Resolute, 114.4)."""
        if self.ctl is None:
            return 0
        return sum(em[i] for em in self.ctl.emblems if em[0] == "team")

    @property
    def dmg(self):
        """Kampfschaden, den die Kreatur zuweist (510.1a): Power, mit Ghalta the Immovable beim Kontrolleur die
        Toughness, wenn sie groesser ist."""
        power, tough = self.power, self.toughness
        if power < 0 and self.card.abs_damage:  # Loot, the Anomaly
            power = -power
        if tough > power and self.ctl is not None and any(c.card.toughness_damage and not c.dead
                                                          for c in self.ctl.creatures):
            power = tough
        if power > 0 and self.ctl is not None:  # Searing Soloist, Torbran (Kampfschaden trifft nur den Gegner)
            power += red_bonus(self.ctl, self.card)
        return power

    def _threshold(self):
        """Threshold: +N/+N ab 7 Karten im Friedhof des Kontrolleurs (Void Extrapolator)."""
        if self.card.threshold_bonus and self.ctl is not None and len(self.ctl.graveyard) >= 7:
            return self.card.threshold_bonus
        return 0

    def has(self, keyword):
        """Eigene und verliehene Schluesselwoerter, dazu bedingte: nur im eigenen Zug (Skilled Battlecarver), nach
        Schaden ausserhalb des Kampfs am Gegner (Whiplash Wordsmith) und von anderen eigenen Kreaturen verliehene
        (Ghalta: Trample, Saheeli: Haste fuer Thopter, Vigorbloom Vanguard: Vigilance mit +1/+1-Marke)."""
        if keyword in self.card.kw or keyword in self.extra:
            return True
        if keyword == "indestructible" and self.once.get("indestructible_counter"):  # SDS Drivnod (122.1b)
            return True
        p = self.ctl
        if p is None:
            return False
        card = self.card
        if keyword in card.own_turn_kw and p.turn_start == p.now:
            return True
        if any(keyword in g.equip_kw for g in self.gear):  # Medic's Kitesail
            return True
        if any(keyword in a.aura_kw for a in self.auras):  # eigene Aura (Ferocity of the Hunt)
            return True
        if keyword in card.threshold_kw and len(p.graveyard) >= 7:  # Theorix Metamage
            return True
        if keyword == "vigilance" and card.jace_vigilance and (  # Mind Meanderer
                jace_present(p) or any(w.card.is_jace for w in p.walkers)):
            return True
        if card.is_token and (any(keyword in c.token_kw for c in p.perms)  # Gideon's Memorial
                              or any(keyword in c.card.token_kw for c in p.creatures if not c.dead)):
            return True
        if keyword in card.noncombat_kw and p.dealt_direct > p.direct_mark:
            return True
        st = p.statics or _statics(p)
        if (card.cond_static or st[0]) and any(keyword in s[4] for s in self._cond()):  # Bolg's Company, Thornfist
            return True
        if self.bonus > 0 and st[1] and any(keyword in kws for src, kws in st[1]
                                            if src is None or not src.dead):  # Training Regimen
            return True
        if any(keyword in card.team_kw_all for card in p.perms):  # Ajani's Anguish
            return True
        for c in p.creatures:
            if c.dead:
                continue
            other = c.card
            if keyword in other.team_kw_all:  # Samut: "Creatures you control have haste" (auch sie selbst)
                return True
            if c is not self and keyword in other.team_kw:
                return True
            if keyword == "unblockable" and other.small_unblockable and (self.power <= 1 or self.toughness <= 1):
                return True  # Tetsuko Umezawa, Fugitive
            if keyword == "haste" and other.counter_haste and c is not self and self.bonus > 0:
                return True  # Gallia
            if keyword == "haste" and other.type_haste and other.type_haste in card.creature_types:
                return True
            if keyword == "vigilance" and other.counter_vigilance and self.bonus > 0:
                return True
        return False

    def copy(self):
        c = Creature(self.card, self.entered)
        for attr in ("tapped", "damage", "bonus", "pump", "dead", "touched", "locked", "prepared", "tpump",
                     "lifted", "at_jace"):
            setattr(c, attr, getattr(self, attr))
        c.extra = set(self.extra)
        c.owner = self.owner
        c.gy = self.gy
        c.ctl = self.ctl
        c.dealt = self.dealt
        c.once = dict(self.once)
        c.stun, c.gear, c.tdraw = self.stun, list(self.gear), self.tdraw
        c.auras, c.exile_step = list(self.auras), self.exile_step
        c.at_pw, c.lasting = self.at_pw, list(self.lasting)
        c.land_source, c.attacked, c.base_card = self.land_source, self.attacked, self.base_card
        c.echo, c.light = self.echo, self.light
        return c

    def label(self):
        return f"{self.card.name} ({self.power}/{self.toughness})"


class TrackedList(list):
    """Liste, die bei jeder Aenderung den Zwischenspeicher ihres Spielers (Player.statics) loescht."""
    __slots__ = ("owner",)

    def __init__(self, items=(), owner=None):
        super().__init__(items)
        self.owner = owner


def _tracked(name):
    base = getattr(list, name)

    def method(self, *args):
        if self.owner is not None:
            self.owner.statics = None
        return base(self, *args)
    method.__name__ = name
    return method


for _name in ("append", "extend", "insert", "remove", "pop", "clear", "sort", "reverse", "__setitem__",
              "__delitem__", "__iadd__", "__imul__"):
    setattr(TrackedList, _name, _tracked(_name))


def _statics(p):
    """Zwischengespeichert in p.statics, bis sich Kreaturen oder Permanents aendern (TrackedList): (Quellen mit
    Team-Statik [(Kreatur oder None, Karte)], Quellen mit Schluesselwoertern fuer Kreaturen mit Marke
    [(Kreatur oder None, kw)])."""
    cards = [(c, c.card) for c in p.creatures] + [(None, x) for x in p.perms if isinstance(x, Card)]
    p.statics = ([(c, card) for c, card in cards if any(st[1] in ("team", "others", "artifact")
                                                         for st in card.cond_static)],
                 [(c, card.counter_kw) for c, card in cards if card.counter_kw])
    return p.statics


def red_bonus(p, card, foe=True):
    """Mehr Schaden einer roten Quelle von p (614.1a): Searing Soloist +1 an jedes Ziel, SDS Torbran +2 an einen Gegner
    oder sein Permanent (foe). Mehrere Ersetzungen addieren sich in jeder Reihenfolge (616.1)."""
    if "R" not in colors_of_alts(card.alts):
        return 0
    alive = [c for c in p.creatures if not c.dead]
    return (1 if any(c.card.red_plus_one for c in alive) else 0) \
        + (2 * sum(1 for c in alive if c.card.red_plus_two) if foe else 0)


def perpetual_pump(c, pw, tw):
    """Perpetuell +P/+T (Alchemy): die Karte selbst aendert sich, auch in Friedhof und Hand."""
    c.card = c.card._replace(power=c.card.power + pw, toughness=c.card.toughness + tw)


def library_to_graveyard(p):
    """Karten kamen aus der Bibliothek in den Friedhof (Mill, Surveil): Zimone wird prepared."""
    for c in p.creatures:
        if not c.dead and c.card.prepared and c.card.prepared[0] == "mill":
            c.prepared = True


def end_step_discards(players, e):
    """Beginn des Endsegments: mit Seek geholte Karten (Killian) werden abgeworfen, wenn sie noch auf der Hand sind."""
    for p in players:
        gone = []
        for card in p.seek_discard:
            if any(h is card for h in p.hand):
                p.hand.remove(card)
                p.graveyard.append(card)
                gone.append(card)
        p.seek_discard = []
        if gone:
            e["events"].append(i18n.t("{p}: wirft ab (Seek): {x2}", p=i18n.t(p.name), x2=', '.join(c.name for c in gone)))
            discarded(p, e, gone)


def static_sources(p):
    """(Kreatur oder None, Karte) fuer alle lebenden eigenen Kreaturen und Nichtkreatur-Permanents mit Karte."""
    out = [(c, c.card) for c in p.creatures if not c.dead]
    return out + [(None, x) for x in p.perms if isinstance(x, Card)]


def _cond_met(p, cond, src):
    """Bedingung einer bedingten Statik fuer die Quelle src (Kreatur oder None)."""
    kind = cond[0]
    if kind == "gained":  # Infusion: in diesem Zug Leben gewonnen
        return p.gained > 0
    if kind == "always":  # Station-Stufe erreicht (Lumen-Class Frigate)
        return True
    if kind == "another":  # "as long as you control another Goblin"
        return any(c is not src and not c.dead and cond[1] in c.card.creature_types for c in p.creatures)
    if kind == "gy_creatures":
        return sum(1 for c in p.graveyard if c.is_creature) >= cond[1]
    if kind == "growth":  # SOS Comforting Counsel: ("growth", N, Name) - Wachstumsmarken der Verzauberung
        return getattr(p, "sos_growth", {}).get(cond[2], 0) >= cond[1]
    return False


def ward_of(c):
    """Ward der Kreatur (702.21): eigenes oder von Ausruestung/Aura verliehenes ("has ward {N}")."""
    if c.card.ward:
        return c.card.ward
    n = max([g.grant_ward for g in c.gear] + [a.grant_ward for a in c.auras] + [0])
    return ("mana", n) if n else ()


def _defender_ok(c):
    """Defender gilt nicht: nach einem Surveil (Surveillance Phantasm) oder mit Ghalta the Immovable auf dem Feld."""
    return c.lifted or (c.ctl is not None and any(x.card.defender_attack and not x.dead for x in c.ctl.creatures))


def legend_colors(p, src):
    """SDS Sisay: Farben unter den anderen eigenen legendaeren Permanents (Kreaturen, Planeswalker, andere Permanents;
    Farbe aus den Manakosten, 105.2). Laender und Token ohne Manakosten sind farblos."""
    cards = [c.card for c in p.creatures if c is not src and not c.dead and c.card.legendary]
    cards += [w.card for w in p.walkers if w.card.legendary]
    cards += [x for x in p.perms if isinstance(x, Card) and x.legendary]
    return len({col for card in cards for _g, cols in card.alts for col, _n in cols})


def can_attack(c, step):
    return (not c.tapped and not c.dead and not c.locked and (not c.card.defender or _defender_ok(c)) and c.dmg > 0
            and (c.entered < step or c.card.haste or c.has("haste")))


def can_block(blocker, attacker):
    if blocker.tapped or blocker.dead or blocker.locked or attacker.has("unblockable") or blocker.card.cant_block \
            or "cant_block_turn" in blocker.extra:  # La'An: "can't block this turn"
        return False
    if attacker.card.evade_artifact and blocker.card.is_artifact:  # Species 8472
        return False
    walk = attacker.card.landwalk  # 702.14c: unblockbar, solange der Verteidiger ein Land dieses Typs hat (Thada Adel)
    if walk and blocker.ctl is not None and any(walk in land.land_types for land in blocker.ctl.lands):
        return False
    if attacker.card.evade_power and blocker.power <= attacker.card.evade_power:  # Cold-Blooded Crew
        return False
    if attacker.has("fear") and not (blocker.card.is_artifact or "B" in colors_of_alts(blocker.card.alts)):
        return False  # 702.36b: nur Artefaktkreaturen und schwarze Kreaturen blocken
    return not attacker.has("flying") or blocker.has("flying") or blocker.has("reach")


# ---------------------------------------------------------------------------------------------------------------------
# Schaden
# ---------------------------------------------------------------------------------------------------------------------

def _deals_in(c, first_step):
    fs = c.has("first strike") or c.has("double strike")
    return (fs or c.has("double strike")) if first_step else (not c.has("first strike") or c.has("double strike"))


def _lethal_need(blocker, deathtouch):
    left = blocker.toughness - blocker.damage
    return min(1, left) if deathtouch else max(0, left)


def resolve_combat(pairs):
    """Kampfschaden fuer [(Angreifer, [Blocker])]. Veraendert Schaden und dead der Kreaturen.
    Gibt {"player": Schaden am Verteidiger, "jace": Schaden am Jace-Token (Angreifer mit at_jace), "lifelink_attacker",
    "lifelink_defender", ...} zurueck."""
    out = {"player": 0, "jace": 0, "lifelink_attacker": 0, "lifelink_defender": 0, "to_player": {},
           "lifelink_events_attacker": 0, "lifelink_events_defender": 0, "pw": {}}
    for first_step in (True, False):
        hits = []  # (Ziel-Kreatur, Schaden, Deathtouch)
        for att, blockers in pairs:
            if not att.dead and _deals_in(att, first_step) and att.dmg > 0:
                if not blockers or any(not b.dead for b in blockers) or att.has("trample"):
                    att.dealt = True
                power, dt = att.dmg, att.has("deathtouch")
                if not blockers:
                    _hit_player(out, att, power)
                else:
                    alive = sorted((b for b in blockers if not b.dead), key=lambda b: (b.toughness - b.damage,))
                    rest = power
                    for b in alive:
                        give = min(rest, _lethal_need(b, dt))
                        if give > 0:
                            hits.append((b, give, dt))
                            rest -= give
                    if rest > 0:
                        if att.has("trample") or not alive:
                            if att.has("trample"):
                                _hit_player(out, att, rest)
                        else:
                            hits.append((alive[-1], rest, dt))
                if att.has("lifelink"):
                    out["lifelink_attacker"] += power
                    out["lifelink_events_attacker"] += 1
            for b in blockers:
                if not b.dead and not att.dead and _deals_in(b, first_step) and b.dmg > 0:
                    b.dealt = True
                    hits.append((att, b.dmg, b.has("deathtouch")))
                    if b.has("lifelink"):
                        out["lifelink_defender"] += b.dmg
                        out["lifelink_events_defender"] += 1
        for target, amount, dt in hits:
            target.damage += amount
            target.touched = target.touched or dt
        for att, blockers in pairs:
            for c in [att] + list(blockers):
                if not c.dead and (c.damage >= c.toughness or (c.touched and c.damage > 0)) \
                        and not c.has("indestructible"):  # 702.12b
                    c.dead = True
    return out


def _hit_player(out, att, amount):
    if att.at_pw is not None:  # 120.3c: Schaden an einem Planeswalker nimmt Loyalty
        slot = out["pw"].setdefault(id(att.at_pw), [att.at_pw, 0])
        slot[1] += amount
    elif att.at_jace:
        out["jace"] += amount
    else:
        out["player"] += amount
        out["to_player"][id(att)] = out["to_player"].get(id(att), 0) + amount


def outcome(attacker, blockers):
    """(Angreifer stirbt, [Blocker sterben]) fuer einen Kampf, ohne die Kreaturen zu veraendern."""
    a, bs = attacker.copy(), [b.copy() for b in blockers]
    resolve_combat([(a, bs)])
    return a.dead, [b.dead for b in bs]


def _value(c):
    return (c.card.mv, c.power + c.toughness)


# ---------------------------------------------------------------------------------------------------------------------
# Entscheidungen
# ---------------------------------------------------------------------------------------------------------------------

def choose_jace_attackers(attackers, defender, blockers):
    """Angreifer auf den Jace-Token des Verteidigers: nicht bei Lethal auf den Spieler; sonst die schwaechsten
    Angreifer, gerade so viele, dass Jace (auch nach bestmoeglichem Block) unter 3 Loyalty faellt bzw. stirbt.
    Reicht das nicht, greifen alle den Spieler an."""
    loyalty = defender.jace.loyalty
    if loyalty <= 0 or not attackers or max_through(attackers, blockers) >= defender.life:
        return []
    need = loyalty if loyalty < 3 else loyalty - 2
    if tomik(defender):  # hoechstens ein Angreifer: der schwaechste, der reicht, sonst keiner
        single = [a for a in attackers if max_through([a], blockers) >= need]
        return [min(single, key=lambda a: (a.dmg, a.toughness, a.card.mv))] if single else []
    picked = []
    for a in sorted(attackers, key=lambda a: (a.dmg, a.toughness, a.card.mv)):
        picked.append(a)
        if max_through(picked, blockers) >= need:
            return picked
    return []


def choose_walker_attackers(attackers, defender, blockers):
    """Echte Planeswalker des Verteidigers greifen wir immer an, mit so wenig Schaden wie noetig: je Planeswalker
    (hoechster Manawert zuerst) der kleinste einzelne Angreifer, der ihn sicher toetet, sonst die schwaechsten, bis es
    reicht; toetet ihn nicht einmal alles Uebrige, greift alles Uebrige ihn an. Nicht bei Lethal auf den Spieler.
    Gibt [(Angreifer, Walker)] zurueck."""
    walkers = [w for w in defender.walkers if w.loyalty > 0]
    if not walkers or not attackers or max_through(attackers, blockers) >= defender.life:
        return []
    free, out = list(attackers), []
    for w in sorted(walkers, key=lambda w: (-w.card.mv, -w.loyalty)):
        if not free:
            break
        order = sorted(free, key=lambda a: (a.dmg, a.toughness, a.card.mv))
        single = next((a for a in order if max_through([a], blockers) >= w.loyalty), None)
        if single is not None:
            picked = [single]
        elif tomik(defender):  # Tomik: nur einer, dann der staerkste
            picked = [order[-1]]
        else:
            picked = []
            for a in order:
                picked.append(a)
                if max_through(picked, blockers) >= w.loyalty:
                    break
        for a in picked:
            free.remove(a)
            out.append((a, w))
    return out


def tomik(p):
    """Tomik, Orzhov Lawmage: hoechstens eine Kreatur greift jeden Planeswalker von p an."""
    return any(c.card.tomik_guard and not c.dead for c in p.creatures) or any(c.tomik_guard for c in p.perms)


def max_through(attackers, blockers):
    """Schaden, der bei bestmoeglichem Blocken mindestens durchkommt (gierige Naeherung, ohne Kampftricks)."""
    free = [b for b in blockers if not b.tapped and not b.dead]
    total = 0
    for a in sorted(attackers, key=lambda a: -a.dmg * (2 if a.has("double strike") else 1)):
        dmg = a.dmg * (2 if a.has("double strike") else 1)
        cands = sorted((b for b in free if can_block(b, a)),
                       key=lambda b: (b.has("flying") or b.has("reach"), -b.toughness))
        need = 2 if a.has("menace") else 1
        if len(cands) < need:
            total += dmg
            continue
        used = cands[:need]
        for b in used:
            free.remove(b)
        if a.has("trample"):
            absorb = sum(1 if a.has("deathtouch") else max(0, b.toughness - b.damage) for b in used)
            total += max(0, dmg - absorb)
    return total


def _eats(blocker, attacker):
    if not can_block(blocker, attacker) or attacker.has("menace"):
        return False
    a_dead, b_dead = outcome(attacker, [blocker])
    return a_dead and not b_dead[0]


def choose_attackers(mine, theirs, their_life, my_life, step):
    """Angreifer nach den Regeln oben (Lethal, keine Kreatur ohne Not opfern, Gegenangriff beachten)."""
    cand = [c for c in mine if can_attack(c, step)]
    if not cand:
        return []
    blockers = [b for b in theirs if not b.tapped and not b.dead]
    if max_through(cand, blockers) >= their_life:
        return _not_alone(cand)
    attack = [c for c in cand if not any(_eats(b, c) for b in blockers)]
    their_attackers = [t for t in theirs if not t.dead and (not t.card.defender or _defender_ok(t)) and t.dmg > 0]

    def crack_back(attack_set):
        home = [c for c in mine if not c.dead and not c.tapped and (c not in attack_set or c.has("vigilance"))]
        return max_through(their_attackers, home)

    if crack_back([]) < my_life:  # nur zurueckhalten, wenn es den Gegenangriff wirklich aufhaelt
        while attack and crack_back(attack) >= my_life:
            attack.remove(min(attack, key=lambda c: (c.dmg, c.toughness)))
    return _not_alone(attack)


def _not_alone(attack):
    """506.5: eine Kreatur mit "can't attack alone" (Pet Sehlat) greift nicht als einzige an."""
    if len(attack) == 1 and attack[0].card.cant_attack_alone:
        return []
    return attack


def choose_blocks(attackers, defenders, life):
    """Blocker je Angreifer: [(Angreifer, [Blocker])] in der Reihenfolge der Angreifer."""
    free = [d for d in defenders if not d.tapped and not d.dead]
    plan = {id(a): [] for a in attackers}
    order = sorted(attackers, key=lambda a: (-a.dmg, -a.toughness))
    for a in order:
        cands = [b for b in free if can_block(b, a)]
        if not a.has("menace"):
            good = [b for b in cands if outcome(a, [b]) == (True, [False])]
            if good:
                pick = min(good, key=_value)
                plan[id(a)] = [pick]
                free.remove(pick)
                continue
            trade = [b for b in cands if outcome(a, [b]) == (True, [True]) and a.card.mv >= b.card.mv]
            if trade:
                pick = min(trade, key=_value)
                plan[id(a)] = [pick]
                free.remove(pick)
                continue
        pairs = []
        for b1, b2 in itertools.combinations(cands, 2):
            a_dead, deads = outcome(a, [b1, b2])
            if a_dead and not all(deads):
                pairs.append((sum(x.card.mv for x in (b1, b2)), b1, b2))
        if pairs:
            _v, b1, b2 = min(pairs, key=lambda p: (p[0], _value(p[1]), _value(p[2])))
            plan[id(a)] = [b1, b2]
            free.remove(b1)
            free.remove(b2)

    def incoming():
        copies = [(a.copy(), [b.copy() for b in plan[id(a)]]) for a in attackers]
        return resolve_combat(copies)["player"]

    while incoming() >= life:  # Chump-Block nur gegen Lethal
        open_ = [a for a in order if not plan[id(a)]]
        done = False
        for a in open_:
            cands = sorted((b for b in free if can_block(b, a)), key=_value)
            need = 2 if a.has("menace") else 1
            if len(cands) >= need:
                plan[id(a)] = cands[:need]
                for b in cands[:need]:
                    free.remove(b)
                done = True
                break
        if not done:
            break
    return [(a, plan[id(a)]) for a in attackers]


# ---------------------------------------------------------------------------------------------------------------------
# Spieler und Spiel
# ---------------------------------------------------------------------------------------------------------------------

class Walker:
    """Ein echter Planeswalker auf dem Feld: kommt mit seiner aufgedruckten Loyalty (306.5b), eine Loyalty-Faehigkeit
    pro Zug (606.3)."""
    __slots__ = ("card", "entered", "loyalty", "used")

    def __init__(self, card, entered=0):
        self.card = card
        self.entered = entered
        self.loyalty = card.loyalty_start
        self.used = False

    def label(self):
        return f"{self.card.name} (Loyalty {self.loyalty})"


class Graveyard(list):
    """Friedhof eines Spielers: kommt eine Karte wie Paradox Kraken hinein (egal woher), beschwoert sie ihre Karte
    auf die Hand des Besitzers. Verlassen Karten den Friedhof, zaehlt owner.gy_left mit (TRK "Whenever one or more
    cards leave your graveyard", ausgewertet in gy_leave_check)."""
    __slots__ = ("owner",)

    def __init__(self, items=(), owner=None):
        super().__init__(items)
        self.owner = owner

    def _arrived(self, cards):
        if self.owner is None:
            return
        for c in cards:
            if getattr(c, "gy_conjure", ""):
                new = conjure(c.gy_conjure)
                if new is not None:
                    self.owner.hand.append(new)

    def append(self, card):
        super().append(card)
        self._arrived([card])

    def extend(self, cards):
        cards = list(cards)
        super().extend(cards)
        self._arrived(cards)

    def insert(self, i, card):
        super().insert(i, card)
        self._arrived([card])

    def __iadd__(self, cards):
        self.extend(cards)
        return self

    def _left(self, n=1):
        if self.owner is not None and n:
            self.owner.gy_left = getattr(self.owner, "gy_left", 0) + n

    def remove(self, x):
        super().remove(x)
        self._left()

    def pop(self, *args):
        out = super().pop(*args)
        self._left()
        return out

    def clear(self):
        n = len(self)
        super().clear()
        self._left(n)

    def __delitem__(self, key):
        before = len(self)
        super().__delitem__(key)
        self._left(before - len(self))


def _set_graveyard(self, value):
    self._graveyard = Graveyard(value, self)


def _set_tracked(attr):
    def setter(self, value):
        self.statics = None
        setattr(self, attr, TrackedList(value, self))
    return setter


def _set_drawn(self, value):
    """Player.drawn zaehlt jede gezogene Karte (alle Wege ziehen darueber); SDS Sheoldred loest je Karte aus."""
    delta = value - self.__dict__.get("_drawn", 0)
    self._drawn = value
    if delta > 0 and "_creatures" in self.__dict__:
        draw_triggers(self, delta)


def draw_triggers(p, n):
    """p zog n Karten: Sheoldred, the Apocalypse - eigene geben je Karte Leben, die des Gegners kosten je Karte Leben
    (jede Sheoldred loest einzeln aus)."""
    own = [c.card.draw_life for c in p.creatures if c.card.draw_life and not c.dead]
    if own:
        gain_life(p, sum(own) * n, events=len(own) * n)
    foe = p.opponent
    if foe is not None:
        loss = sum(c.card.opp_draw_loss for c in foe.creatures if c.card.opp_draw_loss and not c.dead)
        p.life -= loss * n


class Player:
    creatures = property(lambda self: self._creatures, _set_tracked("_creatures"))
    drawn = property(lambda self: self._drawn, _set_drawn)
    perms = property(lambda self: self._perms, _set_tracked("_perms"))
    statics = None  # Zwischenspeicher fuer _statics
    graveyard = property(lambda self: self._graveyard, _set_graveyard)

    def __init__(self, name, cards, mulligan=True, min_hand=5, never_concede=False):
        self.name = name
        hand, library, mulls, _reasons = deal_opening(cards, mulligan, min_hand, keep_at_min=never_concede)
        self.lost = hand is None
        self.hand, self.library = (hand or []), (library or [])
        self.opening = list(self.hand)
        self.mulls = mulls
        self.lands, self.creatures, self.perms = [], [], []
        self.gy_left, self.gy_seen = 0, 0  # Karten, die den Friedhof verlassen haben / davon schon ausgewertet
        self.graveyard = []
        self.overflow_used = None  # Overflow Submatrix: in diesem Zug schon genutzt (Zugnummer)
        self.vehicles = []  # Fahrzeuge: {"card", "since" (Schritt), "crewed" (Creature oder None), "tapped"}
        self.stations = []  # Station-Karten: {"card", "live" (Karte im Spiel), "since", "charge", "creature"}
        self.life = LIFE
        self.open = []        # ungetapptes Mana nach dem eigenen Zug (fuer Instants und Flash im Zug des Gegners)
        self.dealt_combat = 0  # Kampfschaden am Gegner
        self.dealt_direct = 0  # direkter Schaden am Gegner (Burn, Landfall, "any target")
        self.deaths = 0        # gestorbene eigene Kreaturen
        self.cast_count = 0   # im eigenen Zug gewirkte Zauber (fuer Edgar)
        self.treasures = 0    # Treasure-Token
        self.jace = JaceState()  # Jace-Token (Empower Jace), unangreifbar
        self.jace.graveyard = self.graveyard
        self.jace_perms = []  # Permanents mit wiederkehrendem Empower: (Karte, Schritt des Eintritts)
        self.surveilled = False  # in diesem Zug gesurveilt (Surveillance Phantasm)
        self.no_hand_limit = False  # Deep Space Scan: kein Handlimit am Ende dieses Zugs
        self.sagas = []       # Sagas im Spiel: {"card", "lore", "exiled" (All Good Things), "temp" (Measure of a Man)}
        self.clues = 0        # Clue-Token (Investigate): {2}, opfern: eine Karte ziehen
        self.foods = 0        # Food-Token: {2}, {T}, opfern: 3 Leben (TRK)
        self.under_attack = False  # eine gegnerische Kreatur greift gerade an (Red Alert!, Guidance Failure)
        self.gained = 0       # in diesem Zug gewonnenes Leben (Enlightened Confidant)
        self.next_pw = 0      # der naechste Planeswalker-Zauber kostet {N} weniger (Sparks Ablaze)
        self.seek_discard = []  # mit Seek geholte Karten, die im naechsten Endsegment abgeworfen werden (Killian)
        self.verse = {}       # Vers-Marken je Aria of Flame (id der Karte)
        self.exiled = []      # vom Gegner exilierte Karten, die wir ab Threshold wirken duerfen (Null Summoner)
        self.exiled_from = None  # Besitzer dieser Karten (der Gegner)
        self.opponent = None  # der andere Spieler (Thalia: Steuer auf unsere Zauber)
        self.next_x = 0       # X der naechsten Kreatur, die gewirkt ins Spiel kommt (Fblthp)
        self.now = 0          # aktueller Schritt (fuer Token aus Faehigkeiten)
        self.turn_start = 0   # Schritt, in dem unser letzter Zug begann (Token mit {T} erst danach nutzbar)
        self.direct_mark = 0  # dealt_direct zu Beginn des aktuellen Zugs ("noncombat damage this turn")
        self.deaths_mark = 0  # deaths zu Beginn des aktuellen Zugs ("creatures died this turn")
        self.noncreature_cast = False  # in diesem Zug schon einen Nichtkreatur-Zauber gewirkt (Traxos)
        self.ward_budget = 0  # in der Main Phase fuer Ward eingeplantes Mana (mit dem Zauber bezahlt)
        self.ward_pool = None  # beim Planen der Main Phase: Mana des Zugs fuer die Ward-Pruefung
        self.impulse = []     # Karten im Exil, die wir spielen duerfen: (Karte, letzter eigener Zug)
        self.combat_impulse = []  # im Kampf exiliert, in Main 2 spielbar (Kirk, Commanding Officer)
        self.cube_exiled = []  # Borg Cube: exilierte Kreaturenkarten (Karte, Besitzer) zum Assimilieren
        self.tap_queue = []   # getappte Kreaturen mit "becomes tapped"-Ausloeser (TRK)
        self.missions = []    # Quest-Missionen im Spiel: {"card": eigenes Objekt in perms, "quest": Marken}
        self.gear_step = None  # Zug, in dem ein Equipment oder Raumschiff unter unserer Kontrolle ins Spiel kam (Sulu)
        self.own_turns = 0    # Zahl der eigenen Zuege bisher
        self.drawn = 0        # gezogene Karten insgesamt (Lyra, Tolarian Archangel)
        self.phased_single = []  # einzeln ausgephaste Kreaturen (Talon Gates), phasen im eigenen Untap ein
        self.drawn_mark = 0   # drawn zu Beginn des aktuellen Zugs
        self.extra_lands = 0  # zusaetzliche Landdrops in diesem Zug (Way of the Paradox)
        self.counter_boost = None  # Brad Boimler: Schritt, in dem er getappt wurde (bis Rundenende eine Marke mehr)
        self.kira_join = None  # Kira Nerys: waehrend unseres Angriffs angreifend gekommene Kreaturen
        self.worf_taps = (None, 0, ())  # Worf: (Schritt, getappte Clues, getappte Artefakte) in diesem Zug
        self.life_mark = LIFE  # Leben zu Beginn des laufenden Zugs (Gul Dukat: in diesem Zug verlorenes Leben)
        self.kobayashi = []  # Kobayashi Maru Scenario im Spiel: {"card": eigenes Objekt in perms, "used": Modi}
        self.dilemmas_turn = 0  # in diesem Zug gefaced Dilemmas (Captain Benjamin Sisko)
        self.naked_turn = None  # The Naked Time II: Schritt, in dem kommende Kreaturen Marke und Haste bekommen
        self.prevent_turn = None  # The Needs of the Many: Schritt, in dem aller Schaden an uns verhindert wird
        self.bones_back = []  # Bones McCoy: Karten, die im naechsten Endsegment mit Marke zurueckkommen
        self.stolen = []  # Worf, Intelligence Contractor: bis Rundenende uebernommene Kreaturen
        self.phased = None  # The City on the Edge of Forever: ausgephaste Objekte (702.26) bis der Human-Token geht
        self.gwyn_revert = []  # Gwyndala: (Kopie, Equipment-Token) bis Rundenende
        self.lwax = []  # Lwaxana Troi: (Lwaxana, Ziel), solange sie getappt bleibt
        self.explosives = []  # Engineered Explosives im Spiel: {"card", "charge", "since"}
        self.peace = []  # Peace in Our Time im Spiel: {"card": eigenes Objekt in perms, "count": Marken}
        self.zefram_turn = None  # Zefram Cochrane: Schritt, in dem ein Artefakt von oben gewirkt wurde
        self.warp_used = (None, ())  # Warp Core: (Schritt, getappte Warp Cores)
        self.ghost_back = []  # Ghost of Illyria: im naechsten Endsegment zurueck
        self.returned_turn = None  # Schritt, in dem ein eigenes Permanent auf die Hand kam (Miles O'Brien)
        self.q_cards = []  # Q, Stacking the Deck: exilierte Karten, von denen wir Kopien wirken duerfen
        self.riker_temp = []  # Will Riker: Laender, die im Endsegment geopfert werden
        self.holo_turn = None  # The Holodeck: Schritt, in dem ein Permanent aus dem Friedhof gespielt wurde
        self.once_turn = {}  # {T}-Faehigkeiten von Permanents: id -> Schritt der letzten Nutzung (Replicator)
        self.trap_links = []  # Exil bis zum Verlassen (610.3): {"trap", "card", "owner", "creature"}
        self.lock_links = []  # Lock-Auras dieses Spielers: {"aura", "creature"}
        self.predrawn = Counter()  # Main Phase: Karten, deren "draw N" die Planung (resolve_draws) schon gezogen hat
        self.walkers = []     # echte Planeswalker (Walker) auf dem Feld
        self.emblems = []     # Embleme (114): ("team", P, T), ("cast_draw",), ("cast_damage", N)
        self.attack_buff = None  # bis zum naechsten Zug: (P, T, Schritt) fuer Angriffe auf den Gegner (Garruk)
        self.shield = None    # bis zum naechsten Zug: (-N, Schritt) fuer Angreifer auf uns (Jace, Reality Sculptor)
        self.copy_next = None  # Way of the Cryomancer: in diesem Schritt wird der naechste Instant/Sorcery kopiert
        self.charges = 0      # Charge-Marken auf Gardenize
        self.discards_turn = 0  # in diesem Zug abgeworfene Karten (Jiang Yanggu, Alone)
        self.no_legend_step = None  # Hall of Echoes: in diesem Schritt gilt die Legend-Regel nicht
        self.land_now = None  # in diesem Zug gelegtes Land (Hall of Echoes: noch nicht angriffsbereit)
        self.cc_land = None   # Land mit "{T}: Add {C}{C}", bis Emrakul aus dem Exil gewirkt wird
        self.grant_target = None  # Teyo: Ziel des Betreten-Effekts (Kreatur oder "done": schon angewendet)
        self.x_values = []    # X gewirkter Kreaturen mit "enters with X counters": [(Karte, X)] (Guiding Hydra)
        self.max_deck_mv = max((c.mv for c in cards if not c.is_land), default=0)  # teuerste Karte des Decks (Pia)
        self.noncombat_step = None  # Schritt, in dem dieser Spieler zuletzt Schaden ausserhalb des Kampfs bekam

    def board(self):
        return [(c.card, c.entered) for c in self.creatures], [c.bonus for c in self.creatures], \
            {i: c.pump for i, c in enumerate(self.creatures) if c.pump}

    def write_back(self, bonus, pump):
        for i, c in enumerate(self.creatures):
            c.bonus = bonus[i]
            c.pump = pump.get(i, 0)


def _has_counter(c):
    """Liegt irgendeine Marke auf der Kreatur (+1/+1, Stun, ...)? (Rishkar)"""
    return c.bonus > 0 or c.stun > 0


def _mana(me, step):
    """Mana zu Rundenbeginn: Laender, Manaquellen-Permanents, Kreaturen mit Mana-Faehigkeit (nicht frisch, ungetappt)."""
    pool, cc = [], me.cc_land
    for land in me.lands:  # Emrakul: ein Land liefert {C}{C} statt seiner Farbe
        if cc is not None and land == cc:
            pool += [("C",), ("C",)]
            cc = None
        else:
            pool.append(land.land_colors)
    pool += [u for card in me.perms for u in card.mana_src]
    team = tuple(u for c in me.creatures if not c.dead for u in c.card.team_mana)  # Rok-Tahk
    marked = tuple(u for c in me.creatures if not c.dead for u in c.card.team_counter_mana)  # SDS Rishkar
    creature_units = [(u, i) for i, c in enumerate(me.creatures)
                      if (c.card.mana_src or team or (marked and _has_counter(c))) and not c.tapped
                      and (c.entered < step or c.card.haste or c.has("haste"))
                      for u in c.card.mana_src + team + (marked if _has_counter(c) else ())]
    powers = len({c.power for c in me.creatures if not c.dead})
    creature_units += [(ANY_COLOR, i) for i, c in enumerate(me.creatures)  # Loot, the Nexus
                       if c.card.nexus_mana and not c.tapped and not c.dead
                       and (c.entered < step or c.card.haste or c.has("haste")) for _k in range(powers)]
    creature_units += [(("G",), i) for i, c in enumerate(me.creatures)  # SOS Topiary Lecturer
                       if c.card.power_mana and not c.tapped and not c.dead
                       and (c.entered < step or c.card.haste or c.has("haste")) for _k in range(max(0, c.power))]
    return pool, creature_units


# ---------------------------------------------------------------------------------------------------------------------
# Mana, Ziele, Removal, Abwerfen
# ---------------------------------------------------------------------------------------------------------------------

def academy_mana(p, pool, e=None):
    """Starfleet Academy ({N}, {T}: X Mana einer Farbe, X = Federation) beim Bilden des Manas zu Zugbeginn: nur, wenn
    X mehr bringt als die Academy und N weitere Mana. Farbe: die meisten farbigen Symbole der Handkarten; ersetzt
    werden zuerst farblose und solche Mana, deren Farben die Hand sonst nicht braucht."""
    for land in [l for l in p.lands if l.fed_mana]:
        n = land.fed_mana
        x = federation_x(p)
        if x <= n + 1 or len(pool) < n + 1 or land.land_colors not in pool:
            continue
        need = Counter()
        for c in p.hand:
            if not c.is_land and c.alts:
                for col, k in c.alts[0][1]:
                    need[col] += k
        color = max("WUBRG", key=lambda col: (need[col], -"WUBRG".index(col)))
        rest = list(pool)
        rest.remove(land.land_colors)
        spare = sorted(rest, key=lambda u: (any(need[col] and col != color for col in u), len(u)))[:n]
        for u in spare:
            rest.remove(u)
        pool = rest + [(color,)] * x
        if e is not None:
            e["events"].append(i18n.t("{p}: {land_name} – {x} Mana {color}", p=i18n.t(p.name), land_name=land.name, x=x, color=color))
    return pool


def pay(pool, alts):
    """Bezahlt Kosten aus pool (Farbtupel). Gibt den Rest zurueck (moeglichst viele Farben uebrig) oder None."""
    rems = pay_subsets(list(pool), alts) if alts else [list(pool)]
    if not rems:
        return None
    return max(rems, key=lambda r: (len(set().union(*r)) if r else 0, len(r)))


def discount(p):
    """Nichtkreatur-Zauber kosten so viel generisches Mana weniger (Geist of Saint Thalia, eigene Karten) bzw. mehr
    (negativ: Thalia, the Survivor beim Gegner)."""
    own = sum(c.card.spell_discount for c in p.creatures if not c.dead) + sum(c.spell_discount for c in p.perms)
    opp = p.opponent
    tax = 0 if opp is None else (sum(c.card.opp_spell_tax for c in opp.creatures if not c.dead)
                                  + sum(c.opp_spell_tax for c in opp.perms))
    return own - tax


def own_permanents(p):
    """Karten aller eigenen Permanents ausser Laendern (fuer Devotion, 700.5): lebende Kreaturen, Nichtkreatur-
    Permanents, Planeswalker und Sagas; jedes Objekt nur einmal."""
    cards = [c.card for c in p.creatures if not c.dead] + list(p.perms) + [w.card for w in p.walkers]
    seen = {id(c) for c in cards}
    return cards + [st["card"] for st in p.sagas if id(st["card"]) not in seen]


def own_reduction(p, card):
    """Eigene Kostensenkung der Karte nach dem Feld von p (Ghalta, Wrath of the Bloodmane, Traxos), siehe
    simulation.cost_reduction."""
    if p is not None and card.snw and snw_atom(card, "discount"):  # Cloak and Phaser: {X} weniger
        return snw_x(p)
    if p is None or not card.self_discount:
        return 0
    if card.self_discount[0] == "artifact_creatures":  # Borg Cube: Affinity for artifact creatures
        return sum(1 for c in p.creatures if c.card.is_artifact and not c.dead)
    if card.self_discount[0] == "attacked":  # Red Alert!, Guidance Failure (Ziel ist dann ein Angreifer)
        return card.self_discount[1] if p.under_attack else 0
    if card.self_discount[0] == "gy_left":  # SOS Wilt in the Heat
        return card.self_discount[1] if gy_left_turn(p) else 0
    if card.self_discount[0] == "tapped_target":  # SOS Ajani's Response: eine getappte gegnerische Kreatur
        foe = p.opponent
        return card.self_discount[1] if foe is not None and any(c.tapped and not c.dead for c in foe.creatures) else 0
    if card.self_discount[0] == "toughness_total":  # SOS Orysa
        need, n = card.self_discount[1:]
        return n if sum(c.toughness for c in p.creatures if not c.dead) >= need else 0
    if card.self_discount[0] == "creatures":  # SOS Witherbloom: Affinity for creatures
        return sum(1 for c in p.creatures if not c.dead)
    if card.self_discount[0] == "devotion":  # NAU Salinae: Devotion (700.5) der eigenen Permanents
        return devotion(own_permanents(p), card.self_discount[1])
    if card.self_discount[0] == "gy_instsorc":  # SOS The Dawning Archaic
        return sum(1 for c in p.graveyard if c.is_instant_sorcery) * card.self_discount[1]
    alive = [c for c in p.creatures if not c.dead]
    return cost_reduction(card, [c.power for c in alive], [c.toughness for c in alive],
                          any(c.card.legendary for c in alive), p.noncreature_cast)


def _discounted(card, d, p=None):
    """Kosten mit Kostensenkung bzw. Steuer d (nur Nichtkreatur-Zauber), eigener Kostensenkung (mit p) und
    Zusatzkosten (Silence the Echo)."""
    if card.is_land or not card.alts:
        return card
    own = own_reduction(p, card) + instsorc_reduction(p, card) + affinity_reduction(p, card)
    if own:
        card = reduced(card, own)
    extra = 0 if card.behold_jace and has_jace(p) else card.extra_cost  # Countersculpt: "behold a Jace or pay {1}"
    change = (0 if card.is_creature else d) - extra
    if card.is_planeswalker and p is not None:  # Tam, the Possibility
        change += sum(c.card.pw_discount for c in p.creatures if not c.dead) + sum(c.pw_discount + c.memorial_pw_mana
                                                                                    for c in p.perms) + p.next_pw
    if not change:
        return card
    if change > 0:
        return reduced(card, change)
    return card._replace(alts=tuple(sorted({(max(0, g - change), cols) for g, cols in card.alts})))


def has_jace(p):
    """Behold a Jace: ein Jace unter unserer Kontrolle (auch der Jace-Token) oder eine Jace-Karte auf der Hand."""
    if p is None:
        return False
    return jace_present(p) or any(c.is_jace for c in p.hand) or any(c.is_jace for c in p.perms)


def _alts(p, card):
    return _discounted(card, discount(p), p).alts


def _sculptures(p):
    """Token mit "{T}, Sacrifice: Add one mana of any color", die schon seit Beginn unseres Zugs da sind."""
    return [c for c in p.creatures if c.card.sac_mana and not c.dead and not c.tapped and c.entered < p.turn_start]


def treasure_count(p):
    if any(c.card.quark and not c.dead for c in p.creatures):  # Quark: Treasure duerfen nicht geopfert werden
        return 0
    return p.treasures + len(_sculptures(p))


def _spend_treasures(p, k, remove=True):
    """k Mana aus Treasure: erst Treasure-Token, dann Sculpture-Token (geopfert; remove=False: nur als tot markiert,
    damit Indizes der Kreaturen in der Main Phase gueltig bleiben)."""
    use = min(k, p.treasures)
    p.treasures -= use
    for c in _sculptures(p)[:k - use]:
        if remove:
            p.creatures.remove(c)
        else:
            c.dead = True


def _payable(p, alts):
    if pay(p.open, alts) is not None:
        return True
    n = treasure_count(p)
    return n > 0 and pay(list(p.open) + [ANY_COLOR] * n, alts) is not None


def _pay_open(p, alts, treasure=True):
    """Bezahlt alts aus p.open; Treasure nur, wenn es ohne nicht reicht (so wenige wie moeglich)."""
    rest = pay(p.open, alts)
    k = 0
    while rest is None and treasure and k < treasure_count(p):
        k += 1
        rest = pay(list(p.open) + [ANY_COLOR] * k, alts)
    if rest is None:
        return False
    if k:  # nicht genutzte Treasure bleiben Token
        unused = sum(1 for u in rest if u == ANY_COLOR)
        rest = [u for u in rest if u != ANY_COLOR]
        _spend_treasures(p, k - unused)
    p.open = rest
    return True


def affordable(p, card):
    """Kann p die Karte mit offenem Mana (notfalls mit Treasure) bezahlen?"""
    return _payable(p, _alts(p, card))


def danger(c):
    """Gefaehrlichste Kreatur: hoechste Power, dann Flying/Trample/Deathtouch, dann Manawert."""
    return (c.dmg, any(c.has(k) for k in ("flying", "trample", "deathtouch")), c.card.mv)


def _amount(spec, caster):
    amount = spec[1]
    kick = next((c[1] for c in spec[2] if c[0] == "kicked_sac"), 0)
    if kick and flow_fodder(caster, _attacking(caster)) is not None:  # Eject the Warp Core: mit Kicker moeglich
        return kick
    if amount == -2:  # "damage equal to its power": unsere staerkste Kreatur
        return max((c.power for c in caster.creatures if not c.dead), default=0)
    if amount == -3:  # hoechster Manawert im eigenen Friedhof (Hapatra)
        return max((card.mv for card in caster.graveyard), default=0)
    if amount == -1:  # X: so viel wie Laender
        return len(caster.lands)
    if amount == -4:  # TRK Federation (Saavik): dazu die Typen der Quelle, die gerade ins Spiel kommt
        own = next((item[1] for item in spec[2] if item[0] == "fed_self"), ())
        return federation_x(caster, own)
    return amount


def federation_x(p, extra=()):
    """TRK Federation: Zahl der Kreaturtypen unter den eigenen Nicht-Borg-Kreaturen (extra: Typen einer Kreatur, die
    gerade ins Spiel kommt)."""
    types = set(extra)
    for c in p.creatures:
        if not c.dead and "borg" not in c.card.creature_types:
            types |= set(c.card.creature_types)
    return len(types)


def _matches(cond, c):
    for item in cond:
        kind = item[0]
        if kind == "flying" and not c.has("flying"):
            return False
        if kind == "mv_le" and c.card.mv > item[1]:
            return False
        if kind == "tough_ge" and c.toughness < item[1]:
            return False
        if kind == "pow_ge" and c.power < item[1]:
            return False
        if kind == "color" and not (colors_of_alts(c.card.alts) & set(item[1:])):
            return False
        if kind == "attacking" and (c.ctl is None or c.attacked != c.ctl.now):  # Saavik: angreifend
            return False
    return True


def hexproof(c):
    """702.11b: kann nicht Ziel von Zaubern und Faehigkeiten der Gegner sein (Ruric Thar: bis zum ersten
    Kampfschaden). Effekte ohne Ziel (Schaden an allen, Edikt) treffen die Kreatur trotzdem."""
    if c.card.station and c.ctl is not None and c.ctl.turn_start == c.ctl.now and any(
            x.card.spacecraft_hexproof and not x.dead for x in c.ctl.creatures):  # Hemmer
        return True
    if c.ctl is not None and (c.bonus > 0 or c.stun) and any(  # Dr. M'Benga: andere eigene Kreaturen mit Marken
            x.card.mbenga and not x.dead and x is not c for x in c.ctl.creatures):
        return True
    return c.has("hexproof") or (c.card.hexproof_until_damage and not c.dealt)


def ward_ok(caster, c):
    """Kann caster die Ward-Kosten von c zahlen (702.21)? Mana aus dem offenen Mana (plus eingeplantem Ward-Mana)
    bzw. beim Planen aus dem Mana des Zugs; "Discard a card" mit einer Handkarte."""
    w = ward_of(c)
    if not w:
        return True
    if w[0] == "discard":
        return bool(caster.hand)
    if w[0] == "sac":  # nur gegen drohendes Lethal und mit genug bleibenden Karten
        return c.power >= caster.life and len(sac_order(caster)) >= w[1]
    have = len(caster.ward_pool) if caster.ward_pool is not None else len(caster.open) + caster.ward_budget
    return w[1] <= have


def pay_ward(caster, c, e):
    """Zahlt die Ward-Kosten von c (vorher mit ward_ok geprueft)."""
    w = ward_of(c)
    if not w:
        return True
    if w[0] == "discard":
        gone = choose_discard(caster)
        if gone is None:
            return False
        caster.hand.remove(gone)
        caster.graveyard.append(gone)
        e["events"].append(i18n.t("{caster}: wirft {gone_name} ab (Ward von {c_card_name})", caster=i18n.t(caster.name), gone_name=gone.name, c_card_name=c.card.name))
        discarded(caster, e)
        return True
    if w[0] == "sac":
        gone = sacrifice_permanents(caster, w[1], e)
        e["events"].append(i18n.t("{caster}: opfert {x2} (Ward von {c_card_name})", caster=i18n.t(caster.name), x2=', '.join(gone), c_card_name=c.card.name))
        return True
    n = w[1]
    use = min(n, caster.ward_budget)
    if n - use and not _pay_open(caster, ((n - use, ()),), treasure=False):
        return False
    caster.ward_budget -= use
    e["events"].append(i18n.t("{caster}: zahlt Ward {{n}} für {c_card_name}", caster=i18n.t(caster.name), n=n, c_card_name=c.card.name))
    return True


def ward_plan(me, opp, card, pool):
    """Main Phase: Ward-Mana, das zum Zauber dazukommt. Ziel ist die gefaehrlichste Kreatur, deren Ward wir mit dem
    Mana des Zugs zusaetzlich zahlen koennen, sonst die naechstbeste; gibt es keine, ist der Zauber in diesem Zug zu
    teuer (99). "Any target" geht dann an den Gegner (0)."""
    spec = card.removal
    if not spec or spec[0] in ("sweep", "sweep_damage", "edict") or spec[4] not in ("spell", "aura"):
        return 0
    cands = sorted(valid_targets(spec, me, opp, ward=False), key=danger, reverse=True)
    if not cands:
        return 0
    rest = pay(pool, card.alts)
    if rest is None:
        return 0
    for t in cands:
        w = ward_of(t)
        if not w:
            return 0
        if w[0] == "discard":
            if len(me.hand) > 1:
                return 0
            continue
        if w[0] == "sac":
            if ward_ok(me, t):
                return 0
            continue
        if w[1] <= len(rest):
            return w[1]
    return 0 if spec[3] else 99


def protect_response(p, target, caster, e, step):
    """p antwortet auf Removal gegen target mit Hexproof (der Zauber hat dann kein legales Ziel, 608.2b): Teyo,
    Lightshield Expert (Flash) fuer eine Kreatur ab Manawert 3 oder unsere gefaehrlichste; Liliana the Faultless fuer
    eine andere Kreatur ab Manawert 3, abgeworfen wird nur eine ueberzaehlige Karte (zuerst ein Land)."""
    if hexproof(target) or target.dead:
        return False
    alive = [c for c in p.creatures if not c.dead]
    if target.card.mv >= 3 or target is max(alive, key=danger):
        for card in [c for c in p.hand if c.flash and c.is_creature and "hexproof" in c.etb_grant]:
            if not affordable(p, card) or not legend_ok(p, card):
                continue
            _cast_from_open(p, card)
            if try_counter(p, card, step, e):
                p.graveyard.append(card)
                on_cast(p, card, step, e)
                continue
            new = Creature(card, step)
            p.creatures.append(new)
            p.grant_target = target
            e["events"].append(i18n.t("{p}: {card_name} mit Flash als Antwort", p=i18n.t(p.name), card_name=card.name))
            on_cast(p, card, step, e)
            creature_enters(p, new, step, e, caster)
            return True
    if target.card.mv >= 3 or target is max(alive, key=danger):
        for card in [c for c in p.hand if c.protect_spell and c.is_instant]:
            if not _cast_from_open(p, card):
                continue
            p.cast_count += 1
            if try_counter(p, card, step, e):
                p.graveyard.append(card)
                on_cast(p, card, step, e)
                continue
            on_cast(p, card, step, e)
            p.graveyard.append(card)
            target.extra |= set(card.protect_spell)
            target.bonus += card.protect_counter
            e["events"].append(i18n.t("{p}: {card_name} als Antwort – {target_card_name} bekommt {x4}", p=i18n.t(p.name), card_name=card.name, target_card_name=target.card.name, x4=', '.join(card.protect_spell)))
            return True
    if target.card.mv < 3:
        return False
    for lili in [c for c in alive if c.card.liliana_hexproof and c is not target and tap_ready(p, c)]:
        gone = surplus_land(p) or max((c for c in p.hand if not c.is_land and c.mv > len(p.lands) + 2),
                                      key=lambda c: c.mv, default=None)
        if gone is None or not _pay_open(p, lili.card.liliana_hexproof, treasure=False):
            continue
        lili.tapped = True
        p.hand.remove(gone)
        p.graveyard.append(gone)
        discarded(p, e)
        target.extra.add("hexproof")
        e["events"].append(i18n.t("{p}: {lili_card_name} wirft {gone_name} ab – {target_card_name} bekommt Hexproof", p=i18n.t(p.name), lili_card_name=lili.card.name, gone_name=gone.name, target_card_name=target.card.name))
        return True
    return False


def sac_order(p):
    """Reihenfolge beim Opfern bleibender Karten (Ward von Emrakul): Token, ueberzaehlige Laender (mehr als der hoechste
    Manawert der Hand), die schwaechsten Kreaturen, dann der Rest."""
    out = [("c", c) for c in sorted((c for c in p.creatures if not c.dead and c.card.is_token), key=danger)]
    out += [("p", c) for c in p.perms if c.is_token]
    need = max((c.mv for c in p.hand if not c.is_land), default=0)
    lands = list(p.lands)
    while len(lands) > need:
        land = _redundant_land(p, lands)
        lands.remove(land)
        out.append(("l", land))
    out += [("c", c) for c in sorted((c for c in p.creatures if not c.dead and not c.card.is_token), key=danger)]
    out += [("l", land) for land in lands]
    out += [("p", c) for c in p.perms if not c.is_token] + [("w", w) for w in p.walkers]
    return out


def sacrifice_permanents(p, n, e):
    """p opfert n bleibende Karten nach sac_order. Gibt die Namen zurueck."""
    gone = []
    for kind, obj in sac_order(p)[:n]:
        if kind == "c":
            obj.dead = True
            gone.append(obj.card.name)
            continue
        if kind == "l":
            if not _tapped_lands(p)[obj.land_colors] and obj.land_colors in p.open:
                p.open.remove(obj.land_colors)  # ungetapptes Land: sein Mana fehlt jetzt
            p.lands.remove(obj)
            p.graveyard.append(obj)
        elif kind == "p":
            p.perms.remove(obj)
            if not obj.is_token:
                p.graveyard.append(obj)
        else:
            p.walkers.remove(obj)
            p.graveyard.append(obj.card)
        gone.append(obj.name if kind != "w" else obj.card.name)
    return gone


def valid_targets(spec, caster, victim, ward=True):
    kind = spec[0]
    out = [c for c in victim.creatures if not c.dead and (kind != "lock" or not c.locked) and _matches(spec[2], c)
           and not hexproof(c) and (not ward or ward_ok(caster, c))]
    if kind in ("destroy", "damage", "fight"):  # 702.12b: zerstoeren und toedlicher Schaden wirken nicht
        out = [c for c in out if not c.has("indestructible")]
    if kind in ("damage", "minus", "counters"):
        amount = _amount(spec, caster)
        out = [c for c in out if c.toughness - c.damage <= amount or (c.touched and amount > 0)]
    if kind == "fight":
        ours = max((c.power for c in caster.creatures if not c.dead), default=0)
        out = [c for c in out if c.toughness - c.damage <= ours]
    if spec[3]:  # "any target": nur Kreaturen, die Schaden machen koennen (sonst lieber an den Gegner)
        out = [c for c in out if c.power > 0]
    return out


def choose_target(spec, caster, victim):
    targets = valid_targets(spec, caster, victim)
    return max(targets, key=danger) if targets else None


def has_target(card, caster, victim):
    spec = card.removal
    if not spec:
        return True
    if spec[3]:  # any target: notfalls an den Gegner
        return True
    if spec[0] in ("sweep", "sweep_damage", "edict"):
        return any(not c.dead for c in victim.creatures)
    target = choose_target(spec, caster, victim)
    return target is not None or pw_target(card, caster, victim, target) is not None


def _jace_add(p, n, e=None):
    """Loyalty fuer Jace; Kreaturen mit "whenever you put loyalty counters" (Tethermage) bekommen sofort ihre Marken."""
    if n <= 0:
        return
    created = not jace_present(p)  # Empower ohne Jace erschafft den Token: er kommt ins Spiel
    before = p.jace.events
    p.jace.add(n)
    if created:
        ally_walker_enters(p, e)
    delta = p.jace.events - before
    for c in p.creatures:
        if c.card.loyalty_counter and not c.dead:
            c.bonus += c.card.loyalty_counter * delta
    if e is not None:
        e["events"].append(i18n.t("{p}: Jace +{n} (Loyalty {p_jace_loyalty})", p=i18n.t(p.name), n=n, p_jace_loyalty=p.jace.loyalty))


def _mill(p, n, e=None, source=""):
    foe = getattr(p, "opponent", None)
    if foe is not None:  # SDS Bruvac: Gegner millen doppelt so viele (614.1a, mehrere Bruvacs verdoppeln jeweils)
        n *= 2 ** sum(1 for c in foe.creatures if c.card.opp_mill_double and not c.dead)
    milled = p.library[:n]
    del p.library[:n]
    p.graveyard.extend(milled)
    if milled:
        library_to_graveyard(p)
    if e is not None and milled:
        e["events"].append(i18n.t("{p}: {source} – Mill {x3}", p=i18n.t(p.name), source=source, x3=len(milled)))
    return milled


def ally_walker_enters(p, e=None):
    """Ein Planeswalker (Karte oder Jace-Token) kommt bei p ins Spiel: Ausloeser "another creature or planeswalker you
    control enters" (Liliana the Faultless: Leben, Liliana the Repentant: Mill)."""
    for c in p.creatures:
        if c.dead or not c.card.enter_pw_too:
            continue
        gain_life(p, c.card.ally_enter_life)
        if c.card.ally_enter_mill:
            _mill(p, c.card.ally_enter_mill, e, c.card.name)


def remove_counters(p, opp, n, src, e):
    """Mabel, Bitter Recluse: bis zu n Marken von einem anderen Ziel. Reihenfolge: gegnerischer Planeswalker oder
    Jace-Token mit hoechstens n Loyalty (stirbt) > gegnerische Kreatur mit den meisten +1/+1-Marken > gegnerischer
    Planeswalker mit der meisten Loyalty > eigene Kreatur mit Stun-Marken."""
    if opp is not None:
        small = [w for w in opp.walkers if 0 < w.loyalty <= n]
        if small:
            w = max(small, key=lambda w: (w.card.mv, w.loyalty))
            w.loyalty = 0
            e["events"].append(i18n.t("{p}: {src} – {w_card_name} verliert seine Loyalty", p=i18n.t(p.name), src=src, w_card_name=w.card.name))
            bury((p, opp), e)
            return
        if jace_present(opp) and 0 < opp.jace.loyalty <= n:
            before = opp.jace.loyalty
            opp.jace.loyalty = 0
            e["events"].append(i18n.t("{p}: {src} – Jace von {opp} verliert seine Loyalty", p=i18n.t(p.name), src=src, opp=i18n.t(opp.name)))
            _jace_zero(opp, before, e)
            return
        marked = [c for c in opp.creatures if not c.dead and c.bonus > 0 and not hexproof(c) and ward_ok(p, c)]
        if marked:
            c = max(marked, key=lambda c: (c.bonus, danger(c)))
            pay_ward(p, c, e)
            k = min(n, c.bonus)
            c.bonus -= k
            e["events"].append(i18n.t("{p}: {src} – {k} Marken von {c_card_name}", p=i18n.t(p.name), src=src, k=k, c_card_name=c.card.name))
            return
        big = [(w.loyalty, w) for w in opp.walkers if w.loyalty > 0]
        if jace_present(opp) and opp.jace.loyalty > 0:
            big.append((opp.jace.loyalty, "jace"))
        if big:
            _l, w = max(big, key=lambda t: (t[0], t[1] != "jace"))
            if w == "jace":
                opp.jace.loyalty -= n
                e["events"].append(i18n.t("{p}: {src} – Jace von {opp} -{n} Loyalty", p=i18n.t(p.name), src=src, opp=i18n.t(opp.name), n=n))
            else:
                w.loyalty -= n
                e["events"].append(i18n.t("{p}: {src} – {w_card_name} -{n} Loyalty", p=i18n.t(p.name), src=src, w_card_name=w.card.name, n=n))
            return
    stunned = [c for c in p.creatures if not c.dead and c.stun > 0 and c.card.name != src]
    if stunned:
        c = max(stunned, key=danger)
        c.stun = max(0, c.stun - n)
        e["events"].append(i18n.t("{p}: {src} – Stun-Marken von {c_card_name} entfernt", p=i18n.t(p.name), src=src, c_card_name=c.card.name))


def exhaust_abilities(p, opp, step, e):
    """Exhaust (702.177, einmal je Objekt), Sorcery-Zeit in Main 2 mit uebrigem Mana: Liliana the Repentant holt die
    Kreatur oder den Planeswalker mit dem hoechsten Manawert (mindestens 4) zurueck und bekommt eine Marke."""
    for c in list(p.creatures):
        ex = c.card.exhaust_reanimate
        if c.dead or not ex or c.once.get("exhaust") is not None:
            continue
        cands = [g for g in gy_candidates(p, ex[1]) if g.mv >= 4]
        if not cands or not _pay_ability(p, ex[0], "free"):
            continue
        c.once["exhaust"] = step
        pick = _best_from_gy(p, cands)
        p.graveyard.remove(pick)
        e["events"].append(i18n.t("{p}: {c_card_name} – Exhaust: {pick_name}", p=i18n.t(p.name), c_card_name=c.card.name, pick_name=pick.name))
        put_back(p, pick, "battlefield", step, e, opp)
        c.bonus += 1


def eye_upkeep(p, opp, e):
    """Eye of Jace zu Beginn des Upkeeps: Surveil 1, danach ab 7 Karten im Friedhof opfern, Schaden und Leben."""
    for card in list(p.perms):
        if not card.upkeep_surveil:
            continue
        surveil_cards(p, [card.upkeep_surveil], e, card.name)
        if card.eye_threshold and len(p.graveyard) >= 7 and card in p.perms:
            dmg, life = card.eye_threshold
            p.perms.remove(card)
            if not card.is_token:
                p.graveyard.append(card)
            e["events"].append(i18n.t("{p}: opfert {card_name}", p=i18n.t(p.name), card_name=card.name))
            deal_noncombat(p, opp, dmg, e)
            gain_life(p, life)


def life_token_instants(p, opp, step, e):
    """Germinate Recruits im eigenen Zug nach dem Kampf, wenn wir mindestens 2 Leben gewonnen haben."""
    for card in [c for c in p.hand if c.life_tokens is not None and c.is_instant]:
        if p.gained >= 2 and card in p.hand and _cast_from_open(p, card):
            e["events"].append(i18n.t("{p}: {card_name} in Main 2 (X = {p_gained})", p=i18n.t(p.name), card_name=card.name, p_gained=p.gained))
            p.cast_count += 1
            _resolve(p, opp, card, step, e)


def assimilate(p, card, owner, step, e, source=""):
    """TRK Assimilate: die Kreaturenkarte kommt unter p ins Spiel, mit einer +1/+1-Marke, als Borg-Artefaktkreatur
    ohne andere Kreaturtypen; sie gehoert weiter owner (stirbt sie, geht die Originalkarte in seinen Friedhof)."""
    new = Creature(card._replace(is_artifact=True, creature_types=("borg",)), step)
    new.base_card = card
    new.owner = owner if owner is not p else None
    new.gy, new.ctl = p.graveyard, p
    new.bonus = 1
    p.creatures.append(new)
    e["events"].append(i18n.t("{p}: {source} assimiliert {card_name}", p=i18n.t(p.name), source=source, card_name=card.name))
    creature_enters(p, new, step, e, p.opponent, cast=False)


def end_assimilate(p, opp, step, e):
    """Death Is Irrelevant: zu Beginn des eigenen Endsegments die wertvollste Kreaturenkarte aus einem Friedhof
    (Manawert, dann Staerke und Widerstand; bei Gleichstand aus dem gegnerischen)."""
    for _src, card in static_sources(p):
        if not card.end_assimilate:
            continue
        cands = [(c, q) for q in (opp, p) if q is not None for c in q.graveyard if c.is_creature]
        if not cands:
            continue
        pick, owner = max(cands, key=lambda t: (t[0].mv, t[0].power + t[0].toughness, t[1] is opp))
        owner.graveyard.remove(pick)
        assimilate(p, pick, owner, step, e, card.name)


def cube_trigger(p, opp, step, e, source="Borg Cube"):
    """Borg Cube beim Betreten oder Angriff: eine mit ihm exilierte Kreaturenkarte assimilieren; sonst die
    gefaehrlichste gegnerische Kreatur exilieren (kein Hexproof, Ward nur, wenn wir zahlen koennen)."""
    if p.cube_exiled:
        card, owner = p.cube_exiled.pop(0)
        assimilate(p, card, owner, step, e, source)
        return
    if opp is None:
        return
    cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(p, c)]
    if not cands:
        return
    t = max(cands, key=danger)
    if not pay_ward(p, t, e):
        return
    opp.creatures.remove(t)
    _leave(opp, t.card)
    check_auras(opp, e)
    if not t.card.is_token:
        p.cube_exiled.append((t.base_card or t.card, t.owner or opp))
    e["events"].append(i18n.t("{p}: {source} – {t_card_name} ins Exil", p=i18n.t(p.name), source=source, t_card_name=t.card.name))


def cube_attack(p, opp, attackers, step, e):
    for a in attackers:
        if a.card.cube_assimilate and not a.dead:
            cube_trigger(p, opp, step, e, a.card.name)


def artifact_hit_triggers(p, hitters, step, e):
    """Verliehene Ausloeser "Whenever this creature deals combat damage to a player" fuer eigene Artefaktkreaturen:
    Hive Mind Coprocessor (1 Leben zahlen, ziehen - nur, wenn wir danach mehr als 5 Leben haben) und Antagonist
    Incorporator (Kosten zahlen, Borg-Token - nur mit Mana, das sonst ungenutzt bliebe)."""
    sources = [card for _src, card in static_sources(p) if card.artifact_hit_draw or card.artifact_hit_token]
    for a in hitters:
        if a.card.reliant_return:  # U.S.S. Reliant als Kreatur trifft den Spieler
            reliant_back(p, p.opponent, a.card.reliant_return, step, e, a.card.name)
    for a in [a for a in hitters if a.card.is_artifact]:
        for card in sources:
            if card.artifact_hit_draw and p.life - 1 > 5:
                p.life -= 1
                _draw(p)
                e["events"].append(i18n.t("{p}: {card_name} – {a_card_name} trifft, 1 Leben, zieht", p=i18n.t(p.name), card_name=card.name, a_card_name=a.card.name))
            if card.artifact_hit_token:
                alts, token = card.artifact_hit_token
                need = min(g + sum(n for _c, n in cols) for g, cols in alts)
                if free_units(p) >= need and _pay_open(p, alts, treasure=False):
                    make_tokens(p, [(1, token)], step, e, p.opponent, card.name)


def artifact_menace(p, opp, step, e):
    """Organic Avulsion Unit ({2}: Artefaktkreaturen bekommen Menace) vor dem Angriff mit freiem Mana, wenn eine
    eigene Artefaktkreatur angreifen kann und der Gegner einen ungetappten Blocker hat."""
    if opp is None or not any(not b.dead and not b.tapped for b in opp.creatures):
        return
    for src in [c for c in p.creatures if c.card.artifact_kw_ability and not c.dead]:
        alts, kws = src.card.artifact_kw_ability
        arts = [c for c in p.creatures if c.card.is_artifact and not c.dead]
        if not any(can_attack(c, step) and not all(c.has(k) for k in kws) for c in arts):
            continue
        need = min(g + sum(n for _c, n in cols) for g, cols in alts)
        if free_units(p) >= need and _pay_open(p, alts, treasure=False):
            for c in arts:
                c.extra |= set(kws)
            e["events"].append(i18n.t("{p}: {src_card_name} – Artefaktkreaturen bekommen {x3}", p=i18n.t(p.name), src_card_name=src.card.name, x3=', '.join(kws)))


def tap3_draws(p, e):
    """Collation Trimatrix am Ende des gegnerischen Zugs (die Kreaturen enttappen gleich wieder): drei ungetappte
    eigene Artefaktkreaturen tappen, ziehen und 1 Leben verlieren, solange wir danach mehr als 5 Leben haben."""
    for src in [c for c in p.creatures if c.card.tap3_draw and not c.dead]:
        n = src.card.tap3_draw
        while p.life - 1 > 5:
            ready = sorted((c for c in p.creatures if c.card.is_artifact and not c.dead and not c.tapped), key=danger)
            if len(ready) < n:
                break
            for c in ready[:n]:
                c.tapped = True
            p.life -= 1
            _draw(p)
            e["events"].append(i18n.t("{p}: {src_card_name} – tappt {n} Artefaktkreaturen, zieht", p=i18n.t(p.name), src_card_name=src.card.name, n=n))


def attack_planets(p, opp, step, e):
    """"Whenever you attack" (Stable Wormhole): je Quelle ein New-Planet-Token."""
    for src, card in static_sources(p):
        if card.attack_planet:
            planet_tokens(p, opp, 1, step, e, card.name)


def attack_choice_triggers(p, opp, attackers, step, e):
    """Angriffs-Ausloeser "choose one" (Tal Shiar Operative, ein Dilemma, 700.2b): Deathtouch fuer den gefaehrlichsten
    Angreifer ohne Deathtouch, wenn der Verteidiger einen ungetappten Blocker hat; sonst der wertvollste andere Modus."""
    blockers = [b for b in opp.creatures if not b.tapped and not b.dead] if opp is not None else []
    for a in [a for a in attackers if a.card.attack_choices and not a.dead]:
        face_dilemma(p, step, e)
        subs = a.card.attack_choices[1]
        dt = next((s for s in subs if "deathtouch" in s.grant_kw), None)
        cands = [x for x in attackers if not x.dead and not x.has("deathtouch")]
        if dt is not None and blockers and cands:
            pick = max(cands, key=danger)
            pick.extra.add("deathtouch")
            e["events"].append(i18n.t("{p}: {a_card_name} – {pick_card_name} bekommt Deathtouch", p=i18n.t(p.name), a_card_name=a.card.name, pick_card_name=pick.card.name))
            continue
        rest = [s for s in subs if s is not dt]
        if rest and a.card.modes_all_empty_hand and not p.hand:  # Captain Kirk: ohne Handkarten alle Modi
            picks = sorted(rest, key=lambda s: mode_value(p, opp, s, step), reverse=True)
        else:
            picks = [max(rest, key=lambda s: mode_value(p, opp, s, step))] if rest else []
        for sub in picks:
            if sub.surveil:
                surveil_cards(p, [sub.surveil], e, a.card.name)
            else:
                card_effects(p, opp, sub, step, e)


def planet_abilities(p, opp, step, e):
    """Saurian Explorer ("{6}: New-Planet-Token, nur als Hexerei") in Main 2 mit Mana, das sonst ungenutzt bliebe:
    jede vorher bezahlbare Instant-/Flash-/Cycling-Karte bleibt bezahlbar (free_units)."""
    for c in [c for c in p.creatures if c.card.planet_ability and not c.dead]:
        alts = c.card.planet_ability
        need = min(g + sum(n for _col, n in cols) for g, cols in alts)
        if free_units(p) >= need and _pay_open(p, alts, treasure=False):
            planet_tokens(p, opp, 1, step, e, c.card.name)


def land_sac_value(p, opp, sub):
    """Lohnt die Opfer-Faehigkeit eines Landes? Schaden nur, wenn er eine gegnerische Kreatur toetet; Landsuche nur mit
    passendem Land in der Bibliothek; Ziehen, Token, Mill und Lebensverlust immer."""
    if sub.removal:
        return opp is not None and choose_target(sub.removal, p, opp) is not None
    if sub.etb_basic_tapped:
        return any(c.is_basic for c in p.library)
    return bool(sub.draws or sub.creates_tokens or sub.mill_self or sub.opp_loss or sub.spell_life)


def land_sac_abilities(p, opp, step, e):
    """TRK Anomalien und Unexplored Territory ("{K}, {T}, Sacrifice this land: Effekt"): am Ende des gegnerischen Zugs
    mit offenem Mana, das sonst ungenutzt bliebe (das Land muss selbst noch ungetappt sein); der New-Planet-Token
    ersetzt das Land (getappt, im naechsten Zug Mana jeder Farbe). Teuerste Faehigkeit zuerst."""
    lands = sorted([l for l in p.lands if l.land_sac_ability],
                   key=lambda l: -min(g + sum(n for _c, n in cols) for g, cols in l.land_sac_ability[0]))
    for land in lands:
        alts, sub, planet = land.land_sac_ability
        if land not in p.lands or land.land_colors not in p.open or not land_sac_value(p, opp, sub):
            continue
        p.open.remove(land.land_colors)  # {T}: das Land selbst
        if not _pay_open(p, alts, treasure=False):
            p.open.append(land.land_colors)
            continue
        p.lands.remove(land)
        p.graveyard.append(land)
        e["events"].append(i18n.t("{p}: opfert {land_name}", p=i18n.t(p.name), land_name=land.name))
        if sub.removal:
            cast_removal(sub, p, opp, e, step)
            bury((p, opp), e)
        card_effects(p, opp, sub._replace(removal=()), step, e)
        if planet:
            planet_tokens(p, opp, 1, step, e, land.name)


def room_of_refuge(p, step, e):
    """Room of Refuge in Main 2: opfern, wenn danach noch mindestens 6 Laender bleiben, keine Handkarte mehr Laender
    braucht und das Mana uebrig ist; zwei Marken auf die gefaehrlichste eigene Kreatur."""
    for land in list(p.lands):
        if not land.land_sac_counters:
            continue
        alts, n = land.land_sac_counters
        alive = [c for c in p.creatures if not c.dead]
        rest = len(p.lands) - 1
        if not alive or rest < 6 or any(c.mv > rest for c in p.hand if not c.is_land):
            continue
        if land.land_colors not in p.open:
            continue
        p.open.remove(land.land_colors)  # {T}: das Land selbst
        if not _pay_open(p, alts, treasure=False):
            p.open.append(land.land_colors)
            continue
        p.lands.remove(land)
        p.graveyard.append(land)
        pick = max(alive, key=danger)
        pick.bonus += n
        e["events"].append(i18n.t("{p}: opfert {land_name} – {n} Marken auf {pick_card_name}", p=i18n.t(p.name), land_name=land.name, n=n, pick_card_name=pick.card.name))


def legend_discard_draw(p, e):
    """Solitary Cell am Ende des gegnerischen Zugs: eine nutzlose legendaere Karte abwerfen und ziehen (Namensvetter
    liegt schon, Legend-Regel; oder mindestens 3 Mana teurer als unsere Laender)."""
    for card in list(p.perms):
        if not card.legend_discard_draw:
            continue
        dead = [c for c in p.hand if c.legendary and not c.is_land and not legend_ok(p, c)]
        dear = [c for c in p.hand if c.legendary and not c.is_land and c.mv >= len(p.lands) + 3]
        pick = (dead or dear or [None])[0]
        if pick is None or not _pay_open(p, card.legend_discard_draw, treasure=False):
            continue
        p.hand.remove(pick)
        p.graveyard.append(pick)
        e["events"].append(i18n.t("{p}: {card_name} – wirft {pick_name} ab, zieht", p=i18n.t(p.name), card_name=card.name, pick_name=pick.name))
        discarded(p, e, [pick])
        _draw(p)


def etb_rank(card):
    """Wert eines Betreten-Effekts zum Wiederholen: 3 Removal, 2 Ziehen, 1 Token oder sonst etwas, 0 nichts."""
    if card.removal and card.removal[4] == "etb":
        return 3
    if card.draws or card.etb_loot_stun:
        return 2
    return 1 if enter_value(card) else 0


def blink(p, c, step, e, source):
    """Eine eigene Kreatur exilieren und als neues Objekt zurueck (400.7): Marken, Schaden, Auras weg, Betreten-
    Effekte wirken erneut, Einsatzverzoegerung."""
    p.creatures.remove(c)
    _leave(p, c.card)
    check_auras(p, e)
    new = Creature(c.card, step)
    p.creatures.append(new)
    e["events"].append(i18n.t("{p}: {source} blinkt {c_card_name}", p=i18n.t(p.name), source=source, c_card_name=c.card.name))
    creature_enters(p, new, step, e, p.opponent, cast=False)


def animate_target(p):
    """Puppet Crafting: Token-Artefakt zuerst, sonst das Nichtkreatur-Artefakt mit dem niedrigsten Manawert."""
    arts = [c for c in p.perms if c.is_artifact and not c.is_creature and not c.equip]
    return min(arts, key=lambda c: (not c.is_token, c.mv, c.name)) if arts else None


def damage_ramp(p, n, e):
    """Hexhaven Invigorator: bis zu n Laender getappt aufs Feld, neue Farben zuerst."""
    for _k in range(n):
        lands = [c for c in p.library if c.is_land]
        if not lands:
            break
        have = set().union(*(c.land_colors for c in p.lands)) if p.lands else set()
        count = Counter(c.name for c in lands)
        pick = max(lands, key=lambda c: (len(set(c.land_colors) - have), count[c.name], c.name))
        p.library.remove(pick)
        p.lands.append(pick)
        e["events"].append(i18n.t("{p}: sucht {pick_name} (getappt)", p=i18n.t(p.name), pick_name=pick.name))
        if p.opponent is not None:
            on_land(p, p.opponent, pick, p.now, e, with_mana=False)
    random.shuffle(p.library)


def hand_bolt_tricks(p, pairs, opp, e, step, attacking):
    """Gideon's Memorial aus der Hand: 4 Schaden an einen Angreifer oder Blocker des Gegners, der sonst eine unserer
    Kreaturen toetet (und daran stirbt)."""
    for card in [c for c in p.hand if c.hand_combat_bolt]:
        alts, n = card.hand_combat_bolt
        for att, blockers in pairs:
            if not blockers:
                continue
            a_dead, b_deads = outcome(att, blockers)
            if attacking:
                foes = [b for b in blockers if not b.dead] if a_dead else []
            else:
                foes = [att] if any(b_deads) and not att.dead else []
            foes = [x for x in foes if x.toughness - x.damage <= n]
            if not foes or not _payable(p, alts):
                continue
            x = max(foes, key=danger)
            _pay_open(p, alts)
            p.hand.remove(card)
            p.graveyard.append(card)
            discarded(p, e, [card])
            x.damage += n
            x.dead = True
            e["events"].append(i18n.t("{p}: {card_name} – {n} Schaden an {x_card_name}", p=i18n.t(p.name), card_name=card.name, n=n, x_card_name=x.card.name))
            break


def anomaly_for_lethal(me, opp, step, e):
    """Loot, the Anomaly (Threshold): andere Kreaturen opfern (-2/-0 je Opfer, also mehr Schaden) nur fuer Lethal."""
    if len(me.graveyard) < 7:
        return
    for loot in [c for c in me.creatures if c.card.threshold_sac_minus and not c.dead and can_attack(c, step)]:
        if _attack_value(me, opp, step) >= opp.life:
            return
        others = sorted((c for c in me.creatures if c is not loot and not c.dead),
                        key=lambda c: (can_attack(c, step), not c.card.is_token, c.power, c.card.mv))
        for k in range(1, len(others) + 1):
            picked = others[:k]
            for c in picked:
                c.dead = True
            loot.pump -= 2 * k
            value = _attack_value(me, opp, step)
            for c in picked:
                c.dead = False
            loot.pump += 2 * k
            if value >= opp.life:
                for c in picked:
                    c.dead = True
                    e["events"].append(i18n.t("{me}: opfert {c_card_name} für {loot_card_name}", me=i18n.t(me.name), c_card_name=c.card.name, loot_card_name=loot.card.name))
                loot.pump -= 2 * k
                bury((me,), e)
                return


def puppetbeast_sac(p, step, e):
    """Hungering Puppetbeast vor dem Angriff: Heartwood-Token opfern, deren Mana noch offen ist (sie bezahlen das {1}
    selbst); Haste, wenn sie sonst nicht angreifen kann, sonst Trample."""
    for beast in [c for c in p.creatures if c.card.artifact_sac_counter and not c.dead]:
        for token in [c for c in p.perms if c.is_token and c.is_artifact and c.mana_src]:
            unit = token.mana_src[0]
            if unit not in p.open:
                continue
            p.open.remove(unit)  # das Token bezahlt das {1}, dann wird es geopfert
            p.perms.remove(token)
            beast.bonus += 1
            kw = "haste" if not can_attack(beast, step) and not beast.has("haste") else "trample"
            beast.extra.add(kw)
            e["events"].append(i18n.t("{p}: {beast_card_name} opfert {token_name}: Marke, {kw}", p=i18n.t(p.name), beast_card_name=beast.card.name, token_name=token.name, kw=kw))


def hall_of_echoes(p, step, e):
    """Hall of Echoes vor dem Angriff: mit 5 freiem Mana eine Kopie der staerksten eigenen Kreatur, die angreift
    (das Land muss seit Zugbeginn liegen und ungetappt sein)."""
    for hall in [c for c in p.lands if c.hall_copy]:
        if hall is p.land_now or hall.land_colors not in p.open:
            continue
        alive = [c for c in p.creatures if not c.dead and c.land_source is None]
        if not alive:
            continue
        p.open.remove(hall.land_colors)
        if not _pay_open(p, hall.hall_copy, treasure=False):
            p.open.append(hall.land_colors)
            continue
        model = max(alive, key=lambda c: (c.card.power + c.card.toughness, c.card.mv))
        copy = Creature(model.card, 0)
        copy.gy, copy.ctl, copy.land_source = p.graveyard, p, hall
        p.creatures.append(copy)
        p.no_legend_step = p.now
        e["events"].append(i18n.t("{p}: {hall_name} wird eine Kopie von {model_card_name}", p=i18n.t(p.name), hall_name=hall.name, model_card_name=model.card.name))


def rescue_girl(p, opp, step, e):
    """Rescue Girl in Main 2: eine eigene Kreatur mit wertvollem Betreten-Effekt auf die Hand und sofort neu wirken."""
    for girl in [c for c in p.creatures if c.card.rescue_bounce and not c.dead and not c.tapped
                 and (c.entered < step or c.has("haste"))]:
        cands = [c for c in p.creatures if c is not girl and not c.dead and not c.card.is_token
                 and etb_rank(c.card) > 0 and pay(list(p.open), _alts(p, c.card)) is not None]
        if not cands:
            continue
        t = max(cands, key=lambda c: (etb_rank(c.card), c.card.mv))
        girl.tapped = True
        p.creatures.remove(t)
        _leave(p, t.card)
        check_auras(p, e)
        p.hand.append(t.card)
        e["events"].append(i18n.t("{p}: {girl_card_name} – {t_card_name} auf die Hand, neu gewirkt", p=i18n.t(p.name), girl_card_name=girl.card.name, t_card_name=t.card.name))
        if _cast_from_open(p, t.card):
            p.cast_count += 1
            _resolve(p, opp, t.card, step, e)


def identity_echo(p, opp, step, e):
    """Identity Echo in Main 2 mit freiem Mana: eigene Kreatur mit Manawert hoechstens 2 (die billigste) gegen die
    naechste Kreatur oder den naechsten Planeswalker der Bibliothek; der Rest kommt gemischt nach unten."""
    for echo in [c for c in p.perms if c.identity_echo]:
        small = [c for c in p.creatures if not c.dead and c.card.mv <= 2 and c.land_source is None]
        if not small or not any(c.is_creature or c.is_planeswalker for c in p.library):
            continue
        if not _pay_ability(p, echo.identity_echo, "free"):
            continue
        t = min(small, key=lambda c: (c.card.mv, c.power + c.toughness))
        p.creatures.remove(t)
        _leave(p, t.card)
        check_auras(p, e)
        revealed = []
        while p.library:
            top = p.library.pop(0)
            if top.is_creature or top.is_planeswalker:
                random.shuffle(revealed)
                p.library.extend(revealed)
                e["events"].append(i18n.t("{p}: {echo_name} – {t_card_name} ins Exil, {top_name} aufs Feld", p=i18n.t(p.name), echo_name=echo.name, t_card_name=t.card.name, top_name=top.name))
                put_back(p, top, "battlefield", step, e, opp)
                break
            revealed.append(top)


def prepare_abilities(p, step, e):
    """Main 2: Hexhaven Dueling Arena macht eine Kreatur mit Zauberhaelfte prepared ({2} nach ihrem Angriff, sonst
    {4}); Codie macht alle eigenen Kreaturen prepared."""
    for arena in [c for c in p.lands if c.arena_prepare]:
        if arena.land_colors not in p.open:
            continue
        cands = [c for c in p.creatures if not c.dead and c.card.prepared and not c.prepared]
        if not cands:
            continue
        t = max(cands, key=lambda c: (c.attacked == step, c.card.prepared[1].mv))
        n = arena.arena_prepare[0] if t.attacked == step else arena.arena_prepare[1]
        p.open.remove(arena.land_colors)
        if not _pay_open(p, ((n, ()),), treasure=False):
            p.open.append(arena.land_colors)
            continue
        t.prepared = True
        e["events"].append(i18n.t("{p}: {arena_name} – {t_card_name} wird prepared", p=i18n.t(p.name), arena_name=arena.name, t_card_name=t.card.name))
    for land in [x for x in p.lands if x.prepare_land]:  # SOS Skycoach Waypoint: wie die Arena
        cands = [c for c in p.creatures if not c.dead and c.card.prepared and not c.prepared]
        if not cands or land.land_colors not in p.open:
            continue
        p.open.remove(land.land_colors)
        if not _pay_open(p, land.prepare_land, treasure=False):
            p.open.append(land.land_colors)
            continue
        t = max(cands, key=lambda c: (c.attacked == step, c.card.prepared[1].mv))
        t.prepared = True
        e["events"].append(i18n.t("{p}: {arena_name} – {t_card_name} wird prepared", p=i18n.t(p.name),
                                  arena_name=land.name, t_card_name=t.card.name))
    for codie in [c for c in p.creatures if c.card.codie_prepare and not c.dead and not c.tapped
                  and (c.entered < step or c.has("haste"))]:
        cands = [c for c in p.creatures if not c.dead and c.card.prepared and not c.prepared]
        if not cands or not _pay_open(p, codie.card.codie_prepare, treasure=False):
            continue
        codie.tapped = True
        for c in cands:
            c.prepared = True
        e["events"].append(i18n.t("{p}: {codie_card_name} – alle Kreaturen prepared", p=i18n.t(p.name), codie_card_name=codie.card.name))


def emrakul_exile(p, step, e):
    """Main 2: Emrakul fuer {3} aus der Hand exilieren, wenn das Mana sonst ungenutzt bliebe und wir sie auch mit zwei
    weiteren Landdrops nicht normal wirken koennten. Das Land, das am wenigsten fehlt, liefert {C}{C}, bis Emrakul aus
    dem Exil gewirkt wird; Emrakul ist so lange aus dem Exil spielbar."""
    if p.cc_land is not None or not p.lands:
        return
    for card in [c for c in p.hand if c.hand_exile_land]:
        pool, units = _mana(p, step)
        if len(pool) + len(units) + 2 >= card.mv or not _pay_open(p, card.hand_exile_land, treasure=False):
            continue
        p.hand.remove(card)
        p.impulse.append((card, 10 ** 9))
        p.cc_land = _redundant_land(p)
        e["events"].append(i18n.t("{p}: exiliert {card_name} – {p_cc_land_name} liefert {C}{C}", p=i18n.t(p.name), card_name=card.name, p_cc_land_name=p.cc_land.name))
        return


def _artifacts(p):
    return sum(c.is_artifact for c in p.perms) + sum(1 for c in p.creatures if c.card.is_artifact and not c.dead)


def aerid_pump(me, opp, step, e):
    """Vor dem Angriff: Aerid Konstrari {6} (Heartwood-Token, +X/+0), wenn das Lethal bringt oder einen Blocker
    besiegt, der Aerid sonst aufhaelt."""
    for c in [c for c in me.creatures if c.card.aerid_pump and not c.dead and can_attack(c, step)]:
        if not _payable(me, c.card.aerid_pump):
            continue
        x = _artifacts(me) + 1
        before = _attack_value(me, opp, step)
        c.pump += x
        lethal = _attack_value(me, opp, step) >= opp.life > before
        c.pump -= x
        wall = any(not b.tapped and not b.dead and can_block(b, c) and c.power < b.toughness - b.damage <= c.power + x
                   for b in opp.creatures)
        if (lethal or wall) and _pay_ability(me, c.card.aerid_pump, "free"):
            artifact_tokens(me, HEARTWOOD, 1, step, e)
            n = _artifacts(me)
            c.pump += n
            e["events"].append(i18n.t("{me}: {c_card_name} – Heartwood-Token, +{n}/+0", me=i18n.t(me.name), c_card_name=c.card.name, n=n))


def end_step_abilities(p, e, step):
    """Am Ende des gegnerischen Zugs mit freiem Mana: Aerid Konstrari nur fuer den Heartwood-Token, Yoshimaru eine Marke
    auf die gefaehrlichste legendaere Kreatur."""
    for c in [c for c in p.creatures if c.card.aerid_pump and not c.dead]:
        if _pay_open(p, c.card.aerid_pump, treasure=False):
            artifact_tokens(p, HEARTWOOD, 1, step, e)
            e["events"].append(i18n.t("{p}: {c_card_name} – Heartwood-Token", p=i18n.t(p.name), c_card_name=c.card.name))
    for y in [c for c in p.creatures if c.card.yoshi_counter and not c.dead]:
        legends = [c for c in p.creatures if c.card.legendary and not c.dead]
        while legends and _pay_open(p, y.card.yoshi_counter, treasure=False):
            t = max(legends, key=danger)
            t.bonus += 1
            e["events"].append(i18n.t("{p}: {y_card_name} – Marke auf {t_card_name}", p=i18n.t(p.name), y_card_name=y.card.name, t_card_name=t.card.name))


def _through(pairs):
    return resolve_combat([(a.copy(), [b.copy() for b in bs]) for a, bs in pairs])["player"]


def yoshimaru_combat(p, pairs, opp, e, step, attacking):
    """Im Kampf (nach den Blockern): Yoshimaru {6} auf eine legendaere Kampfkreatur, wenn das Lethal bringt, den Kampf
    verbessert oder gegnerisches Lethal verhindert."""
    sources = [c for c in p.creatures if c.card.yoshi_counter and not c.dead]
    own = [a for a, _bs in pairs] if attacking else [b for _a, bs in pairs for b in bs]
    legends = [c for c in own if c.card.legendary and not c.dead]
    for y in sources:
        for _k in range(3):
            if not legends or not _payable(p, y.card.yoshi_counter):
                return
            base = _score(pairs, attacking, opp.life)
            dying = not attacking and _through(pairs) >= p.life
            best = None
            for t in legends:
                old = t.bonus
                t.bonus += 1
                gain = _score(pairs, attacking, opp.life) - base
                if dying and _through(pairs) < p.life:
                    gain += 1000
                t.bonus = old
                if gain > 0 and (best is None or gain > best[0]):
                    best = (gain, t)
            if best is None or not _pay_open(p, y.card.yoshi_counter, treasure=False):
                break
            best[1].bonus += 1
            e["events"].append(i18n.t("{p}: {y_card_name} – Marke auf {x3}", p=i18n.t(p.name), y_card_name=y.card.name, x3=best[1].card.name))


def hapatra_untap(p, step, e):
    """Main 2: Hapatra {2}{U} enttappt den staerksten eigenen Angreifer dieses Zugs (kann dann blocken)."""
    for h in [c for c in p.creatures if c.card.hapatra_untap and not c.dead]:
        while True:
            cands = [c for c in p.creatures if not c.dead and c.tapped and c.attacked == step]
            if not cands or not _pay_ability(p, h.card.hapatra_untap, "free"):
                break
            t = max(cands, key=danger)
            t.tapped = False
            e["events"].append(i18n.t("{p}: {h_card_name} enttappt {t_card_name}", p=i18n.t(p.name), h_card_name=h.card.name, t_card_name=t.card.name))


def fblthp_lost(p, opp, e):
    """Fblthp, Impossibly Lost: der Gegner bekam in unserem Zug Kampfschaden -> N ziehen; ist die Bibliothek dann
    leer, gewinnen wir; Fblthp wird in die Bibliothek gemischt."""
    for f in [c for c in p.creatures if c.card.fblthp_lost]:
        _draw(p, f.card.fblthp_lost)
        e["events"].append(i18n.t("{p}: {f_card_name} zieht {f_card_fblthp_lost}", p=i18n.t(p.name), f_card_name=f.card.name, f_card_fblthp_lost=f.card.fblthp_lost))
        if not p.library:
            opp.lost = True
            e["events"].append(i18n.t("{p}: gewinnt durch {f_card_name} (Bibliothek leer)", p=i18n.t(p.name), f_card_name=f.card.name))
        if not f.dead:
            p.creatures.remove(f)
            p.library.insert(random.randrange(len(p.library) + 1), f.card)


CARD_TYPES = (("artifact", lambda c: c.is_artifact), ("creature", lambda c: c.is_creature),
              ("enchantment", lambda c: c.is_enchantment), ("instant", lambda c: c.is_instant),
              ("sorcery", lambda c: c.is_instant_sorcery and not c.is_instant),
              ("planeswalker", lambda c: c.is_planeswalker))


def uldaros_pick(p, opp, budget):
    """Uldaros Theorix: je Kartentyp hoechstens eine Nichtland-Karte aus dem Friedhof, zusammen Manawert <= budget.
    Zuerst Removal mit lohnendem Ziel, dann der hoechste Gesamt-Manawert, dann die meisten Kreaturen."""
    alive = any(not c.dead for c in p.creatures)
    cands = [c for c in dict.fromkeys(p.graveyard) if not c.is_land and c.mv <= budget and c.alts
             and not c.x_counters and not c.x_search_basics and legend_ok(p, c)
             and (not c.removal or c.removal[4] == "etb" or has_target(c, p, opp))
             and (not c.is_aura or c.removal or alive)]
    best = ((0, 0, 0), [])

    def search(k, chosen, mv):
        nonlocal best
        if k == len(CARD_TYPES):
            score = (sum(1 for c in chosen if c.removal and c.removal[4] != "etb"), mv,
                     sum(c.is_creature for c in chosen))
            if score > best[0]:
                best = (score, list(chosen))
            return
        search(k + 1, chosen, mv)
        for c in cands:
            if CARD_TYPES[k][1](c) and c not in chosen and mv + c.mv <= budget:
                chosen.append(c)
                search(k + 1, chosen, mv + c.mv)
                chosen.pop()
    search(0, [], 0)
    return sorted(best[1], key=lambda c: (not c.removal, -c.mv))


def uldaros_copies(p, opp, card, step, e):
    """Uldaros Theorix (nur gewirkt): die gewaehlten Karten werden exiliert, ihre Kopien kostenlos gewirkt; bleibende
    Karten werden Token, Instants und Sorceries verschwinden danach."""
    for c in uldaros_pick(p, opp, card.uldaros_cast):
        if c not in p.graveyard:
            continue
        p.graveyard.remove(c)
        e["events"].append(i18n.t("{p}: {card_name} wirkt eine Kopie von {c_name}", p=i18n.t(p.name), card_name=card.name, c_name=c.name))
        p.cast_count += 1
        if c.is_instant_sorcery:
            _resolve(p, opp, c, step, e, to_exile=True)
        else:
            _resolve(p, opp, c._replace(is_token=True), step, e)


def combat_locked(me, opp):
    """Yuriko, Blade of the Mighty: waehrend des Kampfs keine Zauber und keine Faehigkeiten ausser Mana."""
    return any(c.card.combat_lock and not c.dead for c in me.creatures + opp.creatures)


def no_enter_triggers(p):
    """Karn, Argent Defender (bei einem der beiden Spieler): Artefakte und Kreaturen loesen beim Betreten nichts aus."""
    return any(c.card.no_enter_triggers and not c.dead for q in (p, p.opponent) if q is not None
               for c in q.creatures)


def artifact_tokens(p, kind, n, step, e):
    """Artefakt-Token erschaffen (Treasure, Heartwood, Lotus). Draconic Visitor: stattdessen 5/5-Dragons mit Flying
    (614.1). Gibt True zurueck, wenn die Artefakte wirklich entstanden sind."""
    if n <= 0:
        return False
    holo = next((c.card.holo_tokens for c in p.creatures if c.card.holo_tokens is not None and not c.dead), None)
    if holo is not None:  # Holo-Engineer
        make_tokens(p, [(n, holo)], step, e, p.opponent, "Holo-Engineer")
        return False
    if any(c.card.artifact_tokens_dragons and not c.dead for c in p.creatures):
        make_tokens(p, [(n, DRAGON)], step, e, p.opponent, "Draconic Visitor")
        return False
    if kind == "treasure":
        p.treasures += n
    else:
        p.perms += [kind] * n
    return True


def hydra_spread(p, e):
    """Guiding Hydra zu Kampfbeginn: eine Marke von ihr auf jede andere eigene Kreatur, wenn mindestens 2 davon
    profitieren."""
    for h in list(p.creatures):
        if not h.card.hydra_spread or h.dead or h.bonus < 1:
            continue
        others = [c for c in p.creatures if c is not h and not c.dead]
        if len(others) < 2:
            continue
        h.bonus -= 1
        for c in others:
            c.bonus += 1
        e["events"].append(i18n.t("{p}: {h_card_name} verteilt Marken", p=i18n.t(p.name), h_card_name=h.card.name))
    bury((p,) if p.opponent is None else (p, p.opponent), e)


def peace_combat(me, opp, step, e):
    """Peace in Our Time zu Beginn des Kampfs von me (Nutzer 2026-11-05): ziehen (dann kein Angriff), wenn me ohnehin
    nicht angreifen wuerde; nie, wenn der Gegner als Besitzer dadurch 12 Marken haette. Gibt True zurueck, wenn
    gezogen."""
    if opp is None:
        return False
    entries = [(owner, k) for owner in (me, opp) for k in owner.peace if any(x is k["card"] for x in owner.perms)]
    if not entries or choose_attackers(me.creatures, opp.creatures, opp.life, me.life, step):
        return False
    if any(owner is opp and k["count"] + 1 + counter_boost(opp) >= 12 for owner, k in entries):
        return False
    for owner, k in entries:
        _draw(me)
        k["count"] += 1 + counter_boost(owner)
    e["events"].append(i18n.t("{me}: Peace in Our Time – zieht, greift nicht an", me=i18n.t(me.name)))
    return True


def kobayashi_upkeep(p, opp, step, e):
    """Kobayashi Maru Scenario im eigenen Upkeep: Hail (die gefaehrlichste gegnerische Kreatur bis Manawert 3 auf
    die Hand), wenn es ein Ziel gibt, sonst Sensors (zwei ziehen), dann Transport (zwei Officers), Hail ohne Ziel;
    zuletzt Abandon Ship: wir verlieren."""
    p.kobayashi = [k for k in p.kobayashi if any(x is k["card"] for x in p.perms)]
    for k in p.kobayashi:
        used = k["used"]
        target = None
        if "hail" not in used and opp is not None:
            target = choose_target(("bounce", 0, (("mv_le", 3),), False, "spell", False), p, opp)
        if target is not None:
            mode = "hail"
            opp.creatures.remove(target)
            if not target.card.is_token:
                (target.owner or opp).hand.append(target.base_card or target.card)
            _leave(opp, target.card)
        elif "sensors" not in used:
            mode = "sensors"
            _draw(p, 2)
        elif "transport" not in used:
            mode = "transport"
            make_tokens(p, [(2, k["card"].kobayashi)], step, e, opp, k["card"].name)
        elif "hail" not in used:
            mode = "hail"
        else:
            mode = "abandon"
            p.life = min(p.life, 0)
            p.lost = True  # auch mit Georgiou
        used.append(mode)
        e["events"].append(i18n.t("{p}: {x2} – {mode}", p=i18n.t(p.name), x2=k['card'].name, mode=mode))


def kobayashi_ok(me, opp, card):
    """Kobayashi Maru Scenario nur kurz vor dem Sieg (Nutzer 2026-11-03): unsere Kreaturen schaffen das Leben des
    Gegners in hoechstens drei Angriffen (Summe der Power)."""
    if card.kobayashi is None or opp is None:
        return True
    power = sum(max(0, c.power) for c in me.creatures if not c.dead and not c.card.defender)
    return 3 * power >= opp.life


def mogis_upkeep(me, opp, e):
    """SDS Mogis, God of Slaughter von opp im Upkeep von me: me opfert seine schwaechste Kreatur nur, wenn der Schaden
    sonst toedlich waere (Edikt-Regel: schwaechste Kreatur), sonst nimmt er den Schaden (Torbran: +2)."""
    for src, card in static_sources(opp):
        if not card.upkeep_punish:
            continue
        dmg = card.upkeep_punish + red_bonus(opp, card)
        alive = [c for c in me.creatures if not c.dead]
        if alive and me.life <= dmg and not prevented(me):
            pick = min(alive, key=_value)
            pick.dead = True
            e["events"].append(i18n.t("{me}: opfert {pick_card_name} für {card_name}", me=i18n.t(me.name),
                                      pick_card_name=pick.card.name, card_name=card.name))
            bury((me,), e)
        else:
            deal_noncombat(opp, me, dmg, e)
            e["events"].append(i18n.t("{opp}: {card_name} – {n} Schaden an {me}", opp=i18n.t(opp.name),
                                      card_name=card.name, n=dmg, me=i18n.t(me.name)))


def god_sync(p, step, e):
    """Theros-Gott (SDS Mogis): ab Devotion N zu seinen Farben eine Kreatur mit seiner Power/Toughness, darunter
    wieder nur ein Permanent. Er bleibt dasselbe Objekt, kann also angreifen, wenn er seit Zugbeginn da ist."""
    for card in [x for x in p.perms if isinstance(x, Card) and x.god_devotion]:
        if devotion(own_permanents(p), card.god_devotion[0]) >= card.god_devotion[1]:
            p.perms.remove(card)
            pw, tg, kw = card.god_pt
            c = Creature(card._replace(is_creature=True, power=pw, toughness=tg, kw=kw), -1)
            c.base_card = card
            p.creatures.append(c)
            e["events"].append(i18n.t("{p}: {card_name} wird zur Kreatur", p=i18n.t(p.name), card_name=card.name))
    for c in [c for c in p.creatures if not c.dead and c.base_card is not None and c.base_card.god_devotion]:
        card = c.base_card
        if devotion(own_permanents(p), card.god_devotion[0]) < card.god_devotion[1]:
            p.creatures.remove(c)
            p.perms.append(card)
            e["events"].append(i18n.t("{p}: {card_name} ist keine Kreatur mehr", p=i18n.t(p.name),
                                      card_name=card.name))


def upkeep_triggers(me, opp, step, e):
    """Zu Beginn jedes Upkeeps (beider Spieler): Verdant Kraken erschafft ein Tentacle fuer seinen Kontrolleur; Command
    the Stage kommt auf die Hand, wenn ein Gegner seines Besitzers im letzten Zug Schaden ausserhalb des Kampfs
    bekam."""
    kobayashi_upkeep(me, opp, step, e)
    if opp is not None:
        mogis_upkeep(me, opp, e)
    for x in [x for x in me.perms if x.ds9_reveal]:  # Deep Space 9
        ds9_reveal(me, opp, x.ds9_reveal, step, e)
    me.peace = [k for k in me.peace if any(x is k["card"] for x in me.perms)]
    if opp is not None and any(k["count"] >= 12 for k in me.peace):  # Peace in Our Time: gewonnen
        opp.life = min(opp.life, 0)
        opp.lost = True  # auch mit Georgiou
        e["events"].append(i18n.t("{me}: Peace in Our Time – gewonnen", me=i18n.t(me.name)))
    for c in list(me.creatures):  # Vash: zu Beginn des eigenen Upkeeps Surveil
        if c.card.upkeep_surveil and not c.dead:
            surveil_cards(me, [c.card.upkeep_surveil], e, c.card.name)
    for p in (me, opp):  # De-evolve: ab Threshold die verzauberte Kreatur exilieren
        if p is None or p.opponent is None or len(p.graveyard) < 7:
            continue
        for lock in [l for l in p.lock_links if l["aura"].threshold_exile]:
            holder, cr = p.opponent, lock["creature"]
            if any(cr is x for x in holder.creatures):
                holder.creatures.remove(cr)
                _leave(holder, cr.card)
                exile_own(cr.owner or holder, cr.base_card or cr.card)
                e["events"].append(i18n.t("{p}: {x2} exiliert {cr_card_name}", p=i18n.t(p.name), x2=lock['aura'].name, cr_card_name=cr.card.name))
            destroy_permanent(p, lock["aura"], e)
    for p in (me, opp):
        if p is me:  # Troubling Tribbles: im eigenen Upkeep je eine Token-Kopie, hoechstens 20 (Nutzer 2026-11-05)
            tribbles = [x for x in p.creatures if x.card.tribble_copy and not x.dead]
            for c in tribbles[:max(0, 20 - len(tribbles))]:
                make_tokens(p, [(1, c.card._replace(is_token=True))], step, e, p.opponent, c.card.name)
        for c in list(p.creatures):  # Quark: zu Beginn jedes Upkeeps ein Treasure
            if c.card.quark and not c.dead:
                artifact_tokens(p, "treasure", 1, step, e)
        for c in list(p.creatures):
            if c.card.upkeep_token is not None and not c.dead:
                make_tokens(p, [(1, c.card.upkeep_token)], step, e, p.opponent, c.card.name)
                if p.opponent is not None:  # das Token ist ein Land (Forest): Landfall
                    on_land(p, p.opponent, c.card.upkeep_token, step, e, with_mana=False)
        foe = p.opponent
        if foe is not None and foe.noncombat_step == step - 1:
            for card in [g for g in p.graveyard if g.noncombat_recur]:
                p.graveyard.remove(card)
                p.hand.append(card)
                e["events"].append(i18n.t("{p}: {card_name} aus dem Friedhof auf die Hand", p=i18n.t(p.name), card_name=card.name))


def end_step_prepare(players, e):
    """Zu Beginn jedes Endsegments: Bloodline Recollector wird prepared, wenn in diesem Zug 3 oder mehr Kreaturen
    gestorben sind (beide Spieler)."""
    for p in players:  # SOS Ennis, Conciliator's Duelist: exilierte Karten kommen zurueck
        back, p.sos_flicker = getattr(p, "sos_flicker", []), []
        for card in back:
            put_onto_battlefield(p, card, p.now, e, p.opponent)
    died = sum(p.deaths - p.deaths_mark for p in players)
    for p in players:  # SOS Joined Researchers: jedes Endsegment, wenn ein Gegner mehr Handkarten hat
        if p.opponent is not None and len(p.opponent.hand) > len(p.hand):
            prepare_by(p, "end_opp_hand", e)
    if died >= 2:  # SOS Emeritus of Woe: nur im eigenen Endsegment (players[0] ist am Zug)
        prepare_by(players[0], "end_deaths2", e)
    if died < 3:
        return
    for p in players:
        for c in p.creatures:
            if c.card.prepared and c.card.prepared[0] == "deaths3" and not c.dead and not c.prepared:
                c.prepared = True
                e["events"].append(i18n.t("{p}: {c_card_name} wird prepared", p=i18n.t(p.name), c_card_name=c.card.name))


def jace_died(p, e):
    """Der Jace-Token faellt auf 0 Loyalty und kommt in den Friedhof (704.5i), er stirbt also (700.4): Ausloeser
    "another creature or planeswalker you control dies" (Edgar, Ancient Bloodlord; Massacre Girl)."""
    walker_died(p, "Jace", e)


def walker_died(p, name, e):
    """Ein Planeswalker von p stirbt (704.5i, 700.4): Ausloeser "another creature or planeswalker you control dies"."""
    e["events"].append(i18n.t("{p}: {name} stirbt", p=i18n.t(p.name), name=name))
    for c in p.creatures:
        if c.dead:
            continue
        gain_life(p, c.card.ally_death_life)
        if c.card.ally_death_ping:
            dmg, life = c.card.ally_death_ping
            deal_noncombat(p, p.opponent, dmg, e)
            gain_life(p, life)


def jace_present(p):
    """Liegt ein Jace-Token? Mit Sanctum Lurker auch mit 0 Loyalty."""
    return p.jace.loyalty > 0 or p.jace.zero_alive


def grant_sources(p):
    """Karten, die Planeswalkern Faehigkeiten geben oder bei Aktivierungen ausloesen (Permanents und Kreaturen)."""
    return list(p.perms) + [c.card for c in p.creatures if not c.dead]


def walker_engine(p):
    """Gibt es Karten fuer den erweiterten Jace (L2a)? Sonst bleibt alles wie bisher."""
    return p.jace.zero_alive or any(c.walker_grants or c.walker_no_death or c.loyalty_draw or c.loyalty_paradox
                                    or c.kiora_attack or c.copy_grant for c in grant_sources(p))


def _jace_zero(p, before, e):
    """Jace ist auf 0 gefallen: mit Sanctum Lurker bleibt er liegen, sonst stirbt er (704.5i)."""
    if p.jace.loyalty > 0:
        return
    p.jace.loyalty = 0  # nie negativ
    if any(c.walker_no_death for c in grant_sources(p)):
        p.jace.zero_alive = True
        return
    if before > 0 or p.jace.zero_alive:
        p.jace.zero_alive = False
        jace_died(p, e)


def walker_abilities(p):
    """Loyalty-Faehigkeiten des Jace-Tokens: eigene (-1 Surveil, -3 Ziehen) und verliehene."""
    out = [(-1, (("surveil", 1),), "Jace"), (-3, (("draw", 1),), "Jace")]
    for card in grant_sources(p):
        out += [(cost, atoms, card.name) for cost, atoms in card.walker_grants]
    out += _copy_abilities(p)
    return out


def _copy_abilities(p):
    """Way of the Cryomancer: eine verliehene Kopier-Faehigkeit (mehrere Quellen geben dieselbe Faehigkeit)."""
    costs = sorted({card.copy_grant for card in grant_sources(p) if card.copy_grant}, reverse=True)
    return [(costs[0], (("copy_next",),), "Cryomancer")] if costs else []


def copy_rank(p, opp, pool, spells):
    """(Rang, Gleichstand) der Kopie des ersten Instants/Sorcery, den die Main Phase wirken wuerde: 8 Lethal (der
    Schaden doppelt reicht), 6 Removal mit einem zweiten gueltigen Ziel, 4 Ziehen, 2 sonst etwas (Token, Marken,
    Schaden); 0 nichts."""
    if pool is None or spells is None or opp is None:
        return 0, 0
    chosen = best_cast_reduced(spells, land_key(pool), any(not c.dead for c in p.creatures), True)[1]
    first = next((c for c in chosen if c.is_instant_sorcery), None)
    if first is None:
        return 0, 0
    face = max((sum(a[1] for a in m if a[0] == "face") for m in first.modes), default=0)
    if face and 2 * face >= opp.life:
        return 8, face
    spec = first.removal
    if spec:
        if spec[0] == "edict":
            n = sum(1 for c in opp.creatures if not c.dead)
        elif spec[0] in ("sweep", "sweep_damage"):
            n = 0
        else:
            n = len(valid_targets(spec, p, opp))
        if n >= 2:
            return 6, n
    if first.draws:
        return 4, first.draws
    if first.modes or first.creates_tokens or face:
        return 2, face
    return 0, 0


def walker_options(p, opp, step, phase, pool=None, spells=None):
    """Bewertete Faehigkeiten, beste zuerst: (Rang, Gleichstand, Kosten, Effekte, Quelle, Ziel). Rang wie
    simulation.walker_rank; Warlord als Removal nur gegen die gefaehrlichste Kreatur, die 2 Schaden toeten; Mana nur in
    Main 1, wenn es einen weiteren Zauber ermoeglicht (606.6: Minus-Kosten nur mit genug Loyalty)."""
    if not jace_present(p) or p.jace.used:
        return []
    sources = grant_sources(p)
    sculptor = any(c.loyalty_draw for c in sources)
    alive_opp = [c for c in opp.creatures if not c.dead] if opp is not None else []
    best_threat = max(alive_opp, key=danger) if alive_opp else None
    opts = []
    for cost, atoms, src in walker_abilities(p):
        if cost < 0 and p.jace.loyalty < -cost:
            continue
        kinds = {a[0] for a in atoms}
        target = None
        rank, tie = walker_rank(atoms, opp.life if opp is not None else 99, len(p.lands),
                                any(not c.dead for c in p.creatures), tokens=True)
        if "bolt" in kinds and opp is not None:
            cdmg, fdmg = next(a[1:] for a in atoms if a[0] == "bolt")
            kill = [c for c in alive_opp if not hexproof(c) and ward_ok(p, c) and c.toughness - c.damage <= cdmg
                    and not c.has("indestructible")]
            if rank < 7 and phase in ("start", "main1"):  # vor dem Kampf (Feld wie in Main 1)
                for t in kill:  # tötet den Blocker, der Lethal verhindert
                    t.dead = True
                    v = _attack_value(p, opp, step)
                    t.dead = False
                    if v + fdmg >= opp.life:
                        rank, target = 7, t
                        break
            if rank < 7 and best_threat is not None and best_threat in kill:
                rank, target = 6, best_threat
            if rank == 7 and target is None and kill:
                target = max(kill, key=danger)
        if "sac_token" in kinds:
            small = [c for c in p.creatures if not c.dead and c.power + c.toughness < 8]
            if not small:
                continue
            target = min(small, key=lambda c: (not c.card.is_token, c.power + c.toughness, c.card.mv))
            rank, tie = 5, 8
        if "mana" in kinds:
            if phase != "main1" or pool is None or spells is None:
                continue
            extra = [a[1] for a in atoms if a[0] == "mana"]
            if not best_cast_reduced(spells, land_key(pool + extra), True, True)[0] > \
                    best_cast_reduced(spells, land_key(pool), True, True)[0]:
                continue
            rank, tie = 2, 0
        if kinds == {"surveil"} and not p.library:
            continue
        if "copy_next" in kinds:
            if phase != "main1":
                continue
            rank, tie = copy_rank(p, opp, pool, spells)
        if rank <= 0:
            continue
        opts.append((rank, (1 if sculptor and cost <= -2 else 0, tie), cost, atoms, src, target))
    return sorted(opts, key=lambda o: (o[0], o[1]), reverse=True)


def activate_walker(p, opp, step, e, opt):
    """Fuehrt eine Loyalty-Faehigkeit des Jace-Tokens aus. Gibt Mana zurueck (Way of the Pyromancer)."""
    _rank, _tie, cost, atoms, src, target = opt
    before = p.jace.loyalty
    if cost < 0:
        p.jace.loyalty = max(0, p.jace.loyalty + cost)
    elif cost > 0:
        _jace_add(p, cost, e)
    p.jace.used = True
    e["events"].append(i18n.t("{p}: Jace {x2}{cost} ({src}) (Loyalty {p_jace_loyalty})", p=i18n.t(p.name), x2='+' if cost > 0 else '', cost=cost, src=src, p_jace_loyalty=p.jace.loyalty))
    activation_tokens(p, step, e)
    mana = _grant_atoms(p, opp, atoms, step, e, target, jace=True)
    loyalty_triggers(p, cost, e)
    _jace_zero(p, before, e)
    return mana


def _grant_atoms(p, opp, atoms, step, e, target, jace=False):
    """Effekte der Jace-Faehigkeiten und der verliehenen Faehigkeiten (auch auf echten Planeswalkern). Gibt Mana
    zurueck."""
    mana = []
    for a in atoms:
        kind = a[0]
        if kind == "surveil":
            binned = surveil(p.library, a[1], p.hand, p.lands)
            p.graveyard.extend(binned)
            if binned:
                library_to_graveyard(p)
            if jace:
                p.jace.surveils += 1
                p.jace.surveil_lands += len(binned)
            mark_surveil(p, e)
        elif kind == "draw":
            _draw(p, a[1])
            if jace:
                p.jace.acts += 1
                if p.jace.first is None:
                    p.jace.first = step
        elif kind == "token":
            make_tokens(p, [(a[1], a[2])], step, e, opp, "Jace")
        elif kind == "sac_token":
            if target is not None and target in p.creatures:
                target.dead = True
                e["events"].append(i18n.t("{p}: opfert {target_card_name}", p=i18n.t(p.name), target_card_name=target.card.name))
                bury((p,), e)
            make_tokens(p, [(1, a[1])], step, e, opp, "Jace")
        elif kind == "bolt":
            if target is not None and target in (opp.creatures if opp is not None else []):
                pay_ward(p, target, e)
                target.damage += a[1]
            deal_noncombat(p, opp, a[2], e)
            bury((p, opp), e)
        elif kind == "face":
            deal_noncombat(p, opp, a[1], e)
        elif kind == "life":
            gain_life(p, a[1])
        elif kind == "counter_lands":
            alive = [c for c in p.creatures if not c.dead]
            if alive:
                pick = max(alive, key=lambda c: (can_attack(c, step), danger(c)))
                pick.bonus += len(p.lands)
        elif kind == "mana":
            mana.append(a[1])
        elif kind == "copy_next":
            p.copy_next = step
            e["events"].append(i18n.t("{p}: der nächste Instant/Sorcery wird kopiert", p=i18n.t(p.name)))
    return mana


def loyalty_triggers(p, cost, e):
    """Ausloeser einer Loyalty-Aktivierung (Jace-Token oder echter Planeswalker): Gideon the Oathless, Way of the Mind
    Sculptor (2+ Marken entfernt), Way of the Paradox."""
    if p.opponent is not None:  # Gideon the Oathless
        for g in p.opponent.creatures:
            if g.card.opp_loyalty_ping and not g.dead:
                deal_noncombat(p.opponent, p, g.card.opp_loyalty_ping, e)
    for card in grant_sources(p):
        if card.loyalty_draw and cost != "X" and cost <= -2:  # Way of the Mind Sculptor
            _draw(p, card.loyalty_draw)
        if card.loyalty_paradox:  # Way of the Paradox
            gain_life(p, 1)
            p.extra_lands += 1


def activation_tokens(p, step, e):
    """"Whenever you activate a loyalty ability, create ..." (Ajani Unrelenting): der Ausloeser kommt ueber die
    Faehigkeit und loest vorher auf (405.2)."""
    for w in list(p.walkers):
        if w.card.activation_tokens:
            make_tokens(p, w.card.activation_tokens, step, e, p.opponent, w.card.name)


# ---------------------------------------------------------------------------------------------------------------------
# Echte Planeswalker (L2)
# ---------------------------------------------------------------------------------------------------------------------

PW_DEFER = {"team_pump", "attack_buff", "mill_top"}  # erst nach den Zaubern aus Main 1 (Chandra: freies Mana steht fest)


def pw_abilities(p, w):
    """Eigene Loyalty-Faehigkeiten und verliehene ("Planeswalkers you control have ...")."""
    return list(w.card.pw_abilities) + [(cost, atoms) for card in grant_sources(p) for cost, atoms in card.walker_grants] \
        + [(cost, atoms) for cost, atoms, _src in _copy_abilities(p)]


def _x_cost(w, cost):
    """-X: so viel wie moeglich, ohne dass der Planeswalker stirbt (X = Loyalty - 1)."""
    return -(w.loyalty - 1) if cost == "X" else cost


def _bounce_target(p, opp):
    cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(p, c)]
    return max(cands, key=danger) if cands else None


def _kill_target(p, opp, toughness_hit):
    """Gefaehrlichste gegnerische Kreatur, die toughness_hit Schaden (bzw. -T) toetet."""
    cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(p, c)
             and (c.toughness - c.damage <= toughness_hit or (c.touched and toughness_hit > 0))]
    return max(cands, key=danger) if cands else None


def _buffed_lethal(p, opp, step, pw, tw, kw):
    """Waere der Angriff mit +pw/+tw und Schluesselwoertern fuer alle eigenen Kreaturen Lethal?"""
    alive = [c for c in p.creatures if not c.dead]
    saved = [(c.pump, c.tpump, set(c.extra)) for c in alive]
    for c in alive:
        c.pump += pw
        c.tpump += tw
        c.extra |= set(kw)
    lethal = _attack_value(p, opp, step) >= opp.life
    for c, (pu, tp, ex) in zip(alive, saved):
        c.pump, c.tpump, c.extra = pu, tp, ex
    return lethal


def pw_rank(p, opp, w, cost, atoms, step, phase, pool=None, spells=None):
    """(Rang, Gleichstand, Ziel) einer Loyalty-Faehigkeit eines echten Planeswalkers; Rang 0 = nicht nutzen.
    8 Lethal, 7 Ultimate (Kosten -6 oder weniger) oder Emblem, 6 Removal, 5 grosses Token, 4 Ziehen, 3 kleines Token,
    2 Plus mit Wert, 1 Plus ohne Wert. Verliehene Faehigkeiten wie beim Jace-Token (walker_rank, Lethal = 8)."""
    kinds = {a[0] for a in atoms}
    if "library_exile" in kinds:  # Jace, Reality Sculptor: ab 25 Loyalty auf unseren Jaces immer
        need = next(a[1] for a in atoms if a[0] == "library_exile")
        total = p.jace.loyalty + sum(x.loyalty for x in p.walkers if x.card.is_jace)
        return (7, 0, None) if total >= need and opp is not None and len(opp.library) > 1 else (0, 0, None)
    if "copy_next" in kinds:  # echte Planeswalker kopieren nur fuer Lethal oder Removal
        rank, tie = copy_rank(p, opp, pool, spells) if phase == "main1" else (0, 0)
        return (rank, tie, None) if rank >= 6 else (0, 0, None)
    life = opp.life if opp is not None else 99
    face = sum(a[1] for a in atoms if a[0] == "face")
    if face and face >= life:
        return 8, face, None
    if any(a[0] == "emblem" for a in atoms) or (cost != "X" and cost <= -6):
        cast_only = all(a[1] in ("cast_draw", "cast_damage") for a in atoms if a[0] == "emblem")             and any(a[0] == "emblem" for a in atoms)
        if not (cast_only and not any(not c.is_land for c in p.hand)):  # Emblem beim Wirken: nur mit Zauber auf der Hand
            return 7, 0, None
        return 0, 0, None
    if kinds & {"surveil", "draw", "token", "sac_token", "bolt", "face", "life", "counter_lands", "mana"} \
            and atoms in [g[1] for card in grant_sources(p) for g in card.walker_grants]:
        return _grant_rank(p, opp, cost, atoms, step, phase, pool, spells)
    alive = [c for c in p.creatures if not c.dead]
    theirs = [c for c in opp.creatures if not c.dead] if opp is not None else []
    if "team_pump" in kinds:
        pw_, tw = next(a[1:3] for a in atoms if a[0] == "team_pump")
        kw = next(a[3] for a in atoms if a[0] == "team_pump")
        if alive and _buffed_lethal(p, opp, step, pw_, tw, kw):
            return 8, 0, None
        return (2, 0, None) if any(not c.tapped for c in alive) else (1, 0, None)
    if "attack_buff" in kinds:
        pw_, tw = next(a[1:3] for a in atoms if a[0] == "attack_buff")
        return (8, 0, None) if alive and _buffed_lethal(p, opp, step, pw_, tw, ("trample",)) else (0, 0, None)
    if "bounce" in kinds:
        t = _bounce_target(p, opp)
        return (6,) + (danger(t), t) if t is not None else (0, 0, None)
    if "bolt_creature" in kinds:
        n = next(a[1] for a in atoms if a[0] == "bolt_creature")
        t = _kill_target(p, opp, n)
        return (6, danger(t), t) if t is not None else (0, 0, None)
    if "lasting_debuff" in kinds:
        _pw, tw = next(a[1:3] for a in atoms if a[0] == "lasting_debuff")
        t = _kill_target(p, opp, tw)
        if t is not None:
            return 6, danger(t), t
        cands = [c for c in theirs if not hexproof(c) and ward_ok(p, c) and c.power > 0]
        return (2, 0, max(cands, key=danger)) if cands else (1, 0, None)
    if "stun_x" in kinds:
        cands = [c for c in theirs if not hexproof(c) and ward_ok(p, c)]
        t = max(cands, key=danger) if cands else None
        if t is None or w.loyalty < 2:
            return 0, 0, None
        return (6, danger(t), t) if t.dmg >= 3 and w.loyalty >= 3 else (2, 0, t)
    if "sweep_except_tokens" in kinds:
        n = next(a[1] for a in atoms if a[0] == "sweep_except_tokens")
        dead_theirs = sum(c.card.mv + c.power for c in theirs if c.toughness - c.damage <= n)
        dead_ours = sum(c.card.mv + c.power for c in alive if not c.card.is_token and c.toughness - c.damage <= n)
        return (6, dead_theirs - dead_ours, None) if dead_theirs > dead_ours else (0, 0, None)
    if "edict_both" in kinds:
        if not theirs:
            return 0, 0, None
        if not alive or min(_value(c) for c in alive) <= min(_value(c) for c in theirs):
            return 6, 0, None
        return 0, 0, None
    if "token" in kinds:
        tok = next(a for a in atoms if a[0] == "token")
        stats = tok[1] * (tok[2].power + tok[2].toughness)
        return (5, stats, None) if stats >= 8 else (3, stats, None)
    if "reanimate_le" in kinds:  # SOS Ral Zarek
        n = next(a[1] for a in atoms if a[0] == "reanimate_le")
        cands = gy_candidates(p, "creature", n)
        return (5, max(c.mv for c in cands), None) if cands else (0, 0, None)
    if "draw" in kinds:
        return 4, next(a[1] for a in atoms if a[0] == "draw"), None
    if "discard_opp" in kinds:  # SOS Ral Zarek
        return (3, 0, None) if opp is not None and opp.hand else (0, 0, None)
    if "opp_discard" in kinds:
        return (4, 0, None) if opp is not None and opp.hand else (0, 0, None)
    if "wheel_creatures" in kinds:
        n = len(alive) + sum(k for x in p.walkers for k, _t in x.card.activation_tokens)
        return (4, n - len(p.hand), None) if n > len(p.hand) else (0, 0, None)
    if "mana" in kinds:
        if phase == "main1" and pool is not None and spells is not None:
            extra = [a[1] for a in atoms if a[0] == "mana"]
            if best_cast_reduced(spells, land_key(pool + extra), True, True)[0] > \
                    best_cast_reduced(spells, land_key(pool), True, True)[0]:
                return 2, 3, None
        return (1, 0, None) if cost != "X" and cost >= 0 else (0, 0, None)
    if "face" in kinds:
        return 2, face, None
    if "surveil" in kinds:
        return (2, 0, None) if p.library else (1, 0, None)
    if "empower_islands" in kinds:
        n = sum("island" in land.land_types for land in p.lands)
        return (2, n, None) if n else (1, 0, None)
    if "shield" in kinds:
        return (2, 0, None) if sum(c.dmg for c in theirs) >= 3 else (0, 0, None)
    return (1, 0, None) if cost != "X" and cost >= 0 else (0, 0, None)


def _grant_rank(p, opp, cost, atoms, step, phase, pool, spells):
    """Verliehene Faehigkeit auf einem echten Planeswalker: Bewertung wie beim Jace-Token (walker_options)."""
    kinds = {a[0] for a in atoms}
    alive_opp = [c for c in opp.creatures if not c.dead] if opp is not None else []
    rank, tie = walker_rank(atoms, opp.life if opp is not None else 99, len(p.lands),
                            any(not c.dead for c in p.creatures), tokens=True)
    target = None
    if "bolt" in kinds and opp is not None:
        cdmg = next(a[1] for a in atoms if a[0] == "bolt")
        t = _kill_target(p, opp, cdmg)
        if rank < 7 and t is not None and t is max(alive_opp, key=danger):
            rank, target = 6, t
        elif rank == 7:
            target = t
    if "sac_token" in kinds:
        small = [c for c in p.creatures if not c.dead and c.power + c.toughness < 8]
        if not small:
            return 0, 0, None
        target = min(small, key=lambda c: (not c.card.is_token, c.power + c.toughness, c.card.mv))
        rank, tie = 5, 8
    if "mana" in kinds:
        if phase != "main1" or pool is None or spells is None:
            return (1, 0, None) if cost >= 0 else (0, 0, None)
        extra = [a[1] for a in atoms if a[0] == "mana"]
        if not best_cast_reduced(spells, land_key(pool + extra), True, True)[0] > \
                best_cast_reduced(spells, land_key(pool), True, True)[0]:
            return (1, 0, None) if cost >= 0 else (0, 0, None)
        rank, tie = 2, 3
    if rank == 7:
        rank = 8
    if rank <= 0 and cost >= 0:
        rank = 1
    return rank, tie, target


def pw_options(p, opp, w, step, phase, pool=None, spells=None):
    """Bewertete Faehigkeiten eines Planeswalkers, beste zuerst: (Rang, Gleichstand, Kosten, Effekte, Ziel).
    606.6: Minus-Kosten nur mit genug Loyalty; eine Minus-Faehigkeit, die ihn auf 0 bringt, nur fuer Lethal, Ultimate
    oder Removal (mit Sanctum Lurker stirbt er bei 0 nicht)."""
    if w.used or w not in p.walkers:
        return []
    no_death = any(c.walker_no_death for c in grant_sources(p))
    opts = []
    for cost, atoms in pw_abilities(p, w):
        real = _x_cost(w, cost)
        if real < 0 and w.loyalty < -real or (cost == "X" and real >= 0):
            continue
        rank, tie, target = pw_rank(p, opp, w, cost, atoms, step, phase, pool, spells)
        if rank <= 0:
            continue
        if w.loyalty + real <= 0 and rank < 6 and not no_death:
            continue
        opts.append((rank, (tie if isinstance(tie, tuple) else (tie,), real), cost, atoms, target))
    return sorted(opts, key=lambda o: (o[0], o[1]), reverse=True)


def pw_loyalty(p, w, n, e=None):
    """Loyalty-Marken auf einen echten Planeswalker; Inspired Tethermage bekommt ihre Marke."""
    if n <= 0:
        return
    w.loyalty += n
    for c in p.creatures:
        if c.card.loyalty_counter and not c.dead:
            c.bonus += c.card.loyalty_counter
    if e is not None:
        e["events"].append(i18n.t("{p}: {w_card_name} +{n} (Loyalty {w_loyalty})", p=i18n.t(p.name), w_card_name=w.card.name, n=n, w_loyalty=w.loyalty))


def activate_pw(p, opp, w, ability, step, e, target=None):
    """Fuehrt eine Loyalty-Faehigkeit eines echten Planeswalkers aus (Kosten zuerst, 606.4). Gibt Mana zurueck."""
    cost, atoms = ability
    real = _x_cost(w, cost)
    if target is None:
        target = pw_rank(p, opp, w, cost, atoms, step, "after")[2]
    if real > 0:
        pw_loyalty(p, w, real)
    else:
        w.loyalty += real
    w.used = True
    e["events"].append(i18n.t("{p}: {w_card_name} {x3}{real} (Loyalty {w_loyalty})", p=i18n.t(p.name), w_card_name=w.card.name, x3='+' if real > 0 else '', real=real, w_loyalty=w.loyalty))
    activation_tokens(p, step, e)
    alive_opp = (lambda: [c for c in opp.creatures if not c.dead]) if opp is not None else (lambda: [])
    if atoms in [g[1] for card in grant_sources(p) for g in card.walker_grants]:
        mana = _grant_atoms(p, opp, atoms, step, e, target)
        loyalty_triggers(p, real, e)
        bury((p, opp) if opp is not None else (p,), e)
        return mana
    mana, cast_top = [], False
    for a in atoms:
        kind = a[0]
        if kind == "token":
            make_tokens(p, [(a[1], a[2])], step, e, opp, w.card.name)
        elif kind == "bounce":
            if target is not None and target in alive_opp():
                pay_ward(p, target, e)
                opp.creatures.remove(target)
                if not target.card.is_token:
                    (target.owner or opp).hand.append(target.base_card or target.card)
                _leave(opp, target.card)
                check_auras(opp, e)
                e["events"].append(i18n.t("{p}: {w_card_name} – {x3} zurück auf die Hand", p=i18n.t(p.name), w_card_name=w.card.name, x3=target.label()))
        elif kind == "draw":
            _draw(p, a[1])
        elif kind == "counters_hand":
            for c in p.creatures:
                if not c.dead:
                    c.bonus += len(p.hand)
        elif kind == "attack_buff":
            p.attack_buff = (a[1], a[2], step)
        elif kind == "lasting_debuff":
            if target is not None and target in alive_opp():
                pay_ward(p, target, e)
                target.lasting.append((a[1], a[2], p, step))
                e["events"].append(i18n.t("{p}: {w_card_name} – {target_card_name} -{x4}/-{x5}", p=i18n.t(p.name), w_card_name=w.card.name, target_card_name=target.card.name, x4=a[1], x5=a[2]))
        elif kind == "edict_both":
            mine = [c for c in p.creatures if not c.dead]
            theirs = alive_opp()
            if mine:
                min(mine, key=_value).dead = True
            if theirs:
                min(theirs, key=_value).dead = True
            bury((p, opp), e)
            if mine:
                make_tokens(p, [(1, a[1])], step, e, opp, w.card.name)
        elif kind == "opp_discard":
            if opp is not None:
                before = [c for c in opp.hand]
                discard(opp, a[1], e)
                gone = [c for c in before if c not in opp.hand]
                if sum(not c.is_land for c in gone) < 2:
                    _draw(p)
        elif kind == "life":
            gain_life(p, a[1])
        elif kind == "lose":  # SOS Professor Dellian Fel
            p.life -= a[1]
        elif kind == "discard_opp" and opp is not None:  # SOS Ral Zarek: nur der Gegner
            discard(opp, a[1], e)
        elif kind == "reanimate_le":  # SOS Ral Zarek: Kreaturenkarte bis Manawert N
            cands = gy_candidates(p, "creature", a[1])
            if cands:
                pick = _best_from_gy(p, cands)
                p.graveyard.remove(pick)
                put_back(p, pick, "battlefield", step, e, opp)
        elif kind == "skip_turns" and opp is not None:  # SOS Ral Zarek: fuenf Muenzen
            heads = sum(random.random() < 0.5 for _k in range(a[1]))
            opp.skip_turns = getattr(opp, "skip_turns", 0) + heads
            e["events"].append(i18n.t("{p}: {w_card_name} – Gegner setzt {n} Züge aus", p=i18n.t(p.name), w_card_name=w.card.name, n=heads))
        elif kind == "emblem":
            p.emblems.append(a[1:])
            e["events"].append(i18n.t("{p}: Emblem von {w_card_name}", p=i18n.t(p.name), w_card_name=w.card.name))
        elif kind == "team_pump":
            for c in p.creatures:
                if not c.dead:
                    c.pump += a[1]
                    c.tpump += a[2]
                    c.extra |= set(a[3])
        elif kind == "wheel_creatures":
            n = sum(1 for c in p.creatures if not c.dead)
            gone = list(p.hand)
            p.graveyard.extend(gone)
            p.hand.clear()
            if gone:
                discarded(p, e, gone)
            _draw(p, n)
        elif kind == "sweep_except_tokens":
            for c in p.creatures + (opp.creatures if opp is not None else []):
                if c.dead or (c in p.creatures and c.card.is_token):
                    continue
                c.damage += a[1]
            e["events"].append(i18n.t("{p}: {w_card_name} – {x3} Schaden an jeder Kreatur außer eigenen Token", p=i18n.t(p.name), w_card_name=w.card.name, x3=a[1]))
        elif kind == "surveil":
            surveil_cards(p, [a[1]], e, w.card.name)
        elif kind == "mana":
            mana.append(a[1])
        elif kind == "stun_x":
            if target is not None and target in alive_opp():
                pay_ward(p, target, e)
                target.tapped = True
                target.stun += -real
                e["events"].append(i18n.t("{p}: {w_card_name} – {target_card_name} getappt, {x4} Stun-Marken", p=i18n.t(p.name), w_card_name=w.card.name, target_card_name=target.card.name, x4=-real))
        elif kind == "mill_top":  # Chandra, Torch of Defiance: wirken statt Schaden
            cast_top = chandra_top(p, opp, w, step, e, sum(x[1] for x in atoms if x[0] == "face"))
        elif kind == "face":
            if not cast_top:
                deal_noncombat(p, opp, a[1], e)
        elif kind == "bolt_creature":
            if target is not None and target in alive_opp():
                pay_ward(p, target, e)
                target.damage += a[1]
        elif kind == "empower_islands":
            _jace_add(p, sum("island" in land.land_types for land in p.lands), e)
        elif kind == "shield":
            p.shield = (a[1], step)
        elif kind == "library_exile" and opp is not None:  # alle Karten bis auf die unterste ins Exil
            e["events"].append(i18n.t("{p}: {w_card_name} exiliert {x3} Karten der Bibliothek", p=i18n.t(p.name), w_card_name=w.card.name, x3=len(opp.library) - 1))
            opp.library = opp.library[-1:]
        elif kind == "copy_next":
            p.copy_next = step
            e["events"].append(i18n.t("{p}: der nächste Instant/Sorcery wird kopiert", p=i18n.t(p.name)))
    loyalty_triggers(p, real, e)
    bury((p, opp) if opp is not None else (p,), e)
    return mana


def pw_phase(p, opp, step, e, phase, pool=None, spells=None):
    """Loyalty-Faehigkeiten echter Planeswalker: "main1" (vor den Zaubern, ausser Pumps fuer den Kampf), "combat"
    (nach den Zaubern aus Main 1, auch frisch gewirkte), "after" (nach Main 2). Gibt Mana zurueck."""
    mana = []
    for w in list(p.walkers):
        opts = pw_options(p, opp, w, step, phase, pool, spells)
        if not opts:
            continue
        best = opts[0]
        if phase == "main1" and {a[0] for a in best[3]} & PW_DEFER:
            continue
        mana += activate_pw(p, opp, w, (best[2], best[3]), step, e, best[4])
        if opp is not None and opp.life <= 0:
            break
    return mana


def walker_check(p, e):
    """704.5i: ein Planeswalker mit 0 Loyalty kommt in den Friedhof (mit Sanctum Lurker nicht)."""
    if not p.walkers or any(c.walker_no_death for c in grant_sources(p)):
        return
    for w in list(p.walkers):
        if w.loyalty <= 0:
            w.loyalty = 0
            p.walkers.remove(w)
            if not w.card.is_token:
                p.graveyard.append(w.card)
            walker_died(p, w.card.name, e)


def chandra_top(p, opp, w, step, e, face):
    """Chandra, Torch of Defiance +1: die oberste Karte ins Exil. Wir wirken sie mit dem freien Mana, wenn sie kein Land
    ist (und ein Ziel hat) - ausser der Schaden (face) ist Lethal. Gibt True zurueck, wenn sie gewirkt wurde (dann kein
    Schaden)."""
    if not p.library:
        return False
    top = p.library.pop(0)
    e["events"].append(i18n.t("{p}: {w_card_name} exiliert {top_name}", p=i18n.t(p.name), w_card_name=w.card.name, top_name=top.name))
    if opp is None or opp.life <= face or top.is_land or not legend_ok(p, top) or not reanimate_ok(p, top)             or (top.removal and top.removal[4] != "etb" and not has_target(top, p, opp)):
        return False
    if not _pay_open(p, _alts(p, top), treasure=False):
        return False
    e["events"].append(i18n.t("{p}: wirkt {top_name} aus dem Exil ({w_card_name})", p=i18n.t(p.name), top_name=top.name, w_card_name=w.card.name))
    p.cast_count += 1
    _resolve(p, opp, top, step, e)
    return True


def pw_target(card, caster, victim, creature_target):
    """Removal "creature or planeswalker": ein echter Planeswalker, wenn es ihn toetet und der Gegner keine Kreatur mit
    Power 4+ hat (hoechster Manawert zuerst); der Jace-Token nur ab 5 Loyalty und ohne Kreatur als Ziel. Gibt einen
    Walker, "jace" oder None zurueck."""
    spec = card.removal
    if not card.hits_walkers or not spec or spec[0] not in ("destroy", "damage"):
        return None
    amount = _amount(spec, caster)
    kill = [w for w in victim.walkers if w.loyalty > 0 and (spec[0] == "destroy" or amount >= w.loyalty)]
    if kill and not any(c.power >= 4 for c in victim.creatures if not c.dead):
        return max(kill, key=lambda w: (w.card.mv, w.loyalty))
    if creature_target is None and jace_present(victim) and victim.jace.loyalty >= 5:
        return "jace"
    return None


def entrust_pick(p):
    """Entrust the Spark: Planeswalker-Karte aus der Bibliothek mit dem hoechsten Manawert, die nicht an der
    Legend-Regel scheitert; None, wenn es keine gibt oder kein Jace-Token zum Opfern da ist."""
    if not jace_present(p):
        return None
    cands = [c for c in p.library if c.is_planeswalker and legend_ok(p, c)]
    return max(cands, key=lambda c: (c.mv, c.loyalty_start, c.name)) if cands else None


def tutor_pick(p):
    """Loyal Tutor: ohne Planeswalker auf der Hand der teuerste Planeswalker der Bibliothek, den wir naechste Runde
    bezahlen koennen (Manawert hoechstens Laender + 1), sonst der billigste; None ohne Planeswalker in der Bibliothek."""
    if any(c.is_planeswalker for c in p.hand):
        return None
    cands = [c for c in p.library if c.is_planeswalker]
    if not cands:
        return None
    ok = [c for c in cands if c.mv <= len(p.lands) + 1]
    return max(ok, key=lambda c: (c.mv, c.name)) if ok else min(cands, key=lambda c: (c.mv, c.name))


def entrust_spark(p, opp, step, e):
    """Opfert den Jace-Token (er stirbt, 700.4) und bringt den gewaehlten Planeswalker aufs Feld, dann mischen."""
    pick = entrust_pick(p)
    if pick is None:
        return
    p.jace.loyalty, p.jace.zero_alive = 0, False
    e["events"].append(i18n.t("{p}: opfert den Jace-Token", p=i18n.t(p.name)))
    jace_died(p, e)
    p.library.remove(pick)
    random.shuffle(p.library)
    e["events"].append(i18n.t("{p}: Entrust the Spark – {pick_name} aufs Feld", p=i18n.t(p.name), pick_name=pick.name))
    if pick.loyalty_start > 0:
        p.walkers.append(Walker(pick, step))
    else:
        p.perms.append(pick)
    permanent_enters(p, opp, pick, step, e)


def loyal_tutor(p, e):
    pick = tutor_pick(p)
    if pick is None:
        return
    p.library.remove(pick)
    random.shuffle(p.library)
    p.library.insert(0, pick)
    e["events"].append(i18n.t("{p}: Loyal Tutor – {pick_name} oben auf die Bibliothek", p=i18n.t(p.name), pick_name=pick.name))


def hit_walker(caster, victim, card, target, e):
    """Removal trifft einen Planeswalker: Zerstoeren oder Schaden (120.3c)."""
    spec = card.removal
    if target == "jace":
        before = victim.jace.loyalty
        victim.jace.loyalty = 0 if spec[0] == "destroy" else max(0, before - _amount(spec, caster))
        e["events"].append(i18n.t("{caster}: {card_name} trifft Jace von {victim} (Loyalty {victim_jace_loyalty})", caster=i18n.t(caster.name), card_name=card.name, victim=i18n.t(victim.name), victim_jace_loyalty=victim.jace.loyalty))
        _jace_zero(victim, before, e)
        return
    if spec[0] == "destroy":
        target.loyalty = 0
    else:
        target.loyalty = max(0, target.loyalty - _amount(spec, caster))
    e["events"].append(i18n.t("{caster}: {card_name} trifft {target_card_name} von {victim} (Loyalty {target_loyalty})", caster=i18n.t(caster.name), card_name=card.name, target_card_name=target.card.name, victim=i18n.t(victim.name), target_loyalty=target.loyalty))
    bury((caster, victim), e)


def expire_until_next_turn(p, step):
    """Zu Beginn des eigenen Zugs enden "until your next turn"-Effekte von p (611.2b)."""
    if p.attack_buff is not None and step > p.attack_buff[2]:
        p.attack_buff = None
    if p.shield is not None and step > p.shield[1]:
        p.shield = None
    if p.opponent is not None:
        for c in p.opponent.creatures:
            c.lasting = [d for d in c.lasting if d[2] is not p or step <= d[3]]


def walker_phase(p, opp, step, e, phase, pool=None, spells=None):
    """Entscheidung zu einem Zeitpunkt: "start" (vor dem Landdrop: nur Ziehen, mit Way of the Paradox alles ausser
    Mana), "main1" (zeitkritisch: Lethal, Removal, Mana, Marken nach Laendern; mit Kiora jede Faehigkeit), "after"
    (nach Main 2: die beste). Gibt Mana zurueck."""
    opts = walker_options(p, opp, step, phase, pool, spells)
    if not opts:
        return []
    best = opts[0]
    kinds = {a[0] for a in best[3]}
    sources = grant_sources(p)
    if phase == "start":
        go = kinds == {"draw"} or (any(c.loyalty_paradox for c in sources) and "mana" not in kinds)
        if go and copy_waits(p):
            go = False
    elif phase == "main1":
        go = best[0] >= 6 or bool(kinds & {"mana", "counter_lands", "copy_next"}) or any(c.kiora_attack
                                                                                       for c in sources)
    else:
        go = True
    return activate_walker(p, opp, step, e, best) if go else []


def copy_waits(p):
    """Mit Way of the Cryomancer und einem Instant/Sorcery auf der Hand wartet der Jace-Token bis Main 1 (dort wird
    zwischen Ziehen und Kopieren gewaehlt)."""
    return bool(_copy_abilities(p)) and any(c.is_instant_sorcery for c in p.hand)


def _jace_activate(p, step, e, allow_surveil):
    loyalty, lands = p.jace.loyalty, p.jace.surveil_lands
    if p.jace.try_activate(p.hand, p.library, step, battlefield=p.lands, allow_surveil=allow_surveil):
        activation_tokens(p, step, e)
        if p.opponent is not None:  # Gideon the Oathless: Schaden fuer jede Loyalty-Aktivierung
            for g in p.opponent.creatures:
                if g.card.opp_loyalty_ping and not g.dead:
                    deal_noncombat(p.opponent, p, g.card.opp_loyalty_ping, e)
        if loyalty > 0 and p.jace.loyalty <= 0:
            _jace_zero(p, loyalty, e)
        if p.jace.loyalty == loyalty - 3:
            p.drawn += 1
            e["events"].append(i18n.t("{p}: Jace −3, zieht eine Karte (Loyalty {p_jace_loyalty})", p=i18n.t(p.name), p_jace_loyalty=p.jace.loyalty))
        else:
            mark_surveil(p, e)
            binned = p.jace.surveil_lands - lands
            e["events"].append(i18n.t("{p}: Jace −1, Surveil 1", p=i18n.t(p.name)) + (i18n.t(" (Land abgelegt)") if binned else "")
                               + i18n.t(" (Loyalty {loyalty})", loyalty=p.jace.loyalty))


def jace_turn_start(p, step, e=None):
    """Rundenbeginn: Ausloeser "zu Beginn deines Zugs", danach ab 3 Loyalty eine Karte ziehen."""
    p.jace.used = False
    for pc, t_in in list(p.jace_perms):
        if t_in < step:
            for ef in recurring_effects(pc):
                if ef[1] == "trigger" and ef[3] == "turn":
                    _jace_add(p, ef[2], e)
    e = e if e is not None else {"events": []}
    if walker_engine(p):
        walker_phase(p, p.opponent, step, e, "start")
    else:
        _jace_activate(p, step, e, False)


def prevented(p):
    """The Needs of the Many: aller Schaden an p wird in diesem Zug verhindert."""
    return p.prevent_turn is not None and p.prevent_turn == p.now


def deal_noncombat(src, victim, amount, e):
    """Schaden ausserhalb des Kampfs von src an den Spieler victim (direkter Schaden). Jedes Ereignis gibt Kreaturen
    wie Massacre Girl ("whenever an opponent is dealt noncombat damage") ihre Marken."""
    if amount <= 0 or victim is None or prevented(victim):
        return
    victim.life -= amount
    victim.noncombat_step = victim.now
    src.dealt_direct += amount
    for c in src.creatures:  # Killian: Seek eine Karte mit Manawert = Schaden, im naechsten Endsegment abwerfen
        if c.card.noncombat_seek and not c.dead:
            cands = [x for x in src.library if x.mv == amount]
            if cands:
                pick = random.choice(cands)
                src.library.remove(pick)
                src.hand.append(pick)
                src.seek_discard.append(pick)
                e["events"].append(i18n.t("{src}: {c_card_name} – Seek {pick_name}", src=i18n.t(src.name), c_card_name=c.card.name, pick_name=pick.name))
    e["face"] = e.get("face", 0) + amount
    for c in src.creatures:
        if c.card.noncombat_counter and not c.dead:
            c.bonus += c.card.noncombat_counter
    team = sum(c.card.noncombat_team_pump for c in src.creatures if not c.dead)
    if team:  # Master of Barbs
        for c in src.creatures:
            if not c.dead:
                c.pump += team


def gain_life(p, n, events=1):
    """Lebensgewinn; events: Zahl der einzelnen Lebensgewinne (Lyra: jeder loest einmal aus, die Menge zaehlt nicht).
    Marken nur fuer Kreaturen, die noch leben (nach dem Kampfschaden); die Quelle selbst darf dabei gestorben sein."""
    if n <= 0:
        return
    first = p.gained == 0
    p.life += n
    p.gained += n
    for em in getattr(p, "emblems", ()):  # SOS Professor Dellian Fel
        if em and em[0] == "lifegain_drain" and p.opponent is not None:
            p.opponent.life -= n
    if first:  # SOS Leech Collector: "for the first time each turn"
        prepare_by(p, "first_life")
    events *= 1 + sum(1 for c in p.creatures if c.card.lifegain_double and not c.dead)  # Dr. Beverly Crusher
    for _ in range(events):
        for c in p.creatures:  # Dina, Flesh Sower
            if c.card.lifegain_perpetual and not c.dead:
                perpetual_pump(c, c.card.lifegain_perpetual, c.card.lifegain_perpetual)
        for c in p.creatures:  # auch eine im selben Kampf gestorbene Lyra loest aus (gleichzeitig mit dem Schaden)
            if c.card.lifegain_counter:
                k, typ = c.card.lifegain_counter
                if typ == "self":  # Unflinching Hortimancer
                    if not c.dead:
                        c.bonus += k
                    continue
                for x in p.creatures:
                    if not x.dead and typ in x.card.creature_types:
                        x.bonus += k
            if c.card.lifegain_counter_types:  # SOS Blech: jede eigene Kreatur eines der Typen
                k, types = c.card.lifegain_counter_types
                for x in p.creatures:
                    if not x.dead and set(types) & set(x.card.creature_types):
                        x.bonus += k
            if c.card.lifegain_lotus and not c.dead and c.once.get("lotus") != p.now:  # Kwia: einmal pro Zug
                c.once["lotus"] = p.now
                artifact_tokens(p, LOTUS, 1, p.now, {"events": []})
            if c.card.lifegain_draw and c.once.get("lifegain") != p.now:  # Bloombrute: einmal pro Zug
                c.once["lifegain"] = p.now
                _draw(p, c.card.lifegain_draw)
        for x in p.perms:  # SOS Comforting Counsel: eine Wachstumsmarke je Lebensgewinn
            if isinstance(x, Card) and x.growth_counter:
                p.sos_growth = getattr(p, "sos_growth", {})
                p.sos_growth[x.name] = p.sos_growth.get(x.name, 0) + 1
        loyalty = sum(c.lifegain_loyalty for c in p.perms) + sum(c.card.lifegain_loyalty for c in p.creatures)
        if loyalty and jace_present(p):  # Way of the Mentor: nur auf einen vorhandenen Jace
            _jace_add(p, loyalty)
        for w in list(p.walkers):  # Way of the Mentor auf jeden Planeswalker, Ajani Resolute auf sich selbst
            pw_loyalty(p, w, loyalty + ("lifegain_loyalty" in w.card.pw_static))


def combat_life(att, dfn, res):
    """Lifelink nach dem Kampfschaden (vor dem Aufraeumen der gestorbenen Kreaturen)."""
    gain_life(att, res["lifelink_attacker"], res["lifelink_events_attacker"])
    gain_life(dfn, res["lifelink_defender"], res["lifelink_events_defender"])


def mark_surveil(p, e=None, events=1):
    """Wir haben gesurveilt (events: Zahl der einzelnen Surveils). Ausloeser "whenever you scry or surveil": Prudent
    Fateseer (alle +N/+0, einmal pro Zug), Saheeli, Consul of Oversight (Token, einmal pro Zug), Proft ({2} mit freiem
    Mana: Marke und eine Karte, bei jedem Surveil)."""
    p.surveilled = True
    for c in p.creatures:
        if c.card.surveil_attack:
            c.lifted = True
    if e is None:
        e = {"events": []}
    for c in list(p.creatures):
        card = c.card
        if c.dead:
            continue
        if card.surveil_counter_all:  # Denzilore Fatehold: bei jedem Surveil
            for x in p.creatures:
                if not x.dead:
                    x.bonus += card.surveil_counter_all * events
        if card.surveil_self_pump:  # Diviner of Victory
            c.pump += card.surveil_self_pump[0] * events
            c.tpump += card.surveil_self_pump[1] * events
        if card.surveil_team_pump and c.once.get("surveil_pump") != p.now:
            c.once["surveil_pump"] = p.now
            for x in p.creatures:
                if not x.dead:
                    x.pump += card.surveil_team_pump
            e["events"].append(i18n.t("{p}: {card_name} – alle +{card_surveil_team_pump}/+0", p=i18n.t(p.name), card_name=card.name, card_surveil_team_pump=card.surveil_team_pump))
        if card.surveil_tokens and c.once.get("surveil_token") != p.now:
            c.once["surveil_token"] = p.now
            make_tokens(p, card.surveil_tokens, p.now, e, p.opponent, card.name)
        if card.surveil_pay:
            for _ in range(events):
                if not _pay_ability(p, ((card.surveil_pay, ()),), "free"):
                    break
                c.bonus += 1
                _draw(p)
                e["events"].append(i18n.t("{p}: {card_name} zahlt {{card_surveil_pay}}: Marke und eine Karte", p=i18n.t(p.name), card_name=card.name, card_surveil_pay=card.surveil_pay))


def emblem_cast(p, step, e):
    """Embleme "whenever you cast a spell": eine Karte ziehen (Chandra, Chill of Compliance) bzw. 5 Schaden an ein
    beliebiges Ziel (Chandra, Torch of Defiance): Lethal an den Gegner, sonst die gefaehrlichste Kreatur, die stirbt,
    sonst an den Gegner."""
    opp = p.opponent
    for em in list(p.emblems):
        if em[0] == "cast_draw":
            _draw(p)
        elif em[0] == "cast_damage" and opp is not None:
            n = em[1]
            t = None if opp.life <= n else _kill_target(p, opp, n)
            if t is None:
                deal_noncombat(p, opp, n, e)
            else:
                t.damage += n
                e["events"].append(i18n.t("{p}: Emblem – {n} Schaden an {t_card_name}", p=i18n.t(p.name), n=n, t_card_name=t.card.name))
                bury((p, opp), e)


def on_cast(p, card, step, e):
    """Ein Zauber wurde gewirkt: Jace-Ausloeser, Marken fuer Zauber mit Ziel beim Gegner (Danitha)."""
    _jace_on_cast(p, card, step, e)
    turn, n = getattr(p, "sos_casts", (None, 0))  # SOS Emeritus of Conflict: dritter Zauber in diesem Zug
    p.sos_casts = (step, n + 1 if turn == step else 1)
    if p.sos_casts[1] == 3:
        prepare_by(p, "third_spell", e)
    if p.sos_casts[1] == 2:  # SDS Stella Lee: zweiter Zauber in diesem Zug (nicht durch sich selbst)
        for c in [c for c in p.creatures if c.card.second_spell_impulse and not c.dead
                  and not (c.card is card and c.entered == step)]:
            for _ in range(c.card.second_spell_impulse):
                if p.library:
                    top = p.library.pop(0)
                    p.impulse.append((top, p.own_turns + 1))
                    e["events"].append(i18n.t("{p}: {c_card_name} – {top_name} ins Exil (spielbar)", p=i18n.t(p.name),
                                              c_card_name=c.card.name, top_name=top.name))
    sos_on_cast(p, card, step, e)
    sos_copy_on_cast(p, card, step, e)
    if card.is_creature:  # SOS Abigale: nicht durch sich selbst (sie ist beim Wirken noch nicht im Spiel)
        prepare_by(p, "creature_cast", e,
                   skip=next((c for c in reversed(p.creatures) if c.card is card and c.entered == step), None))
    foe = p.opponent
    for c in list(foe.creatures) if foe is not None else ():  # Nyota Uhura, Kai Winn
        if c.dead:
            continue
        if c.card.uhura_number and c.once.get("uhura") == card.mv:
            _draw(foe)
            e["events"].append(i18n.t("{foe}: {c_card_name} – zieht ({card_name})", foe=i18n.t(foe.name), c_card_name=c.card.name, card_name=card.name))
        if c.card.kai_name and c.once.get("kai") is not None and c.once.get("kai") == card.name:
            p.life -= 3
            e["events"].append(i18n.t("{foe}: {c_card_name} – {p} verliert 3 Leben", foe=i18n.t(foe.name), c_card_name=c.card.name, p=i18n.t(p.name)))
    if not card.is_creature:
        for side in (p, foe):  # Lt. Cmdr. Data: jeder Nichtkreatur-Zauber
            for c in (side.creatures if side is not None else ()):
                if c.card.data_counter and not c.dead:
                    c.bonus += 1
        for st in _station_ready(p):  # Romulan Bird-of-Prey
            if st["card"].cast_charge and st["creature"] is None:
                add_charge(p, st, st["card"].cast_charge)
                update_stations(p, step, e)
    if card.cast_copy and not card.is_token:  # Combadge: Token-Kopie
        tok = card._replace(is_token=True)
        p.perms.append(tok)
        permanent_enters(p, foe, tok, step, e)
        e["events"].append(i18n.t("{p}: {card_name} – Kopie", p=i18n.t(p.name), card_name=card.name))
    if card.choices and card.is_instant_sorcery:  # 700.2a: Modi beim Wirken gewaehlt (Permanents: card_effects)
        face_dilemma(p, step, e)
        riku_modes(p, card, step, e)
    if not card.is_creature:
        mission_trigger(p, "noncreature_cast", step, e)
    if card.is_enchantment:  # Dathon: ziehen, bei einer Saga 2 Schaden an jedem Gegner
        for c in [c for c in p.creatures if c.card.enchant_cast_draw and not c.dead]:
            _draw(p)
            e["events"].append(i18n.t("{p}: {c_card_name} zieht", p=i18n.t(p.name), c_card_name=c.card.name))
            if card.saga and p.opponent is not None:
                deal_noncombat(p, p.opponent, 2, e)
    if not card.is_creature:  # Tal Shiar Analyst
        for c in p.creatures:
            if c.card.cast_untap and not c.dead:
                c.tapped = False
    if card.is_planeswalker:  # Sparks Ablaze: der Rabatt gilt nur fuer den naechsten Planeswalker
        p.next_pw = 0
    if card.hand_exile_land and p.cc_land is not None and not any(c == card for c, _l in p.impulse):
        p.cc_land = None  # aus dem Exil gewirkt: das Land liefert wieder nur sein Mana
    if p.emblems:
        emblem_cast(p, step, e)
    if card.is_creature:  # Flickering Hound: eine andere eigene Kreatur blinken (wertvollster Betreten-Effekt)
        for h in list(p.creatures):
            if h.card.cast_blink and not h.dead:
                cands = [c for c in p.creatures if c is not h and not c.dead and not c.card.is_token
                         and not (c.entered == step and c.card == card) and etb_rank(c.card) > 0]
                if cands:
                    t = max(cands, key=lambda c: (etb_rank(c.card), c.card.mv))
                    blink(p, t, step, e, h.card.name)
    if card.is_artifact or card.is_creature:  # Traxos
        for c in p.creatures:
            if c.card.untap_on_cast and not c.dead:
                c.tapped = False
    if card.equip or (not card.removal and (card.is_instant_sorcery or card.is_aura) and any(
            a[0] in ("pump", "counter") for m in card.modes for a in m)):
        for c in p.creatures:  # Danitha, Sword of Hope: einmal pro Zug
            if c.card.own_target_draw and not c.dead and c.once.get("own_target") != p.now:
                c.once["own_target"] = p.now
                _draw(p)
                e["events"].append(i18n.t("{p}: {c_card_name} zieht", p=i18n.t(p.name), c_card_name=c.card.name))
    foe = p.opponent
    if foe is not None:
        for c in foe.creatures:  # Solarium Sentry
            if c.card.opp_cheap_cast_life and not c.dead and card.mv <= c.card.opp_cheap_cast_life[0]:
                gain_life(foe, c.card.opp_cheap_cast_life[1])
    if not card.is_creature:
        p.noncreature_cast = True
        for c in p.creatures:
            if c.card.prowess and not c.dead:  # mehrfaches Prowess loest mehrfach aus (702.108b)
                c.pump += int(c.card.prowess)
                c.tpump += int(c.card.prowess)
            if c.card.cast_counter and not c.dead:  # Chandra's Emberling
                c.bonus += c.card.cast_counter
        team = sum(c.card.cast_team_pump for c in p.creatures if not c.dead)
        if team:  # Winter, Team Player
            for c in p.creatures:
                if not c.dead:
                    c.pump += team
        for c in list(p.creatures):
            if c.card.cast_token is not None and not c.dead:
                token = Creature(c.card.cast_token, step)
                p.creatures.append(token)
                e["events"].append(i18n.t("{p}: {c_card_name} – Token {token_card_name}", p=i18n.t(p.name), c_card_name=c.card.name, token_card_name=token.card.name))
                creature_enters(p, token, step, e, cast=False)
    if card.targets_opp:
        for c in p.creatures:
            if c.card.target_cast_counter and not c.dead:
                c.bonus += c.card.target_cast_counter
                e["events"].append(i18n.t("{p}: {c_card_name} +{c_card_target_cast_counter}/+{c_card_target_cast_counter}", p=i18n.t(p.name), c_card_name=c.card.name, c_card_target_cast_counter=c.card.target_cast_counter))
    cast_triggers(p, card, step, e)


def targets_creature(card):
    """Hat der Zauber eine Kreatur als Ziel (Repartee)? Removal mit Kreatur-Ziel (nicht "any target", kein Edikt
    oder Massenremoval), Pumps, Marken, -N/-0 und verliehene Schluesselwoerter auf "target creature"."""
    spec = card.removal
    if spec and spec[0] not in ("sweep", "sweep_damage", "edict") and not spec[3]:
        return True
    return targets_own_creature(card) or bool(card.debuff)


def targets_own_creature(card):
    """Zauber, den wir auf eine eigene Kreatur wirken: Pump, Marke oder Schluesselwort auf "target creature"."""
    if card.removal or not (card.is_instant_sorcery or card.is_aura):
        return False
    return bool(card.grant_kw) or any(a[0] in ("pump", "counter") for m in card.modes for a in m)


_COLOR_WORDS = {"white": "W", "blue": "U", "black": "B", "red": "R", "green": "G"}
_TYPE_FLAGS = {"artifact": "is_artifact", "enchantment": "is_enchantment", "instant": "is_instant",
               "planeswalker": "is_planeswalker", "legendary": "legendary", "creature": "is_creature"}


def cast_matches(kind, card):
    """Passt der gewirkte Zauber zum Filter eines Ausloesers? "type:<Wort>": Farbe, Kartentyp oder Kreaturtyp
    ("Whenever you cast a Villain spell")."""
    if kind.startswith("type:"):
        word = kind[5:]
        if word in _COLOR_WORDS:
            return _COLOR_WORDS[word] in colors_of_alts(card.alts)
        if word in _TYPE_FLAGS:
            return bool(getattr(card, _TYPE_FLAGS[word]))
        if word == "spacecraft":  # alle TRK-Raumschiffe haben Station (Rutherford)
            return bool(card.station)
        if word == "historic":  # 700.6: legendaer, Artefakt oder Saga (SDS Jhoira)
            return bool(card.legendary or card.is_artifact or card.saga)
        return word in card.creature_types
    return _CAST_FILTERS[kind](card)


_CAST_FILTERS = {
    "instsorc": lambda c: c.is_instant_sorcery,
    "instsorc_creature": lambda c: c.is_instant_sorcery and targets_creature(c),
    "noncreature": lambda c: not c.is_creature,
    "creature": lambda c: c.is_creature,
    "creature_spacecraft": lambda c: c.is_creature or bool(c.station),  # Picard
    "own_creature": targets_own_creature,
    "multicolor": lambda c: len(colors_of_alts(c.alts)) >= 2,
    "spell": lambda c: True,
}


def mana_spent(p, card):
    """Fuer den Zauber ausgegebenes Mana (Opus): die billigste Bezahlung nach Kostensenkung."""
    alts = _alts(p, card) or card.alts
    extra = min(instsorc_reduction(p, card), min((g for g, _cols in card.alts), default=0))  # SOS: Mana fuer
    return min((g + sum(n for _c, n in cols) for g, cols in alts), default=0) + extra  # Instants/Sorceries zaehlt


def cast_triggers(p, card, step, e):
    """Ausloeser "Whenever you cast ..." eigener Kreaturen und Permanents (Card.cast_trig). Opus: ab 5 ausgegebenem
    Mana die grossen Effekte statt ("instead") bzw. zusaetzlich ("also")."""
    spent = None
    if card.is_instant_sorcery:
        for x in p.perms:  # Aria of Flame: Vers-Marke, dann Schaden in Hoehe der Marken an den Gegner
            if isinstance(x, Card) and x.verse and p.opponent is not None:
                p.verse[id(x)] = p.verse.get(id(x), 0) + 1
                deal_noncombat(p, p.opponent, p.verse[id(x)] + red_bonus(p, x), e)
    for src, source in static_sources(p):
        for kind, atoms, big, mode in source.cast_trig:
            if not cast_matches(kind, card):
                continue
            if big or any("spent" in a for a in atoms):
                spent = mana_spent(p, card) if spent is None else spent
            if big and spent >= 5:
                atoms = big if mode == "instead" else atoms + big
            atoms = tuple(tuple(spent if x == "spent" else card.mv if x == "mv" else x for x in a) for a in atoms)
            atoms = tuple(("team_pump", converge_colors(p, card), 0) if a[0] == "converge_team_pump" else a
                          for a in atoms)  # SOS Magmablood Archaic: +1/+0 je Farbe des Zaubers
            cast_effects(p, src, source, atoms, step, e)


def riku_modes(p, card, step, e):
    """SDS Riku of Many Paths: eigener modaler Zauber - bis zu X Modi, X = Zahl der gewaehlten Modi des Zaubers (wie
    choose_modes). Reihenfolge: Bird-Token, Marke und Trample fuer Riku, oberste Karte ins Exil (bis Ende des naechsten
    eigenen Zugs spielbar)."""
    n, subs = card.choices
    if card.modes_all_empty_hand and not p.hand:
        n = len(subs)
    x = min(n, len(subs))
    for riku in [c for c in p.creatures if c.card.riku_modal and not c.dead]:
        if x >= 1:
            make_tokens(p, [(1, BIRD)], step, e, p.opponent, riku.card.name)
        if x >= 2:
            riku.bonus += 1
            riku.extra.add("trample")
        if x >= 3 and p.library:
            top = p.library.pop(0)
            p.impulse.append((top, p.own_turns + 1))
        e["events"].append(i18n.t("{p}: {riku} – {x} Modi", p=i18n.t(p.name), riku=riku.card.name, x=min(x, 3)))


def face_dilemma(p, step, e):
    """TRK: p waehlt Modi fuer einen Zauber oder eine Faehigkeit (700.2a/b, 700.17) - "Whenever you face a dilemma"-Ausloeser
    eigener Kreaturen und Permanents, einmal je Zauber bzw. Faehigkeit, egal wie viele Modi."""
    p.dilemmas_turn += 1  # Captain Benjamin Sisko
    for card in [g for g in p.graveyard if g.lorca_return]:  # Gabriel Lorca: mit freiem Mana zurueck
        if free_units(p) >= 1 and _pay_open(p, card.lorca_return, treasure=False):
            p.graveyard.remove(card)
            p.hand.append(card)
            e["events"].append(i18n.t("{p}: {card_name} aus dem Friedhof auf die Hand", p=i18n.t(p.name), card_name=card.name))
    for card in [x for x in p.perms if x.dilemma_bounce_self]:  # Tell Me What You See: wieder wirken
        p.perms.remove(card)
        p.hand.append(card)
        e["events"].append(i18n.t("{p}: {card_name} zurück auf die Hand", p=i18n.t(p.name), card_name=card.name))
    for src, source in static_sources(p):
        if source.dilemma_trig:
            cast_effects(p, src, source, source.dilemma_trig, step, e, "Dilemma")


def cast_effects(p, src, source, atoms, step, e, label="Auslöser beim Wirken"):
    """Effekte eines Ausloesers beim Wirken; src: die ausloesende Kreatur (None bei Nichtkreatur-Permanents)."""
    opp = p.opponent
    alive = [c for c in p.creatures if not c.dead]
    for atom in atoms:
        kind = atom[0]
        if kind in ("pump", "kw", "counter", "unblockable") and src is None:
            continue
        if kind == "pump":
            src.pump += atom[1]
            src.tpump += atom[2]
        elif kind == "kw":
            src.extra |= set(atom[1])
        elif kind == "unblockable":
            src.extra.add("unblockable")
        elif kind == "counter":
            src.bonus += atom[1]
        elif kind == "counter_all":
            for c in alive:
                c.bonus += atom[1]
        elif kind == "counter_others":
            for c in alive:
                if c is not src:
                    c.bonus += atom[1]
        elif kind == "target_counter":
            pick = buff_target(p, step)
            if pick is not None:
                pick.bonus += atom[1]
        elif kind == "team_pump":
            for c in alive:
                c.pump += atom[1]
                c.tpump += atom[2]
        elif kind == "face" and opp is not None:
            deal_noncombat(p, opp, atom[1] + red_bonus(p, source), e)
        elif kind == "bolt" and opp is not None and atom[1] > 0:  # "any target": Regel wie bei Removal-Schaden
            cast_removal(source._replace(removal=("damage", atom[1], (), True, "spell", False), empower_x=""),
                         p, opp, e, step)
        elif kind == "drain" and opp is not None:
            opp.life -= atom[1]
            gain_life(p, atom[2])
        elif kind == "draw":
            _draw(p, atom[1])
        elif kind == "discard":
            for _k in range(atom[1]):
                gone = choose_discard(p)
                if gone is not None:
                    p.hand.remove(gone)
                    p.graveyard.append(gone)
                    discarded(p, e, [gone])
        elif kind == "token":
            make_tokens(p, [(atom[1], atom[2])], step, e, opp, source.name)
        elif kind == "surveil":
            surveil_cards(p, [atom[1]], e, source.name)
        elif kind == "flicker_opp" and opp is not None and p.turn_start == p.now:  # SOS Conciliator's Duelist
            cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(p, c)]
            if cands:
                attackers = [c for c in p.creatures if not c.dead and can_attack(c, step)]
                target = stopping_blocker(p, opp, attackers) if attackers else None
                target = target if target is not None and target in cands else max(cands, key=danger)
                if pay_ward(p, target, e):
                    flicker(opp, target, step, e, source.name)
                    p.sos_exiled_step = step
        elif kind == "mill_opp" and opp is not None:  # SOS Exhibition Tidecaller: der Gegner millt
            _mill(opp, atom[1], e, source.name)
        elif kind == "mana_power" and src is not None:  # SOS Molten-Core Maestro: {R} in Hoehe der Power
            p.open += [(atom[1],)] * max(0, src.power)
        elif kind == "impulse_next" and p.library:  # SOS Elemental Mascot: bis Ende des naechsten eigenen Zugs
            top = p.library.pop(0)
            p.impulse.append((top, p.own_turns + 1))
        elif kind == "reanimate_creature":  # SOS Forum Necroscribe: die staerkste Kreaturenkarte
            cands = gy_candidates(p, "creature")
            if cands:
                pick = _best_from_gy(p, cands)
                p.graveyard.remove(pick)
                put_back(p, pick, "battlefield", step, e, opp)
        elif kind == "base_power":  # Asymmetry Sage: die eigene Kreatur, die am meisten gewinnt (Angreifer zuerst)
            gain = [c for c in alive if c.card.power < atom[1]]
            ready = lambda c: not c.tapped and not c.card.defender and (c.entered < step or c.has("haste"))
            pick = (max(gain, key=lambda c: (ready(c), atom[1] - c.card.power)) if gain
                    else max(alive, key=lambda c: atom[1] - c.card.power, default=None))
            if pick is not None:
                pick.pump += atom[1] - pick.card.power
    e["events"].append(i18n.t("{p}: {source_name} – {label}", p=i18n.t(p.name), source_name=source.name, label=i18n.t(label)))


def _tapped_lands(p):
    """Laender einer Art (gleiche Farben), die getappt sind: mehr Laender dieser Art als offenes Mana davon."""
    lands = Counter(land.land_colors for land in p.lands)
    units = Counter(p.open)
    return {cols: n - min(n, units[cols]) for cols, n in lands.items()}


def basic_names_in_library(p):
    return {c.name for c in p.library if c.is_basic}


def search_basics(p, x, e, source=""):
    """Bis zu x Basic Lands mit verschiedenen Namen aus der Bibliothek auf die Hand, danach mischen. Zuerst Laender mit
    neuen Farben (nicht auf dem Feld oder der Hand), dann die haeufigsten in der Bibliothek."""
    have = set().union(*(c.land_colors for c in p.lands + [h for h in p.hand if h.is_land])) if p.lands or p.hand \
        else set()
    count = Counter(c.name for c in p.library if c.is_basic)
    first = {c.name: c for c in p.library if c.is_basic}
    names = sorted(count, key=lambda n: (-len(set(first[n].land_colors) - have), -count[n], n))[:x]
    for name in names:
        card = first[name]
        p.library.remove(card)
        p.hand.append(card)
    random.shuffle(p.library)
    if names:
        e["events"].append(i18n.t("{p}: {source} sucht {x3}", p=i18n.t(p.name), source=source, x3=', '.join(names)))


def free_units(p):
    """Wie viel offenes Mana frei ist: danach bleibt jede vorher bezahlbare Instant-/Flash-/Cycling-Karte bezahlbar."""
    n = 0
    while n < len(p.open):
        rest = list(p.open)
        for _ in range(n + 1):
            rest.pop()
        if any(pay(rest, need) is None for need in _reserved(p)):
            break
        n += 1
    return n


def _redundant_land(p, lands=None):
    """Land, das am wenigsten fehlt: farblos zuerst, sonst das Land, dessen Farben am haeufigsten vorkommen; bei
    Gleichstand ein getapptes Land, dann ein Basic Land."""
    lands = p.lands if lands is None else lands
    count = Counter(col for land in lands for col in set(land.land_colors))
    tapped = _tapped_lands(p)
    return max(lands, key=lambda land: (min((count[c] for c in land.land_colors), default=99),
                                          tapped[land.land_colors] > 0, land.is_basic))


def fetch_land_tapped(p, opp, card, step, e):
    """Basic Land (bzw. eines Landtyps, mit basic_planet auch eine Planet-Karte) getappt aus der Bibliothek aufs Feld,
    danach mischen: zuerst neue Farben, dann der haeufigste Name. Das Land loest beim Betreten aus (getappt)."""
    have = set().union(*(c.land_colors for c in p.lands)) if p.lands else set()
    cands = [c for c in p.library if (c.is_basic and (not card.basic_type or card.basic_type in c.land_types))
             or (card.basic_planet and c.is_land and "planet" in c.land_types)]
    if not cands:
        return
    count = Counter(c.name for c in cands)
    pick = max(cands, key=lambda c: (len(set(c.land_colors) - have), count[c.name], c.name))
    p.library.remove(pick)
    random.shuffle(p.library)
    p.lands.append(pick)
    e["events"].append(i18n.t("{p}: {card_name} sucht {pick_name} (getappt)", p=i18n.t(p.name), card_name=card.name, pick_name=pick.name))
    if opp is not None or p.opponent is not None:
        on_land(p, opp if opp is not None else p.opponent, pick, step, e, with_mana=False)


def search_basic_type(p, kind, e, source=""):
    """Basic Land eines Landtyps ("plains") aus der Bibliothek auf die Hand, danach mischen (Oberth-Class Starship)."""
    pick = next((c for c in p.library if c.is_basic and kind in c.land_types), None)
    if pick is None:
        return
    p.library.remove(pick)
    p.hand.append(pick)
    random.shuffle(p.library)
    e["events"].append(i18n.t("{p}: {source} sucht {pick_name}", p=i18n.t(p.name), source=source, pick_name=pick.name))


def planet_tokens(p, opp, n, step, e, source=""):
    """TRK: n getappte New-Planet-Token (Land, Mana jeder Farbe); jedes loest Landfall aus. Getappt: ihr Mana fehlt
    bis zum naechsten Enttappen (p.open bleibt, wie es ist)."""
    for _ in range(n):
        p.lands.append(NEW_PLANET)
        on_land(p, opp if opp is not None else p.opponent, NEW_PLANET, step, e, with_mana=False)
    if n:
        e["events"].append(i18n.t("{p}: {source} – {n} New-Planet-Token", p=i18n.t(p.name), source=source, n=n))


def _lose_land(p, land):
    """Ein eigenes Land verlaesst das Spielfeld (Opfern, Zerstoeren): sein offenes Mana fehlt; Token verschwinden."""
    if not _tapped_lands(p)[land.land_colors] and land.land_colors in p.open:
        p.open.remove(land.land_colors)
    p.lands.remove(land)
    if not land.is_token:
        p.graveyard.append(land)


def live_missions(p):
    """Quest-Missionen, die noch im Spiel sind (weggefallene werden entfernt)."""
    p.missions = [m for m in p.missions if any(x is m["card"] for x in p.perms)]
    return p.missions


def mission_trigger(p, kind, step, e, creature=None, with_mana=True):
    """TRK Quest-Missionen: erst eine Quest-Marke, dann der Effekt (ab der Schwelle der staerkere). Gibt Mana zurueck
    (Exploratory Mission ab 5 Marken {R}{R}, nur wenn with_mana)."""
    mana = []
    for m in live_missions(p):
        trig, token, need = m["card"].mission
        if trig != kind:
            continue
        add_quest(p, m)
        full = m["quest"] >= need
        name = m["card"].name
        if kind == "artifact_enters":
            make_tokens(p, [(2 if full else 1, token)], step, e, p.opponent, name)
        elif kind == "noncreature_cast":
            _draw(p)
            if not full:
                gone = choose_discard(p)
                if gone is not None:
                    p.hand.remove(gone)
                    p.graveyard.append(gone)
                    discarded(p, e, [gone])
            e["events"].append(i18n.t("{p}: {name} – zieht", p=i18n.t(p.name), name=name) + ("" if full else i18n.t(", wirft ab")))
        elif kind == "creature_dies" and p.opponent is not None:
            p.opponent.life -= 2 if full else 1
            e["events"].append(i18n.t("{p}: {name} – {p_opponent} verliert {x4} Leben", p=i18n.t(p.name), name=name, p_opponent=i18n.t(p.opponent.name), x4=2 if full else 1))
        elif kind == "landfall":
            while p.library:
                top = p.library.pop(0)
                if not top.is_land:
                    p.impulse.append((top, p.own_turns))
                    p.combat_impulse.append(top)
                    e["events"].append(i18n.t("{p}: {name} exiliert {top_name} (in diesem Zug spielbar)", p=i18n.t(p.name), name=name, top_name=top.name))
                    break
            if full and with_mana:
                mana += [("R",), ("R",)]
        elif kind == "creature_enters" and creature is not None:
            creature.bonus += 2 if full else 1
            e["events"].append(i18n.t("{p}: {name} – Marke auf {creature_card_name}", p=i18n.t(p.name), name=name, creature_card_name=creature.card.name))
    return mana


def saboteur_copy(p, new, e):
    """Dominion Saboteur (selbst gesetzt): Kopie der staerksten Kreatur auf dem Feld (Power + Toughness mit Marken,
    dann Manawert), nicht legendaer, mit ihren +1/+1-Marken; ohne Kreatur kommt er als er selbst."""
    cands = [c for side in (p, p.opponent) if side is not None for c in side.creatures
             if not c.dead and c is not new and not c.card.saboteur_copy]
    if not cands:
        return
    t = max(cands, key=lambda c: (c.power + c.toughness, c.card.mv, c.card.name))
    new.base_card = new.base_card or new.card
    new.card = t.card._replace(legendary=False, is_token=new.card.is_token)
    new.bonus += t.bonus
    e["events"].append(i18n.t("{p}: Dominion Saboteur kommt als Kopie von {t_card_name}", p=i18n.t(p.name), t_card_name=t.card.name))


def seen_cards(p):
    """Nichtland-Karten von p, die der Gegner gesehen hat: Feld (Kreaturen, Permanents) und Friedhof."""
    if p is None:
        return []
    cards = [c.base_card or c.card for c in p.creatures if not c.card.is_token] + list(p.perms) + list(p.graveyard)
    return [c for c in cards if not c.is_land and not c.is_token]


def ally_enters(p, new):
    """Deanna Troi: andere eigene Kreaturen kommen mit zusaetzlichen Marken (614.1c); Sickbay: Leben."""
    new.bonus += sum(c.card.ally_enter_counter for c in p.creatures if c is not new and not c.dead)
    for card in p.perms:
        gain_life(p, card.creature_enter_life)
    if p.naked_turn is not None and p.naked_turn == p.now:  # The Naked Time II
        new.bonus += 1
        new.extra.add("haste")


def kira_enters(p, new):
    """Kira Nerys: eine andere eigene Kreatur kommt: +N/+N bis Rundenende; kommt sie waehrend unseres Angriffs (nach
    dem Erklaeren der Angreifer, vor den Blockern), kommt sie getappt und angreifend (506.3, ohne Angriffs-Ausloeser)."""
    kiras = [c for c in p.creatures if not c.dead and c is not new and (c.card.kira_attack or c.card.kira_pump)]
    for k in kiras:
        new.pump += k.card.kira_pump
        new.tpump += k.card.kira_pump
    if p.kira_join is not None and any(k.card.kira_attack for k in kiras) and any(
            c.attacked == p.now and not c.dead for c in p.creatures if c is not new):
        new.tapped = True
        new.attacked = p.now
        p.kira_join.append(new)


def creature_enters(p, new, step, e, opp=None, cast=True):
    """Eine Kreatur kam ins Spiel (schon in p.creatures): Leben (Greenhouse Propagator), Marken auf eine Kreatur, die
    in diesem Zug kam (Mabel), Team-Pump nach Artefakten (Craterclaw Colossus), Land gegen Token (Tenured
    Tethermage), Mill und Land zurueck (Primal Witchstalker), Exil aus der Hand des Gegners (Null Summoner, nur wenn
    gewirkt)."""
    if new.card.saboteur_copy:  # Dominion Saboteur
        saboteur_copy(p, new, e)
    card = new.card
    new.gy, new.ctl = p.graveyard, p
    new.bonus += card.enters_counters  # "enters with N +1/+1 counters" (614.1c)
    ally_enters(p, new)
    kira_enters(p, new)
    for _j in [c for c in p.creatures if c.card.explore_enter and not c.dead]:  # Captain Janeway
        explore(p, new, e)
    if card.uhura_number or card.kai_name:  # Nutzer 2026-11-05: nur nach Gesehenem (Feld und Friedhof des Gegners)
        seen = seen_cards(p.opponent)
        if card.uhura_number:
            mvs = Counter(c.mv for c in seen)
            new.once["uhura"] = max(mvs, key=lambda v: (mvs[v], v)) if mvs else 3
        if card.kai_name:
            names = Counter(c.name for c in seen)
            mv_of = {c.name: c.mv for c in seen}
            new.once["kai"] = max(names, key=lambda n: (names[n], mv_of[n], n)) if names else None
    mission_trigger(p, "creature_enters", step, e, creature=new)  # Support Mission
    if card.is_artifact and not card.is_token:  # Conquest Mission
        mission_trigger(p, "artifact_enters", step, e)
    if card.x_counters:  # "enters with X +1/+1 counters" (Guiding Hydra), X beim Wirken festgelegt
        for i, (xc, xv) in enumerate(p.x_values):
            if xc == card:
                new.bonus += xv
                del p.x_values[i]
                break
    x, p.next_x = p.next_x, 0  # X des gewirkten Zaubers (107.3m); sonst 0
    p.entered_x = x  # SOS Slumbering Trudge
    if no_enter_triggers(p):  # Karn, Argent Defender: keine Ausloeser beim Betreten (Ersatzeffekte gelten)
        new.lifted = p.surveilled and new.card.surveil_attack
        return
    if card.x_search_basics and x:
        search_basics(p, x, e, card.name)
    if card.uldaros_cast and cast and opp is not None:
        uldaros_copies(p, opp, card, step, e)
    if card.etb_conjure:  # Searing Soloist: Aria of Flame aufs Feld
        made = conjure(card.etb_conjure)
        if made is not None:
            e["events"].append(i18n.t("{p}: {card_name} – {made_name} beschworen", p=i18n.t(p.name), card_name=card.name, made_name=made.name))
            if made.is_creature:
                fresh = Creature(made, step)
                p.creatures.append(fresh)
                creature_enters(p, fresh, step, e, opp, cast=False)
            else:
                p.perms.append(made)
                permanent_enters(p, opp if opp is not None else p.opponent, made, step, e)
    if card.equip_token:  # Equipment-Token (Iron Hills Blacksmith, U.S.Agent, Dain Ironfoot)
        token, attach = card.equip_token
        p.perms.append(token)
        e["events"].append(i18n.t("{p}: {card_name} – Equipment-Token {token_name}", p=i18n.t(p.name), card_name=card.name, token_name=token.name))
        host = new if attach == "self" else gear_host(p, step) if attach == "target" else None
        if host is not None and not host.dead:
            attach_gear(p, token, host, e)
    if card.etb_grant and card.etb_grant_plain:  # Saru: eine andere eigene Kreatur, ohne Marke
        t, p.grant_target = p.grant_target, None
        others = [c for c in p.creatures if not c.dead and c is not new]
        if t != "done" and others:
            t = t if t is not None and t in others else max(others, key=danger)
            t.extra |= set(card.etb_grant)
            e["events"].append(i18n.t("{p}: {card_name} – {t_card_name} bekommt {x4}", p=i18n.t(p.name), card_name=card.name, t_card_name=t.card.name, x4=', '.join(card.etb_grant)))
    elif card.etb_grant:  # Teyo: Ziel vorgegeben (Antwort, Kampf) oder die gefaehrlichste eigene Kreatur, auch er selbst
        t, p.grant_target = p.grant_target, None
        if t != "done":
            alive = [c for c in p.creatures if not c.dead]
            t = t if t is not None and t in alive else max(alive, key=danger)
            t.extra |= set(card.etb_grant)
            t.bonus += 1
            e["events"].append(i18n.t("{p}: {card_name} – {t_card_name} bekommt {x4} und eine Marke", p=i18n.t(p.name), card_name=card.name, t_card_name=t.card.name, x4=', '.join(card.etb_grant)))
    gain_life(p, card.etb_life)
    if card.land_to_tokens and p.lands:
        n, token = card.land_to_tokens
        sac = _redundant_land(p)
        if not _tapped_lands(p)[sac.land_colors] and sac.land_colors in p.open:
            p.open.remove(sac.land_colors)  # ungetapptes Land: sein Mana fehlt jetzt
        p.lands.remove(sac)
        p.graveyard.append(sac)
        p.perms += [token] * n
        e["events"].append(i18n.t("{p}: {card_name} opfert {sac_name}, {n} {token_name}-Token", p=i18n.t(p.name), card_name=card.name, sac_name=sac.name, n=n, token_name=token.name))
    if card.mill_land:
        milled = p.library[:card.mill_land]
        del p.library[:card.mill_land]
        p.graveyard.extend(milled)
        lands = [c for c in p.graveyard if c.is_land]
        if lands:
            have = set().union(*(land.land_colors for land in p.lands)) if p.lands else set()
            pick = max(lands, key=lambda land: (len(set(land.land_colors) - have), -lands.index(land)))
            p.graveyard.remove(pick)
            p.lands.append(pick)
            e["events"].append(i18n.t("{p}: {card_name} – Mill {x3}, {pick_name} aus dem Friedhof", p=i18n.t(p.name), card_name=card.name, x3=len(milled), pick_name=pick.name))
            if opp is not None:
                on_land(p, opp, pick, step, e, with_mana=False)
    if card.null_summoner and cast and opp is not None:
        pool = [c for c in opp.hand if not c.is_land]
        if pool:
            removal = [c for c in pool if c.removal or c.hand_removal]
            pick = max(removal or pool, key=lambda c: (c.mv, c.name))
            opp.hand.remove(pick)
            p.exiled.append(pick)
            p.exiled_from = opp
            e["events"].append(i18n.t("{p}: {card_name} exiliert {pick_name} aus der Hand von {opp}", p=i18n.t(p.name), card_name=card.name, pick_name=pick.name, opp=i18n.t(opp.name)))
    _jace_etb(p, card, step, e)
    card_effects(p, opp, card, step, e)
    new.lifted = p.surveilled and new.card.surveil_attack
    alive = [c for c in p.creatures if not c.dead]
    for c in alive:
        if c is new:
            continue
        if c.card.ally_untap and not card.is_token:  # Arni, Humble Scribe
            c.tapped = False
        if c.card.ally_enter_pump:  # Arni, Renowned Champion
            c.pump += max(0, new.power)
    for c in alive:  # Proctor of Potential: sie oder eine andere eigene Kreatur kommt ins Spiel
        if c.card.enter_surveil:
            surveil_cards(p, [c.card.enter_surveil], e, c.card.name)
    other = opp if opp is not None else p.opponent
    if other is not None:  # Gideon the Oathless: Schaden, wenn bei uns eine Kreatur ins Spiel kommt
        for g in other.creatures:
            if g.card.opp_enter_ping and not g.dead:
                deal_noncombat(other, p, g.card.opp_enter_ping, e)
    for c in alive:
        if c is not new and c.card.ally_enter_life:
            gain_life(p, c.card.ally_enter_life)
        if c is not new and c.card.ally_enter_mill:  # Liliana the Repentant
            _mill(p, c.card.ally_enter_mill, e, c.card.name)
    if card.etb_loot_stun:  # Seasoned Cryomancer: 2 ziehen, 2 abwerfen, Stun je Nichtland-Karte
        _draw(p, 2)
        gone = []
        for _k in range(2):
            pick = choose_discard(p)
            if pick is None:
                break
            p.hand.remove(pick)
            p.graveyard.append(pick)
            gone.append(pick)
        if gone:
            discarded(p, e, gone)
        foe = opp if opp is not None else p.opponent
        n = sum(not c.is_land for c in gone)
        cands = sorted((c for c in (foe.creatures if foe is not None else []) if not c.dead and not hexproof(c)
                        and ward_ok(p, c)), key=danger, reverse=True)[:n]
        for t in cands:
            pay_ward(p, t, e)
            t.tapped = True
            t.stun += 1
        e["events"].append(i18n.t("{p}: {card_name} wirft {x3} ab, Stun auf {x4}", p=i18n.t(p.name), card_name=card.name, x3=len(gone), x4=len(cands)))
    if card.etb_tutor_any and p.library:  # Curse-Marred Demon: nie ein Land; dann zufaellig abwerfen
        spells = [c for c in p.library if not c.is_land]
        ok = [c for c in spells if c.mv <= len(p.lands) + 1]
        pick = max(ok, key=lambda c: (c.mv, c.name)) if ok else (min(spells, key=lambda c: (c.mv, c.name))
                                                                  if spells else None)
        if pick is not None:
            p.library.remove(pick)
            random.shuffle(p.library)
            p.hand.append(pick)
            e["events"].append(i18n.t("{p}: {card_name} sucht {pick_name}", p=i18n.t(p.name), card_name=card.name, pick_name=pick.name))
        if p.hand:
            gone = random.choice(p.hand)
            p.hand.remove(gone)
            p.graveyard.append(gone)
            e["events"].append(i18n.t("{p}: wirft zufällig {gone_name} ab", p=i18n.t(p.name), gone_name=gone.name))
            discarded(p, e, [gone])
    if card.etb_discard_enchant:  # Pia: ein Land abwerfen, eine Verzauberung fuer den naechsten Zug suchen
        lands = [c for c in p.hand if c.is_land]
        ench = [c for c in p.library if c.is_enchantment and c.mv <= len(p.lands) + 1]
        if lands and ench and len(p.lands) > p.max_deck_mv:
            gone = lands[0]
            p.hand.remove(gone)
            p.graveyard.append(gone)
            discarded(p, e, [gone])
            pick = max(ench, key=lambda c: (c.mv, c.name))
            p.library.remove(pick)
            random.shuffle(p.library)
            p.hand.append(pick)
            e["events"].append(i18n.t("{p}: {card_name} wirft {gone_name} ab, sucht {pick_name}", p=i18n.t(p.name), card_name=card.name, gone_name=gone.name, pick_name=pick.name))
    if card.etb_basic_tapped:  # Simulacrum Shaper: Basic Land getappt aufs Feld (Auswahl wie search_basics)
        fetch_land_tapped(p, opp, card, step, e)
    if card.etb_artifact_colors_draw:  # Karn, Gilded Guardian
        arts = [c for c in p.perms if c.is_artifact] + [c.card for c in p.creatures if c is not new and not c.dead
                                                         and c.card.is_artifact]
        n = len(set().union(*(colors_of_alts(c.alts) for c in arts))) if arts else 0
        if n:
            _draw(p, n)
            e["events"].append(i18n.t("{p}: {card_name} zieht {n}", p=i18n.t(p.name), card_name=card.name, n=n))
    if card.etb_stun_opp:  # Hapatra, the Desert Frost
        foe = opp if opp is not None else p.opponent
        cands = [c for c in (foe.creatures if foe is not None else []) if not c.dead and not hexproof(c)
                 and ward_ok(p, c)]
        if cands:
            t = max(cands, key=danger)
            pay_ward(p, t, e)
            t.tapped = True
            t.stun += 1
            e["events"].append(i18n.t("{p}: {card_name} tappt {t_card_name} (Stun-Marke)", p=i18n.t(p.name), card_name=card.name, t_card_name=t.card.name))
    if card.etb_remove_counters:  # Mabel, Bitter Recluse
        remove_counters(p, opp if opp is not None else p.opponent, card.etb_remove_counters, card.name, e)
    if new.power >= 4 and not new.dead:  # Garruk, Curse Breaker
        for w in p.walkers:
            if "big_enter_draw" in w.card.pw_static:
                _draw(p)
                e["events"].append(i18n.t("{p}: {w_card_name} – zieht für {new_card_name}", p=i18n.t(p.name), w_card_name=w.card.name, new_card_name=new.card.name))
    for c in alive:
        if c.card.enter_counter:
            fresh = [x for x in alive if x.entered == step]
            if fresh:
                pick = max(fresh, key=lambda x: (can_attack(x, step), danger(x)))  # Angreifer zuerst
                pick.bonus += c.card.enter_counter
                e["events"].append(i18n.t("{p}: {c_card_name} – Marke auf {pick_card_name}", p=i18n.t(p.name), c_card_name=c.card.name, pick_card_name=pick.card.name))
    if new.card.artifact_pump:
        x = sum(c.card.is_artifact for c in alive) + sum(c.is_artifact for c in p.perms)
        for c in alive:
            c.pump += x
            c.extra |= set(new.card.artifact_pump)
        e["events"].append(i18n.t("{p}: {new_card_name} – alle +{x}/+0 und {x4}", p=i18n.t(p.name), new_card_name=new.card.name, x=x, x4=', '.join(new.card.artifact_pump)))


def _mode_label(sub):
    if sub.removal:
        return "Removal"
    if sub.draws:
        return i18n.t("Karte ziehen")
    if sub.creates_tokens:
        return "Token"
    if sub.grant_kw or sub.modes:
        return i18n.t("Marken/Pumps")
    return i18n.t("Sonstiges")


def _jace_on_cast(p, card, step, e):
    if not p.jace_perms and not once_effects(card) and not recurring_effects(card):
        return
    for pc, _t in list(p.jace_perms):
        for ef in recurring_effects(pc):
            if ef[1] == "trigger" and ef[3].startswith("cast:") and cast_filter_matches(ef[3][5:], card):
                _jace_add(p, ef[2], e)
    for ef in once_effects(card) if not card.choices else ():  # modale Karten: Empower nur im gewaehlten Modus
        if ef[1] == "spell":
            _jace_add(p, ef[2], e)


def _jace_etb(p, card, step, e):
    """Betreten: Empower beim Betreten, Ausloeser "whenever ... enters" anderer Permanents, eigene Ausloeser merken."""
    for ef in once_effects(card):
        if ef[1] == "etb":
            _jace_add(p, ef[2], e)
    _jace_on_enter(p, card, step, e)


def _jace_on_enter(p, card, step, e):
    for pc, _t in list(p.jace_perms):
        for ef in recurring_effects(pc):
            if ef[1] == "trigger" and ef[3].startswith("enter:") and enter_filter_matches(ef[3][6:], card):
                _jace_add(p, ef[2], e)
    if recurring_effects(card):
        p.jace_perms.append((card, step))


def _leave(p, card):
    """Eine Kreatur verlaesst das Feld: ihre Empower-Faehigkeiten gelten nicht mehr."""
    for i, (pc, _t) in enumerate(p.jace_perms):
        if pc == card:
            del p.jace_perms[i]
            return


def walker_flags(p):
    """(Planeswalker auf dem Feld, Jace auf dem Feld) fuer Laender wie im Goldfish."""
    walkers = [c for c in p.perms if c.is_planeswalker] + [w.card for w in p.walkers]
    return jace_present(p) or bool(walkers), jace_present(p) or any(c.is_jace for c in walkers)


def surveil_cards(p, amounts, e, source):
    amounts = [a for a in amounts if a]
    if not amounts:
        return
    before = len(p.graveyard)
    events, _lands = apply_surveils(amounts, p.library, p.hand, p.lands, graveyard=p.graveyard)
    binned = len(p.graveyard) - before
    if binned:
        library_to_graveyard(p)
    e["events"].append(i18n.t("{p}: {source} – Surveil {n}", p=i18n.t(p.name), source=source, n=sum(amounts)) + (i18n.t(" ({binned} abgelegt)", binned=binned) if binned else ""))
    mark_surveil(p, e, max(1, events))


def on_land(me, opp, land, step, e, with_mana=True, untapped=False):
    """Ein Land kommt ins Spiel: Landfall, Surveil des Landes, Jace-Ausloeser, Leben und Modi des Landes (TRK: "When
    this land enters untapped, choose one" nur, wenn es ungetappt kam). Gibt zusaetzliches Mana zurueck."""
    mana = []
    prepare_by(me, "landfall", e)  # SOS Tam
    if land.etb_phase_out and opp is not None:  # SDS Talon Gates
        gates_phase(me, opp, land, e)
    if "forest" in land.land_types:  # Roiling Canopy: mindestens 5 andere Forests
        others = sum("forest" in x.land_types for x in me.lands) - (1 if land in me.lands else 0)
        alive = [c for c in me.creatures if not c.dead]
        for src in me.lands:
            if src.forest_pump and others >= 5 and alive:
                pick = max(alive, key=lambda c: (can_attack(c, step), danger(c)))
                pick.pump += src.forest_pump
                pick.tpump += src.forest_pump
                e["events"].append(i18n.t("{me}: {src_name} – {pick_card_name} +{src_forest_pump}/+{src_forest_pump}", me=i18n.t(me.name), src_name=src.name, pick_card_name=pick.card.name, src_forest_pump=src.forest_pump))
    if me.creatures:
        board, bonus, pump = me.board()
        face, mana, _cnt = landfall_effects(land, board, bonus, step, with_mana=with_mana)
        me.write_back(bonus, pump)
        for c in list(me.creatures):
            if c.card.landfall_life and not c.dead:
                gain_life(me, c.card.landfall_life)
            for atom in c.card.landfall if not c.dead else ():
                if atom[0] == "self_pump":  # Planetary Patrol: bis Rundenende
                    c.pump += atom[1]
                    c.tpump += atom[2]
                elif atom[0] == "tokens":  # Cleveland Booker
                    make_tokens(me, list(atom[1]), step, e, opp, c.card.name)
                elif atom[0] == "self_counter":  # Xindi Surveyors
                    c.bonus += atom[1]
                elif atom[0] == "target_counter":  # Syndicate Liquidators: wie combat_counters
                    pick = buff_target(me, step)
                    if pick is not None:
                        pick.bonus += atom[1]
                elif atom[0] == "second_counter":  # Captain Burnham: beim zweiten Aufloesen in diesem Zug
                    at, n = c.once.get("landfall", (None, 0))
                    n = n + 1 if at == me.now else 1
                    c.once["landfall"] = (me.now, n)
                    if n == 2:
                        c.bonus += atom[1]
        deal_noncombat(me, opp, face, e)
    if land.surveil:
        surveil_cards(me, [land.surveil], e, land.name)
    gain_life(me, land.etb_life)  # Planeten-Laender
    mana += mission_trigger(me, "landfall", step, e, with_mana=with_mana)
    if with_mana:  # Dal R'El: "add {R} or {G}" (nur beim eigenen Landdrop in der Main Phase nutzbar)
        mana += [c.card.landfall_mana for c in me.creatures if c.card.landfall_mana and not c.dead]
    if land.choices and (untapped or not land.modes_untapped):
        card_effects(me, opp, land, step, e)
    for ef in once_effects(land):
        if ef[1] == "etb":
            _jace_add(me, ef[2], e)
    _jace_on_enter(me, land, step, e)
    if land.fetch_basic:  # SOS Terramorphic Expanse
        mana += fetch_basic(me, opp, land, step, e)
    return mana


def upkeep(p):
    """Upkeep: "if this creature isn't prepared, it becomes prepared"."""
    for c in p.creatures:
        if c.card.prepared and c.card.prepared[0] in ("upkeep", "both"):
            c.prepared = True


def _cycle_event(p, cycler, cand, e, when):
    e["events"].append(i18n.t("{p}: Landcycling {cycler_name} → {cand_name} ({when})", p=i18n.t(p.name), cycler_name=cycler.name, cand_name=cand.name, when=when))


def legend_rule(p, e):
    """704.5j: je Spieler nur ein legendaeres Permanent gleichen Namens. Behalten wird die staerkere Kreatur (bei
    Gleichstand die aeltere) bzw. das erste Permanent; die anderen kommen in den Friedhof."""
    groups = {}
    if p.no_legend_step == p.now:  # Hall of Echoes: "The legend rule doesn't apply ... this turn"
        return
    for c in p.creatures:
        if c.card.legendary and not c.dead:
            groups.setdefault(c.card.name, []).append(c)
    for same in groups.values():
        if len(same) > 1:
            keep = max(same, key=lambda c: (c.power + c.toughness - c.damage, -c.entered))
            for c in same:
                if c is not keep:
                    c.dead = True
                    e["events"].append(i18n.t("{p}: Legend-Regel – {c_card_name} in den Friedhof", p=i18n.t(p.name), c_card_name=c.card.name))
    names = {}
    for w in p.walkers:
        names.setdefault(w.card.name, []).append(w)
    for same in names.values():
        if len(same) > 1:
            keep = max(same, key=lambda w: (w.loyalty, -w.entered))
            for w in same:
                if w is not keep:
                    p.walkers.remove(w)
                    p.graveyard.append(w.card)
                    e["events"].append(i18n.t("{p}: Legend-Regel – {w_card_name} in den Friedhof", p=i18n.t(p.name), w_card_name=w.card.name))
    seen = set()
    for card in list(p.perms):
        if card.legendary:
            if card.name in seen:
                p.perms.remove(card)
                if not card.is_token:
                    p.graveyard.append(card)
                e["events"].append(i18n.t("{p}: Legend-Regel – {card_name} in den Friedhof", p=i18n.t(p.name), card_name=card.name))
            seen.add(card.name)


def legend_ok(p, card):
    """Ein weiteres legendaeres Permanent gleichen Namens wuerde sofort wieder sterben: dann nicht wirken."""
    if not card.legendary or card.is_instant_sorcery:
        return True
    return not (any(c.card.name == card.name and not c.dead for c in p.creatures)
                or any(c.name == card.name for c in p.perms) or any(w.card.name == card.name for w in p.walkers))


def mccoy_saves(players, e):
    """Dr. McCoy, Surly Surgeon (614.1): eine andere eigene Kreatur mit +1/+1-Marke, die zerstoert wuerde (toedlicher
    Schaden, Deathtouch, Zerstoeren-Effekt), verliert stattdessen ihre Marken, und ihr Schaden wird geheilt."""
    for p in players:
        docs = [c for c in p.creatures if c.card.mccoy_save and not c.dead]
        if not docs:
            continue
        for c in p.creatures:
            if all(c is d for d in docs) or c.bonus <= 0 or c.toughness <= 0:
                continue
            destroyed = c.dead and c.once.get("destroyed")
            lethal = not c.dead and is_dying(c)
            if destroyed or lethal:
                c.bonus, c.damage, c.touched, c.dead = 0, 0, False, False
                c.once.pop("destroyed", None)
                e["events"].append(i18n.t("{p}: {x2} rettet {c_card_name} (Marken weg)", p=i18n.t(p.name), x2=docs[0].card.name, c_card_name=c.card.name))


def is_dying(c):
    """Stirbt die Kreatur (704.5f/g/h)? Indestructible (702.12b): toedlicher Schaden und Deathtouch zerstoeren sie
    nicht; Toughness 0 oder weniger, Opfern und Zerstoeren-Effekte, die sie schon markiert haben, schon."""
    if c.dead or c.toughness <= 0:
        return True
    return (c.damage >= c.toughness or (c.touched and c.damage > 0)) and not c.has("indestructible")


def bury(players, e):
    """Gestorbene Kreaturen in den Friedhof (Schaden, Deathtouch, Toughness 0) und Legend-Regel. Danach Ausloeser fuer
    gestorbene eigene Kreaturen (Massacre Girl; sie sieht auch Tode im selben Moment wie ihren eigenen, 603.10a)."""
    tap_check(players, e)
    gy_leave_check(players, e)
    mccoy_saves(players, e)
    for p in players:
        legend_rule(p, e)
    triggers = []  # erst alle gleichzeitig sterben lassen (704.3), dann die Ausloeser
    copies_made, returns, bolts, death_made = [], [], [], []
    # SDS Drivnod: Tod-Ausloeser eigener Permanents loesen ein weiteres Mal aus; ein Drivnod, der im selben Moment
    # stirbt, zaehlt noch (603.10a, Rueckblick)
    twice = {id(q): 1 + sum(1 for c in q.creatures if c.card.death_double)
             for q in players}
    died = []  # (Kontrolleur, Kreatur) fuer TRK-Ausloeser bei Tod
    for p in players:  # Invigorator, der in diesem Moment stirbt, loest trotzdem aus
        for c in p.creatures:
            if c.ramp_pending and (c.dead or c.damage >= c.toughness):
                damage_ramp(p, c.ramp_pending, e)
                c.ramp_pending = 0
    for p in players:
        if p.opponent is not None and any(w.card.opp_exile_instead for w in p.opponent.walkers):
            continue  # Garruk, Veiled Butcher: nichts stirbt
        watchers = [c for c in p.creatures if c.card.ally_death_ping or c.card.ally_death_life]
        dying = [c for c in p.creatures
                 if is_dying(c)]
        triggers += [(p, w.card.ally_death_ping or (0, 0), w.card.ally_death_life) for w in watchers for d in dying
                     if d is not w] * twice[id(p)]
        drains = [c.card.death_drain for c in p.creatures if c.card.death_drain]  # SOS Arnyn, Cauldron of Essence
        drains += [x.death_drain for x in p.perms if isinstance(x, Card) and x.death_drain]
        triggers += [(p, "drain", (loss, life)) for loss, life, small in drains for d in dying
                     if not small or d.power <= 1 or d.toughness <= 1] * twice[id(p)]
        loyalty = sum(c.death_loyalty for c in p.perms) + sum(c.card.death_loyalty for c in p.creatures)
        if loyalty:  # Way of the Necromancer: je gestorbene eigene Kreatur Loyalty auf einen vorhandenen Jace
            triggers += [(p, "loyalty", loyalty)] * len(dying) * twice[id(p)]
    moves = []  # Graft Surgeon: Marken auf eine eigene Kreatur, die ueberlebt
    for p in players:
        exile_instead = p.opponent is not None and any(w.card.opp_exile_instead for w in p.opponent.walkers)
        for c in list(p.creatures):
            if exile_instead and is_dying(c):
                p.creatures.remove(c)  # Garruk, Veiled Butcher: exiliert statt zu sterben, kein "dies" (614.6)
                _leave(p, c.card)
                e["events"].append(i18n.t("{p}: {c_card_name} ins Exil (statt zu sterben)", p=i18n.t(p.name), c_card_name=c.card.name))
                continue
            if is_dying(c):
                if c.card.death_counters_move and c.bonus > 0:
                    moves.append((p, c.bonus, c.card.name))
                if c.card.death_fractal and c.bonus > 0:  # SOS Ambitious Augmenter
                    moves.append((p, c.bonus, "fractal"))
                p.deaths += 1
                p.creatures.remove(c)
                if c.land_source is not None:  # Hall of Echoes: das Land stirbt
                    if c.land_source in p.lands:
                        p.lands.remove(c.land_source)
                    p.graveyard.append(c.land_source)
                elif c.base_card is not None:  # Puppet Crafting: die Artefakt-Karte (Token verschwinden)
                    if not c.base_card.is_token:
                        (c.owner or p).graveyard.append(c.base_card)
                elif not c.card.is_token and not c.finality:
                    (c.owner or p).graveyard.append(c.card)
                elif not c.card.is_token:  # ins Exil (Finality, Exil-Removal): Khan bleibt wirkbar
                    exile_own(c.owner or p, c.card)
                if c.once.get("bones") == p.now and not c.card.is_token and not c.finality:  # Bones McCoy
                    (c.owner or p).bones_back.append(c.base_card or c.card)
                if any(a.aura_return for a in c.auras) and not c.card.is_token and c.land_source is None:
                    returns.append((c.owner or p, c.card))  # Ferocity of the Hunt
                times = twice[id(p)]
                if c.card.death_draw:  # Simulacrum Shaper
                    _draw(p, c.card.death_draw * times)
                if c.card.colossus_death:  # SOS Colossus of the Blood Age
                    n = 0
                    while surplus_land(p) is not None:
                        gone = surplus_land(p)
                        p.hand.remove(gone)
                        p.graveyard.append(gone)
                        n += 1
                    if n:
                        discarded(p, e)
                    _draw(p, n + 1)
                if c.once.get("death_draw") == p.now:  # A Good Day to Die
                    _draw(p)
                if any(x.charge_on_death for x in p.perms):  # Gardenize
                    p.charges += sum(1 for x in p.perms if x.charge_on_death)
                if c.card.death_token_copy and not c.card.is_token:  # Sphinx of False Conclusions (707.2, 111.10)
                    copies_made += [(p, c.card._replace(is_token=True))] * times
                died.append((p, c))
                if c.card.death_bolt:  # Munitions Enthusiast
                    bolts += [(p, c.card.death_bolt, c.card.name)] * times
                if c.card.death_tokens:  # The Duras Sisters, Tenacious Drone
                    death_made += [(p, c.card)] * times
                if c.card.death_heartwood:  # Aerid Konstrari: ungetappt, sofort offenes Mana (kein 302.6)
                    if artifact_tokens(p, HEARTWOOD, c.card.death_heartwood * times, p.now, e):
                        p.open += list(HEARTWOOD.mana_src) * c.card.death_heartwood * times
                _leave(p, c.card)
                for _ in range(times if c.card.death_life else 0):
                    gain_life(p, c.card.death_life)
                e["deaths"].append(f"{c.card.name} ({p.name})")
    for owner, card in returns:  # Ferocity of the Hunt: getappt zurueck (neues Objekt)
        if card in owner.graveyard:
            owner.graveyard.remove(card)
            put_back(owner, card, "battlefield", owner.now, e, owner.opponent, tapped=True)
    for p in players:  # Hexhaven Invigorator: Laender fuer erhaltenen Schaden
        for c in list(p.creatures):
            if c.ramp_pending:
                damage_ramp(p, c.ramp_pending, e)
                c.ramp_pending = 0
    for p, card in copies_made:
        new = Creature(card, p.now)
        p.creatures.append(new)
        creature_enters(p, new, p.now, e, p.opponent, cast=False)
        e["events"].append(i18n.t("{p}: Token-Kopie von {card_name}", p=i18n.t(p.name), card_name=card.name))
    for p, card in death_made:
        make_tokens(p, list(card.death_tokens), p.now, e, p.opponent, card.name)
    if died:
        death_watchers(players, died, e, twice)
        for p in players:
            for _ in died * twice[id(p)]:
                mission_trigger(p, "creature_dies", p.now, e)
    for p, n, name in bolts:
        death_bolt(p, n, name, e)
    if bolts:
        bury(players, e)
    for p, ping, extra in triggers:  # Massacre Girl, Edgar, Way of the Necromancer
        if ping == "drain":  # Lebensverlust (kein Schaden) und Leben
            if p.opponent is not None:
                p.opponent.life -= extra[0]
            gain_life(p, extra[1])
            continue
        if ping == "loyalty":
            if jace_present(p):
                _jace_add(p, extra, e)
            for w in p.walkers:  # "each planeswalker you control"
                pw_loyalty(p, w, extra, e)
            continue
        dmg, life = ping
        deal_noncombat(p, p.opponent, dmg, e)
        gain_life(p, life + extra)
    for p in players:
        check_auras(p, e)
        walker_check(p, e)
        if p.jace.zero_alive and p.jace.loyalty <= 0 and not any(c.walker_no_death for c in grant_sources(p)):
            p.jace.zero_alive = False
            jace_died(p, e)
    for p, n, name in moves:
        if name == "fractal":  # Fractal-Token mit den Marken der gestorbenen Kreatur
            fractal_token(p, n, p.now, e, "Ambitious Augmenter")
            continue
        alive = [c for c in p.creatures if not c.dead]
        if alive:
            pick = max(alive, key=lambda x: (can_attack(x, p.now + 1), danger(x)))
            pick.bonus += n
            e["events"].append(i18n.t("{p}: {name} – {n} Marke(n) auf {pick_card_name}", p=i18n.t(p.name), name=name, n=n, pick_card_name=pick.card.name))
    phase_check(players, e)


def death_watchers(players, died, e, twice=None):
    """TRK-Ausloeser, wenn Kreaturen sterben: Excalbian Gamemaster (sie selbst oder eine andere eigene: Marke auf eine
    eigene Kreatur), "another creature dies" (Survivalist einmal je Zug, Gowron je Kreatur, Grand Nagus Zek: Treasure
    einmal je Zug) und Sarcophagus (Charge-Marke, solange er keine Kreatur ist)."""
    for p in players:
        times = (twice or {}).get(id(p), 1)  # SDS Drivnod
        mine = [c for q, c in died if q is p]
        for src in mine + [c for c in p.creatures if not c.dead]:  # gestorbene Quellen sehen ihren Tod (603.10a)
            n = src.card.death_ally_counter
            if n and mine:
                alive = [c for c in p.creatures if not c.dead]
                for _ in mine * times:
                    if alive:
                        pick = max(alive, key=danger)
                        pick.bonus += n
                        e["events"].append(i18n.t("{p}: {src_card_name} – Marke auf {pick_card_name}", p=i18n.t(p.name), src_card_name=src.card.name, pick_card_name=pick.card.name))
        for src in [c for c in p.creatures if not c.dead]:
            others = [c for _q, c in died if c is not src]
            if not others:
                continue
            if src.card.death_watch_counter:
                n, once = src.card.death_watch_counter
                if not once:
                    src.bonus += n * len(others) * times
                elif src.once.get("death_watch") != p.now:
                    src.once["death_watch"] = p.now
                    src.bonus += n
            if src.card.death_watch_treasure and src.once.get("death_treasure") != p.now:
                src.once["death_treasure"] = p.now
                artifact_tokens(p, "treasure", 1, p.now, e)
                e["events"].append(i18n.t("{p}: {src_card_name} – Treasure", p=i18n.t(p.name), src_card_name=src.card.name))
        charged = False
        for st in _station_ready(p):
            if st["card"].death_charge and st["creature"] is None:
                add_charge(p, st, len(died))
                charged = True
        if charged:
            update_stations(p, p.now, e)


def tap_check(players, e):
    """TRK "Whenever ~ becomes tapped": Shuttle Ace (Leben), Sulu (ziehen, wenn in diesem Zug ein Equipment oder
    Raumschiff kam), Jett Reno (Surveil, ab Power 4 ziehen), Beckett Mariner (Promotion-Marken, ab 3 Schaden am
    Gegner), Hemmer (ziehen, abwerfen)."""
    for p in players:
        queue, p.tap_queue = p.tap_queue, []
        for c in queue:
            atom = c.card.became_tapped
            kind = atom[0]
            if kind == "life":
                gain_life(p, atom[1])
            elif kind == "draw_if_gear" and p.gear_step == p.now:
                _draw(p, atom[1])
            elif kind == "surveil_or_draw":
                if c.power >= atom[2]:
                    _draw(p, atom[1])
                else:
                    surveil_cards(p, [atom[1]], e, c.card.name)
            elif kind == "promotion":
                c.once["promotion"] = c.once.get("promotion", 0) + 1
                if c.once["promotion"] >= atom[1]:
                    c.once["promotion"] = 0
                    deal_noncombat(p, p.opponent, atom[2], e)
            elif kind == "surveil":  # Nog als Scout
                surveil_cards(p, [atom[1]], e, c.card.name)
            elif kind == "loot":
                _draw(p)
                gone = choose_discard(p)
                if gone is not None:
                    p.hand.remove(gone)
                    p.graveyard.append(gone)
                    discarded(p, e, [gone])
            else:
                continue
            e["events"].append(i18n.t("{p}: {c_card_name} wird getappt", p=i18n.t(p.name), c_card_name=c.card.name))


def tap_target(p, opp, card, stun, e):
    """Gegnerische Kreatur tappen (und Stun-Marke) beim Betreten: in unserem Zug der Blocker, der unseren staerksten
    Angreifer aufhalten wuerde (wie "tap target creature defending player controls"), sonst die gefaehrlichste. Kein
    Ziel mit Hexproof; von Artefakten nicht Species 8472 (artifact_shroud); Ward nur, wenn wir zahlen koennen."""
    if opp is None:
        return
    shroud = [c for c in opp.creatures if card.is_artifact and c.card.artifact_shroud]
    for c in shroud:
        c.extra.add("hexproof")  # nur fuer diese Wahl
    try:
        attackers = [c for c in p.creatures if not c.dead and can_attack(c, p.now)] if p.turn_start == p.now else []
        target = stopping_blocker(p, opp, attackers) if attackers else None
        if target is None:
            cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(p, c)
                     and (stun or not c.tapped)]
            target = max(cands, key=danger) if cands else None
    finally:
        for c in shroud:
            c.extra.discard("hexproof")
    if target is None or not pay_ward(p, target, e):
        return
    maco_tokens(opp, e)
    target.tapped = True
    if stun:
        target.stun += 1
    e["events"].append(i18n.t("{p}: {card_name} tappt {target_card_name}", p=i18n.t(p.name), card_name=card.name, target_card_name=target.card.name) + (i18n.t(" (Stun-Marke)") if stun else ""))
    return target


def maco_tokens(victim, e):
    """MACO Strike Team: eine eigene Kreatur wird Ziel eines gegnerischen Zaubers oder einer Faehigkeit."""
    for c in [c for c in victim.creatures if c.card.target_token is not None and not c.dead]:
        before = len(victim.creatures)
        make_tokens(victim, [(1, c.card.target_token)], victim.now, e, victim.opponent, c.card.name)
        for t in victim.creatures[before:]:
            t.tapped = True


def untap_abilities(p, opp, step, e):
    """Main 2: DOT-7 Repair Squad (freies Mana, einmal je Zug) bzw. D'Vana Tendi ({T}) enttappen unsere
    gefaehrlichste getappte Kreatur als Blocker, wenn der Gegner Kreaturen hat, die angreifen koennen."""
    if opp is None or not any(not c.dead and c.dmg > 0 for c in opp.creatures):
        return
    for src in [c for c in p.creatures if c.card.untap_ability and not c.dead]:
        alts, tap_self = src.card.untap_ability
        tapped = [c for c in p.creatures if c.tapped and not c.dead and c is not src]
        if not tapped:
            return
        if tap_self:
            if src.tapped or not tap_ready(p, src):
                continue
        elif src.once.get("untap") == p.now:
            continue
        need = min(g + sum(n for _c, n in cols) for g, cols in alts)
        if need and (free_units(p) < need or not _pay_open(p, alts, treasure=False)):
            continue
        if tap_self:
            src.tapped = True
        else:
            src.once["untap"] = p.now
        pick = max(tapped, key=danger)
        pick.tapped = False
        e["events"].append(i18n.t("{p}: {src_card_name} enttappt {pick_card_name}", p=i18n.t(p.name), src_card_name=src.card.name, pick_card_name=pick.card.name))


def tap_pings(p, opp, step, e, own_turn):
    """Tal Shiar Analyst ({T}: N Schaden an jedem Gegner): am Ende des gegnerischen Zugs (die Kreatur enttappt gleich
    wieder), im eigenen Zug nur als Lethal."""
    if opp is None:
        return
    for c in [c for c in p.creatures if c.card.tap_ping and not c.dead and not c.tapped and tap_ready(p, c)]:
        if own_turn and opp.life > c.card.tap_ping:
            continue
        c.tapped = True
        e["events"].append(i18n.t("{p}: {c_card_name} – {c_card_tap_ping} Schaden", p=i18n.t(p.name), c_card_name=c.card.name, c_card_tap_ping=c.card.tap_ping))
        deal_noncombat(p, opp, c.card.tap_ping, e)


def gy_leave_check(players, e):
    """Karten haben seit der letzten Pruefung den eigenen Friedhof verlassen: "Whenever one or more cards leave"
    loest einmal aus (Blastoneuron, Sela), "Whenever a card leaves ... only once each turn" einmal je Zug (Hologram
    Stalker, Vash)."""
    for p in players:
        if p.gy_left <= p.gy_seen:
            continue
        p.gy_seen = p.gy_left
        prepare_by(p, "gy_leave", e)  # SOS Kirol
        for src in [c for c in p.creatures if c.card.gy_leave and not c.dead]:
            kind, value, once = src.card.gy_leave
            if once:
                if src.once.get("gy_leave") == p.now:
                    continue
                src.once["gy_leave"] = p.now
            if kind == "drain" and p.opponent is not None:
                p.opponent.life -= value
                gain_life(p, value)
            elif kind == "draw":
                _draw(p, value)
            elif kind in ("token", "tapped_token"):
                before = len(p.creatures)
                make_tokens(p, [(1, value)], p.now, e, p.opponent, src.card.name)
                if kind == "tapped_token":
                    for c in p.creatures[before:]:
                        c.tapped = True
            elif kind == "pump_self":  # SOS Owlin Historian
                src.pump += value[0]
                src.tpump += value[1]
            elif kind == "counter_self":  # SOS Spirit Mascot
                src.bonus += value
            elif kind == "ping_life" and p.opponent is not None:
                deal_noncombat(p, p.opponent, value[0], e)
                gain_life(p, value[1])
            e["events"].append(i18n.t("{p}: {src_card_name} – Karte verlässt den Friedhof", p=i18n.t(p.name), src_card_name=src.card.name))
        for x in [x for x in p.perms if isinstance(x, Card) and x.gy_leave]:  # SOS Ark of Hunger (Artefakt)
            kind, value, _once = x.gy_leave
            if kind == "ping_life" and p.opponent is not None:
                deal_noncombat(p, p.opponent, value[0], e)
                gain_life(p, value[1])
            elif kind == "drain" and p.opponent is not None:
                p.opponent.life -= value
                gain_life(p, value)
            elif kind == "draw":
                _draw(p, value)
            e["events"].append(i18n.t("{p}: {src_card_name} – Karte verlässt den Friedhof", p=i18n.t(p.name), src_card_name=x.name))
        p.gy_seen = max(p.gy_seen, p.gy_left)


def death_bolt(p, n, name, e):
    """"When this creature dies, it deals N damage to any target" (Stufe 2, "any target"): Lethal an den Gegner, sonst
    die gefaehrlichste gegnerische Kreatur, die daran stirbt (mit Power > 0), sonst an den Gegner."""
    opp = p.opponent
    if opp is None:
        return
    killable = [c for c in opp.creatures if not c.dead and c.power > 0 and c.toughness - c.damage <= n
                and not hexproof(c) and not c.has("indestructible")]
    if opp.life > n and killable:
        pick = max(killable, key=danger)
        pick.damage += n
        e["events"].append(i18n.t("{p}: {name} – {n} Schaden an {pick_card_name}", p=i18n.t(p.name), name=name, n=n, pick_card_name=pick.card.name))
    else:
        e["events"].append(i18n.t("{p}: {name} – {n} Schaden an {opp}", p=i18n.t(p.name), name=name, n=n, opp=i18n.t(opp.name)))
        deal_noncombat(p, opp, n, e)


def check_auras(p, e=None):
    """704.5m: eine eigene Aura (Splinter Twin), deren Kreatur nicht mehr da ist, kommt in den Friedhof; ebenso eine
    Lock-Aura (eigene oder des Gegners), deren Kreatur das Spielfeld verlassen hat."""
    for q in (p, p.opponent):
        if q is None:
            continue
        for link in list(q.lock_links):
            holder = link["creature"].ctl
            if holder is None or link["creature"] not in holder.creatures or link["creature"].dead:
                q.lock_links.remove(link)
                if link["aura"] in q.perms:
                    q.perms.remove(link["aura"])
                    q.graveyard.append(link["aura"])
                    if e is not None:
                        e["events"].append(i18n.t("{q}: {x2} in den Friedhof (keine Kreatur mehr)", q=i18n.t(q.name), x2=link['aura'].name))
    attached = Counter(a for c in p.creatures for a in c.auras)
    for card in list(p.perms):
        if not (card.twin or ((card.aura_pump or card.aura_kw or card.animate_artifact) and card.is_aura)):
            continue
        if attached[card] > 0:
            attached[card] -= 1
            continue
        p.perms.remove(card)
        p.graveyard.append(card)
        if e is not None:
            e["events"].append(i18n.t("{p}: {card_name} in den Friedhof (keine Kreatur mehr)", p=i18n.t(p.name), card_name=card.name))


def noncreature_targets(caster, victim, allowed):
    """Nichtkreatur-Permanents von victim als Ziel, beste zuerst: [(Rang, Gleichstand, Ziel)]. Ziel ist ein Eintrag
    aus trap_links (Falle) oder die Karte. Rang 1: Falle mit einer unserer Karten, 2: Lock-Aura auf unserer Kreatur,
    3: Splinter Twin oder Ausruestung an seiner Kreatur, 4: sonstige Verzauberungen/Artefakte (Way of ... vor anderen,
    dann Manawert). Token nie. allowed: "artifact_enchantment" (ohne Planeswalker) oder "noncreature"/"nonland"."""
    out, used = [], Counter()

    def ok(card):
        return not card.is_token and not card.cloak_hexproof and (
            allowed != "artifact_enchantment" or not card.is_planeswalker)

    for link in victim.trap_links:
        if link["owner"] is caster and ok(link["trap"]) and not link["card"].is_token:
            out.append((1, (link["card"].mv,), link))
            used[link["trap"]] += 1
    for link in victim.lock_links:
        if link["creature"] in caster.creatures and ok(link["aura"]):
            out.append((2, (link["creature"].card.mv,), link["aura"]))
            used[link["aura"]] += 1
    for c in victim.creatures:
        for a in list(c.auras) + list(c.gear):
            if ok(a):
                out.append((3, danger(c), a))
                used[a] += 1
    rest = Counter(victim.perms)
    rest.subtract(used)
    for card, n in rest.items():
        if n > 0 and ok(card) and not card.is_planeswalker:
            out.append((4, (card.name.startswith("Way of the"), card.mv), card))
    return sorted(out, key=lambda o: (o[0], tuple(-x if isinstance(x, int) else -int(x) for x in o[1])))


def _return_linked(link, e):
    """610.3: die exilierte Karte kehrt unter der Kontrolle ihres Besitzers zurueck (610.3c), als neues Objekt (400.7);
    ein Token nicht (111.8)."""
    owner, card = link["owner"], link["card"]
    if card.is_token:
        return
    e["events"].append(i18n.t("{owner}: {card_name} kehrt aus dem Exil zurück", owner=i18n.t(owner.name), card_name=card.name))
    if link["creature"]:
        new = Creature(card, owner.now)
        owner.creatures.append(new)
        creature_enters(owner, new, owner.now, e, owner.opponent, cast=False)
    else:
        owner.perms.append(card)
        permanent_enters(owner, owner.opponent, card, owner.now, e)


def destroy_permanent(p, target, e, exile=False):
    """Ein Nichtkreatur-Permanent von p verlaesst das Spielfeld (zerstoert, bei exile ins Exil). target: Karte oder
    Eintrag aus trap_links. Folgen: Falle gibt ihre Karte zurueck, Lock-Aura gibt die Kreatur frei, Aura/Ausruestung
    loesen sich."""
    link = target if isinstance(target, dict) else None
    card = link["trap"] if link else target
    if card not in p.perms:
        return False
    p.perms.remove(card)
    if not card.is_token and not exile:
        p.graveyard.append(card)
    e["events"].append(i18n.t("{p}: {card_name} ", p=i18n.t(p.name), card_name=card.name) + (i18n.t("ins Exil") if exile else i18n.t("zerstört")))
    if link is None:
        link = next((l for l in p.trap_links if l["trap"] == card), None)
    if link is not None and link in p.trap_links:
        p.trap_links.remove(link)
        _return_linked(link, e)
    for lock in list(p.lock_links):
        if lock["aura"] == card:
            p.lock_links.remove(lock)
            lock["creature"].locked = False
            break
    for c in p.creatures:
        if card in c.auras:
            c.auras.remove(card)
            break
        if card in c.gear:
            c.gear.remove(card)
            break
    bury((p, p.opponent) if p.opponent is not None else (p,), e)
    return True


def perm_abilities(me, opp, step, e):
    """Eigene Main Phase (Sorcery-Zeit): Budding Insurgent opfert sich fuer ein Ziel aus Rang 1-3 (Karte, wenn es
    eine legendaere Verzauberung war); The Echoverse Fulcrum, wenn die gegnerischen Kreaturen (Manawert + Power)
    mindestens doppelt so viel wert sind wie unsere."""
    for c in list(me.creatures):
        if c.dead or not c.card.sac_perm_removal:
            continue
        targets = [t for t in noncreature_targets(me, opp, c.card.sac_perm_removal) if t[0] <= 3]
        if not targets:
            continue
        if c.card.sac_perm_cost and not _pay_open(me, c.card.sac_perm_cost, treasure=False):
            continue  # SOS Shattered Acolyte: {1}
        target = targets[0][2]
        card = target["trap"] if isinstance(target, dict) else target
        c.dead = True
        e["events"].append(i18n.t("{me}: opfert {c_card_name}", me=i18n.t(me.name), c_card_name=c.card.name))
        bury((me,), e)
        destroy_permanent(opp, target, e)
        if c.card.sac_perm_draw and card.legendary and not card.is_artifact and not card.is_planeswalker:
            _draw(me)
    for card in list(me.perms):
        if not card.sweep_ability:
            continue
        theirs = sum(c.card.mv + c.power for c in opp.creatures if not c.dead)
        ours = sum(c.card.mv + c.power for c in me.creatures if not c.dead)
        if theirs <= 0 or theirs < 2 * ours or not _pay_ability(me, card.sweep_ability, "free"):
            continue
        destroy_permanent(me, card, e, exile=True)
        for c in me.creatures + opp.creatures:
            c.dead = c.dead or not c.has("indestructible")  # 702.12b
        e["events"].append(i18n.t("{me}: {card_name} – alle Kreaturen zerstört", me=i18n.t(me.name), card_name=card.name))
        bury((me, opp), e)


def choose_discard(p):
    """Abwerfen: ueberzaehliges Land (Feld + Hand >= hoechster Manawert der Hand), sonst die guenstigste Karte."""
    if not p.hand:
        return None
    lands = [c for c in p.hand if c.is_land]
    spells = [c for c in p.hand if not c.is_land]
    need = max((c.mv for c in spells), default=0)
    if lands and (not spells or len(p.lands) + len(lands) >= need):
        return lands[0]
    return min(spells, key=lambda c: (c.mv, c.name))


def _sacrificer(p):
    """Eigene Kreatur mit "{N}, Sacrifice another creature: Marke auf sich" (Edgar, Ancient Bloodlord) bzw.
    "{N}, Sacrifice a creature: Marke auf jeden Klingonen" (General Chang)."""
    return next((c for c in p.creatures if (c.card.sac_counter or c.card.sac_klingon or c.card.sac_trample_draw)
                 and not c.dead), None)


def sacrifice_for(p, victim, e, mode="rest"):
    """Opfert victim fuer die Faehigkeit von Edgar (bezahlt mit mode, siehe _pay_ability). victim stirbt (bury
    danach), Edgar bekommt seine Marke und die Schluesselwoerter bis Rundenende."""
    if victim.card.self_sac_destroy and not victim.dead and kirk_sac(p, victim, e, mode):
        return True  # Kirk, Commanding Officer: stirbt ohnehin
    ed = _sacrificer(p)
    if ed is None or victim is ed or victim.dead:
        return False
    if ed.card.sac_trample_draw and not ed.card.sac_counter and not ed.card.sac_klingon:  # Gowron
        victim.dead = True
        ed.extra.add("trample")
        if "klingon" in victim.card.creature_types:
            _draw(p)
            p.life -= 1
        e["events"].append(i18n.t("{p}: {ed_card_name} opfert {victim_card_name}", p=i18n.t(p.name), ed_card_name=ed.card.name, victim_card_name=victim.card.name))
        return True
    if not ed.card.sac_counter:  # General Chang
        if not _pay_ability(p, ed.card.sac_klingon, mode):
            return False
        victim.dead = True
        for k in p.creatures:
            if "klingon" in k.card.creature_types and not k.dead:
                k.bonus += 1
        e["events"].append(i18n.t("{p}: {ed_card_name} opfert {victim_card_name} (Marke auf jeden Klingonen)", p=i18n.t(p.name), ed_card_name=ed.card.name, victim_card_name=victim.card.name))
        return True
    alts, n, kws = ed.card.sac_counter
    if not _pay_ability(p, alts, mode):
        return False
    victim.dead = True
    ed.bonus += n
    ed.extra |= set(kws)
    e["events"].append(i18n.t("{p}: {ed_card_name} opfert {victim_card_name} (+{n}/+{n}", p=i18n.t(p.name), ed_card_name=ed.card.name, victim_card_name=victim.card.name, n=n)
                       + (", " + ", ".join(kws) if kws else "") + ")")
    return True


def kirk_sac(p, kirk, e, mode="rest"):
    """Kirk, Commanding Officer (Nutzer 2026-11-04: nur, wenn er ohnehin stirbt): sich opfern und das wertvollste
    Artefakt bzw. die wertvollste Verzauberung des Gegners zerstoeren (Locks auf unseren Kreaturen zuerst)."""
    opp = p.opponent
    targets = noncreature_targets(p, opp, "artifact_enchantment") if opp is not None else []
    if not targets or not _pay_ability(p, kirk.card.self_sac_destroy, mode):
        return False
    kirk.dead = True
    e["events"].append(i18n.t("{p}: {kirk_card_name} opfert sich", p=i18n.t(p.name), kirk_card_name=kirk.card.name))
    destroy_permanent(opp, targets[0][2], e)
    return True


def sacrifice_blockers(dfn, pairs, e):
    """Nach den Blocks: ein eigener Blocker, der stirbt, ohne den Angreifer zu toeten, wird fuer Edgar geopfert. Der
    Angreifer bleibt geblockt (509.1h) und macht keinen Schaden; nicht gegen Trample (702.19e: alles ginge an uns)."""
    if _sacrificer(dfn) is None and not any(b.card.self_sac_destroy for _a, bs in pairs for b in bs):
        return
    done = False
    for att, bs in pairs:
        if att.has("trample") or not bs:
            continue
        att_dies, die = outcome(att, bs)
        if att_dies:
            continue
        for b, dies in zip(bs, die):
            if dies and sacrifice_for(dfn, b, e):
                done = True
    if done:
        bury((dfn,), e)


def sacrifice_for_lethal(me, opp, step, e):
    """Vor dem eigenen Angriff: opfert die schwaechsten anderen Kreaturen (Token zuerst) fuer Edgar, wenn Marken und
    Menace Lethal ergeben. Gerechnet wird ohne den Schaden der Geopferten."""
    ed = _sacrificer(me)
    if ed is None or not ed.card.sac_counter or not can_attack(ed, step) or _attack_value(me, opp, step) >= opp.life:
        return
    alts, n, kws = ed.card.sac_counter
    others = sorted((c for c in me.creatures if c is not ed and not c.dead),
                    key=lambda c: (not c.card.is_token, c.power, c.toughness, c.card.mv))
    pool = list(me.open) + [ANY_COLOR] * treasure_count(me)
    for k in range(1, min(3, len(others)) + 1):
        pool = pay(pool, alts)
        if pool is None:
            return
        picked, extra = others[:k], set(ed.extra)
        for c in picked:
            c.dead = True
        ed.bonus += n * k
        ed.extra |= set(kws)
        value = _attack_value(me, opp, step)
        for c in picked:
            c.dead = False
        ed.bonus -= n * k
        ed.extra = extra
        if value >= opp.life:
            for c in picked:
                sacrifice_for(me, c, e, "any")
            bury((me,), e)
            return


def surplus_land(p):
    """Ueberzaehliges Land auf der Hand (Laender auf Feld und Hand reichen schon fuer die teuerste Handkarte)."""
    lands = [c for c in p.hand if c.is_land]
    need = max((c.mv for c in p.hand if not c.is_land), default=0)
    if lands and len(p.lands) + len(lands) >= need:
        return lands[0]
    return None


def _draw(p, n=1):
    """n Karten ziehen. Mr. Spock: jedes Ziehen wird zu zwei (614.1; mehrere Spocks verdoppeln jeweils); Data: eine
    +1/+1-Marke je gezogene Karte."""
    creatures = getattr(p, "creatures", ())
    doubles = sum(1 for c in creatures if c.card.draw_double and not c.dead)
    data = [c for c in creatures if c.card.draw_counter and not c.dead]
    for _ in range(n * 2 ** doubles):
        if p.library:
            p.hand.append(p.library.pop(0))
            p.drawn += 1
            for c in data:
                c.bonus += 1


def tap_ready(p, c):
    """{T}-Faehigkeit erlaubt (302.6): seit Beginn des letzten eigenen Zugs unter unserer Kontrolle oder Haste."""
    return not c.tapped and not c.dead and (c.entered < p.turn_start or c.has("haste"))


def use_draw_ability(p, c, ab, e):
    """Eine Faehigkeit zum Ziehen: Loot (ziehen, dann abwerfen) immer; Rummage (erst abwerfen) nur mit
    ueberzaehligem Land; Land opfern (Marwyn, the Clearcutter) nur bei mindestens 6 Laendern auf dem Feld und mehr
    Laendern als der hoechste Manawert der Hand."""
    alts, tap, kind = ab
    if tap and not tap_ready(p, c):
        return False
    if kind == "rummage":
        gone = surplus_land(p)
        if gone is None or not _pay_ability(p, alts, "rest"):
            return False
    elif kind == "loot" and any(g or cols for g, cols in alts):  # Loot mit Kosten (Isolinear Processor)
        if not _pay_ability(p, alts, "rest"):
            return False
    elif kind == "sac_land":
        need = max((x.mv for x in p.hand if not x.is_land), default=0)
        if len(p.lands) < 6 or len(p.lands) <= need or not _pay_ability(p, alts, "rest"):
            return False
    c.tapped = c.tapped or tap
    if kind == "loot":
        _draw(p)
        gone = choose_discard(p)
        if gone is not None:
            p.hand.remove(gone)
            p.graveyard.append(gone)
            discarded(p, e)
        e["events"].append(i18n.t("{p}: {c_card_name} lootet", p=i18n.t(p.name), c_card_name=c.card.name) + (i18n.t(" (wirft {gone_name} ab)", gone_name=gone.name) if gone else ""))
    elif kind == "rummage":
        p.hand.remove(gone)
        p.graveyard.append(gone)
        discarded(p, e)
        _draw(p)
        e["events"].append(i18n.t("{p}: {c_card_name} wirft {gone_name} ab und zieht", p=i18n.t(p.name), c_card_name=c.card.name, gone_name=gone.name))
    else:
        sac = _redundant_land(p)
        p.lands.remove(sac)
        p.graveyard.append(sac)
        _draw(p)
        e["events"].append(i18n.t("{p}: {c_card_name} opfert {sac_name} und zieht", p=i18n.t(p.name), c_card_name=c.card.name, sac_name=sac.name))
    return True


def draw_abilities(p, e):
    """Am Ende des gegnerischen Zugs: alle Faehigkeiten zum Ziehen der eigenen Kreaturen und Artefakte (Murmuring
    Volume; Artefakte fallen nicht unter 302.6)."""
    for c in list(p.creatures):
        for ab in c.card.draw_abilities:
            use_draw_ability(p, c, ab, e)
    for card in list(p.perms):
        for ab in card.draw_abilities:
            use_draw_ability(p, Creature(card, -99), ab, e)


def choose_from_hand(victim, kind):
    """Wir waehlen aus der Hand des Gegners: eine bleibende Karte ("permanent") bzw. eine Nichtland-Karte, zuerst
    eine, die er naechste Runde wirken koennte (Manawert <= Laender + 1), dann der hoechste Manawert, bei Gleichstand
    der hoechste Removal-Score."""
    pool = [c for c in victim.hand if not c.is_land and (kind != "permanent" or not c.is_instant_sorcery)]
    if not pool:
        return None
    soon = [c for c in pool if c.mv <= len(victim.lands) + 1]
    return max(soon or pool, key=lambda c: (c.mv, c.removal_points, c.name))


def discarded(p, e, cards=None):
    """p hat eine oder mehrere Karten abgeworfen (701.9): Tinybones beider Spieler schaedigt die Gegner seines
    Kontrolleurs; Titanbones gibt beim Abwerfen Leben. cards: die abgeworfenen Karten (sonst die zuletzt in den
    Friedhof gelegte)."""
    gone = cards if cards is not None else p.graveyard[-1:]
    p.discards_turn += len(gone)
    for c in gone:
        gain_life(p, c.discard_life)
    for q in (p, p.opponent):
        if q is None:
            continue
        for c in q.creatures:
            if c.card.discard_ping and not c.dead:
                deal_noncombat(q, q.opponent, c.card.discard_ping, e)


def discard(p, n, e):
    done = 0
    gone = []
    for _ in range(n):
        card = choose_discard(p)
        if card is None:
            break
        p.hand.remove(card)
        p.graveyard.append(card)
        e["events"].append(i18n.t("{p} wirft ab: {card_name}", p=i18n.t(p.name), card_name=card.name))
        done += 1
        gone.append(card)
    if done:
        discarded(p, e, gone)


def cast_removal(card, caster, victim, e, step, target=None):
    """Wirkung des Removals von card (Card.removal) gegen victim. Gestorbene Kreaturen kommen in den Friedhof.
    Empower X: Overwrite the Multiverse zaehlt die exilierten Kreaturen beider Seiten, Violent Echoes den Schaden
    ueber die restliche Toughness bzw. Loyalty hinaus (120.4a)."""
    if not card.empower_x:
        return _cast_removal(card, caster, victim, e, step, target)
    sides = (caster, victim)
    alive = [c for p in sides for c in p.creatures if not c.dead]
    left = {id(c): (c.toughness - c.damage, c.damage) for c in victim.creatures if not c.dead}
    loyal = {id(w): w.loyalty for w in victim.walkers}
    out = _cast_removal(card, caster, victim, e, step, target)
    gone = [c for c in alive if c.dead or not any(c is x for p in sides for x in p.creatures)]
    if card.empower_x == "exiled":
        x = len(gone)
    else:
        amount = _amount(card.removal, caster)
        x = max([amount - left[id(c)][0] for c in victim.creatures + gone
                 if id(c) in left and (c.damage != left[id(c)][1] or c in gone)]
                + [amount - loyal[id(w)] for w in victim.walkers if id(w) in loyal and w.loyalty != loyal[id(w)]]
                + [0])
    _jace_add(caster, x, e)
    return out


def _cast_removal(card, caster, victim, e, step, target=None):
    spec = card.removal
    if not spec:
        return
    kind, any_target, self_discard = spec[0], spec[3], spec[5]
    if self_discard:  # "you may discard a card. When you do, ..."
        choice = choose_discard(caster)
        if choice is None:
            return
        caster.hand.remove(choice)
        caster.graveyard.append(choice)
        e["events"].append(i18n.t("{caster} wirft ab: {choice_name}", caster=i18n.t(caster.name), choice_name=choice.name))
        discarded(caster, e)
    amount = _amount(spec, caster)
    own_amount = amount
    if kind in ("damage", "sweep_damage") and amount > 0:  # Searing Soloist, Torbran (nur gegen den Gegner)
        own_amount = amount + red_bonus(caster, card, foe=False)
        amount += red_bonus(caster, card)
    if kind in ("sweep", "sweep_damage"):
        hit = list(victim.creatures)
        if not ("chosen_type",) in spec[2] and not ("opponents",) in spec[2]:
            hit += caster.creatures
        if ("nonartifact",) in spec[2]:  # Crystalline Entity
            hit = [c for c in hit if not c.card.is_artifact]
        if any(c.needs_many for c in victim.hand):  # The Needs of the Many gegen Massenremoval
            doomed = [c for c in hit if any(c is x for x in victim.creatures) and not c.dead
                      and not c.has("indestructible")
                      and (kind == "sweep" or c.toughness - c.damage <= amount)]
            if len(doomed) >= 2:
                needs_cast(victim, e, step, doomed)
        destroyed = 0
        for c in hit:
            if kind == "sweep":
                if not c.dead and not c.has("indestructible"):  # 702.12b
                    c.dead = True
                    c.once["destroyed"] = True
                    destroyed += 1
            else:
                c.damage += own_amount if any(c is x for x in caster.creatures) else amount
        if card.sweep_draw and destroyed:  # SDS Decree of Pain
            _draw(caster, destroyed)
            e["events"].append(i18n.t("{caster}: {card_name} – zieht {n}", caster=i18n.t(caster.name),
                                      card_name=card.name, n=destroyed))
        e["events"].append(i18n.t("{caster}: {card_name} trifft alle Kreaturen", caster=i18n.t(caster.name), card_name=card.name))
        bury((caster, victim), e)
        return
    if kind == "edict":
        alive = [c for c in victim.creatures if not c.dead]
        if alive:
            pick = (max(alive, key=lambda c: (c.card.mv, c.power)) if ("greatest",) in spec[2]
                    else min(alive, key=_value))
            pick.dead = True
            e["events"].append(i18n.t("{caster}: {card_name} – {victim} opfert {pick_card_name}", caster=i18n.t(caster.name), card_name=card.name, victim=i18n.t(victim.name), pick_card_name=pick.card.name))
        bury((victim,), e)
        return
    if target is None:
        target = choose_target(spec, caster, victim)
        lethal_face = kind == "damage" and any_target and victim.life <= amount
        pw = None if lethal_face else pw_target(card, caster, victim, target)
        if pw is not None:
            hit_walker(caster, victim, card, pw, e)
            return
    if kind == "damage" and any_target and (target is None or victim.life <= amount):
        deal_noncombat(caster, victim, amount, e)
        e["events"].append(i18n.t("{caster}: {card_name} – {amount} Schaden an {victim}", caster=i18n.t(caster.name), card_name=card.name, amount=amount, victim=i18n.t(victim.name)))
        return
    if target is None and card.exile_until:  # Memory Trap: sonst ein Nichtkreatur-Permanent
        nc = [t for t in noncreature_targets(caster, victim, "nonland") if t[0] <= 4]
        if nc:
            item = nc[0][2]
            gone = item["trap"] if isinstance(item, dict) else item
            caster.trap_links.append({"trap": card, "card": gone, "owner": victim, "creature": False})
            destroy_permanent(victim, item, e, exile=True)
            return
    if target is None:
        e["events"].append(i18n.t("{caster}: {card_name} ohne Ziel", caster=i18n.t(caster.name), card_name=card.name))
        return
    if target.dead or not any(target is c for c in victim.creatures):  # 608.2b: Ziel schon weg (z. B. Emblem)
        e["events"].append(i18n.t("{caster}: {card_name} ohne Ziel ({target_card_name} ist nicht mehr da)", caster=i18n.t(caster.name), card_name=card.name, target_card_name=target.card.name))
        return
    if not ward_ok(caster, target):  # Ward nicht bezahlbar: anderes Ziel
        target = choose_target(spec, caster, victim)
        if target is None:
            e["events"].append(i18n.t("{caster}: {card_name} ohne Ziel (Ward)", caster=i18n.t(caster.name), card_name=card.name))
            return
    if not pay_ward(caster, target, e):
        e["events"].append(i18n.t("{caster}: {card_name} ohne Ziel (Ward)", caster=i18n.t(caster.name), card_name=card.name))
        return
    kick = next((c[1] for c in spec[2] if c[0] == "kicked_sac"), 0) if card.kicker_sac else 0
    if kick:  # Eject the Warp Core (702.33): Kicker nur, wenn -2/-2 nicht reicht (selbst gesetzt)
        amount = spec[1]
        pick = flow_fodder(caster, _attacking(caster))
        if target.toughness - target.damage > amount and pick is not None:
            name = sac_fodder(caster, pick)
            amount = kick
            e["events"].append(i18n.t("{caster}: {card_name} mit Kicker ({name} geopfert)", caster=i18n.t(caster.name), card_name=card.name, name=name))
            bury((caster,), e)
    label = target.label()
    maco_tokens(victim, e)
    if protect_response(victim, target, caster, e, step):
        bury((caster, victim), e)
        e["events"].append(i18n.t("{caster}: {card_name} ohne Ziel ({target_card_name} hat Hexproof)", caster=i18n.t(caster.name), card_name=card.name, target_card_name=target.card.name))
        return
    _draw(victim, target.card.targeted_draw)  # Ruric Thar, Biomagus: Ziel eines gegnerischen Zaubers
    if kind in ("destroy", "damage", "minus", "counters", "lock") and sacrifice_for(victim, target, e):
        bury((caster, victim), e)  # als Antwort geopfert: der Zauber hat kein Ziel mehr (608.2b)
        e["events"].append(i18n.t("{caster}: {card_name} ohne Ziel ({target_card_name} geopfert)", caster=i18n.t(caster.name), card_name=card.name, target_card_name=target.card.name))
        return
    if kind == "destroy" and card.exile_until:  # 610.3: Exil, bis die Falle das Spielfeld verlaesst
        victim.creatures.remove(target)
        _leave(victim, target.card)
        if not target.card.is_token:
            caster.trap_links.append({"trap": card, "card": target.card, "owner": target.owner or victim,
                                      "creature": True})
        e["events"].append(i18n.t("{caster}: {card_name} – {label} ins Exil", caster=i18n.t(caster.name), card_name=card.name, label=label))
        bury((caster, victim), e)
        return
    if kind == "destroy":
        if target.has("indestructible"):  # 702.12b
            e["events"].append(i18n.t("{caster}: {card_name} – {label} ist unzerstörbar", caster=i18n.t(caster.name), card_name=card.name, label=label))
        else:
            target.dead = True
            if not card.exile_removal:  # Dr. McCoy, Surly Surgeon: nur Zerstoeren, kein Exil
                target.once["destroyed"] = True
        if card.removal_draw:  # SDS Ertai: "Its controller draws a card" (auch ohne Zerstoeren)
            _draw(victim)
    elif kind == "minus" and target.has("indestructible"):  # -X/-X wirkt: Toughness 0 (704.5f)
        target.pump -= amount
        target.tpump -= amount
    elif kind == "shuffle":  # Living Library: in die Bibliothek mischen
        victim.creatures.remove(target)
        _leave(victim, target.card)
        if not target.card.is_token:
            owner = target.owner or victim
            owner.library.insert(random.randint(0, len(owner.library)), target.card)
        e["events"].append(i18n.t("{caster}: {card_name} – {label} in die Bibliothek gemischt", caster=i18n.t(caster.name), card_name=card.name, label=label))
        bury((caster, victim), e)
        return
    elif kind in ("damage", "minus"):
        target.damage += amount
    elif kind == "counters":
        target.bonus -= amount
    elif kind == "fight":
        ours = max((c for c in caster.creatures if not c.dead), key=lambda c: c.power, default=None)
        if ours is None:
            return
        target.damage += ours.power
        ours.damage += target.power
        label += i18n.t(" (Fight mit {ours_card_name})", ours_card_name=ours.card.name)
    elif kind == "bounce":
        victim.creatures.remove(target)
        if not target.card.is_token:
            (target.owner or victim).hand.append(target.base_card or target.card)
            (target.owner or victim).returned_turn = victim.now  # Miles O'Brien
        _leave(victim, target.card)
        check_auras(victim, e)
        e["events"].append(i18n.t("{caster}: {card_name} – {label} zurück auf die Hand", caster=i18n.t(caster.name), card_name=card.name, label=label))
        return
    elif kind == "lock":
        target.locked = True
        if card.unprepare:  # Infinite Coursework: tappen, unprepared
            target.tapped = True
            target.prepared = False
        if card in caster.perms:
            caster.lock_links.append({"aura": card, "creature": target})
        e["events"].append(i18n.t("{caster}: {card_name} – {label} gesperrt", caster=i18n.t(caster.name), card_name=card.name, label=label))
        return
    elif kind == "tuck":
        victim.creatures.remove(target)
        _leave(victim, target.card)
        check_auras(victim, e)
        if target.card.is_token:  # Token ausserhalb des Spielfelds hoert auf zu existieren (111.7)
            e["events"].append(i18n.t("{caster}: {card_name} – {label} verschwindet", caster=i18n.t(caster.name), card_name=card.name, label=label))
            return
        owner = target.owner or victim
        if target.card.mv <= len(owner.lands) + 1:  # wieder spielbar: oben, sonst unten
            owner.library.insert(0, target.card)
            where = i18n.t("oben")
            if card.tuck_top_damage:  # Clash of Elements: oben kostet 2 Schaden
                deal_noncombat(caster, owner, card.tuck_top_damage, e)
        else:
            owner.library.append(target.card)
            where = i18n.t("unten")
        e["events"].append(i18n.t("{caster}: {card_name} – {label} {where} auf die Bibliothek", caster=i18n.t(caster.name), card_name=card.name, label=label, where=where))
        return
    e["events"].append(i18n.t("{caster}: {card_name} – {label}", caster=i18n.t(caster.name), card_name=card.name, label=label))
    before = target.finality
    if card.removal_exile or (card.exile_removal and kind == "destroy"):  # Exil statt Friedhof
        target.finality = True
    bury((caster, victim), e)
    target.finality = before


def _counter_mode(card):
    """Die Counter-Wirkung einer Karte (sie selbst oder ihr Modus), sonst None. SDS Ertai: Flash-Kreatur, die beim
    Betreten kontert."""
    if not card.is_instant and not (card.flash and card.is_creature and card.counter):
        return None
    if card.counter:
        return card
    if card.choices:
        return next((sub for sub in card.choices[1] if sub.counter), None)
    return None


def counter_fits(mode, spell):
    """Darf dieser Counter den Zauber treffen (Art und Farbe des Zaubers)?"""
    kind, colors, _n = mode.counter
    if kind == "creature_or_legendary" and not (spell.is_creature or spell.legendary):
        return False
    if kind == "noncreature" and spell.is_creature:
        return False
    if kind == "creature" and not spell.is_creature:  # SOS Essence Scatter
        return False
    return not colors or bool(colors_of_alts(spell.alts) & set(colors))


def counter_reason(holder, caster, spell, threat=None):
    """Kontern wir (holder) den Zauber von caster? 1. er bringt Lethal (Schaden am Spieler; Kampftrick oder Kreatur mit
    Haste, mit denen der Angriff Lethal wird), 2. Removal auf unsere gefaehrlichste Kreatur (auch Massenremoval, das sie
    toetet; keine Edikte), 3. Kreatur ab Manawert 3. threat: "lethal" oder das Ziel des Removals."""
    if threat == "lethal":
        return True
    face = sum(a[1] for m in spell.modes[:1] for a in m if a[0] == "face")
    spec = spell.removal
    if spec and spec[0] == "damage" and spec[3]:
        face = max(face, _amount(spec, caster))
    if face and face >= holder.life:
        return True
    alive = [c for c in holder.creatures if not c.dead]
    if spec and alive:
        best = max(alive, key=danger)
        if spec[0] == "sweep":
            return True
        if spec[0] == "sweep_damage":
            if best.toughness - best.damage <= spec[1]:
                return True
        elif spec[0] != "edict":
            target = threat if isinstance(threat, Creature) else choose_target(spec, caster, holder)
            if target is best:
                return True
    if spell.is_creature and spell.mv >= 3:
        return True
    if spell.is_creature and spell.haste and caster.turn_start == caster.now:  # Haste vor dem Kampf
        new = Creature(spell, caster.now)
        new.ctl = caster
        mine = [c for c in caster.creatures if can_attack(c, caster.now)]
        blockers = [b for b in holder.creatures if not b.tapped and not b.dead]
        if max_through(mine + [new], blockers) >= holder.life > max_through(mine, blockers):
            return True
    return False


def try_counter(caster, spell, step, e, threat=None, effects=None):
    """Antwortfenster: der Gegner von caster darf den Zauber kontern (701.6). Er nutzt den billigsten passenden
    Counterspell mit offenem Mana; weiche Counter ("unless its controller pays {N}") nur, wenn caster nicht zahlen kann.
    Ein Counterspell ist selbst keiner der Gruende, also gibt es keine Gegenkonter. Gibt True zurueck, wenn gekontert."""
    holder = caster.opponent
    if holder is None or spell.uncounterable:
        return False
    if spell.is_instant_sorcery and any(c.card.split_second and not c.dead for c in caster.creatures):
        return False  # Samut: Split Second (702.61), niemand kann antworten
    if not any(counter_reason(holder, caster, fx, threat) for fx in [spell] + list(effects or ())):
        return False
    options = []
    for c in holder.hand:
        mode = _counter_mode(c)
        if mode is None or not counter_fits(mode, spell):
            continue
        n = mode.counter[2]
        if n and _payable(caster, ((n, ()),)):
            continue  # weicher Counter: der Gegner wuerde zahlen
        alts = _alts(holder, c)
        if c.counter_alts_instsorc and spell.is_instant_sorcery:  # SOS Brush Off
            alts = c.counter_alts_instsorc
        if mode.counter_mv and spell.mv > mode.counter_mv:  # Highly Illogical: nur mit Kicker (702.33)
            if not c.kicker:
                continue
            alts = with_kicker(alts, c.kicker)
        if _payable(holder, alts):
            options.append((min(g + sum(k for _c, k in cols) for g, cols in alts), c.name, c, alts))
    if not spell.is_creature:  # Brazen Bluff: nur mit einer anderen Nichtkreatur-Karte auf der Hand
        for c in holder.hand:
            if c.bluff and _bluff_card(holder, c) is not None:
                alts = _alts(holder, c)
                if _payable(holder, alts):
                    options.append((min(g + sum(k for _c, k in cols) for g, cols in alts), c.name, c, alts))
    if not options:
        return False
    _cost, _name, card, alts = min(options, key=lambda o: (o[0], o[1]))
    if card.bluff:
        return brazen_bluff(holder, caster, card, alts, spell, step, e)
    _pay_open(holder, alts)
    holder.hand.remove(card)
    if card.is_creature:  # SDS Ertai: kommt ins Spiel, der Modus "kontern" ersetzt das Zerstoeren
        fresh = Creature(card, step)
        holder.creatures.append(fresh)
        on_cast(holder, card, step, e)
        holder.etb_mode_used = card
        creature_enters(holder, fresh, step, e, caster)
        holder.etb_mode_used = None
    else:
        holder.graveyard.append(card)
        on_cast(holder, card, step, e)
    e["events"].append(i18n.t("{holder}: {card_name} kontert {spell_name}", holder=i18n.t(holder.name), card_name=card.name, spell_name=spell.name))
    if card.countered_draw:  # Ertai: "Its controller draws a card"
        _draw(caster)
    return True


def with_kicker(alts, kicker):
    """Zahlungswege mit den Zusatzkosten des Kickers (601.2f)."""
    out = set()
    for g, cols in alts:
        for kg, kcols in kicker:
            both = Counter(dict(cols))
            both.update(dict(kcols))
            out.add((g + kg, tuple(sorted(both.items()))))
    return tuple(sorted(out))


def _bluff_card(p, bluff):
    """Die beste Nichtkreatur-Karte der Hand fuer Brazen Bluff (hoechster Manawert) oder None."""
    cands = [c for c in p.hand if c is not bluff and not c.is_creature and not c.is_land and c.alts]
    return max(cands, key=lambda c: (c.mv, c.name)) if cands else None


def brazen_bluff(holder, caster, card, alts, spell, step, e):
    """Brazen Bluff (Nutzer 2026-11-05, wie ein Counterspell): der Zaubernde gibt seinen Zauber auf, wenn unsere
    beste Nichtkreatur-Karte mindestens so viel Manawert hat; sonst wirken wir sie gratis (sie loest zuerst auf)."""
    _pay_open(holder, alts)
    holder.hand.remove(card)
    holder.graveyard.append(card)
    on_cast(holder, card, step, e)
    free = _bluff_card(holder, card)
    if free is not None and free.mv >= spell.mv:
        e["events"].append(i18n.t("{holder}: {card_name} – {caster} exiliert {spell_name}", holder=i18n.t(holder.name), card_name=card.name, caster=i18n.t(caster.name), spell_name=spell.name))
        return True
    if free is not None:
        holder.hand.remove(free)
        e["events"].append(i18n.t("{holder}: {card_name} – wirkt {free_name} gratis", holder=i18n.t(holder.name), card_name=card.name, free_name=free.name))
        _resolve(holder, caster, free, step, e)
    return False


def held_counter(p, orig=None):
    """Billigster Counterspell der Hand (Kosten nach Behold a Jace) zum Freihalten: (Karte, Kosten) oder None.
    orig: Handkarte -> Originalkarte (siehe held_removal)."""
    orig = orig or {}
    opts = [(c, _alts(p, orig.get(c, c))) for c in p.hand if _counter_mode(c) is not None]
    if not opts:
        return None
    return min(opts, key=lambda o: (min(g + sum(n for _c, n in cols) for g, cols in o[1]), o[0].name))


def _resolve(me, opp, card, step, entry, owner=None, to_exile=False, modes=None):
    """Eine gewirkte Karte kommt ins Spiel bzw. wirkt: Kreatur aufs Feld, Permanents, Instants/Sorceries in den
    Friedhof. Erst die Ausloeser beim Wirken (on_cast), dann bei Permanents die Betreten-Effekte (wie bei jedem
    anderen Weg ins Spiel), bei Instants/Sorceries und Prepared-Kopien ihre Effekte (card_effects). Vorher darf der
    Gegner kontern: dann nur die Ausloeser beim Wirken, die Karte geht in den Friedhof (Flashback: Exil, Kopie: weg).
    Way of the Cryomancer: der erste Instant/Sorcery des Schritts wird kopiert; die Kopie loest zuerst auf, wird nicht
    gewirkt (707.10) und waehlt neue Ziele (707.10c). Jace's Machinations: im Zug des Gegners eine weitere
    Aktivierung der Jaces."""
    copy = card.is_instant_sorcery and not card.is_copy and me.copy_next == step
    if copy:
        me.copy_next = None
    if try_counter(me, card, step, entry, effects=modes):
        if card.is_copy:
            src = next((c for c in me.creatures if c.prepared and c.card.prepared[1] == card), None)
            if src is not None:
                src.prepared = False
        elif not to_exile or card.is_creature:  # Kreatur aus dem Friedhof (Finality): gekontert wieder dorthin
            (owner or me).graveyard.append(card)
        on_cast(me, card, step, entry)
        if copy:
            _resolve_copy(me, opp, card, step, entry, modes)
        codie_copies(me, opp, card, step, entry, modes)
        bury((me, opp), entry)
        return
    if card.is_copy:  # Prepared-Kopie: eine passende Kreatur ist nicht mehr prepared, kein Friedhof
        src = next((c for c in me.creatures if c.prepared and c.card.prepared[1] == card), None)
        if src is not None:
            src.prepared = False
    elif card.is_creature:
        fresh = Creature(card, step)
        fresh.owner = owner
        fresh.finality = to_exile  # aus dem Friedhof gewirkt (Storied Veteran, Overflow Submatrix)
        me.creatures.append(fresh)
    elif card.is_instant_sorcery:
        if not to_exile:  # Flashback: danach ins Exil
            (owner or me).graveyard.append(card)
    elif card.is_planeswalker and card.loyalty_start > 0:
        me.walkers.append(Walker(card, step))
    else:
        me.perms.append(card)
    on_cast(me, card, step, entry)
    if card.is_creature and not card.is_copy:
        creature_enters(me, fresh, step, entry, opp)  # nicht creatures[-1]: Wirk-Ausloeser koennen Kreaturen anhaengen
    elif card.is_instant_sorcery or card.is_copy:
        if copy:
            _resolve_copy(me, opp, card, step, entry, modes)
        codie_copies(me, opp, card, step, entry, modes)
        for _k in range(take_copies(me, card)):  # SOS: Mica, Aziza, Choreographed Sparks, Striking Palette ...
            _resolve_copy(me, opp, card, step, entry, modes)
        card_effects(me, opp, card, step, entry, modes)
    else:
        permanent_enters(me, opp, card, step, entry)
    if card.jace_instant and me.turn_start != step:
        jace_instant_turn(me, opp, step, entry)
    bury((me, opp), entry)


def codie_copies(me, opp, card, step, entry, modes):
    """Codie: ein gewirkter prepared-Zauber wird kopiert (je Codie eine Kopie, neue Ziele, 707.10c)."""
    if not (card.is_copy and card.is_instant_sorcery):
        return
    for c in [c for c in me.creatures if c.card.codie_copy and not c.dead]:
        _resolve_copy(me, opp, card, step, entry, modes)


def _resolve_copy(me, opp, card, step, entry, modes):
    """Kopie eines Instants/Sorcery (Way of the Cryomancer): nur die Effekte, kein Wirken."""
    entry["events"].append(i18n.t("{me}: Kopie von {card_name}", me=i18n.t(me.name), card_name=card.name))
    for ef in once_effects(card) if not card.choices else ():  # Empower gehoert zum Effekt (sonst beim Wirken)
        if ef[1] == "spell":
            _jace_add(me, ef[2], entry)
    card_effects(me, opp, card, step, entry, modes)  # zieht die Planung schon, zieht danach das Original selbst
    bury((me, opp), entry)


def jace_instant_turn(p, opp, step, e):
    """Jace's Machinations im Zug des Gegners: der Jace-Token und jeder echte Jace-Planeswalker duerfen dort noch
    einmal aktivieren (606.3 zaehlt je Zug); gewaehlt wird wie nach Main 2."""
    if jace_present(p):
        p.jace.used = False
        if walker_engine(p):
            walker_phase(p, opp, step, e, "after")
        else:
            _jace_activate(p, step, e, True)
    for w in list(p.walkers):
        if w.card.is_jace and w in p.walkers:
            w.used = False
            opts = pw_options(p, opp, w, step, "after")
            if opts:
                activate_pw(p, opp, w, (opts[0][2], opts[0][3]), step, e, opts[0][4])


def ghost_blink(p, card, step, e):
    """Ghost of Illyria (selbst gesetzt): ein eigenes Nichtland-Permanent mit Wert beim Betreten bis zum Endsegment
    exilieren - Nichtkreatur-Permanents und Kreaturen, die in diesem Zug nicht angreifen koennen, zuerst."""
    cands = [(not can_attack(c, step), c.card.mv, c) for c in p.creatures if not c.dead and c.card.name != card.name
             and not c.card.is_token and etb_value(c.base_card or c.card)]
    perms = [x for x in p.perms if not x.is_land and not x.is_token and etb_value(x) and not x.station]
    if perms:
        pick = max(perms, key=lambda x: (x.mv, x.name))
        p.perms.remove(pick)
        p.ghost_back.append((pick, False))
    elif cands:
        c = max(cands, key=lambda t: (t[0], t[1]))[2]
        p.creatures.remove(c)
        _leave(p, c.card)
        check_auras(p, e)
        pick = c.base_card or c.card
        p.ghost_back.append((pick, True))
    else:
        return
    e["events"].append(i18n.t("{p}: {card_name} exiliert {pick_name} bis zum Endsegment", p=i18n.t(p.name), card_name=card.name, pick_name=pick.name))


def explore(p, c, e):
    """Explore (701.44): Land von oben auf die Hand, sonst eine Marke; die Karte bleibt oben, wenn wir sie bald wirken
    koennen (Manawert hoechstens Laender + 1), sonst in den Friedhof (selbst gesetzt)."""
    if not p.library:
        return
    top = p.library[0]
    if top.is_land:
        p.hand.append(p.library.pop(0))
        return
    c.bonus += 1
    if top.mv > len(p.lands) + 1:
        p.graveyard.append(p.library.pop(0))
        library_to_graveyard(p)


def q_copies(me, opp, step, e):
    """Q in Main 2 mit sonst ungenutztem Mana (Nutzer 2026-11-05): Kopie der exilierten Karte wirken, dafuer die
    schwaechste Handkarte exilieren - ueberzaehliges Land, sonst eine Karte, die wir nicht bald wirken koennen, sonst
    die billigste von mehreren bald wirkbaren (nie die letzte)."""
    progress = True
    while progress:
        progress = False
        for card in list(me.q_cards):
            alts = _alts(me, card)
            need = min(g + sum(k for _c, k in cols) for g, cols in alts) if alts else 99
            fodder = surplus_land(me)
            if fodder is None:
                soon = [c for c in me.hand if not c.is_land and c.mv <= len(me.lands) + 1]
                late = [c for c in me.hand if not c.is_land and c.mv > len(me.lands) + 1]
                fodder = (min(late, key=lambda c: (c.mv, c.name)) if late
                          else min(soon, key=lambda c: (c.mv, c.name)) if len(soon) >= 2 else None)
            if fodder is None or not legend_ok(me, card) or free_units(me) < need:
                continue
            if not _pay_open(me, alts, treasure=False):
                continue
            me.hand.remove(fodder)
            copy = card._replace(is_token=True)
            e["events"].append(i18n.t("{me}: Q – Kopie von {card_name} (exiliert {fodder_name})", me=i18n.t(me.name), card_name=card.name, fodder_name=fodder.name))
            _resolve(me, opp, copy, step, e)
            if copy in me.graveyard:
                me.graveyard.remove(copy)
            progress = True


def genesis_swap(me, opp, step, e):
    """Genesis Device in Main 2 (Nutzer 2026-11-05): fehlt eine Farbe, die das Deck braucht, und liegt ein passendes
    Land in der Bibliothek, werden so viele Laender geopfert, wie die Bibliothek Laender hat (doppelte Farben zuerst),
    und ebenso viele geholt (fehlende Farben zuerst) - das duennt die Bibliothek aus. Landfall loest aus."""
    for dev in [x for x in me.perms if x.genesis_swap]:
        need_cols = set()
        for c in me.hand + me.library:
            if not c.is_land:
                need_cols |= colors_of_alts(c.alts)
        have = set().union(*(l.land_colors for l in me.lands)) if me.lands else set()
        missing = need_cols - have
        lib_lands = [c for c in me.library if c.is_land]
        if not any(set(l.land_colors) & missing for l in lib_lands):
            continue
        alts = dev.genesis_swap
        cost = min(g + sum(k for _c, k in cols) for g, cols in alts)
        if free_units(me) < cost or not _pay_open(me, alts, treasure=False):
            continue
        me.perms.remove(dev)
        me.graveyard.append(dev)
        k = min(len(me.lands), len(lib_lands))
        common = Counter(l.land_colors for l in me.lands)
        gone = sorted(me.lands, key=lambda l: -common[l.land_colors])[:k]
        for l in gone:
            me.lands.remove(l)
            me.graveyard.append(l)
        picks = []
        for col in sorted(missing):
            hit = next((l for l in lib_lands if col in l.land_colors and l not in picks), None)
            if hit is not None and len(picks) < k:
                picks.append(hit)
        picks += [l for l in lib_lands if l not in picks][:k - len(picks)]
        for l in picks:
            me.library.remove(l)
        random.shuffle(me.library)
        e["events"].append(i18n.t("{me}: {dev_name} tauscht {k} Länder", me=i18n.t(me.name), dev_name=dev.name, k=k))
        for l in picks:
            me.lands.append(l)
            on_land(me, opp, l, step, e, with_mana=False)


def discover(p, opp, n, step, e):
    """Discover N (701.57): bis zur ersten Nichtland-Karte mit Manawert hoechstens N exilieren, gratis wirken (oder auf
    die Hand, wenn sie nicht sinnvoll ist), der Rest zufaellig unter die Bibliothek."""
    seen = []
    found = None
    while p.library:
        top = p.library.pop(0)
        if not top.is_land and top.mv <= n:
            found = top
            break
        seen.append(top)
    random.shuffle(seen)
    p.library.extend(seen)
    if found is None:
        return
    useful = legend_ok(p, found) and (not found.removal or found.removal[4] == "etb" or opp is None
                                      or has_target(found, p, opp))
    if useful:
        e["events"].append(i18n.t("{p}: Discover – wirkt {found_name}", p=i18n.t(p.name), found_name=found.name))
        _resolve(p, opp, found, step, e)
    else:
        p.hand.append(found)


def ds9_reveal(p, opp, n, step, e):
    """Deep Space 9: die obersten N Karten exilieren, alle Permanents davon ins Spiel (der Rest bleibt im Exil)."""
    top, p.library[:n] = p.library[:n], []
    for card in top:
        if card.is_instant_sorcery:
            continue
        if card.is_creature:
            new = Creature(card, step)
            p.creatures.append(new)
            creature_enters(p, new, step, e, opp, cast=False)
        elif card.is_land:
            p.lands.append(card)
            if opp is not None:
                on_land(p, opp, card, step, e, with_mana=False)
        else:
            p.perms.append(card)
            permanent_enters(p, opp, card, step, e)
    e["events"].append(i18n.t("{p}: Deep Space 9 – {x2}", p=i18n.t(p.name), x2=', '.join(c.name for c in top)))


def hand_exile(p, opp, card, e):
    """Salt Vampire bzw. Zero (selbst gesetzt): aus der Hand des Gegners Removal zuerst, sonst die teuerste
    Nichtland-Karte. Salt Vampire: er zieht dafuer; Zero: er darf sie fuer {2} mehr aus dem Exil spielen."""
    cands = [c for c in opp.hand if not c.is_land]
    if not cands:
        return
    pick = max(cands, key=lambda c: (bool(c.removal), c.mv, c.name))
    opp.hand.remove(pick)
    if card.hand_exile == "draw":
        _draw(opp)
    else:
        opp.impulse.append((pick._replace(alts=tuple((g + 2, cols) for g, cols in pick.alts)), 10 ** 9))
    e["events"].append(i18n.t("{p}: {card_name} exiliert {pick_name} aus der Hand von {opp}", p=i18n.t(p.name), card_name=card.name, pick_name=pick.name, opp=i18n.t(opp.name)))


def bones_cands(p):
    return [g for g in p.graveyard if not g.is_instant_sorcery and "doctor" not in g.creature_types]


def mode_value(p, opp, sub, step, end_step=False):
    """Wert eines Modus: Lethal > Removal (toetet) > Karte ziehen > Token > Marken/Pumps > Schaden > Leben.
    end_step: am Ende des gegnerischen Zugs zaehlen Pumps bis Rundenende nicht."""
    if sub.opp_minus_power:  # V'Ger: lohnt erst ab zwei gegnerischen Kreaturen (selbst gesetzt)
        return (4, 2) if opp is not None and sum(1 for c in opp.creatures if not c.dead) >= 2 else (0,)
    if sub.bones_return:  # Bones McCoy
        return (4, 0) if bones_cands(p) else (0,)
    if sub.bones_protect:
        return (1,)
    if sub.etb_clue:  # Raffi: Investigate wie Ziehen, ausser das Leben wird knapp
        return (0,) if p.life <= sub.life_loss + 2 else (4, 1)
    if sub.gy_hate:
        return (1,)
    spec = sub.removal
    atoms = [a for m in sub.modes[:1] for a in m]
    face = sum(a[1] for a in atoms if a[0] == "face")
    any_dmg = _amount(spec, p) if spec and spec[3] and spec[0] == "damage" else 0
    if opp is not None and (face or any_dmg) and face + any_dmg >= opp.life:
        return (6, face + any_dmg)
    if spec and opp is not None:
        if spec[0] in ("sweep", "sweep_damage", "edict"):
            if any(not c.dead for c in opp.creatures):
                return (5, 0, False, 0)
        else:
            target = choose_target(spec, p, opp)
            if target is not None:
                return (5,) + danger(target)
    if sub.perm_destroy and opp is not None and any(t[0] <= 4 for t in noncreature_targets(p, opp, sub.perm_destroy)):
        return (5, 0, False, 0)
    if sub.draws:
        return (4, sub.draws)
    if sub.loot:
        return (3.5,)
    if sub.creates_tokens:
        return (3, sum(n * (t.power + t.toughness) for n, t in sub.creates_tokens))
    alive = [c for c in p.creatures if not c.dead]
    if any(a[0] in ("counter", "counter_all") for a in atoms) and alive:
        return (2, 1)
    if not end_step and any(a[0] in ("pump", "pump_all") for a in atoms) and any(can_attack(c, step) for c in alive):
        return (2, 0)
    if not end_step and sub.grant_kw and not atoms and any(can_attack(c, step) for c in alive):
        return (2, 0)  # Ni'Var Science Academy: Flying fuer einen Angreifer
    if face or any_dmg:
        return (1.5, face + any_dmg)
    if sub.spell_life or sub.etb_life:
        return (1, sub.spell_life + sub.etb_life)
    if sub.gy_top_creature and any(c.is_creature for c in p.graveyard):
        return (0.75,)  # The Unicomplex: die naechste Karte ist eine Kreatur aus dem Friedhof
    if sub.surveil:
        return (0.5,)
    return (0,)


def choose_modes(p, opp, card, step, end_step=False):
    """So viele verschiedene Modi wie verlangt, die wertvollsten zuerst."""
    n, subs = card.choices
    if card.modes_all_empty_hand and not p.hand:  # Captain Kirk: ohne Handkarten alle Modi
        n = len(subs)
    return sorted(subs, key=lambda s: mode_value(p, opp, s, step, end_step), reverse=True)[:n]


def permanent_enters(p, opp, card, step, e):
    """Ein Nichtkreatur-Permanent kam ins Spiel: Jace-Ausloeser und Betreten-Effekte. Ein echter Planeswalker hat keine
    Betreten-Effekte (seine Texte sind Loyalty-Faehigkeiten und Ausloeser)."""
    if card.is_planeswalker and card.loyalty_start > 0:
        _jace_on_enter(p, card, step, e)
        ally_walker_enters(p, e)
        return
    if card.is_aura and (card.aura_pump or card.aura_kw) and not card.removal:  # eigene Aura auf die beste Kreatur
        alive = [c for c in p.creatures if not c.dead]
        if alive:
            pick = max(alive, key=lambda c: (can_attack(c, step), danger(c)))
            pick.auras.append(card)
            pick.extra |= set(card.aura_etb_kw)
            e["events"].append(i18n.t("{p}: {card_name} an {pick_card_name}", p=i18n.t(p.name), card_name=card.name, pick_card_name=pick.card.name))
    if card.discover:  # U.S.S. Discovery
        discover(p, opp, card.discover, step, e)
    if card.ds9_reveal:  # Deep Space 9
        ds9_reveal(p, opp, card.ds9_reveal, step, e)
    if card.peace:  # Peace in Our Time: eigenes Objekt, Marken
        live = card._replace()
        for i in range(len(p.perms) - 1, -1, -1):
            if p.perms[i] is card:
                p.perms[i] = live
                break
        p.peace.append({"card": live, "count": 0})
    if card.kobayashi is not None:  # Kobayashi Maru Scenario: eigenes Objekt, gewaehlte Modi
        live = card._replace()
        for i in range(len(p.perms) - 1, -1, -1):
            if p.perms[i] is card:
                p.perms[i] = live
                break
        p.kobayashi.append({"card": live, "used": []})
    if card.station:  # Station-Karte: eigenes Objekt im Spiel, Charge-Marken bleiben, bis sie das Spielfeld verlaesst
        live = card._replace()
        for i in range(len(p.perms) - 1, -1, -1):
            if p.perms[i] is card:
                p.perms[i] = live
                break
        p.stations.append({"card": card, "live": live, "since": step, "charge": 0, "creature": None})
        extra = sum(c.card.zefram_charge for c in p.creatures if not c.dead)  # Zefram Cochrane
        if extra:
            add_charge(p, p.stations[-1], extra)
            update_stations(p, step, e)
    if card.vehicle:  # Fahrzeug: seit wann unter unserer Kontrolle (fuer den Angriff, 302.6)
        p.vehicles.append({"card": card, "since": step, "crewed": None, "tapped": False})
    if card.equip_etb and card in p.perms:  # Ausruestung: beim Betreten anlegen
        kws, untap, kind = card.equip_etb
        host = None
        if kind == "token" and card.equip_carrier is not None:  # Dwarven Shortsword: erst das Token
            before = len(p.creatures)
            make_tokens(p, [(1, card.equip_carrier)], step, e, opp, card.name)
            host = p.creatures[-1] if len(p.creatures) > before else None
        elif kind != "token":
            host = gear_host(p, step, kind)
        if host is not None:
            attach_gear(p, card, host, e)
            host.extra |= set(kws)
            if untap:
                host.tapped = False
    if card.animate_artifact:  # Puppet Crafting: Artefakt wird 5/5-Construct
        target = animate_target(p)
        if target is not None:
            p.perms.remove(target)
            pw, tw = card.animate_artifact
            new = Creature(target._replace(is_creature=True, power=pw, toughness=tw, creature_types=("construct",)),
                           step - 1)  # lag schon auf dem Feld
            new.base_card = target
            new.auras.append(card)
            new.gy, new.ctl = p.graveyard, p
            p.creatures.append(new)
            e["events"].append(i18n.t("{p}: {card_name} belebt {target_name}", p=i18n.t(p.name), card_name=card.name, target_name=target.name))
    if card.is_artifact and no_enter_triggers(p):  # Karn, Argent Defender
        return
    if card.twin:
        attach_twin(p, opp, card, e)
    if card.saga:
        saga_enters(p, opp, card, step, e)
    if card.equip or card.station:
        p.gear_step = p.now
    if card.mission:  # eigenes Objekt je Mission, damit jede ihre Marken zaehlt (400.7)
        live = card._replace()
        for i in range(len(p.perms) - 1, -1, -1):
            if p.perms[i] is card:
                p.perms[i] = live
                break
        p.missions.append({"card": live, "quest": 0})
    if card.is_artifact and not card.is_token:
        mission_trigger(p, "artifact_enters", step, e)
    if card.cube_assimilate:
        cube_trigger(p, opp, step, e, card.name)
    if card.reliant_return:
        reliant_back(p, opp, card.reliant_return, step, e, card.name)
    _jace_etb(p, card, step, e)
    gain_life(p, card.etb_life)
    card_effects(p, opp, card, step, e)


def snw_x(p):
    """TRK Strange new worlds: Zahl der Laender mit verschiedenen Namen, die p kontrolliert."""
    return len({land.name for land in p.lands}) if p is not None else 0


def snw_atom(card, kind):
    return next((a for a in card.snw if a[0] == kind), None)


def snw_effects(me, opp, card, step, entry):
    """Strange new worlds beim Betreten bzw. Aufloesen (X jetzt gezaehlt) und Warp Speed beim Betreten."""
    x = snw_x(me)
    for atom in card.snw:
        kind = atom[0]
        if kind == "etb_tokens" and x:
            make_tokens(me, [(x, atom[1])], step, entry, opp, card.name)
        elif kind == "etb_life":
            gain_life(me, x)
        elif kind == "draw":  # Deep Space Scan: kein Handlimit bis zu unserem naechsten Zug
            _draw(me, x)
            me.no_hand_limit = True
            entry["events"].append(i18n.t("{me}: {card_name} zieht {x}", me=i18n.t(me.name), card_name=card.name, x=x))
        elif kind == "sweep":  # The Destruction of Praxis: -X/-X bis Rundenende, ab X >= N Token
            for c in [c for pl in (me, opp) if pl is not None for c in pl.creatures if not c.dead]:
                c.pump -= x
                c.tpump -= x
            entry["events"].append(i18n.t("{me}: {card_name} – alle Kreaturen −{x}/−{x}", me=i18n.t(me.name), card_name=card.name, x=x))
            bury((me, opp) if opp is not None else (me,), entry)
            if x >= atom[1]:
                make_tokens(me, list(atom[2]), step, entry, opp, card.name)
        elif kind == "etb_basic":  # Warp Speed: Basic Land (oder Planet) auf die Hand
            search_basics(me, 1, entry, card.name)
        elif kind == "chekov" and opp is not None:  # Gegner exiliert X, ein Land davon bleibt fuer uns spielbar
            top, opp.library[:x] = opp.library[:x], []
            lands = [c for c in top if c.is_land]
            entry["events"].append(i18n.t("{me}: {card_name} – {opp} exiliert {x4} Karte(n)", me=i18n.t(me.name), card_name=card.name, opp=i18n.t(opp.name), x4=len(top)))
            if lands:
                pick = chekov_land(me, lands)
                me.impulse.append((pick, 10 ** 9))
                entry["events"].append(i18n.t("{me}: {card_name} – {pick_name} spielbar", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
        elif kind == "branching":  # Permanents von oben getappt ins Spiel, der Rest zufaellig unter die Bibliothek
            top, me.library[:x] = me.library[:x], []
            rest = []
            for c in top:
                if c.is_instant_sorcery:
                    rest.append(c)
                elif c.is_creature:
                    new = Creature(c, step)
                    new.tapped = True
                    me.creatures.append(new)
                    creature_enters(me, new, step, entry, opp, cast=False)
                elif c.is_land:
                    me.lands.append(c)
                    if opp is not None:
                        on_land(me, opp, c, step, entry, with_mana=False)
                elif c.is_planeswalker and c.loyalty_start > 0:
                    me.walkers.append(Walker(c, step))
                    permanent_enters(me, opp, c, step, entry)
                else:
                    me.perms.append(c)
                    permanent_enters(me, opp, c, step, entry)
            random.shuffle(rest)
            me.library.extend(rest)
            entry["events"].append(i18n.t("{me}: {card_name} – {x3}", me=i18n.t(me.name), card_name=card.name, x3=', '.join(c.name for c in top)))


def praxis_ok(me, opp, card):
    """The Destruction of Praxis nur, wenn es mehr gegnerische als eigene Kreaturen toetet (nach Manawert), mindestens
    eine gegnerische, oder X die Token bringt und keine eigene stirbt."""
    atom = snw_atom(card, "sweep")
    if atom is None:
        return True
    x = snw_x(me)
    dies = lambda c: c.toughness - c.damage <= x
    theirs = sum(c.card.mv + 1 for c in opp.creatures if not c.dead and dies(c)) if opp is not None else 0
    mine = sum(c.card.mv + 1 for c in me.creatures if not c.dead and dies(c))
    return (theirs > mine) or (x >= atom[1] and not mine and theirs > 0)


def snw_tap_blocker(me, opp, step, e):
    """Suus Mahna Practitioner ({4}{U}, {T}, {X} weniger: tap target creature) zu Beginn des eigenen Kampfs: wie der
    Angriffs-Ausloeser "tap target creature defending player controls" der gefaehrlichste Blocker, der unseren
    staerksten moeglichen Angreifer aufhalten wuerde."""
    for src in [c for c in me.creatures if not c.dead and snw_atom(c.card, "tap_ability")]:
        if not tap_ready(me, src) or src.tapped:
            continue
        attackers = [c for c in me.creatures if c is not src and not c.dead and can_attack(c, step)]
        target = None
        for a in sorted(attackers, key=danger, reverse=True):
            cands = [b for b in opp.creatures if not b.dead and not b.tapped and can_block(b, a) and not hexproof(b)
                     and ward_ok(me, b)]
            if cands:
                stop = [b for b in cands if outcome(a, [b])[0] or not outcome(a, [b])[1][0]]
                target = max(stop or cands, key=danger)
                break
        if target is None:
            continue
        costs = reduce_costs(snw_atom(src.card, "tap_ability")[1], snw_x(me))
        if not _pay_open(me, costs, treasure=False) or not pay_ward(me, target, e):
            continue
        src.tapped = target.tapped = True
        e["events"].append(i18n.t("{me}: {src_card_name} tappt {target_card_name}", me=i18n.t(me.name), src_card_name=src.card.name, target_card_name=target.card.name))


def snw_sac_draw(p, e):
    """Warp Speed ({7}{U}{U}, {X} weniger, opfern: zwei Karten ziehen) am Ende des gegnerischen Zugs mit offenem
    Mana, das sonst ungenutzt bliebe."""
    for card in [x for x in p.perms if isinstance(x, Card) and snw_atom(x, "sac_draw")]:
        _kind, costs, n = snw_atom(card, "sac_draw")
        if not _pay_open(p, reduce_costs(costs, snw_x(p)), treasure=False):
            continue
        p.perms.remove(card)
        p.graveyard.append(card)
        _draw(p, n)
        e["events"].append(i18n.t("{p}: opfert {card_name} und zieht {n}", p=i18n.t(p.name), card_name=card.name, n=n))


def beam_pick(p, opp, scotty=False):
    """Beam me up (Nutzer 2026-10-30): die eigene Kreatur mit dem wertvollsten Betreten-Effekt, sonst die billigste;
    Token zuletzt (sie verschwinden); nie eine, ohne die ein toedlicher Gegenangriff moeglich wird. scotty: per Scotty
    gewirkt, Scotty selbst geht nicht zurueck."""
    their = [t for t in opp.creatures if not t.dead and (not t.card.defender or _defender_ok(t)) and t.dmg > 0] \
        if opp is not None else []
    cands = [c for c in p.creatures if not c.dead and not c.crew and not (scotty and c.card.scotty)]
    for c in sorted(cands, key=lambda c: (c.card.is_token, -etb_rank(c.card), c.card.mv, danger(c))):
        home = [h for h in p.creatures if not h.dead and not h.tapped and h is not c]
        if max_through(their, home) < p.life:
            return c
    return None


def beam_versions(p, opp):
    """Sorceries im Friedhof, die per Beam me up gewirkt werden koennen: [(Karte mit den Beam-Kosten, Original)].
    Eigene Beam-Kosten, sonst mit Scotty die Manakosten; nur wenn eine Kreatur zurueckgegeben werden kann."""
    scotty = any(c.card.scotty for c in p.creatures if not c.dead)
    out = []
    for c in p.graveyard:
        if c.is_instant or not c.is_instant_sorcery or not (c.beam or scotty):
            continue
        if beam_pick(p, opp, scotty=not c.beam) is None:
            continue
        out.append((_discounted(c._replace(alts=c.beam or c.alts, from_gy=True), discount(p), p), c))
    return out


def beam_up(p, opp, card, e):
    """Zusatzkosten von Beam me up: die Kreatur nach beam_pick auf die Hand (Token verschwinden). False: keine da."""
    c = beam_pick(p, opp, scotty=not card.beam)
    if c is None:
        return False
    p.creatures.remove(c)
    if not c.card.is_token:
        (c.owner or p).hand.append(c.base_card or c.card)
        (c.owner or p).returned_turn = p.now  # Miles O'Brien
    _leave(p, c.card)
    check_auras(p, e)
    e["events"].append(i18n.t("{p}: Beam me up – {c_card_name} zurück auf die Hand, {card_name} aus dem Friedhof", p=i18n.t(p.name), c_card_name=c.card.name, card_name=card.name))
    return True


def saga_enters(p, opp, card, step, e):
    """715.3a: die Saga kommt mit einer Lore-Marke ins Spiel, Kapitel I loest aus."""
    st = {"card": card, "lore": 0, "exiled": [], "temp": None}
    p.sagas.append(st)
    saga_lore(p, opp, st, step, e)


def saga_after_draw(p, opp, step, e):
    """715.3c: zu Beginn der ersten Main Phase (nach dem Draw Step) eine Lore-Marke auf jede eigene Saga."""
    p.sagas = [st for st in p.sagas if any(x is st["card"] for x in p.perms)]  # zerstoert/zurueck: vergessen
    for st in list(p.sagas):
        saga_lore(p, opp, st, step, e)


def saga_lore(p, opp, st, step, e):
    """Eine Lore-Marke: das Kapitel mit dieser Zahl wirkt; ab dem letzten Kapitel wird die Saga geopfert (715.4)."""
    card = st["card"]
    st["lore"] += 1
    final, chapters = card.saga
    for nums, sub, atoms in chapters:
        if st["lore"] in nums:
            e["events"].append(i18n.t("{p}: {card_name} – Kapitel {x3}", p=i18n.t(p.name), card_name=card.name, x3=st['lore']))
            if sub is not None and ("steal",) in atoms and opp is not None:
                saga_steal(p, opp, sub, step, e)
            elif sub is not None:
                card_effects(p, opp, sub, step, e)
                bury((p, opp) if opp is not None else (p,), e)
            for atom in atoms:
                saga_atom(p, opp, st, atom, step, e)
    if st["lore"] >= final:
        for i, x in enumerate(p.perms):
            if x is card:
                del p.perms[i]
                p.graveyard.append(card)
                _leave(p, card)
                e["events"].append(i18n.t("{p}: {card_name} geopfert (letztes Kapitel)", p=i18n.t(p.name), card_name=card.name))
                break
        p.sagas = [s for s in p.sagas if s is not st]


def _card_types(card):
    return {t for t, flag in (("land", card.is_land), ("creature", card.is_creature), ("artifact", card.is_artifact),
                              ("enchantment", card.is_enchantment), ("planeswalker", card.is_planeswalker),
                              ("instant", card.is_instant), ("sorcery", card.is_instant_sorcery and not card.is_instant))
            if flag}


def edict_permanent(victim):
    """Opfer waehlt fuer "sacrifices a nontoken permanent": ab 6 Laendern ein Land (das am wenigsten fehlt), sonst die
    schwaechste Nicht-Token-Kreatur, sonst das billigste andere Permanent, sonst ein Land."""
    alive = [c for c in victim.creatures if not c.dead and not c.card.is_token]
    others = [x for x in victim.perms if isinstance(x, Card)]
    if len(victim.lands) >= 6 or not (alive or others):
        return ("land", _redundant_land(victim)) if victim.lands else None
    if alive:
        return ("creature", min(alive, key=_value))
    return ("perm", min(others, key=lambda x: (x.mv, x.name)))


def saga_atom(p, opp, st, atom, step, e):
    """Bausteine der Saga-Kapitel (cards._CHAPTER_RES)."""
    kind = atom[0]
    card = st["card"]
    if kind == "clue":
        p.clues += atom[1]
        e["events"].append(i18n.t("{p}: {card_name} – Clue", p=i18n.t(p.name), card_name=card.name))
    elif kind == "draw":
        _draw(p, atom[1])
    elif kind == "discard":
        for _k in range(atom[1]):
            gone = choose_discard(p)
            if gone is not None:
                p.hand.remove(gone)
                p.graveyard.append(gone)
                discarded(p, e, [gone])
    elif kind == "life":
        gain_life(p, atom[1])
    elif kind == "edict" and opp is not None:
        if atom[1] == "creature":
            alive = [c for c in opp.creatures if not c.dead and not c.card.is_token]
            if alive:
                pick = min(alive, key=_value)
                pick.dead = True
                e["events"].append(i18n.t("{p}: {card_name} – {opp} opfert {pick_card_name}", p=i18n.t(p.name), card_name=card.name, opp=i18n.t(opp.name), pick_card_name=pick.card.name))
        else:
            pick = edict_permanent(opp)
            if pick is not None:
                what, obj = pick
                if what == "creature":
                    obj.dead = True
                    name = obj.card.name
                elif what == "land":
                    opp.lands.remove(obj)
                    opp.graveyard.append(obj)
                    name = obj.name
                else:
                    destroy_permanent(opp, obj, e)
                    name = obj.name
                e["events"].append(i18n.t("{p}: {card_name} – {opp} opfert {name}", p=i18n.t(p.name), card_name=card.name, opp=i18n.t(opp.name), name=name))
        bury((opp,), e)
    elif kind == "exile_draw":  # "You may exile a card from your hand": nur ein ueberzaehliges Land
        gone = surplus_land(p)
        if gone is not None:
            p.hand.remove(gone)
            _draw(p)
            e["events"].append(i18n.t("{p}: {card_name} – {gone_name} ins Exil, zieht", p=i18n.t(p.name), card_name=card.name, gone_name=gone.name))
    elif kind == "exile_hand":  # All Good Things: Pflicht, Auswahl wie beim Abwerfen
        gone = choose_discard(p)
        if gone is not None:
            p.hand.remove(gone)
            st["exiled"].append(gone)
            e["events"].append(i18n.t("{p}: {card_name} – {gone_name} ins Exil", p=i18n.t(p.name), card_name=card.name, gone_name=gone.name))
    elif kind == "share_life":
        types = [_card_types(c) for c in st["exiled"]]
        if types and set.intersection(*types):
            gain_life(p, atom[1])
    elif kind == "each_draw":
        for pl in (p, opp):
            if pl is not None:
                _draw(pl, atom[1])
    elif kind == "each_damage":
        if opp is not None:
            deal_noncombat(p, opp, atom[1], e)
        p.life -= atom[1]
    elif kind == "each_lose":
        for pl in (p, opp):
            if pl is not None:
                pl.life -= atom[1]
    elif kind == "sac_token_life":
        tokens = [c for c in p.creatures if not c.dead and c.card.is_token]
        locks = [c for c in tokens if c.card.phase_lock]
        others = [c for c in tokens if not c.card.phase_lock]
        if locks and others and opp is not None and phased_value(opp) > phased_value(p):
            tokens = others  # The City on the Edge of Forever: der Gegner bleibt ausgephast
        elif locks:
            tokens = locks  # unsere Seite ist mehr wert: alles phast wieder ein
        if tokens:
            min(tokens, key=_value).dead = True
            bury((p,), e)
            gain_life(p, atom[1])
    elif kind == "reanimate_colors":
        cands = [c for c in p.graveyard if c.is_creature and set(colors_of_alts(c.alts)) & set(atom[1])]
        if cands:
            pick = max(cands, key=lambda c: (c.mv, c.power, c.name))
            p.graveyard.remove(pick)
            put_back(p, pick, "battlefield", step, e, opp)
    elif kind == "power_life":
        gain_life(p, max((c.power for c in p.creatures if not c.dead), default=0))
    elif kind == "treasure":
        artifact_tokens(p, "treasure", atom[1], step, e)
    elif kind == "gy_to_hand":
        cands = [c for c in p.graveyard if _card_types(c) & set(atom[1])]
        if cands:
            pick = _best_from_gy(p, cands)
            p.graveyard.remove(pick)
            p.hand.append(pick)
            e["events"].append(i18n.t("{p}: {card_name} – {pick_name} aus dem Friedhof auf die Hand", p=i18n.t(p.name), card_name=card.name, pick_name=pick.name))
    elif kind == "temp_exile" and opp is not None:  # The Measure of a Man: bis Kapitel III
        cands = [c for c in opp.creatures if not c.dead and not c.card.is_token and not hexproof(c) and ward_ok(p, c)]
        if cands:
            t = max(cands, key=danger)
            pay_ward(p, t, e)
            opp.creatures.remove(t)
            _leave(opp, t.card)
            check_auras(opp, e)
            st["temp"] = (t.owner or opp, t.base_card or t.card)
            e["events"].append(i18n.t("{p}: {card_name} – {t_card_name} ins Exil", p=i18n.t(p.name), card_name=card.name, t_card_name=t.card.name))
    elif kind == "return_exiled" and st["temp"] is not None:
        owner, back = st["temp"]
        st["temp"] = None
        put_back(owner, back, "battlefield", step, e, p)
    elif kind == "phase_out":  # The City on the Edge of Forever I
        phase_out_all(p, opp, e, card.name)
        make_tokens(p, [(1, atom[1])], step, e, opp, card.name)
    elif kind == "inner_light":  # The Inner Light II
        t = light_target(p, opp, step)
        if t is not None:
            t.light = step
            e["events"].append(i18n.t("{p}: {card_name} – {t_card_name} zieht bei Kampfschaden", p=i18n.t(p.name), card_name=card.name, t_card_name=t.card.name))
    elif kind == "gy_shuffle" and opp is not None:  # Those Old Scientists III
        picks = sorted((c for c in opp.graveyard if _gy_worth(c)[0]), key=lambda c: (c.mv, c.name),
                       reverse=True)[:atom[1]]
        for c in picks:
            opp.graveyard.remove(c)
            opp.library.insert(random.randint(0, len(opp.library)), c)
            e["events"].append(i18n.t("{p}: {card_name} – {c_name} in die Bibliothek von {opp}", p=i18n.t(p.name), card_name=card.name, c_name=c.name, opp=i18n.t(opp.name)))
    elif kind == "naked_turn":  # The Naked Time II
        p.naked_turn = p.now
    elif kind == "sac_land":  # The Naked Time III: ein Land der haeufigsten Farbe (selbst gesetzt)
        if p.lands:
            common = Counter(l.land_colors for l in p.lands)
            land = max(reversed(p.lands), key=lambda l: common[l.land_colors])
            p.lands.remove(land)
            p.graveyard.append(land)
            e["events"].append(i18n.t("{p}: {card_name} – opfert {land_name}", p=i18n.t(p.name), card_name=card.name, land_name=land.name))
    elif kind == "sac_for_tokens":  # erst Clue/Treasure, dann ein Token bzw. eine Kreatur unter 2/2 + 2/2
        small = sorted((c for c in p.creatures if not c.dead and c.power + c.toughness < 4),
                       key=lambda c: (not c.card.is_token, _value(c)))
        if p.clues:
            p.clues -= 1
        elif p.treasures:
            p.treasures -= 1
        elif small:
            small[0].dead = True
            bury((p,), e)
        else:
            return
        make_tokens(p, list(atom[1]), step, e, opp, card.name)


def saga_steal(p, opp, sub, step, e):
    """The Wrath of Khan I: 4 Schaden an der gefaehrlichsten Kreatur, die daran stirbt; sonst an der gefaehrlichsten
    ueberhaupt. Ueberlebt sie, uebernehmen wir sie bis Rundenende, enttappt und mit Haste (Ruecktausch wie Worf in
    end_step_triggers). Vereinfacht: die Uebernahme gilt gleich, nicht erst zu Beginn des Kampfs."""
    target = choose_target(sub.removal, p, opp)
    if target is None:
        cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(p, c)]
        target = max(cands, key=danger) if cands else None
    if target is None:
        return
    cast_removal(sub, p, opp, e, step, target=target)
    bury((p, opp), e)
    if target.dead or not any(target is x for x in opp.creatures):
        return
    opp.creatures.remove(target)
    target.owner = target.owner or opp
    target.ctl, target.gy, target.tapped = p, p.graveyard, False
    target.extra.add("haste")
    p.creatures.append(target)
    p.stolen.append(target)
    e["events"].append(i18n.t("{p}: The Wrath of Khan übernimmt {target_card_name}", p=i18n.t(p.name), target_card_name=target.card.name))


def _board_mv(p):
    return sum(max(c.card.mv, 1) for c in p.creatures if not c.dead) \
        + sum(x.mv for x in p.perms if isinstance(x, Card) and x.is_artifact)


def city_ok(me, opp, card):
    """The City on the Edge of Forever (selbst gesetzt): nur, wenn der Gegner an Kreaturen und Artefakten mindestens 3
    Manawert mehr hat als wir und mindestens eine Kreatur."""
    if not card.saga or not any(a[0] == "phase_out" for _n, _s, atoms in card.saga[1] for a in atoms):
        return True
    return opp is not None and any(not c.dead for c in opp.creatures) and _board_mv(opp) - _board_mv(me) >= 3


def phased_value(p):
    if not p.phased:
        return 0
    return sum(max(c.card.mv, 1) for c in p.phased["creatures"]) + sum(x.mv for x in p.phased["perms"])


def phase_out_all(p, opp, e, source):
    """702.26: alle Artefakte und Kreaturen phasen aus (mit dem, was an ihnen haengt); sie bleiben dieselben Objekte
    und kommen ohne Betreten-Ausloeser zurueck, sobald kein Token "Permanents can't phase in" mehr da ist."""
    for pl in (p, opp):
        if pl is None:
            continue
        gone = [c for c in pl.creatures if not c.dead]
        attached = {id(a) for c in gone for a in list(c.auras) + list(c.gear)}
        perms = [x for x in pl.perms if isinstance(x, Card) and (x.is_artifact or id(x) in attached)]
        ids = {id(x) for x in perms}
        saved = pl.phased or {"creatures": [], "perms": [], "vehicles": [], "stations": [], "explosives": []}
        saved["stations"] += [st for st in pl.stations if id(st.get("live", st["card"])) in ids
                              or any(st["creature"] is c for c in gone)]
        saved["explosives"] += [x for x in pl.explosives if id(x["card"]) in ids]
        saved["creatures"] += gone
        saved["perms"] += perms
        saved["vehicles"] += list(pl.vehicles)
        pl.creatures[:] = [c for c in pl.creatures if c.dead]
        pl.perms[:] = [x for x in pl.perms if id(x) not in ids]
        pl.vehicles[:] = []
        pl.stations[:] = [st for st in pl.stations if not any(st is x for x in saved["stations"])]
        pl.explosives[:] = [x for x in pl.explosives if not any(x is y for y in saved["explosives"])]
        pl.phased = saved
        if gone or perms:
            e["events"].append(i18n.t("{pl}: {source} – {x3} Permanent(s) phasen aus", pl=i18n.t(pl.name), source=source, x3=len(gone) + len(perms)))


def phase_check(players, e):
    """Ohne lebenden Token "Permanents can't phase in" phasen alle ausgephasten Objekte wieder ein (702.26d)."""
    sides = []
    for p in players:
        for pl in (p, p.opponent):
            if pl is not None and not any(pl is x for x in sides):
                sides.append(pl)
    if not any(pl.phased for pl in sides):
        return
    if any(c.card.phase_lock and not c.dead for pl in sides for c in pl.creatures):
        return
    for pl in sides:
        saved, pl.phased = pl.phased, None
        if not saved:
            continue
        pl.creatures.extend(saved["creatures"])
        pl.perms.extend(saved["perms"])
        pl.vehicles.extend(saved["vehicles"])
        pl.stations.extend(saved["stations"])
        pl.explosives.extend(saved["explosives"])
        e["events"].append(i18n.t("{pl}: {x2} Permanent(s) phasen ein", pl=i18n.t(pl.name), x2=len(saved['creatures']) + len(saved['perms'])))


def light_target(p, opp, step):
    """The Inner Light II: die staerkste Kreatur, die angreifen kann und kein ungetappter Gegner blocken kann; sonst
    die staerkste Angreiferin."""
    alive = [c for c in p.creatures if not c.dead]
    pool = [c for c in alive if can_attack(c, step)] or alive
    if not pool:
        return None
    blockers = [b for b in opp.creatures if not b.dead] if opp is not None else []
    return max(pool, key=lambda c: (not any(can_block(b, c) for b in blockers), c.dmg))


def chekov_land(p, lands):
    """Ensign Pavel Chekov: das Land mit den meisten Farben, die uns fehlen, dann eines mit neuem Namen (Strange new
    worlds), dann eines, das ungetappt kommt."""
    have = {col for land in p.lands for col in land.land_colors}
    names = {land.name for land in p.lands}
    return max(lands, key=lambda c: (len(set(c.land_colors) - have), c.name not in names, not enters_tapped(c, p.lands),
                                     c.name))


def sisko_dig(me, opp, step, e):
    """Captain Benjamin Sisko (selbst gesetzt): vor dem Angriff mit freiem Mana aller fuenf Farben, ab zwei Officers;
    von den obersten fuenf alle sinnvollen Zauber mit Manawert hoechstens Officers gratis wirken, teuerste zuerst. Der
    Rest bleibt im Exil."""
    for c in list(me.creatures):
        if not c.card.sisko_dig or c.dead or not tap_ready(me, c) or not me.library:
            continue
        officers = sum(1 for x in me.creatures if not x.dead and "officer" in (t.lower() for t in x.card.creature_types))
        if officers < 2 or not _pay_open(me, c.card.sisko_dig, treasure=False):
            continue
        c.tapped = True
        top, me.library[:5] = me.library[:5], []
        e["events"].append(i18n.t("{me}: {c_card_name} – exiliert {x3}", me=i18n.t(me.name), c_card_name=c.card.name, x3=', '.join(x.name for x in top)))
        casts = [x for x in top if not x.is_land and x.mv <= officers and legend_ok(me, x)
                 and (not x.removal or x.removal[4] == "etb" or opp is None or has_target(x, me, opp))]
        for x in sorted(casts, key=lambda x: (-x.mv, x.name)):
            e["events"].append(i18n.t("{me}: {c_card_name} – wirkt {x_name} gratis", me=i18n.t(me.name), c_card_name=c.card.name, x_name=x.name))
            _resolve(me, opp, x, step, e)


def _gear_value(g):
    return g.equip[1] + g.equip[2] + 2 * len(g.equip_kw) + g.equip_attack_life


def gwyndala_copy(me, step, e):
    """Gwyndala (selbst gesetzt): vor dem Angriff mit freiem Mana, wenn ein angelegter Equipment-Token als Kopie der
    besten anderen eigenen Ausruestung mehr bringt; bis Rundenende (gwyndala_revert)."""
    src = next((c for c in me.creatures if c.card.gwyndala_copy and not c.dead), None)
    if src is None:
        return
    tokens = [g for g in me.perms if isinstance(g, Card) and g.equip and g.is_token]
    hosted = [g for g in tokens if any(any(g is x for x in c.gear) and not c.dead and can_attack(c, step)
                                       for c in me.creatures)]
    others = [g for g in me.perms if isinstance(g, Card) and g.equip and not any(g is t for t in tokens)]
    if not hosted or not others:
        return
    best = max(others, key=lambda g: (_gear_value(g), g.name))
    if _gear_value(best) <= max(_gear_value(g) for g in hosted):
        return
    if not _pay_open(me, src.card.gwyndala_copy, treasure=False):
        return
    for g in tokens:
        new = best._replace(is_token=True)
        _swap_gear(me, g, new)
        me.gwyn_revert.append((new, g))
    e["events"].append(i18n.t("{me}: {src_card_name} – Equipment-Token werden {best_name}", me=i18n.t(me.name), src_card_name=src.card.name, best_name=best.name))


def _swap_gear(p, old, new):
    for i, x in enumerate(p.perms):
        if x is old:
            p.perms[i] = new
    for c in p.creatures:
        c.gear[:] = [new if x is old else x for x in c.gear]


def gwyndala_revert(p):
    for new, old in p.gwyn_revert:
        _swap_gear(p, new, old)
    p.gwyn_revert = []


def _echo_rank(c):
    """Lwaxana Troi: wie viele modellierte Angriffs- und Kampfschaden-Ausloeser die Kreatur hat."""
    card = c.card
    return sum(bool(x) for x in (card.combat_draw, card.attack_loot, card.attack_drain, card.attack_exile_gy,
                                 card.discover, card.attack_life))


def lwaxana_holds(p, lw):
    """Lwaxana bleibt getappt, solange ihr Ziel bei uns lebt; sonst endet die Verbindung und sie enttappt."""
    for link in list(p.lwax):
        if link[0] is lw:
            t = link[1]
            if not t.dead and any(t is x for x in p.creatures):
                return True
            t.echo = False
            p.lwax.remove(link)
    return False


def attack_repeat(p):
    """SDS Isshin: wie oft Angriffs-Ausloeser eigener Permanents ausloesen (je Isshin einmal mehr)."""
    return 1 + sum(1 for c in p.creatures if c.card.attack_double and not c.dead)


def echo_times(p, c):
    """Wie oft die Angriffs- und Kampfschaden-Ausloeser von c ausloesen (Lwaxana Troi getappt: zweimal)."""
    if not c.echo:
        return 1
    live = any(t is c and lw.tapped and not lw.dead and any(lw is x for x in p.creatures) for lw, t in p.lwax)
    return 2 if live else 1


def lwaxana_echo(me, step, e):
    """Lwaxana Troi (selbst gesetzt): vor dem Angriff mit freiem Mana auf die eigene Kreatur mit den meisten
    modellierten Angriffs- und Kampfschaden-Ausloesern (verdoppelt werden nur diese); ohne solche Kreatur nicht."""
    for lw in list(me.creatures):
        if not lw.card.lwaxana_echo or lw.dead or not tap_ready(me, lw):
            continue
        cands = [c for c in me.creatures if c is not lw and not c.dead and not c.echo and _echo_rank(c)]
        if not cands:
            continue
        t = max(cands, key=lambda c: (_echo_rank(c), can_attack(c, step), danger(c)))
        if not _pay_open(me, lw.card.lwaxana_echo, treasure=False):
            continue
        lw.tapped = True
        t.echo = True
        me.lwax.append((lw, t))
        e["events"].append(i18n.t("{me}: {lw_card_name} – Auslöser von {t_card_name} doppelt", me=i18n.t(me.name), lw_card_name=lw.card.name, t_card_name=t.card.name))


def use_clues(p, e):
    """Clue-Token ({2}, opfern: ziehen) am Ende des gegnerischen Zugs mit offenem Mana, das sonst ungenutzt bliebe."""
    while p.clues and _pay_open(p, ((2, ()),), treasure=False):
        p.clues -= 1
        _draw(p)
        e["events"].append(i18n.t("{p}: Clue – zieht", p=i18n.t(p.name)))


def land_tapped(p, tapped):
    """Kommt das Land getappt ins Spiel? Warp Speed: "Lands you control enter untapped"."""
    return tapped and not any(isinstance(x, Card) and snw_atom(x, "lands_untapped") for x in p.perms)


def reduce_costs(costs, n):
    """Kosten (Zahlungswege) um n generisches Mana gesenkt."""
    return tuple(sorted({(max(0, g - n), cols) for g, cols in costs}))


def mill_pick(p, milled):
    """Bleibende Karte aus den gemillten: die teuerste, die man bald wirken kann (Manawert <= Laender + 1), sonst die
    teuerste; ein Land nur, wenn keine andere da ist und die Hand keins hat."""
    perms = [c for c in milled if not c.is_instant_sorcery and not c.is_land]
    if perms:
        return max(perms, key=lambda c: (c.mv <= len(p.lands) + 1, c.mv, c.name))
    lands = [c for c in milled if c.is_land]
    return lands[0] if lands and not any(h.is_land for h in p.hand) else None


def prepare_by(p, kind, e=None, only=None, skip=None):
    """SOS Paket B: eigene Kreaturen mit diesem Ausloeser (Card.prepare_on) werden prepared; only: nur diese Kreatur,
    skip: diese nicht (die gerade gewirkte Kreatur selbst)."""
    for c in p.creatures:
        if c.dead or c.prepared or not c.card.prepared or kind not in c.card.prepare_on:
            continue
        if (only is not None and c is not only) or c is skip:
            continue
        c.prepared = True
        if e is not None:
            e["events"].append(i18n.t("{p}: {c_card_name} wird prepared", p=i18n.t(p.name), c_card_name=c.card.name))


def sos_upkeep(p, e):
    """Upkeep (nach dem Surveil der Upkeep-Ausloeser): Grave Researcher wird mit 3+ Kreaturenkarten im Friedhof
    prepared."""
    if sum(1 for c in p.graveyard if c.is_creature) >= 3:
        prepare_by(p, "upkeep_gy3", e)


def sos_main1(me, opp, step, e):
    """Beginn der ersten Main Phase: Scathing Shadelock wird prepared; Lluwen exiliert (als Hexerei) die schwaechste
    Kreaturenkarte aus dem Friedhof, wenn sie nicht prepared ist."""
    prepare_by(me, "main1", e)
    for lesson in list(getattr(me, "sos_paradigm", [])):  # Paradigm: Kopie kostenlos, wenn sie etwas bringt
        if paradigm_useful(me, opp, lesson):
            e["events"].append(i18n.t("{me}: Kopie von {card_name}", me=i18n.t(me.name), card_name=lesson.name))
            on_cast(me, lesson, step, e)
            for _k in range(take_copies(me, lesson)):
                _resolve_copy(me, opp, lesson, step, e, None)
            _resolve_copy(me, opp, lesson, step, e, None)
    once = getattr(me, "sos_once", {})
    if once.get("zaffai") != step and any(c.card.zaffai and not c.dead for c in me.creatures):
        cands = [h for h in me.hand if h.is_instant_sorcery and copy_worth(h) and reanimate_ok(me, h)
                 and (not h.removal or has_target(h, me, opp))]
        if cands:  # Zaffai: einmal je eigenem Zug der teuerste lohnende Instant/Sorcery gratis
            pick = max(cands, key=lambda h: (h.mv, h.name))
            once["zaffai"] = step
            me.sos_once = once
            me.hand.remove(pick)
            e["events"].append(i18n.t("{me}: {card_name} vor dem Angriff", me=i18n.t(me.name), card_name=pick.name))
            _resolve(me, opp, pick, step, e)
    for x in [x for x in me.perms if isinstance(x, Card) and x.mill_play_ability]:  # Ark of Hunger: einmal je Zug
        p_once = getattr(me, "sos_once", {})
        if p_once.get(x.name) != step:
            p_once[x.name] = step
            me.sos_once = p_once
            mill_to_play(me, 1, step, e, x.name)
    for c in [c for c in me.creatures if "gy_creature" in c.card.prepare_on and not c.prepared and not c.dead]:
        cands = [g for g in me.graveyard if g.is_creature]
        if not cands:
            break
        pick = min(cands, key=lambda g: (g.mv, g.power, g.name))
        me.graveyard.remove(pick)
        e["events"].append(i18n.t("{me}: {card_name} exiliert {pick_name} aus dem Friedhof", me=i18n.t(me.name), card_name=c.card.name, pick_name=pick.name))
        prepare_by(me, "gy_creature", e, only=c)


def sos_main2(me, e):
    """Beginn der zweiten Main Phase: Scheming Silvertongue mit 2+ Leben in diesem Zug."""
    if me.gained >= 2:
        prepare_by(me, "main2_life2", e)
    sos_flashback_tap3(me, me.opponent, me.now, e)
    opp = me.opponent
    rousers = [c for c in me.creatures if c.card.rubble_ping and tap_ready(me, c)][:len(me.graveyard)]
    if opp is not None and rousers and opp.life <= len(rousers):  # Rubble Rouser im eigenen Zug nur fuer Lethal
        for c in rousers:
            c.tapped = True
            me.graveyard.remove(min(me.graveyard, key=lambda g: (not g.is_land, g.mv, g.name)))
            deal_noncombat(me, opp, 1, e)
    drawn = me.drawn - me.drawn_mark
    for card in [c for c in me.hand if c.fractal_drawn]:  # Fractal Anomaly: nach den gezogenen Karten des Zugs
        if drawn >= 1 and card in me.hand and _cast_from_open(me, card):
            e["events"].append(i18n.t("{me}: {card_name} vor dem Angriff", me=i18n.t(me.name), card_name=card.name))
            _resolve(me, me.opponent, card, me.now, e)


def sos_attack_prepare(me, a, e):
    """Angriffs-Ausloeser fuer Prepared: Encouraging Aviator immer, Emeritus of Abundance mit 8+ Laendern, Emeritus of
    Ideation exiliert acht Karten (Laender und billige zuerst), wenn sie nicht prepared ist."""
    kinds = a.card.prepare_on
    if "attack" in kinds:
        prepare_by(me, "attack", e, only=a)
    if "attack_lands8" in kinds and len(me.lands) >= 8:
        prepare_by(me, "attack_lands8", e, only=a)
    if "attack_exile8" in kinds and not a.prepared and len(me.graveyard) >= 8:
        for g in sorted(me.graveyard, key=lambda g: (not g.is_land, g.mv, g.name))[:8]:
            me.graveyard.remove(g)
        prepare_by(me, "attack_exile8", e, only=a)


def sos_end_step(dfn, act, step, e):
    """Ende des gegnerischen Zugs: Harmonized Trio tappt sich und zwei andere Kreaturen (sie enttappen in unserem
    Zug), dann Instant-Kopien ohne Removal (Brainstorm, Ancestral Recall, Bind to Life) mit offenem Mana."""
    for trio in [c for c in dfn.creatures if "tap3" in c.card.prepare_on and not c.prepared]:
        helpers = [c for c in dfn.creatures if c is not trio and not c.dead and not c.tapped]
        if not tap_ready(dfn, trio) or len(helpers) < 2:
            continue
        for c in [trio] + sorted(helpers, key=lambda c: (c.power, c.card.name))[:2]:
            c.tapped = True
        prepare_by(dfn, "tap3", e, only=trio)
    sos_fractal_end(dfn, step, e)
    for page in [c for c in dfn.creatures if c.card.grandeur and not c.dead]:  # Page, Loose Leaf: Grandeur
        twin = next((h for h in dfn.hand if h.name == page.card.name), None)
        if twin is None:
            continue
        dfn.hand.remove(twin)
        dfn.graveyard.append(twin)
        discarded(dfn, e, [twin])
        seen = []
        while dfn.library:
            top = dfn.library.pop(0)
            if top.is_instant_sorcery:
                dfn.hand.append(top)
                break
            seen.append(top)
        random.shuffle(seen)
        dfn.library.extend(seen)
        e["events"].append(i18n.t("{me}: {card_name} – Grandeur", me=i18n.t(dfn.name), card_name=page.card.name))
    for card in [c for c in dfn.hand if c.hand_dig]:  # Visionary's Dance: weit weg vom Wirken
        if card in dfn.hand and len(dfn.lands) < card.mv - 2 and _pay_open(dfn, card.hand_dig):
            dfn.hand.remove(card)
            dfn.graveyard.append(card)
            discarded(dfn, e, [card])
            top, dfn.library[:2] = dfn.library[:2], []
            pick = dig_pick(dfn, top)
            if pick is not None:
                top.remove(pick)
                dfn.hand.append(pick)
            dfn.graveyard.extend(top)
            e["events"].append(i18n.t("{me}: {card_name} (aus der Hand) – oberste zwei Karten", me=i18n.t(dfn.name), card_name=card.name))
    for x in [x for x in dfn.perms if isinstance(x, Card)]:
        if x.hand7_draw and len(dfn.hand) >= 7:  # Resonating Lute
            _draw(dfn)
            e["events"].append(i18n.t("{me}: {c_card_name} zieht {n}", me=i18n.t(dfn.name), c_card_name=x.name, n=1))
        if x.diary:  # Diary of Dreams: {5} minus Seitenmarken
            cost = max(0, 5 - getattr(dfn, "sos_pages", {}).get(x.name, 0))
            if _pay_open(dfn, ((cost, ()),)):
                _draw(dfn)
                e["events"].append(i18n.t("{me}: {c_card_name} zieht {n}", me=i18n.t(dfn.name), c_card_name=x.name, n=1))
    for c in [c for c in dfn.creatures if c.card.fractal_ability and tap_ready(dfn, c)]:  # Emil, Berta
        cost, kind = c.card.fractal_ability
        if kind == "snw":
            x = snw_x(dfn)
            if x < 1 or not _pay_open(dfn, cost):
                continue
        else:  # {X}: alles offene Mana
            x = len(dfn.open)
            if x < 1:
                continue
            dfn.open = []
        c.tapped = True
        fractal_token(dfn, x, step, e, c.card.name)
    for c in [c for c in dfn.creatures if c.card.rubble_ping and dfn.graveyard and tap_ready(dfn, c)]:
        c.tapped = True  # Rubble Rouser: enttappt in unserem Zug; das Mana verfaellt
        pick = min(dfn.graveyard, key=lambda g: (not g.is_land, g.mv, g.name))
        dfn.graveyard.remove(pick)
        deal_noncombat(dfn, act, 1, e)
        e["events"].append(i18n.t("{me}: {c_card_name} exiliert {pick_name} aus dem Friedhof", me=i18n.t(dfn.name), c_card_name=c.card.name, pick_name=pick.name))
    for card in sorted(copies(dfn), key=lambda c: -c.mv):
        if not card.is_instant or card.removal or _trick_atoms(card) or card.choices or card.counter or card.grant_kw:
            continue
        if card in copies(dfn) and _pay_open(dfn, _alts(dfn, card)):
            e["events"].append(i18n.t("{dfn}: {card_name} am Ende des Zugs", dfn=i18n.t(dfn.name), card_name=card.name))
            _resolve(dfn, act, card, step, e)


def sos_pre_attack_grants(me, opp, step, e):
    """Vor dem Angriff: Instants, die nur ein Schluesselwort verleihen (Jump, auch als Prepared-Kopie), fuer den
    staerksten Angreifer, den sonst ein Blocker aufhalten wuerde und der mit dem Schluesselwort frei ist."""
    if opp is None:
        return
    cards = [c for c in me.hand if c.is_instant] + [c for c in copies(me) if c.is_instant]
    for card in cards:
        if not card.grant_kw or card.modes or card.removal:
            continue
        ready = [a for a in me.creatures if not a.dead and can_attack(a, step)
                 and not all(a.has(k) for k in card.grant_kw)]
        fits = []
        for a in ready:
            if stopping_blocker(me, opp, [a]) is None:
                continue
            added = set(card.grant_kw) - a.extra
            a.extra |= added
            free = stopping_blocker(me, opp, [a]) is None
            a.extra -= added
            if free:
                fits.append(a)
        if not fits or not _pay_open(me, _alts(me, card)):
            continue
        pick = max(fits, key=lambda a: (a.power, a.card.name))
        if card.is_copy:
            src = next((c for c in me.creatures if c.prepared and c.card.prepared[1] == card), None)
            if src is not None:
                src.prepared = False
        else:
            me.hand.remove(card)
            me.graveyard.append(card)
        on_cast(me, card, step, e)
        pick.extra |= set(card.grant_kw)
        e["events"].append(i18n.t("{me}: {card_name} – {target_name} bekommt {kw}", me=i18n.t(me.name), card_name=card.name, target_name=pick.card.name, kw=", ".join(card.grant_kw)))


def rejoinder_untap(me, opp, card, step, e):
    """Rejoinder: eine getappte eigene Mana-Kreatur enttappen, wenn ihr Mana zusammen mit dem uebrigen Mana eine
    weitere Handkarte bezahlt, die sonst nicht bezahlbar ist; diese Karte wird gleich gewirkt."""
    for dork in [c for c in me.creatures if c.tapped and not c.dead and c.card.mana_src]:
        cands = [h for h in me.hand if not h.is_land and not h.is_instant and h.alts and legend_ok(me, h)
                 and pay(me.open, _alts(me, h)) is None and pay(me.open + list(dork.card.mana_src), _alts(me, h))
                 is not None]
        if not cands:
            continue
        pick = max(cands, key=lambda h: (h.mv, h.name))
        e["events"].append(i18n.t("{me}: {card_name} – {target_name} enttappt", me=i18n.t(me.name), card_name=card.name, target_name=dork.card.name))
        me.open = me.open + list(dork.card.mana_src)  # enttappt und gleich wieder fuer Mana getappt
        if _cast_from_open(me, pick):
            _resolve(me, opp, pick, step, e)
        return True
    return False


def sos_tap_instants(me, opp, step, e):
    """SOS Rapier Wit vor dem eigenen Angriff: nur, wenn ein Blocker einen unserer Angreifer aufhalten wuerde (dann
    mit Stun-Marke); sonst bleibt er fuer das Ende des gegnerischen Zugs auf der Hand (tappt dann einen Blocker fuer
    unseren naechsten Zug)."""
    if opp is None:
        return
    for card in sorted([c for c in me.hand if c.is_instant and c.tap_spell and not c.removal], key=lambda c: c.mv):
        attackers = [c for c in me.creatures if not c.dead and can_attack(c, step)]
        if card not in me.hand or stopping_blocker(me, opp, attackers) is None or not _cast_from_open(me, card):
            continue
        e["events"].append(i18n.t("{me}: {card_name} vor dem Angriff", me=i18n.t(me.name), card_name=card.name))
        _resolve(me, opp, card, step, e)


INKLING = token_card("Inkling", creature=True, power=1, toughness=1, artifact=False, kw=("flying",),
                     types=("inkling",))


def sos_truce(me, opp, card, step, e):
    """Emeritus of Truce: das Inkling-Token bekommt der Gegner, wenn er dadurch mehr Kreaturen hat als wir und eine
    Kreatur hat, die Swords to Plowshares lohnt (staerker als das Token); sonst wir. Danach: hat ein Gegner mehr
    Kreaturen, wird sie prepared."""
    src = next((c for c in reversed(me.creatures) if c.card is card and not c.dead), None)
    mine = sum(1 for c in me.creatures if not c.dead)
    theirs = [c for c in opp.creatures if not c.dead]
    worth = any(c.power + c.toughness > 2 and not hexproof(c) for c in theirs)
    target = opp if worth and len(theirs) + 1 > mine else me
    make_tokens(target, [(1, INKLING)], step, e, me if target is opp else opp, card.name)
    if src is not None and sum(1 for c in opp.creatures if not c.dead) > sum(1 for c in me.creatures if not c.dead):
        prepare_by(me, "etb_inkling", e, only=src)


def sos_reanimate_cands(me, opp):
    """Reanimate: Kreaturenkarten aus beiden Friedhoefen, die uns nicht toeten (Manawert < Leben)."""
    return [(g, p) for p in (me, opp) if p is not None for g in p.graveyard if g.is_creature and g.mv < me.life]


def sos_reanimate(me, opp, card, step, e):
    cands = sos_reanimate_cands(me, opp)
    if not cands:
        return
    pick, owner = max(cands, key=lambda gp: (gp[0].mv, gp[0].power, gp[0].name))
    owner.graveyard.remove(pick)
    c = Creature(pick, step)
    c.owner = owner if owner is not me else None
    me.creatures.append(c)
    creature_enters(me, c, step, e, opp, cast=False)
    me.life -= pick.mv
    e["events"].append(i18n.t("{me}: {card_name} holt {pick_name} (verliert {n} Leben)", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name, n=pick.mv))


def sos_debuff(me, opp, card, n, e):
    """-N/-N bis Rundenende auf die gefaehrlichste gegnerische Kreatur, die daran stirbt, sonst die gefaehrlichste
    (kein Hexproof, Ward nur, wenn wir zahlen koennen)."""
    cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(me, c)]
    if not cands:
        return
    dies = [c for c in cands if c.toughness - c.damage <= n]
    target = max(dies or cands, key=danger)
    if not pay_ward(me, target, e):
        return
    target.pump -= n
    target.tpump -= n
    e["events"].append(i18n.t("{me}: {card_name} – {target_name} -{n}/-{n}", me=i18n.t(me.name), card_name=card.name, target_name=target.card.name, n=n))
    bury((me, opp), e)


def converge_colors(p, card):
    """SOS Converge: Farben des ausgegebenen Manas - so viele verschiedene Farben, wie die eigenen Laender
    erzeugen koennen, hoechstens der Manawert (je Farbe mindestens ein Mana)."""
    colors = {c for land in p.lands for c in land.land_colors if c in "WUBRG"}
    return min(len(colors), card.mv)


def instsorc_reduction(p, card):
    """SOS: Mana nur fuer Instants und Sorceries (Hydro-Channeler, Tablet of Discovery, Abstract Paintmage, Resonating
    Lute) wirkt wie eine Kostensenkung um so viel generisches Mana."""
    if p is None or not card.is_instant_sorcery:
        return 0
    cards = [c.card for c in p.creatures if not c.dead] + [x for x in p.perms if isinstance(x, Card)]
    return sum(len(p.lands) if c.instsorc_mana == "lands" else c.instsorc_mana for c in cards if c.instsorc_mana)


FRACTAL = token_card("Fractal", creature=True, power=0, toughness=0, artifact=False, types=("fractal",))


def fractal_token(p, n, step, e, source):
    """SOS: ein 0/0-Fractal-Token mit n +1/+1-Marken (ohne Marken stirbt es sofort, 704.5f)."""
    before = len(p.creatures)
    make_tokens(p, [(1, FRACTAL)], step, e, p.opponent, source)
    for c in p.creatures[before:]:
        c.bonus += n
    return p.creatures[before:]


def add_counters(p, c, n, step, e):
    """SOS: n +1/+1-Marken auf c; merkt sich den Schritt (Fractal Tender) und loest "Whenever one or more +1/+1
    counters are put on ..." aus (Pensive Professor zieht, Berta gibt ein Mana jeder Farbe)."""
    if n <= 0 or c.dead:
        return
    c.bonus += n
    c.once["counter_step"] = step
    if c.card.counter_draw:
        _draw(p, c.card.counter_draw)
    if c.card.counter_mana:
        p.open.append(ANY_COLOR)


def sos_on_cast(p, card, step, e):
    """SOS Paket E beim Wirken: Increment (ausgegebenes Mana, bei {X} mit X, groesser als Power oder Toughness: Marke;
    nicht die gerade gewirkte Kreatur selbst) und Matterbending Mage (Zauber mit {X}: unblockbar)."""
    spent = None
    if card.is_instant_sorcery:  # Potioner's Trove, Sanar: "if you've cast an instant or sorcery spell this turn"
        p.instsorc_step = step
        for x in [x for x in p.perms if isinstance(x, Card) and x.diary]:  # Diary of Dreams: Seitenmarke
            p.sos_pages = getattr(p, "sos_pages", {})
            p.sos_pages[x.name] = p.sos_pages.get(x.name, 0) + 1
    if card.is_creature and any(c.card.converge_creature_counters and not c.dead for c in p.creatures):
        fresh = next((c for c in reversed(p.creatures) if c.card is card and c.entered == step), None)
        if fresh is not None:  # Wildgrowth Archaic: je Farbe eine zusaetzliche Marke
            n = sum(1 for c in p.creatures if c.card.converge_creature_counters and not c.dead and c is not fresh)
            fresh.bonus += n * converge_colors(p, card)
    for c in [c for c in p.creatures if not c.dead and not (c.card is card and c.entered == step)]:
        if c.card.increment:
            if spent is None:
                spent = mana_spent(p, card) + (2 if card.fractal_gift else 1) * (p.next_x if card.x_cost else 0)
            if spent > min(c.power, c.toughness):
                add_counters(p, c, 1, step, e)
        if c.card.x_cast_unblockable and card.x_cost:
            c.extra.add("unblockable")
        if c.card.x_dig and card.x_cost and p.next_x > 0:  # Geometer's Arthropod: oberste X, eine auf die Hand
            top, p.library[:p.next_x] = p.library[:p.next_x], []
            pick = dig_pick(p, top)
            if pick is not None:
                top.remove(pick)
                p.hand.append(pick)
            random.shuffle(top)
            p.library.extend(top)


def put_onto_battlefield(p, card, step, e, opp=None, tapped=False):
    """SOS: eine Karte (schon aus Hand oder Bibliothek genommen) direkt aufs Feld, ohne sie zu wirken."""
    if card.is_land:
        p.lands.append(card)
        if opp is not None:
            on_land(p, opp, card, step, e, with_mana=False)
    elif card.is_creature:
        c = Creature(card, step)
        c.tapped = tapped
        p.creatures.append(c)
        creature_enters(p, c, step, e, opp, cast=False)
    else:
        p.perms.append(card)
        permanent_enters(p, opp, card, step, e)
    e["events"].append(i18n.t("{me}: {card_name} – {target_name} ins Spiel", me=i18n.t(p.name), card_name=card.name, target_name=card.name))


def mill_to_play(p, n, step, e, source):
    """SOS Tablet of Discovery, Ark of Hunger: n oberste Karten, in diesem Zug spielbar (wie Impulse)."""
    for _k in range(n):
        if p.library:
            top = p.library.pop(0)
            p.impulse.append((top, p.own_turns))
            e["events"].append(i18n.t("{me}: {card_name} – {top_name} ins Exil (spielbar)", me=i18n.t(p.name), card_name=source, top_name=top.name))


def sos_after_draw(me, opp, card, step, e):
    """Nach dem Ziehen (SOS Paket G): Embrace the Paradox legt ein Land aus der Hand getappt; Mind into Matter zieht X
    und legt das teuerste Permanent bis Manawert X getappt; Mathemagics zieht 2^X."""
    if card.mind_matter:
        x, me.next_x = me.next_x, 0
        _draw(me, x)
        perms = [h for h in me.hand if not h.is_land and not h.is_instant_sorcery and h.mv <= x]
        if perms:
            pick = max(perms, key=lambda h: (h.mv, h.name))
            me.hand.remove(pick)
            put_onto_battlefield(me, pick, step, e, opp, tapped=True)
    if card.mathemagics:
        x, me.next_x = me.next_x, 0
        _draw(me, 2 ** x)
    if card.land_from_hand:
        lands = [h for h in me.hand if h.is_land]
        if lands:
            pick = lands[0]
            me.hand.remove(pick)
            put_onto_battlefield(me, pick, step, e, opp, tapped=True)


def sos_flow(me, opp, card, step, e):
    """SOS Paket G beim Aufloesen bzw. Betreten: Zimone's Experiment, Planar Engineering, Mill zum Spielen, Bind to
    Life, Mind Roots."""
    if card.zimone:  # oberste 5: bis zu zwei, Laender zuerst solange welche fehlen, dann Kreaturen
        top, me.library[:5] = me.library[:5], []
        need_land = len(me.lands) + sum(1 for h in me.hand if h.is_land) < 6
        cands = sorted([c for c in top if c.is_land or c.is_creature],
                       key=lambda c: (not (c.is_land and need_land), -c.mv, c.name))[:2]
        for pick in cands:
            top.remove(pick)
            if pick.is_land:
                put_onto_battlefield(me, pick, step, e, opp, tapped=True)
            else:
                me.hand.append(pick)
        random.shuffle(top)
        me.library.extend(top)
    if card.planar:  # zwei Laender opfern (die entbehrlichsten), vier Basic Lands getappt
        for _k in range(2):
            if me.lands:
                _lose_land(me, _redundant_land(me))
        for _k in range(4):
            fetch_land_tapped(me, opp, card, step, e)
    if card.mill_play:
        mill_to_play(me, card.mill_play, step, e, card.name)
    if card.bind_life:  # sieben millen, die teuerste Kreatur davon aufs Feld
        milled, me.library[:7] = me.library[:7], []
        me.graveyard.extend(milled)
        creatures = [c for c in milled if c.is_creature]
        if creatures:
            pick = max(creatures, key=lambda c: (c.mv, c.power, c.name))
            me.graveyard.remove(pick)
            put_onto_battlefield(me, pick, step, e, opp)
    if card.mind_roots and opp is not None:  # der Gegner wirft zwei ab, ein Land davon zu uns (getappt)
        before = len(opp.graveyard)
        discard(opp, 2, e)
        lands = [c for c in list(opp.graveyard)[before:] if c.is_land]
        if lands:
            opp.graveyard.remove(lands[0])
            put_onto_battlefield(me, lands[0], step, e, opp, tapped=True)


def affinity_reduction(p, card):
    """SOS Witherbloom: eigene Instants/Sorceries kosten {1} weniger je eigener Kreatur."""
    if p is None or not card.is_instant_sorcery or not any(c.card.affinity_grant and not c.dead for c in p.creatures):
        return 0
    return sum(1 for c in p.creatures if not c.dead)


def pox_ok(me, opp):
    """Pox Plague nur, wenn der Gegner mindestens zwei Kreaturen mehr hat als wir."""
    if opp is None:
        return False
    return sum(1 for c in opp.creatures if not c.dead) >= sum(1 for c in me.creatures if not c.dead) + 2


def fix_x(me):
    """Fix What's Broken: das X mit den meisten zurueckgeholten Artefakten/Kreaturen (Manawert + Power), X Leben
    zahlen und mindestens 6 Leben behalten; nur, wenn es mindestens 4 wert ist."""
    best = None
    for x in range(0, me.life - 5):
        cards = [g for g in me.graveyard if (g.is_creature or g.is_artifact) and g.mv == x]
        value = sum(g.mv + g.power for g in cards)
        if value >= 4 and (best is None or value > best[0]):
            best = (value, x)
    return best[1] if best else None


def reckoning_ok(me, opp):
    return bool([c for c in (opp.creatures if opp is not None else ()) if not c.dead]
                or gy_candidates(me, "nonland_permanent"))


def cascade(p, opp, mv, step, e, source):
    """SOS Cascade: oberste Karten exilieren bis zu einer Nichtland-Karte mit kleinerem Manawert, sie kostenlos wirken,
    den Rest zufaellig unter die Bibliothek; keine Kaskade aus einer Kaskade."""
    if getattr(p, "sos_cascading", False):
        return
    seen, hit = [], None
    while p.library:
        top = p.library.pop(0)
        if not top.is_land and top.mv < mv:
            hit = top
            break
        seen.append(top)
    random.shuffle(seen)
    p.library.extend(seen)
    if hit is None:
        return
    e["events"].append(i18n.t("{me}: {card_name} – {top_name} ins Exil (spielbar)", me=i18n.t(p.name), card_name=source, top_name=hit.name))
    if hit.removal and hit.is_instant_sorcery and not has_target(hit, p, opp) or not legend_ok(p, hit):
        p.library.append(hit)
        return
    p.sos_cascading = True
    try:
        _resolve(p, opp, hit, step, e)
    finally:
        p.sos_cascading = False


def sos_fractalize(p, pairs, opp, e, step, attacking):
    """Fractalize als Kampftrick: eine gegnerische Kreatur im Kampf wird mit X = 0 zu einer 1/1, oder eine eigene mit
    allem freien Mana zu einer (X+1)/(X+1) - je nachdem, was den Kampf mehr verbessert."""
    card = next((h for h in p.hand if h.fractalize), None)
    if card is None or not _payable(p, _alts(p, card)):
        return
    own = [a for a, _bs in pairs] if attacking else [b for _a, bs in pairs for b in bs]
    theirs = [b for _a, bs in pairs for b in bs] if attacking else [a for a, _bs in pairs]
    x_max = max(0, free_units(p) - 1)
    base = _score(pairs, attacking, opp.life)
    best = None
    options = [(t, 0) for t in theirs if not t.dead and not hexproof(t)] + [(t, x_max) for t in own if not t.dead]
    for target, x in options:
        dp, dt = x + 1 - target.power, x + 1 - target.toughness
        target.pump, target.tpump = target.pump + dp, target.tpump + dt
        gain = _score(pairs, attacking, opp.life) - base
        target.pump, target.tpump = target.pump - dp, target.tpump - dt
        if gain > 0 and (best is None or gain > best[0]):
            best = (gain, target, x, dp, dt)
    if best is None:
        return
    _gain, target, x, dp, dt = best
    if not _cast_from_open(p, card):
        return
    for _k in range(min(x, len(p.open))):
        p.open.pop()
    target.pump += dp
    target.tpump += dt
    p.graveyard.append(card)
    on_cast(p, card, step, e)
    e["events"].append(i18n.t("{p}: Kampftrick {card_name} auf {x3}", p=i18n.t(p.name), card_name=card.name, x3=target.card.name))


def paradigm_useful(me, opp, card):
    """Lohnt die Paradigm-Kopie gerade (Ziel im Friedhof, eigene Kreatur, genug Leben, Bibliothek)?"""
    if card.reanimate and not reanimate_ok(me, card):
        return False
    if (card.token_copy_creature or any(a[0] == "counter_all" for m in card.modes for a in m)) \
            and not any(not c.dead for c in me.creatures):
        return False
    if card.life_loss and me.life <= card.life_loss + 4:
        return False
    return not card.capstone or len(me.library) >= 4


def sos_rare_effects(me, opp, card, step, e):
    """SOS Paket J beim Aufloesen: Paradigm (ins Exil, ab jetzt in jeder ersten Main Phase), Improvisation Capstone,
    Fix What's Broken, Moment of Reckoning, Pox Plague."""
    if card.paradigm and card in me.graveyard and card not in getattr(me, "sos_paradigm", []):
        list.remove(me.graveyard, card)  # vom Stapel ins Exil, kein Verlassen des Friedhofs
        me.sos_paradigm = getattr(me, "sos_paradigm", []) + [card]
    if card.capstone:  # bis Manawert 4 exilieren, die Zauber davon kostenlos
        exiled, total = [], 0
        while me.library and total < 4:
            top = me.library.pop(0)
            exiled.append(top)
            total += top.mv
        me.sos_cascading = True
        try:
            for c in [c for c in exiled if not c.is_land]:
                if (not c.removal or not c.is_instant_sorcery or has_target(c, me, opp)) and legend_ok(me, c):
                    _resolve(me, opp, c, step, e)
        finally:
            me.sos_cascading = False
    if card.fix_broken:
        x = fix_x(me)
        if x is not None:
            me.life -= x
            for g in [g for g in me.graveyard if (g.is_creature or g.is_artifact) and g.mv == x]:
                me.graveyard.remove(g)
                put_back(me, g, "battlefield", step, e, opp)
    if card.reckoning and opp is not None:  # zuerst die gefaehrlichsten Kreaturen zerstoeren, Rest zurueckholen
        modes = 4
        for t in sorted([c for c in opp.creatures if not c.dead and not hexproof(c)], key=danger, reverse=True)[:4]:
            if not t.has("indestructible"):
                t.dead = True
                modes -= 1
        bury((me, opp), e)
        for _k in range(modes):
            cands = gy_candidates(me, "nonland_permanent")
            if not cands:
                break
            pick = _best_from_gy(me, cands)
            me.graveyard.remove(pick)
            put_back(me, pick, "battlefield", step, e, opp)
    if card.pox:
        for side in (me, opp):
            if side is None:
                continue
            side.life -= side.life // 2
            for _k in range(len(side.hand) // 2):
                gone = choose_discard(side)
                if gone is not None:
                    side.hand.remove(gone)
                    side.graveyard.append(gone)
            alive = [c for c in side.creatures if not c.dead]
            perms = [("land", x, 1.0 if len(side.lands) > 4 else 10.0) for x in side.lands]
            perms += [("creature", c, _value(c)) for c in alive]
            perms += [("perm", x, 2.0) for x in side.perms if isinstance(x, Card)]
            for kind, obj, _v in sorted(perms, key=lambda t: t[2])[:len(perms) // 2]:
                if kind == "land":
                    _lose_land(side, obj)
                elif kind == "creature":
                    obj.dead = True
                else:
                    side.perms.remove(obj)
                    side.graveyard.append(obj)
        bury((me, opp), e)


def copy_worth(card):
    """Lohnt eine Kopie (SOS Mica, Aziza, Choreographed Sparks)? Removal, Ziehen, Token, Schaden, Rueckholen, Suchen."""
    return bool(card.removal or card.draws or card.creates_tokens or card.reanimate or card.tutor or card.each_sacrifice
                or any(a[0] == "face" for m in card.modes for a in m))


def snub_ok(me, opp):
    """Social Snub: jeder opfert eine Kreatur - nur, wenn der Gegner eine hat und unsere schwaechste nicht mehr wert ist
    als seine schwaechste (oder wir keine haben)."""
    theirs = [c for c in (opp.creatures if opp is not None else ()) if not c.dead]
    ours = [c for c in me.creatures if not c.dead]
    return bool(theirs) and (not ours or _value(min(ours, key=_value)) <= _value(min(theirs, key=_value)))


def pending_copies(p, card):
    pend = getattr(p, "sos_copy_pending", None)
    return pend[1] if pend is not None and pend[0] is card else 0


def take_copies(p, card):
    n = pending_copies(p, card)
    if n:
        p.sos_copy_pending = None
    return n


def sos_copy_on_cast(p, card, step, e):
    """SOS Paket I beim Wirken: wie viele Kopien der Instant/Sorcery bekommt (Lumaret's Favor mit Lebensgewinn, Social
    Snub, Striking Palette; bei lohnenden Zaubern Mica mit einem Treasure, Aziza ausserhalb des eigenen Zugs mit drei
    Kreaturen, Choreographed Sparks aus der Hand); Choreographed Sparks kopiert im eigenen Zug auch eine Kreatur ab Power
    3 (Token mit Haste, im Endsegment geopfert)."""
    opp = p.opponent
    if card.cascade:  # Quandrix selbst
        cascade(p, opp, card.mv, step, e, card.name)
    sparks = next((h for h in p.hand if h.sparks and h is not card), None)
    if card.is_creature and not card.is_token and sparks is not None and p.turn_start == p.now and card.power >= 3:
        if _pay_open(p, _alts(p, sparks)):
            p.hand.remove(sparks)
            p.graveyard.append(sparks)
            make_tokens(p, [(1, card._replace(is_token=True, haste=True, end_sacrifice=True))], step, e, opp, sparks.name)
        return
    if not card.is_instant_sorcery or card.uncopyable:
        return
    if not card.is_copy and any(c.card.cascade_grant and not c.dead for c in p.creatures):  # Quandrix: Cascade
        cascade(p, opp, card.mv, step, e, card.name)
    k = 0
    if card.self_copy_infusion and p.gained > 0:
        k += 1
    if card.self_copy_creature and any(not c.dead for c in p.creatures) and opp is not None:
        theirs = sum(1 for c in opp.creatures if not c.dead)
        if theirs >= 2 and theirs >= sum(1 for c in p.creatures if not c.dead):
            k += 1
    if getattr(p, "sos_copy_next", None) == step:  # Striking Palette
        p.sos_copy_next = None
        k += 1
    if any(c.card.storm_grant and not c.dead for c in p.creatures):  # Prismari: Storm (Zauber vorher in diesem Zug)
        turn, n = getattr(p, "sos_casts", (None, 0))
        k += max(0, n - 1) if turn == step else 0
    if copy_worth(card):
        for _m in [c for c in p.creatures if c.card.mica_copy and not c.dead]:
            if p.treasures > 0:
                p.treasures -= 1
                k += 1
        if getattr(p, "sos_casts", (None, 0))[1] >= 3 and p.sos_casts[0] == step:  # SDS Stella Lee
            for stella in [c for c in p.creatures if c.card.stella_copy and tap_ready(p, c)]:
                stella.tapped = True
                k += 1
                break
        for _a in [c for c in p.creatures if c.card.aziza_copy and not c.dead]:
            free = [c for c in p.creatures if not c.dead and not c.tapped]
            if p.turn_start != p.now and len(free) >= 3:
                for c in sorted(free, key=_value)[:3]:
                    c.tapped = True
                k += 1
        if sparks is not None and _pay_open(p, _alts(p, sparks)):
            p.hand.remove(sparks)
            p.graveyard.append(sparks)
            k += 1
        if any(c.card.casualty_grant and not c.dead for c in p.creatures):  # Silverquill: Casualty 1
            fodder = [c for c in p.creatures if not c.dead and c.power >= 1 and not c.card.casualty_grant
                      and (c.card.is_token or c.card.mv <= 2)]
            if fodder:
                min(fodder, key=_value).dead = True
                bury((p, opp) if opp is not None else (p,), e)
                k += 1
    if k:
        e["events"].append(i18n.t("{me}: {card_name} – {n} Kopien", me=i18n.t(p.name), card_name=card.name, n=k))
    p.sos_copy_pending = (card, k)


def flashback_pick(p, opp, source, instant_only=False, paid=False):
    """Flashback (die Karte): der lohnendste Instant/Sorcery im Friedhof, den das offene Mana nach Flashback selbst noch
    bezahlt (Removal mit Ziel zuerst); ausserhalb der eigenen Main Phase nur Instants."""
    rest = list(p.open) if paid else pay(p.open, _alts(p, source))
    if rest is None:
        return None
    cands = [g for g in p.graveyard if g.is_instant_sorcery and g is not source and not g.flashback_grant
             and (g.is_instant or not instant_only) and pay(rest, _alts(p, g)) is not None
             and (not g.removal or has_target(g, p, opp))]
    cands = [g for g in cands if copy_worth(g)]
    return max(cands, key=lambda g: (bool(g.removal), g.mv, g.name)) if cands else None


def cast_from_graveyard(p, opp, card, step, e, free=False):
    """SOS: Instant/Sorcery aus dem Friedhof wirken (bezahlt, ausser free) und danach ins Exil."""
    if not free and not _pay_open(p, _alts(p, card)):
        return False
    p.graveyard.remove(card)
    e["events"].append(i18n.t("{me}: {card_name} aus dem Friedhof gewirkt", me=i18n.t(p.name), card_name=card.name))
    _resolve(p, opp, card, step, e, to_exile=True)
    return True


def sos_copy_effects(me, opp, card, step, e):
    """SOS Paket I beim Aufloesen: Striking Palette (naechster Instant/Sorcery wird kopiert), Social Snub (jeder opfert
    seine schwaechste Kreatur), Flashback (die Karte), Applied Geometry und Echocasting Symposium (Token-Kopie der
    staerksten eigenen Kreatur)."""
    if card.copy_next_spell:
        me.sos_copy_next = step
    if card.each_sacrifice:
        for side in (opp, me):
            alive = [c for c in (side.creatures if side is not None else ()) if not c.dead]
            if alive:
                victim = min(alive, key=_value)
                victim.dead = True
                e["events"].append(i18n.t("{p}: opfert {card_name}", p=i18n.t(side.name), card_name=victim.card.name))
        bury((me, opp), e)
    if card.flashback_grant:
        pick = flashback_pick(me, opp, card, instant_only=me.turn_start != me.now, paid=True)
        if pick is not None:
            cast_from_graveyard(me, opp, pick, step, e)
    if card.applied_geometry or card.token_copy_creature:
        alive = [c for c in me.creatures if not c.dead]
        if alive:
            best = max(alive, key=lambda c: (c.power + c.toughness, c.card.mv, c.card.name))
            tok = best.base_card or best.card
            if card.applied_geometry:  # 0/0-Fractal mit sechs Marken
                tok = tok._replace(power=0, toughness=0, creature_types=tuple(tok.creature_types) + ("fractal",))
            before = len(me.creatures)
            make_tokens(me, [(1, tok._replace(is_token=True))], step, e, opp, card.name)
            for c in me.creatures[before:]:
                c.bonus += 6 if card.applied_geometry else 0
        elif card.applied_geometry:
            fractal_token(me, 6, step, e, card.name)


def sos_flashback_tap3(me, opp, step, e):
    """Eigene Main Phase 2: Group Project per Flashback durch Tappen von drei ungetappten Kreaturen."""
    for card in [g for g in dict.fromkeys(me.graveyard) if g.flashback_tap3]:
        free = [c for c in me.creatures if not c.dead and not c.tapped]
        if len(free) < 3 or card not in me.graveyard:
            continue
        for c in sorted(free, key=_value)[:3]:
            c.tapped = True
        cast_from_graveyard(me, opp, card, me.now, e, free=True)


def flicker(owner, c, step, e, source):
    """SOS: Kreatur bis zum naechsten Endsegment exilieren (Ennis, Conciliator's Duelist); Token verschwinden (111.7)."""
    owner.creatures.remove(c)
    _leave(owner, c.card)
    check_auras(owner, e)
    if not c.card.is_token:
        owner.sos_flicker = getattr(owner, "sos_flicker", []) + [c.base_card or c.card]
    e["events"].append(i18n.t("{me}: {card_name} – {target_name} ins Exil", me=i18n.t(owner.name), card_name=source, target_name=c.card.name))


def rivalry_x(me, opp):
    """Vicious Rivalry: das X mit dem groessten Vorteil (Manawert der gegnerischen minus der eigenen zerstoerten
    Kreaturen, minus X/2 fuer das Leben); nur, wenn der Vorteil groesser als 2 ist und das Leben reicht."""
    if opp is None:
        return None
    best = None
    for x in range(0, min(me.life - 5, 10) + 1):
        theirs = sum(c.card.mv for c in opp.creatures if not c.dead and c.card.mv <= x)
        ours = sum(c.card.mv for c in me.creatures if not c.dead and c.card.mv <= x)
        score = theirs - ours - x / 2
        if score > 2 and (best is None or score > best[0]):
            best = (score, x)
    return best[1] if best else None


def sos_interaction(me, opp, card, step, e):
    """SOS Paket H beim Aufloesen bzw. Betreten: Vicious Rivalry, Ennis, Slumbering Trudge, Molten Note, Steal the
    Show, Rocket Volley."""
    if card.rivalry:
        x = rivalry_x(me, opp)
        if x is not None:
            me.life -= x
            for side in (me, opp):
                for c in side.creatures:
                    if not c.dead and c.card.mv <= x and not c.has("indestructible"):
                        c.dead = True
            e["events"].append(i18n.t("{me}: {card_name} – X = {n}", me=i18n.t(me.name), card_name=card.name, n=x))
            bury((me, opp), e)
    if card.ennis_blink:  # die eigene Kreatur mit dem wertvollsten Betreten (kein Token)
        src = next((c for c in reversed(me.creatures) if c.card is card and not c.dead), None)
        cands = [c for c in me.creatures if c is not src and not c.dead and not c.card.is_token and etb_value(c.card)]
        if cands:
            pick = max(cands, key=lambda c: (c.card.mv, c.card.name))
            flicker(me, pick, step, e, card.name)
            me.sos_exiled_step = step
    if card.trudge:
        src = next((c for c in reversed(me.creatures) if c.card is card and not c.dead), None)
        x = getattr(me, "entered_x", 0)
        if src is not None:
            src.stun = max(0, 3 - x)
            src.tapped = x <= 2
    if card.molten_note and opp is not None:  # Schaden = X + {R}{W}
        x, me.next_x = me.next_x, 0
        dmg = x + 2
        cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(me, c)]
        if cands:
            dies = [c for c in cands if c.toughness - c.damage <= dmg]
            target = max(dies or cands, key=danger)
            if pay_ward(me, target, e):
                target.damage += dmg
                e["events"].append(i18n.t("{me}: {card_name} – {target_name} -{n}/-{n}", me=i18n.t(me.name), card_name=card.name, target_name=target.card.name, n=dmg))
        for c in me.creatures:
            c.tapped = False
        bury((me, opp), e)
    if card.steal_show:  # beide Modi: ueberzaehlige Laender neu ziehen, Schaden an eine Kreatur
        n = 0
        while surplus_land(me) is not None:
            gone = surplus_land(me)
            me.hand.remove(gone)
            me.graveyard.append(gone)
            n += 1
        if n:
            discarded(me, e)
            _draw(me, n)
        dmg = sum(1 for g in me.graveyard if g.is_instant_sorcery) - (1 if card in me.graveyard else 0)
        cands = [c for c in (opp.creatures if opp is not None else ()) if not c.dead and not hexproof(c)
                 and c.toughness - c.damage <= dmg]
        if cands and dmg > 0:
            target = max(cands, key=danger)
            target.damage += dmg
            bury((me, opp), e)
    if card.land_destroy and opp is not None:  # Rocket Volley: ein Nichtstandardland des Gegners
        lands = [x for x in opp.lands if not x.is_basic]
        if lands:
            land = max(lands, key=lambda x: (len(x.land_colors), x.name))
            _lose_land(opp, land)
            e["events"].append(i18n.t("{me}: {card_name} zerstoert {land_name}", me=i18n.t(me.name), card_name=card.name, land_name=land.name))


def sos_converge(me, opp, card, step, e):
    """SOS Converge (X = Farben des ausgegebenen Manas): Marken auf sich, X ziehen und zwei abwerfen, eine gegnerische
    Kreatur mit Manawert <= X exilieren (die gefaehrlichste), der Gegner wirft X Karten ab."""
    x = converge_colors(me, card)
    src = next((c for c in reversed(me.creatures) if c.card is card and not c.dead), None)
    if card.converge_counters and src is not None:
        src.bonus += x
    if card.converge_draw and x > 0:  # Transcendent Archaic: "you may" - wir ziehen immer
        _draw(me, x)
        for _k in range(card.converge_draw):
            gone = choose_discard(me)
            if gone is not None:
                me.hand.remove(gone)
                me.graveyard.append(gone)
                discarded(me, e)
    if card.converge_exile and opp is not None:
        cands = [c for c in opp.creatures if not c.dead and c.card.mv <= x and not hexproof(c) and ward_ok(me, c)]
        if cands:
            target = max(cands, key=danger)
            if pay_ward(me, target, e):
                opp.creatures.remove(target)
                _leave(opp, target.card)
                e["events"].append(i18n.t("{me}: {card_name} – {target_name} ins Exil", me=i18n.t(me.name), card_name=card.name, target_name=target.card.name))
    if card.converge_discard and opp is not None and x > 0:
        discard(opp, x, e)


def sos_combat_start(me, opp, step, e):
    """Kampfbeginn (Tester of the Tangential): kann der Tester nicht angreifen, wandern seine Marken mit freiem Mana
    ({X}) auf den staerksten anderen Angreifer."""
    for t in [c for c in me.creatures if c.card.tester_move and not c.dead and c.bonus > 0]:
        others = [c for c in me.creatures if c is not t and not c.dead and can_attack(c, step)]
        if can_attack(t, step) or not others:
            continue
        x = min(t.bonus, free_units(me))
        if x <= 0:
            continue
        for _ in range(x):
            me.open.pop()
        pick = max(others, key=lambda c: (c.power, c.card.name))
        t.bonus -= x
        add_counters(me, pick, x, step, e)
        e["events"].append(i18n.t("{p}: {name} – {n} Marke(n) auf {pick_card_name}", p=i18n.t(me.name), name=t.card.name, n=x, pick_card_name=pick.card.name))


def sos_fractal_end(p, step, e):
    """Endsegment (jedes): Fractal Tender erschafft ein Fractal, wenn in diesem Zug eine Marke auf ihn kam."""
    for c in [c for c in p.creatures if c.card.fractal_tender and not c.dead and c.once.get("counter_step") == step]:
        fractal_token(p, c.card.fractal_tender, step, e, c.card.name)


def gy_left_turn(p):
    """SOS: hat in diesem Zug eine Karte den Friedhof von p verlassen?"""
    return p.gy_left > getattr(p, "gy_left_mark", 0)


def gy_payoff(p):
    """Hat p etwas davon, wenn eine Karte den eigenen Friedhof verlaesst (Spirit Mascot, Kirol, Wilt in the Heat ...)?"""
    cards = [c.card for c in p.creatures if not c.dead] + [x for x in p.perms if isinstance(x, Card)]
    return any(c.gy_leave or c.end_gy_draw or c.attack_gy_pump or "gy_leave" in c.prepare_on for c in cards) or any(
        h.self_discount and h.self_discount[0] == "gy_left" for h in p.hand)


def sos_attack(me, attackers, e):
    """"Whenever you attack" (SOS Living History): hat in diesem Zug eine Karte den Friedhof verlassen, bekommt der
    staerkste Angreifer +P/+T bis Rundenende."""
    if not attackers or not gy_left_turn(me):
        return
    for x in [x for x in me.perms if isinstance(x, Card) and x.attack_gy_pump]:
        pick = max(attackers, key=lambda a: (a.power, a.card.name))
        pick.pump += x.attack_gy_pump[0]
        pick.tpump += x.attack_gy_pump[1]
        e["events"].append(i18n.t("{me}: {card_name} – {target_name} +{p}/+{t}", me=i18n.t(me.name), card_name=x.name, target_name=pick.card.name, p=x.attack_gy_pump[0], t=x.attack_gy_pump[1]))


def sos_combat_exile(me, opp, e):
    """Kampfbeginn (Ascendant Dustspeaker, Startled Relic Sloth): bis zu eine Karte aus einem Friedhof exilieren -
    eine eigene (Laender und billige zuerst), wenn wir davon etwas haben, sonst die nuetzlichste des Gegners."""
    for c in [c for c in me.creatures if c.card.combat_exile_gy and not c.dead]:
        if me.graveyard and gy_payoff(me):
            pick = min(me.graveyard, key=lambda g: (not g.is_land, g.mv, g.name))
            me.graveyard.remove(pick)
        else:
            pick = gy_exile_target(opp) if opp is not None else None
            if pick is None:
                continue
            opp.graveyard.remove(pick)
        e["events"].append(i18n.t("{me}: {c_card_name} exiliert {pick_name} aus dem Friedhof", me=i18n.t(me.name), c_card_name=c.card.name, pick_name=pick.name))


def sos_main_abilities(me, opp, step, e):
    """Eigene Main Phase vor dem Angriff, freies Mana: Cauldron of Essence opfert die schwaechste Kreatur (Token zuerst)
    fuer die teuerste Kreaturenkarte im Friedhof, wenn diese mindestens 2 Manawert mehr hat. Flashback (die Karte) mit
    einem lohnenden Instant/Sorcery im Friedhof. Nita opfert ein Token fuer einen lohnenden Zauber aus dem Friedhof des
    Gegners."""
    for card in [h for h in me.hand if h.flashback_grant]:
        if card in me.hand and flashback_pick(me, opp, card) is not None and _cast_from_open(me, card):
            e["events"].append(i18n.t("{me}: {card_name} vor dem Angriff", me=i18n.t(me.name), card_name=card.name))
            _resolve(me, opp, card, step, e)
    for nita in [c for c in me.creatures if c.card.nita and not c.dead]:
        tokens = [c for c in me.creatures if c is not nita and not c.dead and c.card.is_token]
        units = free_units(me)
        cands = [g for g in (opp.graveyard if opp is not None else ()) if g.is_instant_sorcery and copy_worth(g)
                 and g.mv + 2 <= units and (not g.removal or has_target(g, me, opp))]
        if not tokens or not cands:
            continue
        pick = max(cands, key=lambda g: (bool(g.removal), g.mv, g.name))
        for _k in range(pick.mv + 2):  # {2} und "mana of any type" fuer den Zauber
            me.open.pop()
        min(tokens, key=_value).dead = True
        bury((me, opp), e)
        opp.graveyard.remove(pick)
        e["events"].append(i18n.t("{me}: {card_name} aus dem Friedhof gewirkt", me=i18n.t(me.name), card_name=pick.name))
        _resolve(me, opp, pick, step, e, owner=opp, to_exile=True)
        for c in [c for c in me.creatures if not c.dead]:  # "Whenever you cast a spell you don't own"
            add_counters(me, c, 1, step, e)
    for x in [x for x in me.perms if isinstance(x, Card) and x.cauldron_reanimate]:
        alive = [c for c in me.creatures if not c.dead]
        cands = gy_candidates(me, "creature")
        if not alive or not cands:
            continue
        victim = min(alive, key=lambda c: (not c.card.is_token, c.card.mv, _value(c)))
        pick = _best_from_gy(me, cands)
        if pick.mv < (0 if victim.card.is_token else victim.card.mv) + 2 or not _pay_open(me, x.cauldron_reanimate):
            continue
        victim.dead = True
        e["events"].append(i18n.t("{me}: {c_card_name} – opfert {land_name}", me=i18n.t(me.name), c_card_name=x.name, land_name=victim.card.name))
        bury((me, opp), e)
        if pick in me.graveyard:
            me.graveyard.remove(pick)
            put_back(me, pick, "battlefield", step, e, opp)


def sos_combat_return(me, e):
    """Kampfschaden am Spieler: Killian's Confidence kommt mit offenem Mana aus dem Friedhof auf die Hand."""
    for card in [g for g in dict.fromkeys(me.graveyard) if g.gy_combat_return]:
        if card in me.graveyard and _pay_open(me, card.gy_combat_return):
            me.graveyard.remove(card)
            me.hand.append(card)
            e["events"].append(i18n.t("{p}: {card_name} aus dem Friedhof auf die Hand", p=i18n.t(me.name), card_name=card.name))


def sos_end_own(me, opp, step, e):
    """Eigenes Endsegment (SOS Paket C): Essenceknit Scholar zieht, wenn in diesem Zug eine eigene Kreatur starb;
    Moseo holt mit Lebensgewinn die teuerste Kreatur bis Manawert = gewonnenes Leben zurueck; Tragedy Feaster opfert
    ohne Lebensgewinn das schwaechste Permanent (Token, dann ein entbehrliches Land ab 5 Laendern, sonst die
    schwaechste Kreatur)."""
    sos_fractal_end(me, step, e)
    if getattr(me, "sos_exiled_step", None) == step:  # Ennis: in diesem Zug kam eine Karte ins Exil
        for c in [c for c in me.creatures if c.card.exile_counter and not c.dead]:
            add_counters(me, c, 1, step, e)
    if getattr(me, "instsorc_step", None) == step:  # nach einem Instant/Sorcery in diesem Zug
        for x in [x for x in me.perms if isinstance(x, Card) and x.instsorc_life]:  # Potioner's Trove
            gain_life(me, x.instsorc_life)
        for c in [c for c in me.creatures if c.card.instsorc_treasure and tap_ready(me, c)]:  # Sanar
            c.tapped = True
            artifact_tokens(me, "treasure", 1, step, e)
    alive = [c for c in me.creatures if not c.dead]
    died = me.deaths - me.deaths_mark > 0
    if gy_left_turn(me):  # SOS Primary Research
        for x in [c.card for c in alive] + [x for x in me.perms if isinstance(x, Card)]:
            if x.end_gy_draw:
                _draw(me, x.end_gy_draw)
                e["events"].append(i18n.t("{me}: {c_card_name} zieht {n}", me=i18n.t(me.name), c_card_name=x.name, n=x.end_gy_draw))
    for c in alive:
        if c.card.end_death_draw and died:
            _draw(me, c.card.end_death_draw)
            e["events"].append(i18n.t("{me}: {c_card_name} zieht {n}", me=i18n.t(me.name), c_card_name=c.card.name, n=c.card.end_death_draw))
    for c in alive:
        if c.card.infusion_reanimate and me.gained > 0:
            cands = [g for g in me.graveyard if g.is_creature and g.mv <= me.gained]
            if cands:
                pick = _best_from_gy(me, cands)
                me.graveyard.remove(pick)
                put_back(me, pick, "battlefield", step, e, opp)
    for c in alive:
        if c.card.infusion_sacrifice and me.gained == 0 and not c.dead:
            tokens = [x for x in me.creatures if not x.dead and x.card.is_token]
            if tokens:
                victim = min(tokens, key=_value)
            elif len(me.lands) >= 5:
                land = _redundant_land(me)
                _lose_land(me, land)
                e["events"].append(i18n.t("{me}: {c_card_name} – opfert {land_name}", me=i18n.t(me.name), c_card_name=c.card.name, land_name=land.name))
                continue
            else:
                victim = min([x for x in me.creatures if not x.dead], key=_value)
            victim.dead = True
            e["events"].append(i18n.t("{me}: {c_card_name} – opfert {land_name}", me=i18n.t(me.name), c_card_name=c.card.name, land_name=victim.card.name))
    bury((me, opp), e)


def sos_effects(me, opp, card, step, entry):
    """SOS Paket A beim Aufloesen bzw. Betreten: Abwerfen als Zusatzkosten (vor dem Ziehen), Rummage beim Betreten,
    Tappen (mit Stun), Schluesselwort nach Wahl."""
    for _k in range(card.discard_cost):  # Seize the Spoils: Kosten (601.2f), hier vor dem Ziehen
        gone = choose_discard(me)
        if gone is not None:
            me.hand.remove(gone)
            me.graveyard.append(gone)
            discarded(me, entry)
            entry["events"].append(i18n.t("{me}: {card_name} – wirft {gone_name} ab (Zusatzkosten)", me=i18n.t(me.name), card_name=card.name, gone_name=gone.name))
    if card.etb_rummage:  # Rubble Rouser: nur ein entbehrliches Land
        gone = surplus_land(me)
        if gone is not None:
            me.hand.remove(gone)
            me.graveyard.append(gone)
            discarded(me, entry)
            _draw(me)
            entry["events"].append(i18n.t("{me}: {card_name} – wirft {gone_name} ab und zieht", me=i18n.t(me.name), card_name=card.name, gone_name=gone.name))
    if card.tap_spell and card.untap_option and me.turn_start == me.now and rejoinder_untap(me, opp, card, step, entry):
        pass  # Rejoinder: eigene Mana-Kreatur enttappt und damit eine weitere Karte gewirkt (Nutzer 2026-11-15)
    elif card.tap_spell and not card.removal and opp is not None:  # Removal mit Tappen: _use_removal
        own_stun, other_stun, per_x = card.tap_spell
        stun = (own_stun if me.turn_start == me.now else other_stun) + per_x * me.next_x
        if per_x:
            me.next_x = 0  # Procrastinate: X verbraucht
        for _k in range(card.tap_targets):  # Homesickness: bis zu zwei Kreaturen
            target = tap_target(me, opp, card, False, entry)
            if target is not None and stun:
                target.stun += stun
                entry["events"].append(i18n.t("{me}: {card_name} – {n} Stun-Marken auf {target_name}", me=i18n.t(me.name), card_name=card.name, n=stun, target_name=target.card.name))
    if card.self_exile and card in me.graveyard:  # "Exile <Name>.": vom Stapel ins Exil, verlaesst keinen Friedhof
        list.remove(me.graveyard, card)
    if card.x_regrowth:  # Divergent Equation: X = so viele, wie Mana ({X}{X}) und Karten reichen
        cands = gy_candidates(me, "instsorc")
        x = min(len(cands), len(me.open) // 2)
        for _k in range(2 * x):
            me.open.pop()
        for pick in sorted(cands, key=lambda g: (-g.mv, g.name))[:x]:
            me.graveyard.remove(pick)
            me.hand.append(pick)
        entry["events"].append(i18n.t("{me}: {card_name} – {n} Karten aus dem Friedhof", me=i18n.t(me.name), card_name=card.name, n=x))
    if card.scrollsmith:  # Practiced Scrollsmith: die teuerste Nichtkreatur-Nichtland-Karte, bis Ende des naechsten Zugs
        cands = [g for g in me.graveyard if not g.is_creature and not g.is_land]
        if cands:
            pick = max(cands, key=lambda g: (g.mv, g.name))
            me.graveyard.remove(pick)
            me.impulse.append((pick, me.own_turns + 1))
            entry["events"].append(i18n.t("{me}: {card_name} exiliert {pick_name} aus dem Friedhof", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
    if card.named_gy_pump:  # Ancestral Anger: X = 1 + gleichnamige Karten im Friedhof (die Karte selbst nicht)
        x = 1 + sum(1 for g in me.graveyard if g.name == card.name) - (1 if card in me.graveyard else 0)
        alive = [c for c in me.creatures if not c.dead]
        if alive:
            pick = max(alive, key=lambda c: (can_attack(c, step), c.power, c.card.name))
            pick.pump += x
            pick.extra.add("trample")
            entry["events"].append(i18n.t("{me}: {card_name} – {target_name} bekommt {kw}", me=i18n.t(me.name), card_name=card.name, target_name=pick.card.name, kw=f"+{x}/+0, trample"))
    if card.converge_counters or card.converge_draw or card.converge_exile or card.converge_discard:
        sos_converge(me, opp, card, step, entry)
    if card.zimone or card.planar or card.mill_play or card.bind_life or card.mind_roots:
        sos_flow(me, opp, card, step, entry)
    if card.rivalry or card.ennis_blink or card.trudge or card.molten_note or card.steal_show or card.land_destroy:
        sos_interaction(me, opp, card, step, entry)
    if card.copy_next_spell or card.each_sacrifice or card.flashback_grant or card.applied_geometry             or card.token_copy_creature:
        sos_copy_effects(me, opp, card, step, entry)
    if card.paradigm or card.capstone or card.fix_broken or card.reckoning or card.pox:
        sos_rare_effects(me, opp, card, step, entry)
    if card.fractal_drawn:  # Fractal Anomaly: X = in diesem Zug gezogene Karten
        fractal_token(me, me.drawn - me.drawn_mark, step, entry, card.name)
    if card.fractal_gift:  # Oracle's Gift: X Fractals, dann X Marken auf jeden eigenen Fractal
        x, me.next_x = me.next_x, 0
        if x > 0:
            for _k in range(x):
                fractal_token(me, 0, step, entry, card.name)
            for c in [c for c in me.creatures if not c.dead and "fractal" in c.card.creature_types]:
                add_counters(me, c, x, step, entry)
            bury((me, opp), entry)
    if card.opp_draws and opp is not None:  # Secret Rendezvous
        _draw(opp, card.opp_draws)
    if "etb_inkling" in card.prepare_on and opp is not None:
        sos_truce(me, opp, card, step, entry)
    if card.tomekeeper:  # Biblioplex Tomekeeper: eigene Kreatur prepared (teuerste Zauberhaelfte), sonst Gegner unprepared
        own = [c for c in me.creatures if not c.dead and c.card.prepared and not c.prepared]
        theirs = [c for c in (opp.creatures if opp is not None else ()) if not c.dead and c.prepared]
        if own:
            pick = max(own, key=lambda c: (c.card.prepared[1].mv, c.card.name))
            pick.prepared = True
            entry["events"].append(i18n.t("{p}: {c_card_name} wird prepared", p=i18n.t(me.name), c_card_name=pick.card.name))
        elif theirs:
            pick = max(theirs, key=lambda c: (c.card.prepared[1].mv, c.card.name))
            pick.prepared = False
            entry["events"].append(i18n.t("{me}: {card_name} – {target_name} nicht mehr prepared", me=i18n.t(me.name), card_name=card.name, target_name=pick.card.name))
    if card.reanimate_any and opp is not None:  # Reanimate: aus beiden Friedhoefen, Leben = Manawert
        sos_reanimate(me, opp, card, step, entry)
    if card.x_life:  # Stream of Life: wir gewinnen X Leben
        gain_life(me, me.next_x)
        me.next_x = 0
    if card.infusion_counters and me.gained > 0:  # Old-Growth Educator
        src = next((c for c in reversed(me.creatures) if c.card is card and not c.dead), None)
        if src is not None:
            src.bonus += card.infusion_counters
    if card.infusion_debuff and me.gained > 0 and opp is not None:  # Poisoner's Apprentice
        sos_debuff(me, opp, card, card.infusion_debuff, entry)
    if card.kw_choice:  # Practiced Offense: Double Strike fuer den staerksten Angreifer, sonst Lifelink
        alive = [c for c in me.creatures if not c.dead]
        ready = [c for c in alive if can_attack(c, step)]
        pool, kw = (ready, card.kw_choice[0]) if ready else (alive, card.kw_choice[1])
        if pool:
            pick = max(pool, key=lambda c: (c.power, c.toughness))
            pick.extra.add(kw)
            entry["events"].append(i18n.t("{me}: {card_name} – {target_name} bekommt {kw}", me=i18n.t(me.name), card_name=card.name, target_name=pick.card.name, kw=kw))


def trk_effects(me, opp, card, step, entry):
    """TRK Pakete A und B beim Aufloesen bzw. Betreten."""
    if card.food:
        me.foods += card.food
        entry["events"].append(i18n.t("{me}: {card_name} – {card_food} Food-Token", me=i18n.t(me.name), card_name=card.name, card_food=card.food))
    if card.opp_loss and opp is not None:  # Artificial Anomaly: Lebensverlust, kein Schaden
        opp.life -= card.opp_loss
    if card.land_swap and me.lands:  # Genesis Effect: ein farbloses Land, sonst das entbehrlichste
        land = next((l for l in me.lands if l.land_colors == ("C",)), None) or _redundant_land(me)
        _lose_land(me, land)
        entry["events"].append(i18n.t("{me}: {card_name} zerstoert {land_name}", me=i18n.t(me.name), card_name=card.name, land_name=land.name))
    if card.planet_tokens:
        planet_tokens(me, opp, card.planet_tokens, step, entry, card.name)
    if card.gy_top_creature:  # The Unicomplex: die teuerste Kreatur aus dem Friedhof oben auf die Bibliothek
        pool = [c for c in me.graveyard if c.is_creature]
        if pool:
            pick = max(pool, key=lambda c: (c.mv, c.name))
            me.graveyard.remove(pick)
            me.library.insert(0, pick)
            entry["events"].append(i18n.t("{me}: {card_name} – {pick_name} oben auf die Bibliothek", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
    if card.is_mode and card.grant_kw and not card.modes and not card.is_instant_sorcery:
        alive = [c for c in me.creatures if not c.dead]  # Ni'Var Science Academy: Flying fuer den besten Angreifer
        if alive:
            pick = max(alive, key=lambda c: (can_attack(c, step), danger(c)))
            pick.extra |= set(card.grant_kw)
    if card.fed_dig:  # Hoshi Sato: oberste X Karten, eine auf die Hand, der Rest unter die Bibliothek
        x = federation_x(me)
        top, me.library[:x] = me.library[:x], []
        pick = dig_pick(me, top)
        if pick is not None:
            top.remove(pick)
            me.hand.append(pick)
            entry["events"].append(i18n.t("{me}: {card_name} – {pick_name} auf die Hand", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
        random.shuffle(top)
        me.library.extend(top)
    if card.fed_copy:  # Infinite Diversity: der wertvollste Instant/Sorcery aus dem Friedhof, X Kopien
        cands = [g for g in me.graveyard if g.is_instant_sorcery and g is not card]
        if card in me.graveyard:
            list.remove(me.graveyard, card)  # "Exile Infinite Diversity": nie im Friedhof
        if cands:
            pick = max(cands, key=lambda g: (mode_value(me, opp, g, step), g.mv))
            me.graveyard.remove(pick)
            x = federation_x(me)
            entry["events"].append(i18n.t("{me}: {card_name} – {x} Kopien von {pick_name}", me=i18n.t(me.name), card_name=card.name, x=x, pick_name=pick.name))
            for _ in range(x):
                _resolve_copy(me, opp, pick, step, entry, None)
    if card.etb_tap_opp:  # Vexing Drone, Enterprise NX-01, Type-2 Phaser
        tap_target(me, opp, card, card.etb_tap_opp == 2, entry)
    if card.etb_mill_land:  # Temporal Conqueror: Mill, dann ein Land aus dem Friedhof, sonst Treasure
        _mill(me, card.etb_mill_land, entry, card.name)
        lands = [c for c in me.graveyard if c.is_land]
        if lands:
            pick = _best_from_gy(me, lands)
            me.graveyard.remove(pick)
            me.hand.append(pick)
            entry["events"].append(i18n.t("{me}: {card_name} – {pick_name} auf die Hand", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
        else:
            artifact_tokens(me, "treasure", 1, step, entry)
    if card.etb_basic_tapped and not card.is_creature:  # Final Frontier, Genesis Device, The Naked Time I
        fetch_land_tapped(me, opp, card, step, entry)
    if card.etb_basic_hand == "basic":  # Warp Core
        search_basics(me, 1, entry, card.name)
    elif card.etb_basic_hand:  # Oberth-Class Starship
        search_basic_type(me, card.etb_basic_hand, entry, card.name)
    flow_effects(me, opp, card, step, entry)


_DIG_OK = {
    "artifact": lambda c: c.is_artifact,
    "noncreature_nonland": lambda c: not c.is_creature and not c.is_land,
    "plains_perm3": lambda c: "plains" in c.land_types or (not c.is_land and not c.is_instant_sorcery and c.mv <= 3),
    "any": lambda c: True,
    "creature_land": lambda c: c.is_creature or c.is_land,  # SOS Follow the Lumarets
    "land_x": lambda c: c.is_land or c.x_cost,  # SOS Paradox Surveyor
}
_TUTOR_OK = {"aura": lambda c: c.is_aura, "equipment": lambda c: bool(c.equip), "spacecraft": lambda c: bool(c.station),
             "whale": lambda c: "whale" in c.creature_types,
             "any": lambda c: True, "instant_sorcery": lambda c: c.is_instant_sorcery,  # SOS Demonic Tutor, Wild Idea
             "creature": lambda c: c.is_creature}  # SOS Dina's Guidance


def flow_effects(me, opp, card, step, entry):
    """TRK Paket I (Kartenfluss) beim Aufloesen bzw. Betreten: oberste Karten ansehen und eine nehmen, Laender von oben
    aufs Feld, Suchen nach Kartentyp, Opfern und ziehen (Khan), Live Long and Prosper."""
    if card.top_dig:  # Rutherford, Coffee, Spock, Pattern Buffer: Wahl wie bei Hoshi Sato (dig_pick)
        n, filt, to_gy = card.top_dig
        if card.dig_creatures:  # SOS Stirring Honormancer: X = eigene Kreaturen
            n = sum(1 for c in me.creatures if not c.dead)
        top, me.library[:n] = me.library[:n], []
        two = (card.dig_infusion and me.gained > 0) or (card.dig_two_gy and any(g.is_instant for g in me.graveyard)
                                                         and any(g.is_instant_sorcery and not g.is_instant
                                                                 for g in me.graveyard))  # SOS Flow State
        for _k in range(2 if two else 1):  # SOS Follow the Lumarets: Infusion
            pick = dig_pick(me, [c for c in top if _DIG_OK[filt](c)])
            if pick is not None:
                top.remove(pick)
                me.hand.append(pick)
                entry["events"].append(i18n.t("{me}: {card_name} – {pick_name} auf die Hand", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
        if to_gy:
            for c in top:
                me.graveyard.append(c)
        else:
            random.shuffle(top)
            me.library.extend(top)
    if card.reveal_lands:
        reveal_lands(me, opp, card, step, entry)
    if card.tutor:  # Federation Resupply, H.M.S. Bounty: die teuerste, die man bald wirken kann
        cands = [c for c in me.library if any(_TUTOR_OK[t](c) for t in card.tutor)]
        if cands:
            pick = max(cands, key=lambda c: (c.mv <= len(me.lands) + 1, c.mv, c.name))
            me.library.remove(pick)
            me.hand.append(pick)
            random.shuffle(me.library)
            entry["events"].append(i18n.t("{me}: {card_name} sucht {pick_name}", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
    if card.sac_draw and card.sac_draw[0] == "etb":  # Khan
        flow_sac_draw(me, card, card.sac_draw[1], entry, [c for c in me.creatures if c.card is card])
    if card.double_life_draw:  # Live Long and Prosper: Leben verdoppeln (Lebensgewinn), Handgroesse ziehen
        if me.life > 0:
            gain_life(me, me.life)
        _draw(me, len(me.hand))
        me.no_hand_limit = True
        entry["events"].append(i18n.t("{me}: {card_name} – {me_life} Leben, {x4} Karten auf der Hand", me=i18n.t(me.name), card_name=card.name, me_life=me.life, x4=len(me.hand)))
    if card.mirror_copy and opp is not None:
        mirror_copies(me, opp, card, step, entry)
    if card.face_copy and opp is not None:
        face_copies(me, opp, card, step, entry)


def face_tokens(me, opp):
    """Face Yourself (FRA): Ziel ist der Spieler mit den staerkeren Kreaturen (Summe der Power der Kopien). Kopien
    (707.2: ohne Marken und Pumps) bekommen Haste und werden zu Beginn jedes Endsegments ohne Planeswalker geopfert.
    Eigene legendaere Kreaturen werden nicht kopiert (Legendenregel, das Original bleibt). Gibt (Spieler, Karten)."""
    best = (0, None, [])
    for side in (opp, me):
        if side is None:
            continue
        toks = [c._replace(is_token=True, haste=True, end_sacrifice_pw=True,
                           kw=c.kw if "haste" in c.kw else c.kw + ("haste",))
                for c in ((t.base_card or t.card) for t in side.creatures
                          if not t.dead and not (side is me and t.card.legendary))]
        value = sum(max(0, Creature(c, me.now).dmg) for c in toks)
        if toks and value > best[0]:
            best = (value, side, toks)
    return best[1], best[2]


def has_planeswalker(p):
    return jace_present(p) or any(w.loyalty > 0 for w in p.walkers)


def face_ok(me, opp):
    """Face Yourself nur fuer Lethal (Angriff mit den Kopien, die Haste haben) oder mit eigenem Planeswalker, dann
    bleiben die Kopien liegen (Nutzer 2026-11-15)."""
    if opp is None:
        return False
    _side, toks = face_tokens(me, opp)
    if not toks:
        return False
    if has_planeswalker(me):
        return True
    temp = [Creature(c, me.now) for c in toks]
    for c in temp:
        c.gy, c.ctl = me.graveyard, me
    me.creatures.extend(temp)
    try:
        return _attack_value(me, opp, me.now) >= opp.life
    finally:
        for c in temp:
            me.creatures.remove(c)


def face_copies(me, opp, card, step, e):
    side, toks = face_tokens(me, opp)
    for tok in toks:
        token = Creature(tok, step)
        me.creatures.append(token)
        e["events"].append(i18n.t("{me}: {card_name} – Kopie von {t_card_name}", me=i18n.t(me.name),
                                  card_name=card.name, t_card_name=tok.name))
        creature_enters(me, token, step, e, opp, cast=False)


def mirror_copies(me, opp, card, step, e):
    """Mirror Universe Intrusion: Kopie (707.2) der gefaehrlichsten gegnerischen Kreatur mit Menace; Kicker
    (selbst gesetzt: wenn das offene Mana reicht und der Gegner mindestens zwei Kreaturen hat) von jeder."""
    alive = [c for c in opp.creatures if not c.dead]
    if not alive:
        return
    kicked = len(alive) >= 2 and bool(card.kicker) and _pay_open(me, card.kicker)
    for t in (alive if kicked else [max(alive, key=danger)]):
        kw = t.card.kw if "menace" in t.card.kw else t.card.kw + ("menace",)
        token = Creature(t.card._replace(is_token=True, kw=kw), step)
        me.creatures.append(token)
        e["events"].append(i18n.t("{me}: {card_name}{x3} – Kopie von {t_card_name}", me=i18n.t(me.name), card_name=card.name, x3=i18n.t(' mit Kicker') if kicked else '', t_card_name=t.card.name))
        creature_enters(me, token, step, e, opp, cast=False)


def reveal_lands(p, opp, card, step, e):
    """U.S.S. Voyager: aufdecken bis zu zwei Laendern, die getappt aufs Feld, der Rest unter die Bibliothek. Hit It!:
    die obersten N, ein Land getappt aufs Feld (zuerst neue Farben), der Rest in den Friedhof. Die Laender loesen beim
    Betreten aus (getappt, ohne Mana)."""
    mode, n = card.reveal_lands
    if mode == "until":
        lands, rest = [], []
        while p.library and len(lands) < n:
            top = p.library.pop(0)
            (lands if top.is_land else rest).append(top)
        random.shuffle(rest)
        p.library.extend(rest)
    else:
        top, p.library[:n] = p.library[:n], []
        have = set().union(*(c.land_colors for c in p.lands)) if p.lands else set()
        found = [c for c in top if c.is_land]
        lands = [max(found, key=lambda c: len(set(c.land_colors) - have))] if found else []
        for c in top:
            if c not in lands:
                p.graveyard.append(c)
    for land in lands:
        p.lands.append(land)
        e["events"].append(i18n.t("{p}: {card_name} – {land_name} getappt aufs Feld", p=i18n.t(p.name), card_name=card.name, land_name=land.name))
        if opp is not None:
            on_land(p, opp, land, step, e, with_mana=False)


def flow_fodder(p, exclude=()):
    """Was Khan, Automated Warfare System bzw. Eject the Warp Core opfern (selbst gesetzt): ein Clue, sonst ein Kreatur-Token mit Staerke 1
    oder weniger, der nicht angreift, sonst ein Food. Echte Kreaturen und Treasure nie."""
    if p.clues:
        return "clue"
    toks = [c for c in p.creatures if c.card.is_token and not c.dead and c.power <= 1
            and not any(c is x for x in exclude)]
    if toks:
        return min(toks, key=danger)
    return "food" if p.foods else None


def _attacking(p):
    return [c for c in p.creatures if c.attacked is not None and c.attacked == p.now]


def sac_fodder(p, pick):
    """Opfert, was flow_fodder gewaehlt hat; gibt den Namen zurueck."""
    if pick == "clue":
        p.clues -= 1
        return "Clue"
    if pick == "food":
        p.foods -= 1
        return "Food"
    pick.dead = True
    return pick.card.name


def flow_sac_draw(p, card, n, e, exclude=()):
    pick = flow_fodder(p, exclude)
    if pick is None:
        return
    name = sac_fodder(p, pick)
    _draw(p, n)
    e["events"].append(i18n.t("{p}: {card_name} opfert {name} und zieht {n}", p=i18n.t(p.name), card_name=card.name, name=name, n=n))


def attack_flow(me, opp, attackers, step, e):
    """Angriffs-Ausloeser aus Paket I: Tricorder (ausgeruestete Kreatur greift an: Surveil), Automated Warfare System
    (opfern und ziehen; keine angreifende Kreatur)."""
    for a in attackers:
        for g in a.gear:
            if g.equip_attack_surveil:
                surveil_cards(me, [g.equip_attack_surveil], e, g.name)
        if a.card.sac_draw and a.card.sac_draw[0] == "attack" and not a.dead:
            flow_sac_draw(me, a.card, a.card.sac_draw[1], e, attackers)


def counter_hit_draws(p, hitters, e):
    """Phlox: je eigene Kreatur mit einer Marke (+1/+1 oder Stun), die den Spieler trifft, eine Karte je Phlox."""
    n = sum(1 for c in p.creatures if c.card.counter_hit_draw and not c.dead)
    for a in hitters if n else ():
        if a.bonus > 0 or a.stun:
            _draw(p, n)
            e["events"].append(i18n.t("{p}: Phlox – {a_card_name} trifft, zieht {n}", p=i18n.t(p.name), a_card_name=a.card.name, n=n))


def main1_loot(p, e):
    """Seven of Nine zu Beginn der ersten Main Phase: ziehen, dann abwerfen, ausser mit N verschieden benannten
    Laendern."""
    for c in [c for c in p.creatures if c.card.main1_loot_lands and not c.dead]:
        _draw(p)
        if snw_x(p) >= c.card.main1_loot_lands:
            e["events"].append(i18n.t("{p}: {c_card_name} zieht", p=i18n.t(p.name), c_card_name=c.card.name))
            continue
        gone = choose_discard(p)
        if gone is not None:
            p.hand.remove(gone)
            p.graveyard.append(gone)
            discarded(p, e, [gone])
        e["events"].append(i18n.t("{p}: {c_card_name} zieht", p=i18n.t(p.name), c_card_name=c.card.name) + (i18n.t(", wirft {gone_name} ab", gone_name=gone.name) if gone else ""))


def dig_pick(p, cards):
    """Karte aus den obersten (Hoshi Sato): ein Land, wenn keins auf der Hand ist und weniger als 5 liegen, sonst die
    teuerste Nichtland-Karte, die man bald wirken kann (wie mill_pick), sonst ein Land."""
    lands = [c for c in cards if c.is_land]
    if lands and not any(h.is_land for h in p.hand) and len(p.lands) < 5:
        return lands[0]
    rest = [c for c in cards if not c.is_land]
    if rest:
        return max(rest, key=lambda c: (c.mv <= len(p.lands) + 1, c.mv, c.name))
    return lands[0] if lands else None


def federation_pumps(p, opp, step, e):
    """Captain Archer ({G}, {T}: +X/+X, nur als Hexerei) vor dem Angriff mit freiem Mana: der gefaehrlichste andere
    Angreifer, wenn er angreifen kann."""
    for src in [c for c in p.creatures if c.card.fed_pump and not c.dead]:
        if not tap_ready(p, src):
            continue
        cands = [c for c in p.creatures if c is not src and not c.dead and can_attack(c, step)]
        alts = src.card.fed_pump
        need = min(g + sum(n for _c, n in cols) for g, cols in alts)
        if not cands or free_units(p) < need or not _pay_open(p, alts, treasure=False):
            continue
        src.tapped = True
        x = federation_x(p)
        pick = max(cands, key=danger)
        pick.pump += x
        pick.tpump += x
        e["events"].append(i18n.t("{p}: {src_card_name} – {pick_card_name} +{x}/+{x}", p=i18n.t(p.name), src_card_name=src.card.name, pick_card_name=pick.card.name, x=x))


def federation_draws(p, step, e):
    """Sarek zu Beginn des eigenen Kampfs: je fuenf Typen eine Karte; ab drei Karten zwei Marken auf jede eigene
    Kreatur."""
    for src in [c for c in p.creatures if c.card.fed_draw and not c.dead]:
        n = federation_x(p) // 5
        if not n:
            continue
        _draw(p, n)
        e["events"].append(i18n.t("{p}: {src_card_name} zieht {n}", p=i18n.t(p.name), src_card_name=src.card.name, n=n))
        if n >= 3:
            for c in p.creatures:
                if not c.dead:
                    c.bonus += 2


def dahar_pay(p, opp, card, e):
    """Dahar Master (selbst gesetzt): opfert nur Clue, kleinen Token oder Food (flow_fodder) und nur, wenn die 2
    Schaden eine Kreatur toeten oder Lethal sind."""
    if opp is None or not card.removal:
        return False
    pick = flow_fodder(p, [c for c in p.creatures if c.card.name == card.name])
    if pick is None:
        return False
    if choose_target(card.removal, p, opp) is None and opp.life > _amount(card.removal, p):
        return False
    name = sac_fodder(p, pick)
    e["events"].append(i18n.t("{p}: {card_name} opfert {name}", p=i18n.t(p.name), card_name=card.name, name=name))
    return True


def targ_sacrifice(p, src, e):
    """Targ Wrangler (selbst gesetzt): Clue, Food, Treasure, kleiner Kreatur-Token, Nichtkreatur-Permanent mit dem
    kleinsten Manawert, sonst die schwaechste Kreatur (auch er selbst)."""
    if p.clues:
        p.clues -= 1
        name = "Clue"
    elif p.foods:
        p.foods -= 1
        name = "Food"
    elif p.treasures:
        p.treasures -= 1
        name = "Treasure"
    else:
        toks = [c for c in p.creatures if c.card.is_token and not c.dead and c.power <= 1]
        perms = [x for x in p.perms if not x.is_land]
        alive = [c for c in p.creatures if not c.dead]
        if toks:
            pick = min(toks, key=danger)
            pick.dead, name = True, pick.card.name
        elif perms:
            card = min(perms, key=lambda x: (x.mv, x.name))
            destroy_permanent(p, card, e)
            name = card.name
        elif alive:
            pick = min(alive, key=_value)
            pick.dead, name = True, pick.card.name
        else:
            return
    e["events"].append(i18n.t("{p}: {src_card_name} – opfert {name}", p=i18n.t(p.name), src_card_name=src.card.name, name=name))


def use_tea(p, e):
    """Tea, Earl Grey, Hot am Ende des gegnerischen Zugs mit sonst ungenutztem Mana (selbst gesetzt): Schaden, wenn er
    toedlich ist; Leben, wenn wir 10 oder weniger haben; sonst Schaden."""
    opp = p.opponent
    for card in [c for c in p.perms if c.tea_ability]:
        alts, dmg, life = card.tea_ability
        if not _pay_open(p, alts, treasure=False):
            return
        p.perms.remove(card)
        p.graveyard.append(card)
        if opp is not None and dmg and (opp.life <= dmg or p.life > 10 or not life):
            deal_noncombat(p, opp, dmg, e)
            e["events"].append(i18n.t("{p}: {card_name} – {dmg} Schaden", p=i18n.t(p.name), card_name=card.name, dmg=dmg))
        else:
            gain_life(p, life)
            e["events"].append(i18n.t("{p}: {card_name} – {life} Leben", p=i18n.t(p.name), card_name=card.name, life=life))


def savvy_treasures(p, e):
    """Savvy Profiteer am Ende des gegnerischen Zugs mit sonst ungenutztem Mana (selbst gesetzt): Treasure."""
    for c in [x for x in p.creatures if x.card.treasure_ability and not x.dead]:
        if not tap_ready(p, c) or not _pay_open(p, c.card.treasure_ability, treasure=False):
            continue
        c.tapped = True
        artifact_tokens(p, "treasure", 1, p.now, e)
        e["events"].append(i18n.t("{p}: {c_card_name} – Treasure", p=i18n.t(p.name), c_card_name=c.card.name))


GEORGIOU_OFFICER = Card(False, 0, (), (), True, False, 1, 1, name="Officer", is_token=True,
                        creature_types=("officer",))


def game_lost(p):
    """Hat p verloren? 0 oder weniger Leben (nicht mit Georgiou, Terran Emperor) oder ein Effekt "you lose the game"."""
    return p.lost or (p.life <= 0 and not any(c.card.georgiou and not c.dead for c in p.creatures))


def end_step_triggers(me, opp, e):
    """Beginn des Endsegments von me: Armus (der Gegner wirft zwei Karten ab, nur im eigenen Zug); Gul Dukat (in jedem
    Endsegment: der Gegner verliert das in diesem Zug verlorene Leben noch einmal, wir gewinnen es)."""
    for c in list(me.creatures):  # SDS Prosper (Mystic Arcanum): bis Ende des naechsten eigenen Zugs spielbar
        for _ in range(c.card.end_impulse if not c.dead else 0):
            if me.library:
                top = me.library.pop(0)
                me.impulse.append((top, me.own_turns + 1))
                e["events"].append(i18n.t("{me}: {c_card_name} – {top_name} ins Exil (spielbar)", me=i18n.t(me.name),
                                          c_card_name=c.card.name, top_name=top.name))
    for c in list(me.creatures):  # Georgiou: 3 Leben, ziehen, bei 0 oder weniger zehn Officers
        if c.card.georgiou and not c.dead:
            me.life -= 3
            _draw(me)
            if me.life <= 0:
                make_tokens(me, [(10, GEORGIOU_OFFICER)], me.now, e, opp, c.card.name)
    for c in list(me.creatures):  # Captain Benjamin Sisko: ein Officer je Dilemma in diesem Zug
        if c.card.end_dilemma_tokens is not None and not c.dead and me.dilemmas_turn:
            make_tokens(me, [(me.dilemmas_turn, c.card.end_dilemma_tokens)], me.now, e, opp, c.card.name)
    for c in list(me.creatures):  # Targ Wrangler
        if c.card.targ_sac and not c.dead and c.attacked is not None and c.attacked == me.now:
            targ_sacrifice(me, c, e)
    for land in me.riker_temp:  # Will Riker: Laender opfern
        if land in me.lands:
            me.lands.remove(land)
            me.graveyard.append(land)
    me.riker_temp = []
    for p in (me, opp):
        if p is None:
            continue
        back, p.ghost_back = p.ghost_back, []
        for card, is_creature in back:  # Ghost of Illyria: zurueck (neues Objekt, Betreten-Effekte)
            e["events"].append(i18n.t("{p}: {card_name} kehrt zurück", p=i18n.t(p.name), card_name=card.name))
            if is_creature:
                new = Creature(card, p.now)
                p.creatures.append(new)
                creature_enters(p, new, p.now, e, p.opponent, cast=False)
            else:
                p.perms.append(card)
                permanent_enters(p, p.opponent, card, p.now, e)
        if p.returned_turn is not None and p.returned_turn == p.now:  # Miles O'Brien
            for c in p.creatures:
                if c.card.returned_draw and not c.dead:
                    _draw(p)
                    e["events"].append(i18n.t("{p}: {c_card_name} – zieht", p=i18n.t(p.name), c_card_name=c.card.name))
    for t in me.stolen:  # Worf, Intelligence Contractor: zurueck zum Gegner
        if any(t is x for x in me.creatures) and opp is not None:
            me.creatures.remove(t)
            t.ctl, t.gy = opp, opp.graveyard
            if t.owner is opp:
                t.owner = None
            opp.creatures.append(t)
    me.stolen = []
    for p, foe in ((me, opp), (opp, me)):  # The Caretaker
        if p is None or foe is None or not p.dilemmas_turn:
            continue
        for c in [x for x in p.creatures if x.card.caretaker and not x.dead]:
            while foe.library:
                top = foe.library.pop(0)
                if not top.is_land:
                    break
            else:
                continue
            e["events"].append(i18n.t("{p}: {c_card_name} – {top_name} gratis", p=i18n.t(p.name), c_card_name=c.card.name, top_name=top.name))
            if legend_ok(p, top):
                _resolve(p, foe, top, p.now, e, owner=foe)
    for p in (me, opp):  # Bones McCoy: mit Marke zurueck
        if p is None:
            continue
        back, p.bones_back = p.bones_back, []
        for card in back:
            if card in p.graveyard:
                p.graveyard.remove(card)
                put_back(p, card, "battlefield", p.now, e, p.opponent, counters=1)
    for c in list(me.creatures):
        if c.card.end_discard and not c.dead and opp is not None:
            discard(opp, c.card.end_discard, e)
    for p, foe in ((me, opp), (opp, me)):
        if p is None or foe is None:
            continue
        for c in list(p.creatures):
            if c.card.dukat and not c.dead:
                lost = max(0, foe.life_mark + foe.gained - foe.life)
                if lost:
                    foe.life -= lost
                    gain_life(p, lost)
                    e["events"].append(i18n.t("{p}: {c_card_name} – {foe} verliert {lost} Leben", p=i18n.t(p.name), c_card_name=c.card.name, foe=i18n.t(foe.name), lost=lost))


def use_food(p, e):
    """Food-Token ({2}, {T}, opfern: 3 Leben) am Ende des gegnerischen Zugs mit offenem Mana, das sonst ungenutzt
    bliebe (nach den Clues)."""
    while p.foods and _pay_open(p, ((2, ()),), treasure=False):
        p.foods -= 1
        gain_life(p, 3)
        e["events"].append(i18n.t("{p}: Food – 3 Leben", p=i18n.t(p.name)))


def card_effects(me, opp, card, step, entry, modes=None):
    """Effekte einer Karte: bei Instants/Sorceries beim Auflösen, bei Permanents beim Betreten (603.6a, egal wie sie
    ins Spiel kommen). Treasure, Schaden an uns, Removal, Abwerfen, Schaden/Marken/Pumps, Ziehen, Surveil, Leben,
    Zurueckholen aus dem Friedhof, Token."""
    if opp is None:
        opp = me.opponent
    if card.snw:
        snw_effects(me, opp, card, step, entry)
    if card.choices:  # modale Karte: nur die gewaehlten Modi wirken
        if not card.is_instant_sorcery:  # 700.2b: Modi des Betreten-Ausloesers (Zauber: schon in on_cast)
            face_dilemma(me, step, entry)
        for sub in (modes if modes is not None else choose_modes(me, opp, card, step)):
            entry["events"].append(i18n.t("{me}: {card_name} – Modus: {x3}", me=i18n.t(me.name), card_name=card.name, x3=_mode_label(sub)))
            card_effects(me, opp, sub, step, entry)
        return
    if card.is_mode:
        for ef in once_effects(card):
            if ef[1] == "spell":
                _jace_add(me, ef[2], entry)
        gain_life(me, card.etb_life)  # Modus beim Betreten: "you gain N life" (z. B. Archive Arbiter)
    if card.ghost_blink:  # Ghost of Illyria
        ghost_blink(me, card, step, entry)
    if card.miles_bounce:  # Miles O'Brien: die billigste eigene Kreatur mit Wert beim Betreten
        cands = [c for c in me.creatures if not c.dead and not c.card.is_token and c.card.name != card.name
                 and etb_value(c.base_card or c.card)]
        if cands:
            t = min(cands, key=lambda c: (c.card.mv, c.card.name))
            me.creatures.remove(t)
            _leave(me, t.card)
            (t.owner or me).hand.append(t.base_card or t.card)
            (t.owner or me).returned_turn = me.now
            entry["events"].append(i18n.t("{me}: {card_name} – {t_card_name} auf die Hand", me=i18n.t(me.name), card_name=card.name, t_card_name=t.card.name))
    if card.q_stack:  # Q: mischen, bis zur ersten Nichtland-Karte exilieren
        random.shuffle(me.library)
        while me.library:
            top = me.library.pop(0)
            if not top.is_land:
                me.q_cards.append(top)
                entry["events"].append(i18n.t("{me}: {card_name} exiliert {top_name}", me=i18n.t(me.name), card_name=card.name, top_name=top.name))
                break
    if card.opp_minus_power and opp is not None:  # V'Ger: bis zu unserem naechsten Zug
        for c in opp.creatures:
            if not c.dead:
                c.lasting.append((card.opp_minus_power, 0, me, step))
    if card.hand_exile and opp is not None:  # Salt Vampire, Zero
        hand_exile(me, opp, card, entry)
    if card.threaten_mv and opp is not None:  # Worf, Intelligence Contractor
        cands = [c for c in opp.creatures if not c.dead and c.card.mv <= card.threaten_mv and not hexproof(c)
                 and ward_ok(me, c)]
        if cands:
            t = max(cands, key=danger)
            pay_ward(me, t, entry)
            opp.creatures.remove(t)
            t.owner = t.owner or opp
            t.ctl, t.gy, t.tapped = me, me.graveyard, False
            t.extra.add("haste")
            me.creatures.append(t)
            me.stolen.append(t)
            entry["events"].append(i18n.t("{me}: {card_name} übernimmt {t_card_name}", me=i18n.t(me.name), card_name=card.name, t_card_name=t.card.name))
    if card.infiltrate and opp is not None:  # Dominion Infiltration: X aus dem offenen Mana
        alive = sorted((c for c in opp.creatures if not c.dead), key=danger, reverse=True)
        x = 0
        while x < len(alive) and _pay_open(me, ((1, ()),), treasure=False):
            x += 1
        for t in alive[:x]:
            tok = Creature(t.card._replace(is_token=True, haste=True), step)
            tok.gy, tok.ctl, tok.exile_step = me.graveyard, me, step
            me.creatures.append(tok)
            entry["events"].append(i18n.t("{me}: {card_name} – Kopie von {t_card_name}", me=i18n.t(me.name), card_name=card.name, t_card_name=t.card.name))
            creature_enters(me, tok, step, entry, opp, cast=False)
    if card.bones_return:  # Bones McCoy: bestes Nicht-Doctor-Permanent aus dem Friedhof
        cands = bones_cands(me)
        if cands:
            pick = _best_from_gy(me, cands)
            me.graveyard.remove(pick)
            me.hand.append(pick)
            entry["events"].append(i18n.t("{me}: {card_name} – {pick_name} auf die Hand", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
    if card.bones_protect:  # Bones McCoy: die gefaehrlichste andere eigene Kreatur
        others = [c for c in me.creatures if not c.dead and c.card.name != card.name]
        if others:
            max(others, key=danger).once["bones"] = me.now
    if card.gy_hate and opp is not None and opp.graveyard:  # Raffi: die staerkste Karte im Friedhof des Gegners
        opp.graveyard.remove(_best_from_gy(opp, list(opp.graveyard)))
    me.clues += card.etb_clue  # Raffi: Investigate
    if card.tell_me and opp is not None:  # Nutzer 2026-11-04: Leben, ausser er haette danach 4 oder weniger
        life, n = card.tell_me
        if opp.life - life > 4:
            opp.life -= life
            surveil_cards(me, [n], entry, card.name)
        else:
            _draw(me)
    if card.discard_first:  # Captain Kirk: "Discard a card, then draw a card" (ziehen ueber card.draws)
        gone = choose_discard(me)
        if gone is not None:
            me.hand.remove(gone)
            me.graveyard.append(gone)
            discarded(me, entry, [gone])
    if card.etb_mana:  # Culber and Stamets: N Mana einer Farbe
        me.open = list(me.open) + [ANY_COLOR] * card.etb_mana
    if card.treasure:
        artifact_tokens(me, "treasure", card.treasure, step, entry)
    if card.heartwood:  # 111.10x: Heartwood-Token
        artifact_tokens(me, HEARTWOOD, card.heartwood, step, entry)
        entry["events"].append(i18n.t("{me}: {card_name} – {card_heartwood} Heartwood-Token", me=i18n.t(me.name), card_name=card.name, card_heartwood=card.heartwood))
    me.life -= card.life_loss  # "You lose N life"
    trk_effects(me, opp, card, step, entry)
    sos_effects(me, opp, card, step, entry)
    if card.loot:  # "Draw a card, then discard a card" (SOS: "Draw two cards, then discard two cards")
        _draw(me, card.loot)
        for _k in range(card.loot):
            gone = choose_discard(me)
            if gone is not None:
                me.hand.remove(gone)
                me.graveyard.append(gone)
                discarded(me, entry)
    if card.self_damage:  # "damage to each player" trifft auch uns
        me.life -= card.self_damage
    if card.dahar_sac and not dahar_pay(me, opp, card, entry):  # Dahar Master: ohne Opfer kein Schaden
        card = card._replace(removal=(), modes=())
    if card.infusion_wrath and me.gained > 0:  # SOS Withering Curse: Infusion
        card = card._replace(removal=("sweep", 0, (), False, "spell", False))
    effects = card._replace(modes=()) if card.etb_grant else card  # Teyo: Marke mit dem Schluesselwort (creature_enters)
    if card.removal and opp is not None and len(me.lands) >= card.etb_lands_needed \
            and getattr(me, "etb_mode_used", None) is not card and _edict_paid(me, opp, card, entry):
        cast_removal(card, me, opp, entry, step)
        opp.treasures += card.victim_treasure  # Vraska, the Cutting Glare
        if card.removal[3]:  # any target: der Schaden ist schon verteilt
            effects = card._replace(modes=tuple(tuple(a for a in m if a[0] != "face") for m in card.modes))
    if card.stage_token is not None:  # Command the Stage: Cadet, dann Marke auf jedes andere Wizard-Token
        others = [c for c in me.creatures if c.card.is_token and "wizard" in c.card.creature_types and not c.dead]
        make_tokens(me, [(1, card.stage_token)], step, entry, opp, card.name)
        for c in others:
            c.bonus += card.wizard_token_counters
    me.next_pw += card.next_pw_discount  # Sparks Ablaze
    if card.opp_etb_life and opp is not None:  # Aria of Flame
        gain_life(opp, card.opp_etb_life)
    if card.mill_self:  # Dark Matter Manipulator, Omit Variables
        milled = _mill(me, card.mill_self, entry, card.name)
        if card.mill_take:  # Temporal Anomaly: eine bleibende Karte aus den gemillten auf die Hand
            pick = mill_pick(me, milled)
            if pick is not None:
                me.graveyard.remove(pick)
                me.hand.append(pick)
                entry["events"].append(i18n.t("{me}: {card_name} – {pick_name} auf die Hand", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
    if card.team_grant:  # Artifist Acumen
        for c in me.creatures:
            if not c.dead:
                c.extra |= set(card.team_grant)
    if card.land_to_graveyard:  # Enroot: das haeufigste Land der Bibliothek
        lands = Counter(c.name for c in me.library if c.is_land)
        if lands:
            name = max(lands, key=lambda n: (lands[n], n))
            pick = next(c for c in me.library if c.name == name)
            me.library.remove(pick)
            random.shuffle(me.library)
            me.graveyard.append(pick)
            entry["events"].append(i18n.t("{me}: {card_name} – {pick_name} in den Friedhof", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name))
    if card.life_tokens is not None and me.gained > 0:  # Germinate Recruits: X = Leben in diesem Zug
        make_tokens(me, [(me.gained, card.life_tokens)], step, entry, opp, card.name)
    if card.entrust:  # Entrust the Spark (nur mit Jace-Token)
        entrust_spark(me, opp, step, entry)
    if card.pw_tutor:  # Loyal Tutor
        loyal_tutor(me, entry)
    if card.perm_destroy and opp is not None:  # Archive Arbiter
        targets = [t for t in noncreature_targets(me, opp, card.perm_destroy) if t[0] <= 4]
        if targets:
            destroy_permanent(opp, targets[0][2], entry)
    if card.discard and opp is not None:
        discard(opp, card.discard, entry)
    for _k in range(card.impulse):  # Blazing Crescendo: bis Ende des naechsten eigenen Zugs spielbar
        if me.library:
            top = me.library.pop(0)
            me.impulse.append((top, me.own_turns + 1))
            entry["events"].append(i18n.t("{me}: {card_name} – {top_name} ins Exil (spielbar)", me=i18n.t(me.name), card_name=card.name, top_name=top.name))
    if card.rummage_spell:  # "You may discard a card. If you do, draw a card."
        gone = surplus_land(me)
        if gone is not None:
            me.hand.remove(gone)
            me.graveyard.append(gone)
            discarded(me, entry)
            _draw(me)
            entry["events"].append(i18n.t("{me}: {card_name} – wirft {gone_name} ab und zieht", me=i18n.t(me.name), card_name=card.name, gone_name=gone.name))
    if card.hand_pick and card.hand_pick_gift and opp is not None:  # Boisterous Clique: Exil, dafuer Mind Stone
        pick = choose_from_hand(opp, card.hand_pick)
        gift = conjure(card.hand_pick_gift)
        if pick is not None and gift is not None:
            opp.hand.remove(pick)
            opp.hand.append(gift)
            entry["events"].append(i18n.t("{me}: {card_name} – {pick_name} ins Exil, {opp} bekommt {gift_name}", me=i18n.t(me.name), card_name=card.name, pick_name=pick.name, opp=i18n.t(opp.name), gift_name=gift.name))
    elif card.hand_pick and opp is not None:
        pick = choose_from_hand(opp, card.hand_pick)
        if pick is not None:
            opp.hand.remove(pick)
            opp.graveyard.append(pick)
            discarded(opp, entry)
            entry["events"].append(i18n.t("{me}: {card_name} – {opp} wirft {pick_name} ab", me=i18n.t(me.name), card_name=card.name, opp=i18n.t(opp.name), pick_name=pick.name))
    if effects.modes:
        board, bonus, pump = me.board()
        before = [c.pump for c in me.creatures]
        marks = [c.bonus for c in me.creatures]
        gain = apply_effects(effects, board, bonus, pump, step)
        me.write_back(bonus, pump)
        if card.grant_kw or card.untap_target:  # "It gains ... / Untap it": die Kreatur mit Marken bzw. Pump
            hit = next((c for c, p_, b_ in zip(me.creatures, before, marks) if c.pump > p_ or c.bonus > b_), None)
            if hit is not None:
                hit.extra |= set(card.grant_kw)
                hit.tapped = hit.tapped and not card.untap_target
        ratio = _tough_ratio(card)
        for c, old in zip(me.creatures, before):  # Pumps +P/+T: Toughness im Verhaeltnis T/P
            if c.pump > old:
                c.tpump += round((c.pump - old) * ratio)
        if gain["face"] and opp is not None:
            deal_noncombat(me, opp, gain["face"], entry)
    if card.draws:
        if me.predrawn[card] > 0:  # schon bei der Planung der Main Phase gezogen
            me.predrawn[card] -= 1
        else:
            _draw(me, card.draws)
    sos_after_draw(me, opp, card, step, entry)
    for _k in range(card.discard_after):  # SOS Rapturous Moment: nach dem Ziehen abwerfen
        gone = choose_discard(me)
        if gone is not None:
            me.hand.remove(gone)
            me.graveyard.append(gone)
            discarded(me, entry)
    me.open += list(card.add_mana)  # ... und Mana fuer Instants danach
    for _k in range(card.brainstorm):  # SOS Brainstorm: die schwaechsten Handkarten oben auf die Bibliothek
        back = choose_discard(me)
        if back is not None:
            me.hand.remove(back)
            me.library.insert(0, back)
            entry["events"].append(i18n.t("{me}: {card_name} – {back_name} oben auf die Bibliothek", me=i18n.t(me.name), card_name=card.name, back_name=back.name))
    if card.surveil:
        surveil_cards(me, [card.surveil], entry, card.name)
    gain_life(me, card.spell_life)
    if card.reanimate:
        reanimate(me, opp, card.reanimate, step, entry, source=card)
    make_tokens(me, card.creates_tokens, step, entry, opp, card.name)


def make_tokens(p, tokens, step, e, opp=None, source=""):
    """Kreatur-Token ins Spiel (kommen nicht in den Friedhof, verschwinden beim Bounce)."""
    holo = next((c.card.holo_tokens for c in p.creatures if c.card.holo_tokens is not None and not c.dead), None)
    for n, token in tokens:
        token = holo if holo is not None else token  # Holo-Engineer: stattdessen 3/3-Illusionen (614.1)
        for _ in range(n):
            c = Creature(token, step)
            p.creatures.append(c)
            creature_enters(p, c, step, e, opp, cast=False)
        e["events"].append(i18n.t("{p}: {source} – {n} {token_name}-Token", p=i18n.t(p.name), source=source, n=n, token_name=token.name))
    if any(n > 0 for n, _t in tokens):  # SOS Spiritcall Enthusiast: "one or more tokens you control enter"
        prepare_by(p, "tokens", e)


def _tough_ratio(card):
    """Verhaeltnis Toughness/Power des ersten Pumps einer Karte (+2/+2 -> 1, +3/+1 -> 1/3)."""
    for mode, tough in zip(card.modes, card.pump_tough or ()):
        pumps = [a for a in mode if a[0] in ("pump", "pump_all", "pump_each")]
        if pumps and tough and pumps[0][1]:
            return tough[0] / pumps[0][1]
    return 1.0


def _edict_paid(me, opp, card, e):
    """Winter: "you may sacrifice a creature ... When you do, each opponent sacrifices". Wir opfern unsere schwaechste
    andere Kreatur, aber nur, wenn der Gegner eine Kreatur hat; sonst entfaellt das Edikt."""
    if not card.edict_cost:
        return True
    source = me.creatures[-1] if card.is_creature and me.creatures and me.creatures[-1].card == card else None
    others = [c for c in me.creatures if not c.dead and c is not source]
    if not others or not any(not c.dead for c in opp.creatures):
        return False
    pick = min(others, key=_value)
    pick.dead = True
    e["events"].append(i18n.t("{me}: opfert {pick_card_name} für {card_name}", me=i18n.t(me.name), pick_card_name=pick.card.name, card_name=card.name))
    bury((me,), e)
    return True


def _gy_matches(card, filt, mv_max):
    if filt == "creature":
        ok = card.is_creature
    elif filt == "creature_pw":
        ok = card.is_creature or card.is_planeswalker
    elif filt == "nonland_permanent":
        ok = not card.is_land and not card.is_instant_sorcery
    elif filt == "land":
        ok = card.is_land
    elif filt == "card":  # SOS Regrowth: jede Karte
        ok = True
    elif filt == "instsorc":  # SOS Zealous Lorecaster, Wisdom of Ages
        return card.is_instant_sorcery
    else:
        ok = not card.is_instant_sorcery
    return ok and card.mv <= mv_max


def gy_candidates(p, filt, mv_max=99, exclude=None):
    out = [c for c in p.graveyard if _gy_matches(c, filt, mv_max)]
    if exclude is not None and exclude in out:
        out.remove(exclude)
    return out


def _best_from_gy(p, cands):
    """Staerkste Karte: Laender mit den meisten neuen Farben, sonst hoechster Manawert, dann Power."""
    if all(c.is_land for c in cands):
        have = set().union(*(land.land_colors for land in p.lands)) if p.lands else set()
        return max(cands, key=lambda land: (len(set(land.land_colors) - have), -cands.index(land)))
    return max(cands, key=lambda c: (not c.is_land, c.mv, c.power, c.name))


def put_back(p, card, dest, step, e, opp=None, tapped=False, counters=0, finality=False, note=True):
    """Eine Karte aus dem Friedhof (schon entfernt) aufs Feld bzw. auf die Hand. note=False: ohne die Meldung "aus dem
    Friedhof" (die Karte kommt von anderswo, z. B. aus der Bibliothek)."""
    if dest == "hand":
        p.hand.append(card)
        e["events"].append(i18n.t("{p}: {card_name} aus dem Friedhof auf die Hand", p=i18n.t(p.name), card_name=card.name))
        return
    if card.is_creature:
        c = Creature(card, step)
        c.tapped, c.bonus, c.finality = tapped, counters, finality
        p.creatures.append(c)
        creature_enters(p, c, step, e, opp, cast=False)
    elif card.is_land:
        p.lands.append(card)
        if opp is not None:
            on_land(p, opp, card, step, e, with_mana=False)
    elif card.is_planeswalker and card.loyalty_start > 0:  # neues Objekt mit voller Loyalty (400.7, 306.5b)
        p.walkers.append(Walker(card, step))
        permanent_enters(p, opp, card, step, e)
    else:
        p.perms.append(card)
        permanent_enters(p, opp, card, step, e)
    if note:
        e["events"].append(i18n.t("{p}: {card_name} aus dem Friedhof ins Spiel", p=i18n.t(p.name), card_name=card.name))


def graveyard_casts(p):
    """Kreaturenkarten, die p aus dem Friedhof wirken darf, als (Friedhofs-Version, Karte): Storied Veteran selbst;
    mit Overflow Submatrix einmal je eigenem Zug die teuerste Artefaktkreatur."""
    out = [(c._replace(from_gy=True), c) for c in dict.fromkeys(p.graveyard) if c.gy_cast]
    if p.overflow_used != p.now and any(c.card.overflow_cast and not c.dead for c in p.creatures):
        arts = [c for c in p.graveyard if c.is_creature and c.is_artifact and not c.gy_cast]
        if arts:
            best = max(arts, key=lambda c: (c.mv, c.power, c.name))
            out.append((best._replace(from_gy=True), best))
    return out


def reliant_back(p, opp, n, step, e, source="U.S.S. Reliant"):
    """U.S.S. Reliant: die beste Kreaturenkarte bis Manawert n aus dem Friedhof mit Finality-Marke ins Spiel."""
    cands = gy_candidates(p, "creature", n)
    if not cands:
        return
    pick = _best_from_gy(p, cands)
    p.graveyard.remove(pick)
    put_back(p, pick, "battlefield", step, e, opp, finality=True)


def reanimate(p, opp, spec, step, e, source=None):
    """Zauber "Return target/all ... from your graveyard to the battlefield/your hand" (Card.reanimate); source: der
    Zauber selbst liegt schon im Friedhof, ist aber kein Ziel (SOS Regrowth)."""
    count, filt, mv_max, dest, counters = spec
    cands = gy_candidates(p, filt, mv_max, exclude=source)
    if not cands:
        return
    picks = cands if count == "all" else [_best_from_gy(p, cands)]
    for card in picks:
        p.graveyard.remove(card)
        put_back(p, card, dest, step, e, opp, counters=counters)


def reanimate_ok(p, card):
    return not card.reanimate or bool(gy_candidates(p, card.reanimate[1], card.reanimate[2]))


def sweep_etb_ok(me, opp, card):
    """Kreatur mit Massenremoval beim Betreten (Crystalline Entity, selbst gesetzt): nur, wenn der Gegner
    mindestens so viel Manawert an betroffenen Kreaturen verliert wie wir."""
    spec = card.removal
    if not card.is_creature or not spec or spec[0] != "sweep" or spec[4] != "etb" or opp is None:
        return True

    def lost(p):
        return sum(c.card.mv for c in p.creatures if not c.dead and not c.has("indestructible")
                   and not (("nonartifact",) in spec[2] and c.card.is_artifact))
    return lost(opp) >= lost(me)


def main_phase_spells(me, opp):
    """Karten fuer die Main Phases: keine Instants, keine Flash-Karten, Removal nur mit gueltigem Ziel; dazu die
    Kopien der Prepared-Kreaturen."""
    cards = [c for c in me.hand if not c.is_land] + copies(me)
    return [c for c in cards if not c.is_instant and (not c.flash or (c.is_aura and (c.aura_pump or c.aura_kw)))
            and legend_ok(me, c) and reanimate_ok(me, c)
            and (not c.fed_copy or any(g.is_instant_sorcery for g in me.graveyard))
            and (not c.animate_artifact or animate_target(me) is not None)
            and (not c.rummage_spell or surplus_land(me) is not None)
            and (not c.discard_cost or len([h for h in me.hand if h is not c]) >= c.discard_cost)
            and (not c.reanimate_any or bool(sos_reanimate_cands(me, opp)))
            and (not c.opp_draws or len([h for h in me.hand if h is not c]) < 3)  # Secret Rendezvous (Nutzer)
            and (not c.planar or (len(me.lands) >= 2 and sum(1 for x in me.library if x.is_basic) >= 4))
            and (not c.rivalry or rivalry_x(me, opp) is not None)
            and (not c.each_sacrifice or snub_ok(me, opp))
            and (not c.kw_choice or any(not x.dead and not x.tapped and x.entered < me.now and x.dmg > 0
                                        for x in me.creatures))  # Practiced Offense nur mit Angreifer (Nutzer)
            and (not c.pox or pox_ok(me, opp)) and (not c.fix_broken or fix_x(me) is not None)
            and (not c.reckoning or reckoning_ok(me, opp))
            and (not c.molten_note or (opp is not None and any(not x.dead for x in opp.creatures)))
            and (not c.land_destroy or (opp is not None and any(not x.is_basic for x in opp.lands)))
            and (not c.twin or twin_host(me, opp) is not None)
            and (not c.mirror_copy or (opp is not None and any(not x.dead for x in opp.creatures)))
            and (not c.face_copy or face_ok(me, opp))
            and sweep_etb_ok(me, opp, c) and kobayashi_ok(me, opp, c) and not c.sunburst_bomb and city_ok(me, opp, c)
            and (not c.infiltrate or (opp is not None and any(not x.dead for x in opp.creatures)))
            and (not c.cast_threshold or threshold(me))
            and (not c.entrust or entrust_pick(me) is not None)
            and (not c.x_counters or sum(1 for x in me.creatures if not x.dead) >= 2)
            and (not c.snw or praxis_ok(me, opp, c))
            and omni_ok(c, me.hand, sum(1 for x in me.creatures if not x.dead))
            and (any(mode_value(me, opp, s, 0) > (0,) for s in c.choices[1]) if c.choices and not c.is_creature
                 else not c.removal or c.removal[4] == "etb" or has_target(c, me, opp))]


def copies(p):
    """Wirkbare Prepared-Kopien; Rituale (Seething Song) nur ueber ritual_mana in der Main Phase."""
    return [c.card.prepared[1] for c in p.creatures if c.prepared and not c.dead and not c.card.prepared[1].ritual_mana]


def _cast_from_open(p, card):
    if not _pay_open(p, _alts(p, card)):
        return False
    p.hand.remove(card)
    return True


_TRICK_KINDS = ("pump", "counter", "pump_all", "counter_all")


def _trick_atoms(card):
    return _trick_modes(card)


def _trick_modes(card):
    """[(Modus, Toughness der Pumps, verliehene Schluesselwoerter)] der Kampftrick-Modi einer Karte; bei modalen
    Karten je Modus mit Pumps/Marken oder Schluesselwoertern."""
    if card.choices:
        out = []
        for sub in card.choices[1]:
            atoms = sub.modes[0] if sub.modes else ()
            if any(a[0] in _TRICK_KINDS for a in atoms) or sub.grant_kw:
                out.append((atoms, sub.pump_tough[0] if sub.pump_tough else (), sub.grant_kw))
        return out
    tough = card.pump_tough or ()
    out = [(m, tough[i] if i < len(tough) else (), card.grant_kw or card.etb_grant) for i, m in enumerate(card.modes)
           if any(a[0] in _TRICK_KINDS for a in m)]
    if not out and card.grant_kw:
        out = [((), (), card.grant_kw)]
    return out


def _apply_trick(mode, target, own, tough=(), grants=()):
    if grants:
        target.extra |= set(grants)
    k = 0
    for atom in mode:
        if atom[0] in ("pump", "pump_all"):
            t = tough[k] if k < len(tough) else atom[1]
            k += 1
            for c in ([target] if atom[0] == "pump" else own):
                c.pump += atom[1]
                c.tpump += t
        elif atom[0] == "counter":
            target.bonus += atom[1]
        elif atom[0] == "counter_all":
            for c in own:
                c.bonus += atom[1]


def _score(pairs, attacking, defender_life):
    """Bewertung eines Kampfs aus Sicht der Seite (attacking: wir greifen an)."""
    copies = [(a.copy(), [b.copy() for b in bs]) for a, bs in pairs]
    res = resolve_combat(copies)
    mine, theirs = 0, 0
    for a, bs in copies:
        own, other = ([a], bs) if attacking else (bs, [a])
        mine -= sum(10 * c.card.mv + c.power + c.toughness for c in own if c.dead)
        theirs += sum(10 * c.card.mv + c.power + c.toughness for c in other if c.dead)
    lethal = 1000 if attacking and res["player"] >= defender_life else 0
    return mine + theirs + lethal


def _channel_version(card):
    """Jadzia Dax (Transfer Symbiont): die Faehigkeit aus der Hand als Instant mit Marken (wie ein Kampftrick)."""
    alts, n = card.channel_counter
    return card._replace(alts=alts, is_creature=False, is_instant=True, is_instant_sorcery=True, flash=False,
                         modes=((("counter", n, 1),),), pump_tough=((n,),), mv=min(g + sum(k for _c, k in cols)
                                                                                 for g, cols in alts))


def combat_tricks(p, pairs, opp, e, step, attacking):
    """Kampftricks (Instants und Flash-Karten mit Pump/Marken) nach den Blockern, wenn sie den Kampf verbessern:
    eigene Kreatur ueberlebt, gegnerische stirbt oder Lethal."""
    own = [a for a, _bs in pairs] if attacking else [b for _a, bs in pairs for b in bs]
    if not own:
        return
    cands = [(c, c) for c in p.hand if (c.is_instant or c.flash) and _trick_atoms(c)]
    cands += [(c, _channel_version(c)) for c in p.hand if c.channel_counter]  # Transfer Symbiont
    for orig, card in sorted(cands, key=lambda x: x[1].mv):
        if not affordable(p, card) or orig not in p.hand:
            continue
        base = _score(pairs, attacking, opp.life)
        best = None
        for mode, tough, grants in _trick_modes(card):
            if card.infusion_kw and p.gained > 0:  # SOS Efflorescence: Infusion
                grants = tuple(grants) + card.infusion_kw
            for i, target in enumerate(own):
                saved = [(c.pump, c.bonus, c.tpump, set(c.extra)) for c in own]
                _apply_trick(mode, target, own, tough, grants)
                gain = _score(pairs, attacking, opp.life) - base
                for c, (pu, bo, tp, ex) in zip(own, saved):
                    c.pump, c.bonus, c.tpump, c.extra = pu, bo, tp, ex
                if gain > 0 and (best is None or gain > best[0]):
                    best = (gain, mode, i, tough, grants, base < 1000 <= base + gain)
        if best is None:
            continue
        if orig is not card:  # Faehigkeit aus der Hand (abwerfen): kein Zauber, nicht konterbar
            _pay_open(p, _alts(p, card))
            p.hand.remove(orig)
            p.graveyard.append(orig)
            discarded(p, e, [orig])
            _apply_trick(best[1], own[best[2]], own, best[3], best[4])
            e["events"].append(i18n.t("{p}: {orig_name} (aus der Hand) auf {x3}", p=i18n.t(p.name), orig_name=orig.name, x3=own[best[2]].card.name))
            continue
        _cast_from_open(p, card)
        if try_counter(p, card, step, e, threat="lethal" if best[5] else None):
            p.graveyard.append(card)
            on_cast(p, card, step, e)
            continue
        _apply_trick(best[1], own[best[2]], own, best[3], best[4])
        if card.trick_death_draw:  # SOS Rabid Attack
            for c in own:
                c.once["death_draw"] = p.now
        if card.untap_target:  # Tethermage's Advantage: "Untap it"
            own[best[2]].tapped = False
        if card.pump_death_draw:  # A Good Day to Die: stirbt sie in diesem Zug, ziehen
            own[best[2]].once["death_draw"] = p.now
        if card.is_creature:
            if card.etb_grant:
                p.grant_target = "done"  # Teyo: Marke und Schluesselwort schon auf der Kampfkreatur
            p.creatures.append(Creature(card, step))
            creature_enters(p, p.creatures[-1], step, e, opp)
        elif card.is_instant_sorcery:
            p.graveyard.append(card)
        on_cast(p, card, step, e)
        e["events"].append(i18n.t("{p}: Kampftrick {card_name} auf {x3}", p=i18n.t(p.name), card_name=card.name, x3=own[best[2]].card.name))
    sos_fractalize(p, pairs, opp, e, step, attacking)


def instant_removals(p):
    """Removal, das p jederzeit einsetzen kann: [(Karte, Kosten, Karte mit Removal-Spec, ist Zauber, Zone)].
    Instants mit Removal, Faehigkeiten "Kosten, Discard this card: Removal" (Sureshot Sower, kein Zauber) und ab
    Threshold exilierte Removal-Instants (Null Summoner, Mana jeder Art)."""
    out = []
    for card in p.hand:
        if card.is_instant and card.choices:
            for sub in card.choices[1]:
                if sub.removal and sub.removal[4] == "spell":
                    out.append((card, _alts(p, card), sub, True, "hand"))
        elif card.is_instant and card.removal and card.removal[4] == "spell":
            out.append((card, _alts(p, card), card, True, "hand"))
        elif card.hand_removal:
            out.append((card, card.hand_removal[0], card._replace(removal=card.hand_removal[1]), False, "hand"))
    for c in p.creatures:  # "{N}, Sacrifice this creature: Removal" (Living Library)
        if c.card.sac_removal and not c.dead:
            out.append((c.card, c.card.sac_removal[0], c.card._replace(removal=c.card.sac_removal[1]), False, "board"))
    if threshold(p):
        for card in p.exiled:
            if card.is_instant and card.removal and card.removal[4] == "spell":
                out.append((card, _discounted(_any_mana(card), discount(p), p).alts, card, True, "exile"))
    for card in p.graveyard:
        if card.flashback and card.is_instant and card.removal and card.removal[4] == "spell":
            out.append((card, _flashback_version(p, card).alts, card, True, "flashback"))
    for card in dict.fromkeys(copies(p)):  # SOS: Instant-Haelften prepared Kreaturen (Swords, Lightning Bolt)
        if card.is_instant and card.removal and card.removal[4] == "spell":
            out.append((card, _alts(p, card), card, True, "prepared"))
    return out


def held_removal(me, opp, orig=None):
    """Mana freihalten (Variante B): das billigste Removal, das wir im Zug des Gegners mit offenem Mana nutzen koennen
    (Instants, Removal per Abwerfen von der Hand, Flash-Kreaturen mit Removal beim Betreten), wenn der Gegner jetzt
    eine Kreatur hat, die es toetet. Gibt (Karte, Kosten) oder None zurueck. orig: Handkarte -> Originalkarte (in der
    Main Phase sind die Kosten der Handkarten schon angepasst; nicht doppelt rechnen)."""
    orig = orig or {}
    opts = [(card, _alts(me, orig.get(card, card)) if not card.hand_removal else alts, rc)
            for card, alts, rc, _spell, zone in instant_removals(me) if zone == "hand"]
    opts += [(c, _alts(me, orig.get(c, c)), c) for c in me.hand
             if c.flash and c.is_creature and c.removal and c.removal[4] == "etb" and legend_ok(me, c)]
    alive = [c for c in opp.creatures if not c.dead]
    ok = []
    for card, alts, rc in opts:
        spec = rc.removal
        if spec[0] in ("sweep", "sweep_damage", "edict"):
            if alive:
                ok.append((card, alts))
        elif choose_target(spec, me, opp) is not None:
            ok.append((card, alts))
    if not ok:
        return None
    return min(ok, key=lambda o: (min(g + sum(n for _c, n in cols) for g, cols in o[1]), o[0].name))


def _flashback_version(p, card):
    """Die Karte mit ihren Flashback-Kosten (inkl. Kostensenkung bzw. Steuer); from_gy: nie gleich der Handkarte."""
    return _discounted(card._replace(alts=card.flashback, from_gy=True), discount(p), p)


def threshold(p):
    return len(p.graveyard) >= 7


def _any_mana(card):
    """Kosten mit Mana jeder Art (nur noch der Manawert zaehlt)."""
    return card._replace(alts=((card.mv, ()),)) if card.alts else card


def _zone(p, zone):
    if zone == "board":
        return [c.card for c in p.creatures if not c.dead]
    return {"exile": p.exiled, "flashback": p.graveyard, "prepared": copies(p)}.get(zone, p.hand)


def _use_removal(p, card, alts, is_spell, step, e, zone="hand", other=None, fx=None, target=None):
    """Bezahlt und legt die Karte in den Friedhof (gewirkt oder abgeworfen); aus dem Exil in den Friedhof des
    Besitzers (other: der Gegner, falls der Besitzer nicht gespeichert ist). Gibt False zurueck, wenn der Zauber
    gekontert wurde (dann kein Removal)."""
    if not _pay_open(p, alts):
        return False
    if zone == "flashback":  # aus dem Friedhof, danach ins Exil
        p.graveyard.remove(card)
    elif zone == "prepared":  # Kopie: die Kreatur ist nicht mehr prepared, kein Friedhof
        src = next((c for c in p.creatures if c.prepared and c.card.prepared[1] == card and not c.dead), None)
        if src is not None:
            src.prepared = False
    elif zone == "board":  # die Kreatur opfert sich als Kosten
        src = next(c for c in p.creatures if c.card == card and not c.dead)
        src.dead = True
        e["events"].append(i18n.t("{p}: opfert {card_name}", p=i18n.t(p.name), card_name=card.name))
        bury((p,), e)
        return True
    else:
        (p.exiled if zone == "exile" else p.hand).remove(card)
        ((p.exiled_from or other or p) if zone == "exile" else p).graveyard.append(card)
    if is_spell and try_counter(p, card, step, e, threat=target, effects=[fx] if fx is not None else None):
        on_cast(p, card, step, e)
        return False
    if is_spell:
        on_cast(p, card, step, e)
        fx = fx or card  # Effekte: bei modalen Karten der gewaehlte Modus
        for _k in range(take_copies(p, card)):  # SOS: die Kopie waehlt ihr eigenes Ziel
            if other is not None:
                cast_removal(fx, p, other, e, step)
        face = sum(a[1] for a in fx.modes[0] if a[0] == "face") if fx.modes and not fx.removal[3] else 0
        if face and other is not None:  # z. B. Extended Absence: "deals 1 damage to each opponent"
            deal_noncombat(p, other, face + red_bonus(p, fx), e)
        gain_life(p, fx.spell_life)
        if fx.tap_spell and other is not None:  # SOS Vibrant Outburst: "Tap up to one target creature."
            tap_target(p, other, fx, False, e)
        if fx.infusion_loss and p.gained > 0 and other is not None:  # SOS Foolish Fate
            other.life -= fx.infusion_loss
    else:
        e["events"].append(i18n.t("{p}: wirft {card_name} ab (Fähigkeit)", p=i18n.t(p.name), card_name=card.name))
        discarded(p, e)
    return True


def _combat_flash_removal(card):
    """Flash-Kreatur, deren Betreten-Removal nur angreifende Kreaturen trifft (Saavik): nur gegen einen Angriff."""
    return card.flash and card.is_creature and card.removal and card.removal[4] == "etb" \
        and ("attacking",) in card.removal[2]


def needs_cast(p, e, step, doomed=()):
    """The Needs of the Many (Nutzer 2026-11-04: gegen Lethal und Massenremoval): die schwaechste Kreatur opfern (eine,
    die ohnehin stirbt, Token zuerst), dann Hexproof und Indestructible fuer das Team, kein Schaden an uns; Exil."""
    alive = [c for c in p.creatures if not c.dead]
    white = [c for c in alive if not c.card.is_token and "W" in colors_of_alts(c.card.alts)]
    card = next((c for c in p.hand if c.needs_many and (affordable(p, c) or (c.alt_sac_white and white))), None)
    if card is None or not alive:
        return False
    fodder = None
    if card.sac_creature_cost:  # The Needs of the Many: Zusatzkosten
        pool = [c for c in doomed if any(c is x for x in alive)] or alive
        fodder = min(pool, key=lambda c: (not c.card.is_token, _value(c)))
    if affordable(p, card):
        _cast_from_open(p, card)
    else:  # SDS Flare of Fortitude: alternative Kosten (118.9), die schwaechste weisse Nicht-Token-Kreatur
        pool = [c for c in doomed if any(c is x for x in white)] or white
        fodder = min(pool, key=_value)
    if fodder is not None:
        fodder.dead = True
    for c in p.creatures:
        if not c.dead:
            c.extra |= {"hexproof", "indestructible"}
    p.prevent_turn = p.now
    on_cast(p, card, step, e)
    if fodder is not None:
        e["events"].append(i18n.t("{p}: {card_name} (opfert {fodder_card_name})", p=i18n.t(p.name), card_name=card.name, fodder_card_name=fodder.card.name))
    else:
        e["events"].append(i18n.t("{p}: {card_name}", p=i18n.t(p.name), card_name=card.name))
    if card in p.hand:  # alternative Kosten: nicht ueber _cast_from_open
        p.hand.remove(card)
    if not card.sac_creature_cost:  # Flare in den Friedhof (The Needs of the Many wird exiliert)
        p.graveyard.append(card)
    bury((p,), e)
    return True


def respond_to_attack(dfn, att, attackers, e, step):
    """Der Verteidiger reagiert auf die Angreifer: Removal-Instants auf den gefaehrlichsten Angreifer, Flash-Kreaturen
    fuer einen guten Block oder gegen Lethal. Gibt die verbleibenden Angreifer zurueck."""
    dfn.under_attack = bool(attackers)  # bis zum Rundenende (cleanup)
    if any(c.needs_many for c in dfn.hand):  # The Needs of the Many gegen einen toedlichen Angriff
        live = [a for a in attackers if a in att.creatures and not a.dead and not a.locked]
        home = [b for b in dfn.creatures if not b.dead and not b.tapped]
        if live and max_through(live, home) >= dfn.life:
            needs_cast(dfn, e, step)
    while True:
        alive = [a for a in attackers if a in att.creatures and not a.dead and not a.locked]
        options = []
        for card, alts, rc, is_spell, zone in instant_removals(dfn):
            if not _payable(dfn, alts):
                continue
            spec = rc.removal
            if spec[0] in ("sweep", "sweep_damage", "edict"):
                continue
            targets = [a for a in valid_targets(spec, dfn, att) if a in alive]
            if targets:
                options.append((danger(max(targets, key=danger)), card, max(targets, key=danger), alts, rc, is_spell,
                                zone))
        if not options:
            break
        _d, card, target, alts, rc, is_spell, zone = max(options, key=lambda o: (o[0], -o[1].mv))
        if _use_removal(dfn, card, alts, is_spell, step, e, zone, att, rc, target=target):
            cast_removal(rc, dfn, att, e, step, target=target)
    alive = [a for a in attackers if a in att.creatures and not a.dead and not a.locked]
    for card in [c for c in dfn.hand if _combat_flash_removal(c)]:  # Saavik: nur mit einem Angreifer, der stirbt
        if not alive or not affordable(dfn, card) or not legend_ok(dfn, card):
            continue
        if not any(t in alive for t in valid_targets(card.removal, dfn, att)):
            continue
        _cast_from_open(dfn, card)
        if try_counter(dfn, card, step, e):
            dfn.graveyard.append(card)
            on_cast(dfn, card, step, e)
            continue
        new = Creature(card, step)
        dfn.creatures.append(new)
        e["events"].append(i18n.t("{dfn}: {card_name} mit Flash gegen einen Angreifer", dfn=i18n.t(dfn.name), card_name=card.name))
        on_cast(dfn, card, step, e)
        creature_enters(dfn, new, step, e, att)
        alive = [a for a in attackers if a in att.creatures and not a.dead and not a.locked]
    for card in sorted([c for c in dfn.hand if c.flash and c.is_creature], key=lambda c: -c.mv):
        if not affordable(dfn, card) or not legend_ok(dfn, card):
            continue
        new = Creature(card, step)
        if card.etb_grant and not card.etb_grant_plain:  # Teyo, Diamondblade Mage: Marke und Deathtouch auf sich selbst
            new.gy, new.ctl = dfn.graveyard, dfn
            new.extra |= set(card.etb_grant)
            new.bonus += 1
        blockers = [b for b in dfn.creatures if not b.tapped and not b.dead]
        lethal = max_through(alive, blockers) >= dfn.life and max_through(alive, blockers + [new]) < dfn.life
        good = any(can_block(new, a) and outcome(a, [new]) == (True, [False]) for a in alive)
        if card.etb_grant and "deathtouch" in card.etb_grant:  # auch ein Tausch gegen einen gefaehrlicheren Angreifer
            good = good or any(can_block(new, a) and outcome(a, [new])[0] and danger(a) > danger(new) for a in alive)
        if lethal or good:
            if card.etb_grant and not card.etb_grant_plain:
                dfn.grant_target = "done"
            _cast_from_open(dfn, card)
            if try_counter(dfn, card, step, e):
                dfn.graveyard.append(card)
                on_cast(dfn, card, step, e)
                continue
            dfn.creatures.append(new)
            e["events"].append(i18n.t("{dfn}: {card_name} mit Flash als Blocker", dfn=i18n.t(dfn.name), card_name=card.name))
            if card.treasure:
                dfn.treasures += card.treasure
            on_cast(dfn, card, step, e)
            creature_enters(dfn, new, step, e, att)
    return alive


def decree_cycle(p, opp, step, e):
    """SDS Decree of Pain cyceln ("all creatures get -2/-2 until end of turn", 702.29): nur, wenn es mindestens zwei
    gegnerische Kreaturen toetet und dabei mehr Manawert beim Gegner als bei uns. Auch Unzerstoerbare sterben (Toughness
    0, 704.5f). Gibt True zurueck, wenn gecycelt."""
    card = next((c for c in p.hand if c.cycle_sweep and c.cycling and _payable(p, c.cycling)), None)
    if card is None or opp is None:
        return False
    n = card.cycle_sweep

    def dies(c):
        return not c.dead and c.toughness - c.damage <= n

    theirs, ours = [c for c in opp.creatures if dies(c)], [c for c in p.creatures if dies(c)]
    if len(theirs) < 2 or sum(c.card.mv for c in theirs) <= sum(c.card.mv for c in ours):
        return False
    _pay_open(p, card.cycling)
    p.hand.remove(card)
    p.graveyard.append(card)
    e["events"].append(i18n.t("{p}: {card_name} gecycelt – alle Kreaturen −{n}/−{n}", p=i18n.t(p.name),
                              card_name=card.name, n=n))
    discarded(p, e, [card])
    _draw(p)
    for c in p.creatures + opp.creatures:
        if not c.dead:
            c.pump -= n
            c.tpump -= n
    bury((p, opp), e)
    return True


def phase_in(p, e):
    """Einzeln ausgephaste Kreaturen von p phasen in seinem Untap ein (702.26a): dasselbe Objekt, ohne Betreten."""
    if p.phased_single:
        back, p.phased_single = p.phased_single, []
        p.creatures.extend(back)
        e["events"].append(i18n.t("{p}: {n} Kreatur(en) phasen ein", p=i18n.t(p.name), n=len(back)))


def gates_phase(me, opp, land, e):
    """SDS Talon Gates beim Betreten: die gefaehrlichste gegnerische Kreatur phast aus (kein Hexproof, Ward
    bezahlbar); sie fehlt damit bis zum naechsten Untap ihres Kontrolleurs als Blocker."""
    cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(me, c)]
    if not cands:
        return
    c = max(cands, key=danger)
    if not pay_ward(me, c, e):
        return
    opp.creatures.remove(c)
    opp.phased_single.append(c)
    e["events"].append(i18n.t("{me}: {land_name} – {c_card_name} phast aus", me=i18n.t(me.name), land_name=land.name,
                              c_card_name=c.card.name))


def gates_from_hand(dfn, act, step, e):
    """SDS Talon Gates ({4}: aus der Hand aufs Feld, kein Landdrop) mit offenem Mana am Ende des gegnerischen Zugs:
    die ausgephaste Kreatur fehlt dem Gegner dann in unserem ganzen Zug."""
    card = next((c for c in dfn.hand if c.hand_land and _payable(dfn, c.hand_land)), None)
    if card is None:
        return False
    _pay_open(dfn, card.hand_land)
    dfn.hand.remove(card)
    dfn.lands.append(card)
    e["events"].append(i18n.t("{dfn}: {card_name} aus der Hand aufs Feld", dfn=i18n.t(dfn.name), card_name=card.name))
    on_land(dfn, act, card, step, e, with_mana=False)
    return True


def shizo_fear(me, opp, step, e):
    """SDS Shizo vor dem Angriff: Fear fuer die staerkste eigene legendaere Kreatur, die angreifen kann, die ein
    ungetappter Gegner blocken koennte, aber keine schwarze oder Artefaktkreatur ({B} und Shizos Tap)."""
    for land in [x for x in me.lands if x.fear_legendary]:
        cost = tuple((g + 1, cols) for g, cols in land.fear_legendary)
        if not _payable(me, cost):
            return
        blockers = [b for b in opp.creatures if not b.dead and not b.tapped]
        cands = [c for c in me.creatures if not c.dead and c.card.legendary and not c.has("fear")
                 and can_attack(c, step)]
        cands = [c for c in cands if any(can_block(b, c) for b in blockers)
                 and not any(can_block(b, c) for b in blockers
                             if b.card.is_artifact or "B" in colors_of_alts(b.card.alts))]
        if not cands:
            return
        pick = max(cands, key=lambda c: (c.dmg, c.card.mv))
        _pay_open(me, cost)
        pick.extra.add("fear")
        e["events"].append(i18n.t("{me}: {land_name} – {c_card_name} bekommt Fear", me=i18n.t(me.name),
                                  land_name=land.name, c_card_name=pick.card.name))


def minamo_untap(me, opp, e):
    """SDS Minamo am Ende des eigenen Zugs: eine getappte eigene legendaere Kreatur enttappen ({U} und Minamos Tap),
    damit sie im Zug des Gegners blocken kann - nur, wenn der Gegner Kreaturen hat; die mit der hoechsten Toughness."""
    for land in [x for x in me.lands if x.untap_legendary]:
        cost = tuple((g + 1, cols) for g, cols in land.untap_legendary)
        cands = [c for c in me.creatures if not c.dead and c.tapped and c.card.legendary and not c.locked
                 and not c.stun]
        if not cands or not any(not c.dead for c in opp.creatures) or not _payable(me, cost):
            return
        pick = max(cands, key=lambda c: (c.toughness, c.power, c.card.mv))
        _pay_open(me, cost)
        pick.tapped = False
        e["events"].append(i18n.t("{me}: {land_name} enttappt {c_card_name}", me=i18n.t(me.name), land_name=land.name,
                                  c_card_name=pick.card.name))


def ritual_mana(me, spells, pool, has_creature, step, e):
    """SOS Seething Song als Prepared-Kopie (Blazing Firesinger): nur in der eigenen Main Phase und nur, wenn wir mit dem
    Ritual-Mana in dieser Runde mehr wirken koennen als ohne. Gibt den Pool zurueck."""
    for src in [c for c in me.creatures if c.prepared and not c.dead and c.card.prepared[1].ritual_mana]:
        copy = src.card.prepared[1]
        rest = pay(list(pool), _alts(me, copy))
        if rest is None:
            continue
        trial = list(rest) + list(copy.ritual_mana)
        if best_cast_reduced(spells, land_key(trial), has_creature, True)[0] \
                <= best_cast_reduced(spells, land_key(pool), has_creature, True)[0]:
            continue
        src.prepared = False
        pool = trial
        me.cast_count += 1
        e["events"].append(i18n.t("{me}: wirkt {card_name} (Kopie) – {n} Mana", me=i18n.t(me.name), card_name=copy.name,
                                  n=len(copy.ritual_mana)))
        on_cast(me, copy, step, e)
    return pool


def hall_mana(me, spells, pool, has_creature, e):
    """SOS Great Hall of the Biblioplex: frei nur {C}; "{T}, Pay 1 life: any color" nur fuer Instants und Sorceries -
    je Great Hall wird ihre {C}-Einheit zu jeder Farbe, wenn dadurch mehr Instants/Sorceries wirkbar sind (1 Leben)."""
    inst = [c for c in spells if getattr(c, "is_instant_sorcery", False)]
    for _land in [x for x in me.lands if x.hall_instsorc]:
        if ("C",) not in pool or not inst or me.life <= 1:
            break
        trial = list(pool)
        trial.remove(("C",))
        trial.append(ANY_COLOR)
        if best_cast_reduced(inst, land_key(trial), has_creature, True)[0] \
                <= best_cast_reduced(inst, land_key(pool), has_creature, True)[0]:
            break
        pool = trial
        me.life -= 1
        e["events"].append(i18n.t("{me}: Great Hall – Mana jeder Farbe (1 Leben)", me=i18n.t(me.name)))
    return pool


def land_surveils(p, e):
    """SOS-Tri-Laender ("{2}{X}{Y}, {T}: Surveil 1") am Ende des gegnerischen Zugs mit dem uebrigen Mana; das Land
    selbst muss dafuer noch ungetappt sein (seine Einheit im offenen Mana)."""
    for land in [x for x in p.lands if x.land_surveil]:
        unit = tuple(land.land_colors)
        if unit not in p.open or not p.library:
            continue
        rest = list(p.open)
        rest.remove(unit)
        left = pay(rest, land.land_surveil)
        if left is None:
            continue
        p.open = left
        surveil_cards(p, [1], e, land.name)


def fetch_basic(me, opp, land, step, e):
    """SOS Terramorphic Expanse: sofort opfern, ein Basic Land der Farbe, die der Hand am meisten fehlt, getappt aufs
    Feld (701.23, dann mischen). Gibt das Mana weiterer Landfall-Ausloeser zurueck."""
    basics = [c for c in me.library if c.is_basic]
    if not basics or land not in me.lands:
        return []
    have = {col for x in me.lands if x is not land for col in x.land_colors}
    need = Counter(col for c in me.hand if not c.is_land for _g, cols in c.alts[:1] for col, n in cols
                   for _ in range(n) if col not in have)
    pick = max(basics, key=lambda b: (sum(need[col] for col in b.land_colors), -basics.index(b)))
    me.lands.remove(land)
    me.graveyard.append(land)
    me.library.remove(pick)
    random.shuffle(me.library)
    me.lands.append(pick)
    e["events"].append(i18n.t("{me}: {land_name} – {pick_name} getappt", me=i18n.t(me.name), land_name=land.name,
                              pick_name=pick.name))
    return on_land(me, opp, pick, step, e, with_mana=False)


def tower_mana(me, spells, pool, has_creature, e):
    """SDS Phyrexian Tower: statt {C} eine Kreatur opfern fuer {B}{B} - nur einen kleinen Kreatur-Token (Staerke
    hoechstens 1, nicht angreifend), und nur, wenn es in dieser Runde mehr ermoeglicht. Gibt den Pool zurueck."""
    for land in [x for x in me.lands if x.tower_sac_mana]:
        unit = tuple(land.land_colors)
        fodder = [c for c in me.creatures if not c.dead and c.card.is_token and c.power <= 1 and not c.attacked]
        if unit not in pool or not fodder:
            continue
        trial = list(pool)
        trial.remove(unit)
        trial += list(land.tower_sac_mana)
        if best_cast_reduced(spells, land_key(trial), has_creature, True)[0] \
                <= best_cast_reduced(spells, land_key(pool), has_creature, True)[0]:
            continue
        pick = min(fodder, key=lambda c: (c.power, c.toughness))
        pick.dead = True
        pool = trial
        e["events"].append(i18n.t("{me}: {land_name} – opfert {c_card_name}", me=i18n.t(me.name), land_name=land.name,
                                  c_card_name=pick.card.name))
        bury((me,), e)
    return pool


def end_step_instants(dfn, act, e, step):
    """Am Ende des Zugs von act nutzt dfn sein offenes Mana: Removal auf die gefaehrlichste Kreatur, Flash-Kreaturen,
    sonstige Instants (z. B. Ziehen), danach Landcycling mit dem Rest. Kampftricks bleiben auf der Hand."""
    for card, alts, rc, is_spell, zone in sorted(instant_removals(dfn), key=lambda o: o[0].mv):
        if card not in _zone(dfn, zone) or not _payable(dfn, alts) \
                or not has_target(rc, dfn, act):
            continue
        if rc.removal[3] and choose_target(rc.removal, dfn, act) is None and act.life > _amount(rc.removal, dfn):
            continue  # "any target" am Endstep nur gegen eine Kreatur oder als Lethal
        if _use_removal(dfn, card, alts, is_spell, step, e, zone, act, rc):
            cast_removal(rc, dfn, act, e, step)
    decree_cycle(dfn, act, step, e)
    gates_from_hand(dfn, act, step, e)
    for card in sorted([c for c in dfn.hand if c.flash and not _combat_flash_removal(c)], key=lambda c: -c.mv):
        if card in dfn.hand and legend_ok(dfn, card) and _cast_from_open(dfn, card):
            e["events"].append(i18n.t("{dfn}: {card_name} mit Flash am Ende des Zugs", dfn=i18n.t(dfn.name), card_name=card.name))
            _resolve(dfn, act, card, step, e)
            if card in dfn.graveyard and not card.is_instant_sorcery:
                dfn.graveyard.remove(card)
    flashbacks = [c for c in dfn.graveyard if c.flashback and c.is_instant and not c.removal and not _trick_atoms(c)]
    for card in sorted([c for c in dfn.hand if c.is_instant and c.choices], key=lambda c: -c.mv):
        if card not in dfn.hand:
            continue
        values = [(mode_value(dfn, act, sub, step, end_step=True), i) for i, sub in enumerate(card.choices[1])]
        best = max(values) if values else ((0,), 0)
        if best[0] <= (0,) or best[0][0] >= 5:  # Removal und Lethal laufen ueber die Removal-Wege
            continue
        if _cast_from_open(dfn, card):
            e["events"].append(i18n.t("{dfn}: {card_name} am Ende des Zugs", dfn=i18n.t(dfn.name), card_name=card.name))
            _resolve(dfn, act, card, step, e, modes=[card.choices[1][best[1]]])
    for card in sorted([c for c in dfn.hand if c.is_instant and not c.removal and not _trick_atoms(c)
                        and not c.choices and not c.counter], key=lambda c: -c.mv):
        if card.pw_tutor and tutor_pick(dfn) is None:
            continue
        if card.life_tokens is not None and dfn.gained < 2:  # Germinate Recruits erst ab X = 2
            continue
        if card.x_regrowth and not (gy_candidates(dfn, "instsorc") and len(dfn.open) >= 3):
            continue  # Divergent Equation erst mit X >= 1
        if card.fractal_drawn and dfn.drawn - dfn.drawn_mark < 1:
            continue  # Fractal Anomaly: ohne gezogene Karte stirbt das 0/0-Token
        if card.flashback_grant and flashback_pick(dfn, act, card, instant_only=True) is None:
            continue  # Flashback: ausserhalb der eigenen Main Phase nur Instants
        if card in dfn.hand and reanimate_ok(dfn, card) and _cast_from_open(dfn, card):
            e["events"].append(i18n.t("{dfn}: {card_name} am Ende des Zugs", dfn=i18n.t(dfn.name), card_name=card.name))
            _resolve(dfn, act, card, step, e)
    sos_end_step(dfn, act, step, e)
    for card in sorted(flashbacks, key=lambda c: -c.mv):  # nur Karten, die schon vorher im Friedhof lagen
        if card not in dfn.graveyard or not reanimate_ok(dfn, card):
            continue
        if card.flashback_discard and not [c for c in dfn.hand]:
            continue  # Zusatzkosten: eine Karte abwerfen
        if not _pay_open(dfn, _flashback_version(dfn, card).alts):
            continue
        dfn.graveyard.remove(card)
        if card.flashback_discard:
            gone = choose_discard(dfn)
            dfn.hand.remove(gone)
            dfn.graveyard.append(gone)
            e["events"].append(i18n.t("{dfn}: wirft {gone_name} ab (Flashback)", dfn=i18n.t(dfn.name), gone_name=gone.name))
            discarded(dfn, e)
        e["events"].append(i18n.t("{dfn}: {card_name} per Flashback am Ende des Zugs", dfn=i18n.t(dfn.name), card_name=card.name))
        _resolve(dfn, act, card._replace(draws=card.alt_draws) if card.alt_draws else card, step, e, to_exile=True)
    end_step_cycling(dfn, e)
    lasting_abilities(dfn, act, step, e, own_turn=False, mode="rest")
    drivnod_counter(dfn, e)
    galina_steal(dfn, act, step, e)
    tap_artifact_abilities(dfn, e)
    draw_abilities(dfn, e)
    gy_draws(dfn, e)
    gy_bottom_abilities(dfn, act, e)
    land_surveils(dfn, e)
    end_step_abilities(dfn, e, step)
    legend_discard_draw(dfn, e)
    twin_activate(dfn, act, step, e, end_step=True)


def gy_draws(p, e):
    """Am Ende des gegnerischen Zugs: Ziehen aus dem Friedhof mit freiem Mana (Seasoned Cryomancer: {3}{U}{U},
    Karte exilieren, zwei ziehen)."""
    for card in list(dict.fromkeys(p.graveyard)):
        if card.gy_draw_loss and p.life - card.gy_draw_loss <= 5:  # Relentless Drednok: nicht unter 6 Leben
            continue
        if card.gy_draw and card in p.graveyard and _pay_open(p, card.gy_draw[0]):
            p.graveyard.remove(card)
            _draw(p, card.gy_draw[1])
            p.life -= card.gy_draw_loss
            e["events"].append(i18n.t("{p}: exiliert {card_name} aus dem Friedhof und zieht {x3}", p=i18n.t(p.name), card_name=card.name, x3=card.gy_draw[1]))


def _gy_worth(c):
    """Wie nuetzlich eine Karte im Friedhof ist (kleiner = eher weg): Laender, dann Instants/Sorceries ohne Nutzen im
    Friedhof, dann der Rest nach Manawert; Karten mit eigener Friedhofs-Faehigkeit zuletzt."""
    useful = bool(c.gy_ability or c.gy_draw or c.gy_cast or c.flashback or c.gy_return or c.gy_bottom_life or c.phoenix)
    return (useful, not c.is_land, not c.is_instant_sorcery, c.mv, c.name)


_REANIMATORS = ("cauldron_reanimate", "exhaust_reanimate", "infusion_reanimate", "overflow_cast")


def gy_hate_pick(opp):
    """SOS Sundering Archaic: die Karte im Friedhof des Gegners, die er noch nutzen kann (Flashback, Friedhofs-
    Faehigkeit, aus dem Friedhof wirkbar, Phoenix), die wertvollste zuerst; sonst seine beste Kreaturenkarte, wenn er
    sichtbar etwas zum Reanimieren auf dem Feld hat. None, wenn nichts lohnt."""
    useful = [c for c in opp.graveyard if _gy_worth(c)[0]]
    if useful:
        return max(useful, key=lambda c: (c.mv, c.name))
    sources = [c.card for c in opp.creatures if not c.dead] + [x for x in opp.perms if isinstance(x, Card)]
    if any(getattr(src, f) for src in sources for f in _REANIMATORS):
        creatures = [c for c in opp.graveyard if c.is_creature]
        if creatures:
            return max(creatures, key=lambda c: (c.mv, c.power, c.name))
    return None


def gy_bottom_abilities(p, opp, e):
    """Am Ende des gegnerischen Zugs mit uebrigem Mana: Daniels (sich unter die Bibliothek, Leben) und Cybernetic
    Specialist (die unnuetzeste Friedhofskarte unter die Bibliothek), dieser nur, wenn danach ein eigener Ausloeser
    "cards leave your graveyard" ausloesen kann."""
    for card in list(dict.fromkeys(p.graveyard)):
        if card.gy_bottom_life and card in p.graveyard and _pay_open(p, card.gy_bottom_life[0], treasure=False):
            p.graveyard.remove(card)
            p.library.append(card)
            gain_life(p, card.gy_bottom_life[1])
            e["events"].append(i18n.t("{p}: {card_name} aus dem Friedhof unter die Bibliothek", p=i18n.t(p.name), card_name=card.name))
    for src in [c for c in p.creatures if c.card.gy_hate_bottom and not c.dead]:  # SOS Sundering Archaic
        while opp is not None:
            pick = gy_hate_pick(opp)
            if pick is None or not _pay_open(p, src.card.gy_hate_bottom, treasure=False):
                break
            opp.graveyard.remove(pick)
            opp.library.append(pick)
            e["events"].append(i18n.t("{p}: {src_card_name} – {pick_name} von {opp} unter die Bibliothek", p=i18n.t(p.name),
                                      src_card_name=src.card.name, pick_name=pick.name, opp=i18n.t(opp.name)))
    watchers = [c for c in p.creatures if c.card.gy_leave and not c.dead
                and not (c.card.gy_leave[2] and c.once.get("gy_leave") == p.now)]
    for src in [c for c in p.creatures if c.card.gy_bottom_ability and not c.dead and not c.tapped]:
        if not watchers or not p.graveyard:
            break
        if not _pay_open(p, src.card.gy_bottom_ability, treasure=False):
            continue
        src.tapped = True
        pick = min(p.graveyard, key=_gy_worth)
        p.graveyard.remove(pick)
        p.library.append(pick)
        e["events"].append(i18n.t("{p}: {src_card_name} – {pick_name} unter die Bibliothek", p=i18n.t(p.name), src_card_name=src.card.name, pick_name=pick.name))
        bury((p,) + ((opp,) if opp is not None else ()), e)
        watchers = [c for c in watchers if not (c.card.gy_leave[2] and c.once.get("gy_leave") == p.now)]


def combat_exile_counters(p, step, e):
    """Sylvia Tilly zu Beginn des eigenen Kampfs: mit freiem Mana die unnuetzeste Friedhofskarte exilieren, eine
    +1/+1-Marke auf die beste eigene Angreiferin."""
    for src in [c for c in p.creatures if c.card.combat_exile_counter and not c.dead]:
        alts = src.card.combat_exile_counter
        need = min(g + sum(n for _c, n in cols) for g, cols in alts)
        if not p.graveyard or free_units(p) < need or not _pay_open(p, alts, treasure=False):
            continue
        pick = min(p.graveyard, key=_gy_worth)
        p.graveyard.remove(pick)
        target = buff_target(p, step)
        if target is not None:
            target.bonus += 1
        e["events"].append(i18n.t("{p}: {src_card_name} exiliert {pick_name}", p=i18n.t(p.name), src_card_name=src.card.name, pick_name=pick.name)
                           + (i18n.t(" – Marke auf {target_card_name}", target_card_name=target.card.name) if target is not None else ""))


def confidant_end_step(p, e):
    """Enlightened Confidant: nach Lebensgewinn in diesem Zug Surveil 1; eine abgelegte Karte mit Manawert hoechstens
    dem gewonnenen Leben kommt auf die Hand."""
    for c in p.creatures:
        if not c.card.confidant or c.dead or p.gained <= 0 or not p.library:
            continue
        mark_surveil(p, e)
        for card in surveil(p.library, 1, p.hand, p.lands):
            if card.mv <= p.gained:
                p.hand.append(card)
                e["events"].append(i18n.t("{p}: {c_card_name} – Surveil 1, {card_name} auf die Hand", p=i18n.t(p.name), c_card_name=c.card.name, card_name=card.name))
            else:
                p.graveyard.append(card)


def tap_artifact_abilities(p, e):
    """Am Ende des gegnerischen Zugs: "Tap N untapped artifacts you control" (Tenured Tethermage) mit Artefakten, die
    nicht mehr gebraucht werden: offenes Mana von Artefakt-Token und ungetappte Artefaktkreaturen."""
    artifact_units = [u for card in p.perms if card.is_artifact for u in card.mana_src]
    for c in list(p.creatures):
        if not c.card.tap_artifacts or c.dead:
            continue
        n, atoms = c.card.tap_artifacts
        for _round in range(10):
            units = [u for u in p.open if u in artifact_units]
            free_units = min(len(units), len(artifact_units))
            creatures = [x for x in p.creatures if x.card.is_artifact and not x.tapped and not x.dead]
            if free_units + len(creatures) < n:
                break
            take = min(free_units, n)
            for u in units[:take]:
                p.open.remove(u)
                artifact_units.remove(u)
            for x in creatures[:n - take]:
                x.tapped = True
            apply_ability(p, c, ((), 0, False, "instant", atoms), None, e)
            e["events"].append(i18n.t("{p}: {c_card_name} tappt {n} Artefakte", p=i18n.t(p.name), c_card_name=c.card.name, n=n))


def end_step_cycling(p, e):
    """Landcycling am Ende des gegnerischen Zugs mit uebrigem offenem Mana (ohne Treasure): solange Laender auf Feld
    und Hand unter CYCLE_CAP liegen, die Karte naechste Runde nicht ohnehin spielbar ist und es nicht die letzte
    Karte auf der Hand ist."""
    while True:
        hand_lands = [c for c in p.hand if c.is_land]
        if len(p.lands) + len(hand_lands) >= CYCLE_CAP:
            return
        next_pool = [c.land_colors for c in p.lands] + ([hand_lands[0].land_colors] if hand_lands else [])
        spells = [c for c in p.hand if not c.is_land]
        done = False
        for cycler in sorted({c for c in spells if c.cycle_alts}, key=lambda c: (c.cycle_mv, c.name)):
            if len(p.hand) <= 1 or pay(next_pool, cycler.alts) is not None:
                continue
            plan = plan_cycle(cycler, list(p.open), spells, p.lands, p.library, hand_lands, False,
                              bool(p.creatures), True)
            if not plan:
                continue
            rem, cand = plan
            do_cycle(p.hand, p.library, cycler, cand, graveyard=p.graveyard)
            p.open = rem
            _cycle_event(p, cycler, cand, e, i18n.t("Ende des gegnerischen Zugs"))
            done = True
            break
        if not done:
            return


# ---------------------------------------------------------------------------------------------------------------------
# Aktivierbare Faehigkeiten (Card.abilities): Pumps, Schluesselwoerter, Marken, Empower
# ---------------------------------------------------------------------------------------------------------------------

def _speed_ok(ab, own_turn, main):
    if ab[3] == "sorcery":
        return own_turn and main
    if ab[3] == "own_turn":
        return own_turn
    return True


def ability_sources(p, step, own_turn, main=False):
    """Aktivierbare Faehigkeiten von p: [(Kreatur oder None, Faehigkeit)]. Tap-Faehigkeiten nur von ungetappten
    Kreaturen, die seit Beginn des letzten eigenen Zugs da sind (oder Haste, 302.6)."""
    out = []
    for c in p.creatures:
        if c.dead:
            continue
        snw = snw_atom(c.card, "ability_discount") if c.card.snw else None
        if snw and snw[1] and c.once.get("snw_ability") == p.now:  # "Activate only once each turn"
            continue
        for ab in c.card.abilities:
            if not _speed_ok(ab, own_turn, main):
                continue
            if ab[2] and not tap_ready(p, c):  # 302.6
                continue
            if any(a[0] == "uncounter" and c.bonus < a[1] for a in ab[4]):  # SDS Mikaeus: Kosten eine Marke
                continue
            if snw:  # Strange new worlds: kostet {X} weniger
                ab = (reduce_costs(ab[0], snw_x(p)),) + tuple(ab[1:])
            out.append((c, ab))
    for card in p.perms:
        for ab in card.abilities:
            if _speed_ok(ab, own_turn, main) and not ab[2] and not any(a[-1] == "self" for a in ab[4]):
                out.append((None, ab))
    return out


def _kinds(ab):
    return {a[0] for a in ab[4]}


def _is_target_scope(scope):
    return scope in ("target", "nonlegendary", "target_counter") or str(scope).startswith("pow_le_")


def _needs_target(ab):
    return any(len(a) > 2 and _is_target_scope(a[-1]) for a in ab[4])


def _targets(p, src, ab, pool=None):
    if not _needs_target(ab):
        return [None]
    cands = [c for c in (pool if pool is not None else p.creatures) if not c.dead and c in p.creatures]
    scopes = [a[-1] for a in ab[4] if len(a) > 2]
    if "nonlegendary" in scopes:
        cands = [c for c in cands if not c.card.legendary]
    if "target_counter" in scopes:  # Tomik: Kreatur mit +1/+1-Marke
        cands = [c for c in cands if c.bonus > 0]
    for sc in scopes:
        if str(sc).startswith("pow_le_"):  # Eardrum Rattler: eine andere Kreatur mit Power hoechstens N
            cands = [c for c in cands if c is not src and c.power <= int(sc[7:])]
    return cands


def artifact_count(p):
    """Artefakte unter unserer Kontrolle: Artefaktkreaturen, Artefakt-Permanents (Heartwood ...) und Treasure."""
    return (sum(1 for c in p.creatures if c.card.is_artifact and not c.dead)
            + sum(1 for c in p.perms if c.is_artifact) + p.treasures + p.clues)


def _snapshot(p):
    return [(c, c.pump, c.tpump, c.bonus, set(c.extra)) for c in p.creatures]


def _restore(snap):
    for c, pu, tp, bo, ex in snap:
        c.pump, c.tpump, c.bonus, c.extra = pu, tp, bo, ex


def apply_ability(p, src, ab, target, e=None, gy=None):
    """Wirkung einer Faehigkeit (src: Quelle, target: gewaehltes Ziel, gy: Karte aus dem Friedhof). Gibt False zurueck,
    wenn sie nichts bewirkt."""
    did = False
    for atom in ab[4]:
        kind = atom[0]
        if kind == "return":  # Karte aus dem Friedhof auf die Hand (Marwyn, Theoretical Necromancer)
            cands = gy_candidates(p, atom[1], exclude=gy if atom[3] else None)
            if not cands:
                continue
            if e is not None:
                pick = _best_from_gy(p, cands)
                p.graveyard.remove(pick)
                put_back(p, pick, atom[2], p.now, e, p.opponent)
            did = True
            continue
        if kind == "return_self":  # die Karte selbst aus dem Friedhof (Blessed Ghoul, Gallia, Grim Repriser)
            if e is not None and gy is not None:
                if atom[4] in ("exile_creature", "exile_instsorc"):  # SOS Postmortem Professor: Instant/Sorcery
                    others = gy_candidates(p, "creature" if atom[4] == "exile_creature" else "instsorc")
                    p.graveyard.remove(min(others, key=lambda c: (c.mv, c.power, c.name)))
                put_back(p, gy, atom[1], p.now, e, p.opponent, tapped=atom[2], counters=atom[3],
                         finality=gy.finality)
            did = True
            continue
        if kind == "empower":
            if e is not None:
                _jace_add(p, atom[1], e)
            else:
                p.jace.add(atom[1])
            did = True
            continue
        if kind == "surveil":
            if e is not None:
                surveil_cards(p, [atom[1]], e, i18n.t("Fähigkeit"))
            did = True
            continue
        if kind == "life":  # SOS Stone Docent
            if e is not None:
                gain_life(p, atom[1])
            did = True
            continue
        if kind == "token":
            if e is not None:
                make_tokens(p, [atom[1:]], p.now, e, p.opponent, src.card.name if src is not None else i18n.t("Fähigkeit"))
            did = True
            continue
        if kind in SDS_D_KINDS:  # SDS Paket D: Kenrith, Loot, beide Sisays
            did = sds_d_effect(p, src, atom, e) or did
            continue
        scope = atom[-1]
        if kind == "uncounter":  # SDS Mikaeus: Kosten (Marke von der Quelle entfernen), bewirkt allein nichts
            if src is not None:
                src.bonus -= atom[1]
            continue
        if scope == "all":
            hit = [c for c in p.creatures if not c.dead]
        elif scope == "every":  # SDS Kenrith: alle Kreaturen (die des Gegners nur im echten Spiel, nicht beim Probieren)
            hit = [c for c in p.creatures if not c.dead]
            if e is not None and p.opponent is not None:
                hit += [c for c in p.opponent.creatures if not c.dead]
        elif scope == "others":  # SDS Mikaeus: jede andere eigene Kreatur
            hit = [c for c in p.creatures if not c.dead and c is not src]
        elif scope == "countered":
            hit = [c for c in p.creatures if not c.dead and c.bonus > 0]
        elif scope == "self":
            hit = [src] if src is not None and not src.dead else []
        else:
            hit = [target] if target is not None else []
        for c in hit:
            if kind == "pump":
                c.pump += artifact_count(p) if atom[1] == "artifacts" else atom[1]  # Pia: X = Artefakte
                c.tpump += atom[2]
            elif kind == "grant":
                c.extra |= set(atom[1])
            elif kind == "counter":
                c.bonus += atom[1]
            elif kind == "double":  # SDS Bristly Bill: +1/+1-Marken verdoppeln (701.10e)
                if c.bonus <= 0:
                    continue
                c.bonus += c.bonus
            did = True
    return did


SDS_D_KINDS = ("draw", "reanimate_gy", "dig_creature", "tutor_hand", "tutor_bf")


def sds_d_effect(p, src, atom, e):
    """SDS Paket D (Faehigkeiten): ("draw", n) - Kenrith, "target player" sind wir; ("reanimate_gy",) - Kenrith, nur
    eigene Kreaturenkarten (eine fremde kaeme unter die Kontrolle ihres Besitzers); ("dig_creature", n) - Loot;
    ("tutor_hand", "legendary") - Captain Sisay; ("tutor_bf", "legendary_lt_power") - Sisay, Weatherlight Captain.
    e None: nur pruefen, ob es etwas bewirkt (die Bibliothek darf beim Suchen angesehen werden, 701.23)."""
    kind = atom[0]
    if kind == "draw":
        if e is not None:
            _draw(p, atom[1])
            e["events"].append(i18n.t("{p}: zieht {n}", p=i18n.t(p.name), n=atom[1]))
        return bool(p.library)
    if kind == "reanimate_gy":
        cands = [c for c in gy_candidates(p, "creature") if legend_ok(p, c)]
        if cands and e is not None:
            pick = _best_from_gy(p, cands)
            p.graveyard.remove(pick)
            put_back(p, pick, "battlefield", p.now, e, p.opponent)
        return bool(cands)
    if kind == "dig_creature":  # Loot: oberste N ansehen, Kreatur mit MW <= Laender aufs Feld, Rest unten zufaellig
        if e is None:
            return bool(p.library)
        top, p.library = p.library[:atom[1]], p.library[atom[1]:]
        cands = [c for c in top if c.is_creature and c.mv <= len(p.lands) and legend_ok(p, c)]
        pick = max(cands, key=lambda c: (c.mv, c.power, c.name)) if cands else None
        if pick is not None:
            top.remove(pick)
        random.shuffle(top)
        p.library.extend(top)
        if pick is not None:
            put_back(p, pick, "battlefield", p.now, e, p.opponent, note=False)
            e["events"].append(i18n.t("{p}: {src} – {pick} aus der Bibliothek ins Spiel", p=i18n.t(p.name),
                                      src=src.card.name if src is not None else "", pick=pick.name))
        return True
    if kind == "tutor_hand":  # Captain Sisay: die teuerste legendaere Karte, die man bald wirken kann
        cands = [c for c in p.library if c.legendary]
        if cands and e is not None:
            pick = max(cands, key=lambda c: (c.mv <= len(p.lands) + 1, legend_ok(p, c), c.mv, c.name))
            p.library.remove(pick)
            random.shuffle(p.library)
            p.hand.append(pick)
            e["events"].append(i18n.t("{p}: {src} sucht {pick}", p=i18n.t(p.name),
                                      src=src.card.name if src is not None else "", pick=pick.name))
        return bool(cands)
    if kind == "tutor_bf":  # Sisay, Weatherlight Captain: legendaeres Permanent mit MW < Sisays Power aufs Feld
        power = src.power if src is not None else 0
        cands = [c for c in p.library if c.legendary and not c.is_instant_sorcery and c.mv < power and legend_ok(p, c)]
        if cands and e is not None:
            pick = max(cands, key=lambda c: (c.mv, c.power, c.name))
            p.library.remove(pick)
            random.shuffle(p.library)
            put_back(p, pick, "battlefield", p.now, e, p.opponent, note=False)
            e["events"].append(i18n.t("{p}: {src} – {pick} aus der Bibliothek ins Spiel", p=i18n.t(p.name),
                                      src=src.card.name if src is not None else "", pick=pick.name))
        return bool(cands)
    return False


def galina_steal(p, opp, step, e):
    """SDS Empress Galina: {U}{U}, {T}: die gefaehrlichste legendaere Kreatur des Gegners (kein Hexproof, Ward nur, wenn
    wir zahlen) wechselt dauerhaft zu uns - sobald es geht (eigene Main Phase vor dem Angriff, Ende des gegnerischen
    Zugs). Sie ist bei uns neu (302.6: Angriff erst, wenn wir sie seit Beginn unseres Zugs kontrollieren)."""
    if opp is None:
        return
    for g in [c for c in p.creatures if c.card.galina_steal and tap_ready(p, c)]:
        cands = [c for c in opp.creatures if not c.dead and c.card.legendary and not hexproof(c) and ward_ok(p, c)
                 and legend_ok(p, c.card)]
        if not cands or not _payable(p, g.card.galina_steal):
            return
        pick = max(cands, key=danger)
        if not pay_ward(p, pick, e):
            continue
        _pay_open(p, g.card.galina_steal)
        g.tapped = True
        opp.creatures.remove(pick)
        pick.owner = pick.owner or opp
        pick.ctl, pick.gy, pick.entered = p, p.graveyard, step
        p.creatures.append(pick)
        e["events"].append(i18n.t("{p}: {g} übernimmt {pick}", p=i18n.t(p.name), g=g.card.name, pick=pick.card.name))


def drivnod_counter(p, e):
    """SDS Drivnod: "{B/P}{B/P}, Exile three creature cards from your graveyard: Put an indestructible counter on
    Drivnod" - sobald es geht (eigene Main Phase vor dem Angriff, Ende des gegnerischen Zugs); jedes Phyrexian-Symbol
    mit freiem {B}, sonst mit 2 Leben (107.4f), solange danach noch mindestens 10 Leben bleiben. Exiliert werden die
    schwaechsten Kreaturenkarten; eine Marke reicht."""
    for c in p.creatures:
        spec = c.card.gy_indestructible
        if not spec or c.dead or c.once.get("indestructible_counter"):
            continue
        color, symbols, n = spec
        fodder = [g for g in p.graveyard if g.is_creature]
        if len(fodder) < n:
            continue
        mana = 0
        rest = list(p.open)
        for _ in range(symbols):
            left = pay(rest, ((0, ((color, 1),)),))
            if left is None or any(pay(left, need) is None for need in _reserved(p)):
                break
            rest, mana = left, mana + 1
        life = 2 * (symbols - mana)
        if life and p.life - life < 10:
            continue
        p.open = rest
        p.life -= life
        for g in sorted(fodder, key=lambda g: (g.mv, g.power, g.name))[:n]:
            p.graveyard.remove(g)
        c.once["indestructible_counter"] = True
        e["events"].append(i18n.t("{p}: {c_card_name} bekommt eine Indestructible-Marke", p=i18n.t(p.name),
                                  c_card_name=c.card.name) + (i18n.t(" (zahlt {n} Leben)", n=life) if life else ""))


def _reserved(p):
    """Karten der Hand, die mit dem offenen Mana bis zum naechsten eigenen Zug noch gespielt werden koennten:
    Instants, Flash-Karten und Landcycling (solange Laender fehlen) - je Karte die Kosten."""
    out = []
    lands = len(p.lands) + sum(c.is_land for c in p.hand)
    for c in p.hand:
        if (c.is_instant or c.flash) and c.alts and pay(p.open, c.alts) is not None:
            out.append(c.alts)
        elif c.cycle_alts and lands < CYCLE_CAP and pay(p.open, c.cycle_alts) is not None:
            out.append(c.cycle_alts)
    return out


def _pay_ability(p, alts, mode):
    """mode: "free" - nur freies Mana (danach bleibt jede vorher bezahlbare Instant-/Flash-/Cycling-Karte bezahlbar),
    "any" - offenes Mana und notfalls Treasure (Lethal, besserer Block), "rest" - offenes Mana ohne Treasure."""
    if mode == "free":
        rest = pay(p.open, alts)
        if rest is None or any(pay(rest, need) is None for need in _reserved(p)):
            return False
        p.open = rest
        return True
    return _pay_open(p, alts, treasure=(mode == "any"))


def _activate(p, src, ab, target, e, mode, gy=None):
    """Bezahlt und wirkt eine Faehigkeit; gy: Karte im Friedhof, die dafuer exiliert wird (Campus Crier)."""
    if not _pay_ability(p, ab[0], mode):
        return False
    if ab[2] and src is not None:
        src.tapped = True
    if src is not None and src.card.snw:
        src.once["snw_ability"] = p.now
    if gy is not None:
        p.graveyard.remove(gy)
    who = src.card.name if src is not None else (i18n.t("{gy_name} (aus dem Friedhof)", gy_name=gy.name) if gy is not None else i18n.t("Permanent"))
    e["events"].append(i18n.t("{p}: Fähigkeit von {who}", p=i18n.t(p.name), who=who) + (i18n.t(" auf {target_card_name}", target_card_name=target.card.name) if target is not None else ""))
    apply_ability(p, src, ab, target, e, gy)
    return True


def _ab_score(pairs, attacking, defender_life):
    """Bewertung eines Kampfs fuer Faehigkeiten: Kreaturen wie bei Kampftricks, dazu Schaden am Verteidiger
    (Angreifer: mehr ist besser, Verteidiger: weniger), Lifelink und Lethal."""
    copies = [(a.copy(), [b.copy() for b in bs]) for a, bs in pairs]
    res = resolve_combat(copies)
    score = 0
    for a, bs in copies:
        own, other = ([a], bs) if attacking else (bs, [a])
        score -= sum(10 * c.card.mv + c.power + c.toughness for c in own if c.dead)
        score += sum(10 * c.card.mv + c.power + c.toughness for c in other if c.dead)
    lethal = res["player"] >= defender_life
    if attacking:
        score += res["player"] + res["jace"] + res["lifelink_attacker"] + (1000 if lethal else 0)
    else:
        score += -res["player"] + res["lifelink_defender"] - (1000 if lethal else 0)
    return score, lethal


def combat_abilities(p, pairs, opp, e, step, attacking):
    """Pumps und Schluesselwoerter nach den Blockern. Angreifer: bei Lethal (auch mit Mana fuer Instants und Treasure),
    sonst nur mit freiem Mana, wenn es den Kampf verbessert (mehr Schaden, Kreatur ueberlebt, Blocker stirbt).
    Verteidiger: wenn der Block besser wird."""
    own = [a for a, _bs in pairs if not a.dead] if attacking else [b for _a, bs in pairs for b in bs if not b.dead]
    if not own:
        return
    defender_life = opp.life if attacking else p.life
    for _round in range(20):
        base, base_lethal = _ab_score(pairs, attacking, defender_life)
        options = []
        for src, ab in ability_sources(p, step, own_turn=attacking):
            if not _kinds(ab) & {"pump", "grant"}:
                continue
            if any(a[-1] == "self" for a in ab[4]) and src not in own:
                continue
            for target in _targets(p, src, ab, own):
                snap = _snapshot(p)
                apply_ability(p, src, ab, target)
                score, lethal = _ab_score(pairs, attacking, defender_life)
                _restore(snap)
                if score > base:
                    options.append((score - base, lethal and not base_lethal, src, ab, target))
        done = False
        for _gain, lethal, src, ab, target in sorted(options, key=lambda o: -o[0]):
            mode = "any" if (lethal or not attacking) else "free"
            if _activate(p, src, ab, target, e, mode):
                done = True
                break
        if not done:
            return


def _attack_value(me, opp, step):
    attackers = choose_attackers(me.creatures, opp.creatures, opp.life, me.life, step)
    return max_through(attackers, [b for b in opp.creatures if not b.tapped and not b.dead])


def lasting_abilities(p, opp, step, e, own_turn, mode):
    """Marken, Empower und Surveil (nur am Ende des gegnerischen Zugs): Marken zuerst (auf die gefaehrlichste passende
    Kreatur), dann Empower, dann Surveil. Dazu Faehigkeiten aus dem Friedhof (Campus Crier)."""
    rank = {"counter": 0, "return_self": 1, "return": 1, "token": 1, "empower": 2, "surveil": 3, "life": 3,
            "reanimate_gy": 1, "dig_creature": 1, "tutor_bf": 1, "tutor_hand": 2, "draw": 2}  # SDS Paket D
    for _round in range(10):
        sources = [(src, ab, None) for src, ab in ability_sources(p, step, own_turn, main=own_turn)]
        sources += [(None, (card.gy_ability[0], 0, False, "sorcery" if card.gy_ability_sorcery else "instant",
                            card.gy_ability[1]), card)
                    for card in dict.fromkeys(p.graveyard) if card.gy_ability]
        for card in dict.fromkeys(p.graveyard):
            if card.gy_return and _gy_return_ok(p, card):
                ret = card.gy_return
                sources.append((None, (ret[0], 0, False, "sorcery" if ret[5] == "sorcery" else "instant",
                                       (("return_self",) + ret[1:],)), card))
        options = []
        for src, ab, gy in sources:
            kinds = _kinds(ab)
            if "grant" in kinds and "token" in kinds:  # Token und danach Haste fuer alle (Ingris)
                kinds = kinds - {"grant"}
            if not kinds or not kinds <= set(rank):
                continue
            if gy is not None and ab[3] == "sorcery" and not own_turn:
                continue  # "Activate only as a sorcery" (Friedhof): nur in der eigenen Main Phase
            if "surveil" in kinds and ((own_turn and ab[3] != "sorcery") or not p.library):  # Hexerei: eigener Zug
                continue
            if "return" in kinds and not apply_ability(p, src, ab, None, None, gy):
                continue  # nichts Passendes im Friedhof
            if own_turn and gy is None and kinds & {"draw", "life", "tutor_hand"}:
                continue  # SDS Kenrith, Captain Sisay: Ziehen, Leben, Suchen am Ende des gegnerischen Zugs
            if kinds & set(SDS_D_KINDS) and not apply_ability(p, src, ab, None, None):
                continue  # nichts zu holen
            if "return" in kinds and any(a[1] == "land" for a in ab[4] if a[0] == "return") \
                    and len(p.lands) + sum(c.is_land for c in p.hand) >= CYCLE_CAP:
                continue  # Laender nur zurueck, solange welche fehlen
            for target in _targets(p, src, ab):
                if "counter" in kinds:
                    snap = _snapshot(p)
                    useful = apply_ability(p, src, ab, target)
                    _restore(snap)
                    if not useful:
                        continue
                options.append((min(rank[k] for k in kinds),
                                -(danger(target) if target is not None else (0, False, 0))[0], src, ab, target, gy))
        done = False
        for _r, _d, src, ab, target, gy in sorted(options, key=lambda o: (o[0], o[1])):
            if _activate(p, src, ab, target, e, mode, gy):
                done = True
                break
        if not done:
            return


def _gy_return_ok(p, card):
    """Bedingungen und Zusatzkosten einer Faehigkeit "Return this card from your graveyard"."""
    _alts, _dest, _tapped, _counters, extra, cond = card.gy_return
    if cond == "noncombat" and not p.dealt_direct > p.direct_mark:
        return False
    if cond == "surveilled" and not p.surveilled:  # Proctor of Potential
        return False
    if cond == "gy_gt_lib" and not len(p.graveyard) > len(p.library):  # Paradox Kraken
        return False
    if extra == "exile_creature" and not gy_candidates(p, "creature", exclude=card):
        return False
    if extra == "exile_instsorc" and not gy_candidates(p, "instsorc", exclude=card):
        return False
    return legend_ok(p, card) if _dest == "battlefield" else True


def phoenix_check(me, opp, step, e):
    """Zu Beginn des eigenen Kampfs: sind in diesem Zug zwei oder mehr Kreaturen gestorben, kommen Karten wie
    Darklight Phoenix aus dem Friedhof ins Spiel."""
    died = (me.deaths - me.deaths_mark) + (opp.deaths - opp.deaths_mark)
    if died < 2:
        return
    for card in [c for c in me.graveyard if c.phoenix]:
        me.graveyard.remove(card)
        put_back(me, card, "battlefield", step, e, opp)


def pre_attack_abilities(me, opp, step, e):
    """Eigene Main Phase vor dem Angriff: Marken und Empower mit freiem Mana, danach Flying/Menace verleihen, wenn
    dadurch mehr Schaden durchkommt (bei Lethal auch mit Mana fuer Instants und Treasure, sonst mit freiem Mana)."""
    lasting_abilities(me, opp, step, e, own_turn=True, mode="free")
    drivnod_counter(me, e)
    galina_steal(me, opp, step, e)
    _surveil_to_attack(me, opp, step, e)
    for _round in range(10):
        base = _attack_value(me, opp, step)
        options = []
        for src, ab in ability_sources(me, step, own_turn=True, main=True):
            grants = {k for a in ab[4] if a[0] == "grant" for k in a[1]}
            if not grants & {"flying", "menace", "unblockable", "haste", "trample"} \
                    or not _kinds(ab) <= {"pump", "grant"}:  # Haste/Trample: SDS Kenrith
                continue
            if ab[2] and (src is None or any(a[-1] == "self" for a in ab[4])):
                continue  # mit {T}: nur fuer eine andere Kreatur; die Quelle greift dann nicht an
            pool = [c for c in me.creatures if can_attack(c, step) and not (ab[2] and c is src)]
            if any(a[-1] == "self" for a in ab[4]) and src not in pool:
                continue
            for target in _targets(me, src, ab, pool):
                snap = _snapshot(me)
                was_tapped = src.tapped if src is not None else False
                if ab[2]:
                    src.tapped = True
                apply_ability(me, src, ab, target)
                value = _attack_value(me, opp, step)
                _restore(snap)
                if ab[2]:
                    src.tapped = was_tapped
                if value > base:
                    options.append((value, value >= opp.life > base, src, ab, target))
        done = False
        for _v, lethal, src, ab, target in sorted(options, key=lambda o: -o[0]):
            if _activate(me, src, ab, target, e, "any" if lethal else "free"):
                done = True
                break
        if not done:
            return


def _surveil_to_attack(me, opp, step, e):
    """Surveil-Faehigkeit, damit eine Kreatur trotz Defender angreifen darf (Surveillance Phantasm), wenn dadurch
    mehr Schaden durchkommt (bei Lethal auch mit Mana fuer Instants und Treasure, sonst mit freiem Mana)."""
    waiting = [c for c in me.creatures if c.card.surveil_attack and not c.lifted and not c.dead]
    pumpers = [c for c in me.creatures if c.card.surveil_team_pump and not c.dead]  # Prudent Fateseer
    if me.surveilled or not (waiting or pumpers) or not me.library:
        return
    base = _attack_value(me, opp, step)
    snap = _snapshot(me)
    for c in waiting:
        c.lifted = True
    for c in me.creatures:
        if not c.dead:
            c.pump += sum(x.card.surveil_team_pump for x in pumpers)
    value = _attack_value(me, opp, step)
    _restore(snap)
    for c in waiting:
        c.lifted = False
    if value <= base:
        return
    for src, ab in ability_sources(me, step, own_turn=True, main=True):
        if _kinds(ab) == {"surveil"} and not (ab[2] and src in waiting):
            if _activate(me, src, ab, None, e, "any" if value >= opp.life > base else "free"):
                return


def pre_block_abilities(dfn, att, attackers, e, step):
    """Vor den Blockern (die Angreifer stehen fest): der Verteidiger pumpt oder verleiht Schluesselwoerter wie Flying
    oder Reach, wenn der Block dadurch besser wird."""
    alive = [a for a in attackers if a in att.creatures and not a.dead]
    if not alive:
        return
    for _round in range(10):
        base = _ab_score(choose_blocks(alive, dfn.creatures, dfn.life), False, dfn.life)[0]
        options = []
        for src, ab in ability_sources(dfn, step, own_turn=False):
            if ab[2] or not _kinds(ab) or not _kinds(ab) <= {"pump", "grant"}:
                continue
            pool = [c for c in dfn.creatures if not c.tapped and not c.dead]
            if any(a[-1] == "self" for a in ab[4]) and src not in pool:
                continue
            for target in _targets(dfn, src, ab, pool):
                snap = _snapshot(dfn)
                apply_ability(dfn, src, ab, target)
                score = _ab_score(choose_blocks(alive, dfn.creatures, dfn.life), False, dfn.life)[0]
                _restore(snap)
                if score > base:
                    options.append((score - base, src, ab, target))
        done = False
        for _g, src, ab, target in sorted(options, key=lambda o: -o[0]):
            if _activate(dfn, src, ab, target, e, "any"):
                done = True
                break
        if not done:
            return


def _desc(cs):
    return [c.label() + (i18n.t(" (getappt)") if c.tapped else "") + (i18n.t(" (gesperrt)") if c.locked else "") for c in cs]


def _hits_face(card):
    """Macht der Zauber Schaden am Gegner (Vicious Verse, Burn mit "any target")?"""
    return (any(a[0] == "face" for m in card.modes for a in m)
            or bool(card.removal and card.removal[0] == "damage" and card.removal[3]))


def combat_etb(me, opp, card, step, chosen=()):
    """Verbessert das Betreten dieser Kreatur den Kampf in diesem Zug? Dann kommt sie in Main 1:
    Surveil, waehrend eine Kreatur auf ein Surveil wartet (Surveillance Phantasm); Removal, das einen Blocker entfernt,
    der einen unserer Angreifer fressen wuerde; Pumps/Marken, wenn Kreaturen angreifen koennen (auch Mabel fuer eine
    Kreatur mit Haste aus diesem Zug, auch eine, die in diesem Zug noch gewirkt wird); Lebensgewinn, der angreifende Engel wachsen laesst (Lyra)."""
    if card.choices:
        return any(combat_etb(me, opp, sub, step, chosen) for sub in card.choices[1])
    alive = [c for c in me.creatures if not c.dead]
    attackers = [c for c in alive if can_attack(c, step)]
    waiting = [c for c in alive if c.card.surveil_attack and not c.lifted and not c.tapped and c.dmg > 0
               and (c.entered < step or c.card.haste)]
    if card.surveil and waiting and not me.surveilled:
        return True
    if card.etb_tap_opp and stopping_blocker(me, opp, attackers) is not None:
        return True  # Vexing Drone: den Blocker vor dem Angriff tappen
    if card.removal and card.removal[4] == "etb" and attackers:
        if any(any(_eats(t, a) for a in attackers) for t in valid_targets(card.removal, me, opp)):
            return True
    if attackers and (card.artifact_pump or any(a[0] in ("counter", "counter_all", "pump", "pump_all")
                                                 for m in card.modes for a in m)):
        return True
    if card.enter_counter or any(c.card.enter_counter for c in alive):
        if any(c.entered == step for c in attackers) or any(c.is_creature and c.haste for c in chosen):
            return True
    if card.is_creature and any(c.card.ally_enter_pump and can_attack(c, step) for c in alive):
        return True  # Arni, Renowned Champion waechst vor dem Angriff
    if "haste" in card.noncombat_kw:  # Whiplash Wordsmith: Haste nach Schaden ausserhalb des Kampfs am Gegner
        if me.dealt_direct > me.direct_mark or any(_hits_face(c) for c in chosen if not c.is_creature):
            return True
    if any(c.card.ally_enter_life for c in alive):
        angels = {c.card.lifegain_counter[1] for c in alive if c.card.lifegain_counter}
        if any(t in a.card.creature_types for a in attackers for t in angels):
            return True
    return False


def stun_from_graveyard(me, opp, step, e):
    """Cryotheory Adept aus dem Friedhof (nur zur Sorcery-Zeit): tappt die gefaehrlichste Kreatur des Gegners, die
    blocken koennte (ungetappt) oder uns gefaehrlich wird (Kampfschaden 3 oder mehr), mit freiem Mana; die Stun-Marke
    haelt sie auch beim naechsten Untap getappt."""
    for card in list(dict.fromkeys(me.graveyard)):
        if not card.gy_ability or _kinds((0, 0, False, "", card.gy_ability[1])) != {"stun"}:
            continue
        cands = [c for c in opp.creatures if not c.dead and not hexproof(c) and ward_ok(me, c) and not c.stun
                 and (not c.tapped or c.dmg >= 3)]
        if not cands:
            return
        pick = max(cands, key=danger)
        if not _pay_ability(me, card.gy_ability[0], "free"):
            continue
        me.graveyard.remove(card)
        pay_ward(me, pick, e)
        pick.tapped = True
        pick.stun += 1
        e["events"].append(i18n.t("{me}: {card_name} (aus dem Friedhof) – {pick_card_name} getappt mit Stun-Marke", me=i18n.t(me.name), card_name=card.name, pick_card_name=pick.card.name))


def _may_equip(g, c):
    """Darf die Ausruestung g an c? Nur "Equip <Typ>" (ohne allgemeines Equip): nur Kreaturen dieses Typs."""
    return not (g.equip_typed and len(g.equip_typed) > 2) or g.equip_typed[0] in c.card.creature_types


def gear_host(p, step, kind=""):
    """Kreatur fuer kostenloses Anlegen (beim Betreten), Regel wie beim Equip: der staerkste Angreifer, sonst die
    gefaehrlichste eigene Kreatur. kind: nur Kreaturen dieses Typs ("target Dwarf you control")."""
    alive = [c for c in p.creatures if not c.dead and (not kind or kind in c.card.creature_types)]
    attackers = [c for c in alive if can_attack(c, step)]
    if attackers:
        return max(attackers, key=lambda c: (c.dmg, c.bonus))
    return max(alive, key=danger) if alive else None


def attach_gear(p, g, host, e):
    """Legt die Ausruestung g an host an (vorher von einer anderen Kreatur ab)."""
    for c in p.creatures:
        if g in c.gear:
            c.gear.remove(g)
    host.gear.append(g)
    e["events"].append(i18n.t("{p}: {g_name} an {host_card_name}", p=i18n.t(p.name), g_name=g.name, host_card_name=host.card.name))


def equip_gear(me, step, e):
    """Ausruestung anlegen (Sorcery-Zeit, freies Mana): an den staerksten Angreifer (bei Gleichstand der mit den meisten
    Marken, das macht Warrior's Blades billiger); umgehaengt nur, wenn die bisherige Kreatur nicht angreifen kann."""
    for g in [c for c in me.perms if c.equip]:
        host = next((c for c in me.creatures if g in c.gear and not c.dead), None)
        if host is not None and can_attack(host, step):
            continue
        cands = [c for c in me.creatures if can_attack(c, step) and c is not host and _may_equip(g, c)
                 and not (g.communicator_unblock and any(x.communicator_unblock for x in c.gear))]
        if not cands:
            continue
        pick = max(cands, key=lambda c: (c.dmg, c.bonus))
        alts, _p, _t, per_counter = g.equip
        if g.equip_typed and g.equip_typed[0] in pick.card.creature_types:  # "Equip Wizard {1}"
            alts = g.equip_typed[1]
        cut = pick.bonus if per_counter else 0
        cost = tuple(sorted({(max(0, gen - cut), cols) for gen, cols in alts}))
        if not _pay_ability(me, cost, "free"):
            continue
        if host is not None:
            host.gear.remove(g)
        pick.gear.append(g)
        e["events"].append(i18n.t("{me}: {g_name} an {pick_card_name}", me=i18n.t(me.name), g_name=g.name, pick_card_name=pick.card.name))


def combat_draw_abilities(me, opp, step, e):
    """Lyra, Tolarian Archangel: Faehigkeit "zieht bei Kampfschaden" vor dem Angriff mit freiem Mana, wenn sie
    angreifen kann und kein Blocker des Gegners sie aufhalten kann."""
    for c in me.creatures:
        if not c.card.combat_draw_ability or c.tdraw or not can_attack(c, step):
            continue
        if any(can_block(b, c) for b in opp.creatures):
            continue
        alts, n = c.card.combat_draw_ability
        if _pay_ability(me, alts, "free"):
            c.tdraw += n
            e["events"].append(i18n.t("{me}: Fähigkeit von {c_card_name} (zieht {n} bei Kampfschaden)", me=i18n.t(me.name), c_card_name=c.card.name, n=n))


def _debuff_card(card):
    """(Karte, Modus mit -N/-0) fuer Instants wie Icy Reception, sonst None."""
    if not card.is_instant:
        return None
    if card.debuff:
        return card
    if card.choices:
        return next((sub for sub in card.choices[1] if sub.debuff), None)
    return None


def debuff_tricks(p, pairs, opp, e, step, attacking):
    """-N/-0 bis Rundenende als Kampftrick nach den Blocks. Als Verteidiger auf einen Angreifer: zuerst, wenn dadurch
    ein eigener Blocker ueberlebt, dann gegen Lethal, dann gegen einen ungeblockten Angreifer, wenn mindestens 4
    Schaden weniger durchkommen. Als Angreifer auf einen Blocker, wenn dadurch unser Angreifer ueberlebt."""
    for card in sorted([c for c in p.hand if _debuff_card(c)], key=lambda c: c.mv):
        if card not in p.hand or not _payable(p, _alts(p, card)):
            continue
        n = _debuff_card(card).debuff
        target = None
        if attacking:
            for a, bs in pairs:
                if a.dead or a not in p.creatures or not outcome(a, bs)[0]:
                    continue
                for b in bs:
                    if b.dead or not ward_ok(p, b):
                        continue
                    b.pump -= n
                    saved = not outcome(a, bs)[0]
                    b.pump += n
                    if saved:
                        target = b
                        break
                if target is not None:
                    break
        else:
            live = [(a, bs) for a, bs in pairs if not a.dead and a in opp.creatures and ward_ok(p, a)]
            for a, bs in live:  # eigener Blocker ueberlebt
                if not bs:
                    continue
                before = outcome(a, bs)[1]
                a.pump -= n
                after = outcome(a, bs)[1]
                a.pump += n
                if any(d and not d2 for d, d2 in zip(before, after)):
                    target = a
                    break
            unblocked = [a for a, bs in live if not bs]
            if target is None and unblocked:
                big = max(unblocked, key=lambda a: a.dmg)
                through = sum(a.dmg for a, bs in pairs if not bs and not a.dead and not a.at_jace)
                saved = min(max(0, big.dmg), n)
                if (through >= p.life > through - saved) or saved >= 4:
                    target = big
        if target is None or not _pay_open(p, _alts(p, card)):
            continue
        p.hand.remove(card)
        p.graveyard.append(card)
        on_cast(p, card, step, e)
        if try_counter(p, card, step, e):
            continue
        pay_ward(p, target, e)
        if _debuff_card(card).debuff_perpetual:  # Simple Subtraction
            perpetual_pump(target, -n, 0)
        else:
            target.pump -= n
        e["events"].append(i18n.t("{p}: {card_name} – {target_card_name} −{n}/−0", p=i18n.t(p.name), card_name=card.name, target_card_name=target.card.name, n=n))


def combat_buffs(me, step, e):
    """Zu Beginn des eigenen Kampfs: eine andere eigene Kreatur (der staerkste Angreifer) bekommt +N/+N bis
    Rundenende, nach einem Surveil in diesem Zug stattdessen N +1/+1-Marken (Desperate Futurescribe)."""
    for c in list(me.creatures):
        if c.dead or not c.card.combat_buff:
            continue
        others = [x for x in me.creatures if x is not c and not x.dead]
        if not others:
            continue
        pick = max(others, key=lambda x: (can_attack(x, step), danger(x)))
        n = c.card.combat_buff
        if me.surveilled:
            pick.bonus += n
            e["events"].append(i18n.t("{me}: {c_card_name} – Marke auf {pick_card_name}", me=i18n.t(me.name), c_card_name=c.card.name, pick_card_name=pick.card.name))
        else:
            pick.pump += n
            pick.tpump += n
            e["events"].append(i18n.t("{me}: {c_card_name} – {pick_card_name} +{n}/+{n}", me=i18n.t(me.name), c_card_name=c.card.name, pick_card_name=pick.card.name, n=n))
    for c in list(me.creatures):  # Cantankerous Captain: +P/+0, ab Gesamtstaerke N dazu Menace
        if c.dead or not c.card.combat_pump_power:
            continue
        pw, kws, need = c.card.combat_pump_power
        pick = buff_target(me, step)
        pick.pump += pw
        if total_power(me) >= need:
            pick.extra |= set(kws)
        e["events"].append(i18n.t("{me}: {c_card_name} – {pick_card_name} +{pw}/+0", me=i18n.t(me.name), c_card_name=c.card.name, pick_card_name=pick.card.name, pw=pw)
                           + (f", {', '.join(kws)}" if kws[0] in pick.extra else ""))


def buff_target(p, step, others_of=None):
    """Ziel fuer "target creature you control" bei Marken und Pumps (Regel wie combat_buffs): die eigene Kreatur, die
    angreifen kann, davon die gefaehrlichste. others_of: diese Kreatur ausnehmen ("another target creature")."""
    alive = [x for x in p.creatures if not x.dead and x is not others_of]
    return max(alive, key=lambda x: (can_attack(x, step), danger(x))) if alive else None


def jadzia_mana(p, e):
    """Jadzia Dax zu Beginn der ersten Main Phase: eine Marke auf sie, dann {G} je Marke."""
    out = []
    for c in p.creatures:
        if c.card.main1_counter_mana and not c.dead:
            c.bonus += 1
            out += [("G",)] * c.bonus
            e["events"].append(i18n.t("{p}: {c_card_name} – Marke, {c_bonus} {G}", p=i18n.t(p.name), c_card_name=c.card.name, c_bonus=c.bonus))
    return out


def lead_pump(me, opp, step, e):
    """Picard, Leading by Example in Main 1 vor dem Angriff (selbst gesetzt): mit freiem Mana tappen, +X/+X (X = seine
    Power) auf die gefaehrlichste andere Kreatur, die angreifen kann."""
    for src in [c for c in me.creatures if c.card.lead_pump and not c.dead]:
        target = buff_target(me, step, others_of=src)
        if target is None or not can_attack(target, step) or not tap_ready(me, src) or src.power <= 0:
            continue
        need = min(g + sum(n for _c, n in cols) for g, cols in src.card.lead_pump)
        if free_units(me) < need or not _pay_open(me, src.card.lead_pump, treasure=False):
            continue
        src.tapped = True
        x = src.power
        target.pump += x
        target.tpump += x
        e["events"].append(i18n.t("{me}: {src_card_name} – {target_card_name} +{x}/+{x}", me=i18n.t(me.name), src_card_name=src.card.name, target_card_name=target.card.name, x=x))


def combat_tokens(me, opp, step, e):
    """Zu Beginn des eigenen Kampfs: D-7 Battle Cruiser (ab seiner Stufe) und L'Rell erschaffen ein Token mit Haste,
    das im naechsten Endsegment geopfert wird."""
    for st in _station_ready(me):
        n_tok = st["card"].station_combat_token
        if n_tok and st["charge"] >= n_tok[0]:
            make_tokens(me, [(1, n_tok[1])], step, e, opp, st["card"].name)
    for c in [x for x in me.creatures if x.card.riker_lands and not x.dead]:  # Will Riker
        lands, rest = [], []
        while me.library and len(lands) < c.card.riker_lands:
            top = me.library.pop(0)
            (lands if top.is_land else rest).append(top)
        random.shuffle(rest)
        me.library.extend(rest)
        for land in lands:
            me.lands.append(land)
            me.open.append(land.land_colors)
            me.riker_temp.append(land)
            on_land(me, opp, land, step, e, with_mana=False, untapped=True)
        if lands:
            e["events"].append(i18n.t("{me}: {c_card_name} – {x3}", me=i18n.t(me.name), c_card_name=c.card.name, x3=', '.join(l.name for l in lands)))
    if me.noncreature_cast:  # Gray and Adira: Kopie der gefaehrlichsten eigenen Kreatur
        for src in [x for x in me.creatures if x.card.gray_copy and not x.dead]:
            alive = [x for x in me.creatures if not x.dead]
            if alive:
                t = max(alive, key=danger)
                tok = (t.base_card or t.card)._replace(is_token=True, legendary=False, haste=True, end_sacrifice=True)
                make_tokens(me, [(1, tok)], step, e, opp, src.card.name)
    for c in [x for x in me.creatures if x.card.combat_token is not None and not x.dead]:
        make_tokens(me, [(1, c.card.combat_token)], step, e, opp, c.card.name)


def end_step_sacrifices(players, e):
    """"At the beginning of the end step, sacrifice this creature"; Face Yourself: nur ohne eigenen Planeswalker."""
    for p_ in players:
        for c in p_.creatures:
            if c.card.end_sacrifice or (c.card.end_sacrifice_pw and not c.dead and not has_planeswalker(p_)):
                c.dead = True
                e["events"].append(i18n.t("{p_}: opfert {c_card_name}", p_=i18n.t(p_.name), c_card_name=c.card.name))


def lrell_surveil(p, e):
    """L'Rell im eigenen Endsegment (selbst gesetzt): Kreaturen, die ohnehin geopfert werden ("Sacrifice it at the
    beginning of the next end step"), mit sonst ungenutztem Mana fuer Surveil opfern."""
    for src in [c for c in p.creatures if c.card.sac_surveil and not c.dead]:
        alts, n = src.card.sac_surveil
        need = min(g + sum(k for _c, k in cols) for g, cols in alts)
        for c in [x for x in p.creatures if x.card.end_sacrifice and not x.dead and x is not src]:
            if free_units(p) < need or not _pay_open(p, alts, treasure=False):
                return
            c.dead = True
            surveil_cards(p, [n], e, src.card.name)


def combat_counters(me, step, e):
    """Zu Beginn des eigenen Kampfs: N +1/+1-Marken auf eine eigene Kreatur, dazu Schluesselwoerter bis Rundenende
    (Training Regimen, Additive Evolution)."""
    for _src, card in static_sources(me):
        if not card.combat_counter:
            continue
        pick = buff_target(me, step)
        if pick is None:
            continue
        n, kws = card.combat_counter
        if n == -1:  # Sickbay: X = 1 + Lebensgewinn in diesem Zug
            n = 1 + me.gained
        pick.bonus += n
        pick.extra |= set(kws)
        e["events"].append(i18n.t("{me}: {card_name} – {n} Marke(n) auf {pick_card_name}", me=i18n.t(me.name), card_name=card.name, n=n, pick_card_name=pick.card.name)
                           + (f", {', '.join(kws)}" if kws else ""))


def attack_keywords(me, attackers, alone, e):
    """Angriffs-Ausloeser mit Pump und Schluesselwoertern bis Rundenende: die Kreatur selbst ("Whenever ~ attacks
    [alone], ~ gets +P/+T and gains ..."), jede eigene Kreatur, die allein angreift (Black Widow), und jede
    ausgeruestete Angreiferin (Dain Ironfoot)."""
    for a in attackers:  # Combadge: noch eine andere Kreatur mit Communicator
        if any(g.communicator_unblock for g in a.gear) and any(
                c is not a and not c.dead and any(g.communicator_unblock for g in c.gear) for c in me.creatures):
            a.extra.add("unblockable")
    for a in attackers:
        if a.card.attack_self and (not a.card.attack_self[3] or a is alone):
            pw, tw, kws, _alone = a.card.attack_self
            a.pump += pw
            a.tpump += tw
            a.extra |= set(kws)
            e["events"].append(i18n.t("{me}: {a_card_name} greift an: +{pw}/+{tw}", me=i18n.t(me.name), a_card_name=a.card.name, pw=pw, tw=tw) + (f", {', '.join(kws)}" if kws else ""))
        if a.card.snw and snw_atom(a.card, "attack_team"):  # Pah-Wraith: eigene Kreaturen +X/+0
            x = snw_x(me)
            for c in me.creatures:
                if not c.dead:
                    c.pump += x
            e["events"].append(i18n.t("{me}: {a_card_name} greift an: Kreaturen +{x}/+0", me=i18n.t(me.name), a_card_name=a.card.name, x=x))
        if a.card.attack_target:  # Nori: Ziel nach der Regel fuer Buffs, der gefaehrlichste Angreifer
            pw, tw, kws = a.card.attack_target
            pick = max((b for b in attackers if not b.dead), key=danger)
            pick.pump += pw
            pick.tpump += tw
            pick.extra |= set(kws)
            e["events"].append(i18n.t("{me}: {a_card_name} – {pick_card_name}", me=i18n.t(me.name), a_card_name=a.card.name, pick_card_name=pick.card.name) + (f" +{pw}/+{tw}" if pw or tw else "")
                               + (f" {', '.join(kws)}" if kws else ""))
        if a.card.equipped_attack_kw:
            for b in attackers:
                if b.gear:
                    b.extra |= set(a.card.equipped_attack_kw)
    if alone is not None:
        for _src, card in static_sources(me):
            if card.alone_kw:
                alone.extra |= set(card.alone_kw)
                e["events"].append(i18n.t("{me}: {card_name} – {alone_card_name} greift allein an: {x4}", me=i18n.t(me.name), card_name=card.name, alone_card_name=alone.card.name, x4=', '.join(card.alone_kw)))


def counter_boost(p):
    """Brad Boimler: 1, wenn p ihn in diesem Zug getappt hat (dann eine Marke mehr), sonst 0."""
    return 1 if p.counter_boost is not None and p.counter_boost == p.now else 0


def add_charge(p, st, n):
    """n Charge-Marken auf ein Raumschiff (Brad Boimler: eine mehr)."""
    if n > 0:
        st["charge"] += n * 2 ** sum(1 for c in p.creatures if c.card.charge_double and not c.dead) + counter_boost(p)
        if st["card"].charge_impulse and st.get("impulse_turn") != p.now and p.library:  # Enterprise-D
            st["impulse_turn"] = p.now
            top = p.library.pop(0)
            p.impulse.append((top, p.own_turns))


def add_quest(p, m):
    """Eine Quest-Marke auf eine Mission (Brad Boimler: eine mehr)."""
    m["quest"] += 1 + counter_boost(p)


def _station_ready(p):
    """Station-Karten, die noch im Spiel sind (als Permanent oder als Kreatur); weggefallene werden entfernt."""
    out = []
    for st in list(p.stations):
        st.setdefault("live", st["card"])
        car = st["creature"]
        here = (any(c is car for c in p.creatures) if car is not None
                else any(x is st["live"] for x in p.perms))
        if here:
            out.append(st)
        else:
            p.stations.remove(st)
    return out


def update_stations(p, step, e):
    """722.2: Stufen nach Charge-Marken. Erreichte Schluesselwoerter und Team-Pumps gelten; ab der Stufe mit P/T-Box
    ist die Karte eine Artefaktkreatur (seit ihrem Betreten unter unserer Kontrolle, 302.6)."""
    for st in _station_ready(p):
        card = st["card"]
        at, pw, tw, tiers = card.station
        reached = [t for t in tiers if st["charge"] >= t[0]]
        kws = tuple(dict.fromkeys(k for t in reached for k in t[1]))
        conds = tuple((("always",), t[2][2] if t[2][2] in ("others", "artifact") else "team", t[2][0], t[2][1],
                       t[2][3] if len(t[2]) > 3 else ()) for t in reached if t[2])
        if at and st["charge"] >= at:
            if st["creature"] is None:
                p.perms.remove(st["live"])
                car = Creature(card._replace(is_creature=True, power=pw, toughness=tw, kw=card.kw + kws,
                                             cond_static=card.cond_static + conds), st["since"])
                car.base_card = card
                car.gy, car.ctl = p.graveyard, p
                p.creatures.append(car)
                st["creature"] = car
                e["events"].append(i18n.t("{p}: {card_name} ist ab {at} Marken eine {pw}/{tw}-Kreatur", p=i18n.t(p.name), card_name=card.name, at=at, pw=pw, tw=tw))
            else:
                car = st["creature"]
                new = car.card._replace(kw=card.kw + kws, cond_static=card.cond_static + conds)
                if new != car.card:
                    car.card = new
        elif st["creature"] is None:
            new = card._replace(cond_static=card.cond_static + conds)
            if new != st["live"]:
                i = next(i for i, x in enumerate(p.perms) if x is st["live"])
                p.perms[i] = new
                st["live"] = new


def station_phase(me, opp, step, e):
    """Station in Main 2 (Nutzer 2026-10-21, wie Crew): Kreaturen tappen, die nicht gegen einen toedlichen
    Gegenangriff fehlen, die staerksten zuerst, bis die hoechste Stufe erreicht ist; zuerst das Raumschiff, das seiner
    naechsten Stufe am naechsten ist. Auch frische Kreaturen (702.184a: Tappen ist keine {T}-Kosten der Kreatur)."""
    ready = _station_ready(me)
    if not ready:
        return
    their = [t for t in opp.creatures if not t.dead and (not t.card.defender or _defender_ok(t)) and t.dmg > 0]

    def top(st):
        at, _pw, _tw, tiers = st["card"].station
        return max([at] + [t[0] for t in tiers])

    def gap(st):
        steps = sorted({st["card"].station[0]} | {t[0] for t in st["card"].station[3]} - {0})
        return min((n - st["charge"] for n in steps if n > st["charge"]), default=99)

    for st in sorted(ready, key=gap):
        while st["charge"] < top(st):
            ships = {id(s["creature"]) for s in me.stations if s["creature"] is not None}
            cands = sorted((c for c in me.creatures if not c.dead and not c.tapped and c.power > 0
                            and id(c) not in ships), key=lambda c: -c.power)
            pick = None
            for c in cands:
                home = [h for h in me.creatures if not h.dead and not h.tapped and h is not c]
                if max_through(their, home) < me.life:
                    pick = c
                    break
            if pick is None:
                break
            pick.tapped = True
            add_charge(me, st, pick.power)
            e["events"].append(i18n.t("{me}: Station – {pick_card_name} tappt, {x3} hat {x4} Marken", me=i18n.t(me.name), pick_card_name=pick.card.name, x3=st['card'].name, x4=st['charge']))
            update_stations(me, step, e)


def warp_core_phase(me, step, e):
    """Warp Core in Main 2 mit freiem Mana (selbst gesetzt): zwei Marken auf das Raumschiff, das seiner naechsten Stufe
    am naechsten ist; einmal je Zug ({T})."""
    ready = [st for st in _station_ready(me)]
    at, used = me.warp_used if me.warp_used[0] == me.now else (me.now, ())
    for core in [x for x in me.perms if x.warp_charge and not any(x is u for u in used)]:
        if not ready:
            return
        alts, n = core.warp_charge
        need = min(g + sum(k for _c, k in cols) for g, cols in alts)
        if free_units(me) < need or not _pay_open(me, alts, treasure=False):
            continue

        def gap(st):
            steps = sorted({st["card"].station[0]} | {t[0] for t in st["card"].station[3]} - {0})
            return min((x - st["charge"] for x in steps if x > st["charge"]), default=99)
        st = min(ready, key=gap)
        add_charge(me, st, n)
        update_stations(me, step, e)
        used = used + (core,)
        e["events"].append(i18n.t("{me}: {core_name} – {x3} hat {x4} Marken", me=i18n.t(me.name), core_name=core.name, x3=st['card'].name, x4=st['charge']))
    me.warp_used = (at, used)


def dathon_counters(me, opp, step, e):
    """Dathon in Main 2 mit freiem Mana (Nutzer 2026-11-05): noch eine Quest-Marke auf eine Mission, sonst eine
    Peace-Marke, sonst eine Lore-Marke auf eine Saga (nicht vor dem letzten Kapitel); nur, wo schon eine liegt."""
    for src in [c for c in me.creatures if c.card.dathon_counter and not c.dead]:
        alts = src.card.dathon_counter
        need = min(g + sum(k for _c, k in cols) for g, cols in alts)
        while free_units(me) >= need:
            mission = next((m for m in me.missions if m["quest"] > 0 and any(x is m["card"] for x in me.perms)), None)
            peace = next((k for k in me.peace if k["count"] > 0 and any(x is k["card"] for x in me.perms)), None)
            saga = next((st for st in me.sagas if any(x is st["card"] for x in me.perms)
                         and st["lore"] + 1 < st["card"].saga[0]), None)
            if mission is None and peace is None and saga is None:
                return
            if not _pay_open(me, alts, treasure=False):
                return
            if mission is not None:
                add_quest(me, mission)
                e["events"].append(i18n.t("{me}: {src_card_name} – Quest-Marke", me=i18n.t(me.name), src_card_name=src.card.name))
            elif peace is not None:
                peace["count"] += 1 + counter_boost(me)
                e["events"].append(i18n.t("{me}: {src_card_name} – Peace-Marke", me=i18n.t(me.name), src_card_name=src.card.name))
            else:
                e["events"].append(i18n.t("{me}: {src_card_name} – Lore-Marke", me=i18n.t(me.name), src_card_name=src.card.name))
                saga_lore(me, opp, saga, step, e)


def seven_upgrade(me, step, e):
    """Seven of Nine in Main 2 (selbst gesetzt): mit sonst ungenutztem Mana Grund-P/T 7/9 (ab 7 verschieden benannten
    Laendern)."""
    for c in [x for x in me.creatures if x.card.seven_79 and not x.dead and x.card.power != 7]:
        alts = c.card.seven_79
        need = min(g + sum(k for _c, k in cols) for g, cols in alts)
        if snw_x(me) < 7 or free_units(me) < need or not _pay_open(me, alts, treasure=False):
            continue
        c.base_card = c.base_card or c.card
        c.card = c.card._replace(power=7, toughness=9)
        e["events"].append(i18n.t("{me}: {c_card_name} wird 7/9", me=i18n.t(me.name), c_card_name=c.card.name))


def data_draw(p, e):
    """Lt. Cmdr. Data am Ende des gegnerischen Zugs mit freiem Mana (Nutzer 2026-11-05): drei Marken entfernen und
    ziehen - zuerst Stun-Marken eigener Kreaturen, dann +1/+1-Marken von Data, solange er mindestens 3/3 bleibt."""
    for data in [c for c in p.creatures if c.card.data_draw and not c.dead]:
        alts, n = data.card.data_draw
        need = min(g + sum(k for _c, k in cols) for g, cols in alts)
        while free_units(p) >= need:
            stuns = sum(c.stun for c in p.creatures if not c.dead)
            own = max(0, min(data.bonus, data.power - 3, data.toughness - 3))
            if stuns + own < n or not _pay_open(p, alts, treasure=False):
                return
            left = n
            for c in p.creatures:
                take = min(c.stun, left)
                c.stun -= take
                left -= take
            data.bonus -= left
            _draw(p)
            e["events"].append(i18n.t("{p}: {data_card_name} – {n} Marken weg, zieht", p=i18n.t(p.name), data_card_name=data.card.name, n=n))


def _threats(opp):
    return [t for t in opp.creatures if not t.dead and (not t.card.defender or _defender_ok(t)) and t.dmg > 0]


def picard_tutor(me, opp, step, e):
    """Captain Jean-Luc Picard in Main 2 (Nutzer 2026-11-02, wie Station): sieben ungetappte Officers, die nicht
    angegriffen haben, tappen (die schwaechsten), wenn danach kein toedlicher Gegenangriff droht: das teuerste
    Raumschiff der Bibliothek mit sieben Charge-Marken ins Spiel, dann mischen."""
    for src in [c for c in me.creatures if c.card.officer_tutor and not c.dead]:
        n, charge = src.card.officer_tutor
        ships = [c for c in me.library if c.station]
        officers = sorted((c for c in me.creatures if not c.dead and not c.tapped and c.attacked != me.now
                           and "officer" in c.card.creature_types), key=danger)
        if not ships or len(officers) < n:
            return
        use = officers[:n]
        home = [h for h in me.creatures if not h.dead and not h.tapped and not any(h is u for u in use)]
        if opp is not None and max_through(_threats(opp), home) >= me.life:
            return
        for c in use:
            c.tapped = True
        ship = max(ships, key=lambda c: (c.mv, c.name))
        me.library.remove(ship)
        random.shuffle(me.library)
        me.perms.append(ship)
        permanent_enters(me, opp, ship, step, e)
        st = next((s for s in reversed(me.stations) if s["card"] is ship), None)
        if st is not None:
            add_charge(me, st, charge)
            update_stations(me, step, e)
        e["events"].append(i18n.t("{me}: {src_card_name} tappt {n} Officers – {ship_name} mit {charge} Marken", me=i18n.t(me.name), src_card_name=src.card.name, n=n, ship_name=ship.name, charge=charge))


def worf_counters(me, opp, step, e):
    """Worf, Honor-Bound Warrior in Main 2 (Nutzer 2026-11-02, wie Station): je zwei ungetappte Artefakte oder
    Kreaturen tappen, +1/+1-Marke auf Worf. Zuerst Clues und Nichtkreatur-Artefakte (ohne Mana-Faehigkeit; Treasure
    und Food brauchen ihr {T}), dann die schwaechsten Kreaturen, die nicht angegriffen haben und nicht gegen einen
    toedlichen Gegenangriff fehlen. Worf tappt sich nicht selbst."""
    for w in [c for c in me.creatures if c.card.tap2_counter and not c.dead]:
        while True:
            at, clues, arts = me.worf_taps if me.worf_taps[0] == me.now else (me.now, 0, ())
            free_arts = [x for x in me.perms if x.is_artifact and not x.mana_src and not any(x is a for a in arts)]
            picks = ["clue"] * min(2, me.clues - clues) + free_arts
            picks = picks[:2]
            chosen = []
            for c in sorted((c for c in me.creatures if not c.dead and not c.tapped and c is not w
                             and c.attacked != me.now), key=danger):
                if len(picks) + len(chosen) >= 2:
                    break
                home = [h for h in me.creatures if not h.dead and not h.tapped and h is not c
                        and not any(h is x for x in chosen)]
                if opp is None or max_through(_threats(opp), home) < me.life:
                    chosen.append(c)
            if len(picks) + len(chosen) < 2:
                break
            for c in chosen:
                c.tapped = True
            me.worf_taps = (at, clues + picks.count("clue"), arts + tuple(x for x in picks if x != "clue"))
            w.bonus += 1
            e["events"].append(i18n.t("{me}: {w_card_name} – Marke ({w_bonus})", me=i18n.t(me.name), w_card_name=w.card.name, w_bonus=w.bonus))


def _bomb_value(p, mv):
    """Wert der Nichtland-Permanents von p mit Manawert mv (Kreaturen Power + Toughness, sonst 2 + Manawert)."""
    val = sum(max(0, c.power) + max(0, c.toughness) for c in p.creatures if not c.dead and c.card.mv == mv
              and not c.has("indestructible"))
    return val + sum(2 + x.mv for x in p.perms if not x.is_land and x.mv == mv and not x.sunburst_bomb)


def replicator_phase(me, step, e):
    """Replicator in Main 2 mit sonst ungenutztem Mana (selbst gesetzt), einmal je Zug ({T}): getappte Kopie des
    gefaehrlichsten eigenen Kreatur-Tokens, sonst eines Treasure, Clue oder Food."""
    for rep in [x for x in me.perms if x.token_copy]:
        if me.once_turn.get(id(rep)) == me.now or free_units(me) < 2:
            continue
        toks = [c for c in me.creatures if c.card.is_token and not c.dead]
        if not toks and not (me.treasures or me.clues or me.foods):
            continue
        if not _pay_open(me, ((2, ()),), treasure=False):
            continue
        me.once_turn[id(rep)] = me.now
        if toks:
            t = max(toks, key=danger)
            make_tokens(me, [(1, t.card)], step, e, me.opponent, rep.name)
            me.creatures[-1].tapped = True
        elif me.treasures:
            me.treasures += 1
        elif me.clues:
            me.clues += 1
        else:
            me.foods += 1
        e["events"].append(i18n.t("{me}: {rep_name} – Kopie", me=i18n.t(me.name), rep_name=rep.name))


def explosives_phase(me, opp, step, e):
    """Engineered Explosives (Nutzer 2026-11-05): wirken mit der Farbzahl (Sunburst), bei der der Gegner am meisten
    mehr verliert als wir; ab dem naechsten Zug in Main 2 fuer {2} opfern, wenn es dann noch lohnt."""
    if opp is None:
        return
    me.explosives = [x for x in me.explosives if any(x["card"] is c for c in me.perms)]
    for ex in list(me.explosives):
        n = ex["charge"]
        if ex["since"] >= me.turn_start or _bomb_value(opp, n) <= _bomb_value(me, n):
            continue
        if not _pay_open(me, ((2, ()),), treasure=False):
            continue
        me.perms.remove(ex["card"])
        me.graveyard.append(ex["card"])
        me.explosives.remove(ex)
        e["events"].append(i18n.t("{me}: {x2} – zerstört alles mit Manawert {n}", me=i18n.t(me.name), x2=ex['card'].name, n=n))
        for p in (me, opp):
            for c in p.creatures:
                if not c.dead and c.card.mv == n and not c.has("indestructible"):
                    c.dead = True
                    c.once["destroyed"] = True
            for x in [x for x in p.perms if not x.is_land and x.mv == n]:
                destroy_permanent(p, x, e)
        bury((me, opp), e)
    for card in [c for c in me.hand if c.sunburst_bomb]:
        best = None
        for n in range(0, 6):
            gain = _bomb_value(opp, n) - _bomb_value(me, n)
            if gain <= 0 or (best is not None and gain <= best[0]):
                continue
            combo = next((cs for cs in itertools.combinations("WUBRG", n)
                          if pay(me.open, ((0, tuple((col, 1) for col in cs)),)) is not None), None)
            if combo is not None:
                best = (gain, n, combo)
        if best is None:
            continue
        _gain, n, combo = best
        _pay_open(me, ((0, tuple((col, 1) for col in combo)),), treasure=False)
        me.hand.remove(card)
        live = card._replace()
        me.perms.append(live)
        me.explosives.append({"card": live, "charge": n, "since": step})
        e["events"].append(i18n.t("{me}: {card_name} mit {n} Marken", me=i18n.t(me.name), card_name=card.name, n=n))


def nog_levels(me, opp, step, e):
    """Nog in Main 2 mit sonst ungenutztem Mana (selbst gesetzt): {1} Scout (Grund-P/T 3/4, getappt: Surveil 2),
    dann {3} Officer (Laender aus dem Friedhof spielen, ein zusaetzlicher Landdrop je eigenem Zug)."""
    for c in [x for x in me.creatures if x.card.nog_levels and not x.dead]:
        if "rogue" in c.card.creature_types and free_units(me) >= 1 and _pay_open(me, ((1, ()),), treasure=False):
            c.base_card = c.base_card or c.card
            c.card = c.card._replace(power=3, toughness=4, creature_types=("ferengi", "scout"),
                                     became_tapped=("surveil", 2))
            e["events"].append(i18n.t("{me}: {c_card_name} wird Scout", me=i18n.t(me.name), c_card_name=c.card.name))
        if "scout" in c.card.creature_types and free_units(me) >= 3 and _pay_open(me, ((3, ()),), treasure=False):
            c.card = c.card._replace(creature_types=("ferengi", "officer"), nog_levels=False, nog_officer=True)
            e["events"].append(i18n.t("{me}: {c_card_name} wird Officer", me=i18n.t(me.name), c_card_name=c.card.name))


def _crew_ready(p):
    """Fahrzeuge, die noch nicht gecrewt sind und noch auf dem Feld liegen (je Karte hoechstens so viele Eintraege wie
    Exemplare in p.perms; zerstoerte fallen weg)."""
    seen = Counter()
    out = []
    for v in list(p.vehicles):
        if v["crewed"] is not None:
            continue
        seen[v["card"]] += 1
        if seen[v["card"]] > sum(1 for x in p.perms if x == v["card"]):
            p.vehicles.remove(v)
            continue
        out.append(v)
    return out


def _crew_sets(p, need, members):
    """Moegliche Crews: Teilmengen von members mit Power zusammen mindestens need (702.122a: auch Kreaturen ohne
    Einsatzverzoegerung-Pause, Tappen ist keine {T}-Kosten)."""
    members = sorted(members, key=lambda c: -c.power)[:10]
    out = []
    for k in range(1, len(members) + 1):
        for combo in itertools.combinations(members, k):
            if sum(max(0, c.power) for c in combo) >= need:
                out.append(combo)
    return out


def crew(p, v, members, step, e):
    """Crew: members tappen, das Fahrzeug wird bis Rundenende zur Artefaktkreatur (Creature mit base_card)."""
    n, pw, tw, kws = v["card"].vehicle
    for c in members:
        c.tapped = True
    p.perms.remove(v["card"])
    car = Creature(v["card"]._replace(is_creature=True, power=pw, toughness=tw, kw=kws), v["since"])
    car.base_card = v["card"]
    car.gy, car.ctl = p.graveyard, p
    car.crew = list(members)
    p.creatures.append(car)
    v["crewed"] = car
    if e is not None:
        e["events"].append(i18n.t("{p}: Crew {n} – {x3} mit {x4}", p=i18n.t(p.name), n=n, x3=v['card'].name, x4=', '.join(c.card.name for c in members)))


def uncrew(p, v, e, untap=True):
    """Crew zuruecknehmen (Fahrzeug greift doch nicht an bzw. blockt nicht) oder am Rundenende beenden."""
    car = v["crewed"]
    v["crewed"] = None
    if car in p.creatures:
        p.creatures.remove(car)
        p.perms.append(v["card"])
    if e is not None and untap:  # nur beim Zuruecknehmen: die Crew war nie wirklich getappt
        for c in car.crew:
            c.tapped = False


def crew_to_attack(me, opp, step, e):
    """Crew fuer den Angriff (Nutzer 2026-10-20): mit Kreaturen, die in diesem Zug nicht angreifen koennen, oder wenn
    das Fahrzeug mehr Schaden macht als die Kreaturen, die dafuer tappen. Nur Fahrzeuge, die seit Beginn des Zugs
    da sind. Gibt die gecrewten Eintraege zurueck."""
    done = []
    for v in sorted(_crew_ready(me), key=lambda v: -v["card"].vehicle[1]):
        if v["tapped"] or v["since"] >= step:
            continue
        n, pw, _tw, _kws = v["card"].vehicle
        members = [c for c in me.creatures if not c.dead and not c.tapped and c.base_card is None]
        best = None
        for combo in _crew_sets(me, n, members):
            lost = sum(c.dmg for c in combo if can_attack(c, step))
            key = (lost, len(combo), sorted(_value(c) for c in combo))
            if best is None or key < best[0]:
                best = (key, combo)
        if best is None or not (best[0][0] == 0 or pw > best[0][0]):
            continue
        crew(me, v, best[1], step, e)
        done.append(v)
    return done


def crew_to_block(p, attackers, step, e):
    """Crew im Zug des Gegners zum Blocken (Nutzer 2026-10-20): mit Kreaturen, die nach den normalen Block-Regeln
    nicht blocken; das Fahrzeug bleibt gecrewt, wenn es nach denselben Regeln blockt (toetet und ueberlebt, Tausch,
    Chump gegen Lethal), sonst wird die Crew zurueckgenommen. Gibt die Blocks zurueck."""
    blocks = choose_blocks(attackers, p.creatures, p.life)
    for v in _crew_ready(p):
        if v["tapped"]:
            continue
        used = {id(b) for _a, bs in blocks for b in bs}
        members = [c for c in p.creatures if not c.dead and not c.tapped and id(c) not in used and c.base_card is None]
        sets = _crew_sets(p, v["card"].vehicle[0], members)
        if not sets:
            continue
        combo = min(sets, key=lambda s: (len(s), sorted(_value(c) for c in s)))
        crew(p, v, combo, step, None)
        trial = choose_blocks(attackers, p.creatures, p.life)
        if any(b is v["crewed"] for _a, bs in trial for b in bs):
            blocks = trial
            e["events"].append(i18n.t("{p}: Crew {x2} – {x3} blockt", p=i18n.t(p.name), x2=v['card'].vehicle[0], x3=v['card'].name))
        else:
            uncrew(p, v, e)
    return blocks


def stopping_blocker(me, opp, attackers):
    """Der gefaehrlichste Blocker, der unseren staerksten Angreifer aufhalten wuerde (toeten oder ueberleben); kann
    ihn keiner blocken, der naechststaerkere Angreifer. Kein Ziel mit Hexproof; Ward nur, wenn wir zahlen koennen."""
    for a in sorted(attackers, key=danger, reverse=True):
        cands = [b for b in opp.creatures if not b.dead and not b.tapped and can_block(b, a) and not hexproof(b)
                 and ward_ok(me, b)]
        if cands:  # zuerst Blocker, die ihn wirklich aufhalten (toeten oder ueberleben)
            stop = [b for b in cands if outcome(a, [b])[0] or not outcome(a, [b])[1][0]]
            return max(stop or cands, key=danger)
    return None


def total_power(p):
    """Gesamtstaerke der eigenen Kreaturen (TRK "creatures you control have total power N or greater")."""
    return sum(c.power for c in p.creatures if not c.dead)


def attack_power_triggers(me, opp, attackers, step, e):
    """TRK "Whenever you attack while creatures you control have total power N or greater": einmal je Quelle, wenn
    wir mit mindestens einer Kreatur angreifen (508.1m); die Bedingung gilt beim Ausloesen, also fuer alle Quellen
    mit der Gesamtstaerke direkt nach dem Erklaeren. Ziele: Marke und Pump auf den gefaehrlichsten Angreifer, "can't
    block" fuer den Blocker, der unseren staerksten Angreifer aufhalten wuerde (wie beim Tappen)."""
    alive = [a for a in attackers if not a.dead]
    if not alive:
        return
    power = total_power(me)
    for src in [c for c in me.creatures if c.card.attack_power and not c.dead]:
        need, atoms = src.card.attack_power
        if power < need:
            continue
        for atom in atoms:
            kind = atom[0]
            if kind == "counter_target":
                pick = max(alive, key=danger)
                pick.bonus += atom[1]
                e["events"].append(i18n.t("{me}: {src_card_name} – Marke auf {pick_card_name}", me=i18n.t(me.name), src_card_name=src.card.name, pick_card_name=pick.card.name))
            elif kind == "counter_self":
                src.bonus += atom[1]
                e["events"].append(i18n.t("{me}: {src_card_name} – Marke auf sich", me=i18n.t(me.name), src_card_name=src.card.name))
            elif kind == "untap_self":
                src.tapped = False
            elif kind == "attacker_pump":
                pick = max(alive, key=danger)
                pick.pump += atom[1]
                pick.tpump += atom[2]
                pick.extra |= set(atom[3])
                e["events"].append(i18n.t("{me}: {src_card_name} – {pick_card_name} +{a1}/+{a2}", me=i18n.t(me.name), src_card_name=src.card.name, pick_card_name=pick.card.name, a1=atom[1], a2=atom[2])
                                   + (f" {', '.join(atom[3])}" if atom[3] else ""))
            elif kind == "no_block" and opp is not None:
                target = stopping_blocker(me, opp, alive)
                if target is not None and pay_ward(me, target, e):
                    target.extra.add("cant_block_turn")
                    e["events"].append(i18n.t("{me}: {src_card_name} – {target_card_name} kann nicht blocken", me=i18n.t(me.name), src_card_name=src.card.name, target_card_name=target.card.name))
            elif kind == "impulse" and me.library:  # Kirk: nur in diesem Zug spielbar (Main 2)
                top = me.library.pop(0)
                me.impulse.append((top, me.own_turns))
                me.combat_impulse.append(top)
                e["events"].append(i18n.t("{me}: {src_card_name} exiliert {top_name} (in diesem Zug spielbar)", me=i18n.t(me.name), src_card_name=src.card.name, top_name=top.name))
            elif kind == "double_power":  # 701.10b: +X/+0, X = Power
                if src.power > 0:
                    src.pump += src.power
                e["events"].append(i18n.t("{me}: {src_card_name} – Power verdoppelt", me=i18n.t(me.name), src_card_name=src.card.name))


def combat_impulse_main2(me, opp, step, e):
    """Kirk, Commanding Officer: im Kampf exilierte Karten in Main 2 spielen - ein Land, wenn wir in diesem Zug noch
    keins gelegt haben, sonst wirken, wenn das uebrige Mana reicht (wie eine Handkarte)."""
    cards, me.combat_impulse = me.combat_impulse, []
    for card in cards:
        if not any(c is card for c, _l in me.impulse):
            continue
        if card.is_land:
            if me.land_now is not None:
                continue
            _take_impulse(me, card, e)
            me.lands.append(card)
            me.land_now = card
            tapped = land_tapped(me, enters_tapped(card, me.lands[:-1]))
            if not tapped:
                me.open.append(card.land_colors)
            e["events"].append(i18n.t("{me}: spielt {card_name} aus dem Exil", me=i18n.t(me.name), card_name=card.name))
            on_land(me, opp, card, step, e, with_mana=False, untapped=not tapped)
            continue
        if not legend_ok(me, card):
            continue
        me.hand.append(card)
        if not _cast_from_open(me, card):
            me.hand.remove(card)
            continue
        _take_impulse(me, card, e)
        me.cast_count += 1
        e["events"].append(i18n.t("{me}: wirkt {card_name} aus dem Exil", me=i18n.t(me.name), card_name=card.name))
        _resolve(me, opp, card, step, e)


def attack_taps(me, opp, attackers, e):
    """"Whenever ~ / equipped creature attacks, tap target creature defending player controls" (Nutzer 2026-10-20):
    der gefaehrlichste Blocker, der unseren staerksten Angreifer aufhalten wuerde (stopping_blocker)."""
    n = sum(1 for a in attackers if a.card.attack_tap) + sum(1 for a in attackers for g in a.gear if g.equip_attack_tap)
    for _k in range(n):
        target = stopping_blocker(me, opp, attackers)
        if target is None or not pay_ward(me, target, e):
            return
        target.tapped = True
        e["events"].append(i18n.t("{me}: Angriffs-Auslöser tappt {target_card_name}", me=i18n.t(me.name), target_card_name=target.card.name))


def exile_own(p, card):
    """Eine eigene Karte kommt ins Exil: Khan, Vengeful Heart ("You may cast this card from exile") bleibt dort
    wirkbar (wie ein Impulse ohne Ende)."""
    if card.cast_from_exile and not card.is_token:
        p.impulse.append((card, 10 ** 9))


def expire_impulse(p):
    """Ende des eigenen Zugs: Karten im Exil, deren Frist ("until the end of your next turn") abgelaufen ist, bleiben
    dort und sind nicht mehr spielbar."""
    p.impulse = [(c, last) for c, last in p.impulse if last > p.own_turns or c.cast_from_exile]  # Khan


def _take_impulse(p, card, e=None):
    """Eine Karte wird aus dem Exil gespielt; SDS Prosper (Pact Boon): je Prosper ein Treasure."""
    for i, (c, _last) in enumerate(p.impulse):
        if c == card:
            del p.impulse[i]
            n = sum(1 for x in p.creatures if x.card.exile_play_treasure and not x.dead)
            if n and e is not None:
                artifact_tokens(p, "treasure", n, p.now, e)
                e["events"].append(i18n.t("{p}: Pact Boon – Treasure ({card_name} aus dem Exil)", p=i18n.t(p.name),
                                          card_name=card.name))
            elif n:
                p.treasures += n
            return


def etb_value(card):
    """Bringt das Betreten der Karte etwas (fuer eine Kopie durch Splinter Twin)? Wie im Goldfish."""
    return enter_value(card)


def etb_face(card, p):
    """Schaden am Gegner durch das Betreten (fuer Lethal)."""
    face = sum(a[1] for m in card.modes[:1] for a in m if a[0] == "face")
    spec = card.removal
    if spec and spec[4] == "etb" and spec[0] == "damage" and spec[3]:
        face = max(face, _amount(spec, p))
    return face


def twin_host(p, opp):
    """Kreatur fuer Splinter Twin: mit Betreten-Effekt (hoechster Removal-Score, dann Manawert), sonst die
    gefaehrlichste nicht legendaere; legendaere nur, wenn ihr Betreten-Effekt Lethal bringt (Legend-Regel 704.5j)."""
    alive = [c for c in p.creatures if not c.dead and not c.card.is_token and not c.exile_step]
    life = opp.life if opp is not None else 99
    useful = [c for c in alive if etb_value(c.card) and (not c.card.legendary or etb_face(c.card, p) >= life)]
    if useful:
        return max(useful, key=lambda c: (c.card.removal_points, c.card.mv))
    plain = [c for c in alive if not c.card.legendary]
    return max(plain, key=danger) if plain else None


def attach_twin(p, opp, card, e):
    host = twin_host(p, opp)
    if host is None:  # keine passende Kreatur: die Aura geht in den Friedhof (704.5m)
        p.perms.remove(card)
        p.graveyard.append(card)
        return
    host.auras.append(card)
    e["events"].append(i18n.t("{p}: {card_name} auf {host_card_name}", p=i18n.t(p.name), card_name=card.name, host_card_name=host.card.name))


def _twin_token(p, host, step, end_step):
    """Kopie mit Haste (707.2: nur aufgedruckte Werte); Exil im naechsten Endsegment (im Endsegment aktiviert: erst
    im Endsegment des naechsten Zugs, 513.2)."""
    token = Creature(host.card._replace(is_token=True, haste=True), step)
    token.gy, token.ctl = p.graveyard, p
    token.exile_step = step + 1 if end_step else step
    return token


def twin_activate(p, opp, step, e, end_step=True, hosts=None):
    """{T}: Kopie von jeder verzauberten Kreatur, die tappen darf (302.6)."""
    for host in list(hosts if hosts is not None else p.creatures):
        if host.dead or not any(a.twin for a in host.auras) or not tap_ready(p, host):
            continue
        host.tapped = True
        token = _twin_token(p, host, step, end_step)
        p.creatures.append(token)
        e["events"].append(i18n.t("{p}: Splinter Twin – Kopie von {host_card_name}", p=i18n.t(p.name), host_card_name=host.card.name))
        creature_enters(p, token, step, e, opp, cast=False)
        bury((p, opp), e)


def twin_for_lethal(me, opp, step, e):
    """Im eigenen Zug nur, wenn die Kopie (Betreten-Effekt plus Angriff mit Haste) Lethal bringt."""
    base = _attack_value(me, opp, step)
    for host in list(me.creatures):
        if host.dead or not any(a.twin for a in host.auras) or not tap_ready(me, host):
            continue
        token = _twin_token(me, host, step, False)
        host.tapped = True
        me.creatures.append(token)
        value = _attack_value(me, opp, step) + etb_face(host.card, me)
        me.creatures.remove(token)
        host.tapped = False
        if value >= opp.life > base:
            twin_activate(me, opp, step, e, end_step=False, hosts=[host])
            return


def gy_exile_target(victim):
    """Karte aus dem Friedhof des Gegners zum Exilieren: zuerst eine, die sich selbst nutzt (zurueckholen, Phoenix,
    Flashback, Faehigkeit aus dem Friedhof), sonst seine teuerste Kreatur, sonst keine."""
    own = [c for c in victim.graveyard if c.gy_return or c.phoenix or c.flashback or c.gy_ability]
    if own:
        return max(own, key=lambda c: (c.mv, c.name))
    creatures = [c for c in victim.graveyard if c.is_creature]
    return max(creatures, key=lambda c: (c.mv, c.name)) if creatures else None


def _hold(pool, alts, creature_units):
    """Mana fuer einen Instant im Zug des Gegners freihalten: nur aus Laendern und Artefakten, nie aus Mana-Kreaturen
    (ihr Mana zaehlt nicht zum offenen Mana). Gibt (uebriger Vorrat mit Kreaturen-Mana, freigehaltene Einheiten) oder
    None zurueck."""
    base = list(pool)
    for u, _i in creature_units:
        if u in base:
            base.remove(u)
    left = pay(base, alts)
    if left is None:
        return None
    used = list(base)
    for u in left:
        used.remove(u)
    return left + [u for u, _i in creature_units], used


def take_turn(me, opp, step, rnd, skip_draw):
    """Ein Zug von me. Gibt den Protokolleintrag zurueck."""
    e = {"player": me.name, "round": rnd, "drew": None, "land": None, "main1": [], "main2": [], "attacks": [],
         "damage": 0, "face": 0, "deaths": [], "events": [], "note": ""}
    if getattr(me, "skip_turns", 0) > 0:  # SOS Ral Zarek: der Zug faellt aus
        me.skip_turns -= 1
        e["note"] = i18n.t("setzt diesen Zug aus")
        return e
    me.cast_count = 0
    me.discards_turn = 0
    me.land_now = None
    me.noncreature_cast = opp.noncreature_cast = False
    me.ward_budget, me.ward_pool = 0, None
    me.extra_lands = sum(1 for c in me.creatures if c.card.nog_officer and not c.dead) \
        + sum(c.card.extra_land for c in me.creatures if not c.dead)  # Nog als Officer, Janeway
    me.turn_start = step
    me.own_turns += 1
    me.drawn_mark, opp.drawn_mark = me.drawn, opp.drawn
    for p_ in (me, opp):
        p_.direct_mark, p_.deaths_mark = p_.dealt_direct, p_.deaths
        p_.gy_left_mark = p_.gy_left  # SOS: "if a card left your graveyard this turn"
    me.opponent, opp.opponent = opp, me
    me.now = opp.now = step
    me.life_mark, opp.life_mark = me.life, opp.life
    me.dilemmas_turn = opp.dilemmas_turn = 0
    expire_until_next_turn(me, step)
    for w in me.walkers:
        w.used = False
    for v in me.vehicles:  # Fahrzeuge enttappen
        v["tapped"] = False
    phase_in(me, e)  # 502.1: zuerst einphasen, dann enttappen
    for c in me.creatures:  # Untap (gesperrte Kreaturen bleiben gesperrt; Stun-Marke statt Enttappen, 122.1g)
        if c.stun and c.tapped:
            c.stun -= 1
            continue
        if c.card.no_untap:  # Traxos
            continue
        if c.card.lwaxana_echo and c.tapped and lwaxana_holds(me, c):  # bleibt getappt, solange das Ziel lebt
            continue
        c.tapped = False
    upkeep(me)
    god_sync(me, step, e)
    god_sync(opp, step, e)
    upkeep_triggers(me, opp, step, e)
    eye_upkeep(me, opp, e)
    sos_upkeep(me, e)
    if not skip_draw:  # Draw
        if not me.library:
            me.lost = True
            e["note"] = i18n.t("muss aus leerer Bibliothek ziehen")
            return e
        card = me.library[0]
        _draw(me)
        e["drew"] = card.name
        for w in opp.walkers:  # The Theorist: zu Beginn des Draw Steps des Gegners
            if "opp_draw" in w.card.pw_static:
                _draw(opp)
                e["events"].append(i18n.t("{opp}: {w_card_name} – zieht eine Karte", opp=i18n.t(opp.name), w_card_name=w.card.name))
    jace_turn_start(me, step, e)
    if me.sagas:  # 715.3c: Lore-Marke nach dem Draw Step
        saga_after_draw(me, opp, step, e)
        if opp.life <= 0 or me.life <= 0:
            return e
    main1_loot(me, e)  # Seven of Nine
    sos_main1(me, opp, step, e)
    disc, orig = discount(me), {}  # Kostensenkung, Steuer, Zusatzkosten: angepasste Handkarten fuer die Main Phase
    for i, c in enumerate(me.hand):
        cheap = _discounted(c, disc, me)
        if cheap != c:
            orig[cheap] = c
            me.hand[i] = cheap
    ex_map = {}  # ab Threshold: exilierte Karten (Null Summoner) mit Mana jeder Art, voruebergehend auf der Hand
    if me.exiled and threshold(me):
        for c in me.exiled:
            if not c.is_instant and not c.flash and not c.is_land:
                cheap = _discounted(_any_mana(c), disc, me)
                ex_map[cheap] = c
                me.hand.append(cheap)

    im_map = {}  # Exil spielbar (Blazing Crescendo): voruebergehend auf der Hand, markiert
    for c, _last in me.impulse:
        mark = _discounted(c._replace(impulse_mark=True), disc, me)
        im_map[mark] = c
        me.hand.append(mark)

    zef_map = {}  # Zefram Cochrane: einmal je eigenem Zug ein Artefakt von oben, voruebergehend auf der Hand
    if me.library and me.zefram_turn != step and any(c.card.zefram_top and not c.dead for c in me.creatures):
        top = me.library[0]
        if top.is_artifact and not top.is_land and top.alts:
            mark = _discounted(top._replace(from_gy=True), disc, me)
            zef_map[mark] = top
            me.hand.append(mark)
    fb_map = {}  # Flashback: Sorceries aus dem Friedhof mit Flashback-Kosten, voruebergehend auf der Hand
    for c in me.graveyard:
        if c.flashback and not c.is_instant and not c.flashback_discard:
            cheap = _flashback_version(me, c)
            fb_map[cheap] = c
            me.hand.append(cheap)
    beam_map = {}  # Beam me up (TRK): wie Flashback, dazu eine eigene Kreatur zurueck auf die Hand
    for cheap, c in beam_versions(me, opp):
        if cheap not in fb_map:
            fb_map[cheap] = beam_map[cheap] = c
            me.hand.append(cheap)
    overflow_keys = set()
    holo_keys = set()  # The Holodeck: einmal je Zug ein Permanent aus dem Friedhof (ohne Finality)
    if me.holo_turn != step and any(x.holodeck for x in me.perms):
        cands = [c for c in dict.fromkeys(me.graveyard) if not c.is_land and not c.is_instant_sorcery and c.alts
                 and legend_ok(me, c) and c.mv <= len(me.lands) + 1]
        if cands:
            best = max(cands, key=lambda c: (c.mv, c.power, c.name))
            cheap = _discounted(best._replace(from_gy=True), disc, me)
            if cheap not in fb_map:
                fb_map[cheap] = best
                me.hand.append(cheap)
                holo_keys.add(cheap)
    for cheap, c in graveyard_casts(me):  # Storied Veteran, Overflow Submatrix: mit Finality-Marke
        fb_map[cheap] = c
        me.hand.append(cheap)
        if not c.gy_cast:
            overflow_keys.add(cheap)

    def cost(c):  # Prepared-Kopien mit Kostensenkung bzw. Steuer (Handkarten sind schon angepasst)
        if c.is_copy:
            cheap = _discounted(c, disc, me)
            if cheap != c:
                orig[cheap] = c
                return cheap
        return c

    def phase_spells():
        return [cost(c) for c in main_phase_spells(me, opp)]
    # Main 1: Landcycling, wenn ein Land fuer den Landdrop fehlt
    pool, creature_units = _mana(me, step)
    pool = academy_mana(me, pool, e)
    pool = pool + jadzia_mana(me, e)  # Jadzia Dax
    if me.charges and any(c.charge_on_death for c in me.perms):  # Gardenize: {G} je Charge-Marke in der ersten Main
        pool = pool + [("G",)] * me.charges
    elif not any(c.charge_on_death for c in me.perms):
        me.charges = 0
    spells = phase_spells()
    has_creature = bool(me.creatures)
    if rnd <= CYCLE_TURNS and not any(c.is_land for c in me.hand):
        for cycler in sorted({c for c in spells if c.cycle_alts}, key=lambda c: (c.cycle_mv, c.name)):
            if len(me.hand) <= 1:
                continue  # letzte Karte auf der Hand: nicht wegwerfen
            plan = plan_cycle(cycler, pool, spells, me.lands, me.library, [], True, has_creature, True)
            if plan:
                rem, cand = plan
                do_cycle(me.hand, me.library, cycler, cand, graveyard=me.graveyard)
                _cycle_event(me, cycler, cand, e, i18n.t("Land fehlt"))
                me.cast_count += 1
                pool = rem
                spells = phase_spells()
                break
    pool_all = pool + [u for u, _i in creature_units]
    # Land
    walker_bf, jace_bf = walker_flags(me)
    gy_lands = {}  # Nog als Officer: Laender aus dem Friedhof, voruebergehend auf der Hand
    if any(c.card.nog_officer and not c.dead for c in me.creatures):
        for c in dict.fromkeys(x for x in me.graveyard if x.is_land):
            mark = c._replace(from_gy=True)
            gy_lands[mark] = c
            me.hand.append(mark)
    top_lands = {}  # Captain Pike: das oberste Land der Bibliothek, voruebergehend auf der Hand
    if me.library and me.library[0].is_land and any(c.card.top_lands and not c.dead for c in me.creatures):
        mark = me.library[0]._replace(impulse_mark=True)
        top_lands[mark] = me.library[0]
        me.hand.append(mark)
    land, tapped, forced = choose_land(me.hand, spells, pool_all, me.lands, walker_bf, jace_bf, has_creature, True)
    tapped = land_tapped(me, tapped)
    if land is not None:
        me.hand.remove(land)
        if land in im_map:  # Land aus dem Exil (Blazing Crescendo)
            _take_impulse(me, im_map[land], e)
            land = im_map[land]
        if land in gy_lands:
            me.graveyard.remove(gy_lands[land])
            land = gy_lands.pop(land)
        if land in top_lands:
            me.library.remove(top_lands[land])
            land = top_lands.pop(land)
        me.lands.append(land)
        me.land_now = land
        e["land"] = land.name + (i18n.t(" (getappt)") if tapped else "")
        if not tapped:
            pool_all = pool_all + [land.land_colors]
        pool_all = pool_all + on_land(me, opp, land, step, e, untapped=not tapped)
    while me.extra_lands > 0 and any(c.is_land for c in me.hand):  # Way of the Paradox: weiterer Landdrop
        me.extra_lands -= 1
        land2, tapped2, _f = choose_land(me.hand, spells, pool_all, me.lands, *walker_flags(me), has_creature, True)
        tapped2 = land_tapped(me, tapped2)
        if land2 is None:
            break
        me.hand.remove(land2)
        if land2 in gy_lands:
            me.graveyard.remove(gy_lands[land2])
            land2 = gy_lands.pop(land2)
        if land2 in top_lands:
            me.library.remove(top_lands[land2])
            land2 = top_lands.pop(land2)
        me.lands.append(land2)
        e["land"] = (e["land"] + ", " if e["land"] else "") + land2.name
        if not tapped2:
            pool_all = pool_all + [land2.land_colors]
        pool_all = pool_all + on_land(me, opp, land2, step, e, untapped=not tapped2)
    if gy_lands or top_lands:
        me.hand[:] = [c for c in me.hand if c not in gy_lands and c not in top_lands]
    if walker_engine(me) and not me.jace.used:  # L2a: zeitkritische Loyalty-Faehigkeiten vor dem Zaubern
        mana = walker_phase(me, opp, step, e, "main1", pool_all, spells)
        if mana:
            pool_all = pool_all + mana
            spells = phase_spells()
        if opp.life <= 0:
            return e
    if me.walkers:  # L2: echte Planeswalker vor dem Zaubern (Removal, Ziehen, Mana, ...)
        mana = pw_phase(me, opp, step, e, "main1", pool_all, spells)
        pool_all = pool_all + mana
        spells = phase_spells()
        if opp.life <= 0:
            return e
    omni = any(c.omni_free for c in me.perms)
    if omni or any(c.cast_untap_lands for c in me.hand):  # Omnipresence, Emrakul mit den Laendern bezahlt
        lands_now = _mana(me, step)[0][:len(me.lands) + (me.cc_land is not None)]
        if land is not None and tapped and land.land_colors in lands_now:
            lands_now.remove(land.land_colors)
        temp = set(ex_map) | set(fb_map)
        real = [c for c in me.hand if c not in temp]
        free = free_spells(real, sum(1 for c in me.creatures if not c.dead), lands_now, omni)
        free = iter(free)
        for i, c in enumerate(me.hand):
            if c in temp:
                continue
            f = next(free)
            if f != c:
                orig[f] = orig.get(c, c)
                me.hand[i] = f
        spells = phase_spells()
    ward_of = {}  # Ward-Kosten wie Zusatzkosten einplanen (702.21)
    me.ward_pool = pool_all
    for i, c in enumerate(me.hand):
        n = ward_plan(me, opp, c, pool_all)
        if n:
            dear = c._replace(alts=tuple(sorted({(g + n, cols) for g, cols in c.alts})))
            orig[dear] = orig.get(c, c)
            me.hand[i] = dear
            ward_of[dear] = n
    spells = phase_spells()
    # Mana fuer Removal im Zug des Gegners freihalten, wenn er jetzt ein passendes Ziel hat (Variante B)
    held, kept = held_removal(me, opp, orig) if forced is None else None, []
    if held is not None:
        left = _hold(pool_all, held[1], creature_units)
        if left is not None:
            pool_all, kept = left
            if held[0] in spells:
                spells.remove(held[0])
            e["events"].append(i18n.t("{me}: hält {x2} Mana für {x3} offen", me=i18n.t(me.name), x2=len(kept), x3=held[0].name))
    hc = held_counter(me, orig) if rnd >= 5 and forced is None else None  # Counterspell ab Runde 5 freihalten
    if hc is not None:
        left = _hold(pool_all, hc[1], creature_units)
        if left is None and kept:  # beides geht nicht: nur der Counterspell
            pool_all = pool_all + kept
            kept = []
            e["events"] = [ev for ev in e["events"] if not ev.startswith(i18n.t("{me}: hält ", me=i18n.t(me.name)))]
            if held is not None and held[0] in me.hand and held[0] not in spells and not held[0].is_instant:
                spells.append(held[0])
            left = _hold(pool_all, hc[1], creature_units)
        if left is not None:
            pool_all, used = left
            kept += used
            e["events"].append(i18n.t("{me}: hält {x2} Mana für {x3} offen", me=i18n.t(me.name), x2=len(used), x3=hc[0].name))
    me.ward_pool = None
    _score_, chosen = best_cast_reduced(spells, land_key(pool_all), has_creature, True, must=forced)
    if treasure_count(me) and forced is None:  # Treasure nur, wenn er diese Runde mehr ermoeglicht
        k_t, _ch = use_treasures(spells, pool_all, treasure_count(me), has_creature, True)
        if k_t:
            _spend_treasures(me, k_t, remove=False)
            pool_all = pool_all + [ANY_COLOR] * k_t
            e["events"].append(i18n.t("{me}: {k_t} Treasure geopfert", me=i18n.t(me.name), k_t=k_t))
            _score_, chosen = best_cast_reduced(spells, land_key(pool_all), has_creature, True)
    lotus = [c for c in me.perms if c.name == "Lotus" and c.is_token]
    if lotus and forced is None:  # Lotus wie Treasure: nur, wenn er diese Runde mehr ermoeglicht
        base = best_cast_reduced(spells, land_key(pool_all), has_creature, True)
        for k in range(1, len(lotus) + 1):
            trial = best_cast_reduced(spells, land_key(pool_all + [ANY_COLOR] * 3 * k), has_creature, True)
            if trial[0] > base[0]:
                for _ in range(k):
                    me.perms.remove(lotus[0])
                pool_all = pool_all + [ANY_COLOR] * 3 * k
                _score_, chosen = trial
                e["events"].append(i18n.t("{me}: {k} Lotus geopfert", me=i18n.t(me.name), k=k))
                break
    if forced is None and any(x.filter_any or x.tower_sac_mana for x in me.lands):  # SDS Talon Gates, Tower
        before = list(pool_all)
        n_filter = sum(1 for x in me.lands if x.filter_any)
        better = filter_pool(spells, pool_all, n_filter, has_creature, True) if n_filter else None
        if better is not None:
            pool_all = better
            e["events"].append(i18n.t("{me}: Talon Gates filtert Mana", me=i18n.t(me.name)))
        pool_all = tower_mana(me, spells, pool_all, has_creature, e)
        if pool_all != before:
            _score_, chosen = best_cast_reduced(spells, land_key(pool_all), has_creature, True)
    if forced is None and (any(x.hall_instsorc for x in me.lands) or any(  # SOS Great Hall, Seething Song
            c.prepared and not c.dead and c.card.prepared[1].ritual_mana for c in me.creatures)):
        before = list(pool_all)
        pool_all = hall_mana(me, spells, pool_all, has_creature, e)
        pool_all = ritual_mana(me, spells, pool_all, has_creature, step, e)
        if pool_all != before:
            _score_, chosen = best_cast_reduced(spells, land_key(pool_all), has_creature, True)
    if any(c.draws for c in chosen) or enters_prepared(chosen) or any(usable_now(c) for c in chosen):
        walker_bf, jace_bf = walker_flags(me)
        rd = resolve_draws(me.hand, me.library, chosen, pool_all, me.lands, land, has_creature, True, walker_bf,
                           jace_bf, copies=[cost(c) for c in copies(me)])
        me.drawn += rd["drawn"]
        chosen = [c for c in rd["chosen"] if not c.is_instant and not c.flash and c is not (held or (None,))[0]]
        pool_all = rd["pool"]
        if rd["land"] is not None:
            e["land"] = rd["land"].name
            on_land(me, opp, rd["land"], step, e, with_mana=False)
    if creature_units and chosen:  # Kreaturen, deren Mana gebraucht wird, sind getappt
        other = list(pool_all)
        for u, _i in creature_units:
            other.remove(u)
        for i in tapped_for_mana([c.alts for c in chosen if c.alts], other, creature_units,
                                 [c.card for c in me.creatures]):
            me.creatures[i].tapped = True
    pool_all = pool_all + kept  # das freigehaltene Mana bleibt offen
    rest = list(pool_all)  # offenes Mana nach dem Bezahlen (Kreaturen-Mana zaehlt nicht dazu)
    for c in chosen:
        paid = pay(rest, c.alts)  # [] heisst: alles ausgegeben (nicht mit None verwechseln)
        rest = paid if paid is not None else rest
    for u, _i in creature_units:
        if u in rest:
            rest.remove(u)
    crafters = [c for c in me.creatures if c.card.restricted_mana and not c.tapped and not c.dead
                and (c.entered < step or c.has("haste"))]
    if crafters:  # Heartwood Crafter: sein {C} nur fuer Kopien (nicht fuer Zauber aus der Hand)
        left = Counter(cost(c) for c in copies(me)) - Counter(c for c in chosen if c.is_copy)
        for cp in left.elements():
            for k in range(1, len(crafters) + 1):
                paid = pay(rest + [u for c in crafters[:k] for u in c.card.restricted_mana], cp.alts)
                if paid is not None:
                    for c in crafters[:k]:
                        c.tapped = True
                    crafters = crafters[k:]
                    rest = paid  # k ist minimal: das Crafter-Mana ist verbraucht
                    chosen.append(cp)
                    e["events"].append(i18n.t("{me}: {cp_name} mit dem Mana von Heartwood Crafter", me=i18n.t(me.name), cp_name=cp.name))
                    break
            if not crafters:
                break
    for src in [x for x in me.perms if x.artifact_mana]:  # Isolinear Processor: {C} nur fuer Artefakt-Zauber
        temp = set(ex_map) | set(fb_map) | set(im_map) | set(zef_map)
        cands = [c for c in me.hand if c.is_artifact and not c.is_land and c.alts and c not in temp
                 and c not in chosen and legend_ok(me, c) and pay(rest, c.alts) is None
                 and pay(rest + list(src.artifact_mana), c.alts) is not None]
        if cands:
            pick = max(cands, key=lambda c: (c.mv, c.name))
            rest = pay(rest + list(src.artifact_mana), pick.alts)
            chosen.append(pick)
            e["events"].append(i18n.t("{me}: {pick_name} mit dem Mana von {src_name}", me=i18n.t(me.name), pick_name=pick.name, src_name=src.name))
    me.open = rest
    me.ward_budget = sum(ward_of.get(c, 0) for c in chosen if ward_of.get(c, 0) < 99)
    chosen = [c if c.is_copy else hand_form(c, me.hand) if c not in me.hand else c for c in chosen]
    for c in chosen:
        if not c.is_copy:
            me.hand.remove(c)
    if orig:  # wieder die Originalkarten
        me.hand[:] = [orig.get(c, c) for c in me.hand]
        chosen = [orig.get(c, c) for c in chosen]
    from_exile = Counter()  # aus dem Exil gewirkt: Besitzer ist der Gegner
    if ex_map:  # gewirkte exilierte Karten verlassen das Exil, die anderen bleiben dort
        for c in chosen:
            if c in ex_map:
                me.exiled.remove(ex_map[c])
                from_exile[ex_map[c]] += 1
        me.hand[:] = [c for c in me.hand if c not in ex_map]
        chosen = [ex_map.get(c, c) for c in chosen]
    if im_map:  # gewirkte Karten aus dem Exil verlassen es, die anderen bleiben dort
        for c in chosen:
            if c in im_map:
                _take_impulse(me, im_map[c], e)
        me.hand[:] = [c for c in me.hand if c not in im_map]
        chosen = [im_map.get(c, c) for c in chosen]
    if zef_map:  # Zefram Cochrane: das gewirkte Artefakt verlaesst die Bibliothek
        for c in chosen:
            if c in zef_map and me.library and me.library[0] is zef_map[c]:
                me.library.pop(0)
                me.zefram_turn = step
        me.hand[:] = [c for c in me.hand if c not in zef_map]
        chosen = [zef_map.get(c, c) for c in chosen]
    owner_of = me.exiled_from or opp
    if any(c.is_creature and not c.is_token and not c.is_copy for c in chosen):  # Arni, Humble Scribe enttappt dann
        for c in list(me.creatures):
            if c.card.ally_untap:
                for ab in c.card.draw_abilities:
                    use_draw_ability(me, c, ab, e)
    from_graveyard = Counter()  # per Flashback gewirkt: danach ins Exil
    if fb_map:
        for c in list(chosen):
            if c in beam_map and not beam_up(me, opp, beam_map[c], e):
                chosen.remove(c)  # keine Kreatur mehr zum Zurueckgeben: bleibt im Friedhof
                continue
            if c in fb_map:
                me.graveyard.remove(fb_map[c])
                if c in holo_keys:  # The Holodeck: normal gewirkt
                    me.holo_turn = me.now
                    continue
                from_graveyard[fb_map[c]] += 1
                if c in overflow_keys:
                    me.overflow_used = me.now
        me.hand[:] = [c for c in me.hand if c not in fb_map]
        chosen = [fb_map.get(c, c) for c in chosen]

    me.predrawn = Counter(c for c in chosen if c.draws)  # resolve_draws hat sie schon gezogen

    def resolve(c):
        owner, exile = None, False
        if from_exile[c]:
            from_exile[c] -= 1
            owner = owner_of
        elif from_graveyard[c]:
            from_graveyard[c] -= 1
            exile = True
        _resolve(me, opp, c, step, e, owner, exile)
    me.cast_count += len(chosen)
    for c in list(chosen):  # Guiding Hydra: X = alles freie Mana, mindestens 1 (sonst stirbt sie als 1/0)
        if c.x_counters:
            x = free_units(me)
            if x < 1:
                chosen.remove(c)
                me.hand.append(c)
                continue
            for _ in range(x):
                me.open.pop()
            me.x_values.append((c, x))
    for c in chosen:  # X-Kosten (Fblthp): freies Mana, hoechstens so viel, wie es nutzt
        if c.x_search_basics:
            x = min(free_units(me), len(basic_names_in_library(me)))
            for _ in range(x):
                me.open.pop()
            me.next_x = x
        if c.x_life or c.fractal_gift or c.mind_matter or c.mathemagics or c.trudge or c.molten_note or (
                c.tap_spell and c.tap_spell[2]):
            per = 2 if c.fractal_gift or c.mathemagics else 1  # SOS: X = alles freie Mana ({X}{X}: die Haelfte)
            x = free_units(me) // per
            if c.trudge:  # Slumbering Trudge: ab X = 3 ohne Stun-Marken
                x = min(x, 3)
            if c.mathemagics:  # nicht mehr ziehen, als die Bibliothek hat
                while x > 0 and 2 ** x >= len(me.library):
                    x -= 1
            for _ in range(x * per):
                me.open.pop()
            me.next_x = x
    early = [c for c in chosen if c.is_creature and not c.haste and combat_etb(me, opp, c, step, chosen)]
    main1 = [c for c in chosen if not (c.is_creature and not c.haste) or c in early]
    main2 = [c for c in chosen if c.is_creature and not c.haste and c not in early]
    done1 = []
    for c in main1:
        if c.is_copy and not any(x.prepared and x.card.prepared[1] == c for x in me.creatures):
            main2.append(c)  # Kopie einer Kreatur, die erst in Main 2 ins Spiel kommt
            continue
        resolve(c)
        done1.append(c)
    main1 = done1
    e["main1"] = [c.name for c in main1]
    if opp.life <= 0:
        return e
    if me.walkers:  # auch frisch gewirkte Planeswalker, Pumps fuer den Kampf
        pw_phase(me, opp, step, e, "combat")
        if opp.life <= 0:
            return e
    # Removal-Instants vor dem Angriff: Blocker entfernen, die einen unserer Angreifer fressen wuerden
    candidates = [c for c in me.creatures if can_attack(c, step)]
    for card, alts, rc, is_spell, zone in sorted(instant_removals(me), key=lambda o: o[0].mv):
        if card not in _zone(me, zone) or not _payable(me, alts):
            continue
        eaters = [t for t in valid_targets(rc.removal, me, opp) if any(_eats(t, a) for a in candidates)]
        if eaters:
            me.cast_count += 1 if is_spell else 0
            if _use_removal(me, card, alts, is_spell, step, e, zone, opp, rc, target=max(eaters, key=danger)):
                cast_removal(rc, me, opp, e, step, target=max(eaters, key=danger))
    sos_tap_instants(me, opp, step, e)
    sos_pre_attack_grants(me, opp, step, e)
    sos_main_abilities(me, opp, step, e)
    # Jace surveilt schon vor dem Kampf, wenn das in diesem Kampf etwas bringt (Prudent Fateseer, Futurescribe)
    alive = [c for c in me.creatures if not c.dead]
    if 0 < me.jace.loyalty < 3 and not me.surveilled and not walker_engine(me) and any(
            c.card.surveil_team_pump or c.card.combat_buff for c in alive):
        _jace_activate(me, step, e, True)
    stun_from_graveyard(me, opp, step, e)
    aerid_pump(me, opp, step, e)
    perm_abilities(me, opp, step, e)
    sisko_dig(me, opp, step, e)
    equip_gear(me, step, e)
    gwyndala_copy(me, step, e)
    lwaxana_echo(me, step, e)
    puppetbeast_sac(me, step, e)
    hall_of_echoes(me, step, e)
    # Faehigkeiten vor dem Angriff: Marken und Empower mit freiem Mana, Flying/Menace fuer den Angriff
    pre_attack_abilities(me, opp, step, e)
    artifact_menace(me, opp, step, e)
    federation_pumps(me, opp, step, e)
    combat_draw_abilities(me, opp, step, e)
    # Kampf: zu Beginn Darklight Phoenix und Desperate Futurescribe
    phoenix_check(me, opp, step, e)
    hydra_spread(me, e)
    combat_buffs(me, step, e)
    sos_combat_exile(me, opp, e)
    sos_combat_start(me, opp, step, e)
    god_sync(me, step, e)  # Devotion nach Main 1 (SDS Mogis)
    shizo_fear(me, opp, step, e)
    combat_counters(me, step, e)
    combat_tokens(me, opp, step, e)
    combat_exile_counters(me, step, e)
    federation_draws(me, step, e)
    twin_for_lethal(me, opp, step, e)
    sacrifice_for_lethal(me, opp, step, e)
    anomaly_for_lethal(me, opp, step, e)
    snw_tap_blocker(me, opp, step, e)
    peace = peace_combat(me, opp, step, e)
    lead_pump(me, opp, step, e)
    crewed = crew_to_attack(me, opp, step, e)
    attackers = choose_attackers(me.creatures, opp.creatures, opp.life, me.life, step)
    if any(v["crewed"] not in attackers for v in crewed):  # Fahrzeug greift doch nicht an: Crew zuruecknehmen
        for v in crewed:
            if v["crewed"] not in attackers:
                uncrew(me, v, e)
        attackers = choose_attackers(me.creatures, opp.creatures, opp.life, me.life, step)
    art_vigilance = any(c.card.artifact_vigilance for c in me.creatures if not c.dead)
    if peace:  # Peace in Our Time: gezogen, kein Angriff
        attackers = []
    me.kira_join = [] if attackers else None
    twice = attack_repeat(me)  # SDS Isshin
    if attackers:
        for _rep in range(twice):
            attack_planets(me, opp, step, e)
            cube_attack(me, opp, attackers, step, e)
            attack_choice_triggers(me, opp, attackers, step, e)
    for a in attackers:
        if not (a.has("vigilance") or (art_vigilance and a.card.is_artifact)):
            a.tapped = True
        for ef in recurring_effects(a.card):  # Angriffs-Ausloeser (Empower)
            if ef[1] == "trigger" and ef[3] == "attack" and any(pc == a.card for pc, _t in me.jace_perms):
                n = sum(1 for c in me.creatures if not c.dead) if ef[7] else ef[2]  # X = eigene Kreaturen
                _jace_add(me, n * twice, e)
    free_blockers = [b for b in opp.creatures if not b.tapped and not b.dead]
    at_pw = choose_walker_attackers(attackers, opp, free_blockers)
    for a, w in at_pw:
        a.at_pw = w
    rest = [a for a in attackers if a.at_pw is None]
    for a in choose_jace_attackers(rest, opp, free_blockers) if rest else ():
        a.at_jace = True
    if me.attack_buff is not None:  # Garruk: Angreifer auf den Gegner +P/+T und Trample bis Rundenende
        pw_, tw, _s = me.attack_buff
        for a in attackers:
            if a.at_pw is None and not a.at_jace:
                a.pump += pw_
                a.tpump += tw
                a.extra.add("trample")
    if opp.shield is not None:  # Jace, Reality Sculptor: jeder Angreifer -N/-0
        for a in attackers:
            a.pump -= opp.shield[0]
    if attackers and (me.jace.used or any(w.used for w in me.walkers)) and any(c.card.kiora_attack and not c.dead for c in me.creatures):
        pick = max(attackers, key=danger)  # Kiora: enttappt und unblockbar
        pick.tapped = False
        pick.extra.add("unblockable")
        e["events"].append(i18n.t("{me}: Kiora – {pick_card_name} enttappt und unblockbar", me=i18n.t(me.name), pick_card_name=pick.card.name))
    alone = attackers[0] if len(attackers) == 1 and attackers[0].at_pw is None and not attackers[0].at_jace \
        else None  # 506.5: allein angreifen (einen Spieler)
    if alone is not None:
        for c in list(me.creatures):
            if c.dead:
                continue
            if c.card.alone_double_strike:  # Yuriko
                alone.extra.add("double strike")
            if c.card.alone_loot:  # Jiang Yanggu, Alone: abwerfen, ziehen, Marken je Abwurf in diesem Zug
                gone = choose_discard(me)
                if gone is not None:
                    me.hand.remove(gone)
                    me.graveyard.append(gone)
                    discarded(me, e, [gone])
                _draw(me)
                if me.discards_turn:
                    alone.bonus += me.discards_turn
                e["events"].append(i18n.t("{me}: {c_card_name} – {alone_card_name} greift allein an", me=i18n.t(me.name), c_card_name=c.card.name, alone_card_name=alone.card.name))
    for _rep in range(twice):
        attack_keywords(me, attackers, alone, e)
        attack_taps(me, opp, attackers, e)
        attack_power_triggers(me, opp, attackers, step, e)
        attack_flow(me, opp, attackers, step, e)
    for a in [a for a in attackers if a.card.discover]:  # U.S.S. Discovery
        for _rep in range(echo_times(me, a) + twice - 1):
            discover(me, opp, a.card.discover, step, e)
    for _rep in range(twice):
        sos_attack(me, attackers, e)
    for a in attackers:  # Angriffs-Ausloeser der Kreatur selbst
        a.attacked = step
        if a.card.prepare_on:
            sos_attack_prepare(me, a, e)
        if a.card.dawning_attack:  # The Dawning Archaic: kostenlos aus dem Friedhof, danach Exil
            pick = flashback_pick(me, opp, a.card, paid=True) if me.graveyard else None
            if pick is None:
                cands = [g for g in me.graveyard if g.is_instant_sorcery and (not g.removal or has_target(g, me, opp))]
                pick = max(cands, key=lambda g: (g.mv, g.name)) if cands else None
            if pick is not None:
                cast_from_graveyard(me, opp, pick, step, e, free=True)
        for g in a.gear:  # Medic's Kitesail
            gain_life(me, g.equip_attack_life)
            if g.equip_attack_choice:  # Hunter's Axe: Deathtouch, wenn ein Blocker sonst ueberlebt, sonst Trample
                tough = [b for b in opp.creatures if not b.tapped and not b.dead and can_block(b, a)
                         and b.toughness - b.damage > a.dmg]
                kw = "deathtouch" if tough else "trample"
                a.extra.add(kw)
                e["events"].append(i18n.t("{me}: {a_card_name} – {g_name}: {kw}", me=i18n.t(me.name), a_card_name=a.card.name, g_name=g.name, kw=kw))
        for _rep in range(echo_times(me, a) + twice - 1):  # Lwaxana Troi, Isshin: Ausloeser der Kreatur doppelt
            if a.card.attack_loot:  # Sphinx of False Conclusions: ziehen, dann abwerfen
                _draw(me)
                gone = choose_discard(me)
                if gone is not None:
                    me.hand.remove(gone)
                    me.graveyard.append(gone)
                    e["events"].append(i18n.t("{me}: {a_card_name} – Loot, wirft {gone_name} ab", me=i18n.t(me.name), a_card_name=a.card.name, gone_name=gone.name))
                    discarded(me, e, [gone])
            if a.card.attack_drain:  # Screeching Soulbreaker
                dmg, life = a.card.attack_drain
                deal_noncombat(me, opp, dmg, e)
                gain_life(me, life)
                e["events"].append(i18n.t("{me}: {a_card_name} – {dmg} Schaden, {life} Leben", me=i18n.t(me.name), a_card_name=a.card.name, dmg=dmg, life=life))
            if a.card.attack_life:  # SOS: Lebensverlust (kein Schaden) und Leben (Shopkeeper's Bane, Postmortem Professor)
                loss, life = a.card.attack_life
                opp.life -= loss
                gain_life(me, life)
                e["events"].append(i18n.t("{me}: {a_card_name} – Gegner verliert {loss}, {life} Leben", me=i18n.t(me.name), a_card_name=a.card.name, loss=loss, life=life))
            if a.card.attack_exile_gy:  # Afterthought Sentry
                pick = gy_exile_target(opp)
                if pick is not None:
                    opp.graveyard.remove(pick)
                    e["events"].append(i18n.t("{me}: {a_card_name} exiliert {pick_name} aus dem Friedhof von {opp}", me=i18n.t(me.name), a_card_name=a.card.name, pick_name=pick.name, opp=i18n.t(opp.name)))
    ping = sum(c.card.attack_ping for c in me.creatures if not c.dead) * len(attackers) * twice
    if ping:  # "Whenever a creature you control attacks, that creature deals 1 damage to each opponent"
        for a in attackers:  # je Angreifer ein Schadensereignis
            for _ in range(sum(c.card.attack_ping for c in me.creatures if not c.dead) * twice):
                deal_noncombat(me, opp, 1, e)
        e["events"].append(i18n.t("{me}: {ping} Schaden durch Angriffs-Auslöser", me=i18n.t(me.name), ping=ping))
    if me.kira_join:  # Kira Nerys: angreifend ins Spiel gekommen
        attackers = attackers + [c for c in me.kira_join if not c.dead and any(c is x for x in me.creatures)]
    me.kira_join = None
    locked = combat_locked(me, opp)  # Yuriko: im Kampf keine Zauber und keine Faehigkeiten (ausser Mana)
    if not locked:
        attackers = respond_to_attack(opp, me, attackers, e, step)
        pre_block_abilities(opp, me, attackers, e, step)
    blocks = crew_to_block(opp, attackers, step, e)
    if not locked:
        combat_abilities(me, blocks, opp, e, step, attacking=True)
        combat_abilities(opp, blocks, me, e, step, attacking=False)
        n_events = len(e["events"])
        combat_tricks(me, blocks, opp, e, step, attacking=True)
        me.cast_count += len(e["events"]) - n_events
        combat_tricks(opp, blocks, me, e, step, attacking=False)
        debuff_tricks(me, blocks, opp, e, step, attacking=True)
        debuff_tricks(opp, blocks, me, e, step, attacking=False)
        hand_bolt_tricks(me, blocks, opp, e, step, attacking=True)
        hand_bolt_tricks(opp, blocks, me, e, step, attacking=False)
        yoshimaru_combat(me, blocks, opp, e, step, attacking=True)
        yoshimaru_combat(opp, blocks, me, e, step, attacking=False)
        sacrifice_blockers(opp, blocks, e)
    before = [(a.label(), [b.label() for b in bs]) for a, bs in blocks]
    res = resolve_combat(blocks)
    if res["jace"]:
        alive_before = opp.jace.loyalty > 0
        opp.jace.loyalty = max(0, opp.jace.loyalty - res["jace"])
        e["events"].append(i18n.t("{me}: {x2} Schaden an Jace von {opp} (Loyalty {opp_jace_loyalty})", me=i18n.t(me.name), x2=res['jace'], opp=i18n.t(opp.name), opp_jace_loyalty=opp.jace.loyalty))
        if alive_before and opp.jace.loyalty == 0:
            _jace_zero(opp, 1, e)
    for w, n in res["pw"].values():  # 120.3c
        w.loyalty = max(0, w.loyalty - n)
        e["events"].append(i18n.t("{me}: {n} Schaden an {w_card_name} von {opp} (Loyalty {w_loyalty})", me=i18n.t(me.name), n=n, w_card_name=w.card.name, opp=i18n.t(opp.name), w_loyalty=w.loyalty))
    if prevented(opp):  # The Needs of the Many
        res["player"] = 0
    opp.life -= res["player"]
    me.dealt_combat += res["player"]
    combat_life(me, opp, res)
    e["damage"] = res["player"]
    artifact_hit_triggers(me, [a for a, _bs in blocks if res["to_player"].get(id(a))], step, e)
    counter_hit_draws(me, [a for a, _bs in blocks if res["to_player"].get(id(a))], e)
    if any(res["to_player"].get(id(a)) for a, _bs in blocks):
        sos_combat_return(me, e)
    for a, _bs in blocks:  # "deals combat damage to a player, draw ..." (Frostbite Pyromental)
        if (a.card.combat_draw or a.tdraw) and res["to_player"].get(id(a)):
            n = (a.card.combat_draw + a.tdraw) * echo_times(me, a)  # Lwaxana Troi: doppelt
            _draw(me, n)
            me.life -= a.card.combat_draw_loss * echo_times(me, a)  # SOS Snooping Page: "and lose 1 life"
            e["events"].append(i18n.t("{me}: {a_card_name} zieht {n}", me=i18n.t(me.name), a_card_name=a.card.name, n=n))
        if a.light == step and res["to_player"].get(id(a)):  # The Inner Light II: so viele, wie Schaden
            _draw(me, res["to_player"][id(a)])
            e["events"].append(i18n.t("{me}: The Inner Light – zieht {x2}", me=i18n.t(me.name), x2=res['to_player'][id(a)]))
        if a.card.thada_steal and res["to_player"].get(id(a)):  # SDS Thada Adel: in Main 2 spielbar
            for _rep in range(echo_times(me, a)):
                arts = [c for c in opp.library if c.is_artifact]
                if arts:
                    pick = max(arts, key=lambda c: (c.mv <= len(me.lands), c.mv, c.name))
                    opp.library.remove(pick)
                    random.shuffle(opp.library)
                    me.impulse.append((pick, me.own_turns))
                    me.combat_impulse.append(pick)
                    e["events"].append(i18n.t("{me}: {a_card_name} exiliert {pick_name} aus der Bibliothek von {opp}",
                                              me=i18n.t(me.name), a_card_name=a.card.name, pick_name=pick.name,
                                              opp=i18n.t(opp.name)))
        if a.card.combat_land_return and res["to_player"].get(id(a)):  # Carnivorous Cultivator
            lands = gy_candidates(me, "land")
            if lands:
                pick = _best_from_gy(me, lands)
                me.graveyard.remove(pick)
                put_back(me, pick, "hand", step, e)
    if res["player"] > 0:
        fblthp_lost(me, opp, e)
    e["attacks"] = [{"attacker": lab, "blockers": blabs, "attacker_dies": a.dead, "blockers_die": [b.dead for b in bs],
                     "jace": a.at_jace, "walker": a.at_pw.card.name if a.at_pw is not None else None}
                    for (lab, blabs), (a, bs) in zip(before, blocks)]
    bury((me, opp), e)
    if opp.life <= 0 or opp.lost:
        return e
    # Main 2
    sos_main2(me, e)
    for c in main2:
        resolve(c)
    e["main2"] = [c.name for c in main2]
    combat_impulse_main2(me, opp, step, e)
    lasting_abilities(me, opp, step, e, own_turn=True, mode="free")  # z. B. Grim Repriser nach dem Angriffs-Schaden
    exhaust_abilities(me, opp, step, e)
    life_token_instants(me, opp, step, e)
    room_of_refuge(me, step, e)
    planet_abilities(me, opp, step, e)
    untap_abilities(me, opp, step, e)
    tap_pings(me, opp, step, e, own_turn=True)
    rescue_girl(me, opp, step, e)
    identity_echo(me, opp, step, e)
    prepare_abilities(me, step, e)
    emrakul_exile(me, step, e)
    hapatra_untap(me, step, e)
    picard_tutor(me, opp, step, e)
    warp_core_phase(me, step, e)
    station_phase(me, opp, step, e)
    dathon_counters(me, opp, step, e)
    seven_upgrade(me, step, e)
    worf_counters(me, opp, step, e)
    nog_levels(me, opp, step, e)
    explosives_phase(me, opp, step, e)
    replicator_phase(me, step, e)
    q_copies(me, opp, step, e)
    genesis_swap(me, opp, step, e)
    if me.walkers:
        pw_phase(me, opp, step, e, "after")
    if walker_engine(me):
        walker_phase(me, opp, step, e, "after")
    else:
        _jace_activate(me, step, e, True)
    me.predrawn = Counter()
    # End Phase: Edgar ("if you didn't cast a spell this turn"), danach Instants und Flash des Gegners
    if not me.cast_count:
        for c in me.creatures:
            if c.card.endstep_counters:
                c.bonus += c.card.endstep_counters
    confidant_end_step(me, e)
    minamo_untap(me, opp, e)
    end_assimilate(me, opp, step, e)
    for p_ in (me, opp):  # Lyra, Tolarian Archangel: 3 oder mehr Karten in diesem Zug gezogen
        if p_.drawn - p_.drawn_mark >= 3:
            for c in list(p_.creatures):
                if c.card.draw3_token is not None and not c.dead:
                    make_tokens(p_, [(1, c.card.draw3_token)], step, e, p_.opponent, c.card.name)
    if any(c.card.end_untap_tokens and not c.dead for c in me.creatures):  # Jiang Yanggu, Never Alone
        for c in me.creatures:
            if c.card.is_token:
                c.tapped = False
    end_step_prepare((me, opp), e)
    for p_ in (me, opp):  # Splinter Twin: Kopien zu Beginn des Endsegments exilieren (kein Sterben)
        for c in list(p_.creatures):
            if c.exile_step is not None and c.exile_step <= step:
                p_.creatures.remove(c)
                e["events"].append(i18n.t("{p_}: Kopie von {c_card_name} exiliert", p_=i18n.t(p_.name), c_card_name=c.card.name))
    end_step_discards((me, opp), e)
    end_step_triggers(me, opp, e)
    sos_end_own(me, opp, step, e)
    lrell_surveil(me, e)
    end_step_sacrifices((me, opp), e)
    bury((me, opp), e)
    end_step_instants(opp, me, e, step)
    snw_sac_draw(opp, e)  # Warp Speed mit dem Rest des offenen Manas
    land_sac_abilities(opp, me, step, e)
    tap3_draws(opp, e)
    tap_pings(opp, me, step, e, own_turn=False)
    use_clues(opp, e)
    data_draw(opp, e)
    use_tea(opp, e)
    savvy_treasures(opp, e)
    use_food(opp, e)
    hand_limit(me, e)
    expire_impulse(me)
    cleanup((me, opp))
    return e


def hand_limit(p, e, size=7):
    """514.1: am Ende des eigenen Zugs auf die Handgroesse abwerfen (Auswahl wie beim Abwerfen)."""
    if p.no_hand_limit:  # "no maximum hand size until your next turn"
        p.no_hand_limit = False
        return
    over = len(p.hand) > size
    gone = []
    while len(p.hand) > size:
        card = choose_discard(p)
        p.hand.remove(card)
        p.graveyard.append(card)
        gone.append(card)
        e["events"].append(i18n.t("{p}: Handlimit – wirft {card_name} ab", p=i18n.t(p.name), card_name=card.name))
    if over:
        discarded(p, e, gone)


def cleanup(players):
    """Rundenende: Schaden, Pumps und verliehene Schluesselwoerter verfallen."""
    for p in players:
        gwyndala_revert(p)
        for v in list(p.vehicles):  # Crew endet: wieder ein Artefakt (gestorbene Fahrzeuge sind weg)
            if v["crewed"] is not None:
                if any(c is v["crewed"] for c in p.creatures):
                    v["tapped"] = v["crewed"].tapped
                    uncrew(p, v, None)
                else:
                    p.vehicles.remove(v)
        p.creatures[:] = [c for c in p.creatures if c.land_source is None]  # Hall of Echoes: wieder ein Land
        for c in p.creatures:
            c.damage, c.pump, c.tpump, c.touched, c.lifted, c.at_jace = 0, 0, 0, False, False, False
            c.at_pw = None
            c.extra = set()
            c.tdraw = 0
        p.surveilled = False
        p.gained = 0
        p.under_attack = False


def _finish(entry, me, opp):
    entry["life"] = {me.name: me.life, opp.name: opp.life}
    entry["board"] = {me.name: _desc(me.creatures), opp.name: _desc(opp.creatures)}
    entry["lands"] = {me.name: len(me.lands), opp.name: len(opp.lands)}
    entry["hand"] = {me.name: len(me.hand), opp.name: len(opp.hand)}


def play_game(cards_a, cards_b, a_starts, max_turns=20, mulligan=True, min_hand=5, a_never_concede=False):
    """Ein Spiel 'Wir' (cards_a) gegen 'Gegner' (cards_b). Gibt {winner: 'a'/'b'/None, round, log, opening} zurueck."""
    # Wir geben auf, wenn die Hand durch Mulligan unter min_hand faellt; der Gegner gibt nie auf
    # (a_never_concede: wir auch nicht, z. B. im Turnier zweier Gegnerdecks)
    a = Player("Wir", cards_a, mulligan, min_hand, never_concede=a_never_concede)
    b = Player("Gegner", cards_b, mulligan, min_hand, never_concede=True)
    result = {"winner": None, "round": 0, "log": [], "opening": {"Wir": [c.name for c in a.opening],
                                                                 "Gegner": [c.name for c in b.opening]},
              "mulligans": {"Wir": a.mulls, "Gegner": b.mulls}}
    if a.lost or b.lost:
        result["winner"] = None if a.lost and b.lost else ("b" if a.lost else "a")
        result["note"] = i18n.t("Spiel durch Mulligan verloren")
        return result
    order = [(a, b), (b, a)] if a_starts else [(b, a), (a, b)]
    step = 0
    for rnd in range(1, max_turns + 1):
        for me, opp in order:
            step += 1
            entry = take_turn(me, opp, step, rnd, skip_draw=(step == 1))
            _finish(entry, me, opp)
            result["log"].append(entry)
            result["round"] = rnd
            if game_lost(me) or game_lost(opp):
                loser = me if game_lost(me) else opp
                result["winner"] = "b" if loser is a else "a"
                break
        else:
            continue
        break
    result["stats"] = {key: {"Wir": getattr(a, attr), "Gegner": getattr(b, attr)}
                       for key, attr in (("combat", "dealt_combat"), ("direct", "dealt_direct"), ("deaths", "deaths"))}
    return result


def _end_life(game, who):
    log = game.get("log") or []
    return log[-1]["life"][who] if log and log[-1].get("life") else 20


def _max_gap(game, behind):
    """Groesster Rueckstand von 'behind' waehrend des Spiels (Leben des anderen minus eigene Leben)."""
    other = "Gegner" if behind == "Wir" else "Wir"
    return max((e["life"][other] - e["life"][behind] for e in game.get("log") or [] if e.get("life")), default=0)


def special_games(results):
    """Besondere Spiele: knappster Sieg (wenigste eigene Leben am Ende), knappste Niederlage (Gegner mit den wenigsten
    Leben am Ende), gedrehter Sieg (groesster Rueckstand zwischendurch), gedrehte Niederlage (groesster Vorsprung),
    laengstes Spiel (die meisten Runden, egal wie es ausging; bei Gleichstand die meisten Halbzuege)."""
    wins = [r for r in results if r["winner"] == "a"]
    losses = [r for r in results if r["winner"] == "b"]
    return {
        "closest_win": min(wins, key=lambda r: (_end_life(r, "Wir"), r["round"])) if wins else None,
        "closest_loss": min(losses, key=lambda r: (_end_life(r, "Gegner"), -r["round"])) if losses else None,
        "comeback_win": max(wins, key=lambda r: (_max_gap(r, "Wir"), -r["round"])) if wins else None,
        "comeback_loss": max(losses, key=lambda r: (_max_gap(r, "Gegner"), -r["round"])) if losses else None,
        "longest_game": max(results, key=lambda r: (r["round"], len(r["log"]))) if results else None,
    }


def battle(cards_a, cards_b, games, on_draw, max_turns=20, mulligan=True, min_hand=5):
    """Spielt games Spiele; on_draw: der Gegner beginnt. Gibt Siege, Niederlagen, Unentschieden, Kennzahlen, besondere
    Spiele (mit Protokoll), eine Liste aller Spiele und alle Spiele mit Protokoll (results_all) zurueck."""
    from collections import Counter
    out = {"games": games, "wins": 0, "losses": 0, "draws": 0, "win_rounds": [], "loss_rounds": [],
           "fastest_win": None, "fastest_loss": None, "mull_wins": 0, "mull_losses": 0, "win_by_round": Counter(),
           "end_life_win": [], "end_life_loss": [], "games_list": [], "results_all": []}
    played = []
    for n in range(games):
        r = play_game(cards_a, cards_b, not on_draw, max_turns, mulligan, min_hand)
        out["results_all"].append(r)
        mull = r.get("note") == i18n.t("Spiel durch Mulligan verloren")
        out["games_list"].append({"n": n, "winner": r["winner"], "round": r["round"], "mulligans": r["mulligans"],
                                  "mulligan_loss": mull,
                                  "life": {"Wir": _end_life(r, "Wir"), "Gegner": _end_life(r, "Gegner")}})
        if r["winner"] == "a":
            out["wins"] += 1
        elif r["winner"] == "b":
            out["losses"] += 1
        else:
            out["draws"] += 1
        if mull:  # zaehlt, aber nicht fuer Runden, Kennzahlen und besondere Spiele
            out["mull_wins" if r["winner"] == "a" else "mull_losses"] += 1 if r["winner"] else 0
            continue
        played.append(r)
        if r["winner"] == "a":
            out["win_rounds"].append(r["round"])
            out["win_by_round"][r["round"]] += 1
            out["end_life_win"].append(_end_life(r, "Wir"))
            if out["fastest_win"] is None or r["round"] < out["fastest_win"]["round"]:
                out["fastest_win"] = r
        elif r["winner"] == "b":
            out["loss_rounds"].append(r["round"])
            out["end_life_loss"].append(_end_life(r, "Gegner"))
            if out["fastest_loss"] is None or r["round"] < out["fastest_loss"]["round"]:
                out["fastest_loss"] = r
    out.update(special_games(played))
    # Lebenspunkte nach jeder Runde (nach Spielende gilt der letzte Stand)
    rounds = max((r["round"] for r in played), default=0)
    curve = {"Wir": [0.0] * rounds, "Gegner": [0.0] * rounds}
    for r in played:
        last = {"Wir": 20, "Gegner": 20}
        by_round = {}
        for e in r["log"]:
            if e.get("life"):
                by_round[e["round"]] = dict(e["life"])
        for i in range(rounds):
            last = by_round.get(i + 1, last)
            for who in curve:
                curve[who][i] += last[who]
    n_played = len(played) or 1
    out["life_curve"] = {who: [v / n_played for v in vals] for who, vals in curve.items()}
    for key in ("combat", "direct", "deaths"):
        name = {"combat": "combat_damage", "direct": "direct_damage", "deaths": "deaths"}[key]
        out[name] = {who: sum(r["stats"][key][who] for r in played) / n_played for who in ("Wir", "Gegner")}
    return out
