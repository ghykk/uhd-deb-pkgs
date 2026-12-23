# Select UHD @SERIES@ in the current shell:
#   . /opt/uhd/@SERIES@/env.sh
_uhd_prefix=/opt/uhd/@SERIES@
export PATH="$_uhd_prefix/bin:$PATH"
export CMAKE_PREFIX_PATH="$_uhd_prefix${CMAKE_PREFIX_PATH:+:$CMAKE_PREFIX_PATH}"
export PKG_CONFIG_PATH="$_uhd_prefix/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
export PYTHONPATH="$_uhd_prefix/lib/python3/dist-packages${PYTHONPATH:+:$PYTHONPATH}"
unset _uhd_prefix
