from glob import glob

from setuptools import setup

package_name = "movera_cart_tasks"

setup(
    name=package_name,
    version="0.1.0",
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
    description="MOVERA Cart gorev katmani: sehpa algilama, sehpa altina girme, kaldir-tasi-birak",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "stand_detector = movera_cart_tasks.stand_detector:main",
        ],
    },
)
