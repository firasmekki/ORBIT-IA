# Comptes email personnels

## Partage contrôlé par compte

Les comptes email restent privés par défaut. Le propriétaire peut activer ou retirer son consentement depuis **Connectivité → Comptes email accessibles**. Dans **Administration → Permissions**, un directeur choisit un compte précis, puis attribue au rôle ou à l’utilisateur les droits `email.account.list`, `email.search`, `email.read` et `email.summarize`. Les consultations, changements et révocations sont inscrits dans `audit_logs` sans le contenu des messages ni les secrets.

Pour un compte administré par l’organisation, le directeur peut le désigner explicitement comme tel dans Permissions; cela permet l’attribution des droits sans consentement individuel, conformément à la politique interne. Cette désignation ne change pas les autorisations accordées chez Google, Microsoft ou le serveur IMAP : ORBIT ne peut lire qu’une boîte déjà connectée et consentie par son fournisseur.

Les tables `email_account_sharing`, `email_access_grants` et `email_access_suspensions` sont ajoutées par `Base.metadata.create_all` de façon additive et idempotente. La nouvelle table de suspension est importée par le bootstrap de schéma avant `create_all`; elle ne nécessite pas d'`ALTER TABLE` sur les tables existantes. Au déploiement, le démarrage normal de l'application exécute ce bootstrap sur la base configurée. Aucune donnée existante n’est supprimée; les comptes déjà connectés n’ont pas de partage implicite.

ORBIT prend en charge les connexions individuelles suivantes :

| Fournisseur | Parcours | Accès |
|---|---|---|
| Gmail / Google Workspace | OAuth 2.0 + PKCE, Gmail API | `gmail.readonly` |
| Outlook / Hotmail / Microsoft 365 | OAuth 2.0 + PKCE, Microsoft Graph | `Mail.Read` délégué |
| Autre compte | IMAP avec mot de passe ou mot de passe d’application | TLS implicite sur 993 ou STARTTLS sur 143 |
| Yahoo Mail | Désactivé | En attente d’accès développeur `mail-r` |

Les comptes restent privés à leur propriétaire par défaut. Le propriétaire peut autoriser le partage d'un compte personnel; un directeur peut gérer les droits d'un compte organisationnel après confirmation protégée. L'accès délégué est limité au compte et aux permissions accordées. Les lectures, résumés et révocations sont revalidés côté backend. Les lectures de messages et la finalisation des changements de droits se synchronisent avec un verrou PostgreSQL par compte, y compris entre workers ; l'attente de ce verrou est bornée (`lock_timeout` local à la transaction). Une route de lecture vérifie les droits avant d'attendre le verrou, à nouveau sous le verrou, puis après la réponse du fournisseur : un résultat obtenu alors qu'une suspension a été enregistrée n'est jamais renvoyé. La liste des comptes et l'historique du chat lisent l'état validé en requêtes groupées, sans verrou ni connexion par compte.

Le chat n'envoie les corps d'email qu'au modèle Qwen local configuré sur `http://host.docker.internal:8096`. Dans Compose, ce nom est explicitement associé à `host-gateway`; avant chaque résumé, le backend vérifie la correspondance `/etc/hosts` et DNS, épingle l'IP validée pour `/v1/models` et la génération, refuse les redirections et exige l'identifiant exact du modèle. Si cette configuration n'est pas disponible, les métadonnées du fournisseur restent visibles et le résumé échoue fermé.

## Sécurité IMAP

Le formulaire teste la connexion avant d’enregistrer le compte. Les identifiants sont chiffrés avec `EMAIL_TOKEN_ENCRYPTION_KEY`, liés à l’identifiant de connexion et au propriétaire, et ne sont pas retournés par les API.

Le transport IMAP effectue uniquement login, EXAMINE, UID SEARCH, UID FETCH avec BODY.PEEK et logout. Il n’expose aucune commande d’écriture ou SMTP : la classe `ReadOnlyIMAP4` refuse, avant tout envoi, toute autre commande (STORE, EXPUNGE, DELETE, MOVE, COPY, APPEND, SELECT en écriture…). Les valeurs saisies (texte, expéditeur, identifiants) contenant un caractère de contrôle (CR, LF, NUL…) sont refusées, jamais nettoyées, à l'API puis dans l'adaptateur. Les valeurs de recherche ne figurent jamais dans la ligne de commande : elles sont transmises en littéral IMAP (`{n}`) ; une valeur non ASCII est envoyée en UTF-8 avec `CHARSET UTF-8`, et un serveur qui le refuse produit l'erreur « recherche IMAP » dédiée, jamais une erreur de jeton. Les certificats TLS sont vérifiés. Les noms d’hôte sont résolus puis chaque adresse est filtrée avant d’ouvrir une socket directement vers l’adresse validée, ce qui évite une seconde résolution lors de la connexion.

Par défaut, les adresses privées, loopback, link-local et réservées sont bloquées. Un administrateur peut définir `IMAP_INTERNAL_ALLOWED_HOSTS` (noms d’hôte séparés par des virgules) pour les serveurs internes autorisés. Cette autorisation ne désactive pas la validation TLS. Les ports acceptés sont limités à 993 et 143.

## Données historiques

L’ancien connecteur partagé a été retiré des routes, du registre et du parcours agent. Aucune donnée historique n’est supprimée automatiquement. Après sauvegarde et revue, un administrateur peut vérifier puis retirer les anciennes clés `connectivity_email`, `connectivity_secrets` et `connectivity_email_pending_*` de `runtime_settings`, si elles existent.

## Tests

Les tests backend utilisent la base `orbitia_test` et des fournisseurs simulés. Aucun test ne se connecte à une vraie boîte.
# Partage organisationnel des comptes

Un compte personnel reste privé tant que son propriétaire n'a pas donné son consentement. Une désignation comme compte contrôlé par l'organisation est distincte du consentement : un directeur doit confirmer l'action, fournir un motif, et consigner une méthode. `EMAIL_ORGANIZATION_DOMAINS` contient les domaines organisationnels vérifiés, séparés par des virgules; la vérification compare le domaine exact de l'adresse. Pour un serveur IMAP générique sans preuve de domaine, seule une attestation explicite d'un directeur est disponible et sa justification est conservée avec l'acteur et la date. Aucun droit de lecture n'est accordé automatiquement par cette désignation.

Les anciennes désignations sans ces éléments de preuve ne sont pas considérées comme administrées et ne contournent pas le consentement du propriétaire.
# Suspensions d'urgence et reprise des révocations

Une révocation déléguée crée et valide d'abord une ligne dans
`email_access_suspensions`, **sans attendre le verrou du compte** : une lecture
ou un résumé en cours ne retarde donc pas la suspension. Sa présence bloque
immédiatement les lectures déléguées correspondantes (ou tous les délégués pour
un retrait de consentement/d'administration), y compris le résultat d'un appel
fournisseur déjà engagé. Le verrou est ensuite attendu au plus 10 secondes ; la
suppression du droit, le journal d'audit habituel et la levée de la suspension
forment alors une transaction unique. Si le verrou reste occupé (par exemple un
résumé en cours dans le chat), l'API répond `202` « en attente » : la suspension
reste active et la révocation n'est jamais présentée comme terminée. Une erreur
d'audit annule la seconde transaction et laisse la suspension persistante. Le
propriétaire conserve l'accès à sa propre boîte.

Dans Administration → Permissions, un directeur voit les suspensions en attente
sur le compte et peut lancer « Reprendre et réconcilier ». Cette opération
réapplique la révocation voulue, écrit l'audit puis ne lève le refus qu'au commit
réussi. En cas d'erreur, réessayez après restauration du stockage d'audit et
vérifiez que la suspension a disparu et que l'accès délégué est absent. Il
n'existe aucune action de suppression manuelle d'une suspension.

Si la base de permissions/audit est totalement indisponible, l'application ne
peut pas garantir l'écriture du marqueur d'urgence ; l'API signale explicitement
que la suspension n'a pas été confirmée. Les routes email doivent alors échouer
si elles ne peuvent pas interroger la base et établir l'autorisation. Rétablir
d'abord la base, puis répéter la révocation et confirmer l'état final dans
Administration → Permissions. Une erreur de persistance partielle du marqueur
doit être traitée comme une révocation non confirmée : les droits existants
peuvent rester actifs jusqu'à ce qu'un marqueur durable soit visible.
