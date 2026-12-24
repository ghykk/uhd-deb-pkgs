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

    def test_package_without_versions(self):
        package = self.directory / "packages/single"
        (package / "debian").mkdir(parents=True)
        (package / "debian/changelog").write_text(
            (self.series / "debian/changelog").read_text().replace("demo-1.0", "single")
        )
        shutil.copy(self.series / "orig", package / "orig")
        result = subprocess.run(
            [self.directory / "tools/build-package", "single", "--prepare"], capture_output=True, text=True
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        prepared = pathlib.Path(result.stdout.strip())
        self.assertEqual(prepared, self.directory / "build/single-1.0.0")
        self.assertEqual((prepared / "README").read_text(), "demo\n")
        self.assertTrue((prepared / "debian/changelog").exists())
        # Only the debian directory is from this repository.
        self.assertFalse((prepared / "orig").exists())
        self.assertEqual((self.directory / "build/single_1.0.0.orig.tar.gz").read_bytes(), self.expected)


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
        self.add_changelog("nib310rio", "nib310rio", "1.0.0-1")
        for tag, images, driver, series in (
            ("uhd-4.9/4.9.0.0-1", "false", "false", "4.9"),
            ("uhd-images-4.11/4.11.0.0-1", "true", "false", "4.11"),
            ("uhd-defaults/4.11.0.0", "false", "false", "4.11"),
            ("nib310rio/1.0.0-1", "false", "true", ""),
        ):
            source = tag.split("/")[0]
            expected = {"source": source, "images": images, "driver": driver, "series": series}
            self.assertEqual(self.check(tag), expected)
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

    def test_collect_driver(self):
        self.add_artifacts()
        for suite in ("trixie", "forky"):
            artifact = self.directory / f"artifacts/nib310rio-{suite}-amd64"
            artifact.mkdir()
            self.add_package(artifact, "nib310rio-dkms", "all", "nib310rio")
            artifact = self.directory / f"artifacts/nib310rio-{suite}-source"
            artifact.mkdir()
            self.add_source(artifact, "nib310rio")
        names = "nib310rio-dkms_1_all.deb", "nib310rio_1_source.tar"
        expected = {f"{suite}_{name}" for suite in ("trixie", "forky") for name in names}
        self.assertEqual(self.collect("nib310rio"), expected)

    def test_collect_driver_fails_without_source(self):
        artifact = self.directory / "artifacts/nib310rio-trixie-amd64"
        artifact.mkdir(parents=True)
        self.add_package(artifact, "nib310rio-dkms", "all", "nib310rio")
        with self.assertRaisesRegex(SystemExit, "trixie source"):
            self.collect("nib310rio")

    def test_collect_fails_when_an_architecture_is_missing(self):
        self.add_artifacts()
        (self.directory / "artifacts/uhd-4.11-forky-arm64/libuhd-4.11_1_arm64.deb").unlink()
        with self.assertRaisesRegex(SystemExit, "forky arm64"):
            self.collect("uhd-4.11")


class NewVersionTest(TemporaryDirectoryTest):
    PATCH = "--- a/file\n+++ b/file\n@@ -1 +1 @@\n-old\n+new\n"

    def setUp(self):
        super().setUp()
        self.new_version = load("new-version")
        self.new_version.TOP = self.top = self.directory / "top"
        for name in "packages", "tools", "README.md":
            path = TOOLS.parent / name
            (shutil.copytree if path.is_dir() else shutil.copy)(path, self.top / name)
        self.packaged = self.new_version.packaged_versions()
        self.newest = max(self.packaged, key=self.new_version.number)

    def test_new_versions(self):
        packaged = {"3.15": "3.15.0.0", "4.9": "4.9.0.1", "4.10": "4.10.0.0"}
        for tags, expected in (
            (["v3.15.0.0", "v4.9.0.0", "v4.9.0.1", "v4.10.0.0"], []),
            (["v4.9.0.2", "v4.9.0.10", "v4.11.0.0"], ["4.9.0.10", "4.11.0.0"]),
            (["v4.11.0.0-rc1", "v3.14.1.1", "v3.16.0.0", "other"], []),
            (["v5.0.0.0", "v4.12.0.0"], ["4.12.0.0", "5.0.0.0"]),
        ):
            with self.subTest(tags):
                self.assertEqual(self.new_version.new_versions(tags, packaged), expected)

    def add(self, version, content="old\n", rule=""):
        """Add a version whose source archive has a single patched file."""
        source = self.directory / f"uhd-{version}"
        udev = (self.top / "packages/uhd-defaults/debian/uhd-common.udev").read_text()
        for path, text in {
            "file": content,
            "images/manifest.txt": f"x4xx_x410_fpga_default hash a/image.zip {sha256(b'image')}\n",
            "host/utils/uhd-usrp.rules": udev + rule,
        }.items():
            (source / path).parent.mkdir(parents=True, exist_ok=True)
            (source / path).write_text(text)
        archive = self.directory / f"{version}.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            tar.add(source, source.name)
        self.new_version.ARCHIVE = self.directory.as_uri() + "/{}.tar.gz"
        for series in (self.top / "packages/uhd/series").iterdir():
            shutil.rmtree(series / "debian/patches")
            (series / "debian/patches").mkdir()
            (series / "debian/patches/series").write_text("change.patch\n")
            (series / "debian/patches/change.patch").write_text(self.PATCH)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.new_version.add(version)
        release = load("release")
        release.PACKAGES = self.top / "packages"
        for tag in output.getvalue().split("git push origin ")[1].splitlines()[0].split():
            with contextlib.redirect_stdout(io.StringIO()):
                release.check(tag)
        series = self.new_version.series_of(version)
        subprocess.run(
            [self.top / "tools/build-package", f"uhd/{series}", "--prepare"], check=True, capture_output=True
        )
        return output.getvalue()

    def control(self):
        return (self.top / "packages/uhd-defaults/debian/control").read_text()

    def test_add_new_series(self):
        major, minor = self.newest.split(".")
        series = f"{major}.{int(minor) + 1}"
        output = self.add(f"{series}.0.0")
        self.assertNotIn("by hand", output)
        self.assertIn(f"uhd-defaults/{series}.0.0", output)
        self.assertIn(f"Depends: uhd-toolkit-{series},", self.control())
        for name in f"uhd-pinning-{series}", f"uhd-pinning-{series}.0.0", f"uhd-pinning-{self.newest}":
            self.assertEqual(self.control().count(f"Package: {name}\n"), 1)
        pin = self.top / f"packages/uhd-defaults/pinning/uhd-pinning-{series}.0.0"
        self.assertIn(f"Pin: version {series}.0.0*", pin.read_text())
        self.assertNotIn(self.newest, pin.read_text())
        self.assertIn(f"from 4.0 to {series},", (self.top / "README.md").read_text())

    def test_add_patch_release_of_newest_series(self):
        old = self.packaged[self.newest]
        output = self.add(f"{self.newest}.9.9")
        self.assertIn(f"uhd-defaults/{self.newest}.9.9", output)
        for name in f"uhd-pinning-{self.newest}", f"uhd-pinning-{self.newest}.9.9", f"uhd-pinning-{old}":
            self.assertEqual(self.control().count(f"Package: {name}\n"), 1)

    def test_add_patch_release_of_older_series(self):
        control = self.control()
        output = self.add("4.9.9.9")
        self.assertNotIn("uhd-defaults", output)
        self.assertEqual(self.control(), control)
        changelog = self.top / "packages/uhd/series/4.9/debian/changelog"
        self.assertIn(f"uhd-4.9 ({self.packaged['4.9']}-", changelog.read_text())

    def test_add_names_what_needs_work(self):
        output = self.add(f"{self.newest}.9.9", "other\n", 'ATTRS{idVendor}=="1"\n')
        self.assertIn("`change.patch` does not apply. Update it.", output)
        self.assertIn('`ATTRS{idVendor}=="1"`', output)

    def test_add_notices_a_patch_that_upstream_has(self):
        self.assertIn("`change.patch` now. Remove", self.add("4.9.9.9", "new\n"))

    def test_add_rejects_a_packaged_version(self):
        with self.assertRaises(SystemExit):
            self.new_version.add(self.packaged["4.9"])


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
