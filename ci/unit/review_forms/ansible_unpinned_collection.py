"""Forms of ANSIBLE_UNPINNED_COLLECTION (script_standard_checks.py): data only. Form(rule_id, "axis: variant",
FLAGGED or NOT_FLAGGED, file text, path); the line of the finding ends with "# <-"."""
from collections import namedtuple

Form = namedtuple("Form", "rule_id axis kind code path", defaults=("playbooks/site.yml",))
FLAGGED, NOT_FLAGGED = "FLAGGED", "NOT_FLAGGED"
FILE = "requirements.yml"

FORMS = [
    Form("ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version", "naming: name: key", FLAGGED, """collections:
  - name: community.general  # <-
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version", "naming: bare a.b item", FLAGGED, """collections:
  - community.kubernetes  # <-
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version", "arguments: source of a Galaxy server", FLAGGED, """collections:
  - name: community.docker  # <-
    source: https://galaxy.ansible.com
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version", "binding: next to roles", FLAGGED, """roles:
  - name: geerlingguy.docker
collections:
  - name: ansible.posix  # <-
""", "collections/requirements.yml"),
    Form("ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version", "strings: quoted name", FLAGGED, """collections:
  - name: 'community.crypto'  # <-
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version", "arguments: exact version", NOT_FLAGGED, """collections:
  - name: community.general
    version: 8.5.0
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version", "arguments: a local folder", NOT_FLAGGED, """collections:
  - name: ./my_collection
    type: dir
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version", "wrapping: local docker-compose dev stack", FLAGGED, """collections:
  - community.docker  # <-
""", "tools/docker-compose/ansible/requirements.yml"),
    Form("ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version", "wrapping: molecule requirements", NOT_FLAGGED, """collections:
  - community.docker
""", "molecule/default/requirements.yml"),
    Form("ANSIBLE_UNPINNED_COLLECTION/git-no-version", "naming: type git", FLAGGED, """collections:
  - name: https://github.com/ansible-collections/community.general  # <-
    type: git
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/git-no-version", "strings: git+ URL", FLAGGED, """collections:
  - name: git+https://github.com/ansible-collections/ansible.posix.git  # <-
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/git-no-version", "naming: git@ URL with .git", FLAGGED, """collections:
  - source: git@github.com:org/collection.git  # <-
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/git-no-version", "arguments: git with a tag", NOT_FLAGGED, """collections:
  - name: https://github.com/ansible-collections/community.general
    type: git
    version: 8.5.0
""", FILE),
    Form("ANSIBLE_UNPINNED_COLLECTION/git-no-version", "arguments: tarball url", NOT_FLAGGED, """collections:
  - name: https://example.org/collection-1.0.0.tar.gz
    type: url
""", FILE),
]

AXES = {
    "ANSIBLE_UNPINNED_COLLECTION/galaxy-no-version": {"receiver": "n/a: requirements.yml has one receiver, ansible-galaxy",
             "iteration": "n/a: a requirements list item is the unit, there is no loop",
             "async": "n/a: a data file", "py2": "n/a: YAML, no Python version", "js": "n/a: YAML, no JavaScript"},
    "ANSIBLE_UNPINNED_COLLECTION/git-no-version": {"receiver": "n/a: requirements.yml has one receiver, ansible-galaxy",
          "iteration": "n/a: a requirements list item is the unit, there is no loop",
          "binding": "n/a: the git source is written in the item itself",
          "wrapping": "n/a: the same path rules as galaxy-no-version (tests, molecule, local stacks)",
          "async": "n/a: a data file", "py2": "n/a: YAML, no Python version", "js": "n/a: YAML, no JavaScript"},
}
