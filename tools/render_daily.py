#!/usr/bin/env python3
"""
render_daily.py - GOLDBLESSYOU
Genere la story Daily (JPEG 1080x1920) a partir du JSON daily du bot et des infos du Daily Market Watch.

Exemple :
  python3 render_daily.py --json daily_2026-11-09.json --out 2026-11-09_daily.jpg \
      --prev-close 4070.10 --prev-close-pct -0.42 --prev-day Fri \
      --catalyst-title "US CPI · Tue 14:30 CET" --catalyst-desc "October US inflation report — tier-1 release"

Aucune donnee inventee : sans --prev-close la pastille est omise, sans --catalyst-title le bloc catalyseur est omis.
Le biais affiche est UNIQUEMENT celui du bot (H4).
Graphique : si candles_h1 est present, chandeliers H1 + resistance / pivot / cloture veille / support
(remplace les tuiles de niveaux) ; cloture veille lue dans prev_close du JSON si --prev-close absent.
Garde-fou swing : si key_support / key_resistance est deja casse par les bougies affichees, il est remplace par
support_20p / resistance_20p du bot (message "NIVEAUX :" sur stderr, a reporter dans l apercu).
Niveaux cles : lus dans levels du JSON (key_resistance|resistance_vwap_daily, ema50 (H1, ou ema50_tf), key_support) ; nuls -> omis.
Necessite Playwright (python) avec Chromium.
"""
import argparse
import html
import json
import sys
from datetime import date
from pathlib import Path
from string import Template

HANDLE = "@goldblessyou.xau"
GOLD, BULL, BEAR, NEUTRAL = "#D9B44A", "#5FD38D", "#FF7A5C", "#C9C2B3"
REGIMES = {"trend": "Trend", "weak_trend": "Weak trend", "range": "Range", "compression": "Compression"}
ICON_UP = '<path d="M3 17l6-6 4 4 8-8"></path><path d="M21 13V7h-6"></path>'
ICON_DOWN = '<path d="M3 7l6 6 4-4 8 8"></path><path d="M21 11v6h-6"></path>'
ICON_FLAT = '<path d="M3 12h18"></path>'

PAGE = Template("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Daily $date_iso</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&amp;family=Space+Grotesk:wght@500;600;700&amp;display=block" rel="stylesheet">
<style>body{margin:0;background:#0F0E0C}</style></head><body>
<div style="width: 1080px; height: 1920px; box-sizing: border-box; background: #0F0E0C; color: #F5F1E8; font-family: Inter, system-ui, sans-serif; padding: $pad_top 88px $pad_bottom; display: flex; flex-direction: column; justify-content: space-between; overflow: hidden">
<div style="display: flex; flex-direction: column; gap: $gap">
<div style="display: flex; justify-content: space-between; align-items: center; font-size: 26px; letter-spacing: 0.18em; text-transform: uppercase; font-weight: 600">
<span style="color: #D9B44A">Daily · Gold</span><span style="color: #A69F90">$date_label</span></div>
<div style="display: flex; flex-direction: column; gap: 8px">
<div style="font-family: 'Space Grotesk', sans-serif; font-size: 52px; font-weight: 600; letter-spacing: 0.02em">XAU/USD</div>
<div style="font-family: 'Space Grotesk', sans-serif; font-size: $price_size; line-height: 1; font-weight: 700; letter-spacing: -0.03em; font-variant-numeric: tabular-nums; color: #D9B44A">$price</div>
<div style="font-size: 28px; color: #A69F90">Personal Analysis · $time CET</div>
<div style="display: flex; gap: 16px; flex-wrap: wrap; margin-top: 16px">$pills</div></div>
<div style="background: #1A1815; border: 1px solid #2E2A22; border-radius: 36px; padding: $bias_pad; display: flex; flex-direction: column; gap: $bias_gap">
<span style="font-size: 26px; letter-spacing: 0.16em; text-transform: uppercase; color: #A69F90; font-weight: 600">H4 bias</span>
<div style="display: flex; align-items: center; gap: 20px; font-family: 'Space Grotesk', sans-serif; font-size: $bias_size; line-height: 1; font-weight: 700; color: $bias_color">
<svg width="$bias_icon" height="$bias_icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">$bias_paths</svg>$bias_label</div>
<div style="display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 20px">$tiles</div></div>
<div style="$decision_box; border-radius: 28px; padding: $decision_pad; display: flex; align-items: center; justify-content: space-between; gap: 24px">
<span style="display: flex; flex-direction: column; gap: $decision_gap"><span style="font-size: 22px; letter-spacing: 0.16em; text-transform: uppercase; color: $decision_title_color; font-weight: 600">$decision_title</span><span style="font-size: $decision_text_size; line-height: 1.35">$decision_text</span></span>
<span style="font-family: 'Space Grotesk', sans-serif; font-size: $decision_size; line-height: 1; font-weight: 700; color: $decision_color">$decision</span></div>
$levels
$catalyst
</div>
<div style="display: flex; flex-direction: column; gap: 12px; align-items: center; text-align: center">
<span style="font-family: 'Space Grotesk', sans-serif; font-size: 34px; font-weight: 600">$handle</span>
<span style="font-size: 24px; color: #A69F90">Personal view — Not financial advice (NFA)</span></div>
</div></body></html>""")

PILL = ('<span style="display: inline-flex; align-items: center; padding: 12px 22px; border-radius: 999px; '
        'background: #1A1815; color: #C9C2B3; font-size: 26px; font-variant-numeric: tabular-nums">{}</span>')
TILE = ('<div style="background: #0F0E0C; border-radius: 24px; padding: 22px 26px; display: flex; flex-direction: column; gap: 6px">'
        '<span style="font-size: 22px; color: #A69F90">{}</span><span style="font-family: \'Space Grotesk\', sans-serif; '
        'font-size: {}px; font-weight: 700; white-space: nowrap; font-variant-numeric: tabular-nums">{}</span></div>')
CATALYST = Template("""<div style="border: 2px solid #D9B44A; border-radius: 36px; padding: 30px 40px; display: flex; align-items: center; gap: 32px">
<svg width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="#D9B44A" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"></circle><path d="M12 7v5l3 2"></path></svg>
<div style="display: flex; flex-direction: column; gap: 6px">
<span style="font-size: 24px; letter-spacing: 0.16em; text-transform: uppercase; color: #A69F90; font-weight: 600">Next catalyst</span>
<span style="font-family: 'Space Grotesk', sans-serif; font-size: $size; line-height: 1; font-weight: 700; color: #D9B44A">$title</span>
<span style="font-size: 26px">$desc</span></div></div>""")
LEVELS = Template("""<div style="background: #1A1815; border: 1px solid #2E2A22; border-radius: 36px; padding: 30px 40px; display: flex; flex-direction: column; gap: 20px">
<span style="font-size: 24px; letter-spacing: 0.16em; text-transform: uppercase; color: #A69F90; font-weight: 600">Key levels · bot</span>
<div style="display: grid; grid-template-columns: repeat($n, minmax(0, 1fr)); gap: 20px">$tiles</div></div>""")
LEVEL_TILE = ('<div style="background: #0F0E0C; border-radius: 24px; padding: 20px 24px; display: flex; flex-direction: column; gap: 6px">'
              '<span style="font-size: 22px; color: {}">{}</span><span style="font-family: \'Space Grotesk\', sans-serif; '
              'font-size: 36px; font-weight: 700; white-space: nowrap; font-variant-numeric: tabular-nums">{}</span></div>')


def first(d, *keys):
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return None


def fix_broken_swings(levels, candles):
    """Garde-fou : un swing low enfonce par une bougie POSTERIEURE a sa formation (ou un swing high depasse) est deja casse.
    On le remplace par le plus bas/haut sur 20 periodes du bot (support_20p / resistance_20p), si celui-ci tient sur
    ces memes bougies ; sinon on garde la valeur du bot. Chaque cas est signale. Bougie de formation = celle dont le
    plus bas (ou plus haut) egale le swing ; introuvable -> swing anterieur au graphique, toutes les bougies lui sont
    posterieures."""
    cs = [c for c in (candles or []) if c.get("l") is not None and c.get("h") is not None]
    if not levels or not cs:
        return []
    notes = []
    for key, alt, f, sign in (("key_support", "support_20p", "l", 1), ("key_resistance", "resistance_20p", "h", -1)):
        v, a = levels.get(key), levels.get(alt)
        if v is None:
            continue
        idx = [i for i, c in enumerate(cs) if abs(c[f] - v) < 0.005]
        after = cs[idx[-1] + 1:] if idx else cs
        if not after:
            continue
        ext = min(c["l"] for c in after) if sign == 1 else max(c["h"] for c in after)
        if sign * (v - ext) <= 0.005:          # le niveau tient
            continue
        # Bougie de formation absente du graphique : le swing est anterieur a la fenetre affichee, donc toutes les
        # bougies affichees lui sont posterieures et le depassement est un vrai cassage -> meme correction.
        origin = "formation hors graphique (anterieure)" if not idx else "extreme ulterieur"
        if a is not None and sign * (a - ext) <= 0.005:
            levels[key] = a
            levels[key + "_src"] = alt          # libelle exact : ce n'est pas un swing du bot
            notes.append(f"{key} {v} deja casse ({origin} : {ext}) -> remplace par {alt} = {a}")
        else:
            notes.append(f"ATTENTION {key} {v} deja casse (extreme ulterieur : {ext}) et {alt} = {a} ne tient pas : valeur du bot conservee, a verifier")
    return notes


def build_levels(levels):
    """Bloc niveaux cles, lu UNIQUEMENT dans levels du JSON du bot. Valeur nulle -> tuile omise ; tout nul -> bloc omis."""
    levels = levels or {}
    ema_tf = levels.get("ema50_tf") or "H1"  # EMA 50 du bot = H1 par defaut
    items = [("Resistance", BEAR, first(levels, "key_resistance", "resistance", "resistance_vwap_daily")),
             (f"EMA 50 ({ema_tf})" if ema_tf else "EMA 50", GOLD, first(levels, "ema50", "ema_50")),
             ("Support", BULL, first(levels, "key_support", "support"))]
    tiles = [LEVEL_TILE.format(c, html.escape(lbl), money(float(v))) for lbl, c, v in items if v is not None]
    if not tiles:
        return ""
    return LEVELS.substitute(n=len(tiles), tiles="".join(tiles))


KEEP_PREV_LINE = False


def build_chart(candles, levels, prev_close, price=None, height=430):
    """Graphique H1 en chandeliers (candles_h1 du JSON) + resistance / pivot du jour / cloture veille / support.
    Toutes les valeurs viennent du JSON du bot ; un niveau nul n'est pas trace. Aucune bougie -> chaine vide."""
    cs = [c for c in (candles or []) if None not in (c.get("o"), c.get("h"), c.get("l"), c.get("c"))]
    if len(cs) < 2:
        return ""
    levels = levels or {}
    src = lambda base, k: {"swing_high": "Swing high", "swing_low": "Swing low",
                           "support_20p": "Support", "resistance_20p": "Resistance",
                           **{f"R{i}": f"R{i} resistance" for i in (1, 2, 3)}, **{f"S{i}": f"S{i} support" for i in (1, 2, 3)}}.get(
        levels.get(k), f"{base} {levels[k]}" if levels.get(k) else base)
    lines = [(src("Resistance", "key_resistance_src"), first(levels, "key_resistance", "resistance"), BEAR, "8 8"),
             ("Daily pivot", (levels.get("pivots") or {}).get("pivot"), GOLD, "3 7"),
             (f"{prev_close['day']} close" if prev_close and prev_close.get("day") else "Prev. close",
              (prev_close or {}).get("value"), "#A69F90", "14 8"),
             (src("Support", "key_support_src"), first(levels, "key_support", "support"), BULL, "8 8")]
    piv = levels.get("pivots") or {}
    if levels.get("key_resistance_src") not in (None, "R1") and piv.get("pivot_r1") is not None:
        lines.append(("R1 resistance", piv["pivot_r1"], BEAR, "2 6"))     # R1 toujours visible, meme si un swing est plus proche
    if levels.get("key_support_src") not in (None, "S1") and piv.get("pivot_s1") is not None:
        lines.append(("S1 support", piv["pivot_s1"], BULL, "2 6"))     # idem pour S1
    lines = [x for x in lines if x[1] is not None]
    kept = []                                # pas deux lignes au meme prix : < 0,1 % d'ecart -> on garde la premiere (prioritaire)
    for x in lines:                          # --keep-prev-close-line : la cloture veille est toujours tracee
        if (KEEP_PREV_LINE and x[3] == "14 8") or all(abs(x[1] - k[1]) > 0.001 * k[1] for k in kept):
            kept.append(x)
    lines = kept
    W, H, L, R, T, B = 900, height, 4, 142, 16, 40
    vals = [c["h"] for c in cs] + [c["l"] for c in cs] + [v for _, v, _, _ in lines]
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.06 or 1
    lo, hi = lo - pad, hi + pad
    n = len(cs)
    step = (W - L - R) / n
    X = lambda i: L + step * (i + 0.5)
    Y = lambda v: T + (hi - v) * (H - T - B) / (hi - lo)
    svg = [f'<svg viewBox="0 0 {W} {H}" style="width:100%;height:auto;display:block" font-family="Inter, sans-serif">']
    for i, c in enumerate(cs):
        hh = c["t"][11:16]
        if hh.endswith(":00") and int(hh[:2]) % 6 == 0 and X(i) > 30:
            svg.append(f'<line x1="{X(i):.1f}" y1="{T}" x2="{X(i):.1f}" y2="{H-B}" stroke="#2E2A22" stroke-width="1"/>')
            svg.append(f'<text x="{X(i):.1f}" y="{H-12}" fill="#7D776B" font-size="20" text-anchor="middle">{hh}</text>')
    used = []
    ordered = sorted(lines, key=lambda x: -x[1])
    for name, v, col, dash in ordered:
        ly = Y(v)
        for u in used:                       # etiquettes sans chevauchement
            if abs(ly - u) < 52:
                ly = u + 52
        used.append(ly)
    if used and used[-1] > H - 24:           # etiquettes debordant en bas : on remonte la pile
        used[-1] = H - 24
        for i in range(len(used) - 2, -1, -1):
            used[i] = min(used[i], used[i + 1] - 52)
    for (name, v, col, dash), ly in zip(ordered, used):
        y = Y(v)
        svg.append(f'<line x1="{L}" y1="{y:.1f}" x2="{W-R+4}" y2="{y:.1f}" stroke="{col}" stroke-width="2" stroke-dasharray="{dash}"/>')
        svg.append(f'<rect x="{W-R+12}" y="{ly-19:.1f}" width="6" height="38" rx="3" fill="{col}"/>')
        svg.append(f'<text x="{W-R+24}" y="{ly-3:.1f}" fill="#A69F90" font-size="18">{html.escape(name)}</text>')
        svg.append(f'<text x="{W-R+24}" y="{ly+19:.1f}" fill="#F4EFE6" font-size="22" font-weight="700" '
                   f'font-family="Space Grotesk, sans-serif">{v:,.2f}</text>')
    bw = step * 0.62
    for i, c in enumerate(cs):
        col = BULL if c["c"] >= c["o"] else BEAR
        x = X(i)
        svg.append(f'<line x1="{x:.1f}" y1="{Y(c["h"]):.1f}" x2="{x:.1f}" y2="{Y(c["l"]):.1f}" stroke="{col}" stroke-width="2"/>')
        top, bot = Y(max(c["o"], c["c"])), Y(min(c["o"], c["c"]))
        svg.append(f'<rect x="{x-bw/2:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{max(bot-top, 2):.1f}" rx="2" fill="{col}"/>')
    svg.append("</svg>")
    pcv = (prev_close or {}).get("value")
    if price is not None and pcv:          # variation depuis la cloture de la veille (pas sur 24 h glissantes)
        chg, chg_lbl = (price - pcv) / pcv * 100, f"vs {prev_close.get('day') or 'prev.'} close "
    else:
        chg, chg_lbl = (cs[-1]["c"] - cs[0]["o"]) / cs[0]["o"] * 100, "24h "
    return (f'<div style="background:#1A1815;border:1px solid #2E2A22;border-radius:36px;padding:28px 30px 18px 34px;'
            f'display:flex;flex-direction:column;gap:14px"><div style="display:flex;justify-content:space-between;align-items:baseline">'
            f'<span style="font-size:24px;letter-spacing:.16em;text-transform:uppercase;color:#A69F90;font-weight:600">'
            f'H1 · last {n}h · bot</span><span style="font-size:26px;font-weight:700;color:{BULL if chg >= 0 else BEAR};'
            f'font-variant-numeric:tabular-nums"><span style="font-size:22px;font-weight:500;color:#A69F90">{chg_lbl}</span>'
            f'{"+" if chg >= 0 else "−"}{abs(chg):.2f}%</span></div>{"".join(svg)}</div>')


def money(x):
    return f"${x:,.2f}"


def build_html(a, ref, prev_close, prev_pct, prev_day, cat_title, cat_desc, levels=None, candles=None, prev_obj=None,
               open_trades=None, capital=None, bias_strength=None):
    e = html.escape
    bias = (a.get("h4_bias") or "").lower()
    if bias == "bullish":
        bias_label, bias_color, bias_icon = "Bullish", BULL, ICON_UP
    elif bias == "bearish":
        bias_label, bias_color, bias_icon = "Bearish", BEAR, ICON_DOWN
    else:
        bias_label, bias_color, bias_icon = "Neutral", NEUTRAL, ICON_FLAT
    if bias_strength:                      # nuance editoriale (ex. « Weak »), le sens reste celui du bot
        bias_label = (f'<span>{bias_label}<span style="color: #A69F90; font-weight: 500"> · </span>'
                      f'<span style="opacity: 0.6">{e(bias_strength)}</span></span>')   # un seul element flex

    decision = (a.get("decision") or "HOLD").upper()
    decision_text = {"HOLD": "No entry signal — waiting for a setup",
                     "BUY": "Long entry signal — see trade story",
                     "SELL": "Short entry signal — see trade story"}.get(decision, "See trade story")
    decision_color = {"BUY": BULL, "SELL": BEAR}.get(decision, GOLD)
    decision_title = f"Bot decision · {(a.get('analysis_at') or '07:00')[-5:]} CET"
    decision_html = e(decision_text)
    dstyle = dict(decision_box="background: #1A1815; border: 1px solid #2E2A22", decision_pad="26px 36px",
                  decision_gap="4px", decision_title_color="#A69F90", decision_text_size="26px", decision_size="56px")
    if open_trades:                        # position en cours : elle remplace la decision horaire
        t = open_trades[0]
        decision = t["side"]
        decision_color = BULL if decision == "BUY" else BEAR
        decision_title = "Open position · bot" + (f" (+{len(open_trades) - 1})" if len(open_trades) > 1 else "")
        l1 = f"Entry {money(t['entry'])}" + (f" · since {t['opened_at'][-5:]} CET" if t.get("opened_at") else "")
        l2 = " · ".join(x for x in (f"SL {money(t['stop_loss'])}" if t.get("stop_loss") is not None else "",
                                     f"TP {money(t['take_profit'])}" if t.get("take_profit") is not None else "") if x)
        rgb = "95, 211, 141" if decision == "BUY" else "255, 122, 92"
        chip = ('<span style="display: inline-flex; gap: 10px; align-items: baseline; padding: 8px 16px; border-radius: 14px; '
                'background: rgba({c}, 0.14); border: 1px solid rgba({c}, 0.45)"><span style="font-size: 20px; letter-spacing: 0.12em; '
                'color: #A69F90; font-weight: 600">{k}</span><span style="font-size: 28px; font-weight: 700; color: {fg}">{v}</span></span>')
        chips = [chip.format(c="255, 122, 92", fg=BEAR, k="SL", v=e(money(t["stop_loss"]))) if t.get("stop_loss") is not None else "",
                 chip.format(c="95, 211, 141", fg=BULL, k="TP", v=e(money(t["take_profit"]))) if t.get("take_profit") is not None else ""]
        decision_html = (f'<span style="font-family: \'Space Grotesk\', sans-serif; font-size: 40px; font-weight: 700; color: #F4EFE4">'
                         f'Entry {e(money(t["entry"]))}</span>'
                         + (f'<span style="font-size: 22px; color: #A69F90"> · since {e(t["opened_at"][-5:])} CET</span>' if t.get("opened_at") else "")
                         + (f'<br><span style="display: inline-flex; gap: 14px; margin-top: 12px">{"".join(chips)}</span>' if any(chips) else ""))
        dstyle = dict(decision_box=f"background: linear-gradient(135deg, rgba({rgb}, 0.16), rgba({rgb}, 0.04)); border: 3px solid {decision_color}; "
                                   f"box-shadow: 0 0 48px rgba({rgb}, 0.28)",
                      decision_pad="30px 36px", decision_gap="10px", decision_title_color=BULL,  # « Live » toujours en vert
                     
                      decision_text_size="26px", decision_size="84px")
        decision_title = "● " + decision_title.replace("Open position", "Live position")

    chart = build_chart(candles, levels, height=355 if open_trades else 430, price=a.get("price"), prev_close=prev_obj or ({'value': prev_close, 'day': prev_day} if prev_close is not None else None))
    pills = []
    if prev_close is not None and not chart:  # avec le graphique, la cloture veille est tracee dessus
        txt = f"{e(prev_day)} close: {money(prev_close)}"
        if prev_pct is not None:
            txt += f" ({'+' if prev_pct >= 0 else '−'}{abs(prev_pct):.2f}%)"
        pills.append(PILL.format(txt))
    if a.get("atr") is not None:
        pills.append(PILL.format(f"ATR (H1): {a['atr']:.2f}"))
    cur = (capital or {}).get("current") or {}
    if cur.get("balance") is not None:     # capital du challenge (challenge_<date>.json du bot)
        txt = f'Capital: <b style="color: #F5F1E8">€{cur["balance"]:,.0f}</b>'
        pct = cur.get("since_start_pct")
        if pct is not None:
            txt += (f' <b style="color: {BULL if pct >= 0 else BEAR}">{"+" if pct >= 0 else "−"}{abs(pct):.2f}%</b>')
        if cur.get("day") is not None:
            txt += f' · Day {int(cur["day"])}'
        pills.append(PILL.format(f"<span>{txt}</span>"))   # span : garde les espaces dans la pastille flex

    regime = REGIMES.get(a.get("regime") or "", (a.get("regime") or "—").replace("_", " ").capitalize())
    big = 34 if chart else 40
    tile = TILE.replace("padding: 22px 26px", "padding: 14px 22px") if chart else TILE
    tiles = [tile.format("ADX (H1)", big, "—" if a.get("adx") is None else f"{a['adx']:.1f}"),
             tile.format("RSI (H1)", big, "—" if a.get("rsi") is None else f"{a['rsi']:.1f}"),
             tile.format("Regime", (30 if chart else 34) if len(regime) > 6 else big, e(regime))]

    catalyst = ""
    if cat_title:
        size = "56px" if len(cat_title) <= 24 else "44px"
        catalyst = CATALYST.substitute(size=size, title=e(cat_title), desc=e(cat_desc or ""))

    lv = chart or build_levels(levels)  # graphique si bougies, sinon tuiles ; bloc niveaux : mise en page resserree pour garder la zone basse libre
    time_txt = (a.get("analysis_at") or "07:00")[-5:]
    return PAGE.substitute(
        date_iso=ref.isoformat(), date_label=ref.strftime("%a, %b ") + str(ref.day) + ref.strftime(", %Y"),
        price=money(a["price"]), time=time_txt, pills="".join(pills),
        bias_color=bias_color, bias_paths=bias_icon, bias_label=bias_label, tiles="".join(tiles),
        decision=e(decision), decision_text=decision_html, decision_title=e(decision_title), decision_color=decision_color, **dstyle,
        levels=lv, catalyst=catalyst, handle=HANDLE,
        pad_top="170px" if chart else ("180px" if lv else "250px"), pad_bottom="250px" if chart else ("290px" if lv else "340px"),
        gap="20px" if chart else ("22px" if lv else "30px"),
        bias_pad="22px 36px" if chart else ("30px 40px" if lv else "40px"),
        bias_gap="14px" if chart else "24px", bias_size="56px" if chart else "80px", bias_icon=44 if chart else 64,
        price_size="112px" if chart else ("124px" if lv else "150px"))


def render(html_text, out_path):
    from playwright.sync_api import sync_playwright
    tmp = Path(out_path).with_suffix(".html")
    tmp.write_text(html_text, encoding="utf-8")
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
        pg.goto(tmp.resolve().as_uri(), wait_until="networkidle")
        pg.evaluate("document.fonts.ready")
        pg.screenshot(path=str(out_path), type="jpeg", quality=92, clip={"x": 0, "y": 0, "width": 1080, "height": 1920})
        b.close()
    tmp.unlink()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True, help="snapshots/daily_YYYY-MM-DD.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--prev-close", type=float)
    ap.add_argument("--prev-close-pct", type=float)
    ap.add_argument("--prev-day", default="Prev.")
    ap.add_argument("--catalyst-title")
    ap.add_argument("--catalyst-desc")
    ap.add_argument("--trade-json", action="append", help="trade_*.json (repetable) ; defaut : recherche automatique")
    ap.add_argument("--no-trades", action="store_true", help="ne pas afficher les positions ouvertes")
    ap.add_argument("--challenge", help="challenge_YYYY-MM-DD.json ; defaut : a cote du daily")
    ap.add_argument("--no-capital", action="store_true", help="ne pas afficher le capital")
    ap.add_argument("--bias-strength", help="nuance affichee apres le biais H4 du bot (ex. Weak)")
    ap.add_argument("--keep-prev-close-line", action="store_true",
                    help="tracer la cloture veille meme a moins de 0,1 %% d'un autre niveau")
    a = ap.parse_args()
    global KEEP_PREV_LINE
    KEEP_PREV_LINE = a.keep_prev_close_line
    doc = json.loads(Path(a.json).read_text(encoding="utf-8"))
    analysis = doc.get("analysis")
    if not analysis or analysis.get("price") is None:
        sys.exit(f"Pas d'analyse exploitable dans {a.json} : {doc.get('warnings')}")
    ref = date.fromisoformat(doc["reference_date"])
    pc = doc.get("prev_close") or {}
    if a.prev_close is None and pc.get("value") is not None:   # cloture veille du bot (bougies_h1) par defaut
        a.prev_close, a.prev_close_pct, a.prev_day = pc["value"], pc.get("pct"), pc.get("day") or a.prev_day
    for note in fix_broken_swings(doc.get("levels"), doc.get("candles_h1")):
        print(f"NIVEAUX : {note}", file=sys.stderr)
    prev_obj = {"value": a.prev_close, "pct": a.prev_close_pct, "day": a.prev_day} if a.prev_close is not None else None
    render(build_html(analysis, ref, a.prev_close, a.prev_close_pct, a.prev_day, a.catalyst_title, a.catalyst_desc,
                      doc.get("levels"), doc.get("candles_h1"), prev_obj, open_trades(a, ref), load_capital(a, ref),
                      a.bias_strength), a.out)
    print(f"OK {a.out}")


def load_capital(a, ref):
    """Capital du challenge : --challenge, sinon challenge_<date>.json a cote du daily. Absent ou d'une autre date -> omis."""
    if a.no_capital:
        return None
    p = Path(a.challenge) if a.challenge else Path(a.json).with_name(f"challenge_{ref.isoformat()}.json")
    if not p.exists():
        print(f"CAPITAL : {p.name} absent, pastille omise", file=sys.stderr)
        return None
    doc = json.loads(p.read_text(encoding="utf-8"))
    cur = doc.get("current") or {}
    if cur.get("date") != ref.isoformat():
        print(f"CAPITAL : {p.name} date {cur.get('date')} != {ref}, pastille omise", file=sys.stderr)
        return None
    start = (doc.get("challenge") or {}).get("start_capital_eur")
    broker = broker_balance(p.parent, ref)
    if broker and start:                   # decision d'Ahmed du 27/11 : solde REEL du compte, hausse comptee depuis le capital de depart
        bal, when, src = broker
        cur = dict(cur, balance=bal, since_start_pct=round((bal - start) / start * 100, 2))
        doc = dict(doc, current=cur)
        print(f"CAPITAL : solde broker {bal} EUR ({when}, {src}) ; {cur['since_start_pct']:+.2f} % vs {start:.0f} EUR", file=sys.stderr)
    else:
        print("CAPITAL : aucun solde broker trouve, solde reconstruit du journal", file=sys.stderr)
    for w in doc.get("warnings") or []:
        print(f"CAPITAL : {w}", file=sys.stderr)
    print(f"CAPITAL : {cur.get('balance')} EUR ({cur.get('since_start_pct')} %) jour {cur.get('day')} - {p.name}", file=sys.stderr)
    return doc


def broker_balance(folder, ref):
    """Dernier solde reel du compte broker lu dans les trade_*.json (<= ref) : balance_after_broker a la cloture,
    ou balance_before_broker a l'ouverture si plus recente. Renvoie (solde, horodatage, fichier) ou None."""
    latest = {}
    for f in folder.glob("trade_*_trade*.json"):
        if f.name[6:16] > ref.isoformat():
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        t = d.get("trade", d)
        k = t.get("trade_no")
        if k is not None and (k not in latest or (d.get("generated_at") or "") > latest[k][0]):
            latest[k] = (d.get("generated_at") or "", t, f.name)
    best = None
    for _, t, name in latest.values():
        for when, bal in ((t.get("closed_at"), t.get("balance_after_broker")), (t.get("opened_at"), t.get("balance_before_broker"))):
            if when and bal is not None and (best is None or when > best[1]):
                best = (float(bal), when, name)
    return best


def open_trades(a, ref):
    """Trades ouverts : --trade-json, sinon trade_<date>_trade*.json a cote du daily (ou dans le dossier parent).
    Seuls les trades status=open avec un prix d'entree sont retenus ; aucun -> la decision du bot est affichee."""
    if a.no_trades:
        return []
    files = [Path(f) for f in (a.trade_json or [])]
    if not files:
        d = Path(a.json).resolve().parent
        for folder in (d, d.parent):
            files = sorted(folder.glob(f"trade_{ref.isoformat()}_trade*.json"))
            if files:
                break
    out = []
    for f in files:
        t = (json.loads(f.read_text(encoding="utf-8")).get("trade") or {})
        if t.get("status") == "open" and t.get("entry") is not None and t.get("side") in ("BUY", "SELL"):
            out.append(t)
    return sorted(out, key=lambda t: t.get("opened_at") or "", reverse=True)


if __name__ == "__main__":
    main()
