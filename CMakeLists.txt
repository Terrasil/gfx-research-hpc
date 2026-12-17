cmake_minimum_required(VERSION 3.18)
project(GfxResearchHPC LANGUAGES CXX)

find_package(Threads REQUIRED)
file(WRITE "${CMAKE_BINARY_DIR}/compiler.txt"
     "${CMAKE_CXX_COMPILER_ID} ${CMAKE_CXX_COMPILER_VERSION} / ${CMAKE_GENERATOR}")

add_executable(gfxhpc_cpu native/cpu.cpp)
target_compile_features(gfxhpc_cpu PRIVATE cxx_std_17)
target_link_libraries(gfxhpc_cpu PRIVATE Threads::Threads)
set_target_properties(gfxhpc_cpu PROPERTIES
    CXX_EXTENSIONS OFF
    RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin/$<0:>"
)
if(MSVC)
    target_compile_options(gfxhpc_cpu PRIVATE /W4 /permissive- /fp:precise)
else()
    target_compile_options(gfxhpc_cpu PRIVATE -Wall -Wextra -Wpedantic -ffp-contract=off)
endif()

include(CTest)
if(BUILD_TESTING)
    add_executable(render_tests native/render/tests.cpp)
    target_compile_features(render_tests PRIVATE cxx_std_17)
    add_test(NAME render COMMAND render_tests)
endif()
