"""
Explainable job scoring: (profile, preferences, job) -> 0-100 score + reasons + missing skills.

Pure function, no DB and no AI, so it's fast, deterministic and testable. It works with no
API key, and the MCP `score_job` tool and the agent will call this same function.

Hard filters (job is hidden, with the reason shown):
  - needs 6+ years, or more than your max   - pays below your minimum CTC (when salary is listed)
  - outside your locations / work modes      - company type you didn't select

Weights (sum = 100):
  skills 40 | salary 20 | role/title 15 | experience 15 | location 5 | company type 5
  A role asking for well over your experience gets -15 instead of 0, with a "Stretch" caveat.
"""
import re
from dataclasses import dataclass, field

WEIGHTS = {"skills": 40, "salary": 20, "role": 15, "experience": 15, "location": 5, "company": 5}
HARD_EXP_LIMIT = 6  # "filter out roles needing 6+ years"
MIN_SKILL_EVIDENCE = 3  # below this many known job skills, skill score is shrunk toward neutral
ENTRY_TITLE = re.compile(r"\b(intern|internship|fresher|freshers|trainee|apprentice)\b", re.I)

# Different spellings of the same skill -> one key
ALIASES = {
    "react": "react", "reactjs": "react", "react.js": "react",
    "node": "node.js", "nodejs": "node.js", "node.js": "node.js",
    "postgres": "postgresql", "postgresql": "postgresql",
    "apache kafka": "kafka", "kafka": "kafka",
    "k8s": "kubernetes", "golang": "go",
    "rest": "rest apis", "rest api": "rest apis", "restful apis": "rest apis", "rest apis": "rest apis",
    "microservice": "microservices", "oracle": "oracle database", "oracle db": "oracle database",
    "html5": "html", "css3": "css", "llm": "llms", "llm integration": "llms",
    "ses": "aws ses", "lambda": "aws lambda", "eventbridge": "aws eventbridge",
}
BLOCKED_TITLE_WORDS = {"frontend", "front-end", "sre", "reliability", "devops", "qa", "test", "data scientist",
                       "android", "ios", "designer", "manager", "principal", "architect"}
SENIOR_TITLE = re.compile(r"\b(senior|sr\.?|lead|staff|principal|architect)\b")
ROLE_WORDS = {"backend", "back-end", "full", "stack", "full-stack", "java", "python", "software", "sde", "platform"}


def norm_skill(s: str) -> str:
    s = re.sub(r"\s+", " ", s.strip().lower())
    s = re.sub(r"\s*\(.*\)$", "", s)  # "LLM Integration (Anthropic Claude API)" -> "llm integration"
    return ALIASES.get(s, s)


def _skill_keys(skills: list[str]) -> set[str]:
    keys = {norm_skill(s) for s in skills if s.strip()}
    if any(k.startswith("aws ") for k in keys):
        keys.add("aws")  # knowing AWS Lambda/SES counts as AWS
    if "spring boot" in keys:
        keys.add("spring")
    return keys


@dataclass
class ScoreResult:
    score: int
    reasons: list[str]
    matched_skills: list[str]
    missing_skills: list[str]
    breakdown: dict
    filtered_out: bool = False
    filter_reason: str | None = None
    scored_with: str = "keyword"
    extra: dict = field(default_factory=dict)


def score_job(profile, prefs, job) -> ScoreResult:
    """profile: has .skills, .total_experience_years, .preferred_roles (Profile row or ResumeProfile)
    prefs: Preferences row / PreferencesIn;  job: Job row (or anything with the same attributes)."""
    years = float(getattr(profile, "total_experience_years", 0) or 0)
    user_skills = _skill_keys(getattr(profile, "skills", []) or [])
    min_ctc = float(prefs.min_ctc_lpa or 0)

    positives: list[tuple[float, str]] = []
    caveat: str | None = None  # (strength, reason) - best ones become the shown reasons
    b: dict[str, float] = {}

    # ---------- skills (40)
    job_skills = list(job.skills or [])
    matched = [s for s in job_skills if norm_skill(s) in user_skills]
    missing = [s for s in job_skills if norm_skill(s) not in user_skills]
    if job_skills:
        coverage = len(matched) / len(job_skills)
        n = len(job_skills)
        if n >= MIN_SKILL_EVIDENCE:
            b["skills"] = WEIGHTS["skills"] * coverage
        else:
            # few skills known (truncated descriptions): blend toward neutral 0.5 so "1/1" isn't a perfect match
            blended = (coverage * n + 0.5 * (MIN_SKILL_EVIDENCE - n)) / MIN_SKILL_EVIDENCE
            b["skills"] = WEIGHTS["skills"] * blended
        if coverage >= 0.5:
            positives.append((coverage * 4, f"Skill match {len(matched)}/{len(job_skills)}: {', '.join(matched[:4])}"))
    else:
        b["skills"] = WEIGHTS["skills"] / 2  # unknown -> neutral

    # ---------- salary (20) - higher pay ranks higher
    smax = job.salary_max_lpa
    baseline = min_ctc if min_ctc > 0 else 15
    if smax:
        ratio = smax / baseline
        # 1x your minimum -> 10 pts, 2x or more -> full 20
        b["salary"] = min(WEIGHTS["salary"], 10 + (ratio - 1) * 10) if ratio >= 1 else 0
        if ratio >= 1:
            smin = job.salary_min_lpa
            if min_ctc and smin and smin < min_ctc:
                text = f"Pays {_lpa(smin, smax)}; top of range clears your {min_ctc:g} LPA minimum"
            else:
                text = f"Pays {_lpa(smin, smax)}" + (f", above your {min_ctc:g} LPA minimum" if min_ctc else "")
            positives.append((1 + ratio, text))
    else:
        b["salary"] = 8  # not listed -> neutral-ish

    # ---------- role / title (15)
    title = job.title.lower()
    wanted = [r.lower() for r in (list(prefs.role_keywords or []) + list(getattr(profile, "preferred_roles", []) or []))]
    if any(re.search(rf"\b{re.escape(w)}\b", title) for w in BLOCKED_TITLE_WORDS):
        b["role"] = 0
    elif any(_phrase_in(w, title) for w in wanted):
        b["role"] = WEIGHTS["role"]
        positives.append((2.5, f"Title matches your target roles ({job.title})"))
    elif set(re.findall(r"[a-z\-]+", title)) & ROLE_WORDS:
        b["role"] = 8
    else:
        b["role"] = 3

    # ---------- experience (15)
    emin, emax = job.exp_min, job.exp_max
    if emin is None and SENIOR_TITLE.search(title):
        # real listings often omit years; a senior-sounding title is the best signal we have
        b["experience"] = 0
        caveat = "Title suggests a senior role (years not stated)" if years < 5 else None
    elif emin is None:
        b["experience"] = 10
    elif emin <= years <= (emax if emax is not None else emin + 3):
        b["experience"] = WEIGHTS["experience"]
        positives.append((2, f"Experience fit: asks {_yrs(emin, emax)}, you have {years:g}"))
    elif years < emin and emin - years <= 1:
        b["experience"] = 8
    elif years < emin:
        # a real stretch (e.g. asks 5+, you have 2.7): penalise and say so
        b["experience"] = -WEIGHTS["experience"]
        caveat = f"Stretch: asks {_yrs(emin, emax)}, you have {years:g}"
    elif emax is not None and years > emax and years - emax <= 2:
        b["experience"] = 10
    else:
        b["experience"] = 0

    # ---------- location / mode (5)
    b["location"] = WEIGHTS["location"]

    # ---------- company type (5) - product companies prioritised
    ctype = job.company_type or ""
    # unknown type (common for real listings) is neutral; IT-services firms get 0
    b["company"] = {"Product": 5, "MNC": 3, "Startup": 3, "": 2}.get(ctype, 0)
    if ctype == "Product":
        positives.append((2.2, "Product company"))

    score = max(0, min(100, round(sum(b.values()))))
    positives.sort(key=lambda x: -x[0])
    reasons = [r for _, r in positives[:3]] or ["Partial match: review the description"]
    if caveat:
        reasons = [caveat] + reasons[:2]

    result = ScoreResult(score=score, reasons=reasons, matched_skills=matched, missing_skills=missing,
                         breakdown={k: round(v, 1) for k, v in b.items()})

    reason = _hard_filter(prefs, job, years)
    if reason:
        result.filtered_out, result.filter_reason = True, reason
    return result


def _hard_filter(prefs, job, years: float) -> str | None:
    if ENTRY_TITLE.search(job.title or "") and years >= 1:
        return "Internship / fresher role"
    max_ok = min(prefs.exp_max, HARD_EXP_LIMIT - 1)
    if job.exp_min is not None and job.exp_min > max_ok:
        return f"Needs {job.exp_min:g}+ years (your range is {prefs.exp_min}-{prefs.exp_max})"
    if job.salary_max_lpa and prefs.min_ctc_lpa and job.salary_max_lpa < prefs.min_ctc_lpa:
        return f"Pays up to {job.salary_max_lpa:g} LPA, below your {prefs.min_ctc_lpa:g} LPA minimum"
    if job.work_mode and prefs.work_modes and job.work_mode not in prefs.work_modes:
        return f"{job.work_mode} role; you selected {', '.join(prefs.work_modes)}"
    if not _location_ok(prefs.locations, job):
        return f"Location {job.location} is outside your preferred locations"
    if job.company_type and prefs.company_types and job.company_type not in prefs.company_types:
        return f"{job.company_type} company; you selected {', '.join(prefs.company_types)}"
    return None


CITY_ALIASES = {"bangalore": "bengaluru", "gurgaon": "gurugram", "bombay": "mumbai"}


def _location_ok(pref_locations: list[str], job) -> bool:
    if not pref_locations:
        return True
    prefs = [p.lower() for p in pref_locations]
    if job.work_mode == "Remote" or "remote" in (job.location or "").lower():
        return any("remote" in p for p in prefs)
    loc = (job.location or "").lower()
    for alias, canon in CITY_ALIASES.items():
        loc = loc.replace(alias, canon)
    prefs = [CITY_ALIASES.get(p, p) for p in prefs]
    return any(p.split(" (")[0] in loc for p in prefs if "remote" not in p)


def _phrase_in(phrase: str, title: str) -> bool:
    clean = lambda s: re.sub(r"[^a-z0-9 ]", " ", s.replace("-", " ")).split()
    p, t = clean(phrase), clean(title)
    return bool(p) and any(t[i:i + len(p)] == p for i in range(len(t) - len(p) + 1))


def _lpa(lo, hi) -> str:
    return f"₹{lo:g}–{hi:g} LPA" if lo else f"up to ₹{hi:g} LPA"


def _yrs(lo, hi) -> str:
    return f"{lo:g}–{hi:g} yrs" if hi is not None else f"{lo:g}+ yrs"
