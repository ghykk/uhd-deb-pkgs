"""Check an installed uhd wheel. Used by tools/test-wheels.

Usage: test.py SERIES

What must happen depends on which libraries are installed:
- With libuhd-SERIES, the wheel loads that one, also if there are others.
- Otherwise, with Debian's own package of the same version, it loads that one. On
  Debian testing, it may refuse a library that has another version of Boost.
- Otherwise, the import fails, also if other versions of UHD are installed.
"""

import glob
import importlib
import platform
import subprocess
import sys

import numpy

series = sys.argv[1]
number = tuple(map(int, series.split(".")))
ours = f"/opt/uhd/{series}"
installed = glob.glob("/opt/uhd/[0-9]*/lib/libuhd.so.*") + glob.glob("/usr/lib/*/libuhd.so.*")
print("Installed libraries:", *installed or ["none"])
expected = [path for path in installed if path.startswith(f"{ours}/")]
expected = expected or [path for path in installed if f"/libuhd.so.{series}." in path]

try:
    import uhd
    from uhd import libpyuhd
except ImportError as error:
    if expected and not expected[0].startswith(ours) and "another Debian release" in str(error):
        # Debian testing moves to a new version of Boost one package at a time. Until all
        # have moved, Debian's library can have another version than the wheel, which
        # was built with the default one. A stable release has one version only.
        assert "VERSION_ID" not in platform.freedesktop_os_release(), error
        print(f"OK: {error}")
        sys.exit()
    assert not expected, error
    assert f"libuhd.so.{series}." in str(error), error
    print(f"OK: {error}")
    sys.exit()
assert expected, "The import worked without a library of this version"

# Not the module of the package python3-uhd-X.Y
assert not uhd.__file__.startswith("/opt/"), uhd.__file__
with open("/proc/self/maps") as maps:
    loaded = {line.split()[-1] for line in maps if "/libuhd.so" in line}
assert loaded == {expected[0]}, loaded
if number >= (4, 7):
    assert uhd.get_version_string().startswith(f"{series}."), uhd.get_version_string()
if number >= (4, 0) and expected[0].startswith(ours):
    # The images are in share/uhd/images below this.
    assert uhd.get_pkg_path() == ours, uhd.get_pkg_path()

# From UHD 4.5 to 4.10, "usrpctl reset -mpm" needs msgpack, which "import uhd" does not.
# Nothing listens on this port, so it fails after it has loaded msgpack.
if (4, 5) <= number < (4, 11):
    reset = importlib.import_module("uhd.usrpctl.commands.reset")
    try:
        reset.MPMClient("127.0.0.1", 1, timeout=5)
    except ConnectionRefusedError:
        pass

# Pass values in both directions.
assert uhd.types.TimeSpec(1.5).get_real_secs() == 1.5
args = uhd.usrp.StreamArgs("fc32", "sc16")
args.channels = [0, 1]
assert list(args.channels) == [0, 1]

if number >= (4, 0):
    # Before UHD 4.10, this passes a boost::optional to the library. It crashes if the
    # library was built with another version of Boost and the wheel does not notice.
    chdr = libpyuhd.chdr
    header = chdr.ChdrHeader()
    header.pkt_type = chdr.PacketType.DATA_WITH_TS
    packet = chdr.ChdrPacket(chdr.ChdrWidth.W64, header, bytes(range(16)), 0x1122334455667788, b"")
    packet = chdr.ChdrPacket.deserialize(chdr.ChdrWidth.W64, packet.serialize())
    assert packet.get_timestamp() == 0x1122334455667788
else:
    # 3.15 keeps its objects in boost::shared_ptr, which pybind11 does not know by itself.
    low_pass = uhd.filters.AnalogFilterLP(
        uhd.filters.FilterType.analog_low_pass, False, 0, "lowpass", 1e6, 0.5
    )
    low_pass.set_cutoff(2e6)
    assert low_pass.get_cutoff() == 2e6
    del low_pass
    assert str(uhd.usrp.SubdevSpec("A:0 B:0")) != ""
    assert uhd.types.TuneRequest(1e9, 1e6).rf_freq == 1e9 + 1e6

# No device is there, so this only checks that the search and its error work.
try:
    uhd.usrp.MultiUSRP("type=b200")
except (LookupError, RuntimeError) as error:
    assert "No devices found" in str(error), error
else:
    raise AssertionError("Found a device")

if number >= (4, 8):
    subprocess.run(["rfnoc_modtool", "--help"], check=True, stdout=subprocess.DEVNULL)

print(f"OK: {expected[0]}, Python {sys.version.split()[0]}, NumPy {numpy.__version__}")
