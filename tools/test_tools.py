#!/usr/bin/python3
"""Tests for the scripts in this directory. Needs curl and dpkg-dev.

Usage: tools/test_tools.py
"""

import contextlib
import hashlib
import http.server
import importlib.util
import io
import os
import pathlib
import shutil
import subprocess
import tarfile
import tempfile
import threading
import unittest
import urllib.error
from importlib.machinery import SourceFileLoader
from unittest import mock

TOOLS = pathlib.Path(__file__).resolve().parent


def load(name):
    loader = SourceFileLoader(name.replace("-", "_"), str(TOOLS / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def sha256(content):
    return hashlib.sha256(content).hexdigest()


class TemporaryDirectoryTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="with space ")
        self.addCleanup(directory.cleanup)
        self.directory = pathlib.Path(directory.name)


class ImagesOrigTest(TemporaryDirectoryTest):
    CONTENT = b"image" * 100

    def setUp(self):
        super().setUp()
        self.images_orig = load("images-orig")
        self.images_orig.CACHE = self.directory / "cache"
        self.responses = responses = []
        self.requests = requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                status, body = responses.pop(0) if responses else (200, ImagesOrigTest.CONTENT)
                self.send_response(status)
                self.send_header("Content-Length", str(len(ImagesOrigTest.CONTENT)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.images_orig.BASE_URL = f"http://127.0.0.1:{server.server_port}/"
        for patch in (
            mock.patch.object(self.images_orig.time, "sleep"),
            mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"}),
            mock.patch("builtins.print"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def fetch(self):
        path, _ = self.images_orig.fetch("a/image.zip", sha256(self.CONTENT))
        return path.read_bytes()

    def test_retries_after_server_error_and_short_download(self):
        self.responses += [(502, b""), (200, b"short")]
        self.assertEqual(self.fetch(), self.CONTENT)
        self.assertEqual(len(self.requests), 3)

    def test_does_not_retry_when_the_file_does_not_exist(self):
        self.responses += [(404, b"")]
        with self.assertRaises(urllib.error.HTTPError):
            self.fetch()
        self.assertEqual(len(self.requests), 1)

    def test_replaces_a_damaged_file_in_the_cache(self):
        cached = self.images_orig.CACHE / "a/image.zip"
        cached.parent.mkdir(parents=True)
        cached.write_bytes(b"damaged")
        self.assertEqual(self.fetch(), self.CONTENT)

    def test_does_not_cache_a_file_with_the_wrong_checksum(self):
        with self.assertRaises(SystemExit):
            self.images_orig.fetch("a/image.zip", sha256(b"other"))
        self.assertFalse((self.images_orig.CACHE / "a/image.zip").exists())

    def update(self, *known):
        """Update a lock file for an archive without a checksum in the manifest."""
        manifest = self.directory / "manifest.txt"
        manifest.write_text("x4xx_common_mender_default hash a/image.zip 0\n")
        lock = self.directory / "1.0/images.lock"
        lock.parent.mkdir()
        line = "uhd-images-mender-x4xx-1.0 x4xx_common_mender_default hash a/image.zip "
        for checksum in known:
            lock.write_text(line + checksum + "\n")
        cached = self.images_orig.CACHE / "a/image.zip"
        cached.parent.mkdir(parents=True)
        cached.write_bytes(b"damaged")
        try:
            self.images_orig.update(lock, manifest)
        finally:
            self.lock = lock.read_text().splitlines()[-1] if lock.exists() else None
        self.assertEqual(self.lock, line + sha256(self.CONTENT))
        self.assertEqual(cached.read_bytes(), self.CONTENT)

    def test_update_keeps_a_known_checksum(self):
        self.update(sha256(self.CONTENT))

    def test_update_does_not_trust_the_cache_for_a_new_checksum(self):
        self.update()

    def test_update_fails_when_a_known_archive_changed(self):
        with self.assertRaises(SystemExit):
            self.update(sha256(b"original"))
        self.assertTrue(self.lock.endswith(sha256(b"original")))

    def test_source_archive_is_reproducible(self):
        lock = self.directory / "images.lock"
        lock.write_text(f"uhd-images-1.0 target hash a/image.zip {sha256(self.CONTENT)}\n")
        archives = []
        for now in (1_000_000_000, 2_000_000_000):
            orig = self.directory / f"{now}.orig.tar.gz"
            with mock.patch("time.time", return_value=now):
                self.images_orig.create(lock, self.directory / f"source-{now}", orig)
            archives.append(orig.read_bytes())
        self.assertEqual(archives[0], archives[1])
        with tarfile.open(orig) as tar:
            self.assertEqual(tar.getnames(), ["images", "images/image.zip", "images/images.lock"])


class BuildPackageTest(TemporaryDirectoryTest):
    def setUp(self):
        super().setUp()
        shutil.copytree(TOOLS, self.directory / "tools")
        upstream = self.directory / "demo-1.0"
        upstream.mkdir()
        (upstream / "README").write_text("demo\n")
        archive = self.directory / "upstream.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(upstream, "demo-1.0")
        template = self.directory / "packages/demo/debian"
        template.mkdir(parents=True)
        (template / "demo-@SERIES@.install").write_text("README opt/@SERIES@\n")
        series = self.directory / "packages/demo/series/1.0"
        (series / "debian").mkdir(parents=True)
        (series / "debian/changelog").write_text(
            "demo-1.0 (1.0.0-1) unstable; urgency=medium\n\n  * Test.\n\n"
            " -- Test <test@example.com>  Tue, 22 Dec 2026 18:00:00 +0000\n"
        )
        (series / "orig").write_text(f"{archive.as_uri()} {sha256(archive.read_bytes())}\n")
        self.series = series
        self.orig = self.directory / "build/demo-1.0_1.0.0.orig.tar.gz"
        self.expected = archive.read_bytes()

    def prepare(self, **env):
        return subprocess.run(
            [self.directory / "tools/build-package", "demo/1.0", "--prepare"],
            env={**os.environ, **env},
            capture_output=True,
            text=True,
        )

    def test_recovers_from_an_interrupted_download(self):
        curl = self.directory / "bin/curl"
        curl.parent.mkdir()
        # Write a part of the file to the argument of -o, and fail like curl does.
        curl.write_text(
            "#!/bin/sh\n"
            'while [ "$1" != -o ]; do shift; done\n'
            'echo partial > "$2"\n'
            "exit 18\n"
        )
        curl.chmod(0o755)
        result = self.prepare(PATH=f"{curl.parent}:{os.environ['PATH']}")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.orig.exists())
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.orig.read_bytes(), self.expected)

    def test_replaces_a_damaged_file_in_the_cache(self):
        self.orig.parent.mkdir()
        self.orig.write_bytes(b"damaged")
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.orig.read_bytes(), self.expected)

    def select(self, text):
        """Return the result of a template for version 1.0."""
        template = self.directory / "packages/demo/debian/rules"
        template.write_text(text)
        template.chmod(0o755)
        result = self.prepare()
        self.assertEqual(result.returncode, 0, result.stderr)
        prepared = pathlib.Path(result.stdout.strip()) / "debian/rules"
        self.assertTrue(os.access(prepared, os.X_OK))
        return prepared.read_text()

    def test_selects_lines_by_version(self):
        for condition, selected in {
            "SINCE 0.9": True,
            "SINCE 1.0": True,
            "SINCE 1.1": False,
            "SINCE 1.10": False,
            "SINCE 2.0": False,
            "BEFORE 0.9": False,
            "BEFORE 1.0": False,
            "BEFORE 1.1": True,
            "BEFORE 2.0": True,
            "SINCE 0.9 BEFORE 1.1": True,
            "SINCE 1.0 BEFORE 2.0": True,
            "SINCE 0.8 BEFORE 1.0": False,
            "SINCE 1.1 BEFORE 2.0": False,
        }.items():
            with self.subTest(condition):
                self.assertEqual(
                    self.select(f"a\n@{condition}@\nb @SERIES@\n@END@\nc\n"),
                    "a\nb 1.0\nc\n" if selected else "a\nc\n",
                )

    def test_rejects_invalid_conditions(self):
        for text in "@SINCE 1.0@\n", "@END@\n", "@SINCE 1@\n@END@\n", "@BEFORE 1.0 SINCE 0.9@\n@END@\n", "@SINCE 1.0@\n" * 2 + "@END@\n":
            with self.subTest(text):
                (self.directory / "packages/demo/debian/rules").write_text(text)
                self.assertNotEqual(self.prepare().returncode, 0)

    def test_does_not_cache_a_file_with_the_wrong_checksum(self):
        url = (self.series / "orig").read_text().split()[0]
        (self.series / "orig").write_text(f"{url} {sha256(b'other')}\n")
        self.assertNotEqual(self.prepare().returncode, 0)
        self.assertFalse(self.orig.exists())


class ReleaseTest(TemporaryDirectoryTest):
    def setUp(self):
        super().setUp()
        self.release = load("release")

    def check(self, tag):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.release.check(tag)
        return dict(line.split("=") for line in output.getvalue().splitlines())

    def add_changelog(self, path, source, version, suite="unstable"):
        self.release.PACKAGES = self.directory / "packages"
        changelog = self.release.PACKAGES / path / "debian/changelog"
        changelog.parent.mkdir(parents=True)
        changelog.write_text(f"{source} ({version}) {suite}; urgency=medium\n")

    def test_check(self):
        self.add_changelog("uhd/series/4.9", "uhd-4.9", "4.9.0.0-1")
        self.add_changelog("uhd/series/4.11", "uhd-4.11", "4.11.0.0-2")
        self.add_changelog("uhd-images/series/4.9", "uhd-images-4.9", "4.9.0.0-1", "UNRELEASED")
        self.add_changelog("uhd-images/series/4.11", "uhd-images-4.11", "4.11.0.0-1")
        self.add_changelog("uhd-defaults", "uhd-defaults", "4.11.0.0")
        for tag, images, series in (
            ("uhd-4.9/4.9.0.0-1", "false", "4.9"),
            ("uhd-images-4.11/4.11.0.0-1", "true", "4.11"),
            ("uhd-defaults/4.11.0.0", "false", "4.11"),
        ):
            source = tag.split("/")[0]
            self.assertEqual(self.check(tag), {"source": source, "images": images, "series": series})
        for tag in ("uhd-4.11/4.11.0.0-1", "uhd-images-4.9/4.9.0.0-1", "other/1.0", "uhd-4.11"):
            with self.subTest(tag), self.assertRaises(SystemExit):
                self.check(tag)

    def add_artifacts(self):
        for suite in ("trixie", "forky"):
            for kind in ("amd64", "arm64", "source"):
                artifact = self.directory / f"artifacts/uhd-4.11-{suite}-{kind}"
                artifact.mkdir(parents=True)
                if kind == "source":
                    self.add_source(artifact, "uhd-4.11")
                    self.add_source(artifact, "uhd-defaults")
                    continue
                self.add_package(artifact, "libuhd-4.11", kind, "uhd-4.11")
                if kind == "amd64":
                    self.add_package(artifact, "uhd-common", "all", "uhd-defaults (2)")

    def add_source(self, artifact, name):
        package = self.directory / name
        (package / "debian/source").mkdir(parents=True, exist_ok=True)
        (package / "debian/source/format").write_text("3.0 (native)\n")
        (package / "debian/control").write_text(
            f"Source: {name}\nMaintainer: Test <test@example.com>\n\n"
            f"Package: {name}\nArchitecture: any\nDescription: test\n"
        )
        (package / "debian/changelog").write_text(
            f"{name} (1) unstable; urgency=medium\n\n  * Test.\n\n"
            " -- Test <test@example.com>  Tue, 22 Dec 2026 18:00:00 +0000\n"
        )
        subprocess.run(["dpkg-source", "--build", package], cwd=artifact, check=True, capture_output=True)

    def add_package(self, artifact, name, architecture, source):
        package = self.directory / "package"
        (package / "DEBIAN").mkdir(parents=True, exist_ok=True)
        (package / "DEBIAN/control").write_text(
            f"Package: {name}\nSource: {source}\nVersion: 1\nArchitecture: {architecture}\n"
            "Maintainer: Test <test@example.com>\nDescription: test\n"
        )
        deb = artifact / f"{name}_1_{architecture}.deb"
        subprocess.run(["dpkg-deb", "--build", package, deb], check=True, capture_output=True)

    def collect(self, source):
        self.release.collect(source, self.directory / "artifacts", self.directory / "release")
        return {path.name for path in (self.directory / "release").iterdir()}

    def test_collect(self):
        self.add_artifacts()
        names = "libuhd-4.11_1_amd64.deb", "libuhd-4.11_1_arm64.deb", "uhd-4.11_1_source.tar"
        expected = {f"{suite}_{name}" for suite in ("trixie", "forky") for name in names}
        self.assertEqual(self.collect("uhd-4.11"), expected)
        with tarfile.open(self.directory / "release/trixie_uhd-4.11_1_source.tar") as archive:
            self.assertEqual(archive.getnames(), ["uhd-4.11_1.dsc", "uhd-4.11_1.tar.xz"])
            archive.extractall(self.directory / "extracted")
        subprocess.run(
            ["dpkg-source", "--extract", "uhd-4.11_1.dsc"],
            cwd=self.directory / "extracted",
            check=True,
            capture_output=True,
        )

    def add_wheel(self, series, suite):
        artifact = self.directory / f"artifacts/wheels-{series}-{suite}-amd64"
        artifact.mkdir(parents=True)
        (artifact / f"uhd-{series}-{suite}.whl").touch()

    def test_collect_wheels(self):
        self.add_artifacts()
        self.add_wheel("4.11", "trixie")
        self.add_wheel("4.11", "forky")
        self.add_wheel("4.1", "trixie")
        wheels = {name for name in self.collect("uhd-4.11") if name.endswith(".whl")}
        self.assertEqual(wheels, {"uhd-4.11-trixie.whl", "uhd-4.11-forky.whl"})

    def test_collect_package_for_all_architectures(self):
        self.add_artifacts()
        self.add_wheel("4.11", "trixie")
        names = "uhd-common_1_all.deb", "uhd-defaults_1_source.tar"
        expected = {f"{suite}_{name}" for suite in ("trixie", "forky") for name in names}
        self.assertEqual(self.collect("uhd-defaults"), expected)

    def test_collect_fails_when_an_architecture_is_missing(self):
        self.add_artifacts()
        (self.directory / "artifacts/uhd-4.11-forky-arm64/libuhd-4.11_1_arm64.deb").unlink()
        with self.assertRaisesRegex(SystemExit, "forky arm64"):
            self.collect("uhd-4.11")


class RulesTest(TemporaryDirectoryTest):
    def test_python_dependency_does_not_depend_on_path(self):
        debian = self.directory / "debian"
        debian.mkdir()
        rules = (TOOLS.parent / "packages/uhd/debian/rules").read_text()
        (debian / "rules").write_text(rules.replace("@SERIES@", "1.0"))
        (debian / "changelog").write_text(
            "uhd-1.0 (1.0.0.0-1) unstable; urgency=medium\n\n  * Test.\n\n"
            " -- Test <test@example.com>  Tue, 22 Dec 2026 18:00:00 +0000\n"
        )
        commands = self.directory / "bin"
        commands.mkdir()
        for name, output in ("python3", "wrong Python"), ("dh_numpy3", ""):
            (commands / name).write_text(f"#!/bin/sh\necho '{output}'\n")
            (commands / name).chmod(0o755)
        subprocess.run(
            ["make", "-f", "debian/rules", "execute_before_dh_gencontrol"],
            cwd=self.directory,
            env={**os.environ, "PATH": f"{commands}:{os.environ['PATH']}"},
            check=True,
            capture_output=True,
        )
        version = subprocess.run(
            ["/usr/bin/python3", "-c", "import sys; print(*sys.version_info[:2])"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        major, minor = map(int, version.split())
        self.assertEqual(
            (debian / "python3-uhd-1.0.substvars").read_text(),
            f"uhd:Python=python3 (>= {major}.{minor}~), python3 (<< {major}.{minor + 1})\n",
        )


if __name__ == "__main__":
    unittest.main()
