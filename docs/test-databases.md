# Bases de test PostgreSQL

Les tests backend vident leurs tables (`TRUNCATE … RESTART IDENTITY CASCADE`)
après chaque test (`backend/tests/conftest.py`). Ils ne doivent donc jamais
viser la base applicative `orbitia` (voir `INCIDENTS.md`).

| Base | Usage | Propriétaire | Accès `CONNECT` |
|---|---|---|---|
| `orbitia` | application (ne jamais tester dessus) | `orbitia` | `orbitia`, `orbitia_app` |
| `orbitia_test` | suite backend actuelle | `orbitia_test` | `orbitia_test` uniquement |
| `orbitia_test_agents` | tests ORBIT Agents (worktree dédié) | `orbitia_test` | `orbitia_test` uniquement |

Le rôle `orbitia_test` n'a aucun droit de connexion à `orbitia` : une URL
erronée échoue à la connexion. `orbitia_app` n'a pas accès aux bases de test.
`PUBLIC` n'a que `TEMP` sur les bases de test (pas `CONNECT`).

## Connexion

Depuis un conteneur du réseau Compose `orbitia_default` :

```
TEST_DATABASE_URL=postgresql+psycopg://orbitia_test:orbitia_test@postgres:5432/orbitia_test_agents
```

`conftest.py` copie `TEST_DATABASE_URL` dans `DATABASE_URL` avant d'importer
l'application et refuse de démarrer si le nom de la base ne commence pas par
`orbitia_test`. Fixer aussi explicitement `DATABASE_URL` et
`MIGRATION_DATABASE_URL` sur la même base de test : aucune variable ambiante
(par exemple celles de Compose) ne doit pouvoir pointer ailleurs.

Les tests se lancent dans un conteneur jetable (`docker run --rm`), le dossier
`backend` du worktree monté en lecture seule sur `/app` avec `PYTHONPATH=/app`.
Ne jamais lancer `docker compose` depuis un worktree : le projet Compose
s'appelle `orbitia` et viserait la stack en service. Avant chaque exécution,
vérifier que les trois URL désignent la même base de test et que
`select current_database()` la confirme. Une base de test ne doit servir qu'à
une seule suite à la fois (le `TRUNCATE` d'une suite efface les données de
l'autre) : la suite ORBIT Agents utilise `orbitia_test_agents`, la suite
actuelle `orbitia_test`.

## Création (déjà réalisée le 2026-10-30)

En superutilisateur `orbitia`, dans le conteneur PostgreSQL, comme
`backend/tests/setup_test_role.sql` le fait pour `orbitia_test` :

```sql
CREATE DATABASE orbitia_test_agents OWNER orbitia_test;
REVOKE CONNECT ON DATABASE orbitia_test_agents FROM PUBLIC;
GRANT CONNECT ON DATABASE orbitia_test_agents TO orbitia_test;
\c orbitia_test_agents
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;
```

Les tables sont créées par `bootstrap_schema` au premier lancement des tests.

## Nettoyage

- Entre deux tests : automatique (`TRUNCATE` du fixture `db` de `conftest.py`).
- Remise à zéro complète de `orbitia_test_agents` uniquement, suite arrêtée :

```sql
-- connecté à orbitia_test_agents, en orbitia_test
DROP SCHEMA public CASCADE;
CREATE SCHEMA public AUTHORIZATION orbitia_test;
-- puis, en superutilisateur orbitia dans orbitia_test_agents :
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;
```

- Suppression définitive (fin du chantier ORBIT Agents), en superutilisateur
  `orbitia` connecté à `postgres` :

```sql
DROP DATABASE orbitia_test_agents;
```

Avant chacune de ces commandes, vérifier le nom de la base dans la commande
elle-même (`\conninfo`, `select current_database()`). Ces commandes ne
s'appliquent jamais à `orbitia` ni à `orbitia_test`.
