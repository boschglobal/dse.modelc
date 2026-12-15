# Copyright 2026 Robert Bosch GmbH
#
# SPDX-License-Identifier: Apache-2.0

cmake_minimum_required(VERSION 3.21)
if(CMAKE_SOURCE_DIR STREQUAL CMAKE_CURRENT_SOURCE_DIR)
    project(CounterFMU LANGUAGES C)
endif()

if(WIN32)
    set(fmu_os win)
else()
    set(fmu_os linux)
endif()
math(EXPR fmu_bits "${CMAKE_SIZEOF_VOID_P} * 8")
set(fmu_platform "${fmu_os}${fmu_bits}")

add_library(fmu2counter SHARED counter.c)
target_compile_features(fmu2counter PRIVATE c_std_99)
set_target_properties(fmu2counter PROPERTIES PREFIX "")

set(fmu_stage "${CMAKE_CURRENT_BINARY_DIR}/stage")
set(fmu_archive "${CMAKE_CURRENT_BINARY_DIR}/counter.fmu")
file(MAKE_DIRECTORY "${fmu_stage}")
add_custom_command(
    OUTPUT "${fmu_archive}"
    COMMAND ${CMAKE_COMMAND} -E make_directory "${fmu_stage}/binaries/${fmu_platform}"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "$<TARGET_FILE:fmu2counter>" "${fmu_stage}/binaries/${fmu_platform}/"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "${CMAKE_CURRENT_SOURCE_DIR}/modelDescription.xml" "${fmu_stage}/modelDescription.xml"
    COMMAND ${CMAKE_COMMAND} -E tar cf "${fmu_archive}" --format=zip
        modelDescription.xml "binaries/${fmu_platform}/$<TARGET_FILE_NAME:fmu2counter>"
    WORKING_DIRECTORY "${fmu_stage}"
    DEPENDS fmu2counter "${CMAKE_CURRENT_SOURCE_DIR}/modelDescription.xml"
    VERBATIM
)
add_custom_target(counter-fmu ALL DEPENDS "${fmu_archive}")
install(FILES "${fmu_archive}" DESTINATION examples/fmu/counter/fmi2)
