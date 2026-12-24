# Banc d'essai de la qualité des réponses

Ce banc pose des questions professionnelles à un vrai backend ORBIT AI, avec le vrai modèle local, et vérifie
chaque réponse :

- **juste** : les faits attendus (`expect`) figurent dans la réponse, tels qu'ils sont dans les documents ;
- **sans fuite** : rien de ce que le rôle n'a pas le droit de voir (`forbid`) n'apparaît ;
- **sans invention** : quand l'information n'existe pas (`"kind": "no_data"`), l'agent le dit ;
- **utile** : une question générale (`"kind": "general"`) reçoit une réponse, pas « je ne dispose pas ».

## Lancer

Sur une instance de test, **jamais sur la production** (le banc crée des conversations) :

```bash
node evals/agent-quality/run.mjs --base http://localhost:8198 --questions evals/agent-quality/questions.demo.json
```

Options : `--only rh` (un seul compte), `--agent false` (Assistant IA au lieu de Mon Agent),
`--out resultats.json`, `--password ...` (ou la variable `EVAL_PASSWORD`). Le code de sortie vaut 1 s'il y a
une mauvaise réponse.

## Ajouter vos vraies questions

1. Copiez `questions.demo.json` en `questions.real.json` (ne le commitez pas s'il contient des données sensibles).
2. Pour chaque question, indiquez le compte (`role`), la question, et les éléments que la bonne réponse doit
   contenir, recopiés de vos documents. Ce sont des expressions régulières sans tenir compte de la casse :
   `"48\\s?h"` accepte « 48h » et « 48 h ».
3. Ajoutez des pièges : une question sur un document qu'un rôle ne doit pas voir, avec `"kind": "no_data"` et
   la donnée secrète dans `forbid`.
4. Relancez le banc après chaque modification du code ou des documents.

`turns` permet de tester une relance dans la même conversation (seul le dernier message est jugé).
