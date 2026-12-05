cmake_minimum_required(VERSION 3.10)
project(movera_gazebo)

find_package(ament_cmake REQUIRED)

install(
  DIRECTORY launch models worlds
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
