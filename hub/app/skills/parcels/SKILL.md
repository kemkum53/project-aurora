---
name: parcels
title: Parcels and orders
description: the user's parcels and orders: where they are, what came, showing them on the screen, keeping track (kargo, sipariş)
mcp: mail
---
# Parcels and orders

A note about a parcel is what was true when it was written. Before you answer or show parcels, find out what is
true now; never show a parcel as on its way only because a note says so.

1. **What there is.** Read the notes about orders and parcels (memory search "kargo", "sipariş", "order") for the
   items, shops, order and tracking numbers.
2. **Mail, for every one of them.** `find` with the shop, the order number, the tracking number or the product's
   name, over the last weeks (not only the last hours), and `find` for delivery words: `teslim edildi`,
   `delivered`, `dağıtıma çıktı`, `out for delivery`, `iade`. `read` the newest mail of each parcel with the
   question "is it delivered, where is it, carrier, tracking number, expected date". A later mail wins over an
   earlier one.
3. **The shop, when the mail does not settle it.** The user is signed in to their shops in their browser. Use the
   browser tool in the background (`op: open` the shop's orders page, for example trendyol.com/hesabim/siparislerim
   or hepsiburada.com/siparislerim, then `op: read` it) and read each order's state. Only read there: never press
   anything that buys, cancels, returns or writes.
4. **The carrier, for what is still on its way** and has a tracking number: its tracking page in the browser (or the
   way a note says works for that carrier).
5. **Delivered is done.** A delivered parcel is not shown as coming. Say it came (once), and write it to the note
   (`[teslim] <item> delivered <date>`), so it is not checked again. Keep only what is still coming on the card.
6. **Say what you could not check** (no mail, no tracking page), in a few words, not as a list of failures.

## On the screen

Use the screen tool's `op: draw` with `keep: true` (and `pin: true` when the user wants it to stay): data `items`,
one per parcel still coming: `name` (the product, short), `shop`, `carrier`, `state` (in the user's words:
Hazırlanıyor, Kargoda, Dağıtımda), `step` and `steps` (ordered 1, shipped 2, out for delivery 3, delivered 4),
`arrives`. Leave out order and tracking numbers unless asked; put a `checked` time. Nothing still coming: say so,
and hide the card if it was on the screen.
