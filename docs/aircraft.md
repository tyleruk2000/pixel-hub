# Aircraft overhead and flight tracking

Choose a display, open **Applications → Aircraft overhead** and set a location in **Settings**. The overhead view shows nearby traffic with aircraft type, altitude and ground speed when available.

![A simulated Cessna 172 passing overhead with altitude, speed and vertical trend](images/apps/aircraft.png)

## Tracking a flight

Choose the **Track** view and add a flight under **Tracked**. Supply its
callsign, flight number,
registration or ICAO address. A label such as “Papa” replaces the flight
number in the headline. An airline may use a callsign that differs from the
flight number. Try the callsign if the flight cannot be found.

Enter the origin and destination airport codes to draw the route, or enable
route lookup. Manual codes take precedence. Times you enter are local to the
hub's configured time zone. For a map only while the local sky is quiet,
choose **Tracked** as the idle view instead.

Cards prioritise flights in the air. Paper keeps the first eligible flight
visible by default. Turn on **Rotate tracked paper** to advance every five
minutes on the clock. A landing stays visible for **Keep landed minutes**
(default 45). When every landing has expired, the ordinary aircraft view
returns. Rotation never increases the rate of provider requests.

## Reading the map

![Simulated flight from Bengaluru to London with the label Papa, an estimated landing time and the remaining route drawn as a dashed line](../tests/golden/track_air_colour_800x480.png)

The map uses bundled [Natural Earth](https://www.naturalearthdata.com/) data.
It includes major lakes and the islands that survive simplification. Labels
give priority to airport codes and markers. A nearby city is shown only if
a city of Natural Earth rank 4 or higher prominence lies within 80 km.
A **Last seen** location is the last reported position.

## How PixelHub estimates arrival

**EST** means an estimate made from the last observed position. It requires
a destination, an airborne fix no more than 15 minutes old and a reported
ground speed of 120–700 kt. PixelHub divides the great-circle distance left
by ground speed and adds eight minutes for the approach.

For a climb of at least 300 ft/min, the current speed can give a misleadingly
late arrival. For recognised civil aircraft, PixelHub uses the reported speed
over the next 200 km and, if faster, a representative cruise speed for the
rest. This is a display heuristic. It cannot account for the actual route,
wind, holds or air traffic instructions. Without a vertical rate, the phase
reads `--` and the estimate retains the observed speed.

The figures below are indicative true airspeeds from the EUROCONTROL Aircraft
Performance Database, consulted on 2026-12-18. PixelHub uses these five figures
locally and does not query the database at runtime.

| Family | Reference aircraft | Cruise speed |
|---|---|---:|
| Widebody | [B789](https://learningzone.eurocontrol.int/ilp/customs/ATCPFDB/details.aspx?ICAO=B789) | 490 kt |
| Narrowbody | [A320](https://learningzone.eurocontrol.int/ilp/customs/ATCPFDB/details.aspx?ICAO=A320) | 450 kt |
| Regional jet | [E190](https://learningzone.eurocontrol.int/ilp/customs/ATCPFDB/details.aspx?ICAO=E190) | 460 kt |
| Turboprop | [AT72](https://learningzone.eurocontrol.int/ilp/customs/ATCPFDB/details.aspx?ICAO=AT72) | 275 kt |
| Business jet | [GLF5](https://learningzone.eurocontrol.int/ilp/customs/ATCPFDB/details.aspx?ICAO=GLF5) | 480 kt |

See [data sources](data-sources.md) for live data, account and quota details.

## What the drawings represent

The side views are original illustrations built from curves, with a shallow
viewing angle to separate the far wing and engines on larger screens.
Smaller drawings omit those details for legibility. The DC-10 and MD-11
have a third engine in the tail. The C-17, A400M and C-130 family have
high wings, a raised loading ramp and landing-gear fairings. C130 and C30J
share the short-body Hercules silhouette. A type designator alone does
not tell PixelHub whether a particular Hercules has a stretched fuselage.

Overall proportions and engine arrangements use factual references from
[Boeing's aircraft dimensions](https://www.boeing.com/content/dam/boeing/boeingdotcom/commercial/airports/faqs/arcandapproachspeeds.pdf#page=3),
[EUROCONTROL's MD-11](https://learningzone.eurocontrol.int/ilp/customs/ATCPFDB/details.aspx?ICAO=MD11)
and [Hercules](https://learningzone.eurocontrol.int/ilp/customs/ATCPFDB/details.aspx?ICAO=C30J) entries,
[Air Mobility Command's C-17 fact sheet](https://www.amc.af.mil/About-Us/Fact-Sheets/Display/Article/977489/c-17-globemaster-iii/)
and [Airbus's A400M specifications](https://image.contactad.airbus.com/lib/fe2d1171756404747c1678/m/1/7f52cf78-0b6e-49b2-8028-4cc0b85158bd.pdf#page=13).
The drawings are stylised, with no traced artwork, logos or real liveries.
