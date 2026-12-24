"""Reading a picture a person chose (apps/core/pictures.py, ADR-0022; STOCK-17)."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import ExifTags, Image, ImageCms, ImageFile

from apps.core import pictures
from apps.core.pictures import NOT_A_PICTURE, PictureFormField, read_picture
from apps.core.tests.photos import BLUE, YELLOW, file_of, is_near, photo_file, two_colours


def refusal_of(file):
    with pytest.raises(ValidationError) as refused:
        read_picture(file)
    return refused.value.messages[0]


def turned_file(orientation, kind="JPEG"):
    details = Image.Exif()
    details[ExifTags.Base.Orientation] = orientation
    return file_of(two_colours(), kind, exif=details)


@pytest.mark.parametrize("kind", ["JPEG", "PNG"])
def test_stock_17_a_jpeg_and_a_png_are_read_whatever_their_name_says(kind):
    picture = read_picture(file_of(two_colours(), kind, name="photo.exe"))

    assert (picture.size, picture.mode) == ((400, 300), "RGB")
    assert is_near(picture.getpixel((200, 10)), BLUE)
    assert is_near(picture.getpixel((200, 290)), YELLOW)


def test_stock_17_a_photo_with_more_pictures_behind_it_gives_its_first():
    # Many an iPhone's JPEG is one of these.
    more = Image.new("RGB", (50, 50), "red")
    file = file_of(two_colours(), "MPO", save_all=True, append_images=[more])

    assert read_picture(file).size == (400, 300)


@pytest.mark.parametrize("kind", ["JPEG", "PNG"])
def test_stock_17_a_photo_is_turned_the_right_way_up(kind):
    # 6: the camera was held upright, so the top of the scene is at the right of the file.
    picture = read_picture(turned_file(6, kind))

    assert picture.size == (300, 400)
    assert is_near(picture.getpixel((290, 200)), BLUE)
    assert is_near(picture.getpixel((10, 200)), YELLOW)


@pytest.mark.parametrize(
    ("way", "corners"),
    [
        (1, "RG BW"),  # As it is
        (2, "GR WB"),  # Seen in a mirror
        (3, "WB GR"),  # Upside down
        (4, "BW RG"),  # Upside down, in a mirror
        (5, "RB GW"),  # On its side, in a mirror
        (6, "BR WG"),  # A quarter to the right
        (7, "WG BR"),  # On its other side, in a mirror
        (8, "GW RB"),  # A quarter to the left
        (99, "RG BW"),  # No such way
    ],
)
def test_stock_17_every_way_to_turn_a_photo_puts_each_corner_in_its_place(way, corners):
    # Red and green on top, blue and white under them. `corners` says where each one ends.
    colours = {"R": (220, 30, 30), "G": (30, 160, 30), "B": BLUE, "W": (255, 255, 255)}
    scene = Image.new("RGB", (400, 300))
    for letter, place in zip("RGBW", [(0, 0), (200, 0), (0, 150), (200, 150)], strict=True):
        scene.paste(colours[letter], (*place, place[0] + 200, place[1] + 150))
    details = Image.Exif()
    details[ExifTags.Base.Orientation] = way

    picture = read_picture(file_of(scene, exif=details))

    assert picture.size == ((300, 400) if way in (5, 6, 7, 8) else (400, 300))
    right, bottom = picture.width - 20, picture.height - 20
    places = [(20, 20), (right, 20), (20, bottom), (right, bottom)]
    for letter, place in zip(corners.replace(" ", ""), places, strict=True):
        assert is_near(picture.getpixel(place), colours[letter]), (letter, place)


def test_a_photo_with_broken_details_is_still_read():
    file = file_of(two_colours(), exif=b"Exif\x00\x00MM\x00*\x00\x00\x00\x08\x00\x09broken")

    with pytest.warns(UserWarning, match="EXIF"):
        assert read_picture(file).size == (400, 300)


def test_a_photo_in_other_colours_is_turned_into_the_colours_of_a_screen():
    # A profile that is far from a screen's: its red and its blue have changed their names.
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    swapped = srgb.replace(b"rXYZ", b"?", 1).replace(b"bXYZ", b"rXYZ", 1).replace(b"?", b"bXYZ", 1)
    assert len(swapped) == len(srgb)

    picture = read_picture(file_of(two_colours(), icc_profile=swapped))

    red, green, blue = BLUE
    assert is_near(picture.getpixel((200, 10)), (blue, green, red))


def test_a_photo_keeps_its_colours_when_its_profile_changes_or_says_nothing():
    # A screen's own profile; one of a kind no photo has; and one that nobody can read.
    srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    lab = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB")).tobytes()

    for profile in (srgb, lab, b"no profile"):
        picture = read_picture(file_of(two_colours(), icc_profile=profile))
        assert is_near(picture.getpixel((200, 10)), BLUE)
    assert read_picture(file_of(two_colours().convert("CMYK"))).mode == "RGB"


def test_a_grey_png_of_16_bits_keeps_its_greys():
    grey = Image.new("I;16", (40, 30), 128 * 256)
    grey.paste(0, (0, 0, 20, 30))

    picture = read_picture(file_of(grey, "PNG"))
    with_a_clear_grey = read_picture(file_of(grey, "PNG", transparency=0))

    assert picture.getpixel((5, 5)) == (0, 0, 0)
    assert picture.getpixel((30, 5)) == (128, 128, 128)
    assert with_a_clear_grey.getpixel((5, 5))[3] == 0
    assert with_a_clear_grey.getpixel((30, 5)) == (128, 128, 128, 255)


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P"])
def test_a_png_keeps_its_clear_parts_for_the_caller(mode):
    clear = Image.new("RGBA", (40, 30), (0, 0, 0, 0)).convert(mode)
    details = {"transparency": 0} if mode == "P" else {}

    picture = read_picture(file_of(clear, "PNG", **details))

    assert picture.mode == "RGBA"
    assert picture.getpixel((5, 5))[3] == 0


@pytest.mark.parametrize(
    "file",
    [
        SimpleUploadedFile("photo.jpg", b"This is no photo."),
        SimpleUploadedFile("photo.svg", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"),
        # Pictures, but of kinds that only a reader we never open can read.
        file_of(two_colours(), "GIF"),
        file_of(two_colours(), "TIFF"),
        file_of(two_colours(), "BMP"),
    ],
    ids=["text", "svg", "gif", "tiff", "bmp"],
)
def test_stock_17_a_file_that_is_no_jpeg_or_png_is_refused(file):
    assert refusal_of(file) == NOT_A_PICTURE


@pytest.mark.parametrize("kind", ["JPEG", "PNG"])
def test_stock_17_a_cut_photo_is_refused(monkeypatch, kind):
    # The tool that makes the PDFs turns this on, and Pillow would then fill the rest with grey.
    monkeypatch.setattr(ImageFile, "LOAD_TRUNCATED_IMAGES", True)
    noise = Image.effect_noise((400, 300), 90).convert("RGB")
    whole = file_of(noise, kind).read()

    assert refusal_of(SimpleUploadedFile("photo.jpg", whole[: len(whole) // 2])) == NOT_A_PICTURE


def test_stock_17_a_png_without_its_list_of_colours_is_refused():
    whole = file_of(two_colours().quantize(), "PNG").read()
    start = whole.index(b"PLTE") - 4
    # The length of its colours, the name of the part, and its check at the end.
    end = start + 12 + int.from_bytes(whole[start : start + 4])

    file = SimpleUploadedFile("photo.png", whole[:start] + whole[end:])

    assert refusal_of(file) == NOT_A_PICTURE


def test_stock_17_a_file_that_is_too_big_is_refused_before_it_is_read(monkeypatch):
    monkeypatch.setattr(pictures, "MAX_FILE_BYTES", 100)

    assert refusal_of(photo_file()) == "This photo is over 10 MB. Choose a smaller copy of it."


def test_stock_17_a_small_file_with_too_many_pixels_is_refused_before_it_is_unpacked(monkeypatch):
    def unpack(self):
        raise AssertionError("It was unpacked.")

    file = file_of(Image.new("1", (4001, 4000)), "PNG")
    assert file.size < 20_000
    monkeypatch.setattr(ImageFile.ImageFile, "load", unpack)

    said = refusal_of(file)

    assert said == "This photo is over 16 million pixels. Choose a smaller copy of it."


@pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "LA", "P", "1", "CMYK"])
def test_a_big_picture_is_made_small_before_anything_else(monkeypatch, mode):
    # Each later step makes a copy, and a copy of 16 million pixels takes 64 MB.
    sizes = []
    turn, colour = pictures._the_right_way_up, pictures._in_srgb
    for name, step in (("_the_right_way_up", turn), ("_in_srgb", colour)):
        monkeypatch.setattr(
            pictures, name, lambda picture, step=step: sizes.append(picture.size) or step(picture)
        )
    kind = "JPEG" if mode == "CMYK" else "PNG"

    picture = read_picture(file_of(two_colours(3200, 2000).convert(mode), kind))

    assert sizes == [(1600, 1000)] * 2
    assert picture.size == (1600, 1000)
    if mode in ("RGB", "RGBA", "P"):
        assert is_near(picture.getpixel((800, 10))[:3], BLUE)
        assert is_near(picture.getpixel((800, 990))[:3], YELLOW)


def test_a_big_picture_that_is_made_small_is_still_turned_and_keeps_its_clear_parts():
    details = Image.Exif()
    details[ExifTags.Base.Orientation] = 6
    turned = read_picture(file_of(two_colours(3200, 2000), exif=details))
    # Its blue means clear.
    clear = read_picture(file_of(two_colours(3200, 2000), "PNG", transparency=BLUE))

    assert turned.size == (1000, 1600)
    assert is_near(turned.getpixel((990, 800)), BLUE)
    assert (clear.getpixel((800, 10))[3], clear.getpixel((800, 990))[3]) == (0, 255)


def test_two_pictures_are_read_one_after_the_other(monkeypatch):
    now, most = [], []

    def slowly(picture):
        now.append(1)
        most.append(len(now))
        time.sleep(0.05)
        now.pop()
        return picture

    monkeypatch.setattr(pictures, "_in_8_bits", slowly)
    files = [photo_file() for _ in range(3)]

    with ThreadPoolExecutor(3) as threads:
        read = list(threads.map(read_picture, files))

    assert [picture.size for picture in read] == [(400, 300)] * 3
    assert most == [1, 1, 1]


def test_a_refused_picture_never_blocks_the_next_one():
    refusal_of(SimpleUploadedFile("photo.jpg", b"This is no photo."))

    assert read_picture(photo_file()).size == (400, 300)


def test_the_box_gives_the_picture_or_nothing():
    box = PictureFormField(required=False)

    assert box.clean(None) is None
    assert box.clean(photo_file()).size == (400, 300)
    with pytest.raises(ValidationError, match="not a photo we can open"):
        box.clean(SimpleUploadedFile("photo.jpg", b""))


def test_a_box_for_another_picture_says_its_own_words(monkeypatch):
    words = {"invalid": "No logo.", "too_big": "Too big.", "too_many_pixels": "Too many pixels."}
    box = PictureFormField(error_messages=words)

    def said():
        with pytest.raises(ValidationError) as refused:
            box.clean(photo_file())
        return refused.value.messages

    with pytest.raises(ValidationError, match="No logo"):
        box.clean(SimpleUploadedFile("logo.png", b"no picture"))
    monkeypatch.setattr("apps.core.pictures.MAX_PIXELS", 100)
    assert said() == ["Too many pixels."]
    monkeypatch.setattr("apps.core.pictures.MAX_FILE_BYTES", 10)
    assert said() == ["Too big."]
