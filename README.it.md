<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.png">
    <img src="docs/images/hero-light.png" alt="cLockedIn: registra le ore, invia i fogli ore. Gratuito e open source, per Windows, con i dati in locale." width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/cosfederico/cLockedIn/releases/latest"><img alt="Ultima versione" src="https://img.shields.io/github/v/release/cosfederico/cLockedIn?style=flat-square&color=1a6fd1"></a>
  <a href="https://github.com/cosfederico/cLockedIn/releases"><img alt="Download" src="https://img.shields.io/github/downloads/cosfederico/cLockedIn/total?style=flat-square&color=1a6fd1"></a>
  <a href="https://github.com/cosfederico/cLockedIn/stargazers"><img alt="Stelle su GitHub" src="https://img.shields.io/github/stars/cosfederico/cLockedIn?style=flat-square"></a>
  <a href="LICENSE"><img alt="Licenza: GPL-3.0" src="https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square"></a>
</p>

<p align="center">
  <img alt="Windows" src="https://img.shields.io/badge/-Windows-0078D4?style=flat-square&logo=windows&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/-Python%203.12%2B-3776AB?style=flat-square&logo=python&logoColor=white">
  <img alt="Qt for Python" src="https://img.shields.io/badge/-PySide6-41CD52?style=flat-square&logo=qt&logoColor=white">
  <img alt="SQLite" src="https://img.shields.io/badge/-SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white">
  <img alt="LibreOffice per i PDF" src="https://img.shields.io/badge/-LibreOffice%20(PDF)-18A303?style=flat-square&logo=libreoffice&logoColor=white">
</p>

<p align="center">
  <strong>Lingua:</strong>
  <a href="README.md">English</a> |
  <a href="README.it.md">Italiano</a>
</p>

<p align="center">
  <a href="#funzioni">Funzioni</a> ·
  <a href="#per-iniziare">Per iniziare</a> ·
  <a href="#privacy">Privacy</a> ·
  <a href="#scorciatoie-da-tastiera">Scorciatoie</a> ·
  <a href="#problemi-comuni">Problemi comuni</a> ·
  <a href="#compilare-dal-codice">Compilare dal codice</a>
</p>

<div align="center">

<table>
<tr>
<td width="25%" align="center">
  <a href="https://github.com/cosfederico/cLockedIn/releases/latest"><h3>⬇️</h3><strong>Scarica</strong></a><br>
  <sub>Installer per Windows, senza diritti di amministratore</sub>
</td>
<td width="25%" align="center">
  <a href="CHANGELOG.md"><h3>📝</h3><strong>Novità</strong></a><br>
  <sub>Ogni versione, dalla più recente (in inglese)</sub>
</td>
<td width="25%" align="center">
  <a href="docs/ARCHITECTURE.md"><h3>🛠️</h3><strong>Come funziona</strong></a><br>
  <sub>Un giro nel codice (in inglese)</sub>
</td>
<td width="25%" align="center">
  <a href="https://github.com/cosfederico/cLockedIn/issues"><h3>🐞</h3><strong>Segnala un problema</strong></a><br>
  <sub>Bug e idee sono benvenuti</sub>
</td>
</tr>
</table>

</div>

---

cLockedIn registra quando lavori e lo trasforma nei fogli ore mensili che il datore di lavoro ti chiede. Nomi,
orari, festività, nomi dei file e formattazione dei documenti sono tutte impostazioni: funziona con qualsiasi
contratto e qualsiasi ufficio.

```text
registra → rivedi → genera → invia → archivia
```

| Documento | Cosa contiene | Per chi |
| --- | --- | --- |
| **Foglio contratto** | Le ore del contratto, con permessi e assenze | Il datore di lavoro |
| **Foglio reale** | Le ore lavorate davvero, giorno per giorno, sera compresa | Il datore di lavoro |
| **Dettaglio straordinari** | Ogni periodo di lavoro extra con la sua attività, che somma all'extra di ogni giorno | Il datore di lavoro |
| **Dettaglio straordinari (interno)** | Lo stesso, con fonti, prove e note private | Solo tu |
| **Report ore** | L'anno in numeri e grafici, in CSV o in un PDF A4 | Tu |

Ogni documento esce in Word e in PDF, e ogni versione viene conservata.

## Perché cLockedIn?

| Senza | Con cLockedIn |
| --- | --- |
| Orari ricopiati a mano in una tabella Word ogni mese | Orari registrati una volta; i fogli si generano da lì |
| Una riga TOT che non torna | Totali calcolati dagli intervalli, sempre coerenti |
| Straordinari ricordati a fine mese | Promemoria per timbrare entrata e uscita, un avviso se lavori dopo l'uscita, e proposte da chiamate, Google Timeline e chat |
| Foglio contratto e foglio reale allineati a mano | Entrambi fatti dagli stessi dati |
| "Quale versione avevo mandato?" | Ogni versione archiviata, segnata come definitiva o inviata, e ripristinabile |
| Un documento superato senza che nessuno se ne accorga | Documenti non aggiornati segnalati appena i dati cambiano |

## Funzioni

> [!TIP]
> Le schermate seguono il tema di GitHub. Passa GitHub al tema scuro per vedere il tema scuro dell'app.

<table>
  <tr>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/home-dark.png">
        <img src="docs/images/home.png" alt="Pagina iniziale con i numeri del mese e le quattro schede dei documenti" width="100%">
      </picture>
      <h3>🏠 Una pagina iniziale per il mese</h3>
      Ore lavorate, contratto, permessi e saldo del mese, cosa controllare prima di inviare, i documenti del mese e
      i file recenti.
    </td>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/week-dark.png">
        <img src="docs/images/week.png" alt="Calendario della settimana con blocchi di ufficio, una telefonata al mattino presto e una riunione online la sera" width="100%">
      </picture>
      <h3>🗓️ Giorno per giorno, o settimana per settimana</h3>
      Il mese come una tabella da modificare come un foglio di calcolo, o la settimana come un calendario con i
      blocchi colorati per attività. Doppio clic per aggiungere ore extra; autocompila un giorno o un mese intero
      dal tuo orario.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/month-dark.png">
        <img src="docs/images/month.png" alt="Pagina di novembre con una scheda per documento, tre segnate come dati cambiati da allora" width="100%">
      </picture>
      <h3>📄 Documenti che sanno di essere superati</h3>
      Genera, guarda l'anteprima, salva una copia, segna come definitivo o inviato. Se i dati cambiano dopo
      un'esportazione la scheda lo dice, e con un clic fai la nuova versione.
    </td>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/year-dark.png">
        <img src="docs/images/year.png" alt="La pagina del 2026 con i numeri dell'anno e dodici riquadri dei mesi con saldo e file" width="100%">
      </picture>
      <h3>📅 Tutto l'anno in una pagina</h3>
      Dodici riquadri con saldo, file e cosa non è aggiornato. <i>Genera tutti</i> crea in background ogni documento
      dell'anno mancante o cambiato.
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/report-dark.png">
        <img src="docs/images/report.png" alt="Report ore con le ore per mese rispetto al contratto, il saldo per mese e le ore extra per attività" width="100%">
      </picture>
      <h3>📊 Report ore</h3>
      Ore lavorate rispetto al contratto, saldo per mese, ore extra per attività, giorni di ferie e di malattia.
      Esportalo in CSV o in un PDF A4.
    </td>
    <td width="50%" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/preview-dark.png">
        <img src="docs/images/preview.png" alt="Scheda di anteprima con il foglio reale di ottobre come pagina PDF" width="100%">
      </picture>
      <h3>🔍 Anteprima integrata</h3>
      Apri qualsiasi documento in una scheda e ingrandiscilo, o guarda una bozza del mese prima di generarlo.
    </td>
  </tr>
</table>

### E inoltre

- **Promemoria e autocompilazione in background.** Parte con Windows nell'area di notifica, ti ricorda di timbrare
  entrata e uscita e può compilare la giornata da quando il computer era acceso. Con il tasto destro sull'icona segni
  entrata, uscita e pausa pranzo all'ora attuale.
- **In sede o da remoto dalla posizione (facoltativo).** Quando timbri l'entrata l'app controlla dove sei e segna le
  tue ore *In sede* o *Remoto*. Mentre lavori in sede controlla di nuovo, e ti chiede se esci senza timbrare. Un
  giorno con entrambi è *Ibrido*; lontano da casa e da ogni sede, una trasferta. Anche la pausa pranzo si segna
  dalla posizione. Le sedi si scelgono sulla mappa. Il report delle ore conta ogni tipo di giorno, e se vuoi i buoni
  pasto.
- **Importa quello che hai già.** Vecchi fogli ore da Word o Excel (qualsiasi impaginazione, con una mappatura delle
  colonne che confermi tu), registro chiamate Android ed esportazioni di Google Timeline. Il tempo importato resta
  una **proposta** finché non lo accetti.
- **Analisi delle chat (facoltativa).** Trova il lavoro fatto fuori orario in un'esportazione di WhatsApp o Teams,
  con il fornitore che scegli: Claude, Codex o Gemini CLI, o qualsiasi endpoint compatibile OpenAI (Ollama e LM
  Studio girano in locale).
- **Archivio e cronologia.** Ripristina un file precedente o i dati del mese da cui era stato fatto, annulla
  un'importazione intera, cerca tra note, chat e documenti.
- **Orari su misura del contratto.** Orari diversi per giorno della settimana, variazioni su un periodo, i tuoi
  giorni liberi e le festività del tuo paese.
- **Due lingue, due temi.** App e documenti in italiano o in inglese, scelti separatamente; tema chiaro o scuro, o
  come Windows.

## Per iniziare

1. **Scarica** `cLockedIn-<versione>-setup.exe` dall'[ultima versione](https://github.com/cosfederico/cLockedIn/releases/latest).
2. **Installa.** Si installa solo per il tuo utente, senza diritti di amministratore, in
   `%LOCALAPPDATA%\Programs\cLockedIn`.
3. **Configura.** Al primo avvio una breve procedura chiede nome, lingue, settimana lavorativa, festività, ufficio e
   cartelle, e può importare subito i fogli ore che hai già. Tutto si cambia poi in *File → Impostazioni*.

> [!NOTE]
> L'installer non è firmato, quindi Windows SmartScreen può avvisare: scegli *Ulteriori informazioni → Esegui
> comunque*.

> [!IMPORTANT]
> L'esportazione in PDF usa [LibreOffice](https://it.libreoffice.org), che è gratuito. Senza, tutto il resto
> funziona, esportazione in Word compresa.

Su Windows in italiano la procedura iniziale propone già l'italiano per l'app e per i documenti; la lingua si cambia
anche dopo, in *Impostazioni → Aspetto* (al riavvio).

### Un mese con cLockedIn

1. **Registra.** Scrivi gli orari nella tabella (`0900` diventa 09:00), o lascia fare a promemoria e
   autocompilazione. Aggiungi ore extra con <kbd>Ctrl</kbd>+<kbd>N</kbd> e assenze dalla barra in alto. I giorni
   senza orari diventano rossi.
2. **Rivedi.** Chiamate, visite di Timeline e risultati delle chat importati aspettano in *Rivedi* finché non li
   accetti o rifiuti.
3. **Genera.** Nella pagina del mese in Home scegli *Genera tutti*. I file Word e i PDF si creano in background e
   l'app resta utilizzabile.
4. **Invia.** *Salva una copia* dove ti serve, poi segna i documenti come inviati.
5. **Guarda indietro.** Se il mese cambia in seguito, i suoi documenti mostrano *Dati cambiati da allora*;
   rigenerali e le versioni vecchie restano nell'archivio.

### Aggiornamenti

L'app cerca una nuova versione su GitHub al massimo una volta al giorno (si disattiva in *Impostazioni →
Notifiche*), o quando scegli *File → Cerca aggiornamenti*. *Scarica e installa* aggiorna sul posto e riapre l'app;
i tuoi dati restano. *File → Informazioni su cLockedIn* mostra le novità della versione disponibile. Disinstallando,
dati e archivio restano.

## Novità

Versione attuale: **1.4.0**. Il meglio:

- **Ferie contate**: i fogli sommano le ferie in giorni, e scegli tu cosa scrivono per ogni tipo di assenza, o per un
  singolo giorno.
- **L'autocompilazione finisce la giornata**: solo l'entrata, o fino al pranzo, il resto viene dal tuo orario. I tuoi
  orari restano.
- **In sede o da remoto dalla posizione** (facoltativo): controllata quando timbri l'entrata; la tua posizione non
  viene mai salvata. Scegli le sedi sulla mappa, provala in *Impostazioni → Posizione*.
- **Hai timbrato l'uscita?** Se lasci la sede mentre lavori l'app te lo chiede, e lo stesso per la pausa pranzo.
- **Il luogo segue le tue ore**: *In sede*, *Remoto*, *Ibrido* con entrambi, *Trasferta* lontano da casa.
- **Buoni pasto**: contati ogni mese, con le regole del tuo contratto.
- **Report delle ore** con i giorni in sede, da remoto e ibridi, le medie mensili e un grafico.

La serie 1.2 ha aggiunto le timbrature dall'area di notifica, le notifiche con pulsanti e i promemoria di fine
mese. La serie 1.1 ha aggiunto *Vai a qualsiasi giorno* (<kbd>Ctrl</kbd>+<kbd>G</kbd>), *Autocompila mese*, *Genera tutti*
per un anno, il report ore in PDF e gli aggiornamenti che riaprono l'app.

Storia completa (in inglese): [CHANGELOG.md](CHANGELOG.md).

## Privacy

- Ore, documenti e impostazioni restano sul tuo computer: un database SQLite in `%APPDATA%\cLockedIn`, con un
  backup giornaliero (si tengono gli ultimi 30).
- Il controllo degli aggiornamenti invia a GitHub solo il nome dell'app e la versione. Si può disattivare.
- L'analisi delle chat parte solo quando la avvii tu. Vengono inviati solo i messaggi che contano (i tuoi, fuori
  orario o di lavoro), e l'app chiede conferma prima del primo invio di un file a un fornitore. Le chiavi API stanno
  in Gestione credenziali di Windows, mai nel database.
- La posizione è spenta di default. Se attiva, la tua posizione non viene mai salvata: l'app misura solo la
  distanza dalle tue sedi e tiene il risultato (in sede o remoto) sulle tue ore. La mappa delle sedi e la ricerca
  degli indirizzi usano OpenStreetMap, solo mentre quella finestra è aperta.

## Scorciatoie da tastiera

| Tasti | Azione |
| --- | --- |
| <kbd>Ctrl</kbd>+<kbd>T</kbd> | Vai a oggi |
| <kbd>Alt</kbd>+<kbd>←</kbd> / <kbd>Alt</kbd>+<kbd>→</kbd> | Mese o settimana precedente / successiva |
| <kbd>Ctrl</kbd>+<kbd>G</kbd> | Vai alla data |
| <kbd>Ctrl</kbd>+<kbd>1</kbd> / <kbd>Ctrl</kbd>+<kbd>2</kbd> | Vista tabella / settimana |
| <kbd>Ctrl</kbd>+<kbd>N</kbd> | Aggiungi ore extra |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>F</kbd> | Autocompila il giorno selezionato |
| <kbd>Canc</kbd> | Svuota i giorni selezionati (nel pannello del giorno: gli intervalli selezionati) |
| <kbd>Ctrl</kbd>+<kbd>P</kbd> | Anteprima dei documenti del mese |
| <kbd>Ctrl</kbd>+<kbd>E</kbd> | Esporta un documento del mese |
| <kbd>Ctrl</kbd>+<kbd>H</kbd> | Home |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>A</kbd> | Archivio |
| <kbd>Ctrl</kbd>+<kbd>K</kbd> | Cerca |
| <kbd>Ctrl</kbd>+<kbd>Tab</kbd> / <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Tab</kbd> | Scheda successiva / precedente |
| <kbd>Ctrl</kbd>+<kbd>W</kbd> | Chiudi la scheda |
| <kbd>Ctrl</kbd>+<kbd>,</kbd> | Impostazioni |
| <kbd>Ctrl</kbd>+<kbd>Q</kbd> | Esci |

Nei campi orario i due punti compaiono da soli (`1830` → 18:30, `9` → 09:00). <kbd>↑</kbd> / <kbd>↓</kbd> o la
rotellina spostano di 15 minuti, con <kbd>Shift</kbd> di 1 minuto. Nella vista settimana, <kbd>Ctrl</kbd>+rotellina
ingrandisce.

## Problemi comuni

<details>
<summary><strong>Windows dice "PC protetto da Windows"</strong></summary>

L'installer non è firmato. Scegli *Ulteriori informazioni → Esegui comunque*.
</details>

<details>
<summary><strong>L'esportazione in PDF non funziona</strong></summary>

Il PDF richiede LibreOffice. Installalo da [libreoffice.org](https://it.libreoffice.org) e riprova. L'esportazione in
Word funziona anche senza, e l'anteprima dei file Word mostra una versione semplificata di testo e tabelle.
</details>

<details>
<summary><strong>Ho chiuso la finestra ma l'app è ancora aperta</strong></summary>

È voluto: cLockedIn resta nell'area di notifica per ricordarti di timbrare entrata e uscita. Per uscire usa *Esci* dall'icona
nell'area di notifica o <kbd>Ctrl</kbd>+<kbd>Q</kbd>. *Impostazioni → In background* controlla l'avvio con Windows,
*Impostazioni → Notifiche* i promemoria.
</details>

<details>
<summary><strong>Cerca aggiornamenti non trova niente di nuovo</strong></summary>

L'app guarda solo le versioni pubblicate su GitHub (non bozze o pre-release) e serve una connessione a internet.
Puoi sempre scaricare a mano l'ultimo installer ed eseguirlo sopra l'installazione esistente.
</details>

<details>
<summary><strong>Dove sono i miei dati?</strong></summary>

Il database è `%APPDATA%\cLockedIn\clockedin.db`, con i backup giornalieri in `%APPDATA%\cLockedIn\backup\`. I
documenti generati vanno nella cartella archivio scelta nella procedura iniziale (*Impostazioni → Documenti*).
</details>

## Compilare dal codice

Serve Python 3.12 o successivo (sviluppato con la 3.14). Nessun software a pagamento.

```
python -m venv .venv
.venv\Scripts\python -m pip install -e .[dev]
.venv\Scripts\python -m pytest
.venv\Scripts\python -m clockedin            # avvia l'app
.venv\Scripts\python -m clockedin --db x.db  # con un altro file di database
```

I test usano solo dati di esempio inventati. La struttura del codice, la creazione dell'installer, il rilascio di
una versione e come contribuire sono descritti nel [README in inglese](README.md#build-from-source) e in
[Come funziona](docs/ARCHITECTURE.md).

## Licenza

cLockedIn è software libero: puoi ridistribuirlo e/o modificarlo secondo i termini della
[GNU General Public License](LICENSE) pubblicata dalla Free Software Foundation, versione 3 o (a tua scelta)
qualsiasi versione successiva. È fornito senza alcuna garanzia.

<sub>Le schermate mostrano dati inventati di un utente immaginario.</sub>

<p align="center"><b>Se cLockedIn ti fa risparmiare tempo, lascia una ⭐ così anche altri possono trovarlo.</b></p>
