# Designs mit deiner eigenen KI erstellen

<!-- @req HA-231 HA-232 -->

[Zurück zur README](../README.md) · [English](ai.md)

Für deine eigene KI brauchst du die Integration eines KI-Anbieters in Home Assistant und den API-Schlüssel, den du
beim Anbieter bekommst. Der Anbieter berechnet die Nutzung des Schlüssels; LumiLang berechnet nichts und speichert
keinen Schlüssel. Der eingebaute Home-Assistant-Agent kann keine Bildschirme gestalten: Er hat kein Modell.

Schritte, geprüft in Home Assistant 2026.12.4 mit der Anthropic-Integration (Namen wie in Home Assistants
englischer Oberfläche; deutsch: *Einstellungen → Geräte & Dienste → Integration hinzufügen*):

1. Öffne *Einstellungen → Geräte & Dienste → Integration hinzufügen*, suche **Anthropic** und wähle es, oder öffne
   `/config/integrations/dashboard/add?domain=anthropic` (2026.12 fragt „Do you want to set up Anthropic?“; bestätige).
2. Füge den API-Schlüssel aus der Konsole des Anbieters ein und bestätige mit der Schaltfläche unten im Dialog.
3. Home Assistant legt von selbst einen Konversations-Agenten (*Claude conversation*) und einen KI-Task
   (*Claude AI Task*) an, beide mit dem Modell *Claude Haiku 5.5*. Du wählst dafür nichts unter *Sprachassistenten*.
4. Im Editor fragt *KI fragen* den Konversations-Agenten, den du wählst. Er kann nur Entitäten nutzen, die für
   Assistenten freigegeben sind (*Einstellungen → Sprachassistenten → Freigeben*): Lampen, Schalter und Ähnliches
   sind standardmäßig freigegeben, Helfer wie *input_boolean* nicht.
5. Für Assist per Chat oder Sprache füge einen Assistenten hinzu (*Einstellungen → Sprachassistenten → Assistent
   hinzufügen*), gib ihm einen Namen und wähle den Agenten unter *Konversations-Agent*; öffne dann Assist (die
   Sprechblasen-Schaltfläche oder die Taste `a`) und wähle oben den Assistenten.
6. Optional, für einen Agenten mit den Werkzeugen von LumiLang: In den Einstellungen des Agenten (Zahnrad neben
   *Claude conversation* auf der Anthropic-Seite) unter *KI-Tools* **LumiLang** ankreuzen (*Device control* ist schon angekreuzt). *KI fragen* im Editor braucht das nicht, wenn die Version die freigegebenen Geräte mit der Anfrage schickt; Assist braucht es.
7. Optional, für Bilder: Trage unter *Designs → Einstellungen → Design mit Assist* einen **LumiLang-MCP-Server** ein,
   etwa `https://lumilang.ai/mcp/anonymous` (die Integration hat keine MCP-Anmeldung, `/mcp` verlangt eine); es ist eine Einstellung für alle Panels. Diese Seite und die Diagnose eines Panels nennen die Agenten, bei denen LumiLang an ist.

Andere Anbieter, aus dem Quelltext von Home Assistant 2026.12.4 gelesen (hier nicht ausgeführt): **OpenAI** (*ChatGPT*)
und **Google Gemini** nehmen einen API-Schlüssel; **Ollama** nimmt die Adresse deines Ollama-Servers.

Die vollständige Beschreibung der Werkzeuge und Grenzen steht in der [englischen Fassung](ai.md).

## Das Modell wählen: Opus, niedriger Aufwand, 30.000 Ausgabe-Tokens

Home Assistant 2026.12.4 legt seinen Anthropic-Agenten mit *Claude Haiku 5.5*, Aufwand *Niedrig* und höchstens 3.000
Ausgabe-Tokens an; ist *Empfohlene Modelleinstellungen* an, lässt sich davon nichts ändern. Die Grenze zählt das Denken
mit. Braucht eine Antwort mehr, bricht Home Assistant mit „Claude hat das Limit für die Anzahl der Ausgabe-Token
erreicht, bevor die Antwort abgeschlossen werden konnte.“ ab. Lege einen zweiten Agenten nur für LumiLang an und lass
den ersten, wie er ist: Opus kostet pro Token etwa das 40-Fache von Haiku (Listenpreise, 4 $ gegen 0,10 $ Eingabe); behalte den günstigen Standard für Sprachsteuerung und den Alltags-Chat. Alle Namen unten stehen so in der deutschen Oberfläche von Home Assistant 2026.12.4, wie die Bilder sie zeigen; die Bilder
stammen aus einem echten Durchlauf mit erfundenen Geräten. Die deutschen Fehlertexte von Home Assistant (hier und weiter unten) sind nach der Übersetzung zitiert und wurden auf dem Bildschirm nicht gesehen.

1. Öffne *Einstellungen → Geräte & Dienste* und die Kachel **Anthropic**.
   ![Die Anthropic-Seite](images/ai-opus/de-1-anthropic.png)
2. Wähle **Konversationsagent hinzufügen**. Tippe unter **Name** `LumiLang designer`; **Anweisungen** bleibt. Unter
   **KI-Tools** bleibt *Device control* angekreuzt, **LumiLang** kann aus bleiben (siehe unten). Nimm das Häkchen bei
   **Empfohlene Modelleinstellungen** weg.
   ![Der neue Agent](images/ai-opus/de-2-agent-form.png)
3. Klicke das Feld **Modell**, tippe `opus` und wähle **Claude Opus 5.5** (ein getippter Modellname geht auch). Lass
   **Caching-Strategie** stehen. Wähle **OK**.
   ![Modell gewählt](images/ai-opus/de-3-model.png)
4. Tippe auf *Modellspezifische Optionen* `30000` in das Feld rechts von **Maximalzahl Token in der Antwort**. **Aufwand**
   zeigt schon **Niedrig**; lass es. Ein Feld für das Denken gibt es nicht: Opus 5.5 kennt nur *adaptives* Denken, und
   Home Assistant setzt das selbst. Wähle **OK**, dann **Fertigstellen**.
   ![Token und Aufwand](images/ai-opus/de-4-tokens.png)
5. Für von der KI gezeichnete Karten wähle **KI-Task hinzufügen**, nenne ihn `LumiLang cards` und wiederhole die Schritte
   2 bis 4 (ein KI-Task hat keine *KI-Tools*).
   ![Agent und Task angelegt](images/ai-opus/de-5-both.png)
6. Den Agenten nutzen: *Designs*, ein Design öffnen, **KI fragen**, unter **Assistent** `LumiLang designer` wählen,
   eintippen, was du willst, **Entwerfen** wählen.
   ![KI fragen](images/ai-opus/de-6-ask-ai.png)
7. Den KI-Task nutzen: Eine Dashboard-Karte braucht ein eigenes Dashboard (die *Übersicht* von 2026.12 wird erzeugt):
   *Einstellungen → Dashboards → Dashboard hinzufügen → Neues Dashboard von Grund auf*, öffnen, **Dashboard
   bearbeiten**, **Karte hinzufügen**, den Reiter **Nach Karte**, `LumiLang` suchen, die LumiLang-Karte wählen. Tippe
   in **Beschreibe deine Karte mit einem Satz**, wähle in der Liste neben **Machen** `LumiLang cards` (sie erscheint ab
   zwei KI-Tasks), wähle **Machen**.
   ![Der Karten-Editor](images/ai-opus/de-7-card.png)

**Muss LumiLang beim Agenten angekreuzt sein?** Nicht für *KI fragen* und nicht für die Karte: Der Editor schickt die
freigegebenen Geräte mit der Frage (es ging mit *LumiLang* aus, siehe Zahlen). Kreuze **LumiLang** (*Einstellungen →
Geräte & Dienste → Anthropic*, Zahnrad des Agenten, **KI-Tools**) nur für den Chat mit Assist an, damit der Agent die
Werkzeuge von LumiLang nutzen kann; das fügt jeder Anfrage 7 Werkzeuge und rund 2.600 Eingabe-Tokens hinzu (5.871 statt
3.240 in den Cache geschriebene Tokens).

**Was es verbrauchte**, Home Assistant 2026.12.4, je ein Lauf, im Labor mit erfundenen Geräten; Listenpreise Opus 5.5
(4 $ Eingabe, 5 $ Cache-Schreiben, 20 $ Ausgabe je Million Tokens) und Haiku 5.5 (0,10 $, 0,125 $, 0,50 $), Preisseite
gelesen am 29.12.2026:

| Antwort | Modell | Eingabe | in den Cache geschrieben | Ausgabe (davon Denken) | Sekunden | Listenpreis |
|---|---|---|---|---|---|---|
| *KI fragen*, LumiLang-Werkzeug aus | Opus 5.5, niedrig | 425 | 3.240 | 106 (0) | 1,4 | 0,020 $ |
| *KI fragen*, LumiLang-Werkzeug an | Opus 5.5, niedrig | 424 | 5.871 | 168 (0) | 1,7 | 0,034 $ |
| *KI fragen*, der Standard-Agent | Haiku 5.5, niedrig, 3.000 | 425 | 3.240 | 311 (205) | 2,5 | 0,0006 $ |
| eine Karte, `LumiLang cards` | Opus 5.5, niedrig | 4.742 | 0 | 1.218 (0) | 9,0 | 0,043 $ |

**Bei 3.000 abgeschnitten?** In diesen vier Antworten nicht: Die größte hatte 1.218 Ausgabe-Tokens. Ein freies
LumiLang-Dokument, das ein Assistent schreibt, ist länger (3.101 bis 4.486 Ausgabe-Tokens in 3 früheren Läufen über
Claude Code, nicht über Home Assistant); bei dieser Art kann 3.000 abschneiden. An der Grenze gesehen (Agent auf 60
gestellt): Home Assistant bricht die Antwort ab, und *KI fragen* fragt zweimal (zwei Anfragen werden berechnet) und
sagt dann, auf Englisch gesehen: „The assistant did not come back with a design that uses your devices, even on a second try.“ (die deutsche Fassung wurde nicht auf dem Bildschirm gesehen). Der Text nennt die Geräte,
nicht die Grenze: Siehst du ihn, erhöhe **Maximalzahl Token in der Antwort**.

**Zeitüberschreitung?** Mit Opus bei niedrigem Aufwand nicht: 1,4 s und 9,0 s. Die Grenzen sind: Die Anthropic-Bibliothek
wartet bis zu 10 Minuten auf eine Antwort, eine Karte wartet 240 s („Deine KI hat zu lange gebraucht“),
der Dialog *KI fragen* hat keine eigene Grenze.

**Home Assistant 2026.2 (aus dem Quelltext gelesen, nicht ausgeführt):** Die Integration hat weder *Aufwand* noch
*Denkmodus*. Ihre Seiten sind *Grundeinstellungen* (Name, Anweisungen, *Home Assistant steuern*, *Empfohlene
Modelleinstellungen*), *Erweiterte Einstellungen* (*Modell*, *Maximale Anzahl an Token, die als Antwort zurückgegeben
werden*, *Temperatur*) und *Modellspezifische Optionen* (*Denkbudget*, Websuche); das Standardmodell ist Claude Haiku
4.5. Sie sendet Denken „disabled“, solange kein Denkbudget ab 1.024 gesetzt ist. Die Antwort von Anthropic für Opus 5.5
mit abgeschaltetem Denken (eine Testanfrage): „thinking.type.disabled is not supported for this model“; Opus 5.5
braucht also 2026.12.

## Was ein Design kostet

Mit einem API-Schlüssel berechnet der Anbieter jede Anfrage. Die Tabelle oben zeigt, was *KI fragen* und eine Karte in
Home Assistant zu Listenpreisen kosten: 0,02 bis 0,04 $ mit Opus 5.5, unter einem Cent mit Haiku 5.5, je ein Lauf. Das
sind Kachel-Bildschirme. Ein freies LumiLang-Dokument, das ein Assistent über den MCP-Server von LumiLang schreibt
(*Deine KI mit Home Assistant verbinden* auf lumilang.ai), ist größer: Drei echte Opus-5.5-Designs mit niedrigem
Aufwand in Claude Code kosteten zu Listenpreisen 0,35 $, 0,22 $ und 0,23 $ (Mittel 0,27 $; 121.070 bis 228.615
Eingabe-Tokens, 3.101 bis 4.486 Ausgabe; Sonnet 5.5 ein Design 0,19 $, Haiku 5.5 0,016 $).

## Stattdessen deinen eigenen Tarif nutzen

Mit einem Claude-Tarif kann ein Assistent, der einen MCP-Server (einen Konnektor) hinzufügen kann, über den MCP-Server
von LumiLang Designs machen; ein API-Schlüssel ist dann nicht nötig. So fängst du an:
[Deine KI mit Home Assistant verbinden](https://lumilang.ai/de/home-assistant/ai/). Wann ist das billiger? Über einen
Claude-Tarif wird kein einzelnes Design berechnet: Die Gebühr deckt es ab, im Rahmen der Nutzungsgrenzen des Tarifs
(Anthropic veröffentlicht dafür keine Token-Zahlen). Ein Tarif ist für Wenignutzer also **nicht** billiger: Ein freies
Dokument, das ein Assistent über den MCP-Server von LumiLang schreibt, kostet etwa 0,27 $, wenn die API dieselbe
Arbeit berechnet (Mittel der drei Claude-Code-Läufe oben); 5 im Monat sind 1,35 $, der Tarif kostet 20 $. *KI fragen*
führt ein Tarif nicht aus. Der Tarif kostet nichts extra, wenn du ihn ohnehin zahlst. Er ist billiger als die API ab
etwa 75 freien Dokumenten im Monat (Pro 20 $). Bei etwa 1.490 freien Dokumenten im Monat auf Pro (400 $ zu
API-Preisen) oder etwa 7.460 auf Max (2.000 $) ist sein Wert das 20-Fache der Gebühr, darüber mehr. Ob die
Nutzungsgrenzen das erlauben, ist nicht veröffentlicht, darum versprechen wir es nicht. Preise ändern sich; prüfe die
Seite.
