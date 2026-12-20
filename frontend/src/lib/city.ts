export const scenes = {
  skyline: "Skyline", harbour: "Harbour", summit: "Summit", london: "London", tokyo: "Tokyo",
  alley: "Neon Alley", skyport: "Skyport", highway: "Pulse Highway",
  alpenglow: "Alpenglow", aurora: "Aurora Lake", falls: "Glacier Falls",
  canyon: "Ember Canyon", dunes: "Dune Sea", lighthouse: "Stormwatch", observatory: "Star Station",
  ocean: "Deep Ocean",
  orbital: "Orbital Station",
  market: "Midnight Market",
  railway: "Alpine Railway",
  island: "Tropical Island",
  kingdom: "Medieval Kingdom",
  forest: "Enchanted Forest",
  alien: "Alien Frontier",
  volcano: "Volcanic Valley",
  arctic: "Arctic Expedition",
  circuit: "Midnight Circuit",
  countryside: "Japanese Countryside",
} as const;
export type CityScene = keyof typeof scenes;
