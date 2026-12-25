"""Mises à jour : analyse des versions GitHub, vérifications avant installation, échange de l'exécutable, retour arrière."""
import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path

from ambilight import paths, updater
from ambilight.updater import ReleaseInfo, UpdateError, Updater

GOOD = b"MZ" + b"\x90" * 2000             # ressemble à un programme Windows
GOOD_SHA = hashlib.sha256(GOOD).hexdigest()
BASE = "https://github.com/Skyarz31/ledcontroller/releases/download"


def asset(name, size, digest=None, host=BASE, tag="v1.2.0"):
    item = {"name": name, "size": size, "browser_download_url": f"{host}/{tag}/{name}"}
    if digest:
        item["digest"] = f"sha256:{digest}"
    return item


def release(tag="v1.2.0", assets=None, **extra):
    base = {"tag_name": tag, "name": f"LED Controller {tag[1:]}", "draft": False, "prerelease": False,
            "published_at": "2026-12-18T10:00:00Z", "body": "English notes", "html_url": f"https://github.com/x/y/{tag}",
            "assets": assets if assets is not None else [asset("LedController.exe", len(GOOD), GOOD_SHA, tag=tag)]}
    base.update(extra)
    return base


class FakeResponse:
    def __init__(self, data: bytes, url="", status=200, length=None):
        self._io, self.status, self._url = io.BytesIO(data), status, url
        self.headers = {"Content-Length": str(len(data) if length is None else length)}

    def read(self, n=-1):
        return self._io.read(n)

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeWeb:
    """Un « GitHub » en mémoire : {url: octets | Exception | FakeResponse}. Garde la liste des URL demandées."""

    def __init__(self, table):
        self.table, self.asked = table, []

    def __call__(self, url, accept="*/*"):
        self.asked.append(url)
        answer = self.table[url]
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, FakeResponse):
            return answer
        return FakeResponse(answer, url)


def version_of(found):
    return lambda path: found


class Parsing(unittest.TestCase):
    def test_stable_releases_only_newest_first(self):
        payload = json.dumps([
            release("v1.0.0"), release("v1.2.0"), release("v1.1.0"),
            release("v2.0.0", draft=True), release("v1.9.0", prerelease=True), release("nightly"), release("v1.2"),
        ])
        got = updater.parse_releases(payload)
        self.assertEqual([r.text for r in got], ["1.2.0", "1.1.0", "1.0.0"])

    def test_assets_digest_and_helpers_are_read(self):
        tag = "v1.2.0"
        got = updater.parse_releases(json.dumps([release(tag, [
            asset("LedController.exe", len(GOOD), GOOD_SHA), asset("SHA256SUMS.txt", 90), asset("release-notes.json", 50)])]))[0]
        self.assertTrue(got.has_asset)
        self.assertEqual((got.asset_size, got.asset_digest), (len(GOOD), GOOD_SHA))
        self.assertTrue(got.checksums_url.endswith("SHA256SUMS.txt") and got.notes_url.endswith("release-notes.json"))
        self.assertEqual(got.published, "2026-12-18")

    def test_a_release_without_our_file_is_kept_but_unavailable(self):
        got = updater.parse_releases(json.dumps([release("v1.0.0", [asset("autre.zip", 10)])]))[0]
        self.assertFalse(got.has_asset)

    def test_assets_on_foreign_hosts_are_ignored(self):
        payload = json.dumps([release("v1.2.0", [asset("LedController.exe", 10, host="https://evil.example.com/x")])])
        self.assertFalse(updater.parse_releases(payload)[0].has_asset)
        payload = json.dumps([release("v1.2.0", [asset("LedController.exe", 10, host="http://github.com/x")])])
        self.assertFalse(updater.parse_releases(payload)[0].has_asset)

    def test_garbage_answers_are_refused_politely(self):
        for bad in ("pas du json", "{}", "42"):
            with self.assertRaises(UpdateError):
                updater.parse_releases(bad)

    def test_host_allow_list(self):
        ok = ["https://github.com/a/b", "https://api.github.com/x", "https://objects.githubusercontent.com/x",
              "https://release-assets.githubusercontent.com/y"]
        bad = ["http://github.com/a", "https://github.com.evil.io/a", "https://evilgithub.com/a", "ftp://github.com/a",
               "https://example.com/github.com", "https://githubusercontent.com.evil.io/a", "pas une url"]
        self.assertTrue(all(updater.is_allowed_url(u) for u in ok))
        self.assertFalse(any(updater.is_allowed_url(u) for u in bad))

    def test_version_parsing(self):
        self.assertEqual(updater.parse_version("v1.2.3"), (1, 2, 3))
        self.assertEqual(updater.parse_version("1.10.0"), (1, 10, 0))
        self.assertIsNone(updater.parse_version("1.2"))
        self.assertIsNone(updater.parse_version("v1.2.3-beta"))
        self.assertGreater(updater.parse_version("1.10.0"), updater.parse_version("1.9.9"))
        self.assertEqual(updater.current_version(), updater.parse_version(paths.VERSION))


class Download(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.exe = Path(self.tmp.name) / "LedController.exe"
        self.exe.write_bytes(b"MZ-old")
        self.rel = updater.parse_releases(json.dumps([release()]))[0]

    def web(self, body=GOOD, **extra):
        return FakeWeb({self.rel.asset_url: body, **extra})

    def updater(self, web, found=(1, 2, 0)):
        return Updater(opener=web, read_version=version_of(found))

    def test_good_download_is_verified_and_reported(self):
        steps = []
        path = self.updater(self.web()).download(self.rel, self.exe, lambda d, t: steps.append((d, t)))
        self.assertEqual(path.read_bytes(), GOOD)
        self.assertEqual(steps[-1], (len(GOOD), len(GOOD)))

    def test_tampered_bytes_are_refused_and_nothing_is_left(self):
        bad = GOOD[:-1] + b"X"
        with self.assertRaises(UpdateError) as ctx:
            self.updater(self.web(bad)).download(self.rel, self.exe)
        self.assertIn("somme de contrôle", str(ctx.exception))
        self.assertFalse(Path(str(self.exe) + ".download").exists())

    def test_wrong_announced_size_is_refused(self):
        with self.assertRaises(UpdateError):
            self.updater(self.web(FakeResponse(GOOD, self.rel.asset_url, length=len(GOOD) + 5))).download(self.rel, self.exe)

    def test_a_download_bigger_than_announced_is_cut_off(self):
        big = FakeResponse(GOOD + b"extra", self.rel.asset_url, length=len(GOOD))
        with self.assertRaises(UpdateError):
            self.updater(self.web(big)).download(self.rel, self.exe)
        self.assertFalse(Path(str(self.exe) + ".download").exists())

    def test_an_incomplete_download_is_refused(self):
        short = FakeResponse(GOOD[:100], self.rel.asset_url, length=len(GOOD))
        with self.assertRaises(UpdateError) as ctx:
            self.updater(self.web(short)).download(self.rel, self.exe)
        self.assertIn("incomplet", str(ctx.exception))

    def test_wrong_version_inside_the_file_is_refused(self):
        with self.assertRaises(UpdateError) as ctx:
            self.updater(self.web(), found=(1, 1, 0)).download(self.rel, self.exe)
        self.assertIn("1.1.0", str(ctx.exception))
        with self.assertRaises(UpdateError):
            self.updater(self.web(), found=None).download(self.rel, self.exe)

    def test_not_a_windows_program_is_refused(self):
        junk = b"PK" + b"\0" * 100
        rel = updater.parse_releases(json.dumps([release(assets=[asset("LedController.exe", len(junk), hashlib.sha256(junk).hexdigest())])]))[0]
        with self.assertRaises(UpdateError) as ctx:
            Updater(opener=FakeWeb({rel.asset_url: junk}), read_version=version_of((1, 2, 0))).download(rel, self.exe)
        self.assertIn("programme Windows", str(ctx.exception))

    def test_a_redirect_to_a_foreign_host_is_refused(self):
        evil = FakeResponse(GOOD, "https://evil.example.com/x.exe")
        with self.assertRaises(UpdateError) as ctx:
            self.updater(self.web(evil)).download(self.rel, self.exe)
        self.assertIn("redirigé", str(ctx.exception))

    def test_no_checksum_anywhere_means_no_install(self):
        rel = updater.parse_releases(json.dumps([release(assets=[asset("LedController.exe", len(GOOD))])]))[0]
        with self.assertRaises(UpdateError) as ctx:
            Updater(opener=FakeWeb({rel.asset_url: GOOD}), read_version=version_of((1, 2, 0))).download(rel, self.exe)
        self.assertIn("somme de contrôle", str(ctx.exception))

    def test_checksum_falls_back_to_the_sums_file(self):
        rel = updater.parse_releases(json.dumps([release(assets=[
            asset("LedController.exe", len(GOOD)), asset("SHA256SUMS.txt", 100)])]))[0]
        sums = f"{'0' * 64}  autre.exe\n{GOOD_SHA}  LedController.exe\n".encode()
        web = FakeWeb({rel.asset_url: GOOD, rel.checksums_url: sums})
        self.assertEqual(Updater(opener=web, read_version=version_of((1, 2, 0))).download(rel, self.exe).read_bytes(), GOOD)

    def test_a_release_without_a_file_cannot_be_downloaded(self):
        rel = updater.parse_releases(json.dumps([release(assets=[])]))[0]
        with self.assertRaises(UpdateError):
            Updater(opener=FakeWeb({})).download(rel, self.exe)

    def test_download_can_be_cancelled(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(updater.DownloadCancelled):
            self.updater(self.web()).download(self.rel, self.exe, cancel=cancel)
        self.assertFalse(Path(str(self.exe) + ".download").exists())

    def test_a_foreign_url_is_never_requested(self):
        web = FakeWeb({})
        rel = ReleaseInfo((1, 2, 0), "v1.2.0", "", "", "", "", "https://evil.example.com/a.exe", 10, "0" * 64, None, None)
        with self.assertRaises(UpdateError):
            Updater(opener=web, read_version=version_of((1, 2, 0))).download(rel, self.exe)
        self.assertEqual(web.asked, [])


class Network(unittest.TestCase):
    def test_list_releases_uses_the_projects_own_api_url(self):
        web = FakeWeb({})
        web.table[f"https://api.github.com/repos/{updater.REPO}/releases?per_page=100"] = json.dumps([release()]).encode()
        got = Updater(opener=web).list_releases()
        self.assertEqual(got[0].text, "1.2.0")
        self.assertEqual(web.asked, [f"https://api.github.com/repos/{updater.REPO}/releases?per_page=100"])

    def test_http_errors_are_explained(self):
        def failing(code):
            err = urllib.error.HTTPError("https://api.github.com/x", code, "x", {}, None)
            return Updater(opener=lambda url, accept="*/*": (_ for _ in ()).throw(err), api_url="https://api.github.com/x")
        self.assertIn("privé", self._message(failing(404)))
        self.assertIn("limite", self._message(failing(403)))
        self.assertIn("500", self._message(failing(500)))

    def _message(self, up):
        with self.assertRaises(UpdateError) as ctx:
            up.list_releases()
        return str(ctx.exception)

    def test_offline_is_reported_without_a_traceback(self):
        def offline(url, accept="*/*"):
            raise urllib.error.URLError("pas de réseau")
        self.assertIn("connexion", self._message(Updater(opener=offline)))

    def test_oversized_answers_are_refused(self):
        class Huge(FakeResponse):
            def __init__(self):
                super().__init__(b"x" * 10, "", length=updater.MAX_API + 1)
        up = Updater(opener=lambda url, accept="*/*": Huge())
        self.assertIn("volumineuse", self._message(up))

    def test_notes_come_from_the_json_in_the_right_language(self):
        rel = updater.parse_releases(json.dumps([release(assets=[
            asset("LedController.exe", 10, GOOD_SHA), asset("release-notes.json", 40)])]))[0]
        web = FakeWeb({rel.notes_url: json.dumps({"en": "Hello", "fr": "Bonjour"}).encode()})
        up = Updater(opener=web)
        self.assertEqual(up.notes(rel, "fr"), "Bonjour")
        self.assertEqual(up.notes(rel, "en"), "English notes")          # l'anglais : le texte de la version
        self.assertEqual(up.notes(rel, "de"), "English notes")          # langue absente : repli sur l'anglais

    def test_broken_notes_fall_back_to_the_release_body(self):
        rel = updater.parse_releases(json.dumps([release(assets=[asset("release-notes.json", 40)])]))[0]
        self.assertEqual(Updater(opener=FakeWeb({rel.notes_url: b"{pas json"})).notes(rel, "fr"), "English notes")
        self.assertEqual(Updater(opener=FakeWeb({rel.notes_url: b"[1,2]"})).notes(rel, "fr"), "English notes")

    def test_requests_carry_no_identifying_header(self):
        from unittest import mock
        seen = []

        class Opener:
            def open(self, request, timeout=None):
                seen.append(request)
                return FakeResponse(b"[]", request.full_url)

        with mock.patch.object(updater.urllib.request, "build_opener", lambda *handlers: Opener()):
            updater.default_open("https://api.github.com/x", "application/vnd.github+json")
        headers = {k.lower(): v for k, v in seen[0].header_items()}
        self.assertEqual(headers["user-agent"], f"LedController/{paths.VERSION}")
        self.assertEqual(set(headers), {"user-agent", "accept", "x-github-api-version"})     # rien d'autre : ni nom, ni machine

    def test_redirects_to_foreign_hosts_are_cut_at_the_hop(self):
        handler = updater._SafeRedirects()
        with self.assertRaises(UpdateError):
            handler.redirect_request(updater.urllib.request.Request("https://github.com/a"), None, 302, "Found", {},
                                     "https://evil.example.com/x")


class Swap(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.exe = self.dir / "LedController.exe"
        self.exe.write_bytes(b"MZ-old")
        self.new = self.dir / "LedController.exe.download"
        self.new.write_bytes(b"MZ-new")

    def test_install_keeps_the_previous_exe_as_old(self):
        updater.install(self.new, self.exe)
        self.assertEqual(self.exe.read_bytes(), b"MZ-new")
        self.assertEqual(Path(str(self.exe) + ".old").read_bytes(), b"MZ-old")
        self.assertFalse(self.new.exists())

    def test_a_failed_second_step_puts_the_old_exe_back(self):
        with self.assertRaises(OSError):
            updater.install(self.dir / "inexistant.download", self.exe)
        self.assertEqual(self.exe.read_bytes(), b"MZ-old")
        self.assertFalse(Path(str(self.exe) + ".old").exists())

    def test_an_older_leftover_is_replaced(self):
        Path(str(self.exe) + ".old").write_bytes(b"vieux reste")
        updater.install(self.new, self.exe)
        self.assertEqual(Path(str(self.exe) + ".old").read_bytes(), b"MZ-old")

    def test_cleanup_removes_old_and_partial_downloads(self):
        updater.install(self.new, self.exe)
        Path(str(self.exe) + ".download").write_bytes(b"reste")
        updater.cleanup_old(self.exe)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["LedController.exe"])
        updater.cleanup_old(self.exe)                                   # sans rien à supprimer : sans erreur

    def test_can_write_next_to(self):
        self.assertTrue(updater.can_write_next_to(self.exe))
        self.assertFalse(updater.can_write_next_to(self.dir / "absent" / "LedController.exe"))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["LedController.exe", "LedController.exe.download"])


class Windows(unittest.TestCase):
    def test_reads_the_product_version_of_a_real_executable(self):
        system = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
        found = updater.read_product_version(os.path.join(system, "notepad.exe"))
        self.assertIsNotNone(found)
        self.assertGreater(found[0], 0)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(system)                    # le projet peut être sur un autre disque que Windows : pas de os.path.relpath
        self.assertEqual(updater.read_product_version("notepad.exe"), found)  # un chemin relatif donne le même résultat
        self.assertIsNone(updater.read_product_version(__file__))        # pas un exécutable : pas de version

    def test_waiting_for_a_missing_process_returns_at_once(self):
        self.assertTrue(updater.wait_for_pid(4_000_000_000 % 2**31 + 7, timeout=0.2))

    def test_a_finished_process_is_waited_for(self):
        import subprocess, sys
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        self.assertTrue(updater.wait_for_pid(child.pid, timeout=20))
        child.wait()

    def test_sources_have_nothing_to_replace(self):
        self.assertIsNone(updater.running_exe())

    def test_embedded_notes_for_the_current_version_exist(self):
        self.assertTrue(updater.embedded_notes("fr"), "release-notes/<version>/fr.md manque")
        self.assertEqual(updater.embedded_notes("de"), updater.embedded_notes("en"))
        self.assertEqual(updater.embedded_notes("fr", "0.0.1"), "")


if __name__ == "__main__":
    unittest.main()
