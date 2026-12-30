# Déploiement Windows : IIS + ARR + NSSM

Architecture cible :

```
Client HTTPS
   │
   ▼
IIS (443, certificat TLS)  ── /media/ (statique, sauf bons/) ──► backend\media
   │  Reverse proxy (ARR, Host préservé, X-Forwarded-Proto: https)
   ▼
Waitress 127.0.0.1:8000 (service NSSM <Prefix>-Web)   ──► Django (config.settings.prod)
                                                   ──► SQL Server + Redis
Celery worker (service NSSM <Prefix>-CeleryWorker) ──► Redis + SQL Server + SNMP
Celery beat   (service NSSM <Prefix>-CeleryBeat)
```

## Prérequis serveur

- Windows Server avec rôle **IIS** (Web Server).
- **URL Rewrite 2.x** et **Application Request Routing (ARR) 3.x** installés.
- **NSSM** téléchargé (ex. `C:\Tools\nssm\nssm.exe`, ajouté au `PATH` ou passé via `-Nssm`).
- Python 3.12 avec virtualenv dans `<Projet>\.venv`.
- **ODBC Driver 18 for SQL Server**, SQL Server, Redis accessibles.
- **Outils en ligne de commande SQL Server** (`sqlcmd`) pour les sauvegardes.
- Pour les PDF : Edge ou Chrome installé (impression headless de la page HTML).
- Droits administrateur pour exécuter les scripts.

## 1. Préparer l'application

Depuis la racine du projet (PowerShell) :

```powershell
# Installation reproductible avec vérification des hashes (requirements/lock.txt)
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements\lock.txt

# Après modification de requirements\base.txt, régénérer le lockfile :
#   .\.venv\Scripts\pip-compile.exe --generate-hashes --allow-unsafe --strip-extras `
#       --output-file requirements\lock.txt requirements\base.txt

# Copier .env.example vers .env et renseigner les valeurs de production
# (DJANGO_SECRET_KEY >= 50 caractères, DJANGO_ALLOWED_HOSTS,
#  CSRF_TRUSTED_ORIGINS=https://<hôte>, ADMIN_ALLOWED_NETWORKS=<CIDR admin>,
#  API_DOCS_ENABLED=False, MSSQL_*, REDIS_URL,
#  SNMP_DEFAULT_COMMUNITY, SENTRY_DSN optionnel, etc.)

cd backend
..\.venv\Scripts\python.exe manage.py migrate --settings=config.settings.prod
..\.venv\Scripts\python.exe manage.py collectstatic --noinput --settings=config.settings.prod
..\.venv\Scripts\python.exe manage.py createsuperuser --settings=config.settings.prod
..\.venv\Scripts\python.exe manage.py check --deploy --settings=config.settings.prod
```

> Le fichier `.env` contient les secrets : restreindre ses ACL NTFS au compte
> des services et aux administrateurs, ne jamais le committer.

## 2. Configurer IIS

```powershell
# En administrateur
.\deploy\windows\configure-iis.ps1
```

Le script :
- active ARR (`proxy enabled=True`, `preserveHostHeader=True`) ;
- autorise la variable serveur `HTTP_X_FORWARDED_PROTO` (nécessaire à la règle URL Rewrite) ;
- copie `deploy\windows\web.config` dans `backend\web.config` (avec sauvegarde si différent).

Ensuite, dans le Gestionnaire IIS (ou via `New-Website`) :
- Créer un **site** dont le chemin physique pointe sur `<Projet>\backend`.
- Ajouter une liaison **HTTPS 443** avec le certificat du serveur et une liaison
  **HTTP 80** (redirigée vers HTTPS par `web.config`).
- Donner au compte du pool d'applications (`IIS AppPool\<pool>`) un droit de
  **lecture** sur `backend\media` (et `backend\staticfiles` si utile).
- Vérifier que le site est démarré.

Le `web.config` fournit :
- redirection 301 HTTP → HTTPS ;
- reverse proxy vers `http://127.0.0.1:8000` pour tout sauf `/media/` ;
- `X-Forwarded-Proto: https` vers Django (indispensable pour `SECURE_SSL_REDIRECT`, cookies `Secure` et CSRF) ;
- `/media/` servi directement par IIS, mais le segment `bons` est masqué
  (`hiddenSegments`) : les bons PDF/HTML ne sont téléchargeables que via les
  endpoints API authentifiés `.../bon-pdf/` ;
- en-têtes de sécurité : `X-Content-Type-Options`, `X-Frame-Options`,
  `Referrer-Policy`, `Permissions-Policy`, `HSTS` (la `Content-Security-Policy`
  est émise par Django via `SECURE_CSP`) ;
- limitation de la taille des requêtes à 10 Mo (`requestLimits`) ;
- suppression de `X-Powered-By` et de l'en-tête `Server` ;
- `/healthz` et `/healthz/` sont proxifiés normalement vers Django.

### Restriction de l'administration et de la documentation

En production (`config.settings.prod`) :

- **Swagger / OpenAPI** (`/api/docs/`, `/api/schema/`) est **désactivé par
  défaut** et renvoie `404`. Pour l'activer explicitement :
  `API_DOCS_ENABLED=True` (à réserver à un accès réseau restreint).
- **`/admin/`** n'est accessible que depuis les réseaux listés dans
  `ADMIN_ALLOWED_NETWORKS` (IP ou CIDR séparés par des virgules, ex.
  `10.0.0.0/8,192.168.1.0/24`). Une valeur vide **ferme complètement**
  l'administration (retour `404`). L'IP cliente est résolue via
  `X-Forwarded-For` en tenant compte de `NUM_PROXIES=1` (IIS + ARR).

## 3. Installer les services NSSM

```powershell
# En administrateur, depuis la racine du projet
.\deploy\windows\install-services.ps1 -Nssm C:\Tools\nssm\nssm.exe
```

Services créés (préfixe `HardwareManagement` par défaut) :
- `HardwareManagement-Web` : `python -m waitress --listen=127.0.0.1:8000 ... config.wsgi:application`
- `HardwareManagement-CeleryWorker` : `python -m celery -A config worker -l info --pool=solo`
- `HardwareManagement-CeleryBeat` : `python -m celery -A config beat -l info`

Chaque service reçoit automatiquement :
- `DJANGO_SETTINGS_MODULE=config.settings.prod` ;
- `LOG_FILE_NAME=web.log` / `worker.log` / `beat.log` (logs tournants séparés
  dans `backend\logs`) ;
- redirection stdout/stderr NSSM vers `backend\logs\*.nssm.out.log` / `.err.log`
  avec rotation 10 Mo / 24 h ;
- redémarrage automatique en cas d'arrêt inattendu.

Options utiles :
```powershell
# Recréer les services après mise à jour de la configuration
.\deploy\windows\install-services.ps1 -Force

# Installer sans démarrer
.\deploy\windows\install-services.ps1 -NoStart

# Compte de service dédié (recommandé en production)
.\deploy\windows\install-services.ps1 -Account "DOMAIN\svc_hardware" -AccountPassword "..."
```

Désinstallation :
```powershell
.\deploy\windows\uninstall-services.ps1 -Nssm C:\Tools\nssm\nssm.exe
```

## 4. Vérifier

```powershell
Get-Service HardwareManagement-Web, HardwareManagement-CeleryWorker, HardwareManagement-CeleryBeat

# Directement sur Waitress
Invoke-WebRequest http://127.0.0.1:8000/healthz/ -UseBasicParsing

# Via IIS (doit renvoyer 200 avec status ok et les checks database/cache)
Invoke-WebRequest https://<hôte>/healthz/ -UseBasicParsing

# En-têtes de sécurité
curl.exe -I https://<hôte>/healthz/

# Logs
Get-Content backend\logs\web.log -Tail 50
Get-Content backend\logs\worker.log -Tail 50
Get-Content backend\logs\beat.log -Tail 50
```

Sonde IIS / supervision : `GET https://<hôte>/healthz/` → `200` si OK,
`503` si base de données ou Redis est indisponible.

## 5. Mise à jour de l'application

```powershell
# Arrêter les services
Stop-Service HardwareManagement-Web, HardwareManagement-CeleryWorker, HardwareManagement-CeleryBeat

# Récupérer le code + dépendances (lockfile avec hashes)
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements\lock.txt

# Migrations + statiques
cd backend
..\.venv\Scripts\python.exe manage.py migrate --settings=config.settings.prod
..\.venv\Scripts\python.exe manage.py collectstatic --noinput --settings=config.settings.prod

# Redémarrer
Start-Service HardwareManagement-Web, HardwareManagement-CeleryWorker, HardwareManagement-CeleryBeat
```

## 6. Valider SQL Server et Redis

Le job CI **« Intégration SQL Server + Redis »** (`.github/workflows/ci.yml`)
démarre SQL Server 2022 et Redis 7 puis exécute toute la suite de tests avec
`config.settings.test_integration` (pas SQLite/LocMemCache).

Pour faire la même validation localement ou sur un poste connecté à une cible
de test :

```powershell
# Variables attendues : MSSQL_DB, MSSQL_USER, MSSQL_PASSWORD, MSSQL_HOST,
# MSSQL_PORT, MSSQL_DRIVER, MSSQL_EXTRA_PARAMS, REDIS_URL
# (MSSQL_EXTRA_PARAMS=Encrypt=yes;TrustServerCertificate=yes; si certificat de test)

# Vérification de la configuration (sans connexion)
cd backend
..\.venv\Scripts\python.exe manage.py check --settings=config.settings.test_integration

# Suite complète sur SQL Server + Redis (bases de test créées puis supprimées)
..\.venv\Scripts\python.exe -m pytest --ds=config.settings.test_integration
```

Le backend `config.db.mssql` (utilisé en production et en test d'intégration)
sous-classe `mssql-django` pour corriger un bug de schéma lors du changement de
type d'une clé primaire référencée par un `OneToOneField` (par exemple la
migration `token_blacklist.0008`), qui empêchait une migration complète sur une
base SQL Server vierge.

Sur le serveur de production, valider a minima (`migrate`, `healthz`, login,
création d'une affectation, téléchargement d'un bon PDF, relevé SNMP Celery)
avant d'ouvrir le service aux utilisateurs.

## 7. Sauvegardes

Scripts fournis :

- `backup-sqlserver.ps1` : `BACKUP DATABASE ... WITH CHECKSUM`,
  puis `RESTORE VERIFYONLY` pour vérifier l'archive, purge des `.bak` au-delà
  de `-RetentionDays` (14 jours par défaut). Les paramètres de connexion
  viennent de `.env`/des variables `MSSQL_*` (ou des paramètres `-Server`,
  `-Database`, `-Username`). Le mot de passe est transmis via `SQLCMDPASSWORD`,
  jamais en argument. Options : `-TrustServerCertificate`, `-Compress`.
- `backup-media.ps1` : archive zip horodatée de `backend\media` (anciens bons PDF/HTML ;
  les nouveaux bons sont créés à la demande et ne sont plus stockés),
  purge au-delà de `-RetentionDays`.
- `register-scheduled-tasks.ps1` : crée/mises à jour les tâches planifiées
  Windows :
  - `<Prefix>-BackupSQL` (défaut 01:30) ;
  - `<Prefix>-BackupMedia` (défaut 02:30) ;
  - `<Prefix>-HealthCheck` (toutes les 5 min, voir section 8).
- `unregister-scheduled-tasks.ps1` : supprime ces trois tâches.

Exemple :

```powershell
# En administrateur, depuis la racine du projet
.\deploy\windows\register-scheduled-tasks.ps1 `
    -Account "DOMAIN\svc_hardware" -AccountPassword "..." `
    -TrustServerCertificate `
    -SqlBackupDir "D:\Backups\HardwareManagement\sql" `
    -MediaBackupDir "E:\Backups\HardwareManagement\media"
```

Si `-Account` n'est pas fourni, les tâches s'exécutent en `SYSTEM`. Le compte
d'exécution doit pouvoir lire `.env`, sauvegarder la base (rôle
`db_backupoperator` ou `db_owner` / authentification Windows) et écrire dans
les dossiers de sauvegarde. **Restreindre les ACL NTFS du dossier de
sauvegarde** : les archives media contiennent des documents nominatifs.

Vérifier la restauration (obligatoire avant de considérer les sauvegardes
fiables) :

```powershell
# Vérification d'intégrité
sqlcmd -S <serveur> -E -C -Q "RESTORE VERIFYONLY FROM DISK = N'<chemin>.bak' WITH CHECKSUM;"

# Liste des fichiers logiques puis restauration dans une base de test
sqlcmd -S <serveur> -E -C -Q "RESTORE FILELISTONLY FROM DISK = N'<chemin>.bak';"
sqlcmd -S <serveur> -E -C -Q "RESTORE DATABASE [gestion_parc_it_restore] FROM DISK = N'<chemin>.bak' WITH MOVE 'gestion_parc_it' TO N'<chemin>.mdf', MOVE 'gestion_parc_it_log' TO N'<chemin>.ldf', RECOVERY, REPLACE;"

# Restauration media dans un dossier de test (services arrêtés de préférence)
Expand-Archive -LiteralPath "E:\Backups\HardwareManagement\media\media_<horodatage>.zip" -DestinationPath "D:\TestRestore\media"
```

Penser aussi à sauvegarder dans un coffre sécurisé (hors serveur) le fichier
`.env`, le certificat IIS et le script/paramètres de déploiement.

## 8. Supervision

- **Sonde HTTP** : `GET /healthz/` renvoie `200` si SQL Server et Redis
  répondent, `503` sinon. Elle est utilisable par un outil externe
  (Zabbix/Centreon/PRTG/supervision réseau) ou IIS.
- **Sonde locale + services Windows** : `healthcheck.ps1` vérifie `/healthz/`
  et l'état des services NSSM (`<Prefix>-Web`, `-CeleryWorker`, `-CeleryBeat`).
  En cas de changement d'état (`ok` ↔ `error`), il écrit dans le journal
  d'événements Windows (source `HardwareManagement`, événements 1000/1001) et
  appelle un webhook optionnel (Teams/Slack/générique, payload JSON `text`).
  Code de sortie `0` si sain, `1` sinon ; l'état précédent est conservé dans
  `%ProgramData%\HardwareManagement\healthcheck.json`.

```powershell
# Test manuel
.\deploy\windows\healthcheck.ps1 -Url http://127.0.0.1:8000/healthz/

# Via IIS avec certificat auto-signé et alerte webhook
.\deploy\windows\register-scheduled-tasks.ps1 `
    -Account "DOMAIN\svc_hardware" -AccountPassword "..." `
    -HealthUrl "https://<hôte>/healthz/" -HealthInsecure `
    -AlertWebhookUrl "https://<webhook>"
```

Alternative IIS : ajouter une sonde de disponibilité du site sur `/healthz/`
(200 = sain) dans le gestionnaire IIS ou votre supervision externe.

- **Sentry** : renseigner `SENTRY_DSN` (et éventuellement `SENTRY_ENVIRONMENT`
  / `SENTRY_RELEASE`), puis configurer les règles d'alerte dans l'interface
  Sentry (nouvelles erreurs, pics d'exceptions). Les données personnelles et
  corps de requêtes sont désactivés côté SDK.
- **Sauvegardes** : surveiller le résultat des tâches planifiées
  (`Get-ScheduledTaskInfo -TaskName HardwareManagement-*`) et l'espace disque
  des dossiers de sauvegarde/logs.

## 9. Durcissement du serveur (TLS, pare-feu, mises à jour)

### TLS

- Utiliser un certificat émis par une autorité de confiance (PKI interne ou
  Let's Encrypt via win-acme) ; ne jamais exposer le site public avec le
  certificat auto-signé de test.
- Désactiver SSL 3.0, TLS 1.0 et TLS 1.1, conserver TLS 1.2 (et TLS 1.3 si le
  système le supporte). Exemple PowerShell (redémarrer le serveur ensuite) :

```powershell
$disabled = @("SSL 3.0", "TLS 1.0", "TLS 1.1")
foreach ($proto in $disabled) {
    $path = "HKLM:\SYSTEM\CurrentControlSet\Control\SecurityProviders\SCHANNEL\Protocols\$proto\Server"
    New-Item -Path $path -Force | Out-Null
    New-ItemProperty -Path $path -Name Enabled -Value 0 -PropertyType DWord -Force | Out-Null
    New-ItemProperty -Path $path -Name DisabledByDefault -Value 1 -PropertyType DWord -Force | Out-Null
}
$tls12 = "HKLM:\SYSTEM\CurrentControlSet\Control\SecurityProviders\SCHANNEL\Protocols\TLS 1.2\Server"
New-Item -Path $tls12 -Force | Out-Null
New-ItemProperty -Path $tls12 -Name Enabled -Value 1 -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $tls12 -Name DisabledByDefault -Value 0 -PropertyType DWord -Force | Out-Null
```

- Vérifier ensuite avec un scanner TLS (ou `curl.exe -v https://<hôte>/healthz/`)
  que TLS 1.2+ est négocié. La redirection HTTP 80 → 443 et le HSTS sont déjà
  fournis par `web.config` et `config/settings/prod.py`.

### Pare-feu

- N'ouvrir que TCP 80 et 443 vers les réseaux clients autorisés ; Waitress
  (`127.0.0.1:8000`), SQL Server (`1433`) et Redis (`6379`) ne doivent pas être
  joignables depuis l'extérieur.

```powershell
# Adapter -RemoteAddress aux réseaux internes autorisés
New-NetFirewallRule -DisplayName "HardwareManagement HTTP (80)" `
    -Direction Inbound -Protocol TCP -LocalPort 80 -Action Allow `
    -RemoteAddress 10.0.0.0/8,192.168.0.0/16
New-NetFirewallRule -DisplayName "HardwareManagement HTTPS (443)" `
    -Direction Inbound -Protocol TCP -LocalPort 443 -Action Allow `
    -RemoteAddress 10.0.0.0/8,192.168.0.0/16
```

### Mises à jour

- Activer Windows Update (ou WSUS / gestion centralisée) avec installation
  automatique et fenêtre de redémarrage planifiée ; appliquer aussi les
  correctifs SQL Server, IIS et ODBC Driver 18.
- Le job CI `pip-audit` (`.github/workflows/ci.yml`) échoue si une CVE connue
  est détectée dans `requirements/lock.txt` ou `requirements/dev.txt`.
- Après chaque mise à jour de dépendances : régénérer `requirements/lock.txt`,
  réinstaller avec `--require-hashes`, relancer migrations, `check --deploy`
  et les tests avant redémarrage des services.

## Notes de sécurité

- `backend\logs` et `backend\media` doivent être accessibles en écriture au
  compte des services ; `backend\media` doit être lisible par le pool IIS.
- Ne pas exposer Waitress (`127.0.0.1:8000`) directement : seul IIS doit y accéder.
- Ne pas retirer `hiddenSegments/bons` sans remplacer par un contrôle d'accès :
  les bons contiennent des données nominatives.
- La CSP fournie autorise `cdn.jsdelivr.net` et `'unsafe-inline'` pour Swagger UI
  et l'admin Django. Si un frontend est servi par le même site IIS, adapter la CSP.
- Restreindre les ACL NTFS de `.env`, `backend\logs` et des dossiers de
  sauvegarde au compte de service et aux administrateurs.
