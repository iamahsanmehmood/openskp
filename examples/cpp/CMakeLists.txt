cmake_minimum_required(VERSION 3.21)
project(skp_to_glb_example LANGUAGES C CXX)

add_subdirectory(../../packages/cpp openskp)
add_executable(skp_to_glb main.cpp)
target_link_libraries(skp_to_glb PRIVATE OpenSkp::OpenSkp)
