"""One shape for the page's websocket commands: admin only, what the function returns is the answer, and a refusal it
raises is told by the function named beside it."""

from __future__ import annotations

from collections.abc import Callable
import functools
import inspect
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
import voluptuous as vol

from .messages import send_translated

type Teller = Callable[[websocket_api.ActiveConnection, int, Any], None]  # says an error over the connection


def command(
    name: str, fields: dict[Any, Any] | None = None, refused: type[Exception] | tuple[Any, ...] = (), by: Any = None
) -> Callable[[Callable[[HomeAssistant, dict[str, Any]], Any]], Callable[..., None]]:
    """`f(hass, msg)`, sync or async, as the command `name`; `by` tells the errors `refused`."""

    def made(f: Callable[[HomeAssistant, dict[str, Any]], Any]) -> Callable[..., None]:
        if inspect.iscoroutinefunction(f):

            @websocket_api.async_response
            @functools.wraps(f)
            async def answer(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
                try:
                    result = await f(hass, msg)
                except refused as err:
                    by(connection, msg["id"], err)
                else:
                    connection.send_result(msg["id"], result)
        else:

            @callback
            @functools.wraps(f)
            def answer(hass: HomeAssistant, connection: Any, msg: dict[str, Any]) -> None:
                connection.send_result(msg["id"], f(hass, msg))

        schema = {vol.Required("type"): name, **(fields or {})}
        return websocket_api.websocket_command(schema)(websocket_api.require_admin(answer))

    return made


def coded(connection: websocket_api.ActiveConnection, msg_id: int, err: Any) -> None:
    """An error whose code is all the page needs: it has the words."""
    connection.send_error(msg_id, err.code, err.code)


def translated(code: str) -> Teller:
    """An error in Home Assistant's language, under this code."""
    return lambda connection, msg_id, err: send_translated(connection, msg_id, code, err)
