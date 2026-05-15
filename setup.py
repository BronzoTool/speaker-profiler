#!/usr/bin/env python3
"""Setup script for speaker-profiler standalone package."""

from setuptools import setup, find_packages

with open("README.md", encoding="utf-8") as f:
    long_description = f.read()

setup(
    name="speaker-profiler",
    version="0.1.1",
    description="Stylistic speaker profiling from Scriba transcripts — Avatar project",
    long_description=long_description,
    long_description_content_type="text/markdown",
    author="Officina Bronzo",
    url="https://bronzotools.gumroad.com",
    packages=find_packages(),
    py_modules=["speaker_profiler", "shared", "voiceprint_store"],
    install_requires=[
        "httpx>=0.27.0",
        "pyyaml>=6.0",
        "numpy>=1.24.0",
        "torch>=2.1.0",
        "torchaudio>=2.1.0",
        "speechbrain>=1.0.0",
    ],
    entry_points={
        "console_scripts": [
            "speaker-profiler=speaker_profiler:main",
        ],
    },
    python_requires=">=3.10",
    classifiers=[
        "Development Status :: 4 - Beta",
        "Intended Audience :: Developers",
        "License :: Other/Proprietary License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
        "Topic :: Multimedia :: Sound/Audio :: Speech",
        "Topic :: Scientific/Engineering :: Artificial Intelligence",
    ],
)
