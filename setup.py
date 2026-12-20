"""Setup configuration for eBook Image Extractor."""

from setuptools import find_packages, setup

with open("README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

with open("requirements.txt", "r", encoding="utf-8") as fh:
    requirements = [
        line.strip() for line in fh if line.strip() and not line.startswith("#")
    ]

setup(
    name="ebook-image-extractor",
    version="0.1.0",
    author="Leonardo Klein",
    author_email="leo@ziondev.us",
    description="Python tool to extract images from EPUB and MOBI files with intelligent filtering",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/leonardokr/ebook-image-extractor",
    packages=find_packages(exclude=("tests", "tests.*", "examples", "examples.*")),
    py_modules=["main"],
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: End Users/Desktop",
        "License :: OSI Approved :: MIT License",
        "Operating System :: OS Independent",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.8",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Topic :: Multimedia :: Graphics",
        "Topic :: Text Processing",
        "Topic :: Software Development :: Libraries :: Python Modules",
    ],
    python_requires=">=3.8",
    install_requires=requirements,
    entry_points={
        "console_scripts": [
            "ebook-extract=main:main",
        ],
    },
    keywords="epub, mobi, azw, images, extraction, ebook, converter, manga, comics",
)
