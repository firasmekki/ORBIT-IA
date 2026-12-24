"""Dynamic skills: reusable capabilities of the one personal agent.

A skill is NOT a department agent and grants nothing. It only declares what
it needs from the employee's existing permissions:

- `required_tools`: MCP tools of the existing catalogue (policy.rules) that
  the employee's Grant must contain - all of them;
- `departments_any`: if set, the Grant must cover at least one of these
  departments (as the documents router and the RAG filter already require);
- `min_confidentiality`: if set, the Grant's highest level must reach it.

    effective = registered (active) ∩ allowed by the current Grant
                ∩ not disabled by a Director policy

The Grant is always `resolve_effective_grant(user)`, recomputed on every
call: a role change or a revoked override applies immediately. Director
policies can only remove a skill (AgentSkillPolicy, enabled = false).
No skill reaches a mailbox: email access stays per account
(policy.email_access) and is not a skill.
"""
from dataclasses import dataclass, field

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.agent import GLOBAL_PRINCIPAL, AgentProfile, AgentSkillPolicy
from app.models.document import CONFIDENTIALITY_RANK, DEPARTMENTS
from app.policy.rules import ALL_TOOLS, Grant, resolve_effective_grant

SENSITIVITY_LEVELS = ("low", "internal", "confidential")
SKILL_STATUSES = ("active", "disabled")


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    description: str
    version: str
    category: str
    sensitivity: str
    required_tools: frozenset[str]
    departments_any: frozenset[str] = frozenset()
    min_confidentiality: str | None = None
    status: str = "active"
    metadata: dict = field(default_factory=dict, hash=False, compare=False)

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "description": self.description, "version": self.version,
                "category": self.category, "sensitivity": self.sensitivity, "requires": self.requirements()}

    def requirements(self) -> dict:
        """What the employee's Grant must contain - shown on the skill card."""
        return {"tools": sorted(self.required_tools), "departments_any": sorted(self.departments_any),
                "min_confidentiality": self.min_confidentiality}


# The catalogue of this application version. Add a skill here; never give
# one a tool that is not in policy.rules.ALL_TOOLS (checked at import).
SKILLS: tuple[Skill, ...] = (
    Skill("document_analysis", "Analyse de documents",
          "Rechercher, lire et analyser les documents auxquels l'employé a accès.",
          "1.0", "documents", "internal",
          frozenset({"search_documents", "get_document", "get_document_section"})),
    Skill("data_analysis", "Analyse de données",
          "Lire des tableaux autorisés et en tirer des graphiques et indicateurs.",
          "1.0", "data", "internal",
          frozenset({"read_spreadsheet_data", "generate_chart"})),
    Skill("reporting", "Rédaction de rapports",
          "Assembler un rapport à partir de documents et de données autorisés.",
          "1.0", "documents", "internal",
          frozenset({"search_documents", "get_document", "generate_chart"})),
    Skill("workflow_analysis", "Analyse de processus",
          "Décrire et comparer des procédures à partir des documents accessibles.",
          "1.0", "process", "internal",
          frozenset({"search_documents", "list_documents"})),
    Skill("task_management", "Organisation du travail",
          "Structurer une mission en étapes ; aucune action externe n'est exécutée.",
          "1.0", "organisation", "low",
          frozenset()),
    Skill("code_analysis", "Analyse de code",
          "Rechercher et expliquer du code ou de la documentation technique accessible.",
          "1.0", "technique", "internal",
          frozenset({"search_document_text", "search_keyword", "get_document"}),
          departments_any=frozenset({"TECH"})),
    Skill("financial_analysis", "Analyse financière",
          "Analyser des données financières autorisées (base financière et tableaux).",
          "1.0", "finance", "confidential",
          frozenset({"search_database", "read_spreadsheet_data"}),
          departments_any=frozenset({"FINANCE"}), min_confidentiality="CONFIDENTIAL"),
    Skill("hr_process_analysis", "Analyse de processus RH",
          "Analyser des procédures et documents RH accessibles, sans décision sur une personne.",
          "1.0", "rh", "confidential",
          frozenset({"search_documents", "get_document"}),
          departments_any=frozenset({"HR"}), min_confidentiality="CONFIDENTIAL"),
)

SKILLS_BY_ID: dict[str, Skill] = {skill.id: skill for skill in SKILLS}


def _check_catalogue(skills=SKILLS) -> None:
    """Refuse at import a catalogue that would reference anything the policy
    layer does not know (explicit checks: they must survive python -O)."""
    ids = [skill.id for skill in skills]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate skill id")
    for skill in skills:
        if not skill.required_tools <= ALL_TOOLS:
            raise ValueError(f"{skill.id}: unknown tool")
        if not skill.departments_any <= set(DEPARTMENTS):
            raise ValueError(f"{skill.id}: unknown department")
        if skill.min_confidentiality not in (None, *CONFIDENTIALITY_RANK):
            raise ValueError(f"{skill.id}: unknown confidentiality level")
        if skill.sensitivity not in SENSITIVITY_LEVELS or skill.status not in SKILL_STATUSES:
            raise ValueError(f"{skill.id}: unknown sensitivity or status")


_check_catalogue()


def allowed_by_grant(skill: Skill, grant: Grant | None) -> bool:
    """Only compares the skill's declared needs with the existing Grant."""
    if grant is None or skill.status != "active":
        return False
    if not skill.required_tools <= grant.tools:
        return False
    if skill.departments_any and not (skill.departments_any & grant.departments):
        return False
    if skill.min_confidentiality and grant.max_level_rank < CONFIDENTIALITY_RANK[skill.min_confidentiality]:
        return False
    return True


def disabled_by_policy(db: Session, user) -> set[str]:
    """Skill ids a Director disabled for this user at any matching scope."""
    rows = db.scalars(select(AgentSkillPolicy.skill_id).where(
        AgentSkillPolicy.enabled.is_(False),
        or_((AgentSkillPolicy.scope == "global") & (AgentSkillPolicy.principal == GLOBAL_PRINCIPAL),
            (AgentSkillPolicy.scope == "role") & (AgentSkillPolicy.principal == user.role),
            (AgentSkillPolicy.scope == "user") & (AgentSkillPolicy.target_user_id == user.id)),
    )).all()
    return set(rows)


def effective_skills(db: Session, user, profile: AgentProfile | None = None) -> dict:
    """{"skills": [...available], "unavailable": [{"id", "reason"}]} for this
    user, from the current Grant and policies - never from client input or a
    cached profile value. A suspended agent has no skill."""
    grant = resolve_effective_grant(user)
    disabled = disabled_by_policy(db, user)
    suspended = profile is not None and profile.status != "active"
    available, unavailable = [], []
    for skill in SKILLS:
        if suspended:
            reason = "agent_suspended"
        elif skill.status != "active":
            reason = "catalogue"
        elif not allowed_by_grant(skill, grant):
            reason = "permissions"
        elif skill.id in disabled:
            reason = "policy"
        else:
            available.append(skill.public())
            continue
        unavailable.append({**skill.public(), "reason": reason})
    return {"skills": available, "unavailable": unavailable}
