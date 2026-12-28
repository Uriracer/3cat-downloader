# Registre de canvis

Format basat en [Keep a Changelog](https://keepachangelog.com/ca/1.1.0/); versions [SemVer](https://semver.org/lang/ca/).

## [0.7.0] - 2026-12-28

### Afegit
- **Punt de numeració** per a les sèries que 3cat numera diferent de TheTVDB, com *El
  detectiu Conan*. A la correspondència de la sèrie es diu quin capítol de 3cat és quin de
  TheTVDB (per exemple, el 1098 és el S30E09). A partir d'aquí, Sonarr rep cada capítol amb
  el número de TheTVDB, a les cerques, a la llista de novetats i a les cerques per número
  absolut (anime).
- Els capítols que 3cat parteix en dues parts (l'*Episodi zero* de Conan) es baixen totes
  dues i s'uneixen en un sol fitxer abans que Sonarr l'importi, amb els subtítols ajustats.
  Un vídeo de 3cat que val per dos capítols de TheTVDB s'ofereix com a `S35E07E08`.
- Si la numeració deixa de quadrar (els «1a part» de 3cat no cauen en un «Part One» de
  TheTVDB), s'atura i no s'ofereix res més d'aquella sèrie fins que es corregeixi. El botó
  **Comprova** de la correspondència mostra els últims capítols numerats i on s'ha aturat.

### Canviat
- La informació de TheTVDB que es desa (`arr_metadata.json`) inclou la durada i el títol de
  cada capítol. La primera vegada després d'actualitzar es torna a consultar tot.

## [0.6.0] - 2026-12-28

### Afegit
- **Pel·lícules des de la pàgina**: la cerca també troba les pel·lícules de 3cat, i un botó
  mostra les més noves. Es poden baixar des de la seva fitxa o enganxant-ne l'enllaç.
- Les pel·lícules es desen a part, com les vol Jellyfin:
  `Pel·lícules/Títol (2015)/Títol (2015).mp4`. La carpeta (`TRESDL_MOVIES_DIR`) i la
  plantilla del nom es poden canviar a Configuració.
- L'any és el d'estrena, de TMDB: es fa servir només si un dels títols de TMDB és el de 3cat,
  i la durada desfà els empats (*Alta costura* de 1954 o de 2021). Si no es troba, el nom va
  sense any.
- Per a Jellyfin, les pel·lícules porten un `.nfo` de pel·lícula amb els identificadors de
  TMDB i IMDb, el pòster vertical de 3cat i la imatge 16:9 com a fons.

### Corregit
- Una pel·lícula baixada enganxant-ne l'enllaç ja no es desa com un capítol especial d'una
  sèrie (`Títol/Specials/…`) amb un `tvshow.nfo`.

## [0.5.0] - 2026-11-03

### Afegit
- **Correspondències manuals** amb TheTVDB i TMDB, a Configuració. Serveixen per a les sèries
  i pel·lícules que no es troben soles, com les doblades (*El xai Shaun* és *Shaun the
  Sheep*). Sonarr i Radarr les fan servir a les cerques i a la llista de novetats.
- **Informació per a Jellyfin**: les descàrregues fetes des de la pàgina porten un `.nfo` i la
  imatge de cada capítol, i `tvshow.nfo` i `poster.jpg` a la carpeta de la sèrie. Es pot
  desactivar a Configuració.
- **Prova amb Sonarr i Radarr reals** a GitHub Actions: busquen, descarreguen i importen
  sèries i una pel·lícula de 3Cat Downloader.

### Documentat
- Radarr només accepta, per defecte, pel·lícules en l'idioma original: cal posar **Any** a
  l'idioma del perfil perquè baixi les pel·lícules doblades de 3cat (ho ha trobat la prova
  amb Radarr real).

## [0.4.0] - 2026-11-03

### Afegit
- **Capítols nous automàtics amb títols diferents**: la llista de novetats que Sonarr consulta
  fa servir el títol i la numeració de TheTVDB i n'inclou l'identificador. Els programes
  s'identifiquen en segon pla, sense fer esperar Sonarr.
- **Radarr per identificador**: cerques per TMDB i IMDb. La pel·lícula es troba pel títol
  original o per la traducció catalana o castellana (*13 Minutes* és *13 minuts per matar
  Hitler*). Si Radarr busca pel títol i l'any, també es busca a TMDB.
- **Numeració de TheTVDB**: si 3cat agrupa els capítols en temporades diferents, es
  renumeren com a TheTVDB (per ordre, o per data d'emissió).
- Les dades de TVmaze, TheTVDB i TMDB es desen a `arr_metadata.json` i sobreviuen als
  reinicis. Les consultes a TVmaze respecten el seu límit de peticions.
- Guia i pila per a **Docker Swarm** ([docs/swarm.md](docs/swarm.md)).

## [0.3.2] - 2026-11-03

### Corregit
- La cerca per títol de Sonarr també troba les sèries que TheTVDB anomena en anglès: busca la
  sèrie a TheTVDB amb el títol exacte i en fa servir el nom original (*Dirty Linen* és
  *Plats bruts*). Funciona encara que Sonarr no hagi tornat a llegir què admet l'indexador.

### Afegit
- Cada cerca de Sonarr o Radarr queda als registres amb el nombre de resultats.

## [0.3.1] - 2026-11-02

### Corregit
- Sonarr no trobava les sèries que TheTVDB anomena en anglès (per exemple *Genesis (2026)*,
  que a 3cat és *Gènesi*). L'indexador accepta ara cerques per identificador de TheTVDB i
  TVmaze, troba el nom original a TVmaze i retorna els resultats amb el títol i
  l'identificador que Sonarr espera.

## [0.3.0] - 2026-11-02

### Afegit
- **Integració amb Sonarr i Radarr** ([guia](docs/sonarr-radarr.md)):
  - Indexador compatible amb Newznab a `/arr/newznab`: cerca de capítols, temporades
    (amb paquet de temporada), programes diaris per data i pel·lícules; canal RSS amb les
    novetats de 3cat.
  - Client de descàrrega compatible amb SABnzbd a `/sabnzbd/api`: Sonarr i Radarr hi envien
    el que trien, en veuen la cua i l'historial i importen la carpeta descarregada.
  - Cada llançament es desa a `<carpeta>/<categoria>/<nom del llançament>/`.
- Catàleg de pel·lícules de 3cat i llistat dels últims capítols publicats.
- La pàgina de configuració mostra què cal escriure a Sonarr i Radarr.

## [0.2.0] - 2026-11-02

### Afegit
- **Mode servidor** per a la xarxa local (Docker, Raspberry Pi, Proxmox): s'activa en escoltar a una
  adreça que no és local (`--host 0.0.0.0`).
  - Inici de sessió amb contrasenya (es crea des del navegador el primer cop, o amb `TRESDL_PASSWORD`).
  - Clau d'API (`X-Api-Key`) per a Sonarr/Radarr i scripts.
  - Protecció CSRF, límit d'intents d'inici de sessió i galetes de sessió signades.
  - Variables d'entorn `TRESDL_*` (carpeta de descàrregues, port, ffmpeg, registres…).
- **Imatge Docker** multiarquitectura (`linux/amd64`, `linux/arm64`) a GitHub Container Registry, amb
  `PUID`/`PGID`, comprovació de salut i aturada neta.
- Exemple d'**stack complet** amb Jellyfin, Sonarr, Radarr, Prowlarr, Jackett, qBittorrent, Seerr i
  3Cat Downloader (`deploy/arr-stack`).
- **Instal·lador natiu per a Linux** (Debian, Ubuntu, Raspberry Pi OS) com a servei de systemd.
- **Instal·lador de Windows** (Inno Setup) i versió portable en zip.
- Paquet Python instal·lable (`pip install`), amb les ordres `tresdl` i `3cat-downloader`.
- Publicació automàtica amb GitHub Actions en etiquetar una versió.

### Canviat
- La interfície web es troba ara dins del paquet (`tresdl/web`).
- ffmpeg es busca a `TRESDL_FFMPEG`, després el que porta `imageio-ffmpeg` i finalment el del sistema.

## [0.1.0] - 2026-11-02

### Afegit
- Aplicació d'escriptori per a Windows per descarregar temporades i sèries senceres de 3cat.
- Cerca per nom o enllaç, selecció de temporades i capítols, cua de descàrregues en directe.
- Millor qualitat disponible (fins a 1080p), subtítols en català i audiodescripció opcional.
- Noms de fitxer compatibles amb Sonarr/Jellyfin (`Sèrie/Season 01/Sèrie - S01E01 - Títol.mp4`).
