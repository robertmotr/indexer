cmake_minimum_required(VERSION 3.20)
project(example_project CXX)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
 
add_library(shapes shapes.cpp)
 
add_executable(app main.cpp)
target_link_libraries(app PRIVATE shapes)