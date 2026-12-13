# Myrmidon — bot Discord du Manoir Kosmess

Bot de modération + chiffres de la maison d'édition (CRM du site WordPress), avec graphiques.
Hébergé sur **Render** (offre gratuite), maintenu éveillé par **UptimeRobot**.

## Comment ça marche

```
 Site WordPress (Local, ton PC)                  Render (cloud)                    Discord
 ─────────────────────────────                   ───────────────                   ───────
 inc/discord-bridge.php  ── toutes les 5 min ──▶  POST /api/snapshot  ──┐
   (mêmes calculs que le CRM)                                           ├──▶  /maison …  (graphiques)
 commande payée          ── aussitôt ─────────▶  POST /api/event    ──┘      #ventes  (annonce)
                                                   GET /health  ◀── UptimeRobot toutes les 5 min
```

Le site **pousse** ses chiffres vers le bot : pas besoin de rendre `crash-test.local` accessible depuis Internet.
Quand ton PC est éteint, le bot continue de répondre avec les derniers chiffres reçus (il l'indique).
Seuls le prénom + l'initiale du nom, la ville et le pays des acheteurs quittent le site.

## Mise en route

### 1. Discord Developer Portal → application Myrmidon
1. **Bot** → activer **Server Members Intent** et **Message Content Intent** → Save.
2. **Bot** → **Reset Token** → copier le jeton (il ne s'affiche qu'une fois ; ne le partage jamais).
3. **OAuth2 → URL Generator** : cocher `bot` et `applications.commands`, puis les permissions
   *Manage Channels, Kick Members, Ban Members, Moderate Members, Manage Messages, Read Message History,
   Send Messages, Embed Links, Attach Files, View Channels*. Ouvrir l'URL générée et ajouter le bot au serveur.
4. Dans le serveur : **Paramètres → Rôles**, placer le rôle **Myrmidon** au-dessus des rôles qu'il doit pouvoir sanctionner.

### 2. GitHub
Mettre ce dossier `myrmidon-bot` dans un dépôt GitHub (privé conseillé). Le fichier `.env` est exclu par `.gitignore`.

### 3. Render
1. https://dashboard.render.com → **New → Blueprint** → choisir le dépôt (le fichier `render.yaml` configure tout).
2. Renseigner les variables demandées :
   - `DISCORD_TOKEN` : le jeton de l'étape 1 ;
   - `MYRMIDON_KEY` : la clé affichée dans WordPress, **Réglages → Bot Discord** ;
   - `GUILD_ID` : identifiant du serveur (Discord → Paramètres → Avancés → Mode développeur, puis clic droit sur le serveur → Copier l'identifiant) ;
   - `LOG_CHANNEL_ID`, `SALES_CHANNEL_ID`, `REPORT_CHANNEL_ID` : salons du journal, des ventes, du bilan (facultatif, réglable aussi par `/config salons`).
3. Une fois déployé, noter l'adresse du service, par ex. `https://myrmidon-xxxx.onrender.com`.
   En l'ouvrant, une page texte indique l'état du bot.

### 4. WordPress
**Réglages → Bot Discord** : coller l'adresse Render → **Enregistrer et envoyer maintenant**.
Ensuite, le site envoie ses chiffres toutes les 5 minutes tant qu'il tourne (WP-Cron se déclenche quand le site ou l'administration est ouvert).

### 5. UptimeRobot
https://uptimerobot.com → **Add New Monitor** → type **HTTP(s)**, URL `https://myrmidon-xxxx.onrender.com/health`, intervalle **5 minutes**.
Sans cela, Render endort le service gratuit après 15 minutes sans visite, et le bot se déconnecte de Discord.

## Qui peut faire quoi

| Qui | Accès |
|---|---|
| **Nudibranche** (`439121310958747658`) et tout id dans `SUPER_USERS` | **Toutes** les commandes, même sans être administrateur |
| Administrateurs | Toutes les commandes |
| Gestionnaires du serveur (*Gérer le serveur*) | `/maison …`, `/config`, `/automod` |
| Modérateurs | Commandes de modération selon leurs permissions Discord (exclure, expulser, bannir, gérer les messages / salons) |

Les commandes ne sont volontairement pas masquées par Discord (sinon Nudibranche ne les verrait pas) : la vérification se fait dans le bot.

## Commandes

**Modération** : `/avertir` (exclusion d'1 h automatique tous les 3 avertissements), `/avertissements`, `/retirer-avertissement`,
`/mute` (10m, 2h, 1j…), `/unmute`, `/kick`, `/ban`, `/unban`, `/purge`, `/ralenti`, `/verrouiller`, `/deverrouiller`,
`/infos-membre`, `/infos-serveur`.

**Automodération** : invitations Discord, flood, mentions de masse, mots interdits — `/automod regler`, `/automod mot-ajouter`…
L'équipe (*Gérer les messages*) n'y est pas soumise.

**Journal** : sanctions, messages supprimés / modifiés, arrivées (⚠️ comptes récents) et départs.

**Maison d'édition** (`/maison …`, réponses privées par défaut, option `public`) :
`resume` · `ventes` (CA, exemplaires, commandes, panier moyen, clients ; comparé à la période précédente en pointillés) ·
`titres` · `univers` · `pays` · `heures` (jour × heure) · `audience` · `clients` (segments) ·
`commandes` · `commande` (avec saisie semi-automatique) · `livraisons` · `stock` · `tirages` · `taches` · `etat`.

**Annonces automatiques** : chaque commande payée (salon des ventes) ; bilan de la semaine le lundi à 9 h et rappel de ce qui attend les autres jours ouvrés (salon du bilan).

Les graphiques suivent la charte du CRM (GUIDE-CRM.md §5) : couleurs des séries dans l'ordre fixe, « Autres » en gris, un seul axe, comparaison en pointillés gris, couleurs d'état toujours libellées, valeurs aussi données en clair.

## Bon à savoir
- **Disque éphémère** sur l'offre gratuite de Render : les avertissements et les réglages faits depuis Discord sont effacés à chaque redéploiement. Les salons et l'automodération réglés par variables d'environnement, eux, restent.
- **750 h gratuites par mois** sur Render : un seul service allumé en continu tient dans ce quota.
- En local : `pip install -r requirements.txt`, copier `.env.example` en `.env`, le remplir, puis `python main.py`.
- Le jeton Discord ne doit jamais être commité ni collé dans un salon. S'il fuit : **Reset Token** et mise à jour sur Render.
