# Bot di aggiornamento

Stato al 28/11/2026: **v0 scritto e provato a mano**. Non gira ancora da solo:
manca la scelta di dove farlo girare (vedi in fondo).

## Come si lancia a mano

```
python bot/bot.py              # giro completo: portali + tutte le pagine ufficiali
python bot/bot.py --solo-feed  # solo i portali, in pochi secondi
python build.py                # rigenera sito ed Excel con i nuovi annunci
```

## Cosa fa

1. **Portali con elenco pubblico** (`bot/feeds.json`): legge tutti gli annunci e tiene
   solo gli stage (intern, stage, stagiaire, praktikum, tirocinio, trainee, placement…).
   Oggi: ZHA (Personio), MVRDV e UNStudio (Recruitee), Heatherwick (Teamtailor),
   SFMOMA (Lever), IDEO (Greenhouse).
2. **Tutte le altre pagine ufficiali** di `data/stage.json`: scarica il testo e lo confronta
   con il giro precedente. Se cambia, la pagina finisce nel rapporto "da ricontrollare".
3. Ogni annuncio nuovo prende `visibile_dal` = **prossime 09:00 ora di Parigi**.
   Il foglio "Annunci del bot" del sito lo mostra solo da quel minuto.
   Quindi se il bot parte alle 7 e finisce alle 7:40, non cambia niente: si pubblica alle 9:00.
4. Scrive:
   - `data/annunci.json`: gli annunci di stage attivi;
   - `bot/rapporti/AAAA-MM-GG.md`: nuovi, spariti, pagine cambiate, fonti non raggiunte;
   - `bot/stato/`: memoria tra un giro e l'altro.
5. Una fonte che non risponde **3 giorni di fila** viene segnata "da sistemare".
   Un errore non cancella mai gli annunci già trovati.

**LinkedIn no**: le condizioni d'uso vietano la raccolta automatica.

## Orari: perché stavolta le 9:00 sono le 9:00

- Il bot lavora in ora di Parigi (`Europe/Paris`) nel codice, non in UTC: il cambio
  ora legale/solare non sposta niente.
- La pubblicazione non dipende da quando il bot finisce: la decide `visibile_dal`.
- Probabile causa delle notifiche alle 3 di notte degli altri bot: orari in UTC o fuso
  del server diverso. Da verificare su quei bot.

## Dove farlo girare (da decidere)

| Opzione | Pro | Contro |
|---|---|---|
| Utilità di pianificazione di Windows sul tuo PC, alle 7:00 | Gratis, subito | Il PC deve essere acceso |
| GitHub Actions (cron) | Gratis, gira anche a PC spento | Cron in UTC e con ritardi: va bene perché la pubblicazione la decide `visibile_dal` |
| Cloudflare (sito + cron) | Preciso al minuto, gratis | Va riscritto in JavaScript |

Notifiche alle 9:00 (Telegram o email): dopo la scelta qui sopra.

## Da fare

- Aggiungere altri portali con elenco pubblico man mano che li troviamo.
- Per le pagine cambiate: leggere la differenza ed estrarre le date (oggi si segnala soltanto).
