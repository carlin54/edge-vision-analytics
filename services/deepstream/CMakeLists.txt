cmake_minimum_required(VERSION 3.14)
project(deepstream_app LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

find_package(PkgConfig REQUIRED)
find_package(Boost 1.74 REQUIRED COMPONENTS json)
find_package(CURL REQUIRED)

pkg_check_modules(GST REQUIRED gstreamer-1.0 gstreamer-video-1.0 gstreamer-base-1.0 gstreamer-rtsp-server-1.0 glib-2.0)
pkg_check_modules(RMQ REQUIRED librabbitmq)

set(DEEPSTREAM_SDK_PATH /opt/nvidia/deepstream/deepstream)

add_executable(deepstream_app
    src/main.cpp
    src/analytics.cpp
    src/capture.cpp
    src/heartbeat.cpp
)

target_include_directories(deepstream_app PRIVATE
    ${GST_INCLUDE_DIRS}
    ${Boost_INCLUDE_DIRS}
    ${RMQ_INCLUDE_DIRS}
    ${CURL_INCLUDE_DIRS}
    ${DEEPSTREAM_SDK_PATH}/sources/includes
    src/
)

target_link_directories(deepstream_app PRIVATE
    ${DEEPSTREAM_SDK_PATH}/lib
)

target_link_libraries(deepstream_app PRIVATE
    ${GST_LIBRARIES}
    ${RMQ_LIBRARIES}
    Boost::json
    CURL::libcurl
    nvdsgst_meta
    nvds_meta
    nvds_utils
    nvdsgst_helper
    nvbufsurface
    nvbufsurftransform
    jpeg
    pthread
)

target_compile_options(deepstream_app PRIVATE ${GST_CFLAGS_OTHER} ${RMQ_CFLAGS_OTHER})
target_compile_definitions(deepstream_app PRIVATE HAVE_RMQ)
