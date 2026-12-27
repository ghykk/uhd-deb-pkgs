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
| `uhd-images-mender-FAMILY-X.Y` | Mender images, which update the file system of the radios with an ARM processor. `FAMILY` is `e3xx`, `n3xx` or, from 4.1, `x4xx` |
| `uhd-common` | udev rules, `usrp` group, realtime and network buffer limits, for all versions |
| `nib310rio-dkms`, `nib310rio-dev` | Kernel driver of the [USRP B310](#usrp-b310), and its header |
| `uhd-pinning-X.Y`, `uhd-pinning-X.Y.Z.P` | Keep `uhd-toolkit` at a minor version, or everything of X.Y at an exact version |

## Using a version

```sh
/opt/uhd/4.11/bin/uhd_find_devices             # run a tool of one version
. /opt/uhd/4.11/env.sh                         # use it in this shell
cmake -DCMAKE_PREFIX_PATH=/opt/uhd/4.11 ...    # build with it
sudo update-alternatives --config uhd          # change /opt/uhd/current
```

For Debian's own Python, install `python3-uhd-X.Y` and set
`PYTHONPATH=/opt/uhd/X.Y/lib/python3/dist-packages`. For other versions of Python and
for virtual environments, use the [wheels](#python-wheels).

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

## USRP B310

The USRP B310 connects over PCI Express or Thunderbolt. UHD calls it the B300 series
and supports it from version 4.11. Here, `libuhd-4.11` has this support from
4.11.0.0-4, and `uhd-images-4.11` has the firmware and the FPGA image. The computer
also needs the kernel driver `nib310rio`:

```sh
sudo apt install linux-headers-$(uname -r) nib310rio-dkms
/opt/uhd/4.11/bin/uhd_find_devices --args type=b3xx
```

`nib310rio-dkms` has the source of the driver, which is from
[Ettus Research](https://github.com/EttusResearch/usrp-pcie-driver). DKMS compiles it
for each installed kernel that has its headers, also when a new kernel is installed.
Without the headers, the package installs, but there is no driver. `dkms status` shows
the kernels that have it. The package `linux-headers-amd64` or `linux-headers-arm64`
installs the headers of each new kernel of Debian.

With Secure Boot, the kernel only loads the driver after the key that DKMS signs it
with is enrolled. Run `sudo mokutil --import /var/lib/dkms/mok.pub`, restart, and
confirm the key in the menu that appears.

The udev rules of the package are those of Ettus Research. They give all users access
to the device and to `/dev/dma_heap/system`, from which the driver takes its buffers.

The workflow "Build nib310rio" builds the driver for the current kernels of trixie and
forky, on amd64 and arm64, for each change and once a week.
Nobody has tried these packages with a device yet. `nib310rio-dev` has the header that
UHD needs at build time. It is not needed to use a device.

## Python wheels

There are wheels of the `uhd` module for all versions of UHD, for Python 3.10 to 3.15 on
amd64 and arm64. A wheel has only the Python module. It loads the library from
`/opt/uhd/X.Y`, so `libuhd-X.Y` must be installed, and it uses the images of
`uhd-images-X.Y`. The version of the wheel selects the version of UHD, not
`/opt/uhd/current`.

With [uv](https://docs.astral.sh/uv/), put the wheels in one directory, or on a web
server that lists its files, and name that in `pyproject.toml`:

```toml
[project]
name = "my-sdr-app"
version = "0.1"
requires-python = ">=3.12"
dependencies = ["uhd==4.11.*"]

[[tool.uv.index]]
name = "uhd"
url = "/srv/wheels" # or http://...
format = "flat"
explicit = true     # only for uhd, everything else still comes from PyPI

[tool.uv.sources]
uhd = { index = "uhd" }
```

`uv add "uhd==4.9.*"` changes the version. To run one script with another version, use
`uv run --find-links /srv/wheels --with "uhd==4.9.*" script.py`.

Which library a wheel loads depends on what is installed:

| Installed | Result |
|---|---|
| `libuhd-X.Y` | The wheel loads `/opt/uhd/X.Y/lib/libuhd.so.X.Y.0`, whatever other versions there are |
| Not `libuhd-X.Y`, but Debian's own UHD is version X.Y (4.8 on trixie, 4.9 on forky) | The wheel loads Debian's library, which looks for images in `/usr/share/uhd/images` |
| Only other versions | `ImportError: libuhd.so.X.Y.0: cannot open shared object file` |

If Python loads another `uhd` module than the wheel, check that `PYTHONPATH` is not set.

On forky, Debian's library can have another version of Boost than the wheel, while
Debian moves its packages to a new version of Boost. A wheel before UHD 4.10 then
does not load it, and `import uhd` fails with an error that names both versions.
`libuhd-X.Y` is not affected.

From UHD 4.8, the wheels also have the command `rfnoc_modtool`, which needs
`uhd-tools-X.Y`.

Before UHD 4.11, `MultiUSRP.get_mpm_client()` also needs the module `mprpc`. The wheels do
not depend on it, because its last release on PyPI does not build with current versions
of Python.

The last part of the version, such as `+2` in `4.11.0.0+2`, is the revision of the
Debian package that the wheel was built with. The wheels work with other revisions too.
For UHD 3.15, whose version has a `+` already, it follows a dot: `3.15.0.0+git20251107.3`.

The module of UHD 3.15 is much smaller than the later ones. It has `MultiUSRP`, `types`
and `filters`, and nothing for RFNoC.

UHD 3.15 to 4.9 have separate wheels for trixie (`manylinux_2_41`) and forky
(`manylinux_2_42`), because they pass a Boost type to the library, and the Boost
versions of the two releases are not compatible. uv and pip select the right wheel, as
long as the wheels of both releases are in the same place. If a virtual environment or
the cache of uv still has the wheel of the other release, for example after an upgrade
of Debian, `import uhd` fails with an error that says so. `uv sync --reinstall-package
uhd` then installs the right one. From 4.10, there is one wheel for both.

## Repository layout

```
packages/uhd/debian/                  templates for all versions of UHD
packages/uhd/series/X.Y/orig          URL and checksum of the upstream release
packages/uhd/series/X.Y/debian/       changelog, patches, and any file that
                                      replaces a template for this version
packages/uhd-images/                  the same for the images, with images.lock
                                      instead of orig
packages/uhd-defaults/                uhd-toolkit, uhd-common and uhd-pinning-*
packages/nib310rio/                   the kernel driver of the B310, with orig and
                                      debian/ and without versions
tools/build-package                   puts these together and builds them
wheels/                               build files and test of the Python wheels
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
# UHD 4.11 and later need nib310rio-dev. Build it first if apt cannot find it.
sudo mk-build-deps -i -r "$(tools/build-package nib310rio --prepare)/debian/control"
tools/build-package nib310rio -b
sudo apt install ./build/nib310rio-dev_*.deb
sudo mk-build-deps -i -r "$(tools/build-package uhd/4.11 --prepare)/debian/control"
tools/build-package uhd/4.11 -b
tools/build-package uhd-defaults -b
```

The packages are then in `build/`. To build the source packages as well (`.dsc`,
`.orig.tar.gz` and `.debian.tar.xz`), leave out `-b`, or use `-S` for only those.
GitHub Actions builds them too, except for the images, whose source package is
about 2.5 GB.

`tools/build-package uhd-images/4.11 -b` builds the
image packages the same way, after downloading up to 2.5 GB. The tests in `packages/uhd/debian/tests` run
with [autopkgtest](https://manpages.debian.org/autopkgtest) and check that the
packages work next to Debian's UHD:

```sh
sudo autopkgtest build/*.deb build/uhd-4.11-*/ -- null
```

Only run this on a disposable machine or container, because it installs packages.

The Python wheels need uv, and the packages `cmake`, `ninja-build` and `uhd-dev-X.Y`:

```sh
tools/build-wheels 4.11            # into build/wheels, for all versions of Python
tools/test-wheels 4.11 build/wheels
```

For a new version of Python, add it to `wheels/python-versions`.

## Adding a version

The workflow "Weekly check" opens a pull request when there is a new release of UHD,
except for release candidates. `tools/new-version add X.Y.Z.P` makes the same changes by
hand. Its output names what is left to do, such as patches that do not apply anymore.
These are the changes:

1. Create `packages/uhd/series/X.Y` with `orig`, `debian/changelog` and
   `debian/patches`. Start from the patches of the closest version.
2. Put the checksum of the release tarball in `orig`.
3. For the images, create `packages/uhd-images/series/X.Y/debian/changelog`, and run
   `tools/images-orig --update packages/uhd-images/series/X.Y/images.lock MANIFEST`
   with `images/manifest.txt` of that release.
4. For a new latest version, update `uhd-toolkit`, the changelog version and the
   files of `uhd-common` in `packages/uhd-defaults`, and add the pinning packages.

The pinning packages select a version of `uhd-toolkit`, so there are none for the
versions that `uhd-toolkit` never installed. `uhd-toolkit-4.8`, for example, stays
at 4.8 without them.

The kernel driver `nib310rio` has no releases or tags in its repository. Its package is
built from the commit that Ettus Research published as 1.0.0 in its PPA. For a newer
one, put the URL and checksum of the archive of that commit in
`packages/nib310rio/orig`, and add a changelog entry with a version such as
`1.0.0+git20261105-1`.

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
Debian release that they are for, such as `trixie_`. The Python wheels are in the
release too, but the apt repository does not use them. There is only one build of
the images, so those don't have this, and no source package.

Each source package is in one `_source.tar`, so that its files keep the names that
the `.dsc` has. To unpack it without the apt repository:

```sh
tar -xf trixie_uhd-4.11_*_source.tar
dpkg-source -x uhd-4.11_*.dsc
```

A published version never changes. To fix a mistake, add a changelog entry with a
new version, and release that.

The workflow "Weekly check" also installs and tests the newest published version of each
package on the current forky, because a change in Debian, such as a new version of
Boost, can break them. If it fails, it opens an issue, and closes it when all is well
again. Such packages usually need a new version that is built again.

GitHub disables scheduled workflows after 60 days without activity in the repository.
"Weekly check" can be enabled again on its page under "Actions".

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
