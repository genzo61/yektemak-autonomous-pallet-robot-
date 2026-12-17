from glob import glob

from setuptools import setup

package_name = "movera_fleet_bridge"


setup(
    name=package_name,
    version="0.3.0",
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
    description="Movera filo ROS koprusu: ROS konulari <-> filo backend (fleet/) WebSocket",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={"console_scripts": [
        "fleet_bridge = movera_fleet_bridge.fleet_bridge:main",
        "order_client = movera_fleet_bridge.order_client:main",
    ]},
)
