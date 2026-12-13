# Monitoraggio Coincidenze Verona Porta Nuova (MI <-> VE)

Script Python modulare per monitorare in automatico le coincidenze critiche dei treni regionali (`REG` / `RV`) a Verona Porta Nuova in entrambe le direzioni (`MI->VE` e `VE->MI`) tramite le API REST pubbliche di ViaggiaTreno.

## Struttura

- `config.py`: costanti, URL ViaggiaTreno, codice stazione (`S02043`), soglie (`15` min finestra, `< 3` min coincidenza persa).
- `client.py`: formattazione timestamp locale-indipendente e client HTTP resiliente con logging.
- `parser.py`: filtro bidirezionale su `REG` / `RV` (`MILANO CENTRALE` <-> `VENEZIA SANTA LUCIA`).
- `matcher.py`: calcolo della prima partenza utile entro 15 minuti, margine reale, flag `persa` e distanza binari numerici.
- `storage.py`: persistenza SQLite idempotente (`verona_coincidenze.db`) con UPSERT e export atomico in `report_coincidenze.csv`.
- `main.py`: entrypoint CLI.

> **Nota sul codice stazione ViaggiaTreno**: per default lo script usa `S02043` come richiesto. Nei test sulle API ViaggiaTreno, `S02043` può restituire lista vuota (`[]`), mentre `VERONA PORTA NUOVA` risulta censita anche come `S02430`. Puoi cambiare stazione senza modificare il codice passando `--station S02430`.

## Installazione

```bash
pip install -r verona_coincidenze/requirements.txt
```

## Esecuzione manuale

Dalla root del workspace:

```bash
python -m verona_coincidenze.main
```

Opzioni disponibili:
- `--station S02043` (oppure `--station S02430`)
- `--db percorso/verona_coincidenze.db`
- `--csv percorso/report_coincidenze.csv`
- `--log percorso/verona_coincidenze.log`
- `--timestamp 2026-12-13T15:30:00`

## Esecuzione periodica (ogni 5-10 minuti)

### Windows (Utilità di pianificazione / Task Scheduler)
Esegui da PowerShell o Prompt dei Comandi (sostituendo il percorso del progetto e dell'interprete Python):

```powershell
schtasks /Create /SC MINUTE /MO 5 /TN "VeronaCoincidenzeMonitor" /TR "cmd /c cd /d \"C:\Users\User\Documents\Antigravity progetti\Arbitraggio oggetti\" && python -m verona_coincidenze.main" /F
```

### Linux / macOS (`cron`)
Apri `crontab -e` e aggiungi una riga per eseguire lo script ogni 5 minuti (oppure `*/10` per ogni 10 minuti):

```cron
*/5 * * * * cd "/percorso/al/progetto" && /usr/bin/python3 -m verona_coincidenze.main >> verona_coincidenze/cron.log 2>&1
```

### GitHub Actions (Cloud)
Il workflow è già pronto in `.github/workflows/monitor_verona.yml`:
1. Inizializza il repository Git (se non l'hai ancora fatto) e fai push su GitHub.
2. Su GitHub, vai in **Settings -> Actions -> General -> Workflow permissions** e seleziona **Read and write permissions**.
3. Nella tab **Actions**, puoi avviare subito il workflow manualmente tramite **Run workflow** (`workflow_dispatch`), oltre all'esecuzione automatica ogni 10 minuti (`*/10 * * * *`).

## Test

```bash
python -m unittest discover -s verona_coincidenze/tests -v
```
