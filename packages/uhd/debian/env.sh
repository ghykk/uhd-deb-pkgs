# Select UHD @SERIES@ in the current shell:
#   . /opt/uhd/@SERIES@/env.sh
#
# This does not set PYTHONPATH, which would hide a uhd module that is installed in
# a virtual environment. For Debian's Python, set it to
# /opt/uhd/@SERIES@/lib/python3/dist-packages.
_uhd_prefix=/opt/uhd/@SERIES@
export PATH="$_uhd_prefix/bin:$PATH"
export CMAKE_PREFIX_PATH="$_uhd_prefix${CMAKE_PREFIX_PATH:+:$CMAKE_PREFIX_PATH}"
export PKG_CONFIG_PATH="$_uhd_prefix/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
unset _uhd_prefix
