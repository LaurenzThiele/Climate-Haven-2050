/**
 * Region outlines from the TopoJSON export. Fills and every line drawn on the map (country
 * and region borders) come from the same shared arcs, so they always line up.
 */
import { feature, merge, mesh } from "topojson-client";
import type { GeometryCollection, GeometryObject, Topology } from "topojson-specification";

export interface Outlines {
  /** One feature per unit, property `r` = unit index. */
  units: GeoJSON.Feature[];
  countries: GeoJSON.MultiLineString;
  /** Borders between units of different parents in one country (ADM1 lines on the ADM2 map). */
  parents: GeoJSON.MultiLineString | null;
  /** Borders between units of the same parent (or country, without parents). */
  inner: GeoJSON.MultiLineString;
  /** Outline of the units passing `keep`, dissolved on the shared arcs (e.g. an ADM1 unit from its districts). */
  dissolve: (keep: (r: number) => boolean) => GeoJSON.MultiPolygon;
}

const unitOf = (g: GeometryObject): number => (g.properties as { r: number }).r;

export function outlines(topo: Topology, name: string, country: ArrayLike<number>, parent?: ArrayLike<number>): Outlines {
  const obj = topo.objects[name] as GeometryCollection;
  const fc = feature(topo, obj) as GeoJSON.FeatureCollection;
  const sameCountry = (a: GeometryObject, b: GeometryObject): boolean => country[unitOf(a)] === country[unitOf(b)];
  const sameParent = (a: GeometryObject, b: GeometryObject): boolean => !parent || parent[unitOf(a)] === parent[unitOf(b)];
  return {
    units: fc.features.filter((f) => f.geometry),
    countries: mesh(topo, obj, (a, b) => a !== b && !sameCountry(a, b)),
    parents: parent ? mesh(topo, obj, (a, b) => a !== b && sameCountry(a, b) && !sameParent(a, b)) : null,
    inner: mesh(topo, obj, (a, b) => a !== b && sameCountry(a, b) && sameParent(a, b)),
    dissolve: (keep) =>
      merge(
        topo,
        obj.geometries.filter((g) => keep(unitOf(g))) as Parameters<typeof merge>[1],
      ),
  };
}
