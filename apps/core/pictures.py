"""Reading a picture a person chose, like an item's photo (ADR-0022).

Pillow reads the file itself, and only as a JPEG or a PNG, so a file is never judged by its name and
no other reader ever sees it. Nobody keeps the file: the caller makes new pictures from what is read
here.
"""

import io
from threading import Lock

from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from PIL import ExifTags, Image, ImageCms, ImageFile

#: The largest file a person may choose. A phone photo is 3 to 8 MB before the phone makes it
#: smaller.
MAX_FILE_BYTES = 10 * 1024 * 1024

#: The most pixels a file may hold. They are counted from its first bytes, before anything is
#: unpacked, so a small file that unpacks into a huge picture never fills the server's memory:
#: 4,000 by 4,000 unpack into 64 MB, and each step of the work on them needs as much again.
MAX_PIXELS = 16_000_000

#: The longest side a picture keeps, as on the phone (static/js/photo.js). It is made that small
#: before anything else, so the steps after it need little memory. Every copy that is saved is
#: smaller still.
LONGEST_SIDE = 1600

#: Two big pictures at one moment could fill a small server. So each process reads one at a time:
#: the second waits a moment.
ONE_AT_A_TIME = Lock()

#: The two readers a file may reach. A JPEG with more pictures behind its first, like many an
#: iPhone's, is one too: only the first is read.
READERS = ["JPEG", "PNG"]

#: The colours every screen takes a picture to be in.
SRGB = ImageCms.createProfile("sRGB")

#: How to turn a picture, by the number in its note.
TURNS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}

NOT_A_PICTURE = _("This file is not a photo we can open. Choose a JPEG or PNG photo.")


class PictureFormField(forms.FileField):
    """A box for a picture. It gives the picture itself, or None for an empty box. Its words speak
    of a photo: a box for another picture says its own in error_messages, for "too_big" and
    "too_many_pixels" too."""

    widget = forms.FileInput
    default_error_messages = dict.fromkeys(["invalid", "missing", "empty"], NOT_A_PICTURE)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.widget.attrs["accept"] = "image/*"

    def to_python(self, data):
        file = super().to_python(data)
        if not file:
            return None
        try:
            return read_picture(file)
        except ValidationError as refused:
            refused.message = self.error_messages.get(refused.code, refused.message)
            raise


def read_picture(file):
    """The picture in this file: the right way up, in sRGB, as RGB, or RGBA when it has clear parts,
    and at most LONGEST_SIDE long. A file that is not a whole picture, or is too big, raises
    ValidationError in words that say what to choose instead."""
    if file.size > MAX_FILE_BYTES:
        raise ValidationError(
            _("This photo is over 10 MB. Choose a smaller copy of it."), code="too_big"
        )
    # A cut file is refused. The PDF tool of ADR-0023 turns this on for the whole process, so it is
    # turned off again before each read.
    ImageFile.LOAD_TRUNCATED_IMAGES = False
    file.seek(0)
    try:
        with ONE_AT_A_TIME, Image.open(file, formats=READERS) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ValidationError(
                    _("This photo is over 16 million pixels. Choose a smaller copy of it."),
                    code="too_many_pixels",
                )
            image.load()
            return _in_srgb(_the_right_way_up(_made_small(_in_8_bits(image))))
    except (
        OSError,
        SyntaxError,
        ValueError,
        EOFError,
        # A PNG that should have a list of its colours, and has none.
        AssertionError,
        Image.DecompressionBombError,
    ):
        # Not a JPEG or a PNG, or a broken one: Pillow says so in one of these.
        raise ValidationError(NOT_A_PICTURE, code="invalid") from None


def _made_small(picture):
    """The same picture, at most LONGEST_SIDE long."""
    if max(picture.size) > LONGEST_SIDE:
        if picture.mode in ("1", "P") or "transparency" in picture.info:
            # Its pixels are numbers of colours, or one of its colours means clear. Nobody can mix
            # those.
            picture = picture.convert("RGBA" if picture.has_transparency_data else "RGB")
        picture.thumbnail((LONGEST_SIDE, LONGEST_SIDE), Image.Resampling.LANCZOS)
    return picture


def _the_right_way_up(picture):
    """A phone keeps a photo as its camera saw it, with a note that says how to turn it. Pillow's
    own exif_transpose() also writes the file's other details again, and fails on broken ones."""
    turn = TURNS.get(picture.getexif().get(ExifTags.Base.Orientation))
    return picture if turn is None else picture.transpose(turn)


def _in_8_bits(picture):
    """A grey PNG may keep 65,536 greys. Pillow would turn nearly all of them into white, so they
    are made into the 256 greys of every other file first, and its clear grey with them."""
    if picture.mode != "I;16":
        return picture
    grey = picture.point(lambda value: value / 256).convert("L")
    if "transparency" in picture.info:
        grey.info["transparency"] = picture.info["transparency"] // 256
    return grey


def _in_srgb(picture):
    """A file with a colour profile, like an iPhone's, is turned from it, so its colours stay as
    they were. One with none, or with one that cannot be read, is taken as sRGB already."""
    mode = "RGBA" if picture.has_transparency_data else "RGB"
    profile = picture.info.get("icc_profile")
    if profile:
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(profile))
            return ImageCms.profileToProfile(picture, source, SRGB, outputMode=mode)
        except ImageCms.PyCMSError, OSError, TypeError, ValueError:
            pass
    return picture.convert(mode)
