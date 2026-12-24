# ORBIT Agents — un collègue numérique par collaborateur

Un seul moteur partagé (le Qwen local, les outils MCP, le RAG, le Grant) et,
pour chaque collaborateur, un agent personnel : son contexte, ses compétences
effectives, sa mémoire validée, ses missions et ses processus.

## Règle fondamentale

```
compétences effectives = catalogue ∩ Grant actuel ∩ restrictions du Directeur
```

Recalculées à chaque appel depuis `resolve_effective_grant(user)`. Le modèle ne
décide jamais d'une autorisation ; une restriction ne peut que retirer une
compétence ; une mémoire, un plan ou un processus ne donnent aucun droit.

## Modules (backend/app/orbit_agents)

| Module | Rôle |
|---|---|
| `skills.py` (B1) | catalogue versionné, calcul des compétences effectives |
| `profiles.py` (B1-B2) | profil unique par collaborateur, création idempotente, suspension (Directeur) |
| `policies.py` (B1) | restrictions globales / par rôle / par utilisateur |
| `memory.py` (B3) | Proposer → Revoir → Valider → Stocker → Réutiliser, versions, pgvector |
| `missions.py` (B4) | plan proposé par le modèle, validé par le propriétaire, file PostgreSQL |
| `playbooks.py` (B5) | processus proposés après missions récurrentes, validés par le propriétaire |
| `chat.py` (B6) | mode Agent du chat existant : contexte, propositions de mémoire, plans |
| `model_router.py` (B6) | modèle local uniquement ; jamais de repli cloud |

Routes : `routers/agents.py` (tout sous `/api/agents/me`, aucun identifiant
d'utilisateur) et `routers/agents_admin.py` (`/api/admin/agents`, rôle
Directeur, états et comptages uniquement).

## Tables

`agent_profiles` (+ colonne `job_title`), `agent_skill_policies`,
`agent_memories`, `agent_memory_versions` (texte + embedding), `agent_missions`,
`agent_mission_events`, `agent_playbooks`. Créées par `bootstrap_schema`
(`create_all`) ; la colonne ajoutée l'est par `ALTER TABLE … ADD COLUMN IF NOT
EXISTS`. Toutes dépendent de `users` en `ON DELETE CASCADE`.

## Mémoire (B3)

- L'agent ne peut que **proposer** (« Retiens que… » dans le chat en mode Agent).
  Une proposition n'est jamais lue par le modèle avant validation.
- Le propriétaire valide (éventuellement corrigée), refuse, modifie (nouvelle
  version), supprime. Un texte refusé n'est jamais reproposé.
- Strictement privée : la mémoire d'autrui répond 404, Directeur compris. Le
  journal d'audit enregistre identifiants, catégories et versions, jamais le texte.
- Embeddings : modèle d'embedding existant ; s'il est indisponible, la mémoire
  est stockée et la recherche se fait par mots.

## Missions (B4)

`draft → (approbation du propriétaire) → queued → running → completed / failed / cancelled`

- Plan proposé par Qwen sous schéma JSON contraint aux compétences effectives,
  revalidé côté serveur ; approbation uniquement par `POST …/approve`.
- File = PostgreSQL : `FOR UPDATE SKIP LOCKED`, bail de 15 min, reprise après
  interruption (bail expiré), 3 tentatives au plus, écriture du résultat
  uniquement par le détenteur du bail, clé d'idempotence par utilisateur.
- À l'exécution : compétences revérifiées (une révocation arrête la mission),
  lecture via `search_documents` avec un jeton MCP issu du Grant actuel, synthèse
  par le modèle local, chiffres non justifiés retirés (`grounding`).
- Priorité aux conversations : le worker ne démarre rien pendant un tour de chat.
- Aucune action externe.

## Processus (B5)

Après au moins deux missions terminées semblables (mêmes compétences, titres
proches), l'agent propose un processus ; seul un processus validé est
réutilisable, et ses compétences sont revérifiées à chaque réutilisation.

## Chat (B6)

`POST /api/chat` avec `agent: true` : le même tour (mêmes outils, même RAG,
même grounding) avec le contexte du propriétaire en message système marqué
« données ». Un agent suspendu refuse le mode Agent avant toute écriture.

## Interface

`/agent` (« Mon Agent ») : vue d'ensemble (contexte, compétences),
conversation, missions, mémoire, processus, activité. `/settings#agents`
(Directeur) : restrictions, suspension, statistiques agrégées.

## Tests

`backend/tests/test_orbit_agents_registry.py`, `test_orbit_agents_skills.py`,
`test_orbit_agents_b2_b7.py` sur `orbitia_test_agents` (voir
`docs/test-databases.md`) ; `frontend/tests/orbitAgents.test.mjs`.

## Limites de cette version

- Une mission lit les documents par `search_documents` puis rédige en un appel
  au modèle ; les étapes du plan guident la rédaction, elles ne sont pas
  exécutées outil par outil.
- Aucun client cloud : le routeur de modèle refuse toute demande cloud.
- Le résultat d'une mission n'est pas diffusé en flux (le chat principal l'est
  sur la branche de latence).
