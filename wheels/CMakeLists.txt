# Builds the Python bindings of UHD against an installed /opt/uhd/X.Y. prepare.py
# copies this file into the source tree of the wheel.
cmake_minimum_required(VERSION 3.20...3.30)
project(python-uhd LANGUAGES CXX)

set(UHD_ROOT "" CACHE PATH "Where UHD is installed, such as /opt/uhd/4.11")

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_VISIBILITY_PRESET hidden)
find_package(Python REQUIRED COMPONENTS Interpreter Development.Module NumPy)
find_package(pybind11 CONFIG REQUIRED)
find_package(Boost REQUIRED)
find_library(UHD_LIBRARY uhd PATHS "${UHD_ROOT}/lib" NO_DEFAULT_PATH REQUIRED)

file(GLOB_RECURSE sources src/lib/*_python.cpp src/generated/*.cpp)
Python_add_library(pyuhd MODULE WITH_SOABI src/python/pyuhd.cpp ${sources})
set_target_properties(pyuhd PROPERTIES
    PREFIX "lib"
    INSTALL_RPATH "${UHD_ROOT}/lib"
    BUILD_WITH_INSTALL_RPATH ON)
# src/include comes last. It is only for headers that UHD does not install, such
# as uhd/cal/cal_utils.hpp.
target_include_directories(pyuhd PRIVATE
    src/lib src/lib/include src/generated "${UHD_ROOT}/include" src/include)
target_link_libraries(pyuhd PRIVATE
    pybind11::headers Python::NumPy Boost::headers "${UHD_LIBRARY}")
if(EXISTS ${CMAKE_SOURCE_DIR}/src/generated/mpm_client_python.cpp)
    target_compile_definitions(pyuhd PRIVATE ENABLE_MPMD)
endif()
install(TARGETS pyuhd LIBRARY DESTINATION uhd)

if(EXISTS ${CMAKE_SOURCE_DIR}/src/boost_versions.cpp)
    Python_add_library(boost_versions MODULE WITH_SOABI src/boost_versions.cpp)
    set_target_properties(boost_versions PROPERTIES
        OUTPUT_NAME "_boost_versions"
        INSTALL_RPATH "${UHD_ROOT}/lib"
        BUILD_WITH_INSTALL_RPATH ON)
    target_include_directories(boost_versions PRIVATE "${UHD_ROOT}/include")
    target_link_libraries(boost_versions PRIVATE
        pybind11::headers Boost::headers "${UHD_LIBRARY}")
    install(TARGETS boost_versions LIBRARY DESTINATION uhd)
endif()
