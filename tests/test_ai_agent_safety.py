from app.ai_agent.safety import detect_emergency, emergency_response


def test_detects_emergency_terms_without_calling_llm():
    assert "chest pain" in detect_emergency("I have chest pain and feel unwell")


def test_emergency_response_is_localized():
    assert "emergency" in emergency_response("en").lower()
    assert "அவசர" in emergency_response("ta")


def test_detects_heavy_bleeding():
    assert "heavy bleeding" in detect_emergency(
        "The patient has heavy bleeding"
    )


def test_detection_ignores_case_and_punctuation():
    assert "chest pain" in detect_emergency("CHEST PAIN!")


def test_detects_hindi_emergency_phrase():
    assert "सांस नहीं" in detect_emergency("सांस नहीं आ रही है")


def test_detects_tamil_emergency_phrase():
    assert "மூச்சுத்திணறல்" in detect_emergency("மூச்சுத்திணறல்")


def test_does_not_flag_ordinary_message():
    assert detect_emergency("I have a mild headache") == []


def test_hindi_emergency_response_is_localized():
    assert "आपात" in emergency_response("hi")


def test_tamil_emergency_response_is_localized():
    assert "அவசர" in emergency_response("ta")
