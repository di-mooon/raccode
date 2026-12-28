"""Version ranges of Python and npm, and the end of support of runtimes and images, for the rules of files/api.py.
Python 3.10+, standard library only.

A version text is an interval: "20" is every 20.x.y. A range is a list of intervals. Two of them agree when they overlap."""
import datetime
import re

TOP = (10 ** 6,)
NUMBER = re.compile(r"\A[v=\s]*(\d+)(?:\.(\d+|[xX*]))?(?:\.(\d+|[xX*]))?(?:[-+.][\w.+-]*)?\Z")

# https://endoflife.date (public data): the day after which a release gets no fixes any more
END_OF_SUPPORT = {
    "python": {"2.7": "2020-01-01", "3.5": "2020-09-30", "3.6": "2021-12-23", "3.7": "2023-06-27", "3.8": "2024-10-07",
               "3.9": "2025-10-31", "3.10": "2026-10-01", "3.11": "2027-10-31", "3.12": "2028-10-31", "3.13": "2029-10-31",
               "3.14": "2030-10-31"},
    "node": {"8": "2019-12-31", "10": "2021-04-30", "12": "2022-04-30", "13": "2020-06-01", "14": "2023-04-30", "15": "2021-06-01",
             "16": "2023-09-11", "17": "2022-06-01", "18": "2025-04-30", "19": "2023-06-01", "20": "2026-04-30",
             "21": "2024-06-01", "22": "2027-04-30", "23": "2025-06-01", "24": "2028-04-30", "25": "2026-06-01"},
    "debian": {"8": "2020-06-30", "9": "2022-07-01", "10": "2024-06-30", "11": "2026-08-31", "12": "2028-06-30", "13": "2030-06-30"},
    "ubuntu": {"16.04": "2021-04-30", "18.04": "2023-05-31", "20.04": "2025-05-31", "22.04": "2027-06-01", "24.04": "2029-05-31",
               "22.10": "2023-07-20", "23.04": "2024-01-20", "23.10": "2024-07-12", "24.10": "2025-07-10", "25.04": "2026-01-15",
               "25.10": "2026-07-09"},
    "alpine": {"3.10": "2021-05-01", "3.11": "2021-11-01", "3.12": "2022-05-01", "3.13": "2022-11-01", "3.14": "2023-05-01",
               "3.15": "2023-11-01", "3.16": "2024-05-23", "3.17": "2024-11-22", "3.18": "2025-05-09", "3.19": "2025-11-01",
               "3.20": "2026-04-01", "3.21": "2026-11-01", "3.22": "2027-05-01", "3.23": "2027-11-01"},
    "postgres": {"9.4": "2020-02-13", "9.5": "2021-02-11", "9.6": "2021-11-11", "10": "2022-11-10", "11": "2023-11-09",
                 "12": "2024-11-21", "13": "2025-11-13", "14": "2026-11-12", "15": "2027-11-11", "16": "2028-11-09"},
    "mysql": {"5.6": "2021-02-05", "5.7": "2023-10-31", "8.0": "2026-04-30"},
    "mongo": {"4.0": "2022-04-30", "4.2": "2023-04-30", "4.4": "2024-02-29", "5.0": "2024-10-31", "6.0": "2025-07-31"},
    "redis": {"5": "2022-04-27", "5.0": "2022-04-27", "6.0": "2022-05-31", "7.0": "2024-07-29"},
    "elasticsearch": {"6": "2022-02-10", "7": "2026-01-15"},
    "ruby": {"2.6": "2022-03-31", "2.7": "2023-03-31", "3.0": "2024-04-23", "3.1": "2025-03-26", "3.2": "2026-04-01"},
    "php": {"7.2": "2020-11-30", "7.3": "2021-12-06", "7.4": "2022-11-28", "8.0": "2023-11-26", "8.1": "2025-12-31"},
    "centos": {"6": "2020-11-30", "7": "2024-06-30", "8": "2021-12-31"},
}
CODE_NAMES = {"stretch": ("debian", "9"), "buster": ("debian", "10"), "bullseye": ("debian", "11"), "bookworm": ("debian", "12"),
              "trixie": ("debian", "13"), "bionic": ("ubuntu", "18.04"), "focal": ("ubuntu", "20.04"), "jammy": ("ubuntu", "22.04"),
              "noble": ("ubuntu", "24.04")}


def interval(text):
    """The versions a text like 20, 3.12, 20.x or v18.3.0 names: (first, first after them); None for another text."""
    match = NUMBER.match(text.strip())
    if not match:
        return None
    numbers = [int(part) for part in match.groups() if part and part.isdigit()]
    return tuple(numbers), (*numbers[:-1], numbers[-1] + 1)


def overlap(one, other):
    return any(max(first, second) < min(first_end, second_end)
               for first, first_end in one for second, second_end in other)


def intersect(one, other):
    found = []
    for first, first_end in one:
        for second, second_end in other:
            if max(first, second) < min(first_end, second_end):
                found.append((max(first, second), min(first_end, second_end)))
    return found


def compared(operator, text):
    """The interval list of one comparison, None when it cannot be read."""
    if text.strip() in ("*", "x", "X", "", "latest"):
        return [((0,), TOP)]
    found = interval(text)
    if found is None:
        return None
    first, after = found
    if operator in ("", "=", "==", "==="):
        return [found]
    if operator == ">=":
        return [(first, TOP)]
    if operator == ">":
        return [(after, TOP)]
    if operator == "<":
        return [((0,), first)]
    if operator == "<=":
        return [((0,), after)]
    if operator == "!=":
        return [((0,), first), (after, TOP)]
    if operator == "^":
        index = next((position for position, number in enumerate(first) if number), len(first) - 1)
        return [(first, (*first[:index], first[index] + 1))]
    if operator == "~":
        return [(first, (first[0], first[1] + 1) if len(first) > 1 else (first[0] + 1,))]
    if operator == "~=":
        return [(first, (*first[:-2], first[-2] + 1))] if len(first) > 1 else None
    return None


def python_range(text):
    """requires-python or the python of poetry. PEP 440: 3.12 is the release 3.12.0, so 3.12.7 is above it and !=3.12 keeps it;
    3.12.* is every 3.12."""
    result = [((0,), TOP)]
    for part in text.split(","):
        match = re.fullmatch(r"\s*(~=|===?|!=|>=|<=|>|<|\^|~)?\s*([\w.*+-]+)\s*", part)
        found = compared(match.group(1) or "", match.group(2)) if match else None
        if found is None:
            return None
        if match.group(1) in (">", "!=") and "*" not in match.group(2):
            release = (*interval(match.group(2))[0], 0, 0)[:3]
            after = (*release[:2], release[2] + 1)
            found = [(after, TOP)] if match.group(1) == ">" else [((0,), release), (after, TOP)]
        result = intersect(result, found)
    return result


def npm_range(text):
    """engines and versions of package.json: >=18 <21, ^20.1 || 22.x, 18 - 20."""
    result = []
    for part in text.split("||"):
        hyphen = re.fullmatch(r"\s*([\w.]+)\s+-\s+([\w.]+)\s*", part)
        if hyphen:
            part = f">={hyphen.group(1)} <={hyphen.group(2)}"
        part = re.sub(r"(>=|<=|>|<|\^|~|=)\s+", r"\1", part.strip())
        current = [((0,), TOP)]
        for piece in part.split() or ["*"]:
            match = re.fullmatch(r"(>=|<=|>|<|\^|~|=)?v?([\w.*+-]+)", piece)
            found = compared(match.group(1) or "", match.group(2)) if match else None
            if found is None:
                return None
            current = intersect(current, found)
        result.extend(current)
    return result


def end_of_support(product, version, today=None):
    """(release, day) when the product got its last fixes before today; None for a supported or unknown release."""
    found = interval(version)
    table = END_OF_SUPPORT.get(product)
    if found is None or table is None:
        return None
    numbers = found[0]
    for count in (2, 1):
        release = ".".join(str(number) for number in numbers[:count])
        if len(numbers) >= count and release in table:
            day = table[release]
            return (release, day) if day < (today or datetime.date.today().isoformat()) else None
    return None


def image_release(image):
    """(product, version) of an official image: python:3.9-slim, postgres:13, ubuntu:focal; ("", "") for others."""
    name, _, tag = image.partition("@")[0].rpartition(":")
    name = name.removeprefix("docker.io/").removeprefix("library/")
    if name not in END_OF_SUPPORT:
        return "", ""
    if tag in CODE_NAMES and CODE_NAMES[tag][0] == name:
        return CODE_NAMES[tag]
    if name == "debian" and tag.partition("-")[0] in CODE_NAMES:
        return CODE_NAMES[tag.partition("-")[0]]
    match = re.match(r"v?(\d+(?:\.\d+)*)(?:-|\Z|[a-z])", tag)
    return (name, match.group(1)) if match else ("", "")
