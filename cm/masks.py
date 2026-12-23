"""Build the ordered glyphs.bin records used by night.cpp."""

import struct
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont


JP = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
EN = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FIELDS = {"product", "maximum_yen", "fixed_yen", "parking_yen", "dates", "ja", "en"}
COPY = {
    "label", "headline", "cap", "condition", "fixed", "change", "net",
    "out", "summary", "detail", "status", "unknown", "tagline", "sign",
}


def _text(value, field):
    if (not isinstance(value, str) or not 1 <= len(value) <= 256
            or not value.strip() or not value.replace("　", " ").isprintable()):
        raise ValueError(f"{field} must be a single nonblank line of at most 256 characters")
    if field.endswith(".change"):
        if value.count("{fee}") != 1:
            raise ValueError(f"{field} must contain exactly one {{fee}}")
        value = value.replace("{fee}", "")
    if "{" in value or "}" in value:
        raise ValueError(f"{field} contains an unsupported placeholder")


def _array(value, field, count):
    if not isinstance(value, list) or len(value) != count:
        raise ValueError(f"{field} must be an array of {count} items")


def _validate(data, lang):
    if lang not in ("ja", "en"):
        raise ValueError("lang must be ja or en")
    if not isinstance(data, dict) or set(data) != FIELDS:
        raise ValueError(f"expected fields: {', '.join(sorted(FIELDS))}")
    _text(data["product"], "product")
    caps, fixed, fees = data["maximum_yen"], data["fixed_yen"], data["parking_yen"]
    _array(caps, "maximum_yen", 2)
    _array(fees, "parking_yen", 4)
    if any(type(x) is not int or not 0 < x <= 999_999_999 for x in [*caps, fixed]):
        raise ValueError("maximum_yen and fixed_yen require positive integers of up to 9 digits")
    if fixed > min(caps):
        raise ValueError("fixed_yen exceeds the pay ceiling")
    if (any(type(fees[i]) is not int for i in (0, 1, 3))
            or fees[0] != 0 or not 0 < fees[1] < fixed or fees[2] is not None or fees[3] != 0):
        raise ValueError("parking_yen must be [0, fee, null, 0] with 0 < fee < fixed_yen")
    _array(data["dates"], "dates", 4)
    for i, date in enumerate(data["dates"]):
        _text(date, f"dates[{i}]")
        try:
            parsed = datetime.strptime("2000/" + date, "%Y/%m/%d")
        except ValueError as exc:
            raise ValueError(f"dates[{i}] must be a valid MM/DD date") from exc
        if parsed.strftime("%m/%d") != date:
            raise ValueError(f"dates[{i}] must use MM/DD")
    for locale in ("ja", "en"):
        copy = data[locale]
        if not isinstance(copy, dict) or set(copy) != COPY:
            raise ValueError(f"{locale} requires fields: {', '.join(sorted(COPY))}")
        for key, value in copy.items():
            if key == "status":
                _array(value, f"{locale}.status", 4)
                for i, label in enumerate(value):
                    _text(label, f"{locale}.status[{i}]")
            else:
                _text(value, f"{locale}.{key}")


def masks(data, lang) -> dict[str, bytes]:
    """Return complete records in draw-asset order, including each <24sii header."""
    _validate(data, lang)
    s, fees = data[lang], data["parking_yen"]
    default_font = JP if lang == "ja" else EN
    result = {}

    def fmt(amount):
        return f"{amount:,}円" if lang == "ja" else f"¥{amount:,}"

    def glyph(key, text, size, max_width=620, font=default_font):
        for point in range(size, 8, -1):
            face = ImageFont.truetype(font, point)
            x, y, r, b = face.getbbox(text)
            if r - x <= max_width:
                break
        else:
            raise ValueError(f"{key} is too wide for {max_width} pixels")
        w, h = r - x + 6, b - y + 6
        image = Image.new("L", (w, h))
        ImageDraw.Draw(image).text((3 - x, 3 - y), text, font=face, fill=255)
        result[key] = struct.pack("<24sii", key.encode("ascii"), w, h) + image.tobytes()

    glyph("brand", data["product"], 28, 355, EN)
    glyph("label", s["label"], 23, 235)
    glyph("headline", s["headline"], 53)
    glyph("cap", s["cap"], 30)
    glyph("caps", " → ".join(map(fmt, data["maximum_yen"])), 52, 635)
    glyph("condition", s["condition"], 37, 635)
    glyph("fixed", s["fixed"], 49)
    glyph("gross", fmt(data["fixed_yen"]), 96, 612)
    glyph("change", s["change"].replace("{fee}", fmt(fees[1])), 42)
    glyph("net", s["net"], 50)
    glyph("takehome", fmt(data["fixed_yen"] - fees[1]), 96, 610)
    glyph("out", s["out"], 38, 635)
    glyph("summary", s["summary"], 54, 624)
    glyph("detail", s["detail"], 31, 630)
    glyph("tagline", s["tagline"], 37, 627)
    glyph("name", data["product"], 46, 615, EN)
    for i, fee in enumerate(fees):
        glyph(f"d{i}", data["dates"][i], 29, 118, EN)
        glyph(f"f{i}", s["unknown"] if fee is None else fmt(fee), 35, 175)
        glyph(f"s{i}", s["status"][i], 34, 235)
    glyph("P", "P", 176, 175, EN)
    glyph("sign", s["sign"], 25, 218)
    for i in range(2):
        glyph(f"fee{i}", str(fees[i]), 86, 186, EN)
    glyph("yen", "円" if lang == "ja" else "YEN", 42, 44)
    for i, text in enumerate(("珈琲", "薬局", "駅前", "ホテル", "酒場", "本屋", "食堂", "タクシー", "喫茶", "夜")):
        glyph(f"town{i}", text, 20, 88, JP)
    return result
