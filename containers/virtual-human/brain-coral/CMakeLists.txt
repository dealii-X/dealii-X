cmake_minimum_required(VERSION 3.18)
project(VirtualHumanBrainCoral LANGUAGES CXX)

find_package(ImmersX CONFIG REQUIRED)
find_package(coral CONFIG REQUIRED)
if(NOT ImmersX_WITH_METRIC_FLOW_X)
  message(FATAL_ERROR "The ImmersX SDK must include its MetricFlowX coupling")
endif()
if(NOT EXISTS "${IMMERSX_ELASTODYNAMICS_SOURCE}")
  message(FATAL_ERROR "Set IMMERSX_ELASTODYNAMICS_SOURCE to the native coupled app source")
endif()

# Compile the same application body through a second entry point. The
# registration belongs in this translation unit because the native coupled
# solver is intentionally private to the application.
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
  "${IMMERSX_ELASTODYNAMICS_SOURCE}")
file(READ "${IMMERSX_ELASTODYNAMICS_SOURCE}" _app)
string(FIND "${_app}" "\nint\nmain(" _entry_point)
if(_entry_point LESS 0 OR NOT _app MATCHES "run_coupled_problem\\(")
  message(FATAL_ERROR "The coupled ImmersX application entry point changed")
endif()
string(SUBSTRING "${_app}" 0 ${_entry_point} _body)
set(_plugin_source "${CMAKE_CURRENT_BINARY_DIR}/metric_flow_x_elastodynamics_coral.cc")
file(WRITE "${_plugin_source}" "${_body}\n#include \"registration.h\"\n#else\n#error ImmersX_WITH_METRIC_FLOW_X is required\n#endif\n")
get_filename_component(_app_directory "${IMMERSX_ELASTODYNAMICS_SOURCE}" DIRECTORY)

add_library(virtual_human_brain_coral MODULE "${_plugin_source}")
# Retain the C++ standard selected by the native SDK. Its Taskflow executor
# selects a different layout when the application is forced to use C++20.
target_compile_features(virtual_human_brain_coral PRIVATE cxx_std_17)
target_include_directories(virtual_human_brain_coral PRIVATE
  "${_app_directory}" "${CMAKE_CURRENT_SOURCE_DIR}" ${IMMERSX_APP_INCLUDE_DIR})
target_link_libraries(virtual_human_brain_coral PRIVATE ImmersX::immersx coral::core)
set_target_properties(virtual_human_brain_coral PROPERTIES
  INSTALL_RPATH_USE_LINK_PATH TRUE)
install(TARGETS virtual_human_brain_coral LIBRARY DESTINATION lib)
