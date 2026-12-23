// The versions of Boost that this wheel and the library were built with. Only in
// the wheels before UHD 4.10, see README.md.
#include <uhd/build_info.hpp>
#include <boost/version.hpp>
#include <pybind11/pybind11.h>
#include <algorithm>
#include <string>

PYBIND11_MODULE(_boost_versions, m)
{
    // The same format as boost_version(), such as 1.83
    std::string wheel = BOOST_LIB_VERSION;
    std::replace(wheel.begin(), wheel.end(), '_', '.');
    m.attr("wheel")   = wheel;
    m.attr("library") = uhd::build_info::boost_version();
}
