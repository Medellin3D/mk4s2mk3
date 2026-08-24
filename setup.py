from setuptools import setup

setup(
    name="OctoPrint-Mk4s2mk3",
    version="1.0.1",
    description="Guardián G-code MK4S→MK3S para OctoPrint: reescribe/dropea/capea comandos incompatibles en vivo",
    long_description=open("README.md", encoding="utf-8").read(),
    long_description_content_type="text/markdown",
    url="https://github.com/jorgelserve/gcodeTranslator",
    license="MIT",
    packages=["octoprint_mk4s2mk3"],
    package_data={"octoprint_mk4s2mk3": ["templates/*.jinja2"]},
    entry_points={"octoprint.plugin": ["mk4s2mk3 = octoprint_mk4s2mk3"]},
    classifiers=[
        "Development Status :: 4 - Beta",
        "Environment :: Web Environment",
        "Framework :: Flask",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
    ],
    python_requires=">=3.7,<4",
)
