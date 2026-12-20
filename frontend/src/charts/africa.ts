import raw from "./africa.geo.json";

export interface GeoFeature {
  type: "Feature";
  properties: { iso3: string; name: string };
  geometry: {
    type: "Polygon" | "MultiPolygon";
    coordinates: number[][][] | number[][][][];
  };
}

export interface GeoCollection {
  type: "FeatureCollection";
  features: GeoFeature[];
}

export const AFRICA_GEO = raw as unknown as GeoCollection;
export const AFRICA_MAP_NAME = "odv-africa";
export const AFRICA_ISO3: ReadonlySet<string> = new Set(
  AFRICA_GEO.features.map((feature) => feature.properties.iso3),
);
