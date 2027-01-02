# Designs mit deiner eigenen KI erstellen

<!-- @req HA-231 HA-232 -->

[Zurück zur README](../README.md) · [English](ai.md)

Für deine eigene KI brauchst du die Integration eines KI-Anbieters in Home Assistant und den API-Schlüssel, den du
beim Anbieter bekommst. Der Anbieter berechnet die Nutzung des Schlüssels; LumiLang berechnet nichts und speichert
keinen Schlüssel. Der eingebaute Home-Assistant-Agent kann keine Designs gestalten: Er hat kein Modell.

## 1. Eine KI verbinden

Geprüft in Home Assistant 2026.12.4 mit der Anthropic-Integration (Namen wie in der deutschen Oberfläche):

1. Öffne *Einstellungen → Geräte & Dienste → Integration hinzufügen*, suche **Anthropic** und wähle es.
2. Füge den API-Schlüssel aus der Konsole des Anbieters ein und bestätige mit der Schaltfläche unten im Dialog.
3. Home Assistant legt von selbst einen Konversationsagenten (*Claude conversation*) und einen KI-Task
   (*Claude AI Task*) an, beide mit *Claude Haiku 5.5*. Für den Editor brauchst du unter *Sprachassistenten* nichts.
4. **KI fragen** im Editor nutzt den Konversationsagenten, den du wählst. Er kann nur Entitäten nutzen, die für
   Assistenten freigegeben sind (*Einstellungen → Sprachassistenten → Freigeben*): Lampen und Schalter sind
   standardmäßig freigegeben, Helfer wie *input_boolean* nicht.

**OpenAI** (*ChatGPT*) und **Google Gemini** gehen genauso: ein API-Schlüssel, Agent und KI-Task legt Home Assistant
selbst an. **Ollama** nimmt die Adresse deines Ollama-Servers; wähle dann über *Konversationsagent hinzufügen* auf
seiner Seite ein Modell. (Aus dem Quelltext von Home Assistant 2026.12.4 gelesen, nicht ausgeführt.)

## 2. Das Modell wählen

Der Standard-Agent von Home Assistant ist günstig, aber klein; für die besten Ergebnisse legst du einen zweiten
Agenten nur für LumiLang an, mit diesen drei Einstellungen:

- **Modell:** Claude Sonnet 5.5 oder Claude Opus 5.5
- **Aufwand:** Niedrig
- **Maximalzahl Token in der Antwort:** 30000

Lass den ersten Agenten für Sprachsteuerung und den Alltags-Chat, wie er ist. Die Bilder zeigen Opus.

1. Öffne *Einstellungen → Geräte & Dienste* und die Kachel **Anthropic**.
   ![Die Anthropic-Seite](images/ai-opus/de-1-anthropic.png)
2. Wähle **Konversationsagent hinzufügen**. Tippe unter **Name** `LumiLang designer`; **Anweisungen** bleibt. Nimm das
   Häkchen bei **Empfohlene Modelleinstellungen** weg.
   ![Der neue Agent](images/ai-opus/de-2-agent-form.png)
3. Klicke das Feld **Modell**, tippe `sonnet` oder `opus` und wähle **Claude Sonnet 5.5** oder **Claude Opus 5.5**. Wähle **OK**.
   ![Modell gewählt](images/ai-opus/de-3-model.png)
4. Tippe auf *Modellspezifische Optionen* `30000` in das Feld rechts von **Maximalzahl Token in der Antwort**.
   **Aufwand** zeigt schon **Niedrig**; lass es. Wähle **OK**, dann **Fertigstellen**.
   ![Token und Aufwand](images/ai-opus/de-4-tokens.png)
5. Für von der KI gezeichnete Karten wähle **KI-Task hinzufügen**, nenne ihn `LumiLang cards` und wiederhole die
   Schritte 2 bis 4.
   ![Agent und Task angelegt](images/ai-opus/de-5-both.png)

Lass **LumiLang** unter *KI-Tools* für diese beiden aus: **KI fragen** und die Karte schicken die freigegebenen Geräte
selbst mit. Kreuze es nur für einen Agenten an, mit dem du in Assist chattest (es fügt jeder Anfrage 7 Werkzeuge und
rund 2.600 Eingabe-Tokens hinzu).

## 3. Ein Design anfragen

Öffne im Editor ein Design, wähle **KI fragen**, unter **Assistent** `LumiLang designer`, schreibe, was du willst, und
wähle **Entwerfen**, zum Beispiel „Mach aus dem Küchen-Panel einen Bildschirm mit den vier Lampen“ oder „Zeig meinen
Energiefluss auf dem Wohnzimmer-Panel“.

![KI fragen](images/ai-opus/de-6-ask-ai.png)

Für eine gezeichnete Karte brauchst du ein eigenes Dashboard (die erzeugte *Übersicht* lässt sich nicht bearbeiten):
*Einstellungen → Dashboards → Dashboard hinzufügen → Neues Dashboard von Grund auf*, öffnen, **Dashboard bearbeiten**,
**Karte hinzufügen**, den Reiter **Nach Karte**, `LumiLang` suchen und die Karte **LumiLang** wählen. Tippe in
**Beschreibe deine Karte mit einem Satz**, wähle in der Liste neben **Machen** `LumiLang cards` (sie erscheint ab zwei
KI-Tasks) und dann **Machen**.

![Der Karten-Editor](images/ai-opus/de-7-card.png)

Für den Chat mit Assist füge einen Assistenten hinzu (*Einstellungen → Sprachassistenten → Assistent hinzufügen*), wähle
den Agenten unter *Konversationsagent*, kreuze in den Einstellungen des Agenten unter *KI-Tools* **LumiLang** an, öffne
Assist (die Sprechblasen-Schaltfläche oder die Taste `a`) und wähle oben den Assistenten. Für Bilder trage dort unter
*Displays → Einstellungen → Design mit Assist* einen LumiLang-MCP-Server ein, etwa `https://lumilang.ai/mcp/anonymous`;
das ist eine Einstellung für alle Panels.

### Fotos und frühere Anfragen

<!-- @req HA-320 HA-321 -->

Zu einer Anfrage passen bis zu drei Fotos: eine Skizze des Bildschirms, die Bedienung eines Geräts, ein Raum oder ein
Bildschirm, dessen Aussehen dir gefällt. Tippe auf die Bildtaste neben dem Feld (am Handy bietet sie Kamera und Bilder
an), füge ein Bild ein oder zieh eines auf das Feld. Die KI nimmt ein Foto als Vorlage; das Foto selbst kommt nicht ins
Design. Im Editor wählt und ordnet die KI fertige Kacheln, ein Foto bestimmt dort also, was wo steht; eine gezeichnete
Karte und *Mit KI ändern* können auch dem Aussehen eines Bildschirms auf einem Foto folgen.

Home Assistant gibt Fotos nur an einen KI-Task weiter. Mit Fotos antwortet deshalb der KI-Task desselben Kontos statt des
Konversationsagenten. LumiLang sagt dir vor dem Senden, wenn eine KI keine Fotos annimmt, und danach, wenn die KI sie
nicht sehen konnte oder nicht sagt, was sie gesehen hat.

**Gespräch mit deiner KI** (die Taste mit den Sprechblasen) zeigt jede Anfrage zu einem Design oder einer gezeichneten
Karte, die Antworten, auch die Anfragen, aus denen nichts wurde, und jede Version. Du kannst sie ansehen und zu ihr
zurückgehen. Lesen kann es, wer dieses Home Assistant verwaltet.

Fotos gehen nur an die KI, die du eingerichtet hast. Sie werden in deinem Browser verkleinert, ohne Ort und Kameradaten;
Home Assistant löscht seine Datei, sobald die KI geantwortet hat, oder beim nächsten Start, wenn es unterbrochen wurde.
Das Gespräch behält kleine Bilder davon, bis du es oder das Design löschst oder LumiLang aus Home Assistant entfernst. Es gehört nicht zu einem Design, das du teilst, exportierst oder veröffentlichst, steht aber in den
Backups von Home Assistant.

## 4. Einen Tarif nutzen, den du schon zahlst

Mit einem Claude-Tarif kann ein Assistent, der einen MCP-Server (einen Konnektor) hinzufügen kann, über den MCP-Server
von LumiLang Designs machen; ein API-Schlüssel ist dann nicht nötig. Öffne in Home Assistant *Displays → Mit KI gestalten (MCP)*, melde dich mit
einem LumiLang-Konto an (oder erstelle zum Ausprobieren ohne Konto einen Probelink unter *Weitere Optionen*) und
trage die dort gezeigte Adresse bei deinem Assistenten ein. ChatGPT bietet eigene MCP-Server im Entwicklermodus an;
dort haben wir es nicht ausprobiert. So fängst du an:
[Deine KI mit Home Assistant verbinden](https://lumilang.ai/de/home-assistant/ai/). *KI fragen* im Editor führt ein
Tarif nicht aus; das nutzt den Schlüssel.

## 5. Was es kostet

Ein gezeichneter Bildschirm kostet mit einem API-Schlüssel etwa 10 bis 30 Cent, je nach Modell und Design. Über MCP mit
einem KI-Abonnement, das du schon hast, kostet er weit weniger: Er zählt auf die Nutzungsgrenzen des Tarifs und bringt
keine zusätzliche Rechnung. Preise vom 29.12.2026; sie ändern sich.

## 6. Wenn etwas schiefgeht

- **Am Token-Limit abgeschnitten.** Das Limit zählt das Denken mit. Bei Anthropic, OpenAI und beim
  Konversationsagenten von Google ist der Standard 3.000; der KI-Task von Google beginnt bei 19.400. LumiLang warnt vor
  dem Fragen, wo es eine zu kleine Grenze lesen kann, und sagt, wenn eine Antwort abgeschnitten wurde oder mittendrin
  abbrach. [So erhöhst du die Grenze bei jeder KI-Integration](https://lumilang.ai/de/home-assistant/ai/#token-limit).
- **Keine Antwort.** Opus bei niedrigem Aufwand antwortete hier in 1,4 s und 9,0 s. Eine Karte gibt nach 240 s auf
  („Deine KI hat zu lange gebraucht“, nach der Übersetzung zitiert); die Anthropic-Bibliothek wartet bis zu 10 Minuten;
  der Dialog *KI fragen* hat keine eigene Grenze.
- **Ältere Home Assistant.** Opus 5.5 braucht Home Assistant 2026.12. Version 2026.2 hat weder *Aufwand* noch
  *Denkmodus*, nimmt standardmäßig Claude Haiku 4.5 und sendet Denken „disabled“, was Opus 5.5 ablehnt.

## Für Assistenten: Werkzeuge und Grenzen

Der Agent bekommt sieben Werkzeuge: `list_panels` (ID, Raum, Glas), `list_entities` (nur Freigegebenes), `get_screen`,
`guide` (die LumiLang-Anleitung vom MCP-Server von LumiLang), `render_document`, `apply_screen` und `revert_screen`. Er
entwirft eine Spezifikation (die eigenen Kacheln des Panels) oder, für ein freies Design, ein LumiLang-Dokument.
`render_document` prüft das Design für das Glas des Panels und zeichnet es mit Livewerten; jedes Bild ist ein Link
(`/api/lumilang/ai_render/…png`, der Link ist sein eigener Zugang, eine Stunde gültig), den der Agent im Chat zeigt.
Ohne MCP-Server von LumiLang werden Designs hier geprüft (Aufbau, Widget-Budget, Spezifikation) und nichts wird
gezeichnet.

Ein Bildschirm darf nur freigegebene Entitäten zeigen und steuern, in der Vorschau wie auf dem Panel; Bindungen nehmen
keine Templates, und eine Aktion ist ein `domain.service` auf Entitäten dieser Domain. Eine Energiekachel liest die
Sensoren aus den Energie-Einstellungen von HA, die also auch freigegeben sein müssen. Ein Raum-Bildschirm (`area`)
lässt die nicht freigegebenen Entitäten des Raums weg, jetzt und bei jeder Neuberechnung, und `apply_screen` nennt, was
es übersprungen hat. `apply_screen` ersetzt den Bildschirm des Panels sofort, wie die Werkzeuge von Assist; `revert_screen`
oder die Schaltfläche *Revert last AI change* am Panel bringt den ersetzten Bildschirm zurück (ein Schritt, über
Neustarts hinweg).

## Für Neugierige: wie wir gemessen haben

Home Assistant 2026.12.4 mit LumiLang 0.4.5, erfundene Geräte, je ein Lauf; Listenpreise Opus 5.5 (4 $ Eingabe, 5 $
Cache-Schreiben, 20 $ Ausgabe je Million Tokens) und Haiku 5.5 (0,10 $, 0,125 $, 0,50 $), Preisseite gelesen am
29.12.2026:

| Antwort | Modell | Eingabe | in den Cache geschrieben | Ausgabe (davon Denken) | Sekunden | Listenpreis |
|---|---|---|---|---|---|---|
| *KI fragen*, LumiLang-Werkzeug aus | Opus 5.5, niedrig | 425 | 3.240 | 106 (0) | 1,4 | 0,020 $ |
| *KI fragen*, LumiLang-Werkzeug an | Opus 5.5, niedrig | 424 | 5.871 | 168 (0) | 1,7 | 0,034 $ |
| *KI fragen*, der Standard-Agent | Haiku 5.5, niedrig, 3.000 | 425 | 3.240 | 311 (205) | 2,5 | 0,0006 $ |
| eine Karte, `LumiLang cards` | Opus 5.5, niedrig | 4.742 | 0 | 1.218 (0) | 9,0 | 0,043 $ |

Ein frei gestaltetes Design, das ein Assistent schreibt, ist länger: Drei echte Opus-5.5-Designs mit niedrigem Aufwand
in Claude Code über den MCP-Server von LumiLang kosteten zu Listenpreisen 0,35 $, 0,22 $ und 0,23 $ (Mittel 0,27 $;
121.070 bis 228.615 Eingabe-Tokens, 3.101 bis 4.486 Ausgabe); dort kann 3.000 abschneiden. Dieselbe Arbeit mit Sonnet 5.5
(ein Design) kostete 0,19 $, mit Haiku 5.5 0,016 $. Für den Test des Limits war ein Agent auf 60 Tokens gestellt. Opus 5.5 kennt nur adaptives Denken, das Home
Assistant selbst setzt; darum gibt es kein Feld dafür. Home Assistant 2026.2 wurde aus dem Quelltext gelesen, nicht
ausgeführt; die Ablehnung von Opus 5.5 bei abgeschaltetem Denken war eine Testanfrage („thinking.type.disabled is not
supported for this model“).
