"""
Setup configuration for Lassare Python SDK.
"""

from setuptools import find_packages, setup

with open("README.md", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="lassare",
    version="0.3.0",
    author="Lassare",
    author_email="support@lassare.com",
    description="Python SDK for the Lassare Gateway",
    long_description=long_description,
    long_description_content_type="text/markdown",
    url="https://github.com/lassare-hq/lassare",
    project_urls={
        "Documentation": "https://docs.lassare.com/sdks/python",
        "Bug Tracker": "https://github.com/lassare-hq/feedback/issues",
    },
    packages=find_packages(),
    keywords=["lassare", "human-in-the-loop", "ai", "agent", "sdk", "websocket", "approval"],
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: Developers",
        "Topic :: Software Development :: Libraries :: Python Modules",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.11",
        "Programming Language :: Python :: 3.12",
    ],
    python_requires=">=3.11",
    install_requires=[
        "websockets>=12.0",
    ],
    extras_require={
        "dev": [
            "pytest>=7.4.0",
            "pytest-mock>=3.11.0",
        ],
    },
)
