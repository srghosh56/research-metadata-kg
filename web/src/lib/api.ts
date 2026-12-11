import createClient from "openapi-fetch";
import type { paths } from "@/api/schema";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

/** Typed client generated from the API's OpenAPI schema (npm run gen:api). */
export const api = createClient<paths>({ baseUrl: API_URL });

export const ID_NS = "https://w3id.org/rmkg/id/";
export const ONT_NS = "https://w3id.org/rmkg/ontology#";

/** Short, readable form of an IRI for display. */
export function shortIri(iri: string): string {
  if (iri.startsWith(ONT_NS)) return "rmkg:" + iri.slice(ONT_NS.length);
  if (iri.startsWith(ID_NS)) return decodeURIComponent(iri.slice(ID_NS.length));
  const hash = iri.lastIndexOf("#");
  return hash >= 0 ? iri.slice(hash + 1) : iri.replace(/^https?:\/\//, "");
}

export function entityHref(iri: string): string {
  return `/entity?iri=${encodeURIComponent(iri)}`;
}
