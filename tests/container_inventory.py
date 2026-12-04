"""Deterministic package inventory for the reviewed Search runtime, not a vulnerability scan."""
import importlib.metadata
import json
import os
import platform
import subprocess
import sys

assert os.getuid() == os.getgid() == 65532, "Run in the nonroot candidate"
raw = subprocess.check_output(
    ["dpkg-query", "-W", "-f=${binary:Package}\t${Version}\t${Architecture}\t${db:Status-Status}\n"],
    text=True, timeout=15,
)
packages = []
for line in raw.splitlines():
    name, version, architecture, status = line.split("\t")
    if status == "installed":
        assert name and version and architecture
        packages.append({"name": name, "version": version, "architecture": architecture})
python_packages = [
    {"name": distribution.metadata["Name"], "version": distribution.version}
    for distribution in importlib.metadata.distributions()
]
assert packages and all(p["name"] and p["version"] for p in python_packages)
print(json.dumps({
    "format": "goreecloud-search-package-inventory-v1",
    "scope": "installed dpkg packages and Python distribution metadata only",
    "platform": platform.machine(),
    "python": platform.python_version(),
    "os_packages": sorted(packages, key=lambda p: (p["name"], p["architecture"], p["version"])),
    "python_packages": sorted(python_packages, key=lambda p: (p["name"].casefold(), p["version"])),
}, sort_keys=True, separators=(",", ":")))
