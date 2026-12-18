"""Check the ID before any plugin files are generated."""

import re
import sys

slug = {{ cookiecutter.app_id | jsonify }}
if not (2 <= len(slug) <= 40 and re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", slug)):
    sys.exit("Choose 2–40 lowercase letters, digits and single hyphens, starting with a letter.")
