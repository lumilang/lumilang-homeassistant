"""What a panel is sent for a picture nobody connected."""

from custom_components.lumilang.store_ports import missing_inputs, unmapped_state

IMAGE = {"type": "image", "src": "{cam}", "hidden": "{!cam}"}


def _document(root):
    return {"lumi": "1.0", "root": root}


# @req HA-145
def test_a_picture_without_a_camera_is_empty_text_and_other_keys_are_missing():
    doc = _document({"type": "col", "children": [IMAGE, {"type": "text", "text": "{temp}"}]})
    assert missing_inputs(doc, {"cam", "temp"}, {}) == {"cam": "", "cam_since": "", "temp": None}


# @req HA-145
def test_a_connected_camera_is_left_to_its_feed():
    side = {"connect": {"inputs": ["cam"]}, "bindings": {"cam": {"entity_id": "camera.door"}}}
    assert unmapped_state(side, _document(IMAGE)) == {}


# @req HA-145
def test_a_reason_that_follows_an_entity_or_is_the_screens_own_is_not_sent():
    assert missing_inputs(_document(IMAGE), {"cam"}, {"cam_since": {"entity_id": "sensor.why"}}) == {"cam": ""}
    flips = {"type": "button", "text": "x", "on": {"tap": {"set": {"cam_since": "{1 - cam_since}"}}}}
    assert missing_inputs(_document({"type": "col", "children": [IMAGE, flips]}), {"cam"}, {}) == {"cam": ""}
