from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

# ---------- Auth ----------


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)  # bcrypt only uses the first 72 bytes


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    created_at: datetime


# ---------- Resume / Profile ----------

ExperienceLevel = Literal["entry", "mid", "senior", "lead"]


class ResumeProfile(BaseModel):
    """
    The structured output contract. Passed to Claude as `output_format`, so its reply must be
    JSON matching this schema; the SDK parses it back into this model before we store anything.
    """

    full_name: str | None = Field(None, description="Candidate's name as written on the resume")
    headline: str = Field("", description="One-line professional headline, e.g. 'Full-Stack Engineer (Java, React)'")
    location: str | None = Field(None, description="Current city if stated")
    total_experience_years: float = Field(
        0, ge=0, le=50,
        description="Total full-time professional experience in years, from work history dates. Exclude internships and education.",
    )
    experience_level: ExperienceLevel = Field(
        "entry", description="entry: <2 yrs, mid: 2-5 yrs, senior: 5-9 yrs, lead: 9+ yrs"
    )
    skills: list[str] = Field(
        default_factory=list,
        description="Technical skills, normalised names (e.g. 'Spring Boot', 'PostgreSQL', 'React'). Most important first, max 40.",
    )
    job_titles: list[str] = Field(default_factory=list, description="Titles actually held, most recent first")
    preferred_roles: list[str] = Field(
        default_factory=list,
        description="3-6 job titles this person is a strong fit to apply for next, e.g. 'Backend Developer', 'SDE II'",
    )
    summary: str = Field("", description="2-3 sentence factual summary of the candidate's experience")


class ProfileOut(ResumeProfile):
    model_config = ConfigDict(from_attributes=True)

    resume_filename: str | None = None
    parsed_with: str | None = None
    updated_at: datetime | None = None
    has_resume: bool = False
    fallback_reason: str | None = None  # only set on upload when the keyword parser was used


class ProfileUpdate(ResumeProfile):
    """Everything the user can edit on the profile page."""


# ---------- Preferences ----------

WorkMode = Literal["Remote", "Hybrid", "Onsite"]
CompanyType = Literal["Product", "MNC", "Startup"]

DEFAULT_ROLE_KEYWORDS = ["Software Engineer", "SDE II", "Full-Stack Developer", "Backend Developer", "Java Developer"]


class PreferencesIn(BaseModel):
    role_keywords: list[str] = Field(default_factory=lambda: list(DEFAULT_ROLE_KEYWORDS))
    exp_min: int = Field(2, ge=0, le=30)
    exp_max: int = Field(5, ge=0, le=30)
    locations: list[str] = Field(default_factory=lambda: ["Bengaluru", "Remote (India)"])
    work_modes: list[WorkMode] = Field(default_factory=lambda: ["Remote", "Hybrid", "Onsite"])
    min_ctc_lpa: float = Field(15, ge=0, le=500)
    company_types: list[CompanyType] = Field(default_factory=lambda: ["Product", "MNC", "Startup"])

    @model_validator(mode="after")
    def check_range(self):
        if self.exp_min > self.exp_max:
            raise ValueError("exp_min must be <= exp_max")
        return self


class PreferencesOut(PreferencesIn):
    model_config = ConfigDict(from_attributes=True)


# ---------- Jobs ----------


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    title: str
    company: str
    company_type: str | None = None
    location: str | None = None
    work_mode: str | None = None
    description: str = ""
    skills: list[str] = []
    exp_min: float | None = None
    exp_max: float | None = None
    salary_min_lpa: float | None = None
    salary_max_lpa: float | None = None
    posted_at: date | None = None
    url: str | None = None


class ScoredJobOut(JobOut):
    score: int
    reasons: list[str]
    matched_skills: list[str]
    missing_skills: list[str]
    breakdown: dict
    filtered_out: bool
    filter_reason: str | None = None
    scored_with: str


class RefreshResult(BaseModel):
    jobs_scanned: int
    matches: int
    filtered: int
    source: str = "sample"  # "adzuna" (real) or "sample" (fictional)
    fetched: int = 0
    source_note: str | None = None  # e.g. "fetched recently; next fetch in ~120 min" or an Adzuna error
