import io
import re

from auto_quote.utils.untrusted import MAX_IMAGE_PIXELS


# What the reader program needs for pictures (see worker.py). Kept free of other imports, as the program starts anew for each file.
# Only the decoders for these are used, whatever the file really holds.
PICTURE_FORMATS = ("PNG", "JPEG", "GIF", "BMP", "WEBP")
# The commands of a PDF page that draw a line, an area, a shading or text.
DRAWING = re.compile(rb"(?:^|[\s\])>])(?:S|s|f\*?|F|B\*?|b\*?|sh|Tj|TJ|'|\")(?=\s|$)")
MAX_FORM_DEPTH = 5
WRITING = re.compile(rb"(?:^|[\s\])>])(?:Tj|TJ|'|\")(?=\s|$)")
# The page Illustrator puts into a file that was saved without its PDF part («This is an Adobe Illustrator File that was saved …»).
ILLUSTRATOR_NOTICE = ("Adobe", "Illustrator")


# Pillow opens the double pictures of some phones (MPO) as JPEG; «MPO» in the list above made it refuse every GIF, BMP and WebP.
def open_picture(data: bytes):
    from PIL import Image, WebPImagePlugin  # noqa: F401

    image = Image.open(io.BytesIO(data), formats=PICTURE_FORMATS)
    if image.width * image.height > MAX_IMAGE_PIXELS:
        raise ValueError(f"{image.width} x {image.height} pixels")
    return image


# Only the head of the file is read, not the picture itself.
def picture_size(data: bytes) -> tuple[int, int]:
    return open_picture(data).size


# What tells whether a PDF can be printed as a logo: the size of its largest picture when the first page holds nothing but pictures (None
# when it draws lines, areas or text itself), and whether it still has fonts, which should have been converted to outlines.
def pdf_logo(data: bytes) -> tuple[tuple[int, int] | None, bool]:
    from pypdf import PdfReader

    pages = PdfReader(io.BytesIO(data)).pages
    if not pages:
        return None, False
    contents = pages[0].get_contents()
    content = contents.get_data() if contents is not None else b""
    sizes = _only_pictures(content, pages[0].get("/Resources"), MAX_FORM_DEPTH)
    # Reading the text takes long for large drawings, so only a page that writes any is read.
    text = pages[0].extract_text().strip() if _writes(content, pages[0].get("/Resources"), MAX_FORM_DEPTH) else ""
    live_fonts = bool(text) and not all(word in text for word in ILLUSTRATOR_NOTICE)
    return max(sizes, key=max) if sizes else None, live_fonts


# Whether the page or one of its forms writes with a font.
def _writes(content: bytes, resources, depth: int) -> bool:
    if resources is None or depth == 0:
        return False
    resources = resources.get_object()
    if resources.get("/Font") and WRITING.search(content):
        return True
    objects = resources.get("/XObject")
    forms = [item.get_object() for item in (objects.get_object() if objects is not None else {}).values()]
    return any(_writes(form.get_data(), form.get("/Resources"), depth - 1) for form in forms if form.get("/Subtype") == "/Form")


# The sizes of all pictures the page or one of its forms shows; None as soon as something else is drawn.
def _only_pictures(content: bytes, resources, depth: int) -> list[tuple[int, int]] | None:
    if DRAWING.search(content) or depth == 0:
        return None
    sizes = []
    objects = resources.get_object().get("/XObject") if resources is not None else None
    for item in (objects.get_object() if objects is not None else {}).values():
        item = item.get_object()
        if item.get("/Subtype") == "/Image":
            sizes.append((int(item["/Width"]), int(item["/Height"])))
        elif item.get("/Subtype") == "/Form":
            inner = _only_pictures(item.get_data(), item.get("/Resources"), depth - 1)
            if inner is None:
                return None
            sizes += inner
    return sizes
