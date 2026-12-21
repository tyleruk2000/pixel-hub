# Living city

Select a screen and open **Applications → Living city**. Choose a **Scene**
from the menu or open **Browse scenes** to compare all 27 illustrations.
Turn on **Clock** to add a digital time in the upper left. Save the app
settings, then choose the app in **Overview** or add it to a rotation.

| Neon Alley | Alpine Railway | Enchanted Forest |
| --- | --- | --- |
| ![Rain and neon signs reflected in the street](images/apps/neon.gif) | ![A train crossing a mountain viaduct](images/apps/railway.gif) | ![Lights drifting among luminous mushrooms](images/apps/forest.gif) |

![Scene gallery with all 27 choices from Skyline to Japanese Countryside](images/worlds.png)

| Scene | What to watch for |
| --- | --- |
| Skyline | A train crossing a river bridge |
| Harbour | A sailboat below the peaks |
| Summit | A lakeside town among the firs |
| London | A red double-decker, a turning observation wheel and a clock tower that tells hub time |
| Tokyo | An express train passing neon signs and a lattice tower beneath a snow-capped peak |
| Neon Alley | Follow a red umbrella past neon shop signs reflected in wet pavement |
| Skyport | A freighter drifts between towers in front of a ringed planet |
| Pulse Highway | Race down a neon road towards a striped sun |
| Alpenglow | Eagles glide above a winding river and a snow-capped ridge |
| Aurora Lake | Two curtains of light ripple above pines and their reflections |
| Glacier Falls | Water breaks over two forested terraces into a turquoise pool |
| Ember Canyon | Hot air balloons drift above sandstone mesas and a river |
| Dune Sea | A camel caravan crosses the dune crests towards the palms |
| Stormwatch | A rotating lighthouse beam sweeps over the sea |
| Star Station | A telescope pivots above a winding mountain road |
| Deep Ocean | A whale and jellyfish under shafts of light |
| Orbital Station | Solar panels above a curved planet |
| Midnight Market | Lanterns over waterside stalls |
| Alpine Railway | A train crossing a mountain viaduct |
| Tropical Island | A sailing boat between palm trees |
| Medieval Kingdom | A dragon above the castle |
| Enchanted Forest | Glowing mushrooms beside a woodland stream |
| Alien Frontier | A distant base beneath two moons |
| Volcanic Valley | Lava flowing down a mountain |
| Arctic Expedition | A polar outpost and a radar dish |
| Midnight Circuit | Racing cars along the pit straight |
| Japanese Countryside | Blossom, rice fields and a distant mountain |

Choose **Lighting** to follow local time or hold day, twilight or night. Add a **Layer** of fireflies, a skyline or an airship. **Atmosphere** can follow the weather automatically, stay clear or draw decorative rain, snow or a thunderstorm. Forced precipitation is labelled **SIM**. Choose **Save GIF** for a standalone preview, or share the settings through [Creations](marketplace.md).

Gallery previews use fixed lighting, with no weather or traffic. Selecting a
thumbnail updates your draft. Save to apply it. To put a different scene on
one display, select it at the top before opening the app and use **Save for
this display**. The saved preview and unsaved illustration can differ.

The ringed planet, neon sun, aurora, waterfall, satellite, wet street and
other illustrated subjects are scenery, independent of live observations.
For example, Aurora Lake keeps its lights by day. For an aurora forecast
use the Space app. Choosing London or Tokyo changes the illustration. The hub keeps its own
location and time zone for every scene, including both clocks in London.

The buildings and landscape are original illustrations. The configured
location seeds the skyline and sets the solar elevation. The sky changes
from night through twilight to day, and where the lunar disc appears its lit portion follows
the lunar phase. Positions are decorative. Without coordinates, daytime
runs from 07:00 to 18:00 local time and the app makes no weather or flight
requests.

Trees along the five original waterfronts show spring blossom, summer foliage, autumn colours and bare winter
branches. They change on 1 March, June, September and December by the hub's
local calendar. South of the equator the seasons shift by six months. At
the equator or without coordinates the northern calendar applies. In clear
animated scenes, a flock occasionally crosses by day or a shooting star
passes at night. These are decorative details that work offline.

- **Weather** shares the Weather app's Open-Meteo forecast for the hub
  location. Rain, drizzle, snow, fog and clouds affect the scene. A current
  thunderstorm code adds rain and an occasional fork of lightning. The bolt
  is a weather symbol, never a report of an individual strike. On e-paper
  it stays still.
- **Aircraft** is off by default. Turn it on to query adsb.lol around your
  location. A jet marks recent airborne traffic within 10 km. It indicates
  presence, not direction or a flight track. Reports more than a minute old
  at collection are excluded when age is known. The icon expires four minutes
  after collection.
- **SIM** marks simulated inputs. **STALE** marks expired snapshots.
  Expired conditions stop affecting the drawing. See the [provider
  guide](data-sources.md) for service limits, attribution and terms.

## One picture across several panels

For the quickest setup open **Devices → Build panorama**. Add two to four
matching virtual or paired colour screens, arrange them left to right and
choose a scene. Review what each screen currently shows before saving.
The hub replaces the selected assignments and their Living city settings
together. A changed assignment cancels the save. Other apps, groups and
the main display keep their settings. Matching themes give the best join.

### Manual setup

Use two to four equal-size screens on the same hub, all running Living city.
Under **App settings for this display**, use the same scene, input choices
and panel count for each screen. Set **Panel** to 1 on the left, 2 on its
right and so on. Save each screen. Use 1 for both fields to return to a
standalone picture.

The hub draws one continuous panorama and crops it by position. The animation
uses eight frames per second aligned to the hub clock, so a screen joining
late starts at the same point in the animation. The clock is on the first
panel. Source badges remain visible on each panel. Different transport
latencies and frame-rate caps can cause a visible delay between devices.
No hardware timing lock is assumed. E-paper holds an ink illustration with
no motion and a minute-resolution clock.

## Display themes

Under **Main display → Matrix geometry**, choose a **Display theme** and
apply the settings. This is the default for RGB panels. In **Devices** open
a screen, choose a palette under **Display theme** and save settings to
override that default. **Follow main theme** restores inheritance.

Instrument uses the artwork's original colours. Amber terminal, Blueprint,
Midnight and Green phosphor tint neutral lettering and shading while keeping
saturated signal colours distinct. E-paper and monochrome screens keep their
native contrast. Test patterns bypass colour grading. Browser dashboards
have their own typography, colours and density under the dashboard designer.
