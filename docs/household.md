# Household

Choose a display, open **Applications → Household** and select **Shopping**,
**Bins** or **Budget** under **View**. Save your settings to apply the
change. Each display can use the shared settings or keep its own copy.
The app works offline. Only the selected view appears on the display
and in the app's dashboard state.

## Shopping

![Shopping list with tomatoes selected and bread crossed off](../tests/golden/household_shopping_800x480.png)

Enter a comma-separated list such as `Bread, 2 cartons of milk, Apples`.
Use up to 30 distinct names of up to 36 characters each. Put quantities
in the name. Keep names short on a compact LED panel.

Use **Next item** and **Previous item** to move through the list.
**Check off** marks the selected item as in the basket. **Uncheck**
undoes that choice. **Uncheck all** starts another trip with the same
list. A display with input can also send next, previous and select.
The bar fills as you check off items.

The hub remembers the selected item and checkmarks in app storage.
Reordering or changing capitalisation keeps an item's status. Renaming
it creates a new item. Displays using shared settings also share list
progress. Custom display copies have independent progress. Checkmarks
survive a normal restart and are excluded from settings backups.

## Bins

![Example bin collection schedule with recycling due tomorrow](../tests/golden/household_bins_800x480.png)

Enter a bin name, a known collection date in `YYYY-MM-DD` format and
the interval in weeks (1–52). To show alternating collections, enter
both dates one week apart and set **both** repeat intervals to 2.
You can leave either date empty.

The first date starts a schedule. A date in the past advances by whole
intervals. A pickup stays due today until midnight in the hub's time
zone. The nearest collection comes first. A compact LED shows both bin
names if they fall on the same day. The app has no council or holiday
feed, so adjust dates yourself when the schedule changes.

## Budget

![Example household budget showing the balance, spending and limit in pounds](../tests/golden/household_budget_800x480.png)

Enter a positive **Budget** and your total **Spent** for the same
period. Use zero if you have spent nothing. Either amount can have
up to two decimal places and a maximum of 9,999,999.99. Set **Currency**
to an optional three-letter label such as GBP.

The main amount is the remaining balance or the amount over budget.
The bar shows spending against the limit and stops at full. App state
keeps the signed balance and the full spending ratio, including values
above 1. Update the total yourself and reset it for each new period.
There is no bank connection or automatic reset. The page timestamp
shows when the display was calculated. Anyone who can see the display
can see these figures.
