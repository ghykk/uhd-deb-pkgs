#!/usr/bin/env python3
"""Make the source tree of the uhd wheel from a patched UHD source tree.

Used by tools/build-wheels. Needs the Python module mako, which UHD's own code
generators use.
"""

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent

BUILD_REQUIREMENTS = ["scikit-build-core>=0.11", "pybind11>=3.0", "numpy>=2.0"]

PYPROJECT = """\
[build-system]
requires = {requirements}
build-backend = "scikit_build_core.build"

[project]
name = "uhd"
version = "{version}"
description = "Python API of the USRP Hardware Driver {series}, for the library in {prefix}"
license = "GPL-3.0-or-later"
license-files = ["LICENSE"]
requires-python = ">=3.10"
dependencies = {dependencies}

[project.urls]
Homepage = "https://github.com/EttusResearch/uhd"
{scripts}
[tool.scikit-build]
minimum-version = "0.11"
wheel.packages = ["uhd"]
cmake.define.UHD_ROOT = "{prefix}"
"""

SCRIPTS = """
[project.scripts]
rfnoc_modtool = "uhd.rfnoc_utils.rfnoc_modtool:main"
"""

# Before 4.10, UHD passes boost::optional between the module and the library, and
# Python crashes if these were built with different versions of Boost.
BOOST_CHECK = """
from . import _boost_versions

if _boost_versions.wheel != _boost_versions.library:
    raise ImportError(
        "This uhd wheel is for another Debian release. It was built with Boost "
        f"{_boost_versions.wheel}, but libuhd with Boost {_boost_versions.library}. To "
        "install the right wheel, run: uv sync --reinstall-package uhd"
    )
"""


def ignore_library_sources(directory, names):
    """Keep only the headers and the bindings of host/lib."""
    ignored = {"deps", "ic_reg_maps"}.intersection(names)
    for name in names:
        is_file = not (pathlib.Path(directory) / name).is_dir()
        if is_file and not name.endswith((".h", ".hpp", "_python.cpp")):
            ignored.add(name)
    return ignored


def copy_python_files(host, out, prefix, version, check_boost):
    """Copy the Python part of the module and fill in its template."""
    package = host / "python" / "uhd"
    if package.exists():  # since 4.0
        shutil.copytree(
            package,
            out / "uhd",
            ignore=shutil.ignore_patterns("*.in", "*.in-pymod", "__pycache__"),
        )
    else:
        # 3.15 has the files of the module next to its build files.
        package = host / "python"
        (out / "uhd").mkdir()
        for path in package.glob("*.py"):
            shutil.copy(path, out / "uhd")
    major, api = version.split(".")[:2]
    values = {
        "UHD_INSTALL_PATH": prefix,
        "CMAKE_INSTALL_PREFIX": prefix,
        "PKG_DATA_DIR": "share/uhd",
        "UHD_VERSION": version,
        "UHD_VERSION_MAJOR": major,
        "UHD_VERSION_API": api,
        # Fail if the library cannot be loaded, instead of continuing with a
        # module that has almost nothing in it.
        "ENABLE_PYMOD_UTILS": "OFF",
    }
    template = package / "__init__.py.in"
    if template.exists():  # since 4.8
        text = template.read_text()
        # An unknown name is an error, because CMake would leave nothing in its place.
        text = re.sub(r"@(\w+)@", lambda match: values[match[1]], text)
        start = "\nimport os\n"  # after the docstring
    else:
        text = (package / "__init__.py").read_text()
        start = '\nUHD Python API module\n"""\n'
    if check_boost:
        assert start in text
        text = text.replace(start, start + BOOST_CHECK, 1)
        shutil.copy(HERE / "boost_versions.cpp", out / "src")
    (out / "uhd" / "__init__.py").write_text(text)


def adapt_modtool(path):
    """Let main() of rfnoc_modtool work without arguments, as it does since 4.9."""
    old = """def main(pkg_data_dir):
    \"\"\"Run main rfnoc_modtool function.\"\"\"
"""
    new = """def main():
    \"\"\"Run main rfnoc_modtool function.\"\"\"
    from uhd import get_pkg_data_path

    pkg_data_dir = os.path.normpath(get_pkg_data_path())
"""
    path.write_text(path.read_text().replace(old, new))


def generate_sources(host, generated):
    """Run the code generators of UHD that the bindings need."""
    if (host / "lib/include/uhdlib/usrp/common/max287x_python.hpp").exists():  # since 4.9
        for chip in ("max2870", "max2871"):
            script = host / f"lib/ic_reg_maps/gen_{chip}_regs.py"
            subprocess.run([sys.executable, script, generated / f"{chip}_regs.hpp"], check=True)
    common = host / "lib/usrp/common"
    if (common / "mpm_client_python.cpp.mako").exists():  # since 4.11
        subprocess.run(
            [
                sys.executable,
                common / "mpm_client_generate_cpp.py",
                common / "mpm_server.proto",
                generated / "mpm_client.hpp",
                "/dev/null",
                common / "mpm_client.hpp.mako",
                common / "mpm_client.cpp.mako",
                generated / "mpm_client_python.cpp",
                common / "mpm_client_python.cpp.mako",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=pathlib.Path, help="UHD source tree, with patches applied")
    parser.add_argument("version", help="version of the wheel, such as 4.11.0.0+2")
    parser.add_argument("output", type=pathlib.Path, help="directory to create")
    args = parser.parse_args()

    host = args.source / "host"
    out = args.output
    upstream = args.version.split("+")[0]
    major, api = map(int, upstream.split(".")[:2])
    series = f"{major}.{api}"
    prefix = f"/opt/uhd/{series}"

    generated = out / "src/generated"
    generated.mkdir(parents=True)
    shutil.copy(HERE / "CMakeLists.txt", out)
    shutil.copy(host / "LICENSE", out)
    shutil.copytree(host / "lib", out / "src/lib", ignore=ignore_library_sources)
    shutil.copytree(host / "include", out / "src/include")
    (out / "src/python").mkdir()
    shutil.copy(host / "python/pyuhd.cpp", out / "src/python")
    copy_python_files(host, out, prefix, upstream, check_boost=(major, api) < (4, 10))
    scripts = ""
    modtool = out / "uhd/rfnoc_utils/rfnoc_modtool.py"
    if modtool.exists():  # since 4.8
        adapt_modtool(modtool)
        scripts = SCRIPTS
    generate_sources(host, generated)
    dependencies = ["numpy>=1.21"]
    if major >= 4:
        dependencies += ["mako", "ruamel.yaml"]
    if (host / "../debian/patches/usrpctl-reset-without-msgpackrpc.patch").exists():
        dependencies.append("msgpack>=1.0")  # for "usrpctl reset"
    (out / "pyproject.toml").write_text(
        PYPROJECT.format(
            requirements=json.dumps(BUILD_REQUIREMENTS),
            version=args.version,
            series=series,
            prefix=prefix,
            dependencies=json.dumps(dependencies),
            scripts=scripts,
        )
    )
    (out / "build-requirements.txt").write_text("\n".join(BUILD_REQUIREMENTS) + "\n")


if __name__ == "__main__":
    main()
