# uhd-deb-pkgs

Debian packages of the [USRP Hardware Driver](https://github.com/EttusResearch/uhd)
(UHD) that can be installed side by side, for amd64 and arm64.

There are packages of 3.15 LTS and of each version from 4.0 to 4.11, with its latest
patch release. For 3.15, this is the last commit of its LTS branch.

Each version of UHD has its own directory, such as `/opt/uhd/4.11`, and its own
packages. `/opt/uhd/current` points to one of them. Debian's own UHD in `/usr` is
not touched, and packages that depend on it, such as GNU Radio, keep using it.

## Packages

| Package | Contents |
|---|---|
| `uhd-toolkit` | Nothing itself, depends on the newest `uhd-toolkit-X.Y` |
| `uhd-toolkit-X.Y` | Nothing itself, depends on the packages of UHD X.Y that most users need |
| `libuhd-X.Y`, `uhd-tools-X.Y`, `uhd-dev-X.Y`, `python3-uhd-X.Y` | Library, tools and examples, headers and CMake files, Python module |
| `uhd-rfnoc-dev-X.Y` | HDL sources to build FPGA images, from 4.9 |
| `uhd-images-X.Y` | Firmware and FPGA images |
| `uhd-images-cpld-X.Y` | CPLD images |
| `uhd-images-mender-FAMILY-X.Y` | Mender images, which update the file system of the radios with an ARM processor. `FAMILY` is `e3xx`, `n3xx` or `x4xx` |
| `uhd-common` | udev rules, `usrp` group, realtime and network buffer limits, for all versions |
| `uhd-pinning-X.Y`, `uhd-pinning-X.Y.Z.P` | Keep `uhd-toolkit` at a minor version, or everything of X.Y at an exact version |

## Using a version

```sh
/opt/uhd/4.11/bin/uhd_find_devices             # run a tool of one version
. /opt/uhd/4.11/env.sh                         # use it in this shell
cmake -DCMAKE_PREFIX_PATH=/opt/uhd/4.11 ...    # build with it
sudo update-alternatives --config uhd          # change /opt/uhd/current
```

`find_package(UHD 4.11)` means "4.11 or newer". Use `find_package(UHD 4.11...<4.12)`
to exclude newer versions.

UHD X.Y reads `UHD_IMAGES_DIR_X_Y` before `UHD_IMAGES_DIR`. The same suffix works
for the other path variables that the version reads. None of them is needed normally.

| Variable | Read by |
| --- | --- |
| `UHD_IMAGES_DIR`, `UHD_PKG_PATH`, `UHD_MODULE_PATH`, `UHD_CONFIG_FILE` | All versions |
| `UHD_CAL_DATA_PATH` | 4.0 and later |
| `UHD_PKG_DATA_PATH`, `UHD_MODULE_D_PATH` | 4.8 and later |

To use other images with any version, set `UHD_IMAGES_DIR_X_Y`. Before 4.8,
`UHD_PKG_DATA_PATH` has no effect.

Do not mix two versions in one process, for example through a plugin that was
built with another version. The library has no versioned symbols, so one version
would silently run the code of the other.

## Repository layout

```
packages/uhd/debian/                  templates for all versions of UHD
packages/uhd/series/X.Y/orig          URL and checksum of the upstream release
packages/uhd/series/X.Y/debian/       changelog, patches, and any file that
                                      replaces a template for this version
packages/uhd-images/                  the same for the images, with images.lock
                                      instead of orig
packages/uhd-defaults/                uhd-toolkit, uhd-common and uhd-pinning-*
tools/build-package                   puts these together and builds them
```

In the templates and their file names, `@SERIES@` stands for the version, such
as `4.11`. Lines between `@SINCE 4.9@` and `@END@` are only for version 4.9 and
later, and lines between `@BEFORE 4.9@` and `@END@` only for earlier versions.
`@SINCE 4.5 BEFORE 4.9@` starts lines for 4.5 to 4.8. The
UHD source is not in this repository. Changes to it are
[DEP-3](https://dep-team.pages.debian.net/deps/dep3/) patches in `debian/patches`.

## Building

On the Debian release that the packages are for:

```sh
sudo apt install build-essential curl debhelper devscripts equivs
sudo mk-build-deps -i -r "$(tools/build-package uhd/4.11 --prepare)/debian/control"
tools/build-package uhd/4.11 -b
tools/build-package uhd-defaults -b
```

The packages are then in `build/`. To build the source packages as well (`.dsc`,
`.orig.tar.gz` and `.debian.tar.xz`), leave out `-b`, or use `-S` for only those.
GitHub Actions builds them too, except for the images, whose source package is
about 2.5 GB.

`tools/build-package uhd-images/4.11 -b` builds the
image packages the same way, after downloading 2.5 GB. The tests in `packages/uhd/debian/tests` run
with [autopkgtest](https://manpages.debian.org/autopkgtest) and check that the
packages work next to Debian's UHD:

```sh
sudo autopkgtest build/*.deb build/uhd-4.11-*/ -- null
```

Only run this on a disposable machine or container, because it installs packages.

## Adding a version

1. Create `packages/uhd/series/X.Y` with `orig`, `debian/changelog` and
   `debian/patches`. Start from the patches of the closest version.
2. Put the checksum of the release tarball in `orig`.
3. For the images, create `packages/uhd-images/series/X.Y/debian/changelog`, and run
   `tools/images-orig --update packages/uhd-images/series/X.Y/images.lock MANIFEST`
   with `images/manifest.txt` of that release.
4. Add the version to `.github/workflows/images.yml`.
5. For a new latest version, update `uhd-toolkit`, the changelog version and the
   files of `uhd-common` in `packages/uhd-defaults`, add the pinning packages, and
   change the version in the `system` job of `.github/workflows/build.yml`.

The pinning packages select a version of `uhd-toolkit`, so there are none for the
versions that `uhd-toolkit` never installed. `uhd-toolkit-4.8`, for example, stays
at 4.8 without them.

For a pull request, GitHub Actions builds the versions whose folder changed, and
the newest version after other changes. A merge only builds the newest version. To
build all of them, for example after a change of the templates, run the workflow
"Build packages" by hand. A release always builds and tests its own version.

## Releasing

Push a tag with the name `SOURCE/VERSION`, with the version in the changelog of
that source package, for a commit that is on `master`:

```sh
git tag uhd-4.11/4.11.0.0-1
git push origin uhd-4.11/4.11.0.0-1
```

GitHub Actions then builds and tests the packages again and publishes them as a
GitHub release, from which the apt repository gets them. The files start with the
Debian release that they are for, such as `trixie_`. There is only one build of
the images, so those don't have this, and no source package.

Each source package is in one `_source.tar`, so that its files keep the names that
the `.dsc` has. To unpack it without the apt repository:

```sh
tar -xf trixie_uhd-4.11_*_source.tar
dpkg-source -x uhd-4.11_*.dsc
```

A published version never changes. To fix a mistake, add a changelog entry with a
new version, and release that.

The apt repository must keep the older versions of `uhd-toolkit`, because the
pinning packages select one of them.

## License

The packaging in this repository is free software under the
[GNU General Public License](LICENSE), version 3 or later. This is an unofficial
project, not connected to Ettus Research or National Instruments.

The packages contain work of others, under its own licenses. Each package has a
file `/usr/share/doc/PACKAGE/copyright` with the details:

- **UHD** is by Ettus Research, under the GPL, version 3 or later, with some parts
  under other free licenses. The patches here change it. The source packages are
  in the same release as the binary packages.
- **Firmware and FPGA images** are built by Ettus Research, which publishes them
  under the GPL, version 3 or later. Their source code is in the directories
  `firmware` and `fpga` of UHD, and so also in the source packages.
- **CPLD and Mender images** are built by Ettus Research, which offers them for
  download without naming a license. They are included unchanged, and the license
  of this repository does not apply to them. The source code of the CPLD images is
  in the directory `fpga` of UHD. The Mender images are Linux systems with many
  programs under different licenses, built from
  [meta-ettus](https://github.com/EttusResearch/meta-ettus).
