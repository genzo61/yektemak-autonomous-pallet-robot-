from glob import glob

from setuptools import setup

package_name = "movera_mapping"

setup(
    name=package_name,
    version="0.1.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/config", glob("config/*.yaml")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="ali",
    maintainer_email="haydar.ali61@hotmail.com",
    description="Movera kapali alan haritalama: 2D LiDAR SLAM, rota surucusu, harita kalite olcumu",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={"console_scripts": [
        "survey_driver = movera_mapping.survey_driver:main",
        "trajectory_logger = movera_mapping.trajectory_logger:main",
        "map_report = movera_mapping.map_report:main",
        "nav_mission = movera_mapping.nav_mission:main",
        "georef = movera_mapping.georef:main",
        "georef_logger = movera_mapping.georef_logger:main",
        "zone_server = movera_mapping.zone_server:main",
    ]},
)
