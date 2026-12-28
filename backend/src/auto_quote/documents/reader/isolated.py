import hashlib
import os
import subprocess
import sys
import threading
from collections import OrderedDict

from auto_quote.documents.reader.document_reader import DocumentReader, DocumentType


# A prepared PDF, Word or Excel file or picture can keep its reader busy for minutes or fill the memory. Such files are therefore read by a
# program of their own, which is ended after a while; the tool itself goes on in any case. It does not know the API key,
# takes no settings from the machine it runs on (-I), and gives up its rights before it opens the file (see sandbox.py).
READ_SECONDS = 60
MAX_REMEMBERED = 100
_START = "import sys; sys.path[:0] = sys.argv[2:]; from auto_quote.documents.reader.worker import main; main(sys.argv[1])"
_SECRETS = ("LLM_API_KEY", "OPENAI_API_KEY")

_remembered: OrderedDict[tuple[str, str], str] = OrderedDict()
_lock = threading.Lock()


class DocumentReadError(Exception):
    pass


class IsolatedDocumentReader(DocumentReader):
    def __init__(self, document_type: DocumentType):
        self.document_type = document_type

    def read_text(self, content: bytes) -> str:
        return read_isolated(self.document_type.value, content)


# The text of a file, by the kind of reader the worker knows; a file read before is not read again.
def read_isolated(kind: str, content: bytes) -> str:
    key = (kind, hashlib.sha256(content).hexdigest())
    with _lock:
        if key in _remembered:
            _remembered.move_to_end(key)
            return _remembered[key]
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-B", "-c", _START, kind, *(path for path in sys.path if path)],
            input=content,
            capture_output=True,
            timeout=READ_SECONDS,
            env={name: value for name, value in os.environ.items() if name not in _SECRETS},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as e:
        raise DocumentReadError(f"The file was not read within {READ_SECONDS} seconds") from e
    if result.returncode != 0:
        lines = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise DocumentReadError(lines[-1][:300] if lines else "The file cannot be read")
    text = result.stdout.decode("utf-8", errors="replace")
    with _lock:
        _remembered[key] = text
        while len(_remembered) > MAX_REMEMBERED:
            _remembered.popitem(last=False)
    return text
