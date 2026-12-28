"""What never gets into the memory.

Claude reads search results, and Claude runs in the cloud. So anything secret has to be
stopped here, before it is stored, not hidden later.
"""
import re
from fnmatch import fnmatch

# whole files
FILES = ["*api-key*", "*apikey*", "*api_key*", ".env", ".env.*", "*.env", "settings.txt", "address-book.txt", "*secret*", "*credential*", "*password*",
         "*.pem", "*.key", "*.pfx", "*.p12", "id_rsa*", "id_ed25519*", "*token*.txt", "*token*.json", "*cookies*"]
SAFE = ["*.example", "*.example.*", "*example*"]
CODE = (".py", ".js", ".ts", ".md", ".c", ".cpp", ".h", ".html", ".css")          # tokenizer.py is code, not a secret

# things inside otherwise normal files
INSIDE = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S),
    re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AIza[\w-]{30,}|AKIA[0-9A-Z]{16}"
               r"|hf_[A-Za-z0-9]{20,}|xox[abprs]-[\w-]{10,}|ya29\.[\w-]{20,}|eyJ[\w-]{15,}\.[\w-]{10,}\.[\w-]{10,})"),
    re.compile(r"(?i)(?<=://)[^\s/:@]+:[^\s/@]+(?=@)"),                       # https://name:password@site
]
# password = "...", API_KEY: ...    keeps the name, drops the value
NAMED = re.compile(r"""(?ix)\b([\w-]*(?:passw(?:or)?d|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|private[_-]?key)[\w-]*["']?\s*[:=]\s*)
                       (["']?)([^\s"',;(){}\[\]]{8,})\2""")
LOOKS_REAL = re.compile(r"(?=.*\d)(?=.*[A-Za-z])[\w+/=.~!@#$%^&*-]{12,}$")


def skip_file(name: str) -> bool:
    n = name.lower()
    if any(fnmatch(n, p) for p in SAFE) or (n.endswith(CODE) and not n.startswith((".env", "id_"))):
        return False
    return any(fnmatch(n, p) for p in FILES)


def clean(text: str) -> str:
    for p in INSIDE:
        text = p.sub("[hidden]", text)
    return NAMED.sub(lambda m: m[1] + m[2] + ("[hidden]" if LOOKS_REAL.match(m[3]) else m[3]) + m[2], text)
