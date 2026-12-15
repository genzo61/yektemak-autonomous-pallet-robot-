cmake_minimum_required(VERSION 3.10)
project(movera_site_outdoor)

find_package(ament_cmake REQUIRED)

# tools/ (dunya ureticisi) kaynakta kalir, kurulmaz
install(
  DIRECTORY launch worlds maps config
  DESTINATION share/${PROJECT_NAME}
)

ament_package()
