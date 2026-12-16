"""Static checks on the CI workflow for permissions that jobs need."""

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "lab.yml"


def test_pages_job_has_permissions_for_checkout_and_configure_pages():
    text = WORKFLOW.read_text()
    pages_job = text.split("\n  pages:\n", 1)[1].split("\n  deploy:\n", 1)[0]
    match = re.search(r"^    permissions:\n((?:      \S.*\n)+)", pages_job, re.M)
    assert match is not None, "pages job must set job-level permissions"
    block = match.group(1)
    for permission in ("contents: read", "pages: write", "id-token: write"):
        assert permission in block
