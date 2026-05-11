import re
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class PIIMatch:
    kind: str
    text: str
    start_char: int
    end_char: int


class PIIDetector:
    """Small, dependency-free PII detector for a reliable first version."""

    NUMBER_WORDS = {
        "zero": "0",
        "oh": "0",
        "o": "0",
        "one": "1",
        "two": "2",
        "three": "3",
        "four": "4",
        "for": "4",
        "five": "5",
        "six": "6",
        "seven": "7",
        "eight": "8",
        "ate": "8",
        "nine": "9",
    }

    BASIC_PATTERNS = {
        "email": r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b",
        "phone": r"\b(?:\+?\d[\d().\-\s]{6,}\d)\b",
    }

    STANDARD_PATTERNS = {
        "email": BASIC_PATTERNS["email"],
        "phone": BASIC_PATTERNS["phone"],
        "date": r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2})\b",
        "id_number": r"\b[A-Z]{2,8}[- ]?\d{3,12}\b",
        "long_number": r"\b\d{6,16}\b",
    }

    STRICT_PATTERNS = {
        "email": STANDARD_PATTERNS["email"],
        "phone": STANDARD_PATTERNS["phone"],
        "date": STANDARD_PATTERNS["date"],
        "id_number": STANDARD_PATTERNS["id_number"],
        "long_number": STANDARD_PATTERNS["long_number"],
        "address_hint": r"\b(?:(?:unit|apt|apartment|suite|ste|room|#)\s*)?[A-Za-z0-9-]*\d[A-Za-z0-9-]*\s+(?:[A-Za-z][A-Za-z.'-]*,?\s+){1,10}(?:street|st|road|rd|avenue|ave|drive|dr|lane|ln|boulevard|blvd|building|tower|city)\b",
        "company_hint": r"\b[A-Z][A-Za-z0-9&.'-]+(?:\s+[A-Z][A-Za-z0-9&.'-]+){0,4}\s+(?:Inc|LLC|Ltd|Limited|Corp|Corporation|Company|Technologies|Systems|Solutions|Group)\b",
    }

    MODE_PATTERNS = {
        "basic": BASIC_PATTERNS,
        "standard": STANDARD_PATTERNS,
        "strict": STRICT_PATTERNS,
    }

    def detect(self, text: str, mode: str = "standard") -> list[PIIMatch]:
        patterns = self.MODE_PATTERNS.get(mode, self.STANDARD_PATTERNS)
        matches: list[PIIMatch] = []

        for kind, pattern in patterns.items():
            flags = 0 if kind in {"id_number", "company_hint"} else re.IGNORECASE
            for match in re.finditer(pattern, text, flags=flags):
                if kind == "phone" and not self._is_valid_phone(match.group(0)):
                    continue
                matches.append(
                    PIIMatch(
                        kind=kind,
                        text=match.group(0),
                        start_char=match.start(),
                        end_char=match.end(),
                    )
                )

        matches.extend(self._detect_spoken_phones(text))
        matches.extend(self._detect_spoken_emails(text))
        if mode in {"standard", "strict"}:
            matches.extend(self._detect_contextual_ids(text))

        if mode == "strict":
            matches.extend(self._detect_contextual_names(text))
            matches.extend(self._detect_contextual_companies(text))
            matches.extend(self._detect_project_names(text))

        return self._dedupe_overlaps(matches)

    def _is_valid_phone(self, value: str) -> bool:
        digits = re.sub(r"\D", "", value)
        if not 7 <= len(digits) <= 15:
            return False

        has_phone_separator = bool(re.search(r"[-().\s]", value.strip()))
        if len(digits) < 10 and not has_phone_separator:
            return False

        return True

    def _detect_spoken_phones(self, text: str) -> list[PIIMatch]:
        token_pattern = r"\b(?:zero|oh|o|one|two|three|four|for|five|six|seven|eight|ate|nine|\d)\b"
        matches: list[PIIMatch] = []
        tokens = [
            {
                "text": match.group(0),
                "start": match.start(),
                "end": match.end(),
                "digit": self.NUMBER_WORDS.get(match.group(0).lower(), match.group(0)),
            }
            for match in re.finditer(token_pattern, text, flags=re.IGNORECASE)
        ]

        if not tokens:
            return matches

        start = 0
        while start < len(tokens):
            end = start
            while end + 1 < len(tokens) and tokens[end + 1]["start"] - tokens[end]["end"] <= 4:
                end += 1

            run = tokens[start:end + 1]
            digits = "".join(item["digit"] for item in run)
            context = text[max(0, run[0]["start"] - 40):run[0]["start"]].lower()
            has_phone_context = any(label in context for label in ("phone", "mobile", "cell", "contact", "number"))

            if 7 <= len(digits) <= 15 and (has_phone_context or len(digits) >= 10):
                matches.append(PIIMatch("phone", text[run[0]["start"]:run[-1]["end"]], run[0]["start"], run[-1]["end"]))

            start = end + 1

        return matches

    def _detect_contextual_names(self, text: str) -> list[PIIMatch]:
        matches: list[PIIMatch] = []
        name_patterns = [
            r"\b(?i:first name is|last name is|my name is|name is|it's)\s+([A-Z][A-Za-z'-]{2,}(?:\s+[A-Z][A-Za-z'-]{2,}){0,2})\b",
            r"\b(?i:co-worker|coworker|contact)\s+([A-Z][A-Za-z'-]{2,}(?:\s+[A-Z][A-Za-z'-]{2,}){0,2})\b",
            r"\b(?i:profile for|record for|delivery for)\s+([A-Z][A-Za-z'-]{2,}(?:\s+[A-Z][A-Za-z'-]{2,}){0,2})\b",
            r"\b(?i:look for|ask for|meeting with|meet with|forwarded to)\s+([A-Z][A-Za-z'-]{2,}(?:\s+[A-Z][A-Za-z'-]{2,}){0,2})\b",
            r"\b(?i:spelling of your name please|spell(?:ing)? your name please).*?\b(?i:it's|is)\s+([A-Z][A-Za-z'-]{2,}(?:\s+[A-Z][A-Za-z'-]{2,}){0,2})\b",
        ]

        for pattern in name_patterns:
            for match in re.finditer(pattern, text):
                candidate = match.group(1)
                if not all(part[0].isupper() for part in candidate.split()):
                    continue
                if candidate.lower() in {"sure", "alright", "okay", "please", "thank", "thanks"}:
                    continue
                start = match.start(1)
                matches.append(PIIMatch("name_hint", candidate, start, start + len(candidate)))

        return matches

    def _detect_project_names(self, text: str) -> list[PIIMatch]:
        matches: list[PIIMatch] = []
        pattern = r"\b(?i:project name is|project is|internally called)\s+([A-Z][A-Za-z0-9'-]*(?:\s+[A-Z0-9][A-Za-z0-9'-]*){0,3})\b"

        for match in re.finditer(pattern, text):
            value = match.group(1)
            start = match.start(1)
            matches.append(PIIMatch("project_hint", value, start, start + len(value)))

        return matches

    def _detect_contextual_ids(self, text: str) -> list[PIIMatch]:
        matches: list[PIIMatch] = []
        pattern = r"\b(?i:employee id|employee number|customer id|barcode number|reference number)\s+(?i:is\s+)?([A-Za-z]{2,8}[- ]?\d{3,12})\b"

        for match in re.finditer(pattern, text):
            value = match.group(1)
            start = match.start(1)
            matches.append(PIIMatch("id_number", value, start, start + len(value)))

        return matches

    def _detect_contextual_companies(self, text: str) -> list[PIIMatch]:
        matches: list[PIIMatch] = []
        pattern = r"\b(?i:from|at|company is|organization is)\s+([A-Z][A-Za-z0-9&.'-]{2,}(?:\s+[A-Z][A-Za-z0-9&.'-]{2,}){1,4})\b"

        for match in re.finditer(pattern, text):
            value = match.group(1)
            if any(word in value.lower().split() for word in {"the", "front", "room"}):
                continue
            start = match.start(1)
            matches.append(PIIMatch("company_hint", value, start, start + len(value)))

        return matches

    def _detect_spoken_emails(self, text: str) -> list[PIIMatch]:
        matches: list[PIIMatch] = []
        pattern = (
            r"\b[A-Za-z0-9'-]+(?:\.[A-Za-z0-9'-]+)*"
            r"(?:\s+(?:underscore|dash|hyphen|dot|period|[A-Za-z0-9'-]+))*"
            r"\s+at\s+"
            r"[A-Za-z0-9-]+(?:\s+(?:dot|period)\s+|\.)[A-Za-z]{2,}\b"
        )

        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            matches.append(PIIMatch("email", match.group(0), match.start(), match.end()))

        return matches

    def _dedupe_overlaps(self, matches: Iterable[PIIMatch]) -> list[PIIMatch]:
        ordered = sorted(matches, key=lambda item: (item.start_char, -(item.end_char - item.start_char)))
        selected: list[PIIMatch] = []

        for match in ordered:
            if any(match.start_char < item.end_char and match.end_char > item.start_char for item in selected):
                continue
            selected.append(match)

        return selected
