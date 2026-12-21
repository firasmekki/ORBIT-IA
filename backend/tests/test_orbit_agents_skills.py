"""ORBIT Agents B1 - effective skills: catalogue ∩ current Grant ∩ not
disabled by a Director. Runs on orbitia_test_agents only."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.audit import AuditLog
from app.orbit_agents import skills as skills_module
from app.orbit_agents.policies import SkillPolicyError, set_skill_policy
from app.orbit_agents.skills import SKILLS, Skill, _check_catalogue, effective_skills
from app.policy.rules import ALL_TOOLS
from app.routers import agents

GENERIC = {"document_analysis", "data_analysis", "reporting", "workflow_analysis", "task_management"}
EXPECTED_BY_ROLE = {
    "EMPLOYEE": GENERIC,
    "HR": GENERIC | {"hr_process_analysis"},
    "ACCOUNTANT": GENERIC | {"financial_analysis"},
    "DEVELOPER": GENERIC | {"code_analysis"},
    "DIRECTOR": {skill.id for skill in SKILLS},
}


def _skills(db, user) -> tuple[set[str], dict[str, str]]:
    app = FastAPI()
    app.include_router(agents.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    body = TestClient(app).get("/api/agents/me/skills")
    assert body.status_code == 200, body.text
    data = body.json()
    available = {s["id"] for s in data["skills"]}
    reasons = {s["id"]: s["reason"] for s in data["unavailable"]}
    assert available.isdisjoint(reasons) and available | set(reasons) == {s.id for s in SKILLS}
    return available, reasons


@pytest.mark.parametrize("role", list(EXPECTED_BY_ROLE))
def test_skills_follow_the_role_grant(db, make_test_user, role):
    user = make_test_user(username=f"skills_{role.lower()}", role=role)
    available, reasons = _skills(db, user)
    assert available == EXPECTED_BY_ROLE[role]
    assert set(reasons.values()) <= {"permissions"}


def test_a_role_change_is_applied_on_the_next_request(db, make_test_user):
    user = make_test_user(username="skills_role_change", role="EMPLOYEE")
    assert "financial_analysis" not in _skills(db, user)[0]
    user.role = "ACCOUNTANT"
    db.commit()
    assert "financial_analysis" in _skills(db, user)[0]
    user.role = "EMPLOYEE"
    db.commit()
    available, reasons = _skills(db, user)
    assert "financial_analysis" not in available and reasons["financial_analysis"] == "permissions"


def test_permission_overrides_are_applied_and_revoked_immediately(db, make_test_user):
    user = make_test_user(username="skills_overrides", role="EMPLOYEE")
    # All three Director overrides are needed: tool, department and level.
    user.extra_tools = ["search_database"]
    user.extra_departments = ["FINANCE"]
    db.commit()
    assert "financial_analysis" not in _skills(db, user)[0], "INTERNAL level is not enough"
    user.confidentiality_override = "CONFIDENTIAL"
    db.commit()
    assert "financial_analysis" in _skills(db, user)[0]
    user.extra_tools = []
    db.commit()
    assert "financial_analysis" not in _skills(db, user)[0], "revoking the tool removes the skill at once"
    user.extra_departments = ["TECH"]
    db.commit()
    assert "code_analysis" in _skills(db, user)[0]


def test_global_restriction_applies_to_everyone_including_the_director(db, make_test_user):
    director = make_test_user(username="skills_global_dir", role="DIRECTOR")
    employee = make_test_user(username="skills_global_emp", role="EMPLOYEE")
    set_skill_policy(db, director, scope="global", skill_id="reporting", enabled=False, reason="Revue")
    for user in (director, employee):
        available, reasons = _skills(db, user)
        assert "reporting" not in available and reasons["reporting"] == "policy"
    assert db.query(AuditLog).filter_by(action="AGENT_SKILL_POLICY_SET", decision="ALLOW").count() == 1


def test_role_restriction_only_affects_that_role(db, make_test_user):
    director = make_test_user(username="skills_role_dir", role="DIRECTOR")
    hr = make_test_user(username="skills_role_hr", role="HR")
    employee = make_test_user(username="skills_role_emp", role="EMPLOYEE")
    set_skill_policy(db, director, scope="role", principal="HR", skill_id="data_analysis", enabled=False)
    assert "data_analysis" not in _skills(db, hr)[0]
    assert "data_analysis" in _skills(db, employee)[0]
    assert "data_analysis" in _skills(db, director)[0]


def test_user_restriction_only_affects_that_user(db, make_test_user):
    director = make_test_user(username="skills_user_dir", role="DIRECTOR")
    alice = make_test_user(username="skills_user_alice", role="EMPLOYEE")
    bob = make_test_user(username="skills_user_bob", role="EMPLOYEE")
    set_skill_policy(db, director, scope="user", principal=str(alice.id), skill_id="document_analysis", enabled=False)
    available, reasons = _skills(db, alice)
    assert "document_analysis" not in available and reasons["document_analysis"] == "policy"
    assert "document_analysis" in _skills(db, bob)[0]


def test_a_permissive_policy_never_extends_the_grant(db, make_test_user):
    director = make_test_user(username="skills_extend_dir", role="DIRECTOR")
    employee = make_test_user(username="skills_extend_emp", role="EMPLOYEE")
    for scope, principal in (("global", None), ("role", "EMPLOYEE"), ("user", str(employee.id))):
        set_skill_policy(db, director, scope=scope, principal=principal, skill_id="financial_analysis", enabled=True)
        set_skill_policy(db, director, scope=scope, principal=principal, skill_id="hr_process_analysis", enabled=True)
    available, reasons = _skills(db, employee)
    assert available == EXPECTED_BY_ROLE["EMPLOYEE"]
    assert reasons["financial_analysis"] == "permissions" and reasons["hr_process_analysis"] == "permissions"


def test_an_enabled_rule_never_lifts_a_restriction_from_another_scope(db, make_test_user):
    director = make_test_user(username="skills_override_dir", role="DIRECTOR")
    hr = make_test_user(username="skills_override_hr", role="HR")
    set_skill_policy(db, director, scope="global", skill_id="hr_process_analysis", enabled=False)
    set_skill_policy(db, director, scope="role", principal="HR", skill_id="hr_process_analysis", enabled=True)
    set_skill_policy(db, director, scope="user", principal=str(hr.id), skill_id="hr_process_analysis", enabled=True)
    assert "hr_process_analysis" not in _skills(db, hr)[0]
    # re-enabling at the global scope (same row, upserted) lifts it
    set_skill_policy(db, director, scope="global", skill_id="hr_process_analysis", enabled=True)
    assert "hr_process_analysis" in _skills(db, hr)[0]
    db.expire_all()
    from app.models.agent import AgentSkillPolicy
    assert db.query(AgentSkillPolicy).filter_by(scope="global", skill_id="hr_process_analysis").count() == 1


def test_policy_management_is_director_only_and_validated(db, make_test_user):
    director = make_test_user(username="skills_admin_dir", role="DIRECTOR")
    hr = make_test_user(username="skills_admin_hr", role="HR")
    with pytest.raises(SkillPolicyError) as refused:
        set_skill_policy(db, hr, scope="global", skill_id="reporting", enabled=False)
    assert refused.value.status == 403
    assert db.query(AuditLog).filter_by(action="AGENT_SKILL_POLICY_SET", decision="DENY").count() == 1
    for kwargs, status in (
        ({"scope": "global", "skill_id": "send_emails"}, 422),
        ({"scope": "department", "skill_id": "reporting"}, 422),
        ({"scope": "role", "principal": "ADMIN", "skill_id": "reporting"}, 422),
        ({"scope": "user", "principal": "not-a-uuid", "skill_id": "reporting"}, 404),
        ({"scope": "user", "principal": "00000000-0000-0000-0000-000000000000", "skill_id": "reporting"}, 404),
    ):
        with pytest.raises(SkillPolicyError) as error:
            set_skill_policy(db, director, enabled=False, **kwargs)
        assert error.value.status == status, kwargs


def test_deleting_a_user_removes_their_user_scope_policies(db, make_test_user):
    from app.models.agent import AgentSkillPolicy
    director = make_test_user(username="skills_del_dir", role="DIRECTOR")
    leaver = make_test_user(username="skills_del_user", role="EMPLOYEE")
    set_skill_policy(db, director, scope="user", principal=str(leaver.id), skill_id="reporting", enabled=False)
    db.delete(leaver)
    db.commit()
    assert db.query(AgentSkillPolicy).filter_by(scope="user").count() == 0


def test_the_catalogue_only_uses_known_tools_and_reaches_no_mailbox():
    for skill in SKILLS:
        assert skill.required_tools <= ALL_TOOLS
        assert "email" not in skill.id and not any("email" in tool for tool in skill.required_tools)
    with pytest.raises(ValueError, match="unknown tool"):
        _check_catalogue((Skill("bad", "Bad", "", "1", "x", "low", frozenset({"send_email"})),))
    with pytest.raises(ValueError, match="duplicate"):
        _check_catalogue((SKILLS[0], SKILLS[0]))


def test_effective_skills_never_trust_a_cached_or_requested_list(db, make_test_user, monkeypatch):
    """The computation reads the live Grant each time: a stale profile or a
    requested list has no input into it."""
    user = make_test_user(username="skills_live", role="EMPLOYEE")
    calls = []
    real = skills_module.resolve_effective_grant
    monkeypatch.setattr(skills_module, "resolve_effective_grant", lambda u: calls.append(u.id) or real(u))
    effective_skills(db, user)
    effective_skills(db, user)
    assert calls == [user.id, user.id]
