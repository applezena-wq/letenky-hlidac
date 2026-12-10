#!/usr/bin/env python3
"""Hlídač last minute business letenek.

Každé spuštění:
  1. vybere několik kombinací (cíl × datum odletu × délka pobytu), které se
     hledaly nejdéle před tím,
  2. pro každou se zeptá Google Flights (přes SerpApi) na zpáteční business
     letenky ze všech odletových letišť najednou,
  3. vyfiltruje aerolinky, cenu a délku letu,
  4. pošle e-mail o nových akcích,
  5. uloží stav do data/state.json a vygeneruje přehled docs/index.html.

Proměnné prostředí:
  SERPAPI_KEY       klíč k SerpApi (povinné, kromě --demo)
  ALERT_EMAIL       kam posílat upozornění
  RESEND_API_KEY    klíč k Resend (doporučeno), nebo:
  SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD  (např. Gmail s heslem aplikace)
  EMAIL_FROM        odesílatel (výchozí onboarding@resend.dev / SMTP_USER)

Přepínače:
  --demo        místo SerpApi použije tests/sample_response.json, e-maily uloží do outbox/
  --dry-run     hledá doopravdy, ale e-maily jen uloží do outbox/
  --test-email  pošle jeden zkušební e-mail a skončí
"""
import datetime as dt
import html
import json
import os
import smtplib
import sys
import urllib.parse
import urllib.request
from email.mime.text import MIMEText
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
STATE_FILE = ROOT / "data" / "state.json"
PAGE_TEMPLATE = ROOT / "template.html"
PAGE_OUT = ROOT / "docs" / "index.html"
OUTBOX = ROOT / "outbox"
DEST = {d["code"]: d for d in CFG["destinations"]}


def now():
    return dt.datetime.now(dt.timezone.utc)


def kc(n):
    return f"{int(round(n)):,}".replace(",", " ") + " Kč"


def hm(minutes):
    return f"{minutes // 60} h {minutes % 60:02d}"


# ---------------------------------------------------------------- stav

def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {"searched": {}, "offers": {}, "alerted": {}, "runs": []}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def all_combos():
    return [f"{d['code']}|{dep}|{stay}"
            for d in CFG["destinations"]
            for dep in CFG["departure_in_days"]
            for stay in CFG["stay_nights"]]


def pick_combos(state, n):
    combos = all_combos()
    # nejdřív nikdy nehledané, pak nejstarší
    return sorted(combos, key=lambda c: state["searched"].get(c, ""))[:n]


def combo_dates(combo, today):
    dest, dep, stay = combo.split("|")
    out = today + dt.timedelta(days=int(dep))
    ret = out + dt.timedelta(days=int(stay))
    return dest, out.isoformat(), ret.isoformat()


# ---------------------------------------------------------------- hledání

def serpapi_search(dest, out, ret):
    params = {
        "engine": "google_flights",
        "departure_id": ",".join(CFG["origins"]),
        "arrival_id": dest,
        "outbound_date": out,
        "return_date": ret,
        "type": "1",            # zpáteční
        "travel_class": "3",    # business
        "adults": "1",
        "currency": "CZK",
        "hl": "en",
        "gl": "cz",
        "include_airlines": ",".join(CFG["airlines"]),
        "api_key": os.environ["SERPAPI_KEY"],
    }
    url = "https://serpapi.com/search.json?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=90) as r:
        data = json.loads(r.read().decode("utf-8"))
    if data.get("error"):
        raise RuntimeError(data["error"])
    return data


def demo_search(dest, out, ret):
    data = json.loads((ROOT / "tests" / "sample_response.json").read_text(encoding="utf-8"))
    return data.get(dest, {"best_flights": [], "other_flights": []})


def airline_ok(name):
    names = [a.lower() for a in CFG["airlines"].values()]
    n = (name or "").lower()
    return any(a in n for a in names)


def parse_offers(data, dest, out, ret):
    """Z odpovědi Google Flights udělá seznam nabídek, které splňují pravidla."""
    offers = []
    insights = data.get("price_insights") or {}
    link = (data.get("search_metadata") or {}).get("google_flights_url", "")
    for it in (data.get("best_flights") or []) + (data.get("other_flights") or []):
        legs = it.get("flights") or []
        price = it.get("price")
        if not legs or not isinstance(price, (int, float)):
            continue
        origin = legs[0]["departure_airport"]["id"]
        arrival = legs[-1]["arrival_airport"]["id"]
        minutes = it.get("total_duration") or sum(l.get("duration", 0) for l in legs)
        airlines = [l.get("airline", "") for l in legs]
        cabins = [l.get("travel_class", "Business") for l in legs]
        if origin not in CFG["origins"] or arrival != dest:
            continue
        if price > CFG["max_price_czk"] or minutes < CFG["min_outbound_minutes"]:
            continue
        if not all(airline_ok(a) for a in airlines):
            continue
        if any("business" not in (c or "").lower() for c in cabins):
            continue  # smíšená třída (část v economy)
        flight_nos = "+".join(l.get("flight_number", "").replace(" ", "") for l in legs)
        oid = f"{origin}-{dest}-{out}-{ret}-{flight_nos}"
        offers.append({
            "id": oid,
            "from": origin,
            "to": dest,
            "city": DEST[dest]["city"],
            "country": DEST[dest]["country"],
            "region": DEST[dest]["region"],
            "airline": " + ".join(dict.fromkeys(airlines)),
            "out": out,
            "ret": ret,
            "minutes": int(minutes),
            "via": [l["name"] if "name" in l else l.get("id", "") for l in it.get("layovers") or []],
            "via_codes": [l.get("id", "") for l in it.get("layovers") or []],
            "price": int(price),
            "typical": insights.get("typical_price_range"),
            "level": insights.get("price_level"),
            "link": link,
        })
    # jen nejlevnější varianta pro každou kombinaci letiště + aerolinka
    best = {}
    for o in sorted(offers, key=lambda o: o["price"]):
        best.setdefault((o["from"], o["airline"]), o)
    return list(best.values())


# ---------------------------------------------------------------- e-mail

def offer_html(o):
    e = html.escape
    via = "přímý let" if not o["via_codes"] else "přes " + ", ".join(o["via_codes"])
    typ = ""
    if o.get("typical"):
        typ = f"<br>Obvykle {kc(o['typical'][0])} – {kc(o['typical'][1])}"
    link = f'<a href="{e(o["link"])}">Otevřít v Google Flights</a>' if o.get("link") else ""
    return (f'<div style="border:1px solid #d9e2e6;border-radius:10px;padding:14px 16px;margin:0 0 12px">'
            f'<div style="font-size:13px;color:#5a6472">{e(o["airline"])} · business · zpáteční</div>'
            f'<div style="font-size:24px;font-weight:700;margin:4px 0">{e(o["from"])} → {e(o["to"])} '
            f'<span style="color:#ff5a3c">{kc(o["price"])}</span></div>'
            f'<div>{e(CFG["origin_names"].get(o["from"], o["from"]))} → {e(o["city"])}, {e(o["country"])}<br>'
            f'{e(o["out"])} až {e(o["ret"])} · let tam {hm(o["minutes"])} · {e(via)}{typ}</div>'
            f'<div style="margin-top:8px">{link}</div></div>')


def send_email(subject, body_html, dry):
    to = os.environ.get("ALERT_EMAIL", "")
    page = f'<div style="font-family:Arial,sans-serif;max-width:620px;color:#0d1220">{body_html}' \
           f'<p style="font-size:12px;color:#5a6472">Ceny se mění rychle, před nákupem je ověřte. ' \
           f'Hlídač letenek · limit {kc(CFG["max_price_czk"])} · lety nad {CFG["min_outbound_minutes"] // 60} h</p></div>'
    if dry or not to:
        OUTBOX.mkdir(exist_ok=True)
        f = OUTBOX / f"{now().strftime('%Y%m%d-%H%M%S-%f')}.html"
        f.write_text(f"<h3>{html.escape(subject)}</h3>{page}", encoding="utf-8")
        print(f"  [e-mail uložen] {f.name}: {subject}")
        return
    if os.environ.get("RESEND_API_KEY"):
        body = json.dumps({
            "from": os.environ.get("EMAIL_FROM", "Hlídač letenek <onboarding@resend.dev>"),
            "to": [to], "subject": subject, "html": page,
        }).encode("utf-8")
        req = urllib.request.Request("https://api.resend.com/emails", data=body, headers={
            "Authorization": f"Bearer {os.environ['RESEND_API_KEY']}",
            "Content-Type": "application/json",
            "User-Agent": "letenky-hlidac/1.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            print(f"  [e-mail odeslán přes Resend] {subject} ({r.status})")
        return
    if os.environ.get("SMTP_HOST"):
        msg = MIMEText(page, "html", "utf-8")
        msg["Subject"] = subject
        msg["From"] = os.environ.get("EMAIL_FROM", os.environ["SMTP_USER"])
        msg["To"] = to
        port = int(os.environ.get("SMTP_PORT", "465"))
        with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], port, timeout=30) as s:
            s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
            s.send_message(msg)
        print(f"  [e-mail odeslán přes SMTP] {subject}")
        return
    raise RuntimeError("Chybí RESEND_API_KEY nebo SMTP_HOST – není čím poslat e-mail.")


def notify(new, dry):
    if not new:
        return
    new = sorted(new, key=lambda o: o["price"])
    if len(new) <= 3:
        for o in new:
            subj = f"✈ Akce: {o['from']}–{o['to']} ({o['city']}) business za {kc(o['price'])} · {o['airline']}"
            send_email(subj, offer_html(o), dry)
    else:
        subj = f"✈ {len(new)} nových business akcí, nejlevnější {new[0]['city']} za {kc(new[0]['price'])}"
        send_email(subj, "".join(offer_html(o) for o in new), dry)


# ---------------------------------------------------------------- přehled

def render_page(state):
    offers = sorted(state["offers"].values(), key=lambda o: o["price"])
    payload = {
        "updated": now().isoformat(timespec="minutes"),
        "max": CFG["max_price_czk"],
        "origins": CFG["origin_names"],
        "airlines": CFG["airlines"],
        "regions": sorted({d["region"] for d in CFG["destinations"]}),
        "combos": len(all_combos()),
        "searched": len(state["searched"]),
        "offers": offers,
    }
    js = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    page = PAGE_TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", js)
    PAGE_OUT.parent.mkdir(parents=True, exist_ok=True)
    PAGE_OUT.write_text(page, encoding="utf-8")


# ---------------------------------------------------------------- běh

def run(demo=False, dry=False):
    state = load_state()
    today = dt.date.today()
    search = demo_search if demo else serpapi_search
    n = len(all_combos()) if demo else CFG["searches_per_run"]
    new, errors = [], []
    for combo in pick_combos(state, n):
        dest, out, ret = combo_dates(combo, today)
        print(f"Hledám {','.join(CFG['origins'])} → {dest} {out} / {ret}")
        try:
            data = search(dest, out, ret)
        except Exception as ex:  # jedna chyba nezastaví celý běh
            print(f"  chyba: {ex}")
            errors.append(f"{combo}: {ex}")
            continue
        state["searched"][combo] = now().isoformat()
        # staré výsledky stejného hledání nahradí nové
        state["offers"] = {k: v for k, v in state["offers"].items()
                           if not (v["to"] == dest and v["out"] == out and v["ret"] == ret)}
        for o in parse_offers(data, dest, out, ret):
            o["found"] = now().isoformat(timespec="minutes")
            state["offers"][o["id"]] = o
            last = state["alerted"].get(o["id"])
            if last is None or o["price"] <= last * (1 - CFG["realert_drop_pct"] / 100):
                new.append(o)
                state["alerted"][o["id"]] = o["price"]
            print(f"  ✓ {o['from']}→{o['to']} {o['airline']} {kc(o['price'])} {hm(o['minutes'])}")

    # úklid: prošlé odlety a staré nálezy
    limit = now() - dt.timedelta(hours=CFG["offer_ttl_hours"])
    state["offers"] = {k: v for k, v in state["offers"].items()
                       if v["out"] >= today.isoformat() and dt.datetime.fromisoformat(v["found"]) >= limit}
    # id = ODLET-CÍL-YYYY-MM-DD-... ; zapomeneme akce s odletem v minulosti
    state["alerted"] = {k: v for k, v in state["alerted"].items()
                        if k.split("-", 2)[2][:10] >= today.isoformat()}
    state["runs"] = (state.get("runs", []) + [{"at": now().isoformat(timespec="minutes"),
                                               "new": len(new), "errors": len(errors)}])[-50:]

    notify(new, dry or demo)
    save_state(state)
    render_page(state)
    print(f"Hotovo: {len(new)} nových akcí, {len(state['offers'])} aktivních nabídek, {len(errors)} chyb.")
    if errors and len(errors) == n:
        sys.exit(1)  # všechno selhalo -> ať to GitHub ukáže červeně


if __name__ == "__main__":
    args = set(sys.argv[1:])
    if "--test-email" in args:
        send_email("✈ Hlídač letenek: zkušební e-mail",
                   "<p>Tohle je zkušební zpráva. Pokud ji vidíte, upozornění fungují.</p>", False)
    else:
        run(demo="--demo" in args, dry="--dry-run" in args)
