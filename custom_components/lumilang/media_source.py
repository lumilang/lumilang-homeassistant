"""The picture of a drawn screen (HA-257) or a person's photo (HA-320), handed to the person's AI for one call.

A media source is how Home Assistant's AI Task takes an attachment. This one is not browsable, serves nothing over HTTP
and knows only the files `draft_look.Picture` made a moment ago, each under a random 24-byte id; the file is the
integration's, private to its user, and gone when the call ends.
"""  # @req HA-257 HA-320

from __future__ import annotations

from homeassistant.components.media_player import BrowseMedia, MediaClass
from homeassistant.components.media_source import MediaSource, MediaSourceItem, PlayMedia, Unresolvable
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .draft_look import looks

# `media_source/resolve_media` over the websocket passes this on to `async_process_play_media_url`, which raises for an
# empty url; the path, not the url, is what AI Task reads.
NO_URL = "/api/lumilang/none"


async def async_get_media_source(hass: HomeAssistant) -> LumiLangSource:
    return LumiLangSource(hass)


class LumiLangSource(MediaSource):
    name = "LumiLang"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        path = looks(self.hass).files.get(item.identifier)
        if path is None:
            raise Unresolvable("no such picture")
        return PlayMedia(NO_URL, f"image/{path.suffix[1:]}", path=path)

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMedia:
        return BrowseMedia(
            media_class=MediaClass.DIRECTORY,
            media_content_id=f"media-source://{DOMAIN}",
            media_content_type="",
            title="LumiLang",
            can_play=False,
            can_expand=False,
            children=[],
        )
