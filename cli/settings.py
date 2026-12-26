"""Read the optional settings file shared by the commands.

It is a private TOML file. Command line options always win over it::

    collections = "~/.local/share/goreecloud/search"
    operator_networks = "~/.config/goreecloud/search/operator-networks.txt"
    address_lookup = "https://address.example.org/"
    web_search = "https://searxng.example.org/"
    web_language = "en-US"
    web_engines = "google cse|google, yahoo"
    web_last_resort = "mwmbl"
    web_search_address = "192.0.2.10"
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

SETTINGS_FILE = "~/.config/goreecloud/search/settings.toml"
_ENGINE = r"[a-z0-9][a-z0-9 ._-]{0,39}"
_ENGINES = rf"{_ENGINE}(\| ?{_ENGINE}){{0,4}}"  # Those with a bar between them stand in for each other.


class SettingsError(Exception):
    """The settings file cannot be used; the message is meant for the person."""


@dataclass(frozen=True, slots=True)
class Settings:
    collections: str = "~/.local/share/goreecloud/search"
    operator_networks: str = "~/.config/goreecloud/search/operator-networks.txt"
    address_lookup: str | None = None
    web_search: str | None = None  # Web search is off without it.
    web_language: str = "en"
    web_engines: str | None = None  # Without it, the service chooses.
    web_last_resort: str | None = None  # Asked only when the others gave nothing.
    web_search_address: str | None = None  # Instead of asking DNS.


def settings_from(values: dict[str, object]) -> Settings:
    """Check values and fill in the defaults."""
    known = {field.name for field in fields(Settings)}
    for name, value in values.items():
        if name not in known:
            raise SettingsError(f"there is an unknown setting, {name}")
        if type(value) is not str or not value:
            raise SettingsError(f"{name} must be text in quotation marks")
    if not re.fullmatch(r"[a-z]{2,3}(-[A-Z]{2})?", values.get("web_language", "en")):
        raise SettingsError("web_language must look like en or en-US")
    if not re.fullmatch(f"{_ENGINES}(, ?{_ENGINES}){{0,9}}", values.get("web_engines", "x")):
        raise SettingsError("web_engines must look like \"google cse|google, yahoo\"")
    if "web_last_resort" in values and "web_engines" not in values:
        raise SettingsError("web_last_resort needs web_engines, which names the engines before it")
    if not re.fullmatch(_ENGINE, values.get("web_last_resort", "x")):
        raise SettingsError("web_last_resort must name one engine, such as \"mwmbl\"")
    return Settings(**values)


def read_settings() -> Settings:
    """Return the settings, or the defaults when there is no file."""
    path = Path(SETTINGS_FILE).expanduser()
    try:
        values = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Settings()
    except (OSError, ValueError) as error:
        raise SettingsError(f"{path} cannot be read: {error}") from None
    try:
        return settings_from(values)
    except SettingsError as error:
        raise SettingsError(f"{path}: {error}") from None
