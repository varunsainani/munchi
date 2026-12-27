import pytest

from munchi.brain import missed_language

SAID = "Send a message to Zohaib {} saying, We are getting late. Where are you?"


@pytest.mark.parametrize("asked,message,missed", [
    ("in Tamil", "நாங்கள் தாமதமாகிறோம். நீங்கள் எங்கே?", ""), ("and Tamil", "நாங்கள் தாமதமாகிறோம்.", ""),
    ("in Tamil", "We are getting late. Where are you?", "Tamil"), ("and Tamil", "We are getting late.", "Tamil"),
    ("in Tamil", "Naangal late aagirom", "Tamil"), ("in Urdu", "ہمیں دیر ہو رہی ہے، آپ کہاں ہیں؟", ""), ("in Urdu", "Hum late ho rahe hain", "Urdu"),
    ("in Roman Urdu", "Hum late ho rahe hain, aap kahan hain?", ""), ("in Roman Urdu", "We are getting late. Where are you?", "Roman urdu"),
    ("in French", "Nous sommes en retard. Où es-tu ?", ""), ("in French", "We are getting late. Where are you?", "French"),
    ("in Hindi", "हमें देर हो रही है", ""), ("in Hindi", "ब\u0aa7\u0abe\u0a88 हो", "Hindi"), ("in Tamil", "Zohaib, நாங்கள் தாமதமாகிறோம்.", ""), ("on WhatsApp", "We are getting late. Where are you?", ""),
])
def test_the_message_is_really_in_that_language(asked, message, missed):
    assert missed_language(SAID.format(asked), [("send_whatsapp", {"to": "Zohaib", "message": message})]) == missed


def test_other_actions_are_left_alone():
    assert missed_language("search google for cooking in Urdu", [("search", {"query": "cooking in Urdu"})]) == ""
