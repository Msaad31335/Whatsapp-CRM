"""Static proposal attachments. Parse the file before storing it in the CRM database."""

import io

from pypdf import PdfReader
from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject
from werkzeug.utils import secure_filename


MAX_PDF = 5 * 1024 * 1024
ACTIVE_KEYS = {
    "/JS",
    "/JavaScript",
    "/AA",
    "/OpenAction",
    "/EmbeddedFiles",
    "/EF",
    "/XFA",
    "/RichMediaContent",
    "/AcroForm",
    "/Collection",
    "/Launch",
    "/SubmitForm",
}
ACTIVE_TYPES = {
    "/JavaScript",
    "/Launch",
    "/SubmitForm",
    "/ImportData",
    "/GoToR",
    "/GoToE",
    "/Rendition",
    "/Sound",
    "/Movie",
    "/RichMedia",
    "/FileAttachment",
    "/URI",
    "/EmbeddedFile",
    "/Action",
}


def read_pdf(upload):
    filename = secure_filename(upload.filename or "")
    if not filename.lower().endswith(".pdf"):
        raise ValueError("Choose a PDF document.")
    contents = upload.stream.read(MAX_PDF + 1)
    if len(contents) > MAX_PDF:
        raise ValueError("PDF documents must be 5 MiB or smaller.")
    if not contents.startswith(b"%PDF-") or not contents.rstrip().endswith(b"%%EOF"):
        raise ValueError("The document is not a complete PDF.")
    try:
        reader = PdfReader(io.BytesIO(contents), strict=True)
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 500:
            raise ValueError()
        stack, visited, inspected = [reader.trailer], set(), 0
        while stack:
            obj = stack.pop()
            inspected += 1
            if inspected > 100000:
                raise ValueError()
            if isinstance(obj, IndirectObject):
                reference = (obj.idnum, obj.generation)
                if reference in visited:
                    continue
                visited.add(reference)
                stack.append(obj.get_object())
            elif isinstance(obj, DictionaryObject):
                if ACTIVE_KEYS.intersection(obj.keys()) or any(
                    str(obj.get(key)) in ACTIVE_TYPES for key in ("/Type", "/S", "/Subtype")
                ):
                    raise ValueError()
                stack.extend(obj.values())
            elif isinstance(obj, ArrayObject):
                stack.extend(obj)
    except Exception as exc:
        raise ValueError(
            "Upload a readable static PDF of up to 500 pages without encryption, forms, actions or embedded files."
        ) from exc
    return filename[:180], contents
