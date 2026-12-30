# Lokal einrichten

Diese Anleitung gilt für die Versionen nach 0.3.0. Für 0.3.0 lies [die Anleitung dieser Version](https://github.com/lumilang/lumilang-homeassistant/blob/v0.3.0/docs/local-setup.de.md).

LumiLang-Panels und Home Assistant arbeiten in deinem Heimnetz zusammen, ohne LumiLang-Konto und ohne LumiLang-Cloud.
Ein Panel spricht mit Home Assistant über ein WebSocket an dessen eigener Adresse, deshalb lauscht auf deinem Rechner
nichts Neues und in der Firewall ist nichts zu öffnen. Der eigene Broker von LumiLang in Home Assistant bedient die
Panels. Betreibst du einen eigenen MQTT-Server, kannst du ein Panel stattdessen von Hand mit diesem verbinden. (In English: [local-setup.md](local-setup.md).)

## Was das Internet braucht und was nicht

| Schritt | Braucht |
|---|---|
| Die Integration installieren (Marketplace, HACS oder das Zip) | das Internet, einmal |
| Der erste Start von Home Assistant nach dem Installieren von LumiLang, nach dem Update von 0.4.8 oder älter oder nach einem Update von Home Assistant selbst | das Internet: Home Assistant lädt ein Paket, das LumiLang braucht. Ohne Internet startet LumiLang nicht; starte Home Assistant neu, sobald es wieder online ist |
| Ein Panel mit der Installationsseite flashen | das Internet, einmal: Seite und Firmware kommen aus dem Netz |
| Firmware-Updates der Panels über Home Assistant | das Internet, wenn Home Assistant nach Firmware sieht (eine signierte Datei von etwa 1 KB, einmal am Tag) und wenn du auf *Installieren* drückst (das Abbild, 2,6 bis 2,9 MB). Ohne Internet füllst du `config/lumilang_firmware/` von Hand (unten) |
| Der allererste Start des Panels | nichts: ohne Internet wartet es etwa 30 Sekunden auf die Uhr und erzeugt dann trotzdem seinen eigenen Schlüssel. Firmware vor dem 23.12.2026 braucht einmal das Internet |
| Alles danach: Bildschirme, Tippen, Änderungen an der Anzeige | nur dein Heimnetz |

Dieser Weg wurde mit einem echten Home Assistant ohne Internet getestet, mit der Firmware des Panels
in einem **Emulator** (QEMU, ein ESP32-C3 mit 320x240-Bildschirm), über den WebSocket am Port von Home Assistant, mit
dem Code des Panels für Linux gebaut, wie ihn die Handy-App ausführt, und mit einem simulierten Panel. Ohne
Internet wurde er noch nicht auf einem echten Board ausprobiert. Der eigene Port ist entfallen: Alles läuft über den WebSocket.

## Bevor du anfängst

- Home Assistant 2026.2 oder neuer, im Heimnetz erreichbar (zum Beispiel `192.168.1.20`).
- Ein Panel und ein USB-Kabel, dazu ein Computer mit Chrome oder Edge für die Installationsseite.
- Panel und Home Assistant im selben Netz: Das Panel muss die Adresse von Home Assistant erreichen.

## 1. Die Integration installieren

Dies ist eine frühe Vorschau. Das Installieren und Hinzufügen eines Panels wird bei jeder Änderung mit einem simulierten
Panel getestet; auf echten Boards wurde es bisher kaum ausprobiert. Der Store mit fertigen Designs ist noch nicht offen.
Wie deine eigene KI Designs macht, steht in [ai.de.md](ai.de.md).

- Home Assistant 2026.11 oder neuer: Einstellungen → *Marketplace* → Repository per Link hinzufügen, mit
  `https://github.com/lumilang/lumilang-homeassistant`. Dafür brauchst du einmal ein kostenloses GitHub-Konto.
- Jede Version, ohne Konto: Öffne ein Terminal in Home Assistant (Home Assistant OS: Einstellungen → *Apps*, früher
  *Add-ons*, dort **Terminal & SSH** installieren und starten; Container: `docker exec -it homeassistant bash`) und füge ein:
  ```sh
  cd /config
  wget -O lumilang.zip https://github.com/lumilang/lumilang-homeassistant/releases/latest/download/lumilang.zip
  mkdir -p custom_components/lumilang
  unzip -o lumilang.zip -d custom_components/lumilang
  rm lumilang.zip
  ```
- Ältere Versionen mit HACS, das in Home Assistant nicht enthalten ist: HACS → drei Punkte → *Benutzerdefinierte
  Repositories* → dieses Repository als *Integration* hinzufügen → *Herunterladen*.

Starte Home Assistant danach neu (Einstellungen → System → drei Punkte → *Neu starten*). *Designs* erscheint erst nach dem
nächsten Schritt, nicht schon nach dem Neustart.

## 2. Für den Broker ist nichts einzurichten

Es gibt keine Broker-Frage und keinen Port. Die Integration kündigt im Netz die Adresse an, die Panels wählen, und
bedient sie selbst. Antwortet Home Assistant auch über HTTPS, am eigenen Port oder hinter einem Proxy, den seine
Netzwerkeinstellungen nennen, können Panels auch das nutzen: Du wählst beim Hinzufügen HTTPS oder HTTP, und HTTPS ist
vorausgewählt.

## 3. Ein Panel installieren

1. Öffne **Designs** in der Seitenleiste → **Panel installieren** → **lumilang.ai öffnen**, auf einem Computer mit
   Chrome oder Edge.
2. Schließe das Panel mit einem USB-Datenkabel an. Die Seite installiert es und bringt es in dein WLAN.
3. In deinem WLAN sucht das Panel jedes Home Assistant und zeigt sechs Ziffern.
4. Öffne in dem Home Assistant, dem es gehören soll, die Karte des Panels unter Einstellungen → Geräte & Dienste (oder
   seine Zeile unter *Designs → Panels*, *Warten aufs Hinzufügen*) und gib die Ziffern ein. Beide Seiten prüfen sie.
   Das Panel bekommt eine eigene Anmeldung, und deine anderen Home Assistants zeigen es nicht mehr. Danach steht es
   dort als **Online**; dort wählst du sein Design.

Ein Panel, das schon geflasht ist, beginnt bei Schritt 3. Nach drei falschen Codes zeigt das Panel einen neuen. Findet es
kein Home Assistant, gib die Adresse in seinen Einstellungen ein.

Ein Panel an deinem eigenen MQTT-Server: Lege dort eine Anmeldung für das Panel an, gib Server und Anmeldung am Panel ein
und drücke auf seiner Karte in Home Assistant *Hinzufügen*. Dafür muss die MQTT-Integration von Home Assistant
eingerichtet sein. Gib dieser Anmeldung nur die eigenen Topics des Panels (`disp/<seine Kennung>/#`), wenn dein Server
das kann.

## 4. Prüfen, ob es läuft

- *Designs → Panels* zeigt das Panel **Online**, und die *Live-Ansicht* zeigt seinen Bildschirm.
- Tippe auf dem Panel auf eine Kachel: Das Licht (oder der Schalter) ändert sich in Home Assistant. Ändere es in Home
  Assistant: Das Panel folgt innerhalb einer Sekunde.
- *Designs → Panels → Diagnose* nennt `wslink: ws on` und die Kennung des Panels unter `live`.

## 5. Die Firmware eines Panels aktualisieren

Ein Panel mit älterer Firmware zeigt am Gerät in Home Assistant ein Update (*Firmware-Update*) mit der neuen Version und dem,
was sich geändert hat. Drücke *Installieren*: Home Assistant lädt das Abbild für den Chip des Panels von
`lumilang.ai/install/firmware/`, falls es es noch nicht hat, gibt es dem Panel, zeigt den Fortschritt, und das Panel startet
damit neu oder kehrt zur bisherigen Firmware zurück. Home Assistant hat keinen Schlüssel; das Panel prüft die Signaturen selbst.
Ein Panel, das offline ist, eines mit Akku, das zwischen den Wachphasen schläft, ein Board ohne Abbild im Angebot und ein
Panel, das schon einen neueren Stand hat, sagen das im Attribut `note` des Updates; ein Panel ohne Angebot folgt weiter seinem
eigenen Store.

Ohne Internet beim Drücken: Kopiere die signierte `firmware.json` und die Abbild-Dateien, die sie nennt, von
`https://lumilang.ai/install/firmware/` auf einem Rechner mit Internet in einen Ordner, führe in diesem Repository
`python3 scripts/firmware_folder.py ORDNER` aus und kopiere ORDNER nach `config/lumilang_firmware/`. Home Assistant nimmt
diesen Ordner, wie er ist, und ersetzt ihn nie; lösche seine `bundle.json`, um wieder das Netz zu nutzen. Den täglichen Blick
schaltest du unter *Designs → Einstellungen → Panel-Firmware* aus.

## Wenn etwas nicht klappt

| Was du siehst | Was es bedeutet | Was zu tun ist |
|---|---|---|
| *Home Assistant hat keine Adresse in einem Heimnetz* | Der Netzwerkadapter von Home Assistant ist aus oder hat nur eine öffentliche Adresse | Einstellungen → System → Netzwerk: Aktiviere den Adapter deines Heimnetzes |
| Der Status des Panels (auf seinem Bildschirm oder der USB-Konsole) sagt *wrong username or password* | Die Anmeldung des Panels ist nicht die, die Home Assistant erzeugt hat, oder das Panel wurde entfernt | Entferne das Panel unter *Designs → Panels* und installiere es erneut |
| Das Panel zeigt *mqtt waiting for the identity* | Der erste Start des Panels hat kein Internet, um die Uhr zu stellen | Warte: nach etwa 30 Sekunden geht es weiter. Firmware vor dem 23.12.2026 braucht einmal das Internet und läuft danach offline |
| Das Panel bleibt offline, ohne Fehler auf dem Bildschirm | Das Panel erreicht die Adresse von Home Assistant nicht: anderes Netz, Gast-WLAN, VLAN oder eine Firewall | Bring das Panel in das Netz von Home Assistant und lass es dessen eigenen Port erreichen |
| Ein erneut installiertes Panel bleibt offline und meldet *wrong username or password* | Es ist noch unter seinem alten Eintrag hinzugefügt, der seinen Platz am Broker hält | Entferne es unter *Designs → Panels* und installiere es dann erneut |
| Das Panel meldet, dass sich das Zertifikat des Servers geändert hat | Home Assistant oder der Proxy hat ein neues Zertifikat, für das keine öffentliche Stelle bürgt, oder jemand sitzt dazwischen | Hast du das Zertifikat geändert, wähle am Panel *Server vergessen* und gib den Code, den es zeigt, auf seiner Karte ein; Raum und Bildschirm bleiben |
| Fünf falsche Anmeldungen in einer Minute | Der Broker sperrt diese Adresse für zehn Minuten | Korrigiere die Anmeldung; nach zehn Minuten kommt die Adresse wieder herein |
| Das Panel verlor nach einem Neustart von Home Assistant seinen Bildschirm | Es verbindet sich in Sekunden selbst wieder; Home Assistant behält, was es zuletzt gesendet hat | Warte kurz; bleibt es so, sieh in *Designs → Panels → Diagnose* nach |

## Später in die Cloud, oder nie

Nichts hier braucht ein Konto. Verknüpfst du später ein LumiLang-Konto (Einstellungen → Geräte & Dienste → *Integration hinzufügen* → LumiLang →
*LumiLang-Konto verknüpfen*), erreichen die Panels Home Assistant weiterhin wie bisher; das Konto fügt die Cloud-Funktionen hinzu. Um ein
Panel an einen LumiLang-Broker zu bringen, füge es unter *Integration hinzufügen → LumiLang → Ein Panel an einem
LumiLang-Broker* hinzu und installiere es erneut.

## Sicherheit

Über HTTPS ist alles zwischen Panel und Home Assistant verschlüsselt. Ein Zertifikat, für das eine öffentliche Stelle
bürgt, wird über seinen Namen geprüft; jedes andere merkt sich das Panel beim Koppeln und lehnt ein anderes ab. Ein Panel,
das HTTPS nutzt, wechselt nie von allein zu HTTP.

Über HTTP ist das Koppeln trotzdem sicher: Die sechs Ziffern gehen nie über das Netz, und wer mithört, kann weder sie noch
die Anmeldung herausfinden. Was danach kommt, ist nicht verschlüsselt: Wer in deinem Heimnetz mitlesen kann, kann lesen,
was deine Panels zeigen und womit sie sich anmelden, und sie steuern.

Jedes Panel hat seine eigene Anmeldung, von Home Assistant erzeugt, die nur die eigenen Topics dieses Panels liest und
schreibt.

- Home Assistant speichert von jedem Panel-Passwort nur einen gesalzenen Hash (`.storage/lumilang.wslink`); das Panel
  speichert sein Passwort in seinem Flash. Ein entferntes Panel verliert seine Anmeldung, und seine Verbindung endet sofort.
- Das Koppeln hinterlässt in dieser Datei einen Schlüssel, mit dem Home Assistant sich dem Panel ausweist. Auch ein Backup
  von Home Assistant enthält ihn: Wer das Backup hat, kann sich deinen Panels als dieses Home Assistant ausgeben;
  verschlüssele deine Backups deshalb.
- Wer einen Installationslink liest, kann ihn nutzen, bis ein Panel ihn verwendet hat, höchstens zweieinhalb Stunden
  lang. Das Passwort darin endet, sobald das Panel ein eigenes hat.
- Der eigene Broker von LumiLang lauscht nur auf den Adressen deines Heimnetzes (private Adressen der unter Einstellungen →
  System → Netzwerk aktivierten Adapter), nie auf einer öffentlichen, Tailnet- oder link-lokalen Adresse.
  Installationslinks nennen die Adresse, über die Home Assistant routet. Er antwortet außerdem auf dem Port von Home
  Assistant unter `/api/lumilang/mqtt` (MQTT über einen WebSocket), verschlüsselt, wo Home Assistant selbst über https läuft.
- Grenzen, die Home Assistant selbst schützen: 64 Panels gleichzeitig, Pakete bis 64 KiB, 100 Pakete pro Sekunde je
  Panel, 32 behaltene Nachrichten je Panel, eine Anmeldung innerhalb von 5 Sekunden nach dem Verbinden, und fünf
  gescheiterte Anmeldungen in einer Minute sperren eine Adresse für zehn Minuten. Panels, die Home Assistant über eine
  gemeinsame Adresse erreichen (hinter dem NAT eines Routers oder einem Proxy), teilen sich diese Zählung.
