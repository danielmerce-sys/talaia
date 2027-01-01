import gzip, sys, unittest
from datetime import datetime, timezone
from unittest import mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build, find_sources

def rss(items):
    body = "".join(f"<item><title>{t}</title><link>{l}</link><description>{d}</description>"
                   f"<pubDate>Thu, 24 Dec 2026 05:00:00 +0000</pubDate></item>" for t, l, d in items)
    return f"<rss><channel>{body}</channel></rss>".encode()

class T(unittest.TestCase):
    def test_cluster_and_choice(self):
        now = datetime(2026, 12, 24, 6, 0, tzinfo=timezone.utc)
        a = build.parse_feed(rss([("El Gobierno aprueba el decreto de vivienda con 2.000 millones", "http://a/1",
                                   "El Consejo de Ministros aprobó el decreto de vivienda con 2.000 millones para alquiler asequible " * 3),
                                  ("Partido de liga esta noche", "http://a/2", "Previa del partido")]),
                            {"name": "A", "weight": 1})
        b = build.parse_feed(rss([("¡BRUTAL! El Gobierno aprueba el decreto de vivienda!", "http://b/1", "Mira lo que pasa")]),
                             {"name": "B", "weight": 1})
        stories = build.build_section(a + b, now, 10)
        top = stories[0]
        self.assertEqual(top["source"], "A")
        self.assertEqual(top["covered_by"], 2)
        self.assertEqual(top["others"][0]["source"], "B")
        self.assertEqual(len(stories), 2)

    def test_media_title_does_not_replace_headline(self):
        xml = b'''<rss xmlns:media="http://search.yahoo.com/mrss/"><channel><item><title>Titular</title>
            <link>http://a/1</link><media:title>Pie de foto</media:title></item></channel></rss>'''
        self.assertEqual(build.parse_feed(xml, {"name": "A"})[0]["title"], "Titular")

    def test_image_is_widest_photo(self):
        xml = b'''<rss xmlns:media="http://search.yahoo.com/mrss/"><channel><item><title>T</title><link>http://a/1</link>
            <enclosure url="http://a/audio.mp3" type="audio/mpeg"/>
            <media:content url="http://a/s.jpg" width="100"/><media:content url="http://a/l.jpg" width="900"/>
            </item><item><title>U</title><link>http://a/2</link>
            <description>&lt;img alt="x" src="https://a/d.jpg"&gt; Texto</description></item></channel></rss>'''
        self.assertEqual([i["image"] for i in build.parse_feed(xml, {"name": "A"})], ["https://a/l.jpg", "https://a/d.jpg"])

    def test_fetch_gzip(self):
        with mock.patch("urllib.request.urlopen") as m:
            m.return_value.__enter__.return_value.read.return_value = gzip.compress(b"<rss/>")
            self.assertEqual(build.fetch({"url": "http://a"}), b"<rss/>")

    def test_stale_feed_is_reported(self):
        with mock.patch.object(build, "fetch", return_value=rss([("Noticia", "http://a/1", "x")])):
            items, errors = build.collect([{"name": "A", "url": ""}], datetime(2027, 3, 1, tzinfo=timezone.utc))
        self.assertEqual(items, [])
        self.assertTrue(errors[0].startswith("A:"))

    def test_split_foreign(self):
        n = [{"source": "A", "title": "Uno", "link": "https://a.es/internacional/1.html"},
             {"source": "A", "title": "Dos", "link": "https://a.es/espana/2.html"},
             {"source": "B", "title": "Tres", "link": "https://www.elmundo.es/espana/3.html"}]
        nat, inter = build.split_foreign(n, [{"source": "A", "title": "Uno", "link": "https://a.es/x"}])
        self.assertEqual([i["title"] for i in nat], ["Dos", "Tres"])
        self.assertEqual(len(inter), 1)

    def test_page_has_each_story_once(self):
        def s(title, n, src="A"):
            return {"title": title, "summary": "", "source": src, "link": "http://x/" + title, "covered_by": n, "rank": n * 3,
                    "others": [{"source": f"{src}{k}", "title": title, "link": "http://y"} for k in range(n - 1)]}
        words = "uno dos tres cuatro cinco seis siete ocho nueve diez".split()
        front, rest = build.take_front(build.one_per_story({
            "national": [s("La Guardia Urbana de Barcelona tendrá pistolas Taser", 3)] + [s(f"{w}a {w}b {w}c", 2) for w in words],
            "international": [s(f"{w}d {w}e {w}f", 2) for w in words],
            "local": [s("La Guàrdia Urbana de Barcelona tindrà pistoles Taser", 2, "B")] + [s(f"{w}g {w}h {w}i", 1) for w in words]}))
        self.assertEqual(len(front), 12)
        self.assertEqual({x["section"] for x in front}, {"national", "international", "local"})
        self.assertEqual(front[0]["covered_by"], 5)
        titles = [x["title"] for x in front] + [x["title"] for ss in rest.values() for x in ss]
        self.assertEqual(len(titles), len(set(titles)))
        self.assertEqual(sum("Taser" in x for x in titles), 1)

    def test_sources_by_group(self):
        got = build.list_sources("local", [{"name": "A", "zone": "viles"}, {"name": "B"}, {"name": "C", "only_places": True}],
                                 ["B: timed out"])
        self.assertEqual(got, {"viles": [{"name": "A"}], "barcelona": [{"name": "B", "failed": True}], "catalonia": [{"name": "C"}]})
        self.assertEqual(build.list_sources("national", [{"name": "A"}], []), {"national": [{"name": "A"}]})

    def test_zones(self):
        def z(title, summary="", link="http://x", zone=None):
            return build.zone_of({"title": title, "summary": summary, "link": link, "zone": zone})
        self.assertEqual(z("Incendi a Sant Vicenç de Montalt, prop de Mataró"), "viles")
        self.assertEqual(z("Detenido en Mataró (Barcelona)"), "mataro")
        self.assertEqual(z("Obres a Arenys de Mar", "Els veïns de Mataró"), "maresme")
        self.assertEqual(z("Nova línia de bus", zone="viles"), "viles")
        self.assertEqual(z("Vaga a Badalona", zone="maresme"), "barcelona")
        self.assertEqual(z("La reforma del port"), "barcelona")

    def test_small_places_keep_older_news(self):
        def feed(title):
            return rss([(title, "http://a/1", "x")])  # del 24 de diciembre
        now = datetime(2026, 12, 28, tzinfo=timezone.utc)
        for title, n in (("Festa a Llavaneres", 1), ("Festa a Barcelona", 0)):
            with mock.patch.object(build, "fetch", return_value=feed(title)):
                self.assertEqual(len(build.collect([{"name": "A", "url": ""}], now, zones=True)[0]), n)

    def test_front_takes_three_from_all_zones(self):
        s = lambda t: {"title": t, "covered_by": 1, "rank": 3}
        front, rest = build.take_front({"barcelona": [s("a"), s("b")], "viles": [s("c"), s("d")]})
        self.assertEqual(len(front), 3)
        self.assertEqual(sum(map(len, rest.values())), 1)

    def test_separate_keeps_story_where_more_covered(self):
        def s(title, n, src):
            return {"title": title, "summary": "", "source": src, "link": "", "covered_by": n, "rank": n * 3,
                    "others": [{"source": f"{src}{k}", "title": title, "link": ""} for k in range(n - 1)]}
        nat, inter = build.separate([s("Tregua comercial China", 2, "A"), s("Nueva presidenta Congreso", 5, "A")],
                                    [s("Tregua comercial China", 4, "B"), s("Nueva presidenta Congreso", 1, "B")])
        self.assertEqual([(x["title"], x["covered_by"]) for x in nat], [("Nueva presidenta Congreso", 6)])
        self.assertEqual([(x["title"], x["covered_by"]) for x in inter], [("Tregua comercial China", 6)])

    def test_absorb_keeps_every_link(self):
        story = {"source": "A", "title": "x", "link": "a1", "others": [], "covered_by": 1, "rank": 3}
        build.absorb(story, {"source": "A", "title": "y", "link": "a2", "covered_by": 2,
                             "others": [{"source": "B", "title": "z", "link": "b1"}]})
        self.assertEqual([o["link"] for o in story["others"]], ["b1"])
        self.assertEqual(story["also"], ["a2"])

    def test_place_filter(self):
        f = lambda t: build.is_local({"title": t, "summary": ""})
        self.assertTrue(f("Obres a Mataró"))
        self.assertTrue(f("Caldes d'Estrac estrena passeig"))
        self.assertFalse(f("Rússia comença la treva"))
        self.assertFalse(f("El FC Barcelona gana la Champions"))

    def test_image_width(self):
        self.assertEqual(build.image_width(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + (1200).to_bytes(4, "big") + b"\0" * 8), 1200)
        jpeg = b"\xff\xd8\xff\xe0\0\x04ab\xff\xc0\0\x11\x08" + (675).to_bytes(2, "big") + (1200).to_bytes(2, "big") + b"\0" * 9
        self.assertEqual(build.image_width(jpeg), 1200)
        self.assertEqual(build.image_width(b"<html>"), 0)

    def test_small_photo_is_replaced(self):
        def story(url):
            return {"image": url, "image_source": "A", "source": "A", "link": "http://a/1", "others": [],
                    "photos": [(url, "A"), ("https://b/grande.jpg", "B")]}
        widths = {"https://img.europapress.es/fotoweb/fotonoticia_1_1200.jpg": 1200, "https://b/grande.jpg": 1600,
                  "https://a/og.jpg": 640}
        with mock.patch.object(build, "measure", lambda u: widths.get(u, 120)), \
                mock.patch.object(build, "page_image", lambda link: "https://a/og.jpg"):
            s = story("https://img.europapress.es/fotoweb/fotonoticia_1_120.jpg")
            build.sharpen(s)
            self.assertEqual((s["image"][-9:], s["image_source"], s["image_width"]), ("_1200.jpg", "A", 1200))
            s = story("https://a/mini.jpg")  # ni su página tiene una grande: vale la de otro medio
            build.sharpen(s)
            self.assertEqual((s["image"], s["image_source"]), ("https://b/grande.jpg", "B"))
        with mock.patch.object(build, "measure", lambda u: 0), mock.patch.object(build, "page_image", lambda link: None):
            s = story("https://a/mini.jpg")  # si no se puede medir, se queda la que había
            build.sharpen(s)
            self.assertEqual(s["image"], "https://a/mini.jpg")

    def test_found_sources_join_their_story_or_stay_apart(self):
        now = datetime(2026, 12, 24, 6, 0, tzinfo=timezone.utc)
        def stories(name, *items):
            return build.build_section(build.parse_feed(rss(items), {"name": name}), now)
        base = stories("A", ("El Supremo confirma la condena al alcalde de Lugo por prevaricación", "http://a/1", "Condena firme"))
        found = {"national": stories("N", ("El Supremo confirma la condena por prevaricación al alcalde de Lugo", "http://n/1", "Firme"),
                                     ("Nueva línea de tren entre Soria y Burgos", "http://n/2", "Obras"))}
        alone = build.add_found(base, found)
        self.assertEqual([m["source"] for m in base[0]["more"]], ["N"])
        self.assertEqual(base[0]["covered_by"], 1)  # no cuenta hasta que el lector la activa
        self.assertEqual([s["link"] for s in alone["national"]], ["http://n/2"])

    def test_source_read_from_its_news_sitemap(self):
        xml = b'''<urlset xmlns:news="n"><url><loc>https://www.rtve.es/noticias/x/1.shtml</loc><news:news><news:publication><news:name>RTVE</news:name>
            </news:publication><news:publication_date>2026-12-24T05:00:00+01:00</news:publication_date><news:title>Titular</news:title></news:news></url>
            <url><loc>https://www.rtve.es/deportes/2.shtml</loc><news:news><news:title>Gol</news:title></news:news></url></urlset>'''
        page = '''<meta name="description" content="Un resumen &quot;largo&quot; de lo que ha pasado hoy"/><meta property="og:image" content="https://img.rtve.es/a.jpg"/>
            <meta name="RTVE.cat_principal" content="_Noticias Mundo Asia"/>'''.encode()
        now = datetime(2026, 12, 24, 6, 0, tzinfo=timezone.utc)
        source = {"name": "RTVE", "url": "x", "sitemap": True, "path": "/noticias/"}
        with mock.patch.object(build, "fetch", return_value=xml), mock.patch.object(build, "download", return_value=page):
            items, errors = build.collect([source], now)
        self.assertEqual([(i["title"], i["summary"], i["image"]) for i in items],
                         [("Titular", 'Un resumen "largo" de lo que ha pasado hoy', "https://img.rtve.es/n/1?w=1200")])
        self.assertEqual(errors, [])
        self.assertEqual(build.split_foreign(items, []), ([], items))

    def test_paid_articles_are_dropped(self):
        now = datetime(2026, 12, 24, 6, 0, tzinfo=timezone.utc)
        feed = rss([("Noticia abierta de hoy", "http://m/1", "a"), ("Noticia de pago", "http://m/2", "b"), ("Sin comprobar", "http://m/3", "c")])
        def page(url, *_, **__):
            if url.endswith("3"):
                raise OSError("403")
            return b'{"isAccessibleForFree": false}' if url.endswith("2") else b'{"isAccessibleForFree": true}'
        with mock.patch.object(build, "fetch", return_value=feed), mock.patch.object(build, "download", side_effect=page) as get:
            for _ in range(2):  # la segunda vez solo se vuelve a pedir lo que falló
                items, _e = build.collect([{"name": "M", "url": "x", "mixed": True}], now)
                self.assertEqual([i["title"] for i in items], ["Noticia abierta de hoy"])
        self.assertEqual(get.call_count, 4)
        self.assertTrue(build.PAID_MEDIA.search(build.norm("El Periódico")))

    def test_found_source_checks(self):
        text = "<p>" + "palabra " * 130 + "</p>"
        self.assertTrue(find_sources.is_free(text))
        self.assertFalse(find_sources.is_free('<script>{"isAccessibleForFree": "False"}</script>' + text))
        self.assertIsNone(find_sources.is_free("<p>Acepta las cookies</p>"))
        feed = b'<rss><channel><item><source url="https://www.nuevo.es">Nuevo</source></item>' \
               b'<item><source url="https://www.youtube.com">YouTube</source></item></channel></rss>'
        self.assertEqual([c["name"] for c in find_sources.candidates([("national", feed)])], ["Nuevo"])
        known = find_sources.known_labels({"local": [{"name": "M", "url": "https://metropoliabierta.elespanol.com/rss"}]}, [], {})
        self.assertIn(find_sources.domain("https://www.metropoliabierta.cat").split(".")[0], known)


if __name__ == "__main__":
    unittest.main()
