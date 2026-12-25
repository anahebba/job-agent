from types import SimpleNamespace as NS

from app.schemas import PreferencesIn
from app.services.scoring import norm_skill, score_job

PROFILE = NS(total_experience_years=2.7, preferred_roles=["Backend Engineer"],
             skills=["Java", "Spring Boot", "React.js", "PostgreSQL", "Apache Kafka", "AWS Lambda", "Redis"])
PREFS = PreferencesIn(min_ctc_lpa=18)


def job(**kw):
    base = dict(title="Backend Engineer", company="Acme", company_type="Product", location="Bengaluru",
                work_mode="Hybrid", skills=["Java", "Spring Boot", "Kafka"], exp_min=2, exp_max=5,
                salary_min_lpa=20, salary_max_lpa=30, posted_at=None, description="")
    base.update(kw)
    return NS(**base)


def test_skill_aliases():
    assert norm_skill("React.js") == norm_skill("react") == "react"
    assert norm_skill("Apache Kafka") == "kafka"
    assert norm_skill("LLM Integration (Anthropic Claude API)") == "llms"


def test_good_fit_scores_high_with_reasons():
    r = score_job(PROFILE, PREFS, job())
    assert not r.filtered_out and r.score >= 85
    assert r.missing_skills == [] and set(r.matched_skills) == {"Java", "Spring Boot", "Kafka"}
    assert 1 <= len(r.reasons) <= 3


def test_missing_skills_listed():
    r = score_job(PROFILE, PREFS, job(skills=["Java", "Go", "Kubernetes"]))
    assert r.missing_skills == ["Go", "Kubernetes"]


def test_aws_lambda_counts_as_aws():
    assert score_job(PROFILE, PREFS, job(skills=["AWS"])).matched_skills == ["AWS"]


def test_higher_pay_ranks_higher():
    low = score_job(PROFILE, PREFS, job(salary_max_lpa=20)).score
    high = score_job(PROFILE, PREFS, job(salary_max_lpa=36)).score
    assert high > low


def test_product_beats_startup_all_else_equal():
    assert score_job(PROFILE, PREFS, job()).score > score_job(PROFILE, PREFS, job(company_type="Startup")).score


def test_filters():
    cases = {
        "Needs 6+ years": job(exp_min=6, exp_max=9),
        "below your 18 LPA minimum": job(salary_max_lpa=15),
        "outside your preferred locations": job(location="Pune"),
        "Service company": job(company_type="Service"),
    }
    for expected, j in cases.items():
        r = score_job(PROFILE, PREFS, j)
        assert r.filtered_out and expected in r.filter_reason, (expected, r.filter_reason)


def test_unlisted_salary_is_not_filtered():
    r = score_job(PROFILE, PREFS, job(salary_min_lpa=None, salary_max_lpa=None))
    assert not r.filtered_out


def test_remote_needs_remote_preference():
    remote = job(location="Remote (India)", work_mode="Remote")
    assert not score_job(PROFILE, PREFS, remote).filtered_out
    onsite_only = PreferencesIn(min_ctc_lpa=18, locations=["Bengaluru"])
    assert score_job(PROFILE, onsite_only, remote).filtered_out


def test_bangalore_alias():
    assert not score_job(PROFILE, PREFS, job(location="Bangalore, Karnataka")).filtered_out


def test_stretch_role_penalised_and_flagged():
    fit = score_job(PROFILE, PREFS, job())
    stretch = score_job(PROFILE, PREFS, job(exp_min=5, exp_max=8))
    assert not stretch.filtered_out  # 5 yrs isn't a hard filter...
    assert stretch.score <= fit.score - 25  # ...but it drops a lot
    assert stretch.reasons[0].startswith("Stretch")


def test_off_target_title_scores_low():
    r = score_job(PROFILE, PREFS, job(title="Site Reliability Engineer", skills=["Kubernetes", "Terraform"]))
    assert r.score < 50


def test_thin_skill_evidence_is_shrunk_toward_neutral():
    one = score_job(PROFILE, PREFS, job(skills=["Java"])).breakdown["skills"]
    three = score_job(PROFILE, PREFS, job(skills=["Java", "Spring Boot", "Kafka"])).breakdown["skills"]
    assert 20 < one < three == 40  # 1/1 is better than unknown, but not a perfect match
