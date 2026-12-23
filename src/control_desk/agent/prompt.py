"""Builds what the model sees: the fixed instructions, then the few facts for this call."""

from datetime import date
from pathlib import Path

VERSION = "v1"
INSTRUCTIONS = (Path(__file__).parent / "prompts" / f"{VERSION}.md").read_text(encoding="utf-8")

# Fixed lines are written here and not by the model. They must be right every time: that this is
# an AI, that the call is recorded, and that nothing about a loan is said yet.
GREETINGS = {
    "Hindi": (
        "नमस्ते, मैं Demo Bank की AI सहायक बोल रही हूँ। यह कॉल रिकॉर्ड हो रही है। "
        "क्या मेरी बात {name} जी से हो रही है?"
    ),
    "English": (
        "Hello, I am the AI assistant from Demo Bank. This call is recorded. "
        "Am I speaking with {name}?"
    ),
}
SAFE_LINES = {
    "Hindi": "माफ़ कीजिए, मैं अभी इसमें मदद नहीं कर पा रही हूँ। हमारे एक सहयोगी आपसे संपर्क करेंगे।",
    "English": "I am sorry, I cannot help with this right now. A colleague will contact you.",
}
CLOSING_LINES = {
    "Hindi": "माफ़ कीजिए, मुझे यह कॉल अभी समाप्त करनी होगी। धन्यवाद।",
    "English": "I am sorry, I have to end this call now. Thank you for your time.",
}


def fixed_line(lines: dict[str, str], language: str) -> str:
    """Languages we have not had checked by a speaker fall back to English."""
    return lines.get(language, lines["English"])


def system_message(name: str, language: str, today: date, greeting: str) -> dict:
    # No amount, product or due date here. The model learns those only from verify_customer.
    facts = (
        "\n# This call\n"
        f"- Customer's name: {name}\n"
        f"- Customer's usual language: {language}\n"
        f"- Today: {today:%A, %d %B %Y}\n"
        f'- You have already opened the call by saying: "{greeting}"\n'
    )
    return {"role": "system", "content": INSTRUCTIONS + facts}
