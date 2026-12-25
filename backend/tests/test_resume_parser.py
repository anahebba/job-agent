from types import SimpleNamespace

import pytest

from app.schemas import ResumeProfile
from app.services.resume_parser import parse_resume, parse_with_keywords
from app.services.resume_text import ResumeTextError, extract_text

from .conftest import FIXTURES

SAMPLE = (FIXTURES / "sample_resume.txt").read_text()


# ---------- text extraction ----------

@pytest.mark.parametrize("name", ["sample_resume.pdf", "sample_resume.docx"])
def test_extract_text_pdf_and_docx(name):
    text = extract_text(name, (FIXTURES / name).read_bytes())
    assert "Spring Boot" in text and "PRIYA SHARMA" in text


def test_extract_rejects_bad_files():
    with pytest.raises(ResumeTextError, match="Only .pdf and .docx"):
        extract_text("resume.txt", b"x" * 500)
    with pytest.raises(ResumeTextError, match="empty"):
        extract_text("resume.pdf", b"")
    with pytest.raises(ResumeTextError, match="Couldn't read"):
        extract_text("resume.pdf", b"not really a pdf" * 20)


# ---------- keyword fallback ----------

def test_keyword_parser():
    p = parse_with_keywords(SAMPLE)
    assert p.full_name == "Priya Sharma"
    for skill in ["Java", "Spring Boot", "React", "PostgreSQL", "Redis", "PL/SQL", "AWS Lambda", "jQuery"]:
        assert skill in p.skills, skill
    assert "JavaScript" in p.skills and p.skills.count("Java") == 1
    assert "Member of Technical Staff" in p.job_titles
    # Only "Jul 2022 - Present" counts: the internship and the 2018-2022 degree are skipped
    assert 3.0 <= p.total_experience_years < 6
    assert p.experience_level in ("mid", "senior")
    assert "Backend Developer" in p.preferred_roles and "Full-Stack Developer" in p.preferred_roles


def test_explicit_years_phrase_wins():
    p = parse_with_keywords("Jane Doe\nBackend developer with 3+ years of experience in Java and Spring Boot.")
    assert p.total_experience_years == 3.0 and p.experience_level == "mid"


# ---------- Claude path (fake client, no network) ----------

class FakeClaude:
    """
    Mimics anthropic.Anthropic().messages.parse: records the request and, like the real SDK,
    validates the model's JSON into the output_format type (raising if it doesn't fit).
    """

    def __init__(self, output=None, error=None):
        self.output, self.error, self.request = output, error, None
        self.messages = self

    def parse(self, **kwargs):
        self.request = kwargs
        if self.error:
            raise self.error
        parsed = kwargs["output_format"].model_validate(self.output)
        return SimpleNamespace(parsed_output=parsed, stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=900, output_tokens=200))


GOOD = {
    "full_name": "Priya Sharma", "headline": "Full-Stack Engineer (Java, React)", "location": "Bengaluru",
    "total_experience_years": 3.3, "experience_level": "mid",
    "skills": ["Java", "Spring Boot", "java", "React"], "job_titles": ["Member of Technical Staff"],
    "preferred_roles": ["Backend Developer", "SDE II"], "summary": "Engineer with 3 years in Java and React.",
}


def test_claude_path_uses_structured_output():
    fake = FakeClaude(GOOD)
    profile, used, reason = parse_resume(SAMPLE, client=fake)

    assert used == "claude" and reason is None
    assert profile.total_experience_years == 3.3
    assert profile.skills == ["Java", "Spring Boot", "React"]  # case-insensitive de-dupe
    assert fake.request["output_format"] is ResumeProfile  # schema-constrained output
    assert "tool_choice" not in fake.request  # forced tool_choice isn't supported on newer models
    assert "<resume>" in fake.request["messages"][0]["content"]


def test_invalid_claude_output_falls_back_to_keywords():
    bad = {**GOOD, "experience_level": "wizard", "total_experience_years": -4}
    profile, used, reason = parse_resume(SAMPLE, client=FakeClaude(bad))
    assert used == "keyword" and "ValidationError" in reason
    assert "Java" in profile.skills


def test_api_error_reason_is_human_readable():
    err = Exception("400")
    err.body = {"type": "error", "error": {"type": "invalid_request_error",
                                           "message": "Your credit balance is too low to access the Anthropic API."}}
    _, used, reason = parse_resume(SAMPLE, client=FakeClaude(error=err))
    assert used == "keyword" and reason.startswith("Your credit balance is too low")


def test_no_key_uses_keywords():
    _, used, reason = parse_resume(SAMPLE)
    assert used == "keyword" and "ANTHROPIC_API_KEY" in reason


def test_sdk_accepts_our_schema():
    """The real SDK can turn ResumeProfile into a structured-output schema (no network)."""
    from anthropic.lib._parse._transform import transform_schema

    schema = transform_schema(ResumeProfile.model_json_schema())
    assert schema["type"] == "object" and schema.get("additionalProperties") is False
    assert set(schema["properties"]) == set(ResumeProfile.model_fields)
