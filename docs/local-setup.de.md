# Lokal einrichten

LumiLang-Panels und Home Assistant arbeiten in deinem Heimnetz zusammen, ohne LumiLang-Konto und ohne LumiLang-Cloud.
Ein Panel spricht mit Home Assistant über ein WebSocket an dessen eigener Adresse, deshalb lauscht auf deinem Rechner
nichts Neues und in der Firewall ist nichts zu öffnen. Der eigene Broker von LumiLang in Home Assistant bedient die
Panels. Betreibst du einen eigenen MQTT-Server, kannst du ein Panel stattdessen von Hand mit diesem verbinden. (In English: [local-setup.md](local-setup.md).)

## Was das Internet braucht und was nicht

| Schritt | Braucht |
|---|---|
| Die Integration installieren (Marketplace, HACS oder das Zip) | das Internet, einmal |
| Ein Panel mit der Installationsseite flashen | das Internet, einmal: Seite und Firmware kommen aus dem Netz |
| Der allererste Start des Panels | nichts: ohne Internet wartet es etwa 30 Sekunden auf die Uhr und erzeugt dann trotzdem seinen eigenen Schlüssel. Firmware vor dem 23.12.2026 braucht einmal das Internet |
| Alles danach: Bildschirme, Tippen, Änderungen an der Anzeige | nur dein Heimnetz |

Dieser Weg wurde mit einem echten Home Assistant ohne Internet getestet, mit der Firmware des Panels
in einem **Emulator** (QEMU, ein ESP32-C3 mit 320x240-Bildschirm), über den WebSocket am Port von Home Assistant, mit
dem Code des Panels für Linux gebaut, wie ihn die Handy-App ausführt, und mit einem simulierten Panel; noch nicht auf
einem echten Gerät. Der eigene Port ist entfallen: Alles läuft über den WebSocket.

## Bevor du anfängst

- Home Assistant 2026.2 oder neuer, im Heimnetz erreichbar (zum Beispiel `192.168.1.20`).
- Ein Panel und ein USB-Kabel, dazu ein Computer mit Chrome oder Edge für die Installationsseite.
- Panel und Home Assistant im selben Netz: Das Panel muss die Adresse von Home Assistant erreichen.

## 1. Die Integration installieren

Dies ist eine frühe Vorschau. Installieren und Hinzufügen eines Panels sind mit einem simulierten Panel getestet, noch
nicht mit einem echten Board. Der Store mit fertigen Bildschirmen ist noch nicht offen, und für Bildschirme von deiner
eigenen KI sind Einstellungen nötig, die diese Anleitung nicht beschreibt.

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

Starte Home Assistant danach neu (Einstellungen → System → drei Punkte → *Neu starten*). *Displays* erscheint erst nach dem
nächsten Schritt, nicht schon nach dem Neustart.

## 2. Für den Broker ist nichts einzurichten

Es gibt keine Broker-Frage und keinen Port. Die Integration kündigt im Netz die Adresse an, die Panels wählen, und
bedient sie selbst. Antwortet Home Assistant auch über HTTPS, am eigenen Port oder hinter einem Proxy, den seine
Netzwerkeinstellungen nennen, können Panels auch das nutzen: Du wählst beim Hinzufügen HTTPS oder HTTP, und HTTPS ist
vorausgewählt.

## 3. Ein Panel installieren

1. Öffne **Displays** in der Seitenleiste → **Panel installieren**. Wähle das Board, gib ihm einen Namen und einen Raum.
2. Öffne den Installationslink auf dem Computer, an dem das Panel per USB hängt. Die Seite flasht das Panel und schreibt
   dein WLAN und die eigene Broker-Anmeldung des Panels hinein. Niemand tippt eine Adresse oder ein Passwort.
3. Das Panel startet neu, tritt deinem WLAN bei und verbindet sich. Innerhalb einer Minute erscheint es unter
   *Displays → Panels* als **Online**, fügt sich mit Name und Raum aus dem Link selbst hinzu und zeigt die Geräte dieses
   Raums.

Ein Panel, das schon geflasht ist, braucht keinen Link. In deinem WLAN sucht es jedes Home Assistant und zeigt sechs Ziffern:

1. Öffne in dem Home Assistant, dem es gehören soll, die Karte des Panels unter Einstellungen → Geräte & Dienste (oder
   seine Zeile unter *Displays → Panels*) und gib die Ziffern ein.
2. Beide Seiten prüfen sie. Das Panel bekommt eine eigene Anmeldung, und deine anderen Home Assistants zeigen es nicht mehr.
3. Nach drei falschen Codes zeigt das Panel einen neuen. Findet es kein Home Assistant, gib die Adresse in seinen
   Einstellungen ein.

Ein Panel an deinem eigenen MQTT-Server: Lege dort eine Anmeldung für das Panel an, gib Server und Anmeldung am Panel ein
und drücke auf seiner Karte in Home Assistant *Hinzufügen*. Dafür muss die MQTT-Integration von Home Assistant
eingerichtet sein. Gib dieser Anmeldung nur die eigenen Topics des Panels (`disp/<seine Kennung>/#`), wenn dein Server
das kann.

Ohne Installationsseite (ein schon geflashtes Panel, und eine serielle Konsole ist dir vertraut): Die USB-Konsole des
Panels nimmt dieselben Einstellungen. Der Installationslink trägt sie: Der Teil nach `#t=` ist Base64 eines JSON-Objekts,
dessen `mqtt` `uri`, `id` und `pass` enthält und dessen `claim` der Claim ist. Tippe mit diesen Werten:

    keep set mqtt-link id dfp_0a1b2c3d4e5f6a7b
    keep secret mqtt-link pass <pass>
    keep secret mqtt-link claim <claim>
    keep set mqtt-link uri ws://192.168.1.20:8123/api/lumilang/mqtt

## 4. Prüfen, ob es läuft

- *Displays → Panels* zeigt das Panel **Online**, und die *Live-Ansicht* zeigt seinen Bildschirm.
- Tippe auf dem Panel auf eine Kachel: Das Licht (oder der Schalter) ändert sich in Home Assistant. Ändere es in Home
  Assistant: Das Panel folgt innerhalb einer Sekunde.
- *Displays → Panels → Diagnose* nennt `wslink: ws on` und die Kennung des Panels unter `live`.

## Wenn etwas nicht klappt

| Was du siehst | Was es bedeutet | Was zu tun ist |
|---|---|---|
| *Home Assistant hat keine Adresse in einem Heimnetz* | Der Netzwerkadapter von Home Assistant ist aus oder hat nur eine öffentliche Adresse | Einstellungen → System → Netzwerk: Aktiviere den Adapter deines Heimnetzes |
| Der Status des Panels (auf seinem Bildschirm oder der USB-Konsole) sagt *wrong username or password* | Die Anmeldung des Panels ist nicht die, die Home Assistant erzeugt hat, oder das Panel wurde entfernt | Erstelle einen neuen Installationslink und flashe oder tippe ihn erneut |
| Das Panel zeigt *mqtt waiting for the identity* | Der erste Start des Panels hat kein Internet, um die Uhr zu stellen | Warte: nach etwa 30 Sekunden geht es weiter. Firmware vor dem 23.12.2026 braucht einmal das Internet und läuft danach offline |
| Das Panel bleibt offline, ohne Fehler auf dem Bildschirm | Das Panel erreicht die Adresse von Home Assistant nicht: anderes Netz, Gast-WLAN, VLAN oder eine Firewall | Bring das Panel in das Netz von Home Assistant und lass es dessen eigenen Port erreichen |
| Ein erneut installiertes Panel bleibt offline und meldet *wrong username or password* | Es ist noch unter seinem alten Eintrag hinzugefügt, der seinen Platz am Broker hält | Entferne es unter *Displays → Panels* und installiere es dann erneut |
| Das Panel meldet, dass sich das Zertifikat des Servers geändert hat | Home Assistant oder der Proxy hat ein neues Zertifikat, für das keine öffentliche Stelle bürgt, oder jemand sitzt dazwischen | Hast du das Zertifikat geändert, wähle am Panel *Server vergessen* und gib den Code, den es zeigt, auf seiner Karte ein; Raum und Bildschirm bleiben |
| Fünf falsche Anmeldungen in einer Minute | Der Broker sperrt diese Adresse für zehn Minuten | Korrigiere die Anmeldung; nach zehn Minuten kommt die Adresse wieder herein |
| Das Panel verlor nach einem Neustart von Home Assistant seinen Bildschirm | Es verbindet sich in Sekunden selbst wieder; Home Assistant behält, was es zuletzt gesendet hat | Warte kurz; bleibt es so, sieh in *Displays → Panels → Diagnose* nach |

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
