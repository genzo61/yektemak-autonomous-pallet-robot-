cmake_minimum_required(VERSION 3.16)
project(movera_site_akis)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(ament_cmake REQUIRED)
find_package(ament_cmake_python REQUIRED)

# Akis V3 fabrika eklentisi (kapilar, isciler, forkliftler, servis araclari, konveyor ve kollar).
# Cekirdek src/v3/core.hh ROS/Gazebo'suz; factory.cc onu gz-sim sistemi olarak sarar.
find_package(gz_sim_vendor REQUIRED)
find_package(gz-sim REQUIRED)
find_package(gz_plugin_vendor REQUIRED)
find_package(gz-plugin REQUIRED COMPONENTS register)
find_package(gz_transport_vendor REQUIRED)
find_package(gz-transport REQUIRED)
find_package(gz_msgs_vendor REQUIRED)
find_package(gz-msgs REQUIRED)
add_library(movera_v3 SHARED src/v3/factory.cc)
target_link_libraries(movera_v3 gz-sim::gz-sim gz-plugin::register gz-transport::core gz-msgs::gz-msgs)
install(TARGETS movera_v3 LIBRARY DESTINATION lib ARCHIVE DESTINATION lib)
ament_environment_hooks("${CMAKE_CURRENT_SOURCE_DIR}/env-hooks/${PROJECT_NAME}.dsv.in")

# Servis araci cekirdegi (ROS'suz) + onu saran dugum
ament_python_install_package(${PROJECT_NAME})
install(PROGRAMS scripts/akis_traffic DESTINATION lib/${PROJECT_NAME})

# tools/ (denetim ve harita ureticisi) kaynakta kalir, kurulmaz
install(
  DIRECTORY launch worlds maps config
  DESTINATION share/${PROJECT_NAME}
)

if(BUILD_TESTING)
  find_package(ament_cmake_pytest REQUIRED)
  ament_add_pytest_test(test_traffic test/test_traffic.py)
  # V3 cekirdegi: ideal eklem geri bildirimiyle 300 s (kapilar, gecisler, kollar, harici tetik)
  add_executable(test_v3_core test/test_v3_core.cc)
  target_compile_options(test_v3_core PRIVATE -UNDEBUG)
  ament_add_test(test_v3_core GENERATE_RESULT_FOR_RETURN_CODE_ZERO
    COMMAND $<TARGET_FILE:test_v3_core> TIMEOUT 120)
endif()

ament_package()
