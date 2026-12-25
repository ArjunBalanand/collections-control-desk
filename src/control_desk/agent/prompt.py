"""Builds what the model sees: the fixed instructions, then the few facts for this call."""

from datetime import date
from pathlib import Path

from ..calls import Call

VERSION = "v6"
PROMPTS = Path(__file__).parent / "prompts"
INSTRUCTIONS = (PROMPTS / f"{VERSION}.md").read_text(encoding="utf-8")
VOICE_EXTRAS = (PROMPTS / "voice.md").read_text(encoding="utf-8")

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


def _greeting_language(language: str) -> str:
    return language if language in GREETINGS else "English"


def greeting(name: str, language: str) -> str:
    return fixed_line(GREETINGS, language).format(name=name)


def system_message(name: str, language: str, today: date, greeting: str) -> dict:
    # No amount, product or due date here. The model learns those only from verify_customer.
    facts = (
        "\n# This call\n"
        f"- Customer's name: {name}\n"
        f"- Today: {today:%A, %d %B %Y}\n"
        f'- You have already opened the call by saying: "{greeting}"\n'
        # Last, and worded as the past, because "usual language: Hindi" pulled the model back to it.
        f"- That greeting was in {_greeting_language(language)}. From now on, the customer's own "
        "words decide the language, not the greeting.\n"
    )
    return {"role": "system", "content": INSTRUCTIONS + facts}


# Voice Agents fills in {{name}} with the value we send at the start of each call.
VOICE_VARIABLES = {
    "call_id": "Which call this is on the desk. Hide it from the model; only the tools need it",
    "customer_name": "The customer's name",
    "customer_language": "The language to start in",
    "today": "Today's date, so the agent can work out what Friday means",
}


def voice_instructions() -> str:
    """The same instructions as the text agent, plus a few that only matter when speaking."""
    return (
        f"{INSTRUCTIONS}{VOICE_EXTRAS}\n# This call\n"
        "- Customer's name: {{customer_name}}\n"
        "- Today: {{today}}\n"
        "- You greeted the customer in {{customer_language}}. From now on, the customer's own words "
        "decide the language, not the greeting.\n"
    )


def voice_start(call: Call) -> dict:
    """What the browser passes to Sarvam. Like the text agent, it gets no loan facts."""
    # Only languages with a checked greeting. Everyone else starts in English.
    language = _greeting_language(call.language)
    return {
        "agent_variables": {
            "call_id": call.id,
            "customer_name": call.customer_name,
            "customer_language": language,
            "today": f"{call.started_at:%A, %d %B %Y}",
        },
        "initial_language_name": language,
        "initial_bot_message": greeting(call.customer_name, language),
    }
