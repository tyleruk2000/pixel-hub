# Tidevale

Choose a display and open **Applications → Tidevale**. Choose Tidevale in **Overview** to visit the islands, or put Tidevale in a rotation. Six neighbours start a fishing village. They can settle in Cove, Orchard and Ridge. Leave them alone for a few weeks and come back to see who's moved, who has children and where new houses have appeared.

![Tidevale’s three islands in autumn](images/tidevale.png)

**SIM** marks this as a fictional world. The clock, local light and seasons follow the hub. Set coordinates in Settings for solar lighting and the correct hemisphere. With **Weather** enabled, the scenery uses the hub's [Open-Meteo forecast](data-sources.md). Missing observations are never filled in with historical guesses.

## Meet the neighbours

Open **The Valley Gazette → Meet the neighbours** in the app settings and expand a name. The paper follows up to six of the earliest surviving arrivals. Each resident has a fictional name, occupation, personality, ambition, family ties, hunger and up to five memories. The cast changes as generations pass. A resident ages one year every four local days. Seasons still follow the real calendar.

![The Valley Gazette and biographies with the first resident’s ambition and memory expanded](images/gazette.png)

The islands support up to 36 people. Fishing, growing food and forestry change shared supplies. Residents can move, pair up and raise children. A growing population needs timber to build. Forest can reclaim an empty house. Foxes hunt rabbits, fish stocks recover and the bird population shifts with the season. Wildlife is modelled as populations. Outcomes depend on resources and individual choices. No player actions are required.

## Read the paper

**Landscape** keeps the islands visible. **Gazette** displays the paper. **Alternate** shows the paper for the last 15 seconds of each minute on animated displays and switches hourly on e-paper. The paper draws stories from the local chronicle. An [optional local AI editor](tidevale-ai.md) can choose the headlines. It is off by default.

![The Valley Gazette reporting the founding of the fishing village on e-paper](../tests/golden/valley_gazette_792x272.png)

## Keep the same world

Screens using shared settings follow the same world. Save display-specific settings for an independent settlement. The seed is only used at founding. Changing it later keeps the existing residents.

On the next run, Tidevale catches up missed local days, including time when the server was off. The simulation uses the calendar and stored state to advance. The hub retains the latest 1,825 chronicle entries and exposes the latest 24 in app state. The world lives in local SQLite app storage. A settings export leaves it behind, so keep a copy of the stopped hub's data directory when moving to a new machine.
