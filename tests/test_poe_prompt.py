from app.poe_prompt import POE_PROMPT


def test_prompt_has_no_dashes():
    # Copy rule: no em or en dashes in anything Poe is taught to say.
    assert "\u2014" not in POE_PROMPT and "\u2013" not in POE_PROMPT
