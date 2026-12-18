# LED Controller (Robobloq / DX Light)

Remplace DX Light : pilote directement le contrôleur de bande LED en USB, avec
une application qui regroupe les modes d'éclairage, le matériel et le démarrage
automatique. Le look vient de Terminus (thème « Vice », clair ou sombre).

## Lancer

**`dist\LedController.exe`** : double-clic, rien à installer. Windows SmartScreen
peut afficher « Windows a protégé votre PC » (le fichier n'est pas signé) :
*Informations complémentaires*, puis *Exécuter quand même*.

**Ferme DX Light avant** : il occupe le contrôleur. La page *Vérifications* le détecte
et propose de le fermer.

L'application reste active près de l'horloge quand on ferme la fenêtre (option).
Une seconde ouverture ne lance rien de plus : elle réveille la première.

## Les modes

| Mode | Ce qu'il fait |
|---|---|
| Ambilight | Prolonge les bords de l'écran. Styles Cinéma / Équilibré / Jeu, saturation, précision au bord, couleurs franches, bandes noires ignorées, réaction aux changements de scène |
| Musique | Réagit au son joué par le PC (spectre ou pulsation) |
| Couleur | Une couleur unie, dont un blanc chaud de veilleuse |
| Arc-en-ciel | Teintes qui défilent |
| Respiration | Une couleur qui monte et descend, ou qui change à chaque respiration |
| Dégradé | Deux couleurs, fixes ou en mouvement |
| Comète | Un point lumineux avec sa traîne, en boucle ou en va-et-vient |
| Feu | Des flammes, plus vives vers le bas de l'écran |

Chaque réglage s'enregistre tout seul (« Enregistré »).

## Les pages

- **Modes** : aperçu en direct de la bande, interrupteur, luminosité générale, choix du mode et ses réglages.
- **Matériel** : nombre de LED par côté, coin de départ et sens de la bande, ordre des couleurs,
  écran capturé, images par seconde, tests (couleurs, sens de la bande). *Mode expert* : liaison USB, pauses, profondeur des bandes.
- **Système** : lancer avec Windows, allumer au lancement, réduire dans la zone de notification,
  éteindre en quittant, **éteindre quand le PC est verrouillé**, raccourcis globaux, thème.
- **Vérifications** : contrôleur, DX Light, démarrage automatique, écran, raccourcis, avec « Corriger ».

Raccourcis globaux : `Ctrl+Alt+L` allume / éteint · `Ctrl+Alt+M` mode suivant · `Ctrl+Alt+↑/↓` luminosité.

## Première mise en route

1. Ferme DX Light puis ouvre l'application : elle **demande son nombre de LED au contrôleur** et règle la bande
   toute seule (côtés équipés, point de départ, sens et ordre des couleurs repris du réglage de DX Light s'il est
   installé). Un message en bas de la fenêtre dit ce qui a été réglé. Le bouton **Détecter et appliquer** (page
   Matériel) recommence à tout moment, et *Vérifications* signale si le nombre de LED ne correspond plus.
2. Page **Matériel > Tester** : les couleurs et le repérage restent allumés **jusqu'à ce que tu recliques** (ou que tu
   choisisses un mode), le temps de regarder derrière l'écran.
   - *Couleur fixe* : Rouge / Vert / Bleu / Blanc. Si le rouge s'allume en vert, change l'ordre des couleurs (GRB).
   - *Repérer une LED* : allume la LED n° N (la LED 1 reste rouge). Utile pour compter ou vérifier le sens.
   - *Parcours* : un point blanc fait le tour de la bande depuis la LED 1.
3. Page **Modes**, puis **Système > Lancer avec Windows**.

## Depuis les sources

```powershell
pip install -r requirements-dev.txt
python -m ambilight --gui            # l'application
python tools/build.py                # reconstruit dist\LedController.exe
python -m unittest discover -s tests -t .
```

Ligne de commande (sans interface) :

```powershell
python -m ambilight --list           # écrans et périphériques USB détectés
python -m ambilight --test           # rouge, vert, bleu, blanc
python -m ambilight --mode rainbow   # un mode, Ctrl+C éteint
```

`LEDCONTROLLER_NO_DEVICE=1` lance tout sans toucher au matériel (aperçu seul).

## Mises à jour

Le badge de version (en bas à gauche, ou Système → Voir les versions) ouvre la fenêtre **Versions** : une carte par
version publiée sur GitHub, avec sa date, sa taille et ses notes. Un bouton par carte : *Mettre à jour* pour une plus
récente, *Installer* pour une plus ancienne (**retour arrière**), *Réinstaller* pour la version en cours. Les réglages
(dans `%LocalAppData%`) sont conservés. Après une mise à jour, une fenêtre **Nouveautés** s'affiche une fois (les notes
sont dans l'exécutable : pas besoin de réseau). Une première installation reste silencieuse.

- **Rien ne s'installe sans ton clic.** Pas de mise à jour automatique, jamais de droits d'administrateur (si le dossier du
  programme n'est pas modifiable, l'application le dit et te demande de le déplacer), rien n'est écrit dans le registre.
- **Aucune télémétrie.** Seul trafic : la liste des versions (`api.github.com`, anonyme, au plus **une fois toutes les 12 h**,
  désactivable dans Système) et le téléchargement. L'en-tête `User-Agent` est `LedController/<version>` et rien d'autre
  n'identifie le PC ou la personne.
- **Vérifications avant de remplacer quoi que ce soit** : versions stables du dépôt du projet seulement, toute URL en
  https sur un hôte GitHub (y compris après redirection), taille et SHA-256 identiques à ceux publiés (le champ `digest`
  de GitHub, sinon `SHA256SUMS.txt` ; sans somme de contrôle, la version est refusée), un programme Windows qui annonce
  bien la version attendue. Sinon le fichier temporaire est supprimé et rien n'est touché.
- **Échange** : l'exécutable en cours devient `LedController.exe.old` (Windows l'autorise), le nouveau prend son nom, puis
  il redémarre en attendant la fin de l'ancien processus (`--wait-pid`). L'ancien fichier est supprimé au démarrage suivant.
- **Sans fenêtre** : `LedController.exe --install-version 1.1.0 [--no-restart] [--out resultat.txt]`. Si l'application
  tourne déjà, ferme-la d'abord : un nouveau lancement passe la main à l'instance existante (instance unique).

Le dépôt doit être **public** (l'API est interrogée sans authentification) ; sinon GitHub répond 404, ce que l'application explique.
Le dépôt est défini par `REPO` dans `ambilight/updater.py` (`Skyarz31/ledcontroller`).

### Publier une version

1. Monter `VERSION` dans `ambilight/paths.py`, écrire `release-notes/<version>/en.md` et `fr.md` (titres `###`, puces `- `, `**gras**`).
2. `python -m unittest discover -s tests -t .` : tout doit passer.
3. `python tools/build.py` puis `python tools/release.py` : prépare `dist/release/` (`LedController.exe`, `SHA256SUMS.txt`,
   `release-notes.json`) et **affiche** les commandes `gh` sans rien envoyer. Toujours créer la release en brouillon, envoyer
   les fichiers, puis publier :

```powershell
gh release create v1.1.0 --repo Skyarz31/ledcontroller --draft --target main --title "LED Controller 1.1.0" --notes-file release-notes/1.1.0/en.md
gh release upload v1.1.0 --repo Skyarz31/ledcontroller dist/release/LedController.exe dist/release/SHA256SUMS.txt dist/release/release-notes.json --clobber
gh release edit v1.1.0 --repo Skyarz31/ledcontroller --draft=false --latest
```

4. Vérifier sur l'exécutable **publié** (pas celui de `dist/`) : lancer une version plus ancienne, constater le badge, mettre à
   jour depuis la fenêtre Versions, voir la fenêtre Nouveautés une seule fois, puis revenir en arrière.

## Où sont les réglages

`%LocalAppData%\LedController` : `app.json` (mode, réglages des modes, options), `config.json`
(matériel et capture) et `log.txt`. Aucune télémétrie. Le seul accès réseau est la recherche de nouvelles
versions sur GitHub (voir « Mises à jour »).

## Notes techniques

- Protocole : `"RB" | longueur | id (1-254) | commande | données | checksum` ; `setSectionLED` = commande 134,
  sections `[début, R, G, B, fin]`. Trame de référence testée : `524210018601ff0000010200ff00022f`.
  En HID : rapports de 64 octets précédés d'un 0 ; l'interface clavier du contrôleur est ignorée.
- **Trame groupée** (comme DX Light dès le micrologiciel 1.0.3) : toute l'image dans une seule trame `"SC" | longueur
  (2 octets) | id | 128 | sections | checksum`, découpée en rapports HID consécutifs, sans pause : les LED changent
  ensemble, un paquet perdu est corrigé à l'image suivante, et il n'y a plus de « balayage » d'un bout à l'autre de la
  bande. Les LED voisines de même couleur partagent une section. Format réglable (Matériel > Réglages avancés) :
  *Auto*, *Groupée* ou *Par sections*.
- **Lecture du contrôleur** (commande 130, lecture seule, ce que fait DX Light à chaque connexion) : nombre de LED,
  version du micrologiciel, taille d'écran. Le nombre de LED sert à éteindre les LED en trop plutôt que de les laisser
  figées. Les réglages de DX Light (`%AppData%\quiklight-desktop\config.json`) ne sont lus que pour reprendre
  côtés équipés / sens / ordre des couleurs ; rien n'y est écrit.
- Envoi dans un thread à part : la capture de l'image suivante continue pendant l'envoi, et seule l'image la plus
  récente est envoyée si la liaison prend du retard.
- Couleurs : par défaut ni gamma ni balance des blancs (ils assombrissaient et ternissaient), saturation 2,0. Un anti-scintillement
  (réglages avancés du mode Ambilight : *Stabilité*, *Noir en dessous de*) évite que les LED tremblent quand presque
  rien ne bouge à l'écran. Le lissage dure le même temps quelle que soit la cadence.
- La liaison est surveillée : débranchement, mise en veille ou DX Light rouvert → reconnexion automatique.
- Le contrôleur d'éclairage tourne dans un thread à part ; une erreur d'un mode (écran sécurisé, UAC…) ne coupe pas les autres.
