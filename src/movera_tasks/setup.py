from glob import glob

from setuptools import setup

package_name = "movera_tasks"

setup(
    name=package_name,
    version="0.2.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/config", glob("config/*.yaml")),
        ("share/" + package_name + "/launch", glob("launch/*.py")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="ali",
    maintainer_email="haydar.ali61@hotmail.com",
    description="Movera palet gorevleri: docking, lift, gorev yoneticisi",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "map_explorer = movera_tasks.map_explorer:main",
            "mission_manager = movera_tasks.mission_manager:main",
            "command_mux = movera_tasks.command_mux_node:main",
            "stuck_monitor = movera_tasks.stuck_monitor:main",
            "robot_agent = movera_tasks.robot_agent:main",
            "scan_merger = movera_tasks.scan_merger:main",
            "controller_starter = movera_tasks.controller_starter:main",
            "stand_detector = movera_tasks.stand_detector:main",
            "status_marker = movera_tasks.status_marker:main",
        ],
    },
)
