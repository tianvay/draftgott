"""Draft-Rueckschau (Nutzer 09.12.2026, --rueckschau, im Launcher "Was haette ich anders picken koennen?"): die im
Live-Draft gespeicherten Packs (draftstatistik.json, "packs" je Draft, siehe components/draftstats.py) als Bildansicht
in berichte/draftrueckschau.html, ausserhalb von Obsidian.

Je Pack (P1p1, P1p2 ...; ein neues Pack beginnt, wenn das Pack wieder mehr Karten hat als das vorige) stehen die Karten
nach den Punkten des Live-Drafts (components/cardarchetypes.rank, mit deiner Kategorie, Archetyp-Zuordnung und dem
Synergie-Zuwachs zu den bisherigen Picks). Zwei Sichten:
  - "Damals": Archetyp so erkannt, wie ihn der Live-Draft aus den Picks bis zu diesem Pack sah.
  - "Mit Endarchetyp": Archetyp des fertigen Decks (draftstats.record_archetype), also mit dem Wissen von heute.
Empfehlung sind die besten k Karten (k = eigene Picks aus dem Pack, bei Pick Two 2). Abweichung heisst: die eigenen
Picks haben zusammen weniger Punkte als die Empfehlung ("lost" = Unterschied); gleich viele Punkte sind keine
Abweichung. Bewertet wird mit den Kategorien und Zuordnungen von heute, nicht mit denen am Drafttag.
Packs ohne eigenen Pick (das offene Pack am Ende eines abgebrochenen Drafts) fehlen.
"""
import pathlib
import sys
import urllib.error
import webbrowser

from components import archetypes as set_archetypes
from components import cardarchetypes
from components import draftstats as ds
from components import paths
from components import ratings as card_ratings
from components import symbols
from components.html_base import esc, html_cost
from components.i18n import html_lang, is_en, t
from components.scryfall import fetch_cards_cached
from components.theme import FONT_MONO, theme_css

OUT_NAME = "draftrueckschau.html"
MISSES = 5  # so viele groesste Abweichungen je Draft


def card_summary(sc, name):
    """Kartendaten wie im Live-Draft (erst beim Aufruf geladen, damit der Launcher fuer count_reviewable leicht bleibt)."""
    from components.livedraft import card_summary as summary
    return summary(sc, name)


def pack_labels(packs):
    """["P1p1", "P1p2", ...]: ein neues Pack beginnt, wenn das Pack wieder mehr Karten hat als das vorige."""
    out, number, pick, prev = [], 0, 0, None
    for p in packs:
        size = len(p.get("cards") or [])
        if prev is None or size > prev:
            number, pick = number + 1, 0
        pick, prev = pick + 1, size
        out.append(f"P{number}p{pick}")
    return out


def count_reviewable(data):
    """Zahl der Drafts mit gespeicherten Packs (fuer den Launcher)."""
    return sum(1 for r in (data or {}).get("drafts", []) if isinstance(r, dict) and _has_picks(r))


def _has_picks(rec):
    return any(p.get("picked") for p in rec.get("packs") or [])


def _colors(cards):
    out = {}
    for name, sc in (cards or {}).items():
        faces = sc.get("card_faces") or []
        out[name] = sc.get("colors") or (faces[0].get("colors") if faces else None) or []
    return out


def _mark(ranked, picked):
    """Index-Menge der eigenen Picks in der Rangliste (bei zwei gleichen Karten nur so viele wie genommen)."""
    left, out = list(picked), set()
    for i, c in enumerate(ranked):
        if c["name"] in left:
            left.remove(c["name"])
            out.add(i)
    return out


def _judge(ranked, picked):
    """(Empfehlung als Indexe, eigene Picks als Indexe, verlorene Punkte)."""
    k = len(picked)
    top = set(range(min(k, len(ranked))))
    mine = _mark(ranked, picked)
    lost = round(sum(ranked[i]["points"] for i in top) - sum(ranked[i]["points"] for i in mine), 1)
    return top, mine, max(lost, 0)


def review_draft(rec, cards, ratings, assign, best, stats=None):
    """Rueckschau eines Drafts: {"final", "rows": [{"label", "size", "arch", "cards", "deviation", "lost",
    "hind_deviation", "hind_lost"}], "picks", "matches", "hind_matches", "misses", "hind_misses"}.
    cards: Scryfall-Daten je Name; stats: Zahlen je Karte aus der Draft-Statistik (eigene Siegquote)."""
    code = (rec.get("set") or "").upper()
    found = set_archetypes.for_set(code)
    colors = _colors(cards)
    final = ds.record_archetype(rec, colors, assign, ratings)
    deck = (rec.get("deck") or {}).get("main") or {}
    summaries = {}

    def card(name):
        if name not in summaries:
            summaries[name] = card_summary((cards or {}).get(name), name)
        return summaries[name]

    packs = rec.get("packs") or []
    labels = pack_labels(packs)
    rows, pool = [], []
    for label, p in zip(labels, packs):
        picked = list(p.get("picked") or [])
        names = list(p.get("cards") or [])
        if not picked or not names:
            continue
        pack = [card(n) for n in names]
        detect = cardarchetypes.detect([dict(c, qty=1) for c in pool], assign, ratings, found)
        now = cardarchetypes.rank(pack, ratings, assign, detect["main"], best, detect, pool=pool)
        hind = cardarchetypes.rank(pack, ratings, assign, final, best, None, pool=pool)
        top, mine, lost = _judge(now, picked)
        htop, hmine, hlost = _judge(hind, picked)
        hind_pos = {}  # Platz und Punkte jeder Karte in der Rueckblick-Rangliste (gleiche Namen der Reihe nach)
        for j, c in enumerate(hind):
            hind_pos.setdefault(c["name"], []).append((j, c["points"], j in htop))
        out = []
        for i, c in enumerate(now):
            j, hp, ht = hind_pos[c["name"]].pop(0)
            out.append({"name": c["name"], "image": c.get("image"), "rating": c["rating"], "level": c["level"],
                        "points": c["points"], "synergy": c.get("synergy") or 0, "mine": i in mine, "top": i in top,
                        "hind_points": hp, "hind_top": ht, "hind_order": j, "deck": c["name"] in deck,
                        "stats": (stats or {}).get(c["name"])})
        rows.append({"label": label, "size": len(names), "arch": detect["main"], "picked": picked, "cards": out,
                     "deviation": lost > 0, "lost": lost, "hind_deviation": hlost > 0, "hind_lost": hlost,
                     "better": [now[i]["name"] for i in sorted(top - mine)],
                     "hind_better": [hind[i]["name"] for i in sorted(htop - hmine)]})
        pool += [card(n) for n in picked]

    def misses(key, better):
        worst = sorted((r for r in rows if r[key] > 0), key=lambda r: -r[key])[:MISSES]
        return [{"label": r["label"], "took": r["picked"], "better": r[better], "lost": r[key]} for r in worst]

    return {"final": final, "rows": rows, "picks": len(rows),
            "matches": sum(1 for r in rows if not r["deviation"]),
            "hind_matches": sum(1 for r in rows if not r["hind_deviation"]),
            "misses": misses("lost", "better"), "hind_misses": misses("hind_lost", "hind_better")}


# ---------- Seite ----------

def _num(x):
    s = f"{x:.1f}".rstrip("0").rstrip(".")
    return s if is_en() else s.replace(".", ",")


def _mana(key):
    return html_cost("".join("{" + c + "}" for c in key or ""))


def _arch_label(key, names):
    if not key:
        return t("Archetyp offen")
    return f'{_mana(key)} {esc(names.get(key, key))}'


RATING_LABEL = {"matchwinner": "Matchwinner", "splashworthy": "Splashworthy", "mustplay": "MustPlay",
                "playable": "Playable", "filler": "Filler", "neverplay": "NeverPlay", "": "ohne Kategorie"}


def _card(c, image_of):
    cls = ["cd"] + [k for k in ("mine", "top", "deck") if c[k]] + (["htop"] if c["hind_top"] else [])
    st = c.get("stats") or {}
    rate = ""
    if st.get("games"):
        pct = round(100 * st["wins"] / st["games"])
        rate = (f'<span class="wr" title="{esc(t("Deine Siegquote mit der Karte im Deck: {w} von {g} Games", w=st["wins"], g=st["games"]))}">'
                f'{pct} %</span>')
    tip = [c["name"], t(RATING_LABEL.get(c["rating"], c["rating"]))]
    if c["synergy"]:
        tip.append(t("Synergie +{n}", n=_num(c["synergy"])))
    deck = f'<span class="dk">{t("im Deck")}</span>' if c["deck"] else ""
    img = image_of(c)
    face = (f'<img src="{esc(img)}" alt="{esc(c["name"])}" loading="lazy">' if img
            else f'<span class="noimg">{esc(c["name"])}</span>')
    tags = ""
    if c["mine"]:
        tags += f'<span class="tag t-mine">{t("Dein Pick")}</span>'
    tags += f'<span class="tag t-top">★ {t("Empfehlung")}</span>'
    return (f'<div class="{" ".join(cls)}" style="--o:{c["order"]};--h:{c["hind_order"]}" title="{esc(" · ".join(tip))}">'
            f'{face}<div class="tags">{tags}</div>'
            f'<span class="pt p-now">{_num(c["points"])}</span><span class="pt p-hind">{_num(c["hind_points"])}</span>'
            f'{deck}{rate}</div>')


def _thumbs(names, image_of):
    out = []
    for n in names:
        img = image_of({"name": n})
        out.append(f'<span class="th" title="{esc(n)}">' + (f'<img src="{esc(img)}" alt="" loading="lazy">' if img else "")
                   + f'<b>{esc(n)}</b></span>')
    return "".join(out)


def _misses(items, image_of):
    if not items:
        return f'<p class="none">{t("Keine Abweichung: jeder Pick war so gut wie die Empfehlung.")}</p>'
    rows = "".join(f'<div class="ms"><span class="lb">{esc(m["label"])}</span>'
                   f'<span class="took">{_thumbs(m["took"], image_of)}</span><span class="arrow">→</span>'
                   f'<span class="better">{_thumbs(m["better"], image_of)}</span>'
                   f'<span class="lost">−{_num(m["lost"])}</span></div>' for m in items)
    return f'<div class="misses">{rows}</div>'


def _tile(big, small, cls=""):
    return f'<div class="kp {cls}"><b>{big}</b><span>{small}</span></div>'


def _draft_meta(rec, rv, names):
    st = ds.run_state(rec)
    fmt = ds.FORMATS[st["format"]]["label"]
    return {"date": rec.get("started") or "", "fmt": fmt, "fmt_key": st["format"],
            "record": f'{st["wins"]}-{st["losses"]}', "arch": _arch_label(rv["final"], names)}


def _draft_html(idx, rec, rv, names, image_of):
    meta = _draft_meta(rec, rv, names)
    n = rv["picks"] or 1
    share_now = round(100 * rv["matches"] / n)
    share_hind = round(100 * rv["hind_matches"] / n)
    lost_now = _num(sum(r["lost"] for r in rv["rows"]))
    lost_hind = _num(sum(r["hind_lost"] for r in rv["rows"]))
    tiles = (_tile(f'<i class="v-now">{share_now} %</i><i class="v-hind">{share_hind} %</i>',
                   f'<i class="v-now">{t("wie die Empfehlung: {a} von {b} Picks", a=rv["matches"], b=rv["picks"])}</i>'
                   f'<i class="v-hind">{t("wie die Empfehlung: {a} von {b} Picks", a=rv["hind_matches"], b=rv["picks"])}</i>',
                   "share")
             + _tile(f'<i class="v-now">{lost_now}</i><i class="v-hind">{lost_hind}</i>', t("Punkte liegen gelassen"))
             + _tile(meta["arch"], t("Archetyp des fertigen Decks"))
             + _tile(esc(meta["record"]), t("Matches"), "rec"))
    rows = []
    for r in rv["rows"]:
        for i, c in enumerate(r["cards"]):
            c["order"] = i
        cards = "".join(_card(c, image_of) for c in r["cards"])
        info_now = _arch_label(r["arch"], names)
        dev = (f'<span class="dv v-now">{"−" + _num(r["lost"]) if r["deviation"] else "✓"}</span>'
               f'<span class="dv v-hind">{"−" + _num(r["hind_lost"]) if r["hind_deviation"] else "✓"}</span>')
        rows.append(f'<div class="pk{" dev" if r["deviation"] else ""}{" hdev" if r["hind_deviation"] else ""}">'
                    f'<div class="pl"><b>{esc(r["label"])}</b><small>{t("{n} Karten", n=r["size"])}</small>'
                    f'<small class="v-now">{info_now}</small>{dev}</div>'
                    f'<div class="cards">{cards}</div></div>')
    return (f'<section class="draft" data-draft="{idx}"{"" if idx == 0 else " hidden"}>'
            f'<div class="kpis">{tiles}</div>'
            f'<h2>{t("Größte Abweichungen")}</h2>'
            f'<div class="v-now">{_misses(rv["misses"], image_of)}</div>'
            f'<div class="v-hind">{_misses(rv["hind_misses"], image_of)}</div>'
            f'<h2>{t("Alle Packs")}</h2><div class="packs">{"".join(rows)}</div>'
            f'<p class="nodev">{t("Keine Abweichung in diesem Draft.")}</p></section>')


def render_review(data, cards, ratings, assign, best):
    """HTML der Draft-Rueckschau aller Drafts mit gespeicherten Packs, neueste zuerst."""
    symbols.reset_used()
    records = [r for r in (data or {}).get("drafts", []) if isinstance(r, dict) and _has_picks(r)]
    order = sorted(enumerate(records), key=lambda ir: (ir[1].get("started") or "", ir[0]), reverse=True)
    summaries = {}

    def image_of(c):
        name = c["name"]
        if "image" in c:
            return c["image"]
        if name not in summaries:
            summaries[name] = card_summary((cards or {}).get(name), name).get("image")
        return summaries[name]

    stats_by_set = {}
    chips, bodies = [], []
    for idx, (_i, rec) in enumerate(order):
        code = (rec.get("set") or "").upper()
        if code not in stats_by_set:
            stats_by_set[code] = ds.card_stats(data, code or None)
        names = {a["colors"]: a["name"] for a in set_archetypes.for_set(code) or []}
        rv = review_draft(rec, cards, ratings, assign, best, stats=stats_by_set[code])
        meta = _draft_meta(rec, rv, names)
        chips.append(f'<button class="dchip{" on" if idx == 0 else ""}" data-pick="{idx}" '
                     f'data-final="{1 if rv["final"] else 0}">'
                     f'<span class="dd">{esc(meta["date"])} · {esc(code)}</span>'
                     f'<span class="df">{esc(meta["fmt"])} · {esc(meta["record"])}</span>'
                     f'<span class="da">{meta["arch"]}</span></button>')
        bodies.append(_draft_html(idx, rec, rv, names, image_of))
    if not records:
        main = (f'<div class="empty">{t("Noch keine Drafts mit gespeicherten Packs. Seit dem Pack-Protokoll merkt sich der Live-Draft jedes Pack, das beim Draften ankommt; nach dem nächsten Live-Draft steht er hier.")}</div>')
    else:
        controls = (f'<div class="ctl"><span class="seg" role="group" aria-label="{esc(t("Bewertung"))}">'
                    f'<button class="sbtn on" data-view="now" title="{esc(t("Archetyp, wie ihn der Live-Draft aus den Picks bis zu diesem Pack sah"))}">{t("Damals")}</button>'
                    f'<button class="sbtn" data-view="hind" title="{esc(t("Archetyp des fertigen Decks: was mit dem Wissen von heute besser gewesen wäre"))}">{t("Mit Endarchetyp")}</button></span>'
                    f'<label class="only"><input type="checkbox" id="only"> {t("Nur Abweichungen")}</label>'
                    f'<span class="legend"><i class="lg-mine"></i>{t("Dein Pick")}<i class="lg-top"></i>{t("Empfehlung")}'
                    f'<i class="lg-pt">3</i>{t("Punkte wie im Live-Draft")}</span></div>')
        main = (f'<nav class="drafts">{"".join(chips)}</nav>{controls}'
                f'<p class="intro">{t("Je Pack stehen die Karten nach den Punkten des Live-Drafts (deine Kategorie, Archetyp-Zuordnung und Synergie zu den Picks davor), die beste zuerst. Gerechnet wird mit deinen Bewertungen von heute. „Damals“ nimmt den Archetyp, den der Live-Draft bis dahin erkannt hatte, „Mit Endarchetyp“ den des fertigen Decks.")}</p>'
                f'{"".join(bodies)}')
    css = CSS + symbols.symbol_css(symbols.used()) + theme_css()
    return (f'<!DOCTYPE html><html lang="{html_lang()}"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{t("Draft-Rückschau")}</title><style>{css}</style></head><body class="now">'
            f'<header class="top"><h1>{t("Draft-Rückschau")}</h1>'
            f'<span class="sub">{t("Was hätte ich anders picken können?")}</span></header>'
            f'<main>{main}</main>'
            f'<footer>{t("Erzeugt mit mtg_sim.py · Kartendaten und Bilder von Scryfall")}</footer>'
            f'<script>{JS}</script></body></html>')


def run(args, fetch=fetch_cards_cached, out_dir=None):
    """Schreibt die Draft-Rueckschau und oeffnet sie (ausser mit --nicht-oeffnen)."""
    data = ds.load_stats(paths.data_file(args.statistik))
    names = sorted({n for r in data.get("drafts", []) for p in r.get("packs") or [] for n in p.get("cards") or []})
    try:
        cards = fetch(names) if names else {}
    except (urllib.error.URLError, OSError) as e:
        print(t("Scryfall nicht erreichbar, Rückschau ohne Kartendaten: {e}", e=e), file=sys.stderr)
        cards = {}
    assign = cardarchetypes.load_assign(paths.data_file(args.archetypen))
    best = cardarchetypes.load_best(paths.data_file(args.archetypen))
    ratings = card_ratings.load_ratings(paths.data_file(args.bewertung))
    folder = pathlib.Path(out_dir) if out_dir else paths.REPORT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / OUT_NAME
    out.write_text(render_review(data, cards, ratings, assign, best), encoding="utf-8")
    print(t("Draft-Rückschau gespeichert: {path}", path=out), file=sys.stderr)
    if not args.nicht_oeffnen:
        try:
            webbrowser.open(out.resolve().as_uri())
        except Exception:  # noqa: BLE001 - ohne Browser bleibt die Datei
            pass
    return out


CSS = """
:root{--mono:""" + FONT_MONO + """}
*{box-sizing:border-box}
body{margin:0;font-size:14.5px;line-height:1.45}
header.top{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 16px;padding:16px 26px}
header.top h1{margin:0;font-size:22px}
header.top .sub{color:var(--dg-muted)}
main{max-width:1500px;margin:0 auto;padding:18px 26px 40px}
footer{color:var(--dg-muted);font-size:12px;text-align:center;padding:16px}
.empty{background:var(--dg-panel);border:1px solid var(--dg-line);border-radius:12px;padding:22px;color:var(--dg-muted)}
.drafts{display:flex;gap:10px;overflow-x:auto;padding-bottom:6px}
.dchip{font:inherit;text-align:left;cursor:pointer;color:var(--dg-text);background:var(--dg-panel);border:1px solid var(--dg-line);
  border-radius:10px;padding:9px 13px;display:flex;flex-direction:column;gap:2px;min-width:180px;flex:none}
.dchip:hover{border-color:var(--dg-line2)}
.dchip.on{border-color:var(--dg-accent);background:linear-gradient(160deg,rgba(59,227,208,.14),rgba(59,227,208,0) 70%),var(--dg-panel)}
.dchip .dd{font-family:var(--mono,monospace);font-size:12px;color:var(--dg-muted)}
.dchip .df{font-weight:600}
.dchip .da{font-size:13px}
.ctl{display:flex;flex-wrap:wrap;align-items:center;gap:10px 18px;margin:16px 0 6px}
.seg{display:inline-flex;border:1px solid var(--dg-line2);border-radius:8px;overflow:hidden}
.sbtn{font:inherit;cursor:pointer;background:var(--dg-panel2);color:var(--dg-text);border:0;padding:7px 14px}
.sbtn+.sbtn{border-left:1px solid var(--dg-line2)}
.sbtn.on{background:var(--dg-accent);color:var(--dg-on-accent);font-weight:600}
.sbtn:disabled{opacity:.45;cursor:default}
.only{display:flex;gap:6px;align-items:center;cursor:pointer}
.legend{display:flex;gap:6px;align-items:center;color:var(--dg-muted);font-size:12.5px;margin-left:auto}
.legend i{display:inline-block;width:14px;height:14px;border-radius:4px;margin-left:8px}
.lg-mine{border:2px solid var(--dg-accent)}
.lg-top{border:2px dashed var(--dg-amber)}
.lg-pt{font-style:normal;font-family:var(--mono,monospace);font-size:10px;width:auto!important;padding:0 4px;
  background:#000a;color:var(--dg-text);line-height:14px}
.intro{color:var(--dg-muted);font-size:13px;max-width:980px;margin:4px 0 14px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:8px}
.kp{background:var(--dg-panel);border:1px solid var(--dg-line);border-radius:12px;padding:14px 16px;display:flex;flex-direction:column;gap:2px}
.kp b{font-size:26px;font-weight:700;letter-spacing:-.01em}
.kp span{color:var(--dg-muted);font-size:13px}
.kp i{font-style:normal}
.kp.share b{color:var(--dg-accent)}
h2{font-size:15px;text-transform:uppercase;letter-spacing:.08em;color:var(--dg-muted);margin:24px 0 10px;font-weight:600}
.misses{display:flex;flex-direction:column;gap:8px}
.ms{display:grid;grid-template-columns:56px minmax(0,1fr) 22px minmax(0,1fr) 60px;gap:10px;align-items:center;
  background:var(--dg-panel);border:1px solid var(--dg-line);border-radius:10px;padding:8px 12px}
.ms .lb{font-family:var(--mono,monospace);font-weight:600}
.ms .arrow{color:var(--dg-muted);text-align:center}
.ms .lost{font-family:var(--mono,monospace);color:var(--dg-bad);text-align:right;font-weight:600}
.took,.better{display:flex;gap:8px;flex-wrap:wrap}
.th{display:inline-flex;align-items:center;gap:7px;min-width:0}
.th img{width:34px;height:47px;object-fit:cover;border-radius:4px;flex:none}
.th b{font-weight:500;font-size:13px}
.took .th b{color:var(--dg-muted)}
.better .th b{color:var(--dg-amber)}
.none,.nodev{color:var(--dg-muted)}
.nodev{display:none}
.packs{display:flex;flex-direction:column;gap:10px}
.pk{display:grid;grid-template-columns:92px 1fr;gap:12px;background:var(--dg-panel);border:1px solid var(--dg-line);
  border-radius:12px;padding:10px 12px}
body.now .pk.dev,body.hind .pk.hdev{border-color:#5a4520}
.pl{display:flex;flex-direction:column;gap:3px;font-size:12px;color:var(--dg-muted)}
.pl b{font-family:var(--mono,monospace);font-size:16px;color:var(--dg-text)}
.dv{font-family:var(--mono,monospace);font-size:15px;font-weight:700;color:var(--dg-good);margin-top:4px}
body.now .pk.dev .dv.v-now,body.hind .pk.hdev .dv.v-hind{color:var(--dg-bad)}
.cards{display:flex;flex-wrap:wrap;gap:8px}
.cd{order:var(--o);position:relative;width:118px;border-radius:7px;opacity:.5;transition:opacity .12s,transform .12s}
body.hind .cd{order:var(--h)}
.cd:hover{opacity:1;transform:scale(1.9);z-index:5;box-shadow:0 10px 30px #000c}
.cd img{display:block;width:100%;border-radius:6px}
.cd .noimg{display:flex;align-items:center;justify-content:center;text-align:center;height:165px;padding:8px;
  border:1px solid var(--dg-line2);border-radius:6px;background:var(--dg-panel2);font-size:12px}
.cd.mine{opacity:1;outline:3px solid var(--dg-accent);outline-offset:1px}
body.now .cd.top,body.hind .cd.htop{opacity:1}
body.now .cd.top:not(.mine),body.hind .cd.htop:not(.mine){outline:3px dashed var(--dg-amber);outline-offset:1px}
.tags{position:absolute;left:4px;right:4px;top:4px;display:flex;flex-direction:column;gap:3px;align-items:flex-start}
.tag{font-size:10.5px;font-weight:700;border-radius:4px;padding:1px 5px;line-height:15px}
.t-mine{background:var(--dg-accent);color:var(--dg-on-accent)}
.t-top{background:var(--dg-amber);color:#2a1c00;display:none}
body.now .cd.top .t-top,body.hind .cd.htop .t-top{display:inline-block}
.pt{position:absolute;right:4px;bottom:4px;font-family:var(--mono,monospace);font-size:12px;font-weight:700;
  background:#000c;color:var(--dg-text);border-radius:4px;padding:0 5px}
.p-hind,body.hind .p-now{display:none}
body.hind .p-hind{display:inline}
.dk{position:absolute;left:4px;bottom:4px;font-size:10px;background:#000c;color:var(--dg-good);border-radius:4px;padding:0 4px}
.wr{position:absolute;right:4px;bottom:24px;font-family:var(--mono,monospace);font-size:10.5px;background:#000c;
  color:var(--dg-muted);border-radius:4px;padding:0 4px}
.v-hind,body.hind .v-now{display:none}
body.hind .v-hind{display:revert}
body.only.now .pk:not(.dev),body.only.hind .pk:not(.hdev){display:none}
body.only.now .draft:not(:has(.pk.dev)) .nodev,body.only.hind .draft:not(:has(.pk.hdev)) .nodev{display:block}
@media (prefers-reduced-motion:reduce){.cd{transition:none}.cd:hover{transform:none}}
@media (max-width:760px){main{padding:14px}.pk{grid-template-columns:1fr}.cd{width:96px}.legend{margin-left:0}
  .ms{grid-template-columns:48px 1fr;}.ms .arrow{display:none}}
"""

JS = """
const B=document.body;
function pick(i){
  document.querySelectorAll('.draft').forEach(s=>s.hidden=s.dataset.draft!==String(i));
  document.querySelectorAll('.dchip').forEach(c=>c.classList.toggle('on',c.dataset.pick===String(i)));
  const chip=document.querySelector('.dchip[data-pick="'+i+'"]');
  const hb=document.querySelector('.sbtn[data-view="hind"]');
  if(hb){hb.disabled=chip&&chip.dataset.final!=="1";if(hb.disabled)view('now')}
}
function view(v){
  B.classList.toggle('now',v==='now');B.classList.toggle('hind',v==='hind');
  document.querySelectorAll('.sbtn').forEach(b=>b.classList.toggle('on',b.dataset.view===v));
}
document.querySelectorAll('.dchip').forEach(c=>c.addEventListener('click',()=>pick(c.dataset.pick)));
document.querySelectorAll('.sbtn').forEach(b=>b.addEventListener('click',()=>{if(!b.disabled)view(b.dataset.view)}));
const only=document.getElementById('only');
if(only)only.addEventListener('change',()=>B.classList.toggle('only',only.checked));
if(document.querySelector('.dchip'))pick(0);
"""
