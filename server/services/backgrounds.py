"""Photo backgrounds for the 3D interviewer: any .jpg / .png / .webp put in static/avatar3d/backgrounds/ shows up
in the Background list (mock page and link form) as "Photo: <file name>". The interviewer is drawn over the photo,
the way a video-call app puts you in front of a background picture."""
import re

from .. import config

DIR = config.ROOT / "static" / "avatar3d" / "backgrounds"
NAME = re.compile(r"^[\w.-]+\.(jpe?g|png|webp)$", re.I)     # (the value is "photo:<file>", checked the same way)


def photos():
    """[(value, label)] for each photo, sorted by name: ("photo:home_office.jpg", "Photo: home office")."""
    try:
        files = sorted(p.name for p in DIR.iterdir() if p.is_file() and NAME.match(p.name))
    except OSError:
        return []
    return [(f"photo:{f}", "Photo: " + re.sub(r"[_-]+", " ", f.rsplit(".", 1)[0]).strip()) for f in files]


def valid(value):
    return isinstance(value, str) and value.startswith("photo:") and bool(NAME.match(value[6:])) and (DIR / value[6:]).is_file()
