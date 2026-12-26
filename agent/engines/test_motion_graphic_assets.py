"""외부 자료: 주소 검사, 이용 조건, 후보 고르기, 출처 (인터넷 없이)."""
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from engines import motion_graphic_assets as mga
from engines import motion_graphic_search as mgf


def commons_page(title, license_name="CC BY-SA 4.0", mime="image/jpeg", w=2400, h=1600, **info):
    return {"title": f"File:{title}", "videoinfo": [{"url": f"https://upload.wikimedia.org/{title}", "mime": mime, "width": w, "height": h, "size": 1000, "descriptionurl": f"https://commons.wikimedia.org/wiki/File:{title}",
                                                       "extmetadata": {"LicenseShortName": {"value": license_name}, "Artist": {"value": "<a href='x'>Kim</a>"}}, **info}]}


def picture(size=(1600, 900), mode="RGB", color=(200, 40, 40)):
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, "PNG")
    return out.getvalue()


class Address(unittest.TestCase):
    def test_only_https_and_listed_sites(self):
        with mock.patch.object(mga.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("208.80.154.224", 443))]):
            self.assertEqual(mga.check_url("https://upload.wikimedia.org/a.jpg"), "upload.wikimedia.org")
            for bad in ("http://upload.wikimedia.org/a.jpg", "https://evil.com/a.jpg", "https://wikimedia.org.evil.com/a.jpg", "https://user@upload.wikimedia.org/a", "https://upload.wikimedia.org:8080/a", "file:///c:/x"):
                with self.assertRaises(ValueError, msg=bad):
                    mga.check_url(bad)

    def test_internal_addresses_are_refused_even_for_listed_names(self):
        for ip in ("127.0.0.1", "10.0.0.5", "192.168.0.2", "169.254.169.254", "::1"):
            with mock.patch.object(mga.socket, "getaddrinfo", return_value=[(0, 0, 0, "", (ip, 443))]), self.assertRaises(ValueError):
                mga.check_url("https://upload.wikimedia.org/a.jpg")

    def test_redirect_is_checked_again(self):
        with self.assertRaises(ValueError):
            mga._Redirects().redirect_request(mock.Mock(), None, 302, "", {}, "https://evil.com/x.exe")

    def test_page_addresses(self):
        for url, want in {"https://commons.wikimedia.org/wiki/File:Apollo_DSKY.jpg": ("commons", "Apollo DSKY.jpg"),
                          "https://upload.wikimedia.org/wikipedia/commons/thumb/6/62/A_b.jpg/800px-A_b.jpg": ("commons", "A b.jpg"),
                          "https://images.nasa.gov/details/as11-40-5875": ("nasa", "as11-40-5875"),
                          "https://images.nasa.gov/details-as11-40-5875.html": ("nasa", "as11-40-5875"),
                          "https://www.flickr.com/photos/someone/123456/in/album": ("flickr", "someone/123456"),
                          "https://commons.wikimedia.org/wiki/Category:DSKY": None, "https://www.google.com/x.jpg": None, "": None}.items():
            self.assertEqual(mga.parse_page(url), want, url)


class License(unittest.TestCase):
    def test_commercial_use_and_editing_must_both_be_allowed(self):
        for good in ("CC BY 4.0", "CC BY-SA 3.0", "CC0", "CC0 1.0", "Public domain", "PDM 1.0", "NASA (public domain)", "BY-SA 2.0"):
            self.assertTrue(mga.license_ok(good), good)
        for bad in ("CC BY-NC 4.0", "CC BY-ND 2.0", "CC BY-NC-SA 2.0", "All Rights Reserved", "Fair use", "", "GFDL"):
            self.assertFalse(mga.license_ok(bad), bad)

    def test_license_is_read_from_the_site_not_from_the_ai(self):
        pages = [commons_page("Good.jpg"), commons_page("Nc.jpg", "CC BY-NC 2.0"), commons_page("Tiny.jpg", w=300, h=200)]
        with mock.patch.object(mga, "_commons_api", return_value=pages):
            got = mga.resolve([f"https://commons.wikimedia.org/wiki/File:{n}" for n in ("Good.jpg", "Nc.jpg", "Tiny.jpg", "Missing.jpg")] + ["https://shop.example.com/ram.jpg"])
        self.assertEqual([bool(c) for c, _ in got], [True, False, False, False, False])
        self.assertEqual(got[0][0]["author"], "Kim")
        self.assertIn("이용 조건", got[1][1])
        self.assertIn("작음", got[2][1])

    def test_video_picks_the_file_that_fits_the_limit(self):
        page = commons_page("Run.webm", mime="video/webm", h=2160, w=3840, duration=60, derivatives=[
            {"src": "https://upload.wikimedia.org/480.webm", "height": 480, "bandwidth": 800_000}, {"src": "https://upload.wikimedia.org/1080.webm", "height": 1080, "bandwidth": 4_000_000}])
        page["videoinfo"][0]["size"] = 500 * 1024 * 1024
        self.assertEqual(mga._from_commons(page)["urls"], ["https://upload.wikimedia.org/1080.webm", "https://upload.wikimedia.org/480.webm"])


class Download(unittest.TestCase):
    def test_photo_is_opened_and_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = {"urls": ["https://a/1", "https://a/2"]}
            with mock.patch.object(mga, "_read", side_effect=[b"<html>not found</html>", picture()]):
                got = mga.download_photo(c, Path(tmp) / "x")
            self.assertEqual((got["path"].suffix, got["w"]), (".jpg", 1600))
            with mock.patch.object(mga, "_read", return_value=picture((300, 200))), self.assertRaises(ValueError):
                mga.download_photo(c, Path(tmp) / "y")
            with mock.patch.object(mga, "_read", return_value=picture(mode="RGBA", color=(0, 0, 0, 0))):
                self.assertEqual(mga.download_photo(c, Path(tmp) / "z")["path"].suffix, ".png")

    def test_program_dressed_as_video_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(mga, "_read", return_value=b"MZ\x90\x00" + b"0" * 99), self.assertRaises(ValueError):
            mga.download_video({"urls": ["https://a/1"]}, Path(tmp) / "v")

    def test_blocked_site_is_left_alone_for_a_while(self):
        err = lambda *a, **k: (_ for _ in ()).throw(mga.urllib.error.HTTPError("u", 429, "", {"Retry-After": "60"}, None))  # noqa: E731
        with mock.patch.object(mga, "check_url", return_value="api.test"), mock.patch.object(mga._opener, "open", side_effect=err) as opened, mock.patch.dict(mga._site_blocked, clear=True):
            for _ in range(3):
                with self.assertRaises(mga.Blocked):
                    mga._open("https://api.test/x", 5, "*/*")
        self.assertEqual(opened.call_count, 1)

    def test_waits_longer_than_the_site_asks(self):
        err = lambda *a, **k: (_ for _ in ()).throw(mga.urllib.error.HTTPError("u", 429, "", {"Retry-After": "10"}, None))  # noqa: E731
        naps: list[float] = []
        with mock.patch.object(mga, "check_url", return_value="api.test"), mock.patch.object(mga._opener, "open", side_effect=err) as opened, mock.patch.dict(mga._site_blocked, clear=True), \
             mock.patch.object(mga.time, "sleep", side_effect=naps.append), self.assertRaises(mga.Blocked):
            mga._open("https://api.test/x", 5, "application/json")
        self.assertEqual((opened.call_count, [n for n in naps if n >= 5]), (3, [13.0, 15.0]))


class Credit(unittest.TestCase):
    def test_only_used_files_are_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            mga.add_credit(folder, "a.jpg", {"site": "NASA", "title": "Aldrin", "page": "https://images.nasa.gov/a", "license": "NASA (public domain)", "author": "NASA"})
            mga.add_credit(folder, "b.jpg", {"site": "Wikimedia Commons", "title": "Other", "page": "p", "license": "CC BY 4.0", "author": "Kim"})
            text = mga.credit_text(folder, ["user/mine.png", "web/a.jpg", "web/a.jpg"])
            self.assertEqual(text.count("Aldrin"), 1)
            self.assertNotIn("Other", text)
            self.assertEqual(mga.credit_text(folder, ["user/mine.png"]), "")


class Search(unittest.TestCase):
    def needs(self):
        scenes = [{"id": "s1", "source": "VIDEO", "idea": "로켓이 솟는다", "sec": 0.0, "end": 4.0, "need": {"kind": "video", "what": "새턴 V 발사", "query": "Saturn V launch"}},
                  {"id": "s2", "source": "PHOTO", "idea": "DSKY 가 보인다", "sec": 4.0, "end": 7.0, "need": {"kind": "photo", "what": "DSKY", "query": "DSKY"}},
                  {"id": "s3", "source": "PHOTO", "idea": "다시 DSKY", "sec": 7.0, "end": 12.0, "need": {"kind": "photo", "what": "DSKY 가까이", "query": "dsky"}}]
        return mgf.collect_needs(scenes, lambda s: s["idea"])

    def test_same_material_is_searched_once(self):
        needs = self.needs()
        self.assertEqual([n["scenes"] for n in needs], [["s1"], ["s2", "s3"]])
        self.assertEqual(needs[1]["sec"], 5.0)

    def test_only_fully_matching_material_is_registered(self):
        ok = {"subject": True, "era": True, "clean": True, "sharp": True}
        page = lambda n: {"site": "Wikimedia Commons", "kind": "photo", "title": n, "about": "", "date": "", "page": f"https://commons/{n}", "author": "K", "license": "CC0", "urls": [n]}  # noqa: E731
        asked = []

        def web(prompt):
            asked.append(prompt)
            return {"needs": [{"n": 1, "pages": ["p1", "p2"]}, {"n": 2, "pages": ["p3"]}]}

        def see(prompt, images):
            self.assertTrue(all(p.is_file() for p in images))
            return {"items": [{"id": "c1a", **ok, "clean": False, "why": "워터마크"}, {"id": "c1b", **ok, "rank": 1, "what": "DSKY 실물", "box": [10, 10, 90, 90]}, {"id": "c2a", **ok, "subject": False, "why": "다른 기기"}]}

        def photo(c, stem):
            Image.new("RGB", (1600, 900)).save(stem.with_suffix(".jpg"))
            return {"path": stem.with_suffix(".jpg"), "w": 1600, "h": 900}
        needs = [{"kind": "photo", "what": w, "query": w, "scenes": ["s"], "lines": ["말"], "sec": 3.0} for w in ("DSKY", "신형 콘솔")]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(mga, "resolve", return_value=[(page("a"), ""), (page("b"), ""), (page("c"), "")]), \
             mock.patch.object(mga, "search", return_value=[]), mock.patch.object(mga, "download_photo", side_effect=photo):
            found = mgf.find(needs, "램", Path(tmp) / "assets", Path(tmp), web, see, lambda p: False, lambda m: None, lambda: False)
            self.assertEqual(len(found), 1)
            (mid, item), = found.items()
            self.assertEqual((needs[0]["ids"], needs[1]["ids"]), ([mid], []))
            self.assertIn("다른 기기", needs[1]["why"])
            self.assertTrue((Path(tmp) / "assets" / item["file"]).is_file())
            self.assertEqual(item["focus"], [50, 50])
            self.assertEqual(mga.read_credits(Path(tmp) / "assets")[item["name"]]["page"], "https://commons/b")
            self.assertFalse((Path(tmp) / "found").exists())
        self.assertNotIn("Read", asked[0])

    def test_missing_material_is_searched_once_more_with_looser_words(self):
        ok = {"subject": True, "era": True, "clean": True, "sharp": True, "what": "아마존 에코", "box": None}
        asked, looked = [], []

        def web(prompt):
            asked.append(prompt)
            return {"needs": [{"n": 1, "pages": [f"p{len(asked)}"]}]}

        def see(prompt, images):
            looked.append(1)
            return {"items": [{"id": "c1a", **ok, "subject": len(looked) == 2, "why": "버튼이 안 보임"}]}

        def photo(c, stem):
            Image.new("RGB", (1600, 900)).save(stem.with_suffix(".jpg"))
            return {"path": stem.with_suffix(".jpg"), "w": 1600, "h": 900}
        page = lambda pages: [({"site": "Wikimedia Commons", "kind": "photo", "title": p, "about": "", "date": "", "page": f"https://commons/{p}", "author": "K", "license": "CC0", "urls": [p]}, "") for p in pages]  # noqa: E731
        needs = [{"kind": "photo", "what": "스마트 스피커", "query": "smart speaker", "scenes": ["s"], "lines": ["말"], "sec": 3.0}]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(mga, "resolve", side_effect=page), mock.patch.object(mga, "search", return_value=[]), mock.patch.object(mga, "download_photo", side_effect=photo):
            found = mgf.find(needs, "램", Path(tmp) / "assets", Path(tmp), web, see, lambda p: False, lambda m: None, lambda: False)
        self.assertEqual((len(asked), len(found), needs[0]["why"]), (2, 1, ""))
        self.assertNotIn("넓혀 찾으세요", asked[0])
        self.assertIn("넓혀 찾으세요", asked[1])
        self.assertIn("버튼이 안 보임", asked[1])

    def test_search_goes_on_without_the_web_but_stops_at_the_usage_limit(self):
        need = lambda: [{"kind": "photo", "what": "x", "query": "x", "scenes": ["s"], "lines": ["말"], "sec": 3.0}]  # noqa: E731
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(mga, "search", return_value=[]) as direct:
            run = lambda msg: mgf.find(need(), "램", Path(tmp) / "a", Path(tmp), mock.Mock(side_effect=RuntimeError(msg)), None, None, lambda m: None, lambda: False)  # noqa: E731
            self.assertEqual(run("연결이 끊겼습니다"), {})
            self.assertTrue(direct.called)
            with self.assertRaises(RuntimeError):
                run("usage limit reached")

    def test_video_wins_over_its_backup_photo(self):
        ok = {"subject": True, "era": True, "clean": True, "sharp": True}
        n = {"kind": "video", "got": [{"id": "p", "kind": "photo"}, {"id": "v", "kind": "video"}]}
        rows = {"items": [{"id": "p", **ok, "rank": 1}, {"id": "v", **ok, "rank": 2}]}
        self.assertEqual([c["id"] for c, _ in mgf.accept(n, rows)], ["v"])
        rows["items"][1]["sharp"] = False
        self.assertEqual([c["id"] for c, _ in mgf.accept(n, rows)], ["p"])


class BlackBorders(unittest.TestCase):
    def picture(self, w=720, h=540):
        im = Image.new("RGB", (w, h), (70, 90, 160))
        im.paste((230, 200, 120), (w // 3, h // 4, w // 2, h))
        return im

    def framed(self, im, dx, dy):
        out = Image.new("RGB", (im.width + 2 * dx, im.height + 2 * dy))
        out.paste(im, (dx, dy))
        return out

    def test_added_bars_are_found(self):
        x0, y0, x1, y1 = mga.black_borders([self.framed(self.picture(), 120, 0)] * 2)
        self.assertAlmostEqual(x0, 0.125, delta=0.01)
        self.assertAlmostEqual(x1, 0.875, delta=0.01)
        self.assertEqual((y0, y1), (0.0, 1.0))
        x0, y0, x1, y1 = mga.black_borders([self.framed(self.picture(), 0, 90)])
        self.assertAlmostEqual(y0, 0.125, delta=0.01)
        self.assertEqual((x0, x1), (0.0, 1.0))

    def test_dark_pictures_are_left_alone(self):
        self.assertIsNone(mga.black_borders([self.picture()]))
        self.assertIsNone(mga.black_borders([self.framed(self.picture(200, 200), 260, 170)]))  # 검은 바탕의 작은 물건
        dark = Image.new("RGB", (960, 540))
        self.assertIsNone(mga.black_borders([dark]))
        self.assertIsNone(mga.black_borders([self.framed(self.picture(), 120, 0), self.picture(960, 540)]))  # 다른 순간에는 가득 찬다

    def test_subject_box_follows_the_crop(self):
        self.assertEqual(mga.inside_crop([42, 30, 62, 100], (0.13, 0.0, 0.87, 1.0)), [39, 30, 66, 100])
        self.assertEqual(mga.inside_crop([10, 5, 90, 95], None), [10, 5, 90, 95])


if __name__ == "__main__":
    unittest.main()
