cmake_minimum_required(VERSION 3.10)
project(movera_site_akis)

find_package(ament_cmake REQUIRED)
find_package(ament_cmake_python REQUIRED)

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
endif()

ament_package()
