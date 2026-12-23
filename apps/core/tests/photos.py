"""Made-up photo files for the tests: two plain colours, so a turned or a changed photo shows."""

import io

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

BLUE, YELLOW = (20, 60, 200), (240, 200, 40)


def two_colours(width=400, height=300):
    """A picture that is blue on top and yellow under it."""
    picture = Image.new("RGB", (width, height), BLUE)
    picture.paste(YELLOW, (0, height // 2, width, height))
    return picture


def file_of(picture, kind="JPEG", name="photo.jpg", **details):
    """This picture as the file a person sends."""
    file = io.BytesIO()
    picture.save(file, kind, **details)
    return SimpleUploadedFile(name, file.getvalue())


def photo_file(width=400, height=300):
    return file_of(two_colours(width, height))


def picture_in(data):
    """The picture in these bytes."""
    return Image.open(io.BytesIO(data))


def is_near(colour, other):
    """Whether two colours look the same. A JPEG changes each one a little."""
    return all(abs(one - two) < 12 for one, two in zip(colour, other, strict=True))
