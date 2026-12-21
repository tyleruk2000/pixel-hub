/** Management endpoints for dashboards. */

import type { ApiClient } from "../api/client";
import type { BrowserAssignment, BrowserScreen, DashboardBody, DashboardDetail, DashboardSummary, DashboardTemplate, GalleryEntry, LayoutPreset, LinkCreated } from "./model";

const enc = encodeURIComponent;

export function dashboardApi(client: ApiClient) {
  return {
    screens: () => client.get<BrowserScreen[]>("/api/dashboards/screens"),
    addScreen: (assignment: BrowserAssignment) => client.request<BrowserScreen>("POST", "/api/dashboards/screens", assignment),
    editScreen: (screen: BrowserScreen, assignment: BrowserAssignment) =>
      client.request<BrowserScreen>("PUT", `/api/dashboards/screens/${enc(screen.id)}`, { ...assignment, revision: screen.revision }),
    removeScreen: (screen: BrowserScreen) =>
      client.request<undefined>("DELETE", `/api/dashboards/screens/${enc(screen.id)}`, { revision: screen.revision }),
    list: () => client.get<DashboardSummary[]>("/api/dashboards"),
    gallery: () => client.get<GalleryEntry[]>("/api/dashboards/marketplace"),
    catalogueAddress: () => client.get<{ url: string | null }>("/api/dashboards/marketplace/catalogue"),
    browseCatalogue: (url: string | null, remember: boolean) =>
      client.request<GalleryEntry[]>("POST", "/api/dashboards/marketplace/catalogue", { url, remember }),
    forgetCatalogue: () => client.request<undefined>("DELETE", "/api/dashboards/marketplace/catalogue", {}),
    review: (preset: unknown) => client.request<DashboardBody>("POST", "/api/dashboards/marketplace/review", preset),
    preset: (id: string) => client.get<LayoutPreset>(`/api/dashboards/${enc(id)}/preset`),
    templates: () => client.get<DashboardTemplate[]>("/api/dashboards/templates"),
    get: (id: string) => client.get<DashboardDetail>(`/api/dashboards/${enc(id)}`),
    fromTemplate: (template: string, name?: string) =>
      client.request<DashboardDetail>("POST", "/api/dashboards", { template, name: name ?? null }),
    importBody: (dashboard: DashboardBody) => client.request<DashboardDetail>("POST", "/api/dashboards", { dashboard }),
    publish: (id: string, body: DashboardBody) => client.request<DashboardDetail>("PUT", `/api/dashboards/${enc(id)}`, body),
    saveDraft: (id: string, body: DashboardBody) => client.request<DashboardDetail>("PUT", `/api/dashboards/${enc(id)}/draft`, body),
    discardDraft: (id: string) => client.request<DashboardDetail>("DELETE", `/api/dashboards/${enc(id)}/draft`),
    duplicate: (id: string) => client.request<DashboardDetail>("POST", `/api/dashboards/${enc(id)}/duplicate`, {}),
    remove: (id: string) => client.request<undefined>("DELETE", `/api/dashboards/${enc(id)}`),
    order: (ids: readonly string[]) => client.request<DashboardSummary[]>("PUT", "/api/dashboards/order", { ids }),
    createLink: (id: string, control: boolean) => client.request<LinkCreated>("POST", `/api/dashboards/${enc(id)}/link`, { control }),
    revokeLink: (id: string) => client.request<undefined>("DELETE", `/api/dashboards/${enc(id)}/link`),
  };
}

export type DashboardApi = ReturnType<typeof dashboardApi>;
