from glob import glob
from setuptools import setup

package_name = "yektemak_extensions"

setup(
    name=package_name,
    version="0.5.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.py")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="ali",
    maintainer_email="haydar.ali61@hotmail.com",
    description="Yektemak Faz 5: ortam, algi, API, metrik ve hafif filo",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={"console_scripts": [
        "scan_conditioner = yektemak_extensions.scan_conditioner:main",
        "lidar_odometry = yektemak_extensions.lidar_odometry:main",
        "pallet_perception = yektemak_extensions.perception:main",
        "fleet_metrics = yektemak_extensions.metrics:main",
        "fleet_api = yektemak_extensions.fleet_api:main",
        "environment_manager = yektemak_extensions.environment:main",
        "light_fleet = yektemak_extensions.light_fleet:main",
    ]},
)
