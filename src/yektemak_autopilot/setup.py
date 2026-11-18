from glob import glob

from setuptools import setup

package_name = "yektemak_autopilot"
setup(
    name=package_name,
    version="0.5.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/launch", glob("launch/*.py")),
        ("share/" + package_name + "/config/ardupilot", glob("config/ardupilot/*")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="ali",
    maintainer_email="haydar.ali61@hotmail.com",
    description="ArduPilot Rover SITL (Pixhawk) baglantisi: JSON fizik koprusu, GUIDED hiz, EKF3 TF",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={"console_scripts": ["autopilot_node = yektemak_autopilot.autopilot_node:main"]},
)
