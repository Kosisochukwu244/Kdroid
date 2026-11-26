from commands import Intent

FORWARD = [
    "go forward",
    "move forward",
    "forward",
    "go ahead",
    "ahead",
    "advance",
]

BACKWARD = [
    "go backward",
    "move backward",
    "backward",
    "reverse",
    "back",
]

LEFT = [
    "turn left",
    "left",
]

RIGHT = [
    "turn right",
    "right",
]

STOP = [
    "stop",
    "halt",
    "freeze",
]


def classify(text: str):
    text = text.lower()

    if any(word in text for word in FORWARD):
        return Intent.MOVE_FORWARD

    if any(word in text for word in BACKWARD):
        return Intent.MOVE_BACKWARD

    if any(word in text for word in LEFT):
        return Intent.TURN_LEFT

    if any(word in text for word in RIGHT):
        return Intent.TURN_RIGHT

    if any(word in text for word in STOP):
        return Intent.STOP

    return Intent.UNKNOWN
