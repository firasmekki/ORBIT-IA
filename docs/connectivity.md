# Connectivité ORBIT AI

## Connecteurs

- **Comptes email personnels** : Gmail et Outlook se connectent avec OAuth et leurs API officielles, en lecture seule. Les autres fournisseurs compatibles peuvent être ajoutés par IMAP individuel dans la section Comptes email. Yahoo reste désactivé.
- **Recherche Web** : conserve son panneau de réglages administrateur et ses quotas.

La page Connectivité ne propose plus de boîte partagée IMAP/SMTP. Les anciennes routes de configuration, recherche, lecture et envoi ont été retirées; l'ancien module SMTP n'est plus chargé par l'application. Les clés de configuration et valeurs historiques éventuellement présentes dans `runtime_settings` ne sont pas effacées par cette modification.

## IMAP individuel

Le formulaire prend en charge TLS implicite sur le port 993 et STARTTLS obligatoire sur le port 143. La création teste la connexion avant d'enregistrer l'entrée dans `email_connections`. Les identifiants sont chiffrés avec `EMAIL_TOKEN_ENCRYPTION_KEY` (même mécanisme Fernet et même contexte utilisateur/connexion que les jetons OAuth).

Le transport n'implémente que login, EXAMINE, UID SEARCH, UID FETCH avec BODY.PEEK et logout. Le certificat est vérifié. Les réponses DNS sont contrôlées puis la socket est connectée à une adresse résolue et vérifiée. Les adresses privées, loopback, link-local et réservées sont bloquées par défaut. Un administrateur peut autoriser un nom d'hôte interne avec `IMAP_INTERNAL_ALLOWED_HOSTS`, liste de noms séparés par des virgules. Cette liste autorise les adresses résolues pour ces noms précis; elle ne désactive ni TLS ni la vérification du certificat.

La recherche et la lecture IMAP sont proposées dans l'interface des comptes personnels. L'automatisation des résumés de comptes IMAP et le partage administré par rôles ou utilisateurs ne sont pas encore disponibles. Les comptes IMAP restent privés à leur propriétaire.

## Permissions et données historiques

Gmail, Outlook et IMAP sont isolés par le propriétaire dans les routes de comptes. La gestion des droits RH/utilisateurs par compte n'est pas encore fournie. Aucune permission de partage n'est accordée implicitement.

Les paramètres historiques du connecteur partagé (y compris un secret chiffré) ne sont pas automatiquement supprimés. Après sauvegarde et revue par l'administrateur, les clés `connectivity_email`, `connectivity_secrets` et les clés `connectivity_email_pending_*` de `runtime_settings` peuvent être retirées explicitement si elles existent. Aucune migration destructive n'est exécutée ici.

## Vérification

Les tests backend associés utilisent `orbitia_test` et des faux clients IMAP. Aucun test ne contacte une vraie boîte email.
