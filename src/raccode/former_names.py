"""What a project may still have from the time of the former name of this package: it goes on working, nothing is said about it."""
FORMER_PLACES = (("review-checks.toml", ""), (".review-checks.toml", ""), ("pyproject.toml", "review-checks"))   # (file, table), as CONFIG_PLACES of project_config.py
FORMER_CODES = {"KB_RULE": "PROJECT_RULE", "KB_RULE/knowledge-base-check": "PROJECT_RULE/project-check", "KIT_ALLOW_COMMENT": "ALLOW_COMMENT"}


def present_code(code):
    return FORMER_CODES.get(code, code)
