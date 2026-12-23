"""Read the optional settings file shared by the commands.

It is a private TOML file. Command line options always win over it::

    collections = "~/.local/share/goreecloud/search"
    operator_networks = "~/.config/goreecloud/search/operator-networks.txt"
    address_lookup = "https://address.example.org/"
    web_search = "https://searxng.example.org/"
    web_language = "en-US"
    web_search_address = "192.0.2.10"
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

SETTINGS_FILE = "~/.config/goreecloud/search/settings.toml"


class SettingsError(Exception):
    """The settings file cannot be used; the message is meant for the person."""


@dataclass(frozen=True, slots=True)
class Settings:
    collections: str = "~/.local/share/goreecloud/search"
    operator_networks: str = "~/.config/goreecloud/search/operator-networks.txt"
    address_lookup: str | None = None
    web_search: str | None = None  # Web search is off without it.
    web_language: str = "en"
    web_search_address: str | None = None  # Instead of asking DNS.


def read_settings() -> Settings:
    """Return the settings, or the defaults when there is no file."""
    path = Path(SETTINGS_FILE).expanduser()
    try:
        values = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Settings()
    except (OSError, ValueError) as error:
        raise SettingsError(f"{path} cannot be read: {error}") from None
    known = {field.name for field in fields(Settings)}
    for name, value in values.items():
        if name not in known:
            raise SettingsError(f"{path} has an unknown setting: {name}")
        if type(value) is not str or not value:
            raise SettingsError(f"{path}: {name} must be text in quotation marks")
    if not re.fullmatch(r"[a-z]{2,3}(-[A-Z]{2})?", values.get("web_language", "en")):
        raise SettingsError(f"{path}: web_language must look like en or en-US")
    return Settings(**values)
