import { Alert, Button, Card, Form, Select, Space, Typography } from "antd";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { errorMessage, useRecords } from "../../shared/api/client";
import { QueryContent } from "../../shared/ui/QueryContent";
import { canManage, useProjectContext } from "../projects/projectContext";
import { authenticatedRequest, type Session } from "../session/session";
import { type EmailSettings, languages, providerOptions, settingsPath, templateOptions } from "./options";

export function EmailSettingsPage({ session }: { session: Session }) {
  const workspace = useProjectContext();
  const [params, setParams] = useSearchParams();
  const choices = workspace.projects.filter(canManage).map(({ id, name }) => ({ value: id, label: name }));
  if (session.account.platform_admin) choices.unshift({ value: "", label: "Installation" });
  const scope = params.get("project") ?? choices[0]?.value;
  return <>
    <header className="directory-heading">
      <div><span className="page-eyebrow">Settings</span><Typography.Title>Email</Typography.Title>
        <p>Choose defaults for dashboard emails. Delivery API routing stays separate.</p>
      </div>
    </header>
    {workspace.error ? <Alert type="error" message={errorMessage(workspace.error)} /> :
      !workspace.pending && (choices.some(option => option.value === scope) ?
        <div style={{ maxWidth: 720 }}>
          <Form layout="vertical"><Form.Item label="Settings for">
            <Select aria-label="Settings for" value={scope} options={choices}
              onChange={(project) => setParams(project ? { project } : {})} />
          </Form.Item></Form>
          <SettingsScope key={scope} session={session} project={scope} />
        </div> : <Alert type="warning" message="Administrator access is required to manage email settings." />)}
  </>;
}

function SettingsScope({ session, project }: { session: Session; project: string }) {
  const path = settingsPath(project);
  const query = useRecords<EmailSettings>(path);
  const settings = query.data?.data;
  const [saved, setSaved] = useState(false);
  return <QueryContent query={query}>
    {saved && <Alert showIcon type="success" message="Email settings saved." />}
    {settings && <DefaultsForm session={session} settings={settings} project={project}
      changed={() => setSaved(false)} refresh={async () => { setSaved(true); await query.refetch(); }} />}
  </QueryContent>;
}

export function DefaultsForm({ session, settings, project, changed, refresh }: {
  session: Session; settings: EmailSettings; project: string; changed: () => void; refresh: () => Promise<void>;
}) {
  const [draft, setDraft] = useState(settings.defaults);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const providers = providerOptions(settings);
  const templates = templateOptions(settings);
  const template = settings.templates.find(item => item.id === draft.template_version_id);
  const selected = draft.template_version_id ?? (draft.locale ? "builtin" : undefined);
  const inherit = project ? "Use installation default" : "No default";
  const stale = draft.generation !== settings.defaults.generation;
  function update(patch: Partial<typeof draft>) {
    changed(); setFailure(""); setDraft({ ...draft, ...patch });
  }
  async function save() {
    setBusy(true); setFailure("");
    try {
      const result = await authenticatedRequest<EmailSettings>(session, settingsPath(project), "PUT", draft);
      setDraft(result.defaults);
      await refresh();
    } catch (reason) { setFailure(errorMessage(reason)); }
    finally { setBusy(false); }
  }
  function provider(field: "test_provider_id" | "invitation_provider_id", label: string) {
    const current = settings.effective[field];
    const effective = current && providers.find(option => option.value === current);
    return <Form.Item label={label} extra={current && !effective ? <Typography.Text type="danger">Saved revision unavailable. Choose another revision.</Typography.Text>
      : effective ? `Currently using ${effective.label}` : "No provider configured."}>
      <Select aria-label={label} allowClear placeholder={inherit} options={providers} value={draft[field] ?? undefined}
        onChange={value => update({ [field]: value ?? null })} />
    </Form.Item>;
  }
  const effective = templates.find(item => item.value === (settings.effective.template_version_id ?? "builtin"));
  return <Card><Form layout="vertical" disabled={busy || !settings.can_manage} onFinish={save}>
    {provider("test_provider_id", "Test email provider")}
    {provider("invitation_provider_id", "Invitation provider")}
    <Form.Item label="Invitation template" extra={effective ?
      `Currently using ${effective.label} · ${settings.effective.locale ?? "en"}` :
      <Typography.Text type="danger">Saved version unavailable. Choose another version.</Typography.Text>}>
      <Select aria-label="Invitation template" allowClear value={selected} placeholder={project ? inherit : "Voxriva invitation"}
        options={templates} onChange={value => {
          const version = settings.templates.find(item => item.id === value);
          update({ template_version_id: version?.id ?? null, locale: version?.locale ?? (value ? "en" : null) });
        }} />
    </Form.Item>
    <Form.Item label="Invitation language" extra={template && "The published version determines the language."}>
      <Select aria-label="Invitation language" disabled={busy || !settings.can_manage || !!draft.template_version_id}
        value={draft.locale ?? undefined} placeholder={project ? inherit : "English"}
        options={template ? [{ value: template.locale, label: template.locale }] : languages}
        onChange={locale => update({ locale })} />
    </Form.Item>
    <Space direction="vertical">
      {failure && <Alert type="error" message={failure} />}
      {stale && <Alert type="warning" message="Settings changed elsewhere. Reload before saving." />}
      <Space wrap>
        <Button type="primary" loading={busy} disabled={stale || !settings.can_manage} htmlType="submit">Save settings</Button>
        <Button onClick={() => { changed(); setFailure(""); setDraft(settings.defaults); }}>Reset changes</Button>
      </Space>
    </Space>
  </Form></Card>;
}
