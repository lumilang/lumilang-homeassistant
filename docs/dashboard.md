# Put a design on your dashboard

<!-- @req HA-300 @req HA-305 -->

[Back to the README](../README.md) · [Deutsch](dashboard.de.md)

A design works as a card on a Home Assistant dashboard too, with or without a panel. You need to be an administrator.

1. Open **Displays** in the sidebar, open the menu **⋮** on a design and choose **Add to a dashboard…**.
2. Choose the dashboard and view, or **New dashboard**, then **Add**.
3. Choose **Open dashboard**.

![The menu of a design on the Displays page](images/dashboard/en-1-menu.png)

![The design as a card on a dashboard](images/dashboard/en-2-dashboard.png)

The *Overview* Home Assistant makes itself takes no cards (its pencil only sets what it shows), so it is not in the list. If
you have no dashboard of your own yet, take **New dashboard**: it is then in the sidebar under the name of the design. A dashboard written in YAML is never in
the list either: copy the card from **Add it yourself** in the same dialog.

## From the dashboard

Open your dashboard, choose **Edit dashboard**, **Add card**, the tab **By card**, and search `LumiLang`. There you choose
one of your designs or kept screens, or a ready card (lights, blinds, heating, music, a room, a 3D printer), or [let your AI draw one](ai.md).

The card is not in the list? Reload the page: a browser tab that was open during the installation does not know it yet.

## A screen you kept from your AI

It works on a card as on a panel: only the controls you agreed to when you kept it run, and what opens the home, such as a
lock or a garage door, asks each time. It keeps the colours it was drawn in; the card's settings can switch it to your theme.
On a card smaller than the panel it was drawn for, all of it shows, smaller.
