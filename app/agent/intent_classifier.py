import re

GREETING_PATTERNS = [
    r"\b(hi|hello|hey|good morning|good afternoon|good evening)\b",
]
BROWSE_PATTERNS = [
    r"\b(what do you have|show me|menu|list|display|what.*available)\b",
    r"\b(what.*serve|do you have|got)\b",
]
RECOMMEND_PATTERNS = [
    r"\b(what.*good|suggest|recommend|what should|what can|feel like)\b",
    r"\b(want|would like|craving|in the mood for)\b",
]
ORDER_PATTERNS = [
    r"\b(i.?ll take|can i get|add|i.?ll have|give me)\b",
    r"\b(order|put me down for)\b",
]
INQUIRE_PATTERNS = [
    r"\b(where.*(order|food)|status|how long|ready|prepared)\b",
]


def classify_intent(message: str) -> str:
    msg = message.lower().strip()

    if re.search(r"|".join(INQUIRE_PATTERNS), msg):
        return "inquire"
    if re.search(r"|".join(ORDER_PATTERNS), msg):
        return "order"
    if re.search(r"|".join(RECOMMEND_PATTERNS), msg):
        return "recommend"
    if re.search(r"|".join(BROWSE_PATTERNS), msg):
        return "browse"
    if re.search(r"|".join(GREETING_PATTERNS), msg):
        return "browse"

    return "off_topic"


def extract_dietary_prefs(message: str) -> list[str]:
    msg = message.lower()
    prefs = []
    if re.search(r"\b(vegan|plant.?based)\b", msg):
        prefs.append("vegan")
    if re.search(r"\bvegetarian\b", msg):
        prefs.append("vegetarian")
    if re.search(r"\bgluten.?free\b", msg):
        prefs.append("gluten-free")
    if re.search(r"\b(healthy|low.?cal|low.?fat)\b", msg):
        prefs.append("healthy")
    return prefs


def extract_budget(message: str) -> float | None:
    match = re.search(
        r"(?:under|less than|max|budget|<=?)\s*\$?(\d+(?:\.\d{1,2})?)", message.lower()
    )
    if match:
        return float(match.group(1))
    return None


def extract_tags(message: str) -> list[str]:
    msg = message.lower()
    tags = []
    if re.search(r"\b(spicy|hot|warm)\b", msg):
        tags.append("spicy")
    if re.search(r"\b(cold|iced|refreshing)\b", msg):
        tags.append("cold")
    if re.search(r"\b(sweet|chocolate|dessert)\b", msg):
        tags.append("sweet")
    if re.search(r"\b(savory|hearty)\b", msg):
        tags.append("savory")
    if re.search(r"\b(healthy|light|fresh)\b", msg):
        tags.append("healthy")
    if re.search(r"\b(coffee|latte|cappuccino)\b", msg):
        tags.append("coffee")
    return tags
