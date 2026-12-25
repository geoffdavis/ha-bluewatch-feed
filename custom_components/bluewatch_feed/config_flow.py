"""Config flow for BlueWatch Feed."""

from __future__ import annotations

from typing import Any

import probatio as vol
from yarl import URL

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
)
from homeassistant.const import CONF_TOKEN, CONF_URL
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import DOMAIN
from .feed import FeedAuthError, FeedError, async_hello

SCHEMA = vol.Schema(
    {
        vol.Required(CONF_URL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.URL)
        ),
        vol.Required(CONF_TOKEN): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)


def clean_url(value: str) -> str | None:
    """Return scheme://host:port, or None if it isn't a web address."""
    try:
        url = URL(value.strip())
    except ValueError:
        return None
    if url.scheme not in ("http", "https") or not url.host:
        return None
    return str(url.origin())


class BlueWatchFeedConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for BlueWatch's address and an ear token."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up, or change the address or token of, the feed."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if (url := clean_url(user_input[CONF_URL])) is None:
                errors[CONF_URL] = "invalid_url"
            else:
                data = {CONF_URL: url, CONF_TOKEN: user_input[CONF_TOKEN].strip()}
                try:
                    await async_hello(
                        async_get_clientsession(self.hass), url, data[CONF_TOKEN]
                    )
                except FeedAuthError:
                    errors[CONF_TOKEN] = "invalid_auth"
                except FeedError:
                    errors["base"] = "cannot_connect"
                else:
                    if self.source == SOURCE_RECONFIGURE:
                        return self.async_update_reload_and_abort(
                            self._get_reconfigure_entry(), data=data
                        )
                    return self.async_create_entry(title="BlueWatch", data=data)

        suggested = user_input or {}
        if not suggested and self.source == SOURCE_RECONFIGURE:
            suggested = {CONF_URL: self._get_reconfigure_entry().data[CONF_URL]}
        suggested = {CONF_URL: suggested.get(CONF_URL, "")}  # never echo the token
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, suggested),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the address or token."""
        return await self.async_step_user(user_input)
