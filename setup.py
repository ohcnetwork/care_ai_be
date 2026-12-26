#!/usr/bin/env python

"""The setup script."""

from setuptools import find_packages, setup

with open("README.md") as readme_file:
    readme = readme_file.read()

with open("README.md") as history_file:
    history = history_file.read()

requirements = [
    "django>=6.0",
    "djangorestframework",
    "django-environ",
    "jsonschema>=4.0",
    "requests",
]

test_requirements = []

setup(
    author="Open Healthcare Network",
    author_email="info@ohc.network",
    python_requires=">=3.12",
    classifiers=[
        "Development Status :: 2 - Pre-Alpha",
        "Intended Audience :: Developers",
        "License :: OSI Approved :: MIT License",
        "Natural Language :: English",
        "Programming Language :: Python :: 3",
    ],
    description="Answers the CARE AI widgets' questions about an encounter, through Medispeak",
    install_requires=requirements,
    license="MIT license",
    long_description=readme + "\n\n" + history,
    include_package_data=True,
    keywords="care_ai_widgets",
    name="care_ai_widgets",
    packages=find_packages(include=["care_ai_widgets", "care_ai_widgets.*"]),
    test_suite="tests",
    tests_require=test_requirements,
    url="https://github.com/ohcnetwork/care_ai_be",
    version="0.1.0",
    zip_safe=False,
)