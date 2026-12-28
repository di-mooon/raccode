"""The kinds of files the rules of files/api.py read, by their path. Nothing is imported here: the hook after each edit asks
for the kind of the file, and only a file of these kinds is worth loading the readers for."""
import re

SKIPPED_PATH = re.compile(
    r"(?:^|/)(?:node_modules|vendor|third[_-]?party|site-packages|fixtures?|testdata|test[_-]data|__snapshots__"
    r"|\.venv|venv|\.yarn|\.terraform)/", re.IGNORECASE)
DOCKERFILE = re.compile(r"(?:^|/)(?:(?:Docker|Container)file(?:[._-][^/]*)?|[^/]+\.(?:[Dd]ocker|[Cc]ontainer)file)\Z")
NOT_DOCKERFILE = re.compile(r"\.(?:dockerignore|containerignore|md|rst|txt|sh|py|js|ts|j2|jinja2?|tmpl|tpl|erb|ya?ml|json|html|mdx)\Z")
COMPOSE_FILE = re.compile(r"(?:^|/)(?:[\w.-]*[._-])?(?:docker-)?compose(?:[._-][^/]*)?\.ya?ml\Z")
WORKFLOW = re.compile(r"\A\.(?:github|gitea|forgejo)/workflows/[^/]+\.ya?ml\Z")
ACTION = re.compile(r"(?:^|/)action\.ya?ml\Z")
GITLAB_FILE = re.compile(r"(?:^|/)(?:\.gitlab-ci|[\w.-]*\.gitlab-ci)\.ya?ml\Z|\A\.gitlab/(?:ci/)?[\w./-]+\.ya?ml\Z")
PACKAGE_MANIFEST = re.compile(r"(?:^|/)package\.json\Z")
REQUIREMENTS = re.compile(r"(?:^|/)(?:[\w.-]*requirements[\w.-]*\.(?:txt|in)|requirements/[\w./-]+\.(?:txt|in))\Z")
PYPROJECT = re.compile(r"(?:^|/)pyproject\.toml\Z")
ENV_FILE = re.compile(r"(?:^|/)(?:[\w.-]*\.env(?:[._-][\w.-]*)?|env[._-](?:example|sample|template|dist)|\.?example\.env)\Z")
MAKEFILE = re.compile(r"(?:^|/)(?:GNUm|M|m)akefile\Z")
NGINX_FILE = re.compile(r"(?:^|/)(?:[\w.-]*nginx[\w.-]*\.conf(?:\.template)?|[\w./-]*nginx[\w./-]*/[\w.-]+\.conf(?:\.template)?)\Z")
CHART = re.compile(r"(?:^|/)Chart\.ya?ml\Z")
SHELL_FILE = re.compile(r"\.(?:sh|bash)\Z")
KINDS = {"dockerfile": DOCKERFILE, "compose": COMPOSE_FILE, "workflow": WORKFLOW, "action": ACTION, "gitlab": GITLAB_FILE,
         "package": PACKAGE_MANIFEST, "requirements": REQUIREMENTS, "pyproject": PYPROJECT, "env": ENV_FILE,
         "makefile": MAKEFILE, "nginx": NGINX_FILE, "chart": CHART, "shell": SHELL_FILE}


def is_configuration_file(file_path):
    """A Dockerfile, a compose file, CI, a manifest, .env, a Makefile, nginx: files no other check of the review reads."""
    return any(pattern.search(file_path) for kind, pattern in KINDS.items() if kind != "shell")
