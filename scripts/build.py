#!/usr/bin/env python3
"""Genera docs/data.json: agrupa noticias iguales de distintos medios y elige la mejor.

Solo usa la librería estándar (coste cero). Los criterios de elección son
fijos y están en `score`.
"""
import gzip, json, math, re, sys, time, unicodedata, urllib.error, urllib.request, zlib
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STOP = set("""el la los las un una unos unas de del al y e o u a en con por para que se su sus lo le les es son
ha han fue ser como mas pero sus este esta estos estas ese esa tras sobre entre sin ya no si hay muy
el els les un una uns unes i o amb per que es son del dels al als ha han com mes pero seu seva aquest aquesta
sobre entre sense ja no hi molt""".split())
CLICKBAIT = re.compile(r"\b(increible|brutal|alucinante|no te vas a creer|asi es|te contamos|lo que no sabias|"
                       r"viral|impactante|escandalo|bomba|sorpresa)\b")


# Municipios del Maresme y Barcelona, para filtrar los medios de ámbito catalán en la sección local.
PLACES = re.compile(r"\b(barcelona|barcelones[ae]?s?|bcn|maresme|mataro|mataroni\w*|alella|arenys|argentona|cabrera de mar|"
                    r"cabrils|caldes d.estrac|caldetes|caldetas|calella|canet de mar|dosrius|malgrat|masnou|montgat|orrius|"
                    r"palafolls|pineda de mar|premia|sant andreu de llavaneres|llavaneres|sant cebria|sant iscle|"
                    r"sant pol de mar|sant vicenc de montalt|santa susanna|teia|tiana|tordera|vilassar|"
                    r"eixample|raval|poblenou|sagrada familia|montjuic|sants|nou barris|badalona|rodalies|r1)\b")
FOOTBALL = re.compile(r"\b(barca|fc barcelona|futbol|fichajes?|fitxatges?|laliga|champions|flick|camp nou|copa del rey|"
                      r"copa del rei|gol(es|s)?|lamine|pedri|raphinha|laporta|espanyol|delantero|davanter|partido|partit)\b")
MAX_PER_SOURCE = 60

# Zonas de la sección local, de la más concreta a la más amplia. Lo que no encaja en otra va a Barcelona.
ZONES = ("viles", "mataro", "maresme", "barcelona")
ZONE_HOURS = {"viles": 168, "mataro": 48, "maresme": 48, "barcelona": 30}  # en los pueblos se publica menos
ZONE_PLACES = {
    "viles": re.compile(r"\b(llavaneres|sant vicenc de montalt|san vicente de montalt|caldes d.estrac|caldetes|caldetas)\b"),
    "mataro": re.compile(r"\b(mataro|mataroni\w*)\b"),
    "maresme": re.compile(r"\b(maresme|alella|arenys|argentona|cabrera de mar|cabrils|calella(?! de palafrugell)|canet de mar|"
                          r"dosrius|malgrat de mar|masnou|montgat|orrius|palafolls|pineda de mar|premia de (mar|dalt)|"
                          r"sant cebria de vallalta|sant iscle de vallalta|sant pol de mar|santa susanna|teia|tiana|tordera|"
                          r"vilassar)\b"),
    "barcelona": re.compile(r"\b(barcelona|barceloni\w*|bcn|badalona|eixample|raval|poblenou|sagrada familia|montjuic|"
                            r"sants|nou barris)\b"),
}
# Páginas automáticas que devuelve el buscador y no son noticias.
NOT_NEWS = re.compile(r"^resultados elecciones|resultados de las elecciones|^el tiempo\b|marcador en directo|\bvs\.?\s|"
                      r"\bfcf\b|\b(fotocasa|idealista|habitaclia|pisos\.com)\b|federaci\w* catalana de futbol|\bh2h\b")


def zone_of(item):
    """Zona de una noticia local: manda el titular, luego el resumen, la dirección y, por último, el medio."""
    for text in (item["title"], item["summary"]):
        t = norm(text)
        for zone in ZONES:
            if ZONE_PLACES[zone].search(t):
                return zone
    if "/mataro/" in item["link"]:
        return "mataro"
    return item.get("zone") or "barcelona"


def is_local(item):
    t = norm(item["title"] + " " + item["summary"])
    return bool(PLACES.search(t)) and not FOOTBALL.search(t)


def norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def clean(s):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def tokens(text):
    return [w for w in re.findall(r"[a-z0-9]+", norm(text)) if w not in STOP and len(w) > 2]


def parse_date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def find_image(item):
    """Foto que el medio incluye en su RSS (la más ancha), o None."""
    found = []
    for e in item.iter():
        ns, _, tag = e.tag.rpartition("}")
        url = e.get("url") or ""
        kind = (e.get("type") or "") + (e.get("medium") or "")
        path = url.split("?")[0].lower()
        photo = "image" in kind or (not kind and path.endswith((".jpg", ".jpeg", ".png", ".webp")))
        if tag == "thumbnail" or (tag in ("content", "enclosure") and photo):
            width = e.get("width") or ""
            found.append((int(width) if width.isdigit() else 0, url))
    if not found:
        for e in item.iter():
            m = re.search(r"<img\b[^>]*?\ssrc=[\"']([^\"']+)", e.text or "", re.I)
            if m and not re.search(r"\b(width|height)=[\"']?1\b", m[0]):
                found.append((0, unescape(m[1])))
                break
    for _, url in sorted(found, key=lambda f: -f[0]):
        if re.match(r"https?://", url):
            # Algunos medios escapan dos veces los «&» de la dirección y sin corregirlo el tamaño pedido no llega.
            return re.sub(r"^http:", "https:", url.replace("&amp;", "&"))
    return None


# Fotos: muchos RSS solo traen una miniatura. Se mide cada una y, si es pequeña, se busca otra mayor.
SHARP = 1000  # anchura suficiente para un móvil o una columna de escritorio
BIGGER = [
    (re.compile(r"(europapress\.es/.*fotonoticia_\d+)_\d+\."), r"\1_1200."),
    (re.compile(r"(ichef\.bbci\.co\.uk/(?:ace|news)/(?:ws/|standard/)?)\d+/"), r"\g<1>1024/"),
    (re.compile(r"-\d{2,4}x\d{2,4}(\.(?:jpe?g|png|webp))$", re.I), r"\1"),  # copias reducidas de WordPress
]
# Infobae ofrece el original, de hasta 8.000 píxeles: demasiado para un móvil.
HUGE = re.compile(r"(infobae\.com/resizer/[^#]*[?&])width=\d{4,}&height=\d+")


def download(url, size, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": "DailyNewsPanel/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(size)
    if raw[:2] == b"\x1f\x8b":
        raw = zlib.decompressobj(31).decompress(raw)  # admite una descarga cortada
    return raw


def image_width(raw):
    """Anchura de una foto a partir de sus primeros bytes; 0 si no se reconoce."""
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(raw[16:20], "big")
    if raw[:3] == b"GIF":
        return int.from_bytes(raw[6:8], "little")
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        if raw[12:16] == b"VP8X":
            return int.from_bytes(raw[24:27], "little") + 1
        if raw[12:16] == b"VP8L":
            return (int.from_bytes(raw[21:23], "little") & 0x3FFF) + 1
        return int.from_bytes(raw[26:28], "little") & 0x3FFF
    if raw[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(raw) and raw[i] == 0xFF:
            if raw[i + 1] in (0xC0, 0xC1, 0xC2, 0xC3):
                return int.from_bytes(raw[i + 7:i + 9], "big")
            i += 2 + int.from_bytes(raw[i + 2:i + 4], "big")
    return 0


def measure(url):
    try:
        return image_width(download(url, 200_000))
    except Exception:
        return 0


def page_image(link):
    """Foto que el artículo ofrece para compartirlo (og:image), que suele ser la grande."""
    try:
        page = download(link, 400_000).decode("utf-8", "replace")
    except Exception:
        return None
    for tag in re.findall(r"<meta\b[^>]*>", page, re.I):
        if re.search(r"[\"']og:image(:url)?[\"']", tag):
            m = re.search(r"\bcontent=[\"']([^\"']+)", tag)
            if m and m[1].startswith("http"):
                return re.sub(r"^http:", "https:", unescape(m[1]))
    return None


def photo_options(story):
    """Direcciones donde buscar una foto mejor, por orden: el mismo medio y, después, los demás del grupo."""
    url, source = story["image"], story["image_source"]
    for pattern, big in BIGGER:
        if pattern.search(url):
            yield pattern.sub(big, url), source
    link = next((o["link"] for o in [story] + story["others"] if o["source"] == source), None)
    if link and "news.google." not in link:
        yield page_image(link), source
    for photo in story["photos"]:
        if photo[0] != url:
            yield photo


def sharpen(story):
    """Cambia la foto de la noticia por otra más grande si la del RSS es pequeña, y apunta su anchura."""
    if not story.get("image"):
        return
    story["image"] = HUGE.sub(r"\1width=1600", story["image"])
    best = (measure(story["image"]), story["image"], story["image_source"])
    if best[0] < SHARP:
        for url, source in photo_options(story):
            width = measure(url) if url else 0
            if width > best[0]:
                best = (width, url, source)
            if width >= SHARP:
                break
    story["image_width"], story["image"], story["image_source"] = best


def parse_feed(xml_bytes, source):
    root = ET.fromstring(xml_bytes)
    items = []
    for it in root.iter():
        tag = it.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        # Las etiquetas propias del RSS mandan sobre las de extensiones con el mismo nombre:
        # <media:title>, por ejemplo, es el pie de la foto y no el titular.
        g = {}
        for c in it:
            ns, _, tag = c.tag.rpartition("}")
            native = ns in ("", "{http://www.w3.org/2005/Atom", "{http://purl.org/rss/1.0/")
            if tag not in g or (native and not g[tag][0]):
                g[tag] = (native, c)
        g = {k: c for k, (_, c) in g.items()}
        title = clean(g["title"].text) if "title" in g else ""
        link = (g["link"].text or g["link"].get("href")) if "link" in g else ""
        desc = ""
        for k in ("description", "summary", "encoded", "content"):
            if k in g and g[k].text:
                desc = clean(g[k].text)
                break
        date = None
        for k in ("pubDate", "published", "updated", "date"):
            if k in g:
                date = parse_date(g[k].text)
                break
        name = source["name"]
        if source.get("per_item_source") and "source" in g and g["source"].text:
            name = clean(g["source"].text)
            title = re.sub(r"\s+-\s+" + re.escape(name) + r"$", "", title)
        if title and link:
            items.append({"source": name, "weight": source.get("weight", 1.0), "title": title,
                          "link": link.strip(), "summary": desc if len(desc) <= 400 else desc[:400].rsplit(" ", 1)[0] + "…", "date": date, "image": find_image(it),
                          "zone": source.get("zone"), **({"via": source["name"]} if name != source["name"] else {})})
    return items


def parse_sitemap(xml_bytes, source):
    """Noticias del mapa web que un medio publica para los buscadores (formato de Google News), si no tiene RSS."""
    items = []
    for u in ET.fromstring(xml_bytes):
        g = {}
        for e in u.iter():
            ns, _, tag = e.tag.rpartition("}")
            g.setdefault(("image_" if ns.endswith("sitemap-image/1.1") else "") + tag, (e.text or "").strip())
        if g.get("title") and re.search(source.get("path", ""), g.get("loc", "")):
            items.append({"source": source["name"], "weight": source.get("weight", 1.0), "title": clean(g["title"]), "link": g["loc"],
                          "summary": "", "date": parse_date(g.get("publication_date")), "image": g.get("image_loc") or None,
                          "zone": source.get("zone")})
    return items


# Lo que el medio declara en el artículo cuando no se puede leer entero sin pagar.
PAID = re.compile(r"isAccessibleForFree[\"']?\s*:\s*[\"']?false|paywall--in-content|"
                  r"content_tier[\"'][^>]{0,40}content=[\"'](locked|metered)|content=[\"'](locked|metered)[\"'][^>]{0,40}content_tier", re.I)
# Medios de suscripción: no entran ni a través de Google Noticias ni del buscador de fuentes.
PAID_MEDIA = re.compile(r"^(el mundo|abc|ara|diari ara|el punt avui|infolibre|(the )?new york times.*|el periodico.*|expansion|el economista|"
                        r"diario de sevilla|la voz de galicia|heraldo.*|el correo|diario vasco|el diario vasco|ultima hora)$")
ARTICLES = {}  # artículos ya abiertos, por dirección, para no volver a pedirlos en cada actualización
CACHE, SEEN = ROOT / "articles.json", set()


def read_article(item, source):
    """Abre el artículo una sola vez y apunta si es gratuito y, si el medio no tiene RSS, su resumen, foto y sección."""
    page = download(item["link"], 3_000_000, timeout=12).decode("utf-8", "replace")
    found = {"free": not re.search(source["paid"], page) if source.get("paid") else not PAID.search(page)}
    if source.get("sitemap"):
        meta = {}
        for tag in re.findall(r"<meta\b[^>]*>", page, re.I):
            name, content = (re.search(rf"\b{k}=([\"'])(.*?)\1", tag, re.S) for k in ("(?:name|property)", "content"))
            if name and content:
                meta.setdefault(name[2].lower(), clean(unescape(content[2])))
        summary, image = meta.get("description", ""), meta.get("og:image", "")
        found["summary"] = summary if len(summary) > 30 and norm(summary) != norm(item["title"]) else ""
        rtve = re.search(r"rtve\.es/.*/(\d+)\.shtml", item["link"])
        if image.startswith("http"):  # en RTVE, la misma foto en un tamaño de móvil: el original pesa más de 1 MB
            found["image"] = f"https://img.rtve.es/n/{rtve[1]}?w=1200" if rtve else re.sub(r"^http:", "https:", image)
        found["foreign"] = bool(re.search(r"\b(mundo|internacional)\b", norm(meta.get("rtve.cat_principal", ""))))
    return found


def open_articles(items, source):
    """Completa las noticias con lo que dice cada artículo y quita las de pago. Las que no se pueden comprobar esperan."""
    SEEN.update(i["link"] for i in items)
    delay, todo = source.get("delay", 0), [i for i in items if i["link"] not in ARTICLES]

    def visit(item):
        try:
            ARTICLES[item["link"]] = read_article(item, source)
        except Exception:
            pass
        time.sleep(delay)
    # Si el medio pide espaciar las visitas, se abren pocos artículos en cada actualización.
    with ThreadPoolExecutor(1 if delay else 4) as pool:
        list(pool.map(visit, todo[:3] if delay else todo))
    for i in items:
        i.update({k: v for k, v in ARTICLES.get(i["link"], {}).items() if k != "free" and v})
    known = lambda i: ARTICLES.get(i["link"], {"free": not source.get("mixed")})
    return [i for i in items if known(i)["free"]]


def fetch(source, timeout=20, retry=True):
    req = urllib.request.Request(source["url"], headers={"User-Agent": "DailyNewsPanel/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        if e.code != 429 or not retry:
            raise
        time.sleep(10)  # demasiadas peticiones seguidas: se prueba una vez más
        return fetch(source, timeout, retry=False)
    return gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw


def vec(item):
    c = Counter(tokens(item["title"]))
    for w, n in Counter(tokens(item["summary"])).items():
        c[w] += 0.4 * n
    return c


def cosine(a, b, idf):
    num = sum(a[w] * b[w] * idf.get(w, 1) ** 2 for w in a if w in b)
    da = math.sqrt(sum((v * idf.get(w, 1)) ** 2 for w, v in a.items()))
    db = math.sqrt(sum((v * idf.get(w, 1)) ** 2 for w, v in b.items()))
    return num / (da * db) if da and db else 0.0


def cluster(items, threshold=0.38):
    vecs = [vec(i) for i in items]
    df = Counter(w for v in vecs for w in v)
    n = len(items)
    idf = {w: math.log((n + 1) / (c + 0.5)) + 1 for w, c in df.items()}
    groups = []  # cada grupo: lista de índices
    for i, v in enumerate(vecs):
        best, best_s = None, 0
        for g in groups:
            if any(items[j]["source"] == items[i]["source"] for j in g):
                continue  # un medio no se repite dentro de la misma noticia
            s = max(cosine(v, vecs[j], idf) for j in g)
            if s > best_s:
                best, best_s = g, s
        if best is not None and best_s >= threshold:
            best.append(i)
        else:
            groups.append([i])
    return [[items[i] for i in g] for g in groups]


def score(item, now):
    """Puntuación de la versión de un medio: detalle, datos, titular claro y sobrio, y frescura."""
    t, s = item["title"], item["summary"]
    pts = 3 * min(len(s) / 300, 1.0)
    pts += 1 if re.search(r"\d", t + " " + s) else 0
    sensational = bool(CLICKBAIT.search(norm(t))) or t.count("!") > 0 or t.count("?") > 1 or \
        sum(w.isupper() and len(w) > 3 for w in t.split()) > 1
    pts -= 2 if sensational else 0
    pts += 1 if 40 <= len(t) <= 120 else 0
    age = (now - item["date"]).total_seconds() / 3600 if item["date"] else 24
    pts += 1.5 * max(0.0, 1 - age / 24)
    return pts * item["weight"]


def version(x):
    """Lo que el panel necesita de la versión de un medio para mostrarla si el lector desactiva el elegido."""
    keys = ("source", "title", "link", "summary", "score", "date", "via")  # via: canal por el que llega, si no es el propio medio
    return {k: x[k] for k in keys if x.get(k) is not None}


def build_section(items, now, limit=None):
    """Agrupa las noticias iguales y elige la mejor versión de cada una."""
    groups = cluster(items)
    stories = []
    for g in groups:
        for it in g:
            it["score"] = round(score(it, now), 2)
        g.sort(key=lambda x: -x["score"])
        best = g[0]
        # relevancia: cuántos medios la cubren pesa más que la calidad individual
        rank = len(g) * 3 + best["score"]
        photo = next((i for i in g if i.get("image")), None)  # la del medio elegido o, si no tiene, la de otro
        versions = [version({**i, "date": i["date"].isoformat() if i["date"] else None}) for i in g]
        stories.append({"rank": rank, **versions[0], "covered_by": len(g),
                        "image": photo and photo["image"], "image_source": photo and photo["source"],
                        "photos": [(i["image"], i["source"]) for i in g if i.get("image")],
                        "others": versions[1:]})
        if best.get("zone"):  # en caso de empate, la zona más concreta
            votes = Counter(i["zone"] for i in g)
            stories[-1]["zone"] = max(ZONES, key=lambda z: votes[z])
    stories.sort(key=lambda s: -s["rank"])
    return stories[:limit]


# Sección "internacional" en la dirección del artículo: .../internacional/..., .../mundo/...
FOREIGN_URL = re.compile(r"^https?://[^/]+/(?:[^?#]*/)?(internacional|mundo|international)/", re.I)
FRONT_QUOTA = {"national": 5, "international": 4, "local": 3}  # 12 noticias: llena la cuadrícula
PER_SECTION = 35  # se ven 9; el resto entra al marcar noticias como leídas o con «Ver más»
RESERVE = 25  # noticias de más por apartado, para rellenarlo cuando el lector desactiva medios
PER_FOUND = 8  # noticias de cada fuente encontrada con el buscador, que el lector activa si quiere


def split_foreign(national, international):
    """Pasa a internacional las noticias que las portadas nacionales publican en esa sección."""
    foreign = lambda i: i.get("foreign") or FOREIGN_URL.match(i["link"])
    moved = [i for i in national if foreign(i)]
    seen = {i["link"] for i in international} | {(i["source"], norm(i["title"])) for i in international}
    extra = [i for i in moved if i["link"] not in seen and (i["source"], norm(i["title"])) not in seen]
    return [i for i in national if not foreign(i)], international + extra


def story_similarity(stories):
    """Función que compara dos noticias por su posición en la lista."""
    vecs = [vec(s) for s in stories]
    df = Counter(w for v in vecs for w in v)
    idf = {w: math.log((len(stories) + 1) / (c + 0.5)) + 1 for w, c in df.items()}
    return lambda i, j: cosine(vecs[i], vecs[j], idf)


def absorb(story, twin):
    """Suma a `story` los medios de `twin`, que cuenta la misma noticia en otra sección."""
    have = {story["source"]} | {o["source"] for o in story["others"]}
    new = [o for o in [version(twin)] + twin["others"] if o["source"] not in have]
    # El panel reconoce las noticias ya leídas por sus enlaces: se guardan también los que no se muestran.
    shown = {story["link"]} | {o["link"] for o in story["others"] + new}
    links = [twin["link"]] + [o["link"] for o in twin["others"]] + twin.get("also", [])
    story["also"] = story.get("also", []) + [u for u in links if u not in shown]
    story["others"] = story["others"] + new
    story["covered_by"] += len(new)
    story["rank"] += 3 * len(new)
    story["photos"] = story.get("photos", []) + twin.get("photos", [])
    if not story.get("image"):
        story["image"], story["image_source"] = twin.get("image"), twin.get("image_source")


def separate(national, international, threshold=0.38):
    """Deja cada noticia solo en la sección donde la cubren más medios."""
    pool, n = national + international, len(national)
    similar, gone = story_similarity(pool), set()
    for i in range(n):
        for j in range(n, len(pool)):
            if i in gone:
                break
            if j not in gone and similar(i, j) >= threshold:
                win, lose = (i, j) if pool[i]["covered_by"] > pool[j]["covered_by"] else (j, i)
                absorb(pool[win], pool[lose])
                gone.add(lose)
    keep = lambda idx: sorted((pool[i] for i in idx if i not in gone), key=lambda s: -s["rank"])
    return keep(range(n)), keep(range(n, len(pool)))


def group_vec(story):
    """Palabras de todos los titulares del grupo, recortadas a su raíz para que casen castellano y catalán."""
    roots = lambda text: {w if w.isdigit() else w[:5] for w in tokens(text)}
    c = Counter(roots(story["title"]))
    for o in story["others"]:
        c.update({w: 0.5 for w in roots(o["title"])})
    c.update({w: 0.4 for w in roots(story["summary"])})
    return c


def one_per_story(sections, threshold=0.32, depth=60):
    """Quita las noticias repetidas en toda la página: se queda la más relevante, con los medios de todas."""
    pool = sorted(((name, s) for name, ss in sections.items() for s in ss[:depth]), key=lambda x: -x[1]["rank"])
    vecs = [group_vec(s) for _, s in pool]
    df = Counter(w for v in vecs for w in v)
    idf = {w: math.log((len(pool) + 1) / (c + 0.5)) + 1 for w, c in df.items()}
    kept = []
    for i, (_, s) in enumerate(pool):
        twin = next((k for k in kept if cosine(vecs[i], vecs[k], idf) >= threshold), None)
        if twin is None:
            kept.append(i)
        else:
            absorb(pool[twin][1], s)
    return {name: sorted((pool[k][1] for k in kept if pool[k][0] == name), key=lambda s: -s["rank"])
            for name in sections}


def take_front(sections):
    """Portada: lo más cubierto de cada sección. Lo que sube a portada sale de su sección."""
    pools = {}
    for name, stories in sections.items():
        pools.setdefault("local" if name in ZONES else name, []).extend((name, s) for s in stories)
    front = []
    for pool, stories in pools.items():
        front += sorted(stories, key=lambda x: -x[1]["covered_by"])[:FRONT_QUOTA[pool]]
    rest = {name: [s for s in stories if not any(s is t for _, t in front)] for name, stories in sections.items()}
    return [{**s, "section": name} for name, s in sorted(front, key=lambda x: -x[1]["covered_by"])], rest


def by_zone(stories):
    """Reparte las noticias locales en un apartado por zona."""
    return {z: [s for s in stories if s["zone"] == z] for z in reversed(ZONES)}


def collect(sources, now, hours=30, zones=False):
    items, errors = [], []
    with ThreadPoolExecutor(12) as pool:  # a la vez, para que el lector espere menos
        feeds = [(s, pool.submit(fetch, s)) for s in sources]
    for s, feed in feeds:
        try:
            got = (parse_sitemap if s.get("sitemap") else parse_feed)(feed.result(), s)
        except Exception as e:
            errors.append(f"{s['name']}: {e}")
            continue
        dates = [i["date"] for i in got if i["date"]]
        if not got or (dates and now - max(dates) > timedelta(days=7)):
            errors.append(f"{s['name']}: la fuente responde pero no publica noticias recientes")
            continue
        if s.get("only_places"):
            got = [i for i in got if is_local(i)]
        if s.get("per_item_source"):
            got = [i for i in got if not NOT_NEWS.search(norm(i["title"] + " " + i["source"]))
                   and not PAID_MEDIA.search(norm(i["source"]))]
        for i in got:
            i["zone"] = zone_of(i) if zones else None
        limit = lambda i: timedelta(hours=ZONE_HOURS[i["zone"]] if zones else hours)
        got = [i for i in got if i["date"] is None or timedelta(hours=-1) <= now - i["date"] <= limit(i)]
        seen = {i["link"] for i in items} | {norm(i["title"]) for i in items}
        got = [i for i in got if i["link"] not in seen and norm(i["title"]) not in seen][:MAX_PER_SOURCE]
        items += open_articles(got, s) if s.get("sitemap") or s.get("mixed") else got
    return items, errors


def list_sources(section, sources, errors):
    """Medios de cada apartado, para el botón de información; `failed` marca los que no han respondido.

    Los locales van por su zona y los que cubren toda Cataluña, de los que solo se toma lo local, en «catalonia».
    """
    failed = {e.split(":")[0] for e in errors}
    groups = {}
    for s in sources:
        group = section if section != "local" else \
            s.get("zone") or ("catalonia" if s.get("only_places") else "barcelona")
        groups.setdefault(group, []).append({"name": s["name"], **({"failed": True} if s["name"] in failed else {})})
    return groups


def collect_found(found, now):
    """Noticias de las fuentes encontradas por el buscador, por apartado, y nombres de las que no responden."""
    items, failed = {}, set()
    for name in ("national", "international", "local"):
        feeds = [s for s in found if (s["group"] if s["group"] in FRONT_QUOTA else "local") == name]
        feeds = [{**s, "zone": s["group"], "only_places": True} if name == "local" else s for s in feeds]
        got, errors = collect(feeds, now, zones=name == "local")
        failed |= {e.split(":")[0] for e in errors}
        count, items[name] = Counter(), []
        for i in got:
            count[i["source"]] += 1
            if count[i["source"]] <= PER_FOUND:
                items[name].append(i)
    items["national"], items["international"] = split_foreign(items["national"], items["international"])
    sections = {name: build_section(items[name], now) for name in items}
    sections.update(by_zone(sections.pop("local")))
    return one_per_story(sections, depth=None), failed


def add_found(base, found, threshold=0.32):
    """Une a cada noticia del panel las versiones de las fuentes encontradas (`more`) y devuelve las que no tenían pareja."""
    extra = [(name, s) for name, stories in found.items() for s in stories]
    vecs = [group_vec(s) for s in base] + [group_vec(s) for _, s in extra]
    df = Counter(w for v in vecs for w in v)
    idf = {w: math.log((len(vecs) + 1) / (c + 0.5)) + 1 for w, c in df.items()}
    links = {v["link"]: s for s in base for v in [s] + s["others"]}
    alone = {name: [] for name in found}
    for (name, s), v in zip(extra, vecs[len(base):]):
        twin = links.get(s["link"])
        if twin is None and base:
            best, k = max((cosine(v, vecs[k], idf), k) for k in range(len(base)))
            twin = base[k] if best >= threshold else None
        if twin is None:
            alone[name].append(s)
        else:
            have = {x["source"] for x in [twin] + twin["others"] + twin.get("more", [])}
            twin["more"] = twin.get("more", []) + [x for x in [version(s)] + s["others"] if x["source"] not in have]
    return alone


def main():
    cfg = json.loads((ROOT / "sources.json").read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    if CACHE.exists():
        ARTICLES.update(json.loads(CACHE.read_text(encoding="utf-8")))
    out = {"generated": now.isoformat(), "sections": {}, "sources": {}, "errors": []}
    items = {}
    for name in ("national", "international", "local"):
        items[name], errs = collect(cfg[name], now, zones=name == "local")
        out["errors"] += errs
        for group, sources in list_sources(name, cfg[name], errs).items():
            out["sources"][group] = sources
    items["national"], items["international"] = split_foreign(items["national"], items["international"])
    stories = {name: build_section(items[name], now) for name in items}
    stories["national"], stories["international"] = separate(stories["national"], stories["international"])
    stories.update(by_zone(stories.pop("local")))
    front, rest = take_front(one_per_story(stories))
    out["sections"] = {"front": front, **{name: s[:PER_SECTION] for name, s in rest.items()}}
    out["reserve"] = {name: s[PER_SECTION:PER_SECTION + RESERVE] for name, s in rest.items()}
    shown = [s for group in ("sections", "reserve") for section in out[group].values() for s in section]
    path = ROOT / "found.json"
    found = json.loads(path.read_text(encoding="utf-8"))["sources"] if path.exists() else []
    stories, failed = collect_found(found, now)
    out["extra"] = add_found(shown, stories)
    out["found"] = [{**{k: s[k] for k in ("name", "group", "home", "added")},
                     **({"failed": True} if s["name"] in failed else {})} for s in found]
    shown += [s for section in out["extra"].values() for s in section]
    with ThreadPoolExecutor(48) as pool:
        list(pool.map(sharpen, shown))
    for s in shown:
        del s["rank"], s["photos"]
        s.pop("zone", None)
    # Solo se recuerdan los artículos que los medios siguen anunciando.
    CACHE.write_text(json.dumps({u: ARTICLES[u] for u in sorted(ARTICLES) if u in SEEN}, ensure_ascii=False, indent=0), encoding="utf-8")
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "data.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for e in out["errors"]:
        print("AVISO:", e, file=sys.stderr)
    print({k: len(v) for k, v in out["sections"].items()})


if __name__ == "__main__":
    main()
