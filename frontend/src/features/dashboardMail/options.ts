export type EmailDefaults = {
  test_provider_id: string | null;
  invitation_provider_id: string | null;
  template_version_id: string | null;
  locale: string | null;
  generation: number;
};

export type EmailSettings = {
  providers: { id: string; name: string; sender: string; inline_images?: boolean; number: number; project_id: string | null }[];
  templates: { id: string; name: string; number: number; locale: string; project_ids: string[] }[];
  defaults: EmailDefaults;
  effective: EmailDefaults;
  can_manage: boolean;
};

export function settingsPath(projectId?: string) {
  return projectId ? `/email-settings?project_id=${encodeURIComponent(projectId)}` : "/email-settings";
}

export function providerOptions(settings: EmailSettings) {
  return settings.providers.map(({ id, name, sender, number, inline_images }) => ({
    value: id, label: `${name} · ${sender} · revision ${number}${inline_images === false ? " · no inline images" : ""}`,
  }));
}

export function templateOptions(settings: EmailSettings) {
  return [{ value: "builtin", label: "Voxriva invitation" }, ...settings.templates.map(({ id, name, locale, number }) => ({
    value: id, label: `${name} · ${locale} · v${number}`,
  }))];
}

export const languages = [{ value: "en", label: "English" }];
