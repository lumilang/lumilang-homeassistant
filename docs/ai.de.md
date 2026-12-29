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
2. Füge den API-Schlüssel aus der Konsole des Anbieters ein und wähle *Senden*.
3. Home Assistant legt von selbst einen Konversations-Agenten (*Claude conversation*) und eine KI-Aufgabe
   (*Claude AI Task*) an, beide mit dem Modell *Claude Haiku 5.5*. Du wählst dafür nichts unter *Sprachassistenten*.
4. Im Editor fragt *Mit KI erstellen* den Konversations-Agenten, den du wählst. Er kann nur Entitäten nutzen, die für
   Assistenten freigegeben sind (*Einstellungen → Sprachassistenten → Freigeben*): Lampen, Schalter und Ähnliches
   sind standardmäßig freigegeben, Helfer wie *input_boolean* nicht.
5. Für Assist per Chat oder Sprache füge einen Assistenten hinzu (*Einstellungen → Sprachassistenten → Assistent
   hinzufügen*), gib ihm einen Namen und wähle den Agenten unter *Konversations-Agent*.
6. Optional, für einen Agenten mit den Werkzeugen von LumiLang: In den Einstellungen des Agenten (Zahnrad neben
   *Claude conversation* auf der Anthropic-Seite) unter *KI-Werkzeuge* **LumiLang** ankreuzen.
7. Optional, für Bilder: Trage unter *Designs → Einstellungen → Design mit Assist* einen **LumiLang-MCP-Server** ein,
   etwa `https://lumilang.ai/mcp/anonymous`.

Andere Anbieter, aus dem Quelltext von Home Assistant 2026.12.4 gelesen (hier nicht ausgeführt): **OpenAI** (*ChatGPT*)
und **Google Gemini** nehmen einen API-Schlüssel; **Ollama** nimmt die Adresse deines Ollama-Servers.

Die vollständige Beschreibung der Werkzeuge und Grenzen steht in der [englischen Fassung](ai.md).

## Das Modell wählen: Opus, niedriger Aufwand, 30.000 Ausgabe-Tokens

Ab Werk (Home Assistant 2026.12.4) nutzt die Anthropic-Integration *Claude Haiku 5.5*, Aufwand *low* und höchstens
3.000 Ausgabe-Tokens; ist *Recommended model settings* an, lässt sich nichts davon ändern. Ein Design ist lang: In
unseren 45 Testläufen (Claude Code, ohne HA) brauchte ein Design 856 bis 19.984 Ausgabe-Tokens einschließlich
Denken, Median 4.038; 29 der 45 brauchten mehr als 3.000. Die Grenze zählt das Denken mit. An der Grenze bricht Home
Assistant mit „Claude reached the output token limit before completing the response.“ ab, und das Design ist
verloren. So nutzt du Opus mit niedrigem Aufwand und Platz für 30.000 Ausgabe-Tokens:

1. *Einstellungen → Geräte & Dienste → Anthropic*. Öffne neben *Claude conversation* das Zahnrad und wähle
   *Neu konfigurieren* (englisch *Reconfigure*). *Mit KI erstellen* im Editor fragt diesen Agenten. Mach dasselbe bei
   *Claude AI Task*, wenn auch von der KI gezeichnete Dashboard-Karten es nutzen sollen.
2. Schalte **Recommended model settings** aus. Wähle unter **Model** **Claude Opus 5.5** (ein neueres Opus in der
   Liste geht genauso; das Feld nimmt auch einen getippten Modellnamen). Senden.
3. Auf der nächsten Seite, *Model-specific options*, setze **Maximum tokens to return in response** auf `30000`.
   *Thinking type* bleibt *Adaptive*. Setze **Effort** auf **Low**. Senden.

Siehst du die Grenz-Meldung, erhöhe die Zahl; die Obergrenze des Feldes ist die des Modells. Die Schritte sind aus dem
Quelltext von Home Assistant 2026.12.4 gelesen (`anthropic/const.py`, `config_flow.py`, `entity.py`), nicht in einem
echten Home Assistant mit Schlüssel durchgeklickt; die Beschriftungen sind Home Assistants englische.

## Was ein Design kostet

Mit einem API-Schlüssel berechnet der Anbieter jede Anfrage. Listenpreise von Anthropic
(platform.claude.com/docs/en/about-claude/pricing, gelesen am 29.12.2026) je Million Tokens, Eingabe / Ausgabe:
Haiku 5.5 $0,10 / $0,50, Sonnet 5.5 $2 / $10, Opus 5.5 $4 / $20. Eine Anfrage über Home Assistant, nach unseren
gemessenen Tokens (Eingabe 13.072, 9.617 und 9.617; Ausgabe 8.021, 2.784 und angenommen 3.000 für Opus mit niedrigem
Aufwand; die gemessenen kamen über Claude Code und enthalten dessen rund 3.300 Tokens Systemtext):

| Modell | ein Design mit API-Schlüssel | Designs im Monat, ab denen Claude Pro (20 $) billiger ist |
|---|---|---|
| Haiku 5.5 | etwa 0,005 $ | etwa 3.800 |
| Sonnet 5.5 | etwa 0,047 $ | etwa 425 |
| Opus 5.5, niedriger Aufwand | etwa 0,10 $ | etwa 200 |

Über einen Claude-Tarif und den MCP-Server von LumiLang (*Deine KI mit Home Assistant verbinden* auf lumilang.ai)
wird kein einzelnes Design berechnet: Die Gebühr des Tarifs deckt es ab, im Rahmen seiner Nutzungsgrenzen (Anthropic
veröffentlicht dafür keine Token-Zahlen). Der Assistent arbeitet in mehreren Schritten (Leitfaden, Prüfen, Zeichnen,
Korrigieren), darum ist dasselbe Design dort zu API-Preisen mehr wert: Drei echte Opus-5.5-Designs mit niedrigem
Aufwand in Claude Code gegen den öffentlichen LumiLang-MCP-Server kosteten zu Listenpreisen 0,35 $, 0,22 $ und 0,23 $
(Mittel 0,27 $; 121.070 bis 228.615 gelesene oder geschriebene Eingabe-Tokens, 3.101 bis 4.486 Ausgabe; Sonnet 5.5 ein
Design 0,19 $, Haiku 5.5 0,016 $). Ein Tarif ist für Wenig- und Normalnutzer also **nicht** billiger als ein
API-Schlüssel: 5 Designs im Monat kosten mit Opus und Schlüssel etwa 0,50 $, der Tarif kostet 20 $. Er kostet dich
nichts extra, wenn du ihn ohnehin zahlst, und er ist billiger ab etwa 200 Opus-Designs im Monat (Pro). Damit ein Tarif
zu API-Preisen das 20-Fache seiner Gebühr wert ist, brauchst du auf Pro etwa 1.500 solcher Opus-Designs im Monat
(400 $), auf Max etwa 7.500 (2.000 $); ob die Nutzungsgrenzen das erlauben, ist nicht veröffentlicht, darum
versprechen wir es nicht. Preise ändern sich; prüfe die Seite.
