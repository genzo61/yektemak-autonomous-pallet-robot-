cmake_minimum_required(VERSION 3.16)
project(movera_gazebo_plugins)

if(NOT CMAKE_CXX_STANDARD)
  set(CMAKE_CXX_STANDARD 17)
endif()

find_package(ament_cmake REQUIRED)
# Gazebo Harmonic (ROS 2 Jazzy vendor paketleri)
find_package(gz_sim_vendor REQUIRED)
find_package(gz-sim REQUIRED)
find_package(gz_plugin_vendor REQUIRED)
find_package(gz-plugin REQUIRED COMPONENTS register)
find_package(rclcpp REQUIRED)
find_package(std_msgs REQUIRED)
find_package(std_srvs REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(nav_msgs REQUIRED)
find_package(tf2_ros REQUIRED)
find_package(rosgraph_msgs REQUIRED)
find_package(gz_transport_vendor REQUIRED)
find_package(gz-transport REQUIRED)
find_package(gz_msgs_vendor REQUIRED)
find_package(gz-msgs REQUIRED)

add_library(movera_pallet_attacher SHARED src/pallet_attacher.cpp)
target_link_libraries(movera_pallet_attacher
  gz-sim::gz-sim gz-plugin::register
  rclcpp::rclcpp ${std_msgs_TARGETS} ${std_srvs_TARGETS})

add_library(movera_planar_drive SHARED src/planar_drive.cpp)
target_link_libraries(movera_planar_drive
  gz-sim::gz-sim gz-plugin::register
  rclcpp::rclcpp ${geometry_msgs_TARGETS} ${nav_msgs_TARGETS} tf2_ros::tf2_ros)

add_library(movera_lift_controller SHARED src/lift_controller.cpp)
target_link_libraries(movera_lift_controller
  gz-sim::gz-sim gz-plugin::register rclcpp::rclcpp ${std_msgs_TARGETS})

install(TARGETS movera_pallet_attacher movera_planar_drive movera_lift_controller
  LIBRARY DESTINATION lib
  ARCHIVE DESTINATION lib)

# Seyreltilmis sim saati (ros_gz_bridge /clock yerine)
add_executable(gz_clock_publisher src/clock_publisher.cpp)
target_link_libraries(gz_clock_publisher
  gz-transport::gz-transport gz-msgs::gz-msgs rclcpp::rclcpp ${rosgraph_msgs_TARGETS})
install(TARGETS gz_clock_publisher DESTINATION lib/${PROJECT_NAME})

ament_environment_hooks("${CMAKE_CURRENT_SOURCE_DIR}/env-hooks/${PROJECT_NAME}.dsv.in")
ament_package()
