from base64 import b64encode
from functools import cache
from pathlib import Path

ASSETS = Path(__file__).with_name("assets")
APPLIANCE_ICONS = {
    "washing machine": "washing-machine",
    "refrigerator": "refrigerator",
    "microwave": "microwave",
    "dishwasher": "utensils",
    "water purifier": "droplets",
}
NAVIGATION_ICONS = ("phone-call", "calendar-clock", "shield-alert", "clipboard-list")


def icon(name):
    return f'<span class="dispatch-icon dispatch-icon-{name}" aria-hidden="true"></span>'


def appliance_icon(appliance):
    return icon(APPLIANCE_ICONS.get(appliance.casefold(), "wrench"))


@cache
def asset_styles():
    font_faces = []
    for file in sorted((ASSETS / "fonts").glob("*.woff2")):
        family, weight = file.stem.split("-latin-")
        encoded = b64encode(file.read_bytes()).decode("ascii")
        font_faces.append(
            f"@font-face {{font-family: '{family}'; font-style: normal; "
            f"font-weight: {weight.split('-')[0]}; font-display: swap; "
            f"src: url('data:font/woff2;base64,{encoded}') format('woff2');}}"
        )
    masks, icon_styles = [], []
    for file in sorted((ASSETS / "icons").glob("*.svg")):
        encoded = b64encode(file.read_bytes()).decode("ascii")
        masks.append(f'--dispatch-glyph-{file.stem}: url("data:image/svg+xml;base64,{encoded}");')
        icon_styles.append(f".dispatch-icon-{file.stem} {{ --dispatch-icon-mask: var(--dispatch-glyph-{file.stem}); }}")
    tab_styles = []
    for index, name in enumerate(NAVIGATION_ICONS, 1):
        tab_styles.append(
            f'[role="tablist"]:not([role="tabpanel"] [role="tablist"]) '
            f'> [role="tab"]:nth-child({index}) {{'
            f'--dispatch-icon-mask: var(--dispatch-glyph-{name});}}'
        )
    return "<style>" + "".join(font_faces + [":root {" + "".join(masks) + "}"] + icon_styles + tab_styles) + "</style>"
