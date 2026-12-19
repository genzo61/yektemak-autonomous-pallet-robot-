from glob import glob

from setuptools import setup

package_name = "movera_localization"

setup(
    name=package_name,
    version="0.1.0",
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
    description="Movera hibrit konumlama: kapali alan LiDAR/AMCL + acik alan RTK-GNSS hakemi",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={"console_scripts": [
        "localization_arbiter = movera_localization.localization_arbiter:main",
        "wheel_odom_sim = movera_localization.wheel_odom_sim:main",
        "localization_monitor = movera_localization.localization_monitor:main",
        "localization_guard = movera_localization.localization_guard:main",
    ]},
)
