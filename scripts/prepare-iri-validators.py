"""Defer unused grammar construction in the pinned rfc3987-syntax image dependency."""

import base64
import csv
import hashlib
from importlib import import_module
from importlib.metadata import distribution
from pathlib import Path

dist = distribution("rfc3987-syntax")
module = "rfc3987_syntax/syntax_helpers.py"
path = Path(dist.locate_file(module))
original = path.read_bytes()
# Revisit the optimization when upgrading. Stock 1.1.0 builds every individual
# rule parser on import. jsonschema only uses the separate, multi-rule parser.
if hashlib.sha256(original).hexdigest() != (
    "775d776cfc5aa23f93147cca7a7a0c362452e4d85537c2453aaab5478557ce29"
):
    raise RuntimeError("Review rfc3987-syntax parser initialization for this version")

helper = """
def _lazy_syntax_validator(rule_name):
    from functools import cache

    @cache
    def validator():
        return make_syntax_validator(rule_name)

    def syntax_validator(text):
        return validator()(text)

    return syntax_validator


"""
source = original.decode()
offset = source.index("is_valid_syntax_iri = make_syntax_validator(")
assignments = source[offset:].replace(
    "= make_syntax_validator(", "= _lazy_syntax_validator("
)
updated = (source[:offset] + helper + assignments).encode()
path.write_bytes(updated)

# Keep the installed wheel's RECORD accurate for image integrity checks.
record_entry = next(item for item in dist.files or [] if item.name == "RECORD")
record = Path(dist.locate_file(record_entry))
with record.open(newline="") as stream:
    rows = list(csv.reader(stream))
digest = base64.urlsafe_b64encode(hashlib.sha256(updated).digest()).rstrip(b"=").decode()
for row in rows:
    if row[0] == module:
        row[1:] = ["sha256=" + digest, str(len(updated))]
        break
else:
    raise RuntimeError(f"Missing wheel RECORD entry for {module}")
with record.open("w", newline="") as stream:
    csv.writer(stream).writerows(rows)

# Exercise both APIs in the prepared image, including lazy first use.
iri = import_module("rfc3987_syntax")
for rule, valid in (("iri", "https://例.test/文"), ("iri_reference", "../文")):
    standalone = getattr(iri, "is_valid_syntax_" + rule)
    for value, expected in ((valid, True), ("bad space", False)):
        if standalone(value) != expected or iri.is_valid_syntax(rule, value) != expected:
            raise RuntimeError(f"Prepared {rule} validator failed its format check")
