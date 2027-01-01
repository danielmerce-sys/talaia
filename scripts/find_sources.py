#!/usr/bin/env python3
"""Busca medios nuevos de lectura gratuita y los apunta en found.json (lo lanza el botón «Buscar fuentes nuevas»).

Los medios salen de los que Google Noticias cita en cada tema. De cada uno se busca su RSS, se comprueba que publica
a diario y se abren varios artículos para descartar los de pago. El lector decide después cuáles activa.
"""
import json, re, sys, time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urljoin, urlsplit

from build import NOT_NEWS, ROOT, ZONES, ZONE_PLACES, download, is_local, norm, parse_feed, story_similarity
import xml.etree.ElementTree as ET

NEWS = "https://news.google.com/rss"
EDITION = "hl=es&gl=ES&ceid=ES:es"
topic = lambda t: f"{NEWS}/headlines/section/topic/{t}?{EDITION}"
search = lambda s: f"{NEWS}/search?q={quote(s)}&{EDITION}"
QUERIES = [
    ("national", f"{NEWS}?{EDITION}"), ("national", topic("NATION")),
    ("national", search("Gobierno OR Congreso OR Supremo España when:2d")), ("national", search("sucesos España when:2d")),
    ("international", topic("WORLD")), ("international", search("Trump OR Ucrania OR Gaza OR Bruselas when:2d")),
    ("international", search("noticias internacional presidente elecciones when:2d")),
    ("local", search("Barcelona ajuntament OR barri OR districte when:3d")),
    ("local", search("Barcelona ciudad OR barrio OR Collboni when:3d")),
    ("local", search('Maresme OR Calella OR "Premià de Mar" OR "Arenys de Mar" OR Masnou when:7d')),
    ("local", search('"Mataró" ajuntament OR Maresme OR barri OR ciutat when:7d')),
]
MAX_CHECKED, MAX_NEW, MAX_TOTAL = 90, 12, 48
MIN_SHARED, MIN_LOCAL = 2, 3  # noticias que un medio debe compartir con el panel, o dedicar a la zona, para encajar
# Ni redes y agregadores, ni instituciones, clubes o tiendas: no son medios.
SKIP = re.compile(r"(^|\.)(google|youtube|facebook|instagram|twitter|x|tiktok|linkedin|msn|yahoo|reddit|wikipedia|idealista|"
                  r"fotocasa|amazon|realmadrid|fcbarcelona|fcf|rfef|gob|gencat|europa)\.\w+$|\.gob\.es$|\.edu$")
NOT_MEDIA = re.compile(r"\b(ajuntament|ayuntamiento|generalitat|gobierno|ministerio|universi\w+|hospital|fundaci\w+|club|"
                       r"diputaci\w+|federaci\w+|moncloa|policia|comision europea)\b")
FEED_PATHS = ("/feed/", "/rss", "/rss.xml", "/feed", "/rss/", "/index.xml", "/rss/portada.xml", "/rss/home.xml")
PAID = re.compile(r"isAccessibleForFree[\"']?\s*:\s*[\"']?false|"
                  r"content_tier[\"'][^>]{0,40}content=[\"'](locked|metered)|content=[\"'](locked|metered)[\"'][^>]{0,40}content_tier", re.I)


def domain(url):
    """Dominio sin subdominios: feeds.elpais.com y www.elpais.com son el mismo medio."""
    parts = (urlsplit(url).hostname or "").split(".")
    n = 3 if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in ("com", "co", "org", "net", "gob") else 2
    return ".".join(parts[-n:])


def candidates(feeds):
    """Medios citados en los resultados, del más citado al menos, cada uno en el apartado donde más sale."""
    votes, names, homes = defaultdict(Counter), {}, {}
    for group, raw in feeds:
        for e in ET.fromstring(raw).iter("source"):
            url, name = e.get("url") or "", (e.text or "").strip()
            d = domain(url)
            if url.startswith("http") and name and not SKIP.search(d) and not NOT_MEDIA.search(norm(name)) \
                    and not NOT_NEWS.search(norm(name)):
                votes[d][group] += 1
                names.setdefault(d, name); homes.setdefault(d, url)
    order = sorted(votes, key=lambda d: -sum(votes[d].values()))
    return [{"name": names[d], "home": homes[d], "group": votes[d].most_common(1)[0][0], "domain": d} for d in order]


def mix(found):
    """Alterna los apartados para que los medios locales, menos citados, también se comprueben."""
    groups = defaultdict(list)
    for c in found:
        groups[c["group"]].append(c)
    return [c for row in range(max(map(len, groups.values()), default=0)) for g in groups.values() for c in g[row:row + 1]]


def feed_links(home, page):
    """Direcciones donde puede estar el RSS: las que anuncia la portada y las habituales."""
    found = []
    for tag in re.findall(r"<link\b[^>]*>", page, re.I):
        href = re.search(r"\bhref=[\"']([^\"']+)", tag)
        if href and re.search(r"application/(rss|atom)\+xml", tag, re.I) and "comment" not in tag.lower():
            found.append(urljoin(home, href[1].replace("&amp;", "&")))
    found = found[:3] + [urljoin(home, p) for p in FEED_PATHS] + rss_hrefs(home, page)
    return list(dict.fromkeys(u for u in found if u.startswith("http")))


def rss_hrefs(home, page):
    """Enlaces a un RSS, o a la página que los reúne, dentro de una página normal."""
    hrefs = re.findall(r"<a\b[^>]*\bhref=[\"']([^\"']*(?:rss|feed)[^\"']*)", page, re.I)
    return list(dict.fromkeys(urljoin(home, u.replace("&amp;", "&")) for u in hrefs))[:4]


def is_free(page):
    """True si el artículo se lee entero sin pagar; None si no se puede saber."""
    if PAID.search(page):
        return False
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    text = " ".join(re.sub(r"<[^>]+>", " ", p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", page, re.S | re.I))
    return True if len(text.split()) >= 120 else None


def text_of(url, size=1_500_000):
    return download(url, size, timeout=12).decode("utf-8", "replace")


def read_feed(url, name, now):
    """Noticias recientes de un RSS, o nada si no sirve. Si la dirección es una página que reúne varios, prueba esos."""
    for depth in (0, 1):
        try:
            raw = download(url, 5_000_000, timeout=12)
        except Exception:
            return url, []
        try:
            items = parse_feed(raw, {"name": name})
        except ET.ParseError:
            inner = [u for u in rss_hrefs(url, raw.decode("utf-8", "replace")) if u != url]
            if depth or not inner:
                return url, []
            url = inner[0]
            continue
        recent = [i for i in items if i["date"] and timedelta(hours=-1) < now - i["date"] < timedelta(days=3)]
        return url, recent if len(items) >= 5 and len(recent) >= 3 else []
    return url, []


def fit(c, recent, panel):
    """Apartado donde encaja el medio según lo que publica, o None si no trata la actualidad que sigue el panel."""
    if c["group"] == "local":
        near = [i for i in recent if is_local(i)]
        zones = Counter(next((z for z in ZONES if ZONE_PLACES[z].search(norm(i["title"] + " " + i["summary"]))), None) for i in near)
        zones["maresme"] += zones.pop("viles", 0); zones.pop(None, None)
        if len(near) >= MIN_LOCAL and any(zones.values()):
            return max(zones, key=zones.get)
    pool = panel + recent[:40]
    same = story_similarity(pool)
    shared = sum(any(same(i, j) >= 0.38 for j in range(len(panel))) for i in range(len(panel), len(pool)))
    return None if shared < MIN_SHARED else "national" if c["group"] == "local" else c["group"]


def check(c, now, panel):
    """Devuelve la fuente lista para usar o el motivo por el que se descarta."""
    try:
        page = text_of(c["home"])
    except Exception:
        page = ""
    for url in feed_links(c["home"], page):
        url, recent = read_feed(url, c["name"], now)
        if recent:
            break
    else:
        return None, "sin RSS al día"
    group = fit(c, recent, panel)
    if not group:
        return None, "no trata la actualidad del panel"
    verdicts = []
    for i in recent[:5]:
        try:
            verdicts.append(is_free(text_of(i["link"])))
        except Exception:
            verdicts.append(None)
    if False in verdicts:
        return None, "de pago"
    if verdicts.count(True) < 3:
        return None, "no se pudo comprobar que sea gratuita"
    return {"name": c["name"], "url": url, "weight": 1.0, "group": group, "home": c["home"],
            "added": now.date().isoformat()}, None


def panel_stories(data):
    return [s for group in ("sections", "reserve") for section in data.get(group, {}).values() for s in section]


def known_labels(cfg, found, data):
    """Partes de las direcciones de los medios que ya están: metropoliabierta.cat es el mismo que metropoliabierta.elespanol.com."""
    names = {s["name"] for group in cfg.values() for s in group}
    links = [s["url"] for group in cfg.values() for s in group] + [s["home"] for s in found]
    links += [v["link"] for s in panel_stories(data) for v in [s] + s["others"] if v["source"] in names and not v.get("via")]
    return {label for u in links for label in (urlsplit(u).hostname or "").split(".") if len(label) > 2} - {"www", "com", "google"}


def main():
    now = datetime.now(timezone.utc)
    read = lambda p, default: json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
    cfg, path = read(ROOT / "sources.json", {}), ROOT / "found.json"
    found = read(path, {"sources": []})["sources"]
    feeds = []
    for group, url in QUERIES:
        try:
            feeds.append((group, download(url, 3_000_000, timeout=20)))
        except Exception as e:
            print("AVISO:", url, e, file=sys.stderr)
        time.sleep(2)  # varias búsquedas seguidas hacen que Google las rechace
    if not feeds:
        sys.exit("Ninguna búsqueda ha respondido")
    data = read(ROOT / "docs" / "data.json", {})
    known, panel = known_labels(cfg, found, data), panel_stories(data)
    names = {norm(s["name"]) for group in cfg.values() for s in group} | {norm(s["name"]) for s in found}
    fresh = [c for c in candidates(feeds) if c["domain"].split(".")[0] not in known and norm(c["name"]) not in names]
    todo = mix(fresh)[:MAX_CHECKED]
    with ThreadPoolExecutor(20) as pool:
        results = list(pool.map(lambda c: check(c, now, panel), todo))
    for c, (ok, why) in zip(todo, results):
        print("SÍ " if ok else "no ", ok["group"] if ok else c["group"], c["name"], c["home"], why or ok["url"])
    new = [ok for ok, _ in results if ok][:max(0, min(MAX_NEW, MAX_TOTAL - len(found)))]
    path.write_text(json.dumps({"sources": found + new}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(fresh)} medios desconocidos, {len(todo)} comprobados, {len(new)} añadidos")


if __name__ == "__main__":
    main()
