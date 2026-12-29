cmake_minimum_required(VERSION 3.22)
project(GassarEditor LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(DEPS "${CMAKE_CURRENT_SOURCE_DIR}/deps" CACHE PATH "Original GSSAR dependencies")
set(S "${DEPS}/GSSAR/src")
set(C "${DEPS}/CppSLib")
set(SIF11 "${CMAKE_CURRENT_SOURCE_DIR}/track")
find_package(OpenGL REQUIRED)
find_package(glfw3 CONFIG REQUIRED)
find_package(glad CONFIG REQUIRED)
find_package(ZLIB REQUIRED)
file(GLOB_RECURSE SL CONFIGURE_DEPENDS "${C}/SlLib/*.cpp")
add_library(PCScene STATIC ${SL} "${C}/SeEditor/TrackStudio/Image.cpp"
  "${SIF11}/SeEditor/SifParser.cpp" "${SIF11}/SeEditor/UnityExport.cpp"
  "${C}/SeEditor/Forest/ForestTypes.cpp"
  "${C}/SeEditor/LogicLoader.cpp" "${C}/SeEditor/NavigationLoader.cpp"
  "${C}/SeEditor/XpacUnpacker.cpp" "${C}/SeEditor/StzLoader.cpp"
  Renderer/TrackScene.cpp "${S}/Backend/Surfaces.cpp"
  "${S}/Backend/TextureDecode.cpp" "${S}/Backend/Ps3Edge.cpp")
target_include_directories(PCScene PUBLIC "${C}" "${S}")
target_link_libraries(PCScene PUBLIC ZLIB::ZLIB)
foreach(unit Logger Graphics/Viewport/TexturePreviews)
  get_filename_component(base "${unit}" NAME)
  configure_file("${S}/${unit}.cpp" "${CMAKE_CURRENT_BINARY_DIR}/viewport/${base}.cpp" COPYONLY)
endforeach()
add_library(PCViewport STATIC "${CMAKE_CURRENT_BINARY_DIR}/viewport/Logger.cpp"
  Renderer/ViewportRenderer.cpp "${CMAKE_CURRENT_BINARY_DIR}/viewport/TexturePreviews.cpp")
target_include_directories(PCViewport PRIVATE "${S}/Graphics/Viewport")
target_link_libraries(PCViewport PUBLIC PCScene glfw glad::glad OpenGL::GL)
add_executable(GassarEditor main.cpp)
target_link_libraries(GassarEditor PRIVATE PCViewport comdlg32 gdi32)
if(WIN32)
  target_link_libraries(GassarEditor PRIVATE shell32 ole32)
endif()
if(MSVC)
  target_compile_options(PCScene PRIVATE /bigobj /utf-8)
endif()



if(MSVC)
  target_link_options(GassarEditor PRIVATE /SUBSYSTEM:WINDOWS /ENTRY:mainCRTStartup)
endif()

set_target_properties(GassarEditor PROPERTIES OUTPUT_NAME GSSAR)
foreach(module ClipWriter.py CameraWriter.py NativeCourse.py)
    configure_file(${module} "${CMAKE_CURRENT_BINARY_DIR}/${module}" COPYONLY)
endforeach()
configure_file(BlenderBridge.py "${CMAKE_CURRENT_BINARY_DIR}/BlenderBridge.py" COPYONLY)
configure_file(TrackBridge.py "${CMAKE_CURRENT_BINARY_DIR}/TrackBridge.py" COPYONLY)
configure_file(TrackBuilder.py "${CMAKE_CURRENT_BINARY_DIR}/TrackBuilder.py" COPYONLY)
configure_file(CourseTexture.py "${CMAKE_CURRENT_BINARY_DIR}/CourseTexture.py" COPYONLY)
include(BuildBlenderAddon.cmake)


