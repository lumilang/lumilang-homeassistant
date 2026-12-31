# Ein Design auf dein Dashboard bringen

<!-- @req HA-300 @req HA-305 -->

[Zurück zur README](../README.md) · [English](dashboard.md)

Ein Design funktioniert auch als Karte auf einem Dashboard von Home Assistant, mit oder ohne Panel. Du brauchst dafür
Administratorrechte.

1. Öffne **Displays** in der Seitenleiste, öffne bei einem Design das Menü **⋮** und wähle
   **Zum Dashboard hinzufügen…**.
2. Wähle Dashboard und Ansicht oder **Neues Dashboard**, dann **Hinzufügen**.
3. Wähle **Dashboard öffnen**.

![Das Menü eines Designs auf der Seite Displays](images/dashboard/de-1-menu.png)

![Das Design als Karte auf einem Dashboard](images/dashboard/de-2-dashboard.png)

Die *Übersicht*, die Home Assistant selbst erzeugt, nimmt keine Karten auf (ihr Stift stellt nur ein, was sie zeigt) und
steht deshalb nicht in der Liste. Hast du noch kein eigenes Dashboard, nimm **Neues Dashboard**: Es steht danach unter dem Namen des Designs in der Seitenleiste.
Ein in YAML geschriebenes Dashboard steht nie darin: Kopiere die Karte dafür im selben Dialog unter **Selbst einfügen**.

## Vom Dashboard aus

Öffne dein Dashboard, wähle **Dashboard bearbeiten**, **Karte hinzufügen**, den Reiter **Nach Karte** und suche `LumiLang`.
Dort wählst du eines deiner Designs, einen behaltenen Bildschirm oder eine fertige Karte (Licht, Rollos, Heizung, Musik, ein Raum, ein 3D-Drucker), oder
[lässt deine KI eine zeichnen](ai.de.md).

Die Karte fehlt in der Liste? Lade die Seite neu: Ein Browser-Tab, der während der Installation offen war, kennt sie noch
nicht.

## Ein Bildschirm, den du von deiner KI behalten hast

Er funktioniert auf einer Karte wie auf einem Panel: Es gehen nur die Bedienelemente, denen du beim Behalten zugestimmt
hast, und was das Haus öffnet, etwa ein Schloss oder ein Garagentor, fragt jedes Mal nach. Er behält die Farben, in denen er
gezeichnet wurde; in den Einstellungen der Karte stellst du ihn auf dein Theme um. Auf einer Karte, die kleiner ist als das
Panel, für das er gezeichnet wurde, siehst du ihn ganz, nur kleiner.
