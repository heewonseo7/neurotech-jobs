"""Location formatting for Markdown and the board."""
import re

US_STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS",
    "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI",
    "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX",
    "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "district of columbia": "DC",
}
_COUNTRY_SUFFIX = re.compile(r"(?:^|,\s*)(?:united states(?: of america)?|usa|us)\s*$", re.I)


def compact_locations(loc: str) -> list[str]:
    """Keep every city while abbreviating US state names and repeated country suffixes."""
    if not loc:
        return []
    cleaned = []
    loc = re.sub(r"\[On-Site / Hybrid\]", "(Hybrid)", loc, flags=re.I)
    for part in re.split(r"\s*[/;|]\s*", loc):
        part = _COUNTRY_SUFFIX.sub("", part).strip(", ")
        bits = [b.strip() for b in part.split(",")]
        bits[1:] = [US_STATES.get(b.lower(), b) for b in bits[1:]]
        value = ", ".join(b for b in bits if b)
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned or ["USA"]
