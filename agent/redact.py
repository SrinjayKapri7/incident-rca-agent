"""Hides secrets in logs and traces before the LLM sees them."""
import re

HIDDEN = "[REDACTED]"
NAMES = r"(?:password|passwd|pwd|secret[\w-]{0,30}|token|api[_-]?key|authorization)"

RULES = [
    # 1. password inside a URL:  postgresql://shop:abc@db
    (re.compile(r"(://[^\s:/@]*:)[^\s/@]+(?=@)"), rf"\1{HIDDEN}"),

    # 2. name + value in quotes:  "password": "abc"
    (re.compile(rf"({NAMES}\\*[\"']?\s*[=:]\s*\\*[\"'])[^\"'\\]+", re.I), rf"\1{HIDDEN}"),

    # 3. name + value without quotes:  password=abc
    (re.compile(rf"({NAMES}\s*[=:]\s*)(?:(?:Bearer|Basic)\s+)?[^\s,;&\"'}}\\]+", re.I), rf"\1{HIDDEN}"),

    # 4. a token after the word Bearer
    (re.compile(r"(\bBearer\s+)[\w.~+/=-]{8,}", re.I), rf"\1{HIDDEN}"),

    # 5. keys we know by their start: OpenAI, GitHub, AWS, and JWT
    (re.compile(r"\b(?:sk-[\w-]{16,}|gh[pousr]_\w{20,}|github_pat_\w{20,}|AKIA[A-Z0-9]{16}|eyJ[\w-]{4,2000}\.[\w-]{4,2000}\.[\w-]+)"), HIDDEN),
]


def redact(text: str) -> str:
    for pattern, replacement in RULES:
        text = pattern.sub(replacement, text)
    return text