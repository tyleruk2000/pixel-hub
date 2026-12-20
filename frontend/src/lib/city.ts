export const scenes = {
  skyline: "Skyline", harbour: "Harbour", summit: "Summit", london: "London", tokyo: "Tokyo",
  alley: "Neon Alley", skyport: "Skyport", highway: "Pulse Highway",
  alpenglow: "Alpenglow", aurora: "Aurora Lake", falls: "Glacier Falls",
  canyon: "Ember Canyon", dunes: "Dune Sea", lighthouse: "Stormwatch", observatory: "Star Station",
} as const;
export type CityScene = keyof typeof scenes;
