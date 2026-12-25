# Changelog

## v0.99.44

- **Sicherheit, Formulare:** Ändernde Anfragen werden nur noch angenommen, wenn sie von der Kegelkasse
  selbst kommen (Prüfung der Herkunft per Origin/Referer). Ein Formular auf einer fremden Seite kann
  so nichts mehr auslösen. Erlaubt sind die eigene Adresse, `PUBLIC_BASE_URL` und Zugriffe ohne
  Browser (z. B. die Demo-Übertragung mit Schlüssel).
- **Sicherheit, Abmelden:** Abmelden geht nur noch über den Knopf (POST). Wer `/logout` als Adresse
  aufruft, sieht eine Abfrage. Der Knopf bleibt auch für Kassenprüfer sichtbar.
- **Sicherheit, Cookies und Kopfzeilen:** Das Sitzungs-Cookie ist `SameSite=Lax` und `HttpOnly`. Die
  Demo hat einen eigenen Cookie-Namen, Anmeldungen in Demo und Produktion überschreiben sich nicht
  mehr (Demo-Benutzer müssen sich einmal neu anmelden). Jede Antwort trägt `nosniff`, Schutz gegen
  Einbetten in fremde Seiten und `Referrer-Policy`. Seiten angemeldeter Benutzer werden nicht
  zwischengespeichert (die Zurück-Taste nach dem Abmelden zeigt keine Finanzdaten mehr).
- **Sicherheit, Uploads:** Anfragen sind auf 200 MB begrenzt (`KEGELKASSE_MAX_UPLOAD_MB`), mit
  deutscher Meldung bei Überschreitung.
- **Sicherheit, Mail:** Das Zertifikat des Mailservers wird geprüft. Port 465 (SMTPS) wird
  unterstützt. Mit Benutzername und Passwort wird nur noch über TLS gesendet.
- **Sicherheit, Schlüssel:** Fehlt `SECRET_KEY` oder steht dort ein Platzhalter, erzeugt die Kasse
  einen eigenen Schlüssel und speichert ihn im Datenbankordner. Die Demo fällt ohne `SECRET_KEY_DEMO`
  nicht mehr auf den Produktiv-Schlüssel zurück.
- **Tests, Kontoauszug-Import:** Der Import-Test legt sein eigenes erfundenes Testmitglied an und
  hängt nicht mehr an einem bestimmten Demo-Mitglied. Fehlte es, fielen bisher alle Import-Prüfungen
  still aus. Ein vorhandener Jahresabschluss 2020 bleibt beim Aufräumen erhalten, Reste eines
  abgebrochenen Laufs werden vorher entfernt.
- **Tests, Sicherheit und Dokumente:** Die Sicherheitsprüfungen (Rechte von Mitglied und Kassierer,
  gesperrte Konten, Reset-Link) liefen versehentlich mit Admin-Anmeldung und schlugen deshalb fehl.
  Sie laufen jetzt mit den richtigen Rollen. Download und Vorschau werden mit einer eigenen Testdatei
  geprüft (dazu: HTML nie inline, fehlende Datei ergibt einen Hinweis). Die Testsuite läuft ohne
  bekannte Fehler durch.

## v0.99.43

- **Demo abgesichert:** Beim Kopieren der echten Daten in die Demo sind Dokumente jetzt standardmäßig
  aus. Die Demo verschickt grundsätzlich keine Mails. Neue Einstellung `PUBLIC_BASE_URL_DEMO` für die
  eigene Adresse der Demo (sonst wie `PUBLIC_BASE_URL`). Vorab-Sicherungen der Demo werden nach einer
  Übernahme auf die letzten 10 begrenzt.
- **Anmeldung:** Fehlversuche werden zusätzlich je öffentlicher IP-Adresse gezählt (30 in 10 Minuten
  sperren diese Adresse für 10 Minuten). Adressen aus dem Heimnetz werden nie gesperrt. Hinter einem
  Reverse Proxy muss `X-Forwarded-For` ankommen, sonst greift nur die Sperre je Benutzername.
- **Abgeschlossene Jahre:** Die Sperre gilt jetzt auch beim Anlegen, Absagen, Wieder-Öffnen und Löschen
  von Kegelabenden, beim Storno im Kassenbuch, beim Zinsstorno und beim Startbestand. Ein
  Startbestand ohne Datum gibt eine Meldung statt eines Fehlers.
- **backup.sh:** Nimmt nur noch bereits versionierte Dateien automatisch auf, neue nur nach Rückfrage.
- **Monatsbeiträge nach Umbenennung:** Wurde ein Mitglied umbenannt (z. B. „Mueller“ → „Müller“,
  „Kohler“ → „Köhler“), fand Schritt 2 die schon aus dem Kontoauszug übernommenen Beiträge nicht mehr,
  und der Monat ließ sich auch nach Eintragen von Hand nicht abschließen. Die Zuordnung erkennt jetzt
  Umlaute in beiden Schreibweisen (ö/oe/o), Groß-/Kleinschreibung, Akzente, Leerzeichen am Bindestrich
  und Spitznamen. Nicht erkannte Buchungen lassen sich in Schritt 2 im Kasten „Aus dem Kontoauszug“
  per Auswahl einem Mitglied zuordnen (kein Stornieren und Neu-Importieren mehr nötig). Doppelt gebucht
  wird weiterhin nichts.
- **Kontoauszug-Import:** Gelernte Zuordnungen schlagen immer den heutigen Namen vor, nicht den
  gespeicherten alten. Beim Umbenennen eines Mitglieds werden die gelernten Regeln mit umgestellt.
  Die Namenserkennung findet auch Bank-Schreibweisen ohne Umlaut-Punkte („KOHLER“ für Köhler), diese aber
  nur als ganzes Wort.
- **Mitglied bearbeiten:** Leerer Vorname wird abgelehnt, ein ungültiges Datum gibt eine Meldung
  statt eines Fehlers.
- **Tests:** Neue Prüfungen zur Namenszuordnung laufen unabhängig von den Demo-Daten.

## v0.99.42

- **Sicherheit, Vereins-Export:** Die ZIP enthielt trotz gegenteiligem Hinweis Zugangsdaten der
  Datensicherung (Dropbox-Schlüssel und -Tokens, Backup-Verschlüsselungspasswort), außerdem offene
  Passwort-Reset-Links und den Mail-Benutzernamen. Jetzt werden alle Zugangsdaten geleert, Mail-Versand
  und Zusatz-Sicherungsziel im Export ausgeschaltet, Reset-Links entfernt und die Datei neu geschrieben.
  **Wer einen früher erstellten Vereins-Export weitergegeben hat, sollte die Cloud-Verbindung trennen,
  neu verbinden und das Verschlüsselungspasswort ändern.**
- **Vereins-Import:** Die Vorschau zeigt wieder die Anzahlen (Mitglieder, Kegelabende usw.).
- **Neu: Demo-Daten** (Administration → Demo-Daten): Die echte Kasse kopiert ihre Daten per Knopfdruck
  über das Netz in eine Demo-Installation, Dokumente per Häkchen (standardmäßig an). Die Demo behält
  Logo, Mail- und Sicherungseinstellungen und sichert vorher ihren Stand; Zugangsdaten werden nicht
  übertragen. Einmalig: in der Demo den Empfang einschalten, den Schlüssel in der echten Kasse
  eintragen (Adresse im selben Docker-Projekt: `http://kegelkasse-demo:5000`). Über das Internet nur
  mit https. Nach einer Übernahme müssen sich alle in der Demo neu anmelden.
- **compose.yml:** Der Demo-Dienst trägt `KEGELKASSE_DEMO_INSTANCE: "1"`. Nur eine so gekennzeichnete
  Instanz (oder eine mit Demo-Datenbankprofil) nimmt Daten an. Bei einer eigenen compose-Datei die
  Zeile beim Demo-Dienst ergänzen.

## v0.99.41

- **Notfallbogen einlesen:** Der hochgeladene Scan oder das Foto wird beim Übernehmen unverändert
  unter "Dokumente" abgelegt (neue Kategorie "Notfallbögen", dem Kegelabend zugeordnet). Wird die
  Prüfansicht verworfen, wird nichts abgelegt.
- **Notfallbogen:** Über den Spalten steht jetzt "alle anderen zahlen" statt "andere zahlen".
- **Kegelabend-Protokoll:** "Teilnehmer gesamt" zählt nur Anwesende und Gäste (z. B. "7 (inkl.
  1 Gast)") und nicht mehr die Fehlenden.
- **Export:** Die grünen Knöpfe aller Karten stehen unten auf gleicher Höhe.
- **Kegelabend löschen:** Zugeordnete Dokumente bleiben erhalten, verlieren aber die Zuordnung,
  damit sie nicht an einem später angelegten Abend mit derselben Nummer hängen.

## v0.99.40

- **Notfallbogen:** Neu unter "Export": eine Strichliste (PDF, A4 quer) zum Vorausdrucken, falls die
  Kegelkasse am Kegelabend nicht erreichbar ist. Enthält alle aktiven Mitglieder, Gastzeilen,
  Anwesenheit, Ankreuzkästchen je Strafart, beim Geld Spiel Kästchen zu je 0,20 EUR, bei der
  Barzahlung "Abend" / "alles" (jeweils mit Schreibfeld für Sonderfälle), Bahnkosten, Kassenstand,
  Preise und Rechenregeln. Offene Strafkonten nur auf Wunsch (Häkchen, standardmäßig aus).
  Nicht benötigte Felder bleiben leer; leere Bahnkosten bedeuten den üblichen Betrag. Das Datum wird
  von Hand eingetragen, Bögen lassen sich also auf Vorrat drucken.
- **Notfallbogen einlesen** (Kegelabende, Admin und Kassierer): Scan (PDF) oder Foto hochladen. Die
  App rückt den Bogen gerade, erkennt Mitglieder und Strafarten über Punktcodes und zählt die Kreuze.
  In der Prüfansicht werden unklare Felder gelb markiert und Handschrift als Bildausschnitt gezeigt
  (zum Abtippen). Beim Übernehmen entsteht ein Kegelabend im Schritt "Barzahlungen"; "Abend" und
  "alles" werden als Vorschlag ausgerechnet. Verbucht wird nichts, das bleibt beim normalen Ablauf.
  Alles läuft lokal, ohne externen Dienst.
- Neue Prüfungen `check_emergency_sheet`, `check_sheet_import`.

## v0.99.39

Geld (Fehlerprüfung 2026-11-12, Funde K1, V1, V2, D22, K2, K3).

- **Kegelabend neu abrechnen, ausfallen lassen, löschen (K1/V1/V2):** Die zugehörigen
  Kassenbuch-Einträge ("Barzahlung Strafen", "Bahnkosten") werden dabei storniert (mit Grund) statt
  stehen zu bleiben. Vorher zeigte das Kassenbuch nach einer Neuabrechnung doppelte Einträge, während
  der Kontostand stimmte. Ein früher von Hand stornierter Eintrag hinterlässt keine übrig gebliebene
  Storno-Kontobewegung mehr. Ein Bahnkosten-Beleg wandert beim erneuten Abschluss auf den neuen Eintrag.
- **Jahresabschluss (K2):** Barkasse, Bank, offene Strafen und Guthaben werden zum 31.12. des Jahres
  berechnet und nicht mehr mit dem heutigen Stand. Buchungen des Folgejahres fließen nicht mehr in
  den Abschluss ein.
- **Strafgeld per Bank (K3):** Eine Überweisung auf der Seite "Strafkonten" erscheint jetzt auch im
  Kassenbuch (Einnahme, Bank, "Ausgleich offene Strafzahlung") und lässt sich dort stornieren; das
  Storno bucht das Strafkonto des Mitglieds zurück.
- Neue Prüfungen: `check_event_cashbook_reset`, `check_annual_closing_cutoff`,
  `check_penalty_bank_transfer`.
- **PWA-Button "App installieren":** Steht am Handy jetzt in einer eigenen Zeile unter "Kegelkasse" und
  der Versionsnummer (vorher rechts abgeschnitten) und ist im gleichen Gelb wie der Update-Hinweis
  statt grün. Nach der Installation bleibt er wie bisher ausgeblendet. Die Anleitung, die der Button
  ohne Installationsdialog zeigt, hat für Firefox jetzt den richtigen Text (Menü ⋮, "Mehr", dann
  "App zum Startbildschirm hinzufügen"); vorher stand dort nur "Installieren".

## v0.99.38

Sicherheit (Fehlerprüfung 2026-11-12, Funde T1, T2, T7, T9, T10) und Datenschutz.

- **Passwort-Reset-Link (T1):** Der Link in der Mail wird aus der neuen Einstellung `PUBLIC_BASE_URL`
  gebaut und nicht mehr aus dem Host-Header der Anfrage. Ohne diese Einstellung gilt wie bisher
  der Host-Header (mit Warnung im Log) - bitte in der `.env` setzen.
- **Eigener Schlüssel für die Demo (T2):** Der Demo-Container nutzt `SECRET_KEY_DEMO`, damit ein
  Sitzungscookie der Demo nicht in der Produktion gilt. Ohne Angabe wird weiter `SECRET_KEY`
  verwendet. Nach der Umstellung müssen sich Demo-Benutzer einmal neu anmelden.
- **Mitgliederliste (T7):** `/members` ist nur noch für Admin, Kassierer und Kassenprüfer
  erreichbar. Vorher konnte jedes angemeldete Mitglied per Adresse E-Mail-Adressen und interne
  Notizen aller lesen.
- **Gesperrte Konten (T9):** Ein deaktiviertes Konto ist sofort abgemeldet, auch mit noch
  gültigem Sitzungscookie.
- **Admin-Konten geschützt (T10):** Das Login eines Admins (Rolle, Passwort, aktiv) und das
  Löschen eines Mitglieds mit Admin-Login kann nur noch ein Admin. Der einzige aktive Admin kann
  nicht deaktiviert, herabgestuft oder gelöscht werden.
- **Kassenprüfung:** "Barkasse laut System" und "Bank laut System" erscheinen als schreibgeschützte
  Felder im Stil der Eingabefelder.
- **Datenschutz:** Die Git-Historie wurde bereinigt (Arbeitsprotokoll mit Echtnamen entfernt, Namen
  in Kommentaren, Test und Commit-Texten durch erfundene ersetzt). Dabei haben sich alle
  Commit-Prüfsummen geändert; die Tags und Releases sind erhalten.
- Neue Prüfungen: `check_security_hardening` (12 Prüfungen).

## v0.99.37

"Monatsabschluss Bank" und "Monatsbeiträge" laufen Hand in Hand: Beiträge lassen sich entweder
automatisch über den Kontoauszug oder von Hand buchen, beide Seiten zeigen dieselben Zahlen.

- **PDF- und CSV-Karte im Monatsabschluss angeglichen:** Beide Karten sind jetzt gleich aufgebaut
  ("vorhanden" auf gleicher Höhe, "Anzeigen" und "Buchungen prüfen & übernehmen" bei beiden) und
  melden beide, wie viele Zeilen erkannt wurden, mit Eingängen/Ausgängen und dem Übernahmestand
  ("Noch nichts übernommen" / "x von y Zeilen übernommen" / "Alle y Zeilen sind übernommen").
  Kam eine Zeile aus der anderen Datei, steht deren Dateiname dabei.
- **Quelle PDF oder CSV bewusst wählbar:** Der Knopf der CSV-Karte öffnete bisher die PDF, wenn
  eine vorhanden war. Jetzt öffnet jede Karte genau ihre Datei (`?source=pdf|csv`). Eine Sperre der
  zweiten Quelle gibt es nicht, aber bereits übernommene Zeilen werden dort als "bereits
  übernommen" erkannt und nie doppelt gebucht; sind alle übernommen, heißt der Knopf "Übernahme ansehen".
- **Buchungsstand in "Monatsbeiträge":** Neue Spalte "Kassenbuch" je Mitglied (gebucht
  (Kontoauszug) / gebucht / teilweise gebucht / noch nicht gebucht) und neue Kennzahlen "Im
  Kassenbuch gebucht" und "Davon gebucht". Vorher stand dort nur "bezahlt", ob der Betrag auch im
  Kassenbuch steht, war nicht erkennbar.
- **Gleiche Zahlen auf beiden Seiten:** "Monatsabschluss Bank" zeigt "x / y bezahlt, z gebucht"
  mit denselben Werten wie "Monatsbeiträge". Die Zeile "… € gebucht" zählte bisher den bezahlten
  Betrag, nicht den gebuchten. Mitglieder mit Sollbetrag 0 € zählen jetzt auf beiden Seiten als
  erledigt (vorher blieb dort "9 / 10", obwohl der Monat abgeschlossen werden konnte).
- **Einstieg per PDF:** Die PDF-Karte im Monatsabschluss hatte keinen Knopf zum Übernehmen der
  Buchungen (nur die CSV-Karte). Beide Karten haben jetzt "Buchungen prüfen & übernehmen"; als
  Kontoauszug genügt PDF oder CSV (vorher galt nur das PDF als "vorhanden"). Neu: Hinweis, wie
  viele Buchungen schon übernommen sind, und ein Hinweis mit Weg zum Knopf "Aus Kontoauszug
  übernehmen", wenn Beiträge im Kassenbuch stehen, aber in "Monatsbeiträge" noch fehlen. Die
  Übernahme-Seite verlinkt zurück auf "Monatsbeiträge".
- **Keine Doppelbuchung bei CSV und PDF desselben Monats:** Eine Buchung, die schon aus einem
  anderen Kontoauszug-Dokument desselben Monats übernommen wurde (CSV statt PDF, Datei neu
  hochgeladen), wird als "bereits übernommen (aus …)" gezeigt und nicht erneut angeboten.
- **Zuordnung je Zahler:** Der Lernschlüssel enthält jetzt den Zahler. Vorher erbten alle Zeilen
  mit gleichem Zweck ("Kegelkasse") die zuletzt bestätigte Person, bei CSV-Dateien also meist die
  falsche. Alte Lernregeln ohne feste Person (z. B. Zinsen) gelten weiter, alte Regeln mit fester
  Person nicht mehr für beliebige Zahler.
- **Betrag bestimmt die Personenzahl:** Ist der Betrag ein Vielfaches des Monatsbeitrags, werden
  höchstens so viele Mitglieder vorgeschlagen ("Anna und Max Muster" mit 20 € = ein
  Mitglied, ein zufällig gleicher Vorname eines anderen Mitglieds wird nicht mehr als zweite
  Person vorgeschlagen). Bei zwei gleich guten Treffern für einen Beitrag wird keine Person
  geraten: Die Zeile ist nicht vorausgewählt, "Person wählen" erscheint.
- **Mitgliedsbeitrag ohne Person wird nicht mehr gebucht** (er hätte den Monat später blockiert);
  stattdessen ein deutlicher Hinweis.
- Testskript: neue Prüfungen "Zusammenspiel" (Buchungsstand auf beiden Seiten, Dublette über
  zwei Dokumente, Lernen je Zahler, Betragserkennung).

## v0.99.36

Kontoauszug-Import im Monatsabschluss ("Buchungen aus Kontoauszug prüfen & übernehmen"):

- **Übernommene Mitgliedsbeiträge zählen jetzt in Schritt 2 "Monatsbeiträge":** Bisher legte der
  Import nur Kassenbuch- und Kontobuchungen an; Schritt 2 blieb auf "0 / n erledigt", und ein
  späterer Abschluss dort hätte die Beiträge ein zweites Mal ins Kassenbuch und aufs Bankkonto
  gebucht. Jetzt wird jede übernommene Zeile "Mitgliedsbeitrag" zusätzlich als bezahlter
  Monatsbeitrag des Mitglieds eingetragen (Betrag, Wertstellung) und mit der Kassenbuchung
  verknüpft. Haben danach alle aktiven Mitglieder bezahlt, wird der Monat automatisch
  abgeschlossen, ohne erneute Kassenbuchung - aber nur im eindeutigen Fall. Gab es Hinweise
  (schon von Hand eingetragener Betrag, mehr als der Sollbetrag, Buchung ohne zuordenbares
  Mitglied), bleibt der Monat offen und wird nach Prüfung in Schritt 2 gespeichert.
- **Abschluss in Schritt 2 ohne Doppelbuchung:** Beim Abschluss wird je Mitglied nur noch der Teil
  gebucht, der nicht schon per Kontoauszug im Kassenbuch steht. Noch nicht eingetragene Beiträge
  aus dem Kontoauszug werden beim Speichern/Bestätigen automatisch eingetragen. Steht ein
  Beitrag aus dem Kontoauszug ohne zuordenbares Mitglied im Kassenbuch, wird der Monat nicht
  abgeschlossen (Hinweis mit Namen). Per Kontoauszug gebuchte Beträge lassen sich in Schritt 2
  nicht herabsetzen (dafür die Buchung im Kassenbuch stornieren).
- **Storno:** Wird ein übernommener Beitrag im Kassenbuch storniert, steht er in Schritt 2 wieder
  als offen, solange der Monat noch nicht verbucht ist; bei einem verbuchten Monat erscheint ein
  deutlicher Hinweis.
- **Bereits früher übernommene Beiträge:** Schritt 2 zeigt sie an und bietet "Aus Kontoauszug
  übernehmen" an; ist der Monat schon verbucht, erscheint stattdessen ein Hinweis auf eine
  mögliche Doppelbuchung.
- **Zinsgutschrift als echte Zinsbuchung:** Die Zinsgutschrift der Bank (auch "Abrechnung … siehe
  Anlage" bzw. "ABSCHLUSS") wird als Zinsbuchung mit Brutto, Kapitalertragsteuer, Soli,
  Kirchensteuer und Netto erfasst (aus dem Rechnungsabschluss des Auszugs oder zurückgerechnet),
  mit Schutz gegen Doppelbuchung; Schritt 3 "Zinsen" gilt damit als erledigt.
- **PDF-Kontoauszüge im Sparkassen-Stil** werden aus dem Seitentext gelesen (Datum direkt am
  Buchungstext, Folgezeilen als Verwendungszweck); vorher wurden dort oft keine Zeilen gefunden.
- **Betrag auf mehrere Mitglieder aufteilen** (z. B. Ehepaar überweist gemeinsam): bis zu acht
  Anteile je Zeile, gleichmäßig vorbelegt; gebucht wird nur, wenn die Summe stimmt.
- **Namenserkennung:** Umlaute, ß und Akzente werden vereinheitlicht ("Lücke"/"Luecke",
  "Meßner"/"Messner"); Vor- und Nachname zusammen haben Vorrang vor einem gleichen Nachnamen.
- Die Auswahl zwischen CSV und PDF bucht nichts mehr, sie speichert nur die Wahl.
- `.gitignore`: echte Kontoauszüge (CSV/PDF) gelangen nicht ins Repository.
- Testskript: neue Prüfungen zum Import der Monatsbeiträge (voller Monat, Rest in Schritt 2,
  Herabsetzen, Storno, Altbuchungen per Knopf und beim Speichern, nicht zuordenbare Buchung,
  Handbetrag + Import, Abschluss ohne Import wie bisher), zum PDF-Text-Parser, zur
  Zinsaufschlüsselung, zur Namenserkennung und zur Aufteilung. Die Prüfungen räumen ihre
  Einträge im Revisionsprotokoll wieder auf.

## v0.99.35

- **Kegelkasse als App aufs Handy (PWA):** Die Weboberfläche lässt sich jetzt auf dem Startbildschirm
  installieren und startet dann im eigenen Fenster ohne Browserleiste, mit Kegel-Icon und
  dunkelgrüner Statusleiste. Android/Chrome: Menü → "App installieren" bzw. "Zum Startbildschirm
  hinzufügen". iPhone/Safari: Teilen → "Zum Home-Bildschirm". Voraussetzung ist ein Zugriff über
  HTTPS (z. B. über den Reverse Proxy), im reinen Heimnetz per `http://<nas-ip>:<port>` bietet der
  Browser die Installation nicht an.
- **Bewusst ohne Offline-Daten:** Seiten mit Vereins- und Finanzdaten werden nie auf dem Handy
  zwischengespeichert, sie kommen immer vom Server (Rechte, Abmeldung, Datenschutz). Ohne
  Verbindung erscheint eine Hinweisseite mit "Erneut versuchen". Zwischengespeichert werden nur
  statische Dateien (Icons, Diagramm-Skript); der Cache wird bei jedem Versionswechsel erneuert.
- Neu: `routes/pwa.py` (`/manifest.webmanifest`, `/service-worker.js`, `/offline`, alle ohne
  Anmeldung erreichbar, auch vor der Ersteinrichtung), Vorlagen `service_worker.js` und
  `offline.html`, Icons unter `static/pwa/` (erzeugbar mit `scripts/erzeuge_pwa_icons.py`),
  Einbindung in `base.html`.
- **Button "App installieren"** in der Kopfzeile (auch auf der Login-Seite). Er erscheint nur auf
  Handys und Tablets (Android, iPhone, iPad) und nur, solange die App noch nicht installiert ist;
  am PC bleibt er unsichtbar. Chrome, Edge und Samsung Internet auf Android öffnen direkt den
  Installationsdialog. Firefox (Android) sowie alle Browser auf iPhone/iPad kennen diesen Dialog
  nicht, dort zeigt der Button eine kurze Anleitung (Firefox: Menü → "Installieren"; iOS:
  Teilen-Symbol → "Zum Home-Bildschirm").
- Testskript: neue Prüfungen `check_pwa` (Manifest, Icons, Service-Worker-Scope, Offline-Seite,
  Einbindung in die Seiten, Button standardmäßig ausgeblendet).

## v0.99.34

- **Gastkegler im Kassenbuch erkennbar:** Die Barzahlung eines Gastes steht im Kassenbuch jetzt mit
  "(Gastkegler)" hinter dem Namen, im Grund als "Barzahlung Gastkegler (Gastgebühr/Strafen) Kegelabend
  <Datum>" und in der Notiz mit dem Zusatz "Gastkegler, kein Strafkonto". Auch die zugehörige
  Kontobuchung und die Audit-Zeile der Abrechnung nennen den Gastkegler. Kategorie
  ("Barzahlung Strafen") und alle Beträge bleiben unverändert, Buchungen von Mitgliedern ebenfalls.
- **Storno einer Gast-Barzahlung:** Beim Stornieren im Kassenbuch erschien bei Gästen fälschlich der
  Hinweis, das Strafkonto sei nicht zurückgebucht worden. Gäste haben kein Strafkonto, der Hinweis
  entfällt jetzt für sie.
- Testskript: neue Prüfung, die eine Abrechnung mit Gast und Mitglied durchspielt (Kassenbuch-Texte,
  Kontobuchung, Storno).

## v0.99.33

- **Grundeinstellungen: neue Reihenfolge der Karten.** "Gastgebühr" und "Gast: Strafen zusätzlich
  zur Gastgebühr?" stehen jetzt (in dieser Reihenfolge) zwischen "Fehlen unentschuldigt" und
  "Bahnkosten Standard"; die Gast-Regel steht nicht mehr am Ende der Seite. Nur die Anzeige
  ändert sich, Werte und Berechnung bleiben unverändert.
- Testskript: neue Prüfung der Kartenreihenfolge.

## v0.99.32

- **Gast-Regel wirkte nicht:** Wurde die Regel "Gast: Strafen zusätzlich zur Gastgebühr?" am
  selben Tag wie ein bestehender Eintrag neu angelegt (z. B. der automatische Startwert),
  entschied bei gleichem Gültigkeitsdatum ein beliebiger Eintrag - der neue Wert "Nein" blieb
  wirkungslos. Jetzt gilt bei gleichem Datum immer der zuletzt angelegte Eintrag. Dasselbe gilt
  nun auch für die Euro-Werte (Gastgebühr, Beiträge, Strafen usw.) und die Anzeige "Aktuelle Werte".
- **Gast-Regel wird wie die anderen Werte angelegt:** Über "+ Neuen Wert anlegen" in den
  Grundeinstellungen lässt sich jetzt "Gast: Strafen zusätzlich zur Gastgebühr?" auswählen; statt
  eines Euro-Betrags erscheint dann die Auswahl Ja/Nein. Der zusätzliche Knopf "Neue Regel für
  Gast-Strafen anlegen" und die zugehörige Seite entfallen.
- Testskript: neue Prüfungen für die Gast-Regel (Formular, Gleichstand beim Datum, Berechnung
  für Gäste mit "Ja" und "Nein").

## v0.99.31

- **Gastkegler: Barzahlung wird jetzt korrekt verbucht.** Gäste tauchten im Schritt
  "Barzahlungen erfassen" gar nicht auf (Template und Verbuchung filterten hart auf
  Mitglieder), wodurch Gastgebühr und Strafen eines Gastes nirgends in Barkasse,
  Kassenbuch oder Auswertungen ankamen. Gäste erscheinen jetzt in der Barzahlungs-Tabelle,
  müssen den fälligen Betrag vollständig bar bezahlen (kein Strafkonto für Gäste), und die
  Zahlung wird korrekt gebucht.
- **Neu:** In den Beitragseinstellungen kann jetzt festgelegt werden, ob Gäste neben der
  festen Gastgebühr auch die Strafen des Abends zahlen (datumsversioniert, wie
  Gastgebühr/Grundbeiträge). Voreingestellt ist "Ja" (bisheriges Verhalten), für vergangene
  Abende ändert sich dadurch nichts.

## v0.99.30

- **Gleichstand zeigt jetzt einen geteilten Platz:** Bei "Pumpenkönig", "Kranzkönig" und der
  Fehltage-Rangliste (persönliche Dashboard-Karte "Meine Statistik" und /reports) wurde bei
  Punktgleichheit einfach durchgezählt (z. B. 1./2./3./4.), obwohl mehrere Mitglieder denselben
  Wert hatten. Jetzt bekommen alle Gleichstand-Fälle denselben (geteilten) Platz, der nächste
  Platz wird korrekt übersprungen (z. B. 1,1,1,4 statt 1,2,3,4). Betraf konkret die eigene
  Fehltage-Rang-Anzeige mehrerer Mitglieder in der laufenden Saison.
- **Pumpen/Kränze zählen nicht mehr für entschuldigt/unentschuldigt fehlende Teilnehmer:** Wurde
  für jemanden zuerst eine Strafanzahl eingetragen und der Status danach auf "fehlt" geändert,
  blieb die Anzahl gespeichert und zählte fälschlich im eigenen "Pumpen"/"Kränze"-Zähler mit -
  obwohl dafür korrekt kein Geld berechnet wurde. Die Zählung filtert jetzt wie die
  Geldberechnung nur noch anwesende Teilnehmer und Gäste.
- Das persönliche "Offene Strafen"/Guthaben auf dem Dashboard wurde geprüft (Gegenrechnung gegen
  alle Buchungskategorien) und ist bereits korrekt - keine Änderung nötig.
- Testskript: zwei neue Checks für die geteilten Ränge und die Zählstrafen-Korrektur.

## v0.99.29

- **"Meine Statistik" jetzt für jede Rolle sichtbar:** Die Dashboard-Karte
  "Meine Statistik" mit dem eigenen offenen Strafkonto bzw. Guthaben wurde
  bisher nur bei Rolle "Mitglied" angezeigt. Admins, Kassierer/-innen und
  Kassenprüfer/-innen, die selbst als Vereinsmitglied verknüpft sind, sahen
  ihren eigenen Saldo nirgends auf dem Dashboard, obwohl er korrekt berechnet
  wurde. Die Karte erscheint jetzt für jeden angemeldeten Nutzer mit
  verknüpftem Mitgliedsprofil, unabhängig von der Rolle.

## v0.99.28

- **Ansehen legt keine Daten mehr an (T5):** Beim Öffnen eines Kegelabends
  ohne Teilnehmer wurden bisher automatisch alle aktiven Mitglieder als
  "anwesend" angelegt und gespeichert - auch für abgeschlossene Abende und
  auch beim Ansehen durch den Kassenprüfer (reine Leserolle). Das passiert
  jetzt nur noch als Fallback für einen **offenen** Abend und nicht mehr für
  die Rolle Kassenprüfer. Im Normalbetrieb ändert sich nichts, weil neue
  Abende ihre Teilnehmer schon beim Anlegen bekommen; in der Produktiv-
  Datenbank war der Pfad nicht betroffen. Schutz vor einem theoretischen
  Fall: ein importierter, abgeschlossener Altabend ohne Teilnehmer hätte
  beim Öffnen rückwirkend alle Mitglieder als anwesend bekommen und die
  Anwesenheitsstatistik verfälscht.
- Testskript: neuer Check für diesen Ablauf.

## v0.99.27

- **Kassenbuch-Storno bucht das Strafkonto zurück (F11):** Wird eine
  automatisch aus der Kegelabend-Abrechnung erzeugte Buchung "Barzahlung
  Strafen" im Kassenbuch storniert, führt das Strafkonto des Mitglieds die
  Zahlung wieder als offen (neue Buchung "Storno Barzahlung", Kategorie
  `cash_payment_void`). Vorher sank nur der Kassenstand, das Mitglied galt
  weiter als "bezahlt". Die Zahlungssummen in den Auswertungen rechnen
  Zahlung und Storno gegeneinander auf.
- Dafür gibt es eine neue Spalte `cashbook_entries.penalty_transaction_id`
  (wird beim Start automatisch angelegt). **Nur neue Abrechnungen** werden
  verknüpft: Bei älteren "Barzahlung Strafen"-Einträgen kann nichts
  automatisch zurückgebucht werden, das Storno zeigt dann einen deutlichen
  Hinweis, das Strafkonto manuell zu prüfen. Passt die verknüpfte
  Strafkonto-Buchung nicht mehr (z. B. nach erneuter Abrechnung), wird
  ebenfalls nichts zurückgebucht, sondern gewarnt.
- Testskript: neuer Check für diesen Ablauf, veralteter Hinweis auf die
  entfernte Testdatenbank-Umschaltung in der Abbruchmeldung korrigiert.

## v0.99.26

- Dashboard: Bei einem aktiven Kegelabend zeigt die Karte "Aktiver Kegelabend"
  jetzt zusätzlich den Countdown zu diesem Abend ("Heute" bzw. "in N Tagen"),
  statt nur Datum und Status-Hinweis. Es wird bewusst nur der Countdown des
  aktiven Abends angezeigt, nicht der Termin danach.

## v0.99.25

- **Regression aus v0.99.23 behoben:** "Aktiver Kegelabend" wird wieder
  unabhängig vom Datum erkannt (nur noch nach Status open/settlement/
  lane_cost). Der in v0.99.23 eingeführte Datumsfilter hatte einen
  alltäglichen Arbeitsablauf gebrochen - Kegelabende werden oft Tage vorher
  angelegt, um bereits bekannte Abmeldungen einzutragen, und sollen dabei
  weiterhin als "Aktiver Kegelabend" mit Status-Hinweis erscheinen statt als
  normaler Termin mit Countdown zum übernächsten Abend.

## v0.99.24

- Die versteckte Testdatenbank-Umschaltung (Logo oben links, Testmodus-Banner
  mit "Zurück zur echten Vereinsdatenbank") wurde komplett entfernt. Sie war
  seit Einführung des separaten Demo-Containers (Port 8092) redundant und
  eine unnötige Angriffsfläche. Die Demo-/Testdatenbank ist jetzt
  ausschließlich über den eigenen Port erreichbar; ein Umschalten zwischen
  Produktiv- und Testdatenbank innerhalb eines laufenden Containers ist
  nicht mehr möglich. Der Einrichtungsassistent für neue Installationen
  ("Demo ausprobieren" bei der Ersteinrichtung) ist davon nicht betroffen.

## v0.99.23

Größere Fehlerprüfung (technisch, fachlich, Sicherheit, Mobile-Bedienung),
Details in `FEHLERPRUEFUNG_2026-09-14.md`/`OFFENE_PUNKTE.md`. 25 von 27
gefundenen Punkten behoben:

- **Sicherheit:** Rollen-Eskalation über das Mitgliederformular geschlossen
  (ein Kassierer-Konto konnte sich selbst zum Admin machen); Testdatenbank-
  Umschalten vor dem Login verlangt jetzt eine Admin-Anmeldung statt komplett
  offen zu sein; gespeichertes XSS über als "Dokument" hochgeladene
  HTML-Dateien geschlossen (Download statt Inline-Vorschau); `/reports`
  zeigte bislang jedem Mitglied die Finanzdaten aller anderen an, jetzt nur
  noch Admin/Kassierer/Kassenprüfer; einfacher Login-Lockout gegen
  Passwort-Raten; CSV-/Formel-Injection-Schutz im Export; optionales
  `SESSION_COOKIE_SECURE`.
- **Fachlich:** Ein im Voraus angelegter, zukünftiger Kegelabend wurde
  überall fälschlich als "gerade laufend" behandelt (verfrühte "Strafen
  erfassen"-Aufforderung, verschwindender Countdown auf dem Dashboard) - an
  allen 4 betroffenen Stellen durch einen Datumsfilter behoben. Zinsen und
  Kassenprüfung rechneten mit dem heutigen statt dem historischen
  Kontostand der jeweiligen Periode. Kegelabend löschen/korrigieren konnte
  durch ein zu ungenaues Textmuster Kassenbuchungen anderer Kegelabende
  mitlöschen. Weitere Korrekturen: Rundungsfehler bei Fehlgeld, fehlende
  Jahresabschluss-Sperren bei Strafgeld/Monatsbeiträgen, hängengebliebene
  Kegelabende blockierten den Jahresabschluss nicht, Startbestände ohne
  Revisionsprotokoll, überlappende Zinsperioden nicht als Dublette erkannt,
  Monatsbeitrag mit 0 € Soll blockierte den Monatsabschluss dauerhaft.
- **Mobile:** Hauptmenüs (Finanzen/Einstellungen/Administration/
  Auswertungen) öffneten sich bisher nur per Maus-Hover und waren auf dem
  Handy vermutlich gar nicht erreichbar - jetzt zusätzlich per Klick/Tipp/
  Tastatur bedienbar. Zähl-Buttons und Tabellen-Buttons für Touch vergrößert,
  Zifferntastatur für das Trefferzahl-Feld, Diagramme reagieren jetzt auch
  auf Antippen.
- **Technisch:** diverses Exception-Handling und Validierungslücken
  geschlossen (doppelter Benutzername, ungültige Formularwerte, E-Mail-
  Format).

## v0.99.21

- Monatsabschluss: neuer Review-Assistent "Buchungen aus Kontoauszug prüfen & übernehmen" (`/finance/monthly-bank-closing/csv-import`, verlinkt vom Monatsabschluss aus) für die zuvor nur als Vorschau nutzbare Kontoauszug-CSV. Jede CSV-Zeile bekommt einen vorausgefüllten Vorschlag für Kategorie/Person mit Konfidenz-Badge (**gelernt** = exakter Treffer aus einer früheren Bestätigung, **vermutet** = Mitgliedsname im Text erkannt, **kein Vorschlag** = manuell auszuwählen), dazu ein rein informativer Dubletten-Hinweis gegen bereits gebuchte Monatsbeiträge. Gebucht wird nur, was bewusst per Checkbox ausgewählt und bestätigt wird; bereits übernommene Zeilen sind bei erneutem Aufruf gesperrt, gesperrte Geschäftsjahre werden automatisch übersprungen. Jede Bestätigung merkt sich die (ggf. korrigierte) Zuordnung für künftige, ähnliche Buchungen (z. B. wiederkehrende Lastschriften mit wechselnder Belegnummer).
- Dabei bei der Durchsicht gefunden und behoben: eine stornierte CSV-Buchung blieb bisher dauerhaft als "bereits übernommen" gesperrt statt nach dem Stornieren erneut zur Übernahme angeboten zu werden; ein doppelt übermittelter Auswahlwert im selben Formular-Abschicken konnte dieselbe CSV-Zeile doppelt buchen.

## v0.99.17

- Dashboard-Fehler behoben: Mitglieder (Rolle "member") sahen die Kachel "Offene Monatsbeiträge" auf dem Dashboard, aber der Link führte auf die Admin-/Kassierer-Seite `/finance/monthly-contributions`, die für ihre Rolle gesperrt ist (403-Fehler). Neue schreibgeschützte Seite "Meine Monatsbeiträge" (`/finance/my-monthly-contributions`) zeigt Mitgliedern jetzt mindestens ihren eigenen Zahlungsstand der letzten 12 Monate (Soll, eingegangen, Wertstellung, Status); die Dashboard-Kachel verlinkt für Mitglieder dorthin.

## v0.99.16

- Datensicherung: zwei echte Fehler im wiederhergestellten Formular für "Automatische Sicherungen"/Cloud-Ziel behoben, gefunden bei einer gezielten UI-Durchsicht und selbst mit echten Anfragen gegen die App nachgestellt:
  - WebDAV-Zieleinstellungen (URL/Benutzer/Passwort) ließen sich über die Oberfläche gar nicht speichern - der Haupt-Button "Einstellungen speichern" hat serverseitig nur die Zeitplan-Felder gespeichert, nie das Cloud-Ziel. Jetzt schickt der Klick zusätzlich im Hintergrund einmal die Cloud-Ziel-Felder mit, unsichtbar für den Nutzer (keine Änderung an Aussehen oder Bedienung).
  - Die Buttons "Mit Dropbox/Google Drive/OneDrive verbinden" und "Ziel testen" haben nie ihre eigentliche Aktion ausgelöst, sondern immer nur die Zeitplan-Einstellungen erneut gespeichert - Ursache war ein verstecktes Formularfeld mit demselben Namen wie die Buttons, dessen Wert beim Absenden immer Vorrang hatte. Behoben, ohne am Aussehen etwas zu ändern.

## v0.99.15

- Datensicherung: eigenes Kegelkasse-Design (Akkordeon-Bereiche, Status-Übersicht, Datenbankgröße/Tabellen/Einträge) wiederhergestellt. Die Umstellung auf das gemeinsame DeveloperKit-Backup-Modul (v0.99.13) hatte die Seite vorübergehend auf dessen generisches, unstyled Basis-Template umgestellt — die Funktionslogik lief unverändert weiter, aber Optik und die aufklappbaren Akkordeon-Abschnitte fehlten. Jetzt über ein eigenes Kegelkasse-Template (`app/templates/backup/uebersicht.html`, überschreibt das DeveloperKit-Template gezielt nur für diese eine Seite) gelöst, ohne die gemeinsame Modul-Architektur wieder aufzugeben.

## v0.99.14

- Beim Deploy von v0.99.13 gegen die echte Vereinsdatenbank gefunden: die bereits vorhandenen 9 Sicherungen (im alten Dateinamensformat) tauchten nach der Umstellung in der neuen Backup-Übersicht nicht mehr auf - über den Dateipfad wären sie zwar weiterhin wiederherstellbar gewesen, aber unsichtbar. Behoben in DeveloperKit v0.1.10 (`DEVELOPERKIT_VERSION` entsprechend angehoben).

## v0.99.13

- **Datensicherung auf das gemeinsame DeveloperKit-Backup-Modul umgestellt.** Die allgemeine Datensicherung (lokale Sicherungen, automatische Zeitplanung, Cloud-Ziele, Verschlüsselung) läuft jetzt über dasselbe, auch von KleinvermieterLotse genutzte Modul statt über eigenständigen Kegelkasse-Code - neu erreichbar unter Administration → Datensicherung (`/verwaltung/backups`, vorher `/backups`). Bestehende Backup-Einstellungen (Zeitplan, Cloud-Zugangsdaten, Verschlüsselung) wurden automatisch übernommen, bereits vorhandene Sicherungs-ZIPs im alten Format bleiben lesbar und wiederherstellbar - kein Datenverlust-Risiko beim Umstieg.
- Der **Vereins-Export/-Import** (Administration → Import/Export, Umzug/Archivierung/Wiederverwendung in der öffentlichen Version) bleibt unverändert eigenständiger Kegelkasse-Code, unabhängig von der allgemeinen Datensicherung.
- Dabei im gemeinsamen Modul gefunden und behoben: eine Wiederherstellung oder ein Vereins-Import legt vorher automatisch eine Sicherheitskopie an - war dabei ein Cloud-Ziel (z.B. Dropbox) konfiguriert, aber gerade nicht erreichbar, wurde die komplette Wiederherstellung/der Import blockiert, obwohl die lokale Sicherheitskopie längst erfolgreich geschrieben war. Betrifft jetzt auch KleinvermieterLotse (siehe DeveloperKit v0.1.9).
- Internes: `tests/run_checks.py` auf den neuen Pfad umgestellt; End-to-End gegen eine echte Kopie der Demo-Datenbank sowie echte, im alten Format erstellte Sicherungs-ZIPs getestet (Rückwärtskompatibilität, Einstellungs-Migration, Vereins-Export/-Import-Rundlauf, Einrichtungsassistent-Wiederherstellung).

## v0.99.12

- Revisionsprotokoll: neuer Bereich "🧹 Revisionsprotokoll bereinigen" (nur für Admins). Aufbewahrungsfrist wählbar (nie/90 Tage/180 Tage/1/2/5 Jahre) - betrifft ausschließlich rein operative Kategorien (Datensicherung, System, Vereins-Import, Vereins-Export) ohne dauerhaften Beweiswert für eine Kassenprüfung; finanziell/rechtlich relevante Einträge (Finanzen, Kegelabende, Mitglieder, Einstellungen, Strafarten, Jahresabschluss, Dokumente, Zinsen) bleiben davon immer unberührt. Läuft automatisch höchstens einmal täglich im Hintergrund, zusätzlich manuelles Einzel-/Sammel-Löschen einzelner Einträge über Auswahl-Checkboxen möglich. Kategorie-Filter der Übersicht um alle tatsächlich verwendeten Kategorien ergänzt (vorher fehlten z.B. Jahresabschluss/Zinsen als Filter, "Dokumente"/"Datensicherung" stimmten nicht mit den echten Kategorienamen überein).
- Dabei gefunden und behoben: Löschen von Revisionsprotokoll-Einträgen (manuell wie automatisch) konnte in einem Sonderfall wirkungslos bleiben - wurde ausgerechnet der zuletzt angelegte Eintrag der gesamten Tabelle gelöscht, vergab SQLite die frei gewordene ID sofort an den direkt danach geschriebenen "X Einträge gelöscht"-Protokolleintrag selbst weiter, wodurch der gelöschte Eintrag scheinbar weiter existierte (tatsächlich war es ein neuer Eintrag mit zufällig gleicher ID). Behoben, indem der "gelöscht"-Protokolleintrag jetzt immer vor der eigentlichen Löschung geschrieben wird.
- Seiten "Strafen erfassen" und "Kegelabend abgeschlossen" nutzen auf breiten Monitoren (z. B. 16:10) jetzt die volle verfügbare Bildschirmbreite statt einer festen Höchstbreite. Zusätzlich bleibt die horizontale Scrollleiste der Tabelle immer am unteren Bildschirmrand erreichbar, auch bei einer langen Teilnehmerliste - man muss nicht mehr erst ganz nach unten scrollen, um sie zu erreichen.
- Datensicherung: die Einrichtungshinweise zu WebDAV/Dropbox/Google Drive/OneDrive stehen jetzt hinter einem kleinen "ⓘ"-Symbol statt dauerhaft im Weg zu sein. Bei Dropbox/Google Drive zusätzlich ein neuer Hinweis: wurde die Berechtigung nachträglich in der jeweiligen App-Konsole geändert, muss die bestehende Verbindung erst getrennt und neu hergestellt werden, sonst schlägt der Upload weiter fehl (reale Fehlermeldung einer Session mit einer fehlenden `files.content.write`-Berechtigung als Anlass).
- Auswertungen → Export: die Buttons "...exportieren"/"...erstellen" der Export-Kacheln sitzen jetzt bündig unten, unabhängig davon wie viele Felder eine Kachel hat.

## v0.99.11

- Internes: dauerhaftes Testskript `app/tests/run_checks.py` ins Repo aufgenommen (per `docker exec kegelkasse python3 tests/run_checks.py` ausführbar). Prüft neben allen wichtigen Seiten (GET) jetzt auch die wichtigsten schreibenden Abläufe (Konto bearbeiten, Passwort vergessen, Admin-Einstellung ändern, Sicherung erstellen/prüfen/löschen, Kegelabend anlegen/absagen) mit echter Zustandsänderung und räumt sich danach selbst wieder auf. Keine sichtbaren Änderungen für Nutzer - reine Absicherung gegen künftige Regressionen wie den audit_log-Fund in v0.99.9, den ein reiner GET-Test nie gefunden hätte.

## v0.99.10

- Datensicherung: Verschlüsselung für das zusätzliche Cloud-Ziel (Dropbox/WebDAV/Google Drive/OneDrive), auf Nutzerwunsch mit zwei wählbaren Methoden (Administration → Datensicherung → "Verschlüsselung für Cloud-Sicherungen"):
  - **Schlüsselpaar**: kein Passwort nötig. Der private Schlüssel wird beim Erzeugen einmalig zum Download angeboten und nirgends gespeichert; automatische Sicherungen laufen danach ganz ohne weitere Eingabe verschlüsselt weiter.
  - **Passwort**: klassisches, auf dem Server hinterlegtes Passwort.
  - Die **lokale** Sicherung bleibt in beiden Fällen bewusst unverschlüsselt und sofort wiederherstellbar wie bisher - nur die Kopie, die an das externe Ziel hochgeladen wird, ist geschützt. Verliert man Schlüssel oder Passwort, bleiben die lokalen Sicherungen trotzdem uneingeschränkt nutzbar.
  - Neuer Bereich "Verschlüsselte Cloud-Sicherung wiederherstellen" zum Hochladen einer aus der Cloud heruntergeladenen `.enc`-Datei samt privater Schlüsseldatei bzw. Passwort.

## v0.99.9

Aus einer kompletten Code-Durchsicht der heutigen Session gefunden und behoben:

- Kritischer Fehler behoben: Eigenes Konto bearbeiten (Benutzername/E-Mail/Passwort ändern), "Passwort vergessen" und die Ersteinrichtung (/setup) warfen einen Internal Server Error, sobald tatsächlich eine Änderung gespeichert wurde - eine beim Aufteilen von app.py vergessene Import-Zeile fürs Revisionsprotokoll. Betraf nur diese drei Bereiche, alle anderen Seiten waren nicht betroffen.
- Jahresabschluss-Einträge im Revisionsprotokoll und Export zeigten Notiz, Bestätigt-von und Bestätigt-am nicht mehr an (beim Aufteilen von app.py versehentlich weggefallen) - wieder ergänzt.
- Kleine Aufräumarbeiten ohne sichtbare Auswirkung: doppelte Logo-Statusabfrage im Adminbereich entfernt, und "python app.py" direkt starten (falsche Startmethode, die zum in v0.99.6 behobenen Absturz-Bug zurückführen würde) bricht jetzt mit einer klaren Fehlermeldung ab statt einen kaputten Server zu starten.

## v0.99.8

- Auswertungen → Export: neue Kachel "Kegelabend" für ein druckbares Protokoll eines einzelnen abgeschlossenen Kegelabends (Querformat-PDF) - als Papier-Rückfallebene, falls die App mal nicht erreichbar ist. Vorausgewählt ist immer der zuletzt abgeschlossene Abend, ein gerade laufender oder ausgefallener Abend steht nie zur Auswahl. Enthält Teilnehmerliste mit Anwesenheit, Strafen je Strafart, korrekt verrechnete Endsumme je Person (inkl. Fehlgeld/Gastbeitrag/Rundenanteil), Bahnkosten, Strafensumme, tatsächlichen Barkassenstand direkt nach diesem Abend, Vereinslogo und Unterschriftenzeile.

## v0.99.7

- Datensicherung/Cloud-Ziele (Dropbox, Google Drive, OneDrive): App-Key/Client-ID und Secret gingen bisher verloren, wenn man direkt auf "Verbinden" klickte, ohne vorher extra auf "Speichern" zu klicken - die Zugangsdaten wurden nie abgeschickt. "Verbinden" speichert jetzt automatisch mit. Zugangsdaten bleiben außerdem jetzt auch nach einem Fehler erhalten und werden nicht mehr blind geleert.
- Alle Zugangsdaten-Felder bei der Datensicherung (WebDAV-Passwort, Dropbox-/Google-/OneDrive-Secret) zeigen den gespeicherten Wert jetzt mit einem 👁-Symbol an, mit dem man ihn bei Bedarf im Klartext einblenden kann, statt ihn nur "gespeichert, unsichtbar" anzuzeigen.

## v0.99.6

- Kritischer Fehler behoben: Administration, Kassenbuch, Zinsen, Monatsbeiträge und weitere Bereiche konnten im laufenden Betrieb einen "Internal Server Error" werfen. Ursache war ein technisches Detail aus der Code-Struktur-Aufteilung (v0.99.3): der Programmstart lud app.py unter einem anderen internen Namen, sodass es beim ersten Aufruf einer betroffenen Seite nach dem Serverstart intern doppelt geladen wurde. Jetzt wird die App über einen sauberen Startpunkt geladen, der Fehler kann nicht mehr auftreten.

## v0.99.5

- Vereinslogo: Admin kann jetzt einstellen, ob das hochgeladene Logo (zusätzlich zu PDF-Exporten) auch in der App angezeigt wird - aus, in der Kopfzeile auf allen Seiten, oder in der Kopfzeile und groß auf der Anmeldeseite (Administration → Vereinslogo). Standardmäßig aus, keine Änderung am bisherigen Verhalten ohne Admin-Aktion.

## v0.99.4

- Bahnkosten-Eingabefeld: der vorgeschlagene Wert wird jetzt beim ersten Reinklicken automatisch geleert, statt manuell markiert/gelöscht werden zu müssen
- Kegelabend-Abschluss: die Bestätigungsseite "Kegelabend abgeschlossen" nach dem Erfassen der Bahnkosten kann jetzt in den Admin-Einstellungen ein-/ausgeschaltet werden (Administration → Kegelabend-Ablauf); standardmäßig aus, man landet direkt wieder bei der Kegelabend-Übersicht
- Datensicherung: bei "Vorhandene Sicherungen" können jetzt mehrere Sicherungen ausgewählt und gemeinsam gelöscht werden

## v0.99.3

- Internes Aufräumen: app.py (früher ~9100 Zeilen) in über 20 kleinere, nach Fachbereich benannte Dateien aufgeteilt (services/ für Hilfsfunktionen, routes/ für die einzelnen Programmbereiche wie Kegelabende, Kassenbuch, Zinsen, Jahresabschluss, Datensicherung, Berichte). Keine sichtbaren Änderungen für Nutzer - jeder Schritt wurde einzeln gegen die laufende Vereinsdatenbank getestet (alle Seiten, zusätzlich vollständige End-to-End-Tests für Kegelabend-Ablauf, Kassenbuch, Zinsen, Backups, Vereins-Export).

## v0.99.2

- Datensicherung: Status-Anzeige zeigt jetzt korrekt Fehler an (vorher wurde bei jedem gespeicherten Ergebnis fälschlich "Backup erfolgreich" grün angezeigt, auch wenn z. B. die Kopie zu Dropbox fehlgeschlagen war)
- Datensicherung: Verbindungsstatus zum zusätzlichen Sicherungsziel (Dropbox/Google Drive/OneDrive) wird jetzt deutlich sichtbar gemacht (verbunden/nicht verbunden)
- Datensicherung: ein fehlgeschlagener Verbindungstest wird jetzt ebenfalls im Status gespeichert, nicht nur bei Erfolg

## v0.99.1

- Globale Suche um das Revisionsprotokoll erweitert
- Kassenprüfungs-Erinnerung im Dashboard

## v0.99.0

Große Sammel-Version: praktisch alle priorisierten Restarbeiten vor Version 1.0 abgeschlossen.

- Revisionsprotokoll: Vorher/Nachher zeigt nur noch geänderte Felder, Datumsfilter, Verlauf zu einem einzelnen Mitglied/Kegelabend
- Zinsmodul: Rundungseinstellung wird bei der Steuerberechnung jetzt korrekt berücksichtigt, neue Zinsstatistik/-berichte
- Kassenprüfung und Zinsen: neue Exporte (PDF/Excel/CSV)
- Jahresabschluss: Schreibsperre für abgeschlossene Jahre, neuer übersichtlicher Jahresbericht-Export
- Statistiken: neue Diagramme (Trends, Jahresvergleiche), neue Seite "Meine Statistik"
- PDF-Export: Fußzeilen, moderneres Layout, eigenes Vereinslogo hochladbar
- Datensicherung: Dropbox, Google Drive und OneDrive als externe Ziele angebunden
- Dashboard: Admin kann einzelne Karten ein-/ausblenden
- Feinschliff: Akkordeon-Bereiche mit gemerktem Zustand, Menü-Dopplungen behoben, Erledigungs-Badge, neue globale Suche

## v0.98.36

- Administration-Menü aufgeräumt.
- `Datensicherung` enthält nur noch Backup, Restore, automatische Sicherungen und Backup-Ziele.
- Neuer Bereich `Import & Export` für Vereins-Export, Vereins-Import und Auswertungs-Exporte.
- Vereins-Import/Export aus der Datensicherung herausgelöst.
